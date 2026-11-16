"""B670: `desplegar.sh` frena ANTES de tocar nada si a `/etc/expe/env` le falta `EXPE_CLAVE_FIRMAS` (64 caracteres o más).

Se corre de verdad la función extraída del guion, contra un archivo de entorno de prueba. Lo que NO cubre: la lectura de `/etc/expe/env`
como root ni sus permisos; eso se mira en el servidor."""
import pathlib
import subprocess
import textwrap

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUION = (RAIZ / "despliegue" / "desplegar.sh").read_text()
FUNCION = GUION[GUION.index("# CLAVE-INICIO"):GUION.index("# CLAVE-FIN")]
CLAVE = "f3" * 32


def _correr(tmp_path, contenido):
    entorno = tmp_path / "env"
    if contenido is not None:
        entorno.write_text(contenido)
    guion = tmp_path / "prueba.sh"
    guion.write_text(f"ENV_EXPE={entorno}\n" + FUNCION + textwrap.dedent('''
        comprobar_clave_firmas; echo "salida=$?"
    '''))
    return subprocess.run(["sh", str(guion)], capture_output=True, text=True)


def test_sin_la_linea_frena_y_lo_dice(tmp_path):
    r = _correr(tmp_path, "DATABASE_URL=postgresql:///expe\n")
    assert "salida=1" in r.stdout
    assert "NO: falta EXPE_CLAVE_FIRMAS" in r.stderr and "despliegue/README.md" in r.stderr


def test_sin_el_archivo_tambien_frena(tmp_path):
    assert "salida=1" in _correr(tmp_path, None).stdout


def test_con_una_clave_corta_frena(tmp_path):
    assert "salida=1" in _correr(tmp_path, "EXPE_CLAVE_FIRMAS=" + "a" * 63 + "\n").stdout


def test_con_la_linea_de_64_caracteres_sigue_con_comillas_o_sin_ellas(tmp_path):
    assert "salida=0" in _correr(tmp_path, f"EXPE_CLAVE_FIRMAS={CLAVE}\n").stdout
    assert "salida=0" in _correr(tmp_path, f'EXPE_CLAVE_FIRMAS="{CLAVE}"\n').stdout


def test_ningun_mensaje_imprime_el_valor_de_la_clave(tmp_path):
    for contenido in (f"EXPE_CLAVE_FIRMAS={CLAVE}\n", "EXPE_CLAVE_FIRMAS=" + "b" * 40 + "\n"):
        r = _correr(tmp_path, contenido)
        valor = contenido.split("=", 1)[1].strip()
        assert valor not in r.stdout and valor not in r.stderr


def test_el_chequeo_va_antes_del_respaldo_y_del_merge():
    llamada = GUION.index("comprobar_clave_firmas || exit")
    assert llamada < GUION.index("if ! respaldar_base; then")
    assert llamada < GUION.index("g merge -q --ff-only origin/main")
