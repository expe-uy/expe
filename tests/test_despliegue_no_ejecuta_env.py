"""B553 (bandeja 27/10/2026 21:15): root no lee ni ejecuta lo que `expe` puede escribir.

El archivo de entorno del servidor es de `expe`. Un `. archivo` en un script que
corre como root lo EJECUTA como root: escribir en ese archivo alcanza para
ejecutar código como root en el próximo despliegue. Los scripts de `despliegue/`
leen la línea que necesitan y nada más.
"""
import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
DESPLIEGUE = RAIZ / "despliegue"

# `. "$ENV…"`, `. /etc/expe/env`, `. $ENV…` o `source …` como comando.
EJECUTA = re.compile(r'(^|[;&|(`]|\$\()\s*(\.|source)\s+(["\']?\$\{?ENV|["\']?/etc/expe/env)')


def _lineas():
    for f in sorted(DESPLIEGUE.glob("*.sh")):
        for n, linea in enumerate(f.read_text().splitlines(), 1):
            if linea.lstrip().startswith("#"):
                continue
            yield f, n, linea


def test_ningun_script_de_despliegue_ejecuta_el_archivo_de_entorno_como_root():
    malos = [f"{f.name}:{n}: {l.strip()[:90]}" for f, n, l in _lineas()
             if EJECUTA.search(l) and "sudo -u expe sh" not in l and "sudo -u expe bash" not in l]
    assert not malos, "root ejecutaría el archivo de entorno:\n" + "\n".join(malos)


def test_el_detector_ve_las_dos_formas_viejas():
    """La mutación hecha test: con las líneas viejas, el detector TIENE que verlas."""
    viejas = ['faltan=$(sudo -u expe env "DATABASE_URL=$(. "$ENV_EXPE" 2>/dev/null; echo "${DATABASE_URL:-}")" \\',
              'sudo -u expe env DATABASE_URL="$(. /etc/expe/env 2>/dev/null; echo "${DATABASE_URL:-}")" \\']
    assert all(EJECUTA.search(v) for v in viejas)


def _funcion():
    m = re.search(r"^leer_database_url\(\) \{\n.*?^\}\n", (DESPLIEGUE / "desplegar.sh").read_text(),
                  re.S | re.M)
    assert m, "desplegar.sh no define leer_database_url"
    return m.group(0)


def _leer(tmp_path, contenido):
    env = tmp_path / "env"
    env.write_text(contenido)
    r = subprocess.run(["sh", "-c", _funcion() + 'leer_database_url "$1"', "sh", str(env)],
                       capture_output=True, text=True)
    return r.stdout.strip()


def test_lee_la_url_con_y_sin_comillas_y_la_ultima_si_se_repite(tmp_path):
    assert _leer(tmp_path, "A=1\nDATABASE_URL=postgresql://u@h/db\nB=2\n") == "postgresql://u@h/db"
    assert _leer(tmp_path, 'DATABASE_URL="postgresql://u@h/db"\n') == "postgresql://u@h/db"
    assert _leer(tmp_path, "DATABASE_URL='x'\nDATABASE_URL=y\n") == "y"
    assert _leer(tmp_path, "OTRA=1\n") == ""


def test_leer_la_url_no_ejecuta_nada_del_archivo(tmp_path):
    marca = tmp_path / "ejecutado"
    _leer(tmp_path, f"touch {marca}\nDATABASE_URL=$(touch {marca})\nX=`touch {marca}`\n")
    assert not marca.exists(), "el archivo de entorno se ejecutó"
