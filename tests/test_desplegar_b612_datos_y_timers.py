"""B612, suma 2 (B613, 01/11/2026): `desplegar.sh` no deja pasar en silencio una migración de datos, y reinicia un timer cuyo calendario cambió.

Las dos funciones se EXTRAEN del script y se corren con git de verdad / `systemctl` de mentira, como el freno del catálogo."""
import pathlib
import re
import subprocess

RAIZ = pathlib.Path(__file__).resolve().parent.parent
DESPLEGAR = (RAIZ / "despliegue" / "desplegar.sh").read_text(encoding="utf-8")


def _git(cwd, *a):
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _funcion(nombre):
    m = re.search(rf"^{nombre}\(\) \{{\n.*?^\}}\n", DESPLEGAR, re.S | re.M)
    assert m, nombre
    return m.group(0)


def _clones(tmp_path):
    """El servidor (en el commit viejo) y el origin con un commit nuevo que trae migraciones."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    w = tmp_path / "w"
    _git(tmp_path, "clone", "-q", str(origin), str(w))
    for k, v in (("user.email", "p@p"), ("user.name", "p")):
        _git(w, "config", k, v)
    (w / "db" / "migraciones").mkdir(parents=True)
    (w / "db" / "migraciones" / "001_vieja.py").write_text("SIN_VERIFICACION = 'x'\n")
    _git(w, "add", ".")
    _git(w, "commit", "-q", "-m", "uno")
    _git(w, "push", "-q", "origin", "main")
    srv = tmp_path / "srv"
    _git(tmp_path, "clone", "-q", str(origin), str(srv))
    return w, srv


def _de_datos(w, srv, archivos):
    for nombre, texto in archivos.items():
        (w / "db" / "migraciones" / nombre).write_text(texto)
    _git(w, "add", ".")
    _git(w, "commit", "-q", "-m", "dos")
    _git(w, "push", "-q", "origin", "main")
    _git(srv, "fetch", "-q", "origin")
    guion = f'g() {{ git -C "{srv}" "$@"; }}\n{_funcion("migraciones_de_datos")}\nmigraciones_de_datos\n'
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    assert r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr)   # B623: con la función rota (git falla) esto antes pasaba con []
    return r.stdout.split()


def test_una_migracion_de_datos_anadida_por_el_despliegue_se_lista(tmp_path):
    w, srv = _clones(tmp_path)
    assert _de_datos(w, srv, {"002_datos.py": "SIN_VERIFICACION = 'datos'\n"}) == ["002_datos"]


def test_una_migracion_de_datos_modificada_por_el_despliegue_se_lista(tmp_path):
    w, srv = _clones(tmp_path)
    assert _de_datos(w, srv, {"001_vieja.py": "SIN_VERIFICACION = 'x'\n# modificada\n"}) == ["001_vieja"]


def test_una_migracion_con_aplicada_o_una_vieja_no_es_de_datos(tmp_path):
    w, srv = _clones(tmp_path)
    assert _de_datos(w, srv, {"002_tabla.py": "APLICADA = 'select 1'\nREVERTIR = 'x'\n"}) == []


def test_el_script_frena_y_nombra_una_de_datos_que_no_es_idempotente_y_aplica_la_que_si():
    cuerpo = _funcion("migrar_pendientes")
    assert re.search(r"if ! grep -q '\^DATOS_IDEMPOTENTE = True'", cuerpo) and "NO: la migración de DATOS $m" in cuerpo
    assert "aplicando $m (de datos, idempotente) como postgres" in cuerpo


def test_sin_migrar_una_migracion_de_datos_no_pasa_con_migraciones_aplicadas():
    assert re.search(r'\[ "\$datos_aplicados" = no \] && \[ -n "\$datos_pendientes" \]', DESPLEGAR)  # B623: mira si esta corrida las aplicó
    assert "no las cubre." in DESPLEGAR and "Usá --migrar" in DESPLEGAR


def test_la_036_se_declara_de_datos_e_idempotente():
    texto = (RAIZ / "db" / "migraciones" / "036_optin_texto_a_la_constante.py").read_text(encoding="utf-8")
    assert re.search(r"^SIN_VERIFICACION", texto, re.M) and re.search(r"^DATOS_IDEMPOTENTE = True", texto, re.M)


# ---- el timer ----------------------------------------------------------------------------------------------------------------------------

def _reinstalar(tmp_path, viejo, nuevo, unit="expe-worker.timer"):
    units, repo = tmp_path / "units", tmp_path / "repo"
    (repo / "despliegue" / "systemd").mkdir(parents=True)
    units.mkdir()
    (units / unit).write_text(viejo)
    (repo / "despliegue" / "systemd" / unit).write_text(nuevo)
    log = tmp_path / "systemctl.log"
    guion = (f'UNITS_DIR="{units}"\nREPO="{repo}"\nsystemctl() {{ echo "$*" >> "{log}"; }}\n'
             f'{_funcion("reinstalar_units")}\nreinstalar_units {unit}\n')
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return (log.read_text() if log.exists() else ""), r.stdout, (units / unit).read_text()


def test_un_timer_cuyo_calendario_cambio_se_reinicia(tmp_path):
    log, salida, instalado = _reinstalar(tmp_path, "[Timer]\nOnCalendar=Mon..Fri 08:00\n", "[Timer]\nOnCalendar=Mon..Fri 08:00\nOnCalendar=Sat 09:00\n")
    assert "restart expe-worker.timer" in log and "daemon-reload" in log and "se reinició" in salida
    assert "Sat 09:00" in instalado


def test_un_timer_que_cambio_otra_cosa_no_se_reinicia(tmp_path):
    log, salida, _ = _reinstalar(tmp_path, "[Timer]\nOnCalendar=Mon 08:00\nPersistent=true\n", "[Timer]\nOnCalendar=Mon 08:00\nPersistent=false\n")
    assert "restart" not in log and "no su calendario" in salida


def test_un_servicio_modificado_no_se_reinicia_desde_reinstalar(tmp_path):
    log, _, _ = _reinstalar(tmp_path, "[Service]\nExecStart=a\n", "[Service]\nExecStart=b\n", unit="expe-worker.service")
    assert "restart" not in log and "daemon-reload" in log


def test_una_migracion_en_espera_no_es_de_datos_ni_se_aplica(tmp_path):
    w, srv = _clones(tmp_path)
    (w / "db" / "migraciones" / "espera").mkdir()
    assert _de_datos(w, srv, {"espera/002_pendiente.py": "SIN_VERIFICACION = 'datos'\n"}) == []
