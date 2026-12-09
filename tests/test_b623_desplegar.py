"""B623 (01/11/2026): `desplegar.sh` después de la revisión de calidad del noveno.

Se corren las funciones del guion (extraídas del archivo) con git de verdad y `systemctl` / `sudo` de mentira, como `test_desplegar_units.py`.
LO QUE NO CUBRE: systemd ni el cambio de usuario reales; eso se mira en el primer despliegue que traiga units."""
import bases
import os
import pathlib
import re
import subprocess
import sys
import textwrap
import uuid

import pytest

from test_desplegar_migrar import FUNCION, base, _existe_juguete  # noqa: F401  (el fixture `base` entra por nombre)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
DESPLEGAR = (RAIZ / "despliegue" / "desplegar.sh").read_text(encoding="utf-8")


def _git(cwd, *a):
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _funcion(nombre):
    m = re.search(rf"^{nombre}\(\) \{{\n.*?^\}}\n", DESPLEGAR, re.S | re.M)
    assert m, nombre
    return m.group(0)


DATOS = ("SIN_VERIFICACION = 'datos'\nDATOS_IDEMPOTENTE = True\n"
         "import os\nif __name__ == '__main__':\n    open(os.environ['MARCA'], 'a').write('corrio\\n')\n")


def _clones(tmp_path, archivos_viejos):
    """El servidor (en el commit viejo, con `archivos_viejos`) y un origin al que se le puede publicar un commit nuevo."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    w = tmp_path / "w"
    _git(tmp_path, "clone", "-q", str(origin), str(w))
    for k, v in (("user.email", "p@p"), ("user.name", "p")):
        _git(w, "config", k, v)
    (w / "db" / "migraciones").mkdir(parents=True)
    for nombre, texto in archivos_viejos.items():
        (w / "db" / "migraciones" / nombre).write_text(texto)
    (w / "marca").write_text("uno\n")
    _git(w, "add", ".")
    _git(w, "commit", "-q", "-m", "uno")
    _git(w, "push", "-q", "origin", "main")
    srv = tmp_path / "srv"
    _git(tmp_path, "clone", "-q", str(origin), str(srv))
    return w, srv


def _publicar(w, srv, archivos):
    for nombre, texto in archivos.items():
        (w / "db" / "migraciones" / nombre).write_text(texto)
    _git(w, "add", ".")
    _git(w, "commit", "-q", "-m", "dos")
    _git(w, "push", "-q", "origin", "main")
    _git(srv, "fetch", "-q", "origin")


def _de_datos(srv, g_roto=None):
    g = f'g() {{ git -C "{srv}" "$@"; }}\n' if g_roto is None else g_roto
    guion = g + _funcion("migraciones_de_datos") + "\nmigraciones_de_datos\n"
    return subprocess.run(["sh", "-c", guion], capture_output=True, text=True)


# ---- punto 1 y 5: lo MODIFICADO se ve, y un git roto no se lee como «no hay» ------------------------------------------------------------

def test_una_migracion_de_datos_MODIFICADA_por_el_despliegue_se_lista(tmp_path):
    w, srv = _clones(tmp_path, {"036_datos.py": DATOS})
    _publicar(w, srv, {"036_datos.py": DATOS + "# solo un comentario nuevo\n"})
    r = _de_datos(srv)
    assert r.returncode == 0 and r.stderr == "" and r.stdout.split() == ["036_datos"]


def test_si_git_diff_falla_devuelve_2_y_lo_dice_en_vez_de_una_lista_vacia(tmp_path):
    r = _de_datos(tmp_path, g_roto='g() { case "$1" in diff) return 128;; esac; }\n')
    assert r.returncode == 2 and "no sé si hay migraciones de datos" in r.stderr and r.stdout == ""


def test_si_git_show_falla_devuelve_2(tmp_path):
    w, srv = _clones(tmp_path, {})
    _publicar(w, srv, {"036_datos.py": DATOS})
    g = f'g() {{ case "$1" in show) return 128;; *) git -C "{srv}" "$@";; esac; }}\n'
    r = _de_datos(srv, g_roto=g)
    assert r.returncode == 2 and "036_datos.py" in r.stderr and r.stdout == ""


def test_el_script_frena_con_3_si_migraciones_de_datos_devuelve_2():
    assert 'datos=$(migraciones_de_datos) || { rm -rf "$MIG"; exit 3; }' in DESPLEGAR
    assert "datos_pendientes=$(migraciones_de_datos) || exit 3" in DESPLEGAR


def test_una_modificada_se_aplica_con_migrar_y_lo_dice(base, tmp_path):
    """El criterio de aceptación: `--migrar` con una migración de datos MODIFICADA la aplica y lo dice (en el banco, base de prueba)."""
    w, srv = _clones(tmp_path, {"990_datos.py": DATOS})
    _publicar(w, srv, {"990_datos.py": DATOS + "# modificada\n"})
    arbol = tmp_path / "arbol"            # el árbol real del repo (con `esquema.py`) más la migración de datos del origin de prueba
    arbol.mkdir()
    subprocess.run(f"git -C {RAIZ} archive HEAD | tar -x -C {arbol}", shell=True, check=True)
    (arbol / "db" / "migraciones" / "990_datos.py").write_text(DATOS + "# modificada\n")
    repo = tmp_path / "repo"
    (repo / ".venv" / "bin").mkdir(parents=True)
    py = repo / ".venv" / "bin" / "python"
    py.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    py.chmod(0o755)
    entorno = tmp_path / "env"
    entorno.write_text(f"DATABASE_URL={base}\n")
    marca = tmp_path / "marca"
    guion = tmp_path / "prueba.sh"
    guion.write_text(textwrap.dedent(f'''\
        set -eu
        REPO={repo}
        datos_aplicados=no
        respaldo_hecho=no
        g() {{ if [ "$1" = archive ]; then tar -c -C {arbol} .; else git -C "{srv}" "$@"; fi; }}
        sudo() {{ shift 2; "$@"; }}
        {FUNCION}
        migrar_pendientes
        echo "datos_aplicados=$datos_aplicados"
    '''))
    env = {**os.environ, "EXPE_RESPALDOS": str(tmp_path / "respaldos"), "EXPE_BASE": bases.propia_de_la_carpeta("migrar"),
           "EXPE_ENV": str(entorno), "MARCA": str(marca)}
    r = subprocess.run(["sh", str(guion)], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert "aplicando 990_datos (de datos, idempotente)" in r.stdout and "datos_aplicados=si" in r.stdout
    assert marca.read_text() == "corrio\n"
    assert "nada que aplicar" not in r.stdout


def test_la_frase_de_nada_que_aplicar_nombra_lo_que_midio():
    frase = re.search(r'echo "(a la base no le falta[^"]*nada que aplicar)"', DESPLEGAR)
    assert frase and "datos" in frase.group(1) and "esquema" in frase.group(1)


# ---- punto 10: --migrar --migraciones-aplicadas no saltea el aviso de datos ----------------------------------------------------------

def test_el_aviso_de_datos_mira_si_esta_corrida_las_aplico_y_no_la_bandera_migrar():
    i = DESPLEGAR.index("datos_pendientes=$(migraciones_de_datos)")
    bloque = DESPLEGAR[i:i + 900]
    assert '[ "$datos_aplicados" = no ] && [ -n "$datos_pendientes" ]' in bloque
    assert '[ "$migrar" != si ] && [ -n "$(migraciones_de_datos)" ]' not in DESPLEGAR
    assert "Sacá --migraciones-aplicadas" in bloque and "exit 3" in bloque
    assert "datos_aplicados=no" in DESPLEGAR[:DESPLEGAR.index("for arg in")]
    assert "datos_aplicados=si" in _funcion("migrar_pendientes")


# ---- punto 2, 3 y 11: el timer ------------------------------------------------------------------------------------------------------

def _reinstalar(tmp, viejo, nuevo, cargado_antes, cargado_despues, unit="expe-worker.timer", instalado=True, systemctl_roto=""):
    tmp_path = tmp / uuid.uuid4().hex[:6]
    tmp_path.mkdir()
    units, repo = tmp_path / "units", tmp_path / "repo"
    (repo / "despliegue" / "systemd").mkdir(parents=True)
    units.mkdir()
    if instalado:
        (units / unit).write_text(viejo)
    (repo / "despliegue" / "systemd" / unit).write_text(nuevo)
    log, estado = tmp_path / "systemctl.log", tmp_path / "recargado"
    guion = textwrap.dedent(f'''\
        UNITS_DIR="{units}"
        REPO="{repo}"
        systemctl() {{
            echo "$*" >> "{log}"
            case "$1" in
                show) if [ -f "{estado}" ]; then echo '{cargado_despues}'; else echo '{cargado_antes}'; fi ;;
                daemon-reload) : > "{estado}" ;;
            esac
            {systemctl_roto}
        }}
        ''') + _funcion("calendario_cargado") + _funcion("reinstalar_units") + f"reinstalar_units {unit}\n"
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    return r, (log.read_text() if log.exists() else "")


CAL_A = "{ OnCalendar=Mon *-*-* 08:00:00 ; next_elapse=x }"
CAL_B = "{ OnCalendar=Sat *-*-* 09:00:00 ; next_elapse=x }"
ARCH_A, ARCH_B = "[Timer]\nOnCalendar=Mon 08:00\n", "[Timer]\nOnCalendar=Sat 09:00\n"


def test_un_timer_cuyo_calendario_CARGADO_cambio_se_reinicia_aunque_el_archivo_no_cambie(tmp_path):
    """El caso que el chequeo archivo-contra-archivo no veía: el disco ya tenía el archivo nuevo y systemd tenía otro."""
    r, log = _reinstalar(tmp_path, ARCH_B, ARCH_B, CAL_A, CAL_B)
    assert r.returncode == 0, r.stderr
    assert "try-restart expe-worker.timer" in log and "cambió su calendario" in r.stdout


def test_un_timer_igual_en_el_disco_y_en_systemd_no_se_reinicia(tmp_path):
    r, log = _reinstalar(tmp_path, ARCH_A, ARCH_A, CAL_A, CAL_A)
    assert "restart" not in log and "no su calendario" in r.stdout


def test_el_reinicio_es_try_restart_y_nunca_restart_a_secas(tmp_path):
    """Punto 3: `restart` prende un timer marcado `# expe: no-habilitar` que nadie habilitó."""
    r, log = _reinstalar(tmp_path, ARCH_A, ARCH_B, CAL_A, CAL_B)
    lineas = log.splitlines()
    assert "try-restart expe-worker.timer" in lineas and "restart expe-worker.timer" not in lineas


def test_un_timer_que_no_estaba_instalado_no_dice_que_cambio_otra_cosa(tmp_path):
    """Punto 11: el mensaje viejo afirmaba un cambio de un timer que no existía en el destino."""
    r, log = _reinstalar(tmp_path, "", ARCH_B, "", CAL_B, instalado=False)
    assert r.returncode == 0 and "no estaba instalado" in r.stdout and "no su calendario" not in r.stdout
    assert "restart" not in log and "enable" not in log


def test_si_un_systemctl_falla_reinstalar_units_devuelve_distinto_de_cero(tmp_path):
    r, _ = _reinstalar(tmp_path, ARCH_A, ARCH_B, CAL_A, CAL_B, systemctl_roto='[ "$1" = daemon-reload ] && return 1 || true')
    assert r.returncode != 0
    r, _ = _reinstalar(tmp_path, ARCH_A, ARCH_B, CAL_A, CAL_B, systemctl_roto='[ "$1" = try-restart ] && return 1 || true')
    assert r.returncode != 0


# ---- punto 4: un fallo después del merge sale con 5 y dice cómo volver ---------------------------------------------------------------

def _instalar(tmp_path, roto):
    units, repo = tmp_path / "units", tmp_path / "repo"
    (repo / "despliegue" / "systemd").mkdir(parents=True)
    units.mkdir()
    (repo / "despliegue" / "systemd" / "expe-nuevo.timer").write_text("[Timer]\nOnCalendar=daily\n")
    guion = (f'UNITS_DIR="{units}"\nREPO="{repo}"\nsystemctl() {{ {roto}; }}\n' + _funcion("instalar_units")
             + 'instalar_units expe-nuevo.timer\n')
    return subprocess.run(["sh", "-c", guion], capture_output=True, text=True)


@pytest.mark.parametrize("roto", ['[ "$1" = daemon-reload ] && return 1 || true', '[ "$1" = enable ] && return 1 || true'])
def test_instalar_units_devuelve_distinto_de_cero_si_un_systemctl_falla(tmp_path, roto):
    assert _instalar(tmp_path, roto).returncode != 0


def test_fallo_tras_el_merge_sale_con_5_y_dice_como_volver():
    guion = 'REPO=/opt/expe\n' + _funcion("fallo_tras_el_merge") + 'fallo_tras_el_merge "el reinicio"\necho SIGUIO\n'
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    assert r.returncode == 5 and "SIGUIO" not in r.stdout
    assert "DESPUÉS del merge" in r.stderr and "volver.sh" in r.stderr


def test_cada_paso_posterior_al_merge_pasa_por_fallo_tras_el_merge():
    cola = DESPLEGAR[DESPLEGAR.index("g merge -q --ff-only origin/main"):DESPLEGAR.index("puerta_salud.py")]
    for paso in ("instalar_units $units_nuevas ||", "reinstalar_units $units_modificadas ||",
                 "systemctl restart expe-web expe-telegram ||", "systemctl is-active --quiet expe-web ||",
                 "systemctl is-active --quiet expe-telegram ||"):
        assert re.search(re.escape(paso) + r" fallo_tras_el_merge", cola), paso
    for linea in re.findall(r"^systemctl (?:restart|is-active).*$", cola, re.M):
        assert "|| fallo_tras_el_merge" in linea, linea


@pytest.mark.parametrize("caida", ["expe-web", "expe-telegram"])
def test_B1131_con_una_sola_de_las_dos_caida_el_despliegue_falla(caida):
    """El `systemctl` de mentira hace lo que el de verdad: `is-active` con varias units sale con 0 si alguna está activa."""
    chequeo = "".join(f"{linea}\n" for linea in re.findall(r"^systemctl is-active.*$", DESPLEGAR, re.M))
    falso = f'systemctl() {{ shift; [ "$1" = --quiet ] && shift; for u in "$@"; do [ "$u" = {caida} ] || return 0; done; return 3; }}\n'
    guion = "REPO=/opt/expe\n" + falso + _funcion("fallo_tras_el_merge") + chequeo + "echo SIGUIO\n"
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    assert r.returncode == 5 and "SIGUIO" not in r.stdout and caida in r.stderr


def test_fallo_tras_el_merge_esta_definida_antes_de_usarse():
    assert DESPLEGAR.index("fallo_tras_el_merge() {") < DESPLEGAR.index("g merge -q --ff-only origin/main") + 2000
    assert DESPLEGAR.index("fallo_tras_el_merge() {") < DESPLEGAR.index("instalar_units $units_nuevas ||")


# ---- punto 6: la 036 dice qué copias hay de verdad -------------------------------------------------------------------------------------

def test_la_036_nombra_el_respaldo_de_cada_despliegue_y_su_vencimiento():
    texto = (RAIZ / "db" / "migraciones" / "036_optin_texto_a_la_constante.py").read_text(encoding="utf-8")
    assert "no se suma ninguna otra" not in texto
    assert "respaldo de cada despliegue" in texto and "15 días" in texto
    assert "podar_respaldos.sh" in texto
    assert 'podar_respaldos.sh" "$RESPALDOS" 15' in DESPLEGAR


# ---- punto 7: el freno de catalogo-rojo ya tiene su test con git real -------------------------------------------------------------------
