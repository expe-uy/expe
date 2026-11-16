"""B470 (23/10/2026): `desplegar.sh --con-units` instala las units NUEVAS, y `volver.sh` las saca.

Se corren DE VERDAD las funciones del guion (extraídas del archivo, entre sus marcas) contra un repo
git real en un directorio temporal, con `sudo` reemplazado por nada y `systemctl` por un registro. Un
test que buscara cadenas pasaría igual con el guion roto (14.3). LO QUE NO CUBRE: systemd de verdad y
el cambio de usuario (`sudo -u expe`); eso se mira en el primer despliegue."""

import pathlib
import subprocess
import textwrap

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
DESPLEGAR = (RAIZ / "despliegue" / "desplegar.sh").read_text()
VOLVER = (RAIZ / "despliegue" / "volver.sh").read_text()


def _funciones(guion):
    i = guion.index("# UNITS-INICIO")
    return guion[i:guion.index("# UNITS-FIN")]


def _git(raiz, *a):
    return subprocess.run(["git", "-C", str(raiz), *a], capture_output=True, text=True, check=True)


@pytest.fixture
def repo(tmp_path):
    """Un repo con `origin/main` y una unit vieja ya publicada; HEAD queda en ese commit."""
    origen = tmp_path / "origen.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origen)], check=True)
    raiz = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(origen), str(raiz)], check=True, capture_output=True)
    _git(raiz, "config", "user.email", "p@p")
    _git(raiz, "config", "user.name", "p")
    (raiz / "despliegue" / "systemd").mkdir(parents=True)
    (raiz / "despliegue" / "systemd" / "expe-viejo.service").write_text("[Service]\nExecStart=/bin/true\n")
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-q", "-m", "base")
    _git(raiz, "push", "-q", "origin", "main")
    return raiz


def _publicar(raiz, cambios, borrar=(), otros=None):
    """Deja un commit nuevo en origin/main y vuelve HEAD al anterior (como en el servidor antes de desplegar)."""
    anterior = _git(raiz, "rev-parse", "HEAD").stdout.strip()
    for nombre, texto in cambios.items():
        (raiz / "despliegue" / "systemd" / nombre).write_text(texto)
    for nombre in borrar:
        (raiz / "despliegue" / "systemd" / nombre).unlink()
    for nombre, texto in (otros or {}).items():
        (raiz / nombre).write_text(texto)
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-q", "-m", "units")
    _git(raiz, "push", "-q", "origin", "main")
    nuevo = _git(raiz, "rev-parse", "HEAD").stdout.strip()
    _git(raiz, "reset", "-q", "--hard", anterior)
    _git(raiz, "fetch", "-q", "origin")
    return anterior, nuevo


def _sh(tmp_path, raiz, cuerpo, funciones):
    """Corre `cuerpo` con las funciones del guion, `g` sobre el repo y un `systemctl` que anota lo que le piden."""
    destino = tmp_path / "systemd"
    destino.mkdir(exist_ok=True)
    registro = tmp_path / "systemctl.log"
    guion = tmp_path / "prueba.sh"
    guion.write_text(textwrap.dedent(f'''\
        REPO={raiz}
        g() {{ git -C "$REPO" "$@"; }}
        systemctl() {{ echo "systemctl $*" >> {registro}; }}
        export EXPE_SYSTEMD_DIR={destino}
        UNITS_DIR={destino}
        ''') + funciones + "\n" + cuerpo)
    r = subprocess.run(["sh", str(guion)], capture_output=True, text=True)
    return r, destino, registro


def test_una_unit_nueva_se_detecta_y_se_instala_prendiendo_solo_el_timer(tmp_path, repo):
    _publicar(repo, {"expe-nueva.service": "[Service]\nExecStart=/bin/true\n",
                     "expe-nueva.timer": "[Timer]\nOnCalendar=hourly\n"})
    # el commit nuevo trae los archivos en el disco, como después del `merge`
    _git(repo, "merge", "-q", "--ff-only", "origin/main")
    r, destino, registro = _sh(tmp_path, repo, "instalar_units expe-nueva.service expe-nueva.timer",
                               _funciones(DESPLEGAR))
    assert r.returncode == 0, r.stderr
    assert (destino / "expe-nueva.service").exists() and (destino / "expe-nueva.timer").exists()
    log = registro.read_text().splitlines()
    assert log[0] == "systemctl daemon-reload"
    assert "systemctl enable --now expe-nueva.timer" in log
    assert not any("enable --now expe-nueva.service" in l for l in log), "un .service suelto no se habilita"
    assert "systemctl list-timers expe-nueva.timer --no-pager" in log


def test_units_agregadas_lista_solo_los_archivos_nuevos(tmp_path, repo):
    _publicar(repo, {"expe-nueva.service": "x\n", "expe-nueva.timer": "y\n"})
    r, _, _ = _sh(tmp_path, repo, "units_agregadas", _funciones(DESPLEGAR))
    assert r.returncode == 0 and sorted(r.stdout.split()) == ["expe-nueva.service", "expe-nueva.timer"]


def test_sin_cambios_en_las_units_no_hay_nada_que_instalar(tmp_path, repo):
    _publicar(repo, {}, otros={"otra.txt": "algo\n"})      # un commit que no toca las units
    r, _, _ = _sh(tmp_path, repo, "units_agregadas", _funciones(DESPLEGAR))
    assert r.returncode == 0 and r.stdout.strip() == ""


def test_una_unit_modificada_frena_a_units_agregadas_pero_units_cambiadas_la_lista_como_M(tmp_path, repo):
    """B533 (26/10/2026): B520 modifica las 13 units que corren, y «a mano» eran 13 copias y un daemon-reload.
    `--con-units` pasa a reinstalar las modificadas; `units_agregadas` queda como estaba."""
    _publicar(repo, {"expe-viejo.service": "[Service]\nExecStart=/bin/false\n", "expe-nueva.timer": "y\n"})
    r, _, _ = _sh(tmp_path, repo, "units_agregadas", _funciones(DESPLEGAR))
    assert r.returncode == 1
    r, _, _ = _sh(tmp_path, repo, "units_cambiadas", _funciones(DESPLEGAR))
    assert r.returncode == 0
    assert sorted(r.stdout.strip().split("\n")) == ["expe-nueva.timer\tA", "expe-viejo.service\tM"]


def test_reinstalar_units_copia_recarga_y_no_reinicia_nada(tmp_path, repo):
    """Un `.service` modificado NO se reinicia acá: uno de timer se correría, y los de continuo los reinicia el
    despliegue más abajo. Un `.timer` modificado se reinicia SOLO SI CAMBIÓ SU `OnCalendar` (B612, 01/11/2026; antes
    ninguno, verificador B381 sobre 1e63760: los diez timers llevan `Persistent=true` y reiniciar uno con una corrida
    perdida dispara el servicio). Acá el timer es NUEVO en el destino, o sea que no hay calendario viejo que haya cambiado."""
    _publicar(repo, {"expe-viejo.service": "[Service]\nExecStart=/bin/false\n",
                     "expe-viejo.timer": "[Timer]\nOnCalendar=daily\n"})
    _git(repo, "merge", "-q", "--ff-only", "origin/main")
    r, destino, registro = _sh(tmp_path, repo, "reinstalar_units expe-viejo.service expe-viejo.timer",
                               _funciones(DESPLEGAR))
    assert r.returncode == 0, r.stderr
    assert (destino / "expe-viejo.service").read_text() == "[Service]\nExecStart=/bin/false\n"
    log = registro.read_text().splitlines()
    assert log == ["systemctl daemon-reload"], log
    assert "expe-viejo.timer no estaba instalado" in r.stdout and "no su calendario" not in r.stdout   # B623 punto 11
    assert all("Persistent=true" in l for l in open(RAIZ / "despliegue" / "systemd" / "expe-sender.timer").read().splitlines()
               if l.startswith("Persistent")), "no reiniciar uno que no cambió su calendario vale porque los timers son persistentes"


def test_volver_restaura_las_units_que_el_despliegue_modifico(tmp_path, repo):
    """B533 (verificador sobre 1e63760): deshacer B520 tiene que dejar las units como estaban, no las endurecidas
    con el código viejo. Se calculan antes del reset y se copian después, del disco ya vuelto."""
    anterior, nuevo = _publicar(repo, {"expe-viejo.service": "[Service]\nExecStart=/bin/false\n"})
    destino = tmp_path / "systemd"
    destino.mkdir()
    (destino / "expe-viejo.service").write_text("[Service]\nExecStart=/bin/false\n")   # la endurecida, instalada
    # el servidor está en `nuevo` y vuelve a `anterior`: después del reset el disco tiene la unit vieja
    _git(repo, "merge", "-q", "--ff-only", "origin/main")
    modificadas = _git(repo, "diff", "--name-only", "--diff-filter=M", anterior, nuevo, "--", "despliegue/systemd").stdout
    assert modificadas.strip().endswith("expe-viejo.service")
    _git(repo, "reset", "-q", "--hard", anterior)
    r, destino, registro = _sh(tmp_path, repo, "restaurar_units expe-viejo.service", _funciones(VOLVER))
    assert r.returncode == 0, r.stderr
    assert (destino / "expe-viejo.service").read_text() == "[Service]\nExecStart=/bin/true\n"
    assert registro.read_text().splitlines() == ["systemctl daemon-reload"]
    assert VOLVER.index("--diff-filter=M") < VOLVER.index('g reset -q --hard "$destino"') \
        < VOLVER.index("restaurar_units $modificadas") < VOLVER.index("systemctl restart expe-web expe-telegram")


def test_una_unit_borrada_frena(tmp_path, repo):
    _publicar(repo, {}, borrar=["expe-viejo.service"])
    r, _, _ = _sh(tmp_path, repo, "units_agregadas", _funciones(DESPLEGAR))
    assert r.returncode == 1
    # B533: también para `units_cambiadas`: sacar algo que corre se hace a mano
    r, _, _ = _sh(tmp_path, repo, "units_cambiadas", _funciones(DESPLEGAR))
    assert r.returncode == 1


def test_el_guion_exige_la_bandera_y_sigue_frenando_con_3_sin_ella():
    """El flujo entero necesita el servidor; lo que se mira es que el freno sin bandera siga y que la
    instalación vaya DESPUÉS del merge (con el código viejo la unit nueva fallaría)."""
    assert '--con-units) con_units=si ;;' in DESPLEGAR
    freno = DESPLEGAR[DESPLEGAR.index('if ! g diff --quiet HEAD origin/main -- despliegue/systemd; then'):]
    assert 'if [ "$con_units" = no ]; then' in freno[:300]
    assert freno[:700].count("exit 3") >= 2
    assert DESPLEGAR.index("g merge -q --ff-only origin/main") < DESPLEGAR.index("instalar_units $units_nuevas")
    # B533: las modificadas se reinstalan después del merge y ANTES del reinicio de web y telegram, que así toman la unit nueva
    assert DESPLEGAR.index("instalar_units $units_nuevas") < DESPLEGAR.index("reinstalar_units $units_modificadas") \
        < DESPLEGAR.index("systemctl restart expe-web expe-telegram")


def test_volver_saca_la_unit_que_el_commit_viejo_no_tiene_y_deja_las_demas(tmp_path, repo):
    destino = tmp_path / "systemd"
    destino.mkdir()
    (destino / "expe-nueva.timer").write_text("t\n")
    (destino / "expe-nueva.service").write_text("s\n")
    (destino / "expe-viejo.service").write_text("v\n")      # no la agregó este despliegue: se queda
    r, destino, registro = _sh(tmp_path, repo, "sacar_units expe-nueva.timer expe-nueva.service",
                               _funciones(VOLVER))
    assert r.returncode == 0, r.stderr
    assert not (destino / "expe-nueva.timer").exists() and not (destino / "expe-nueva.service").exists()
    assert (destino / "expe-viejo.service").exists()
    log = registro.read_text().splitlines()
    assert "systemctl disable --now expe-nueva.timer" in log
    assert log[-1] == "systemctl daemon-reload"


def test_volver_calcula_lo_agregado_antes_del_reset():
    assert VOLVER.index("--diff-filter=A") < VOLVER.index('g reset -q --hard "$destino"')
    assert 'sacar_units $agregadas' in VOLVER


def test_una_unit_nueva_marcada_no_habilitar_se_instala_pero_no_se_prende(tmp_path, repo):
    """B567 (28/10/2026): el cuarto despliegue habilitó `expe-dump.timer` sin la credencial del remoto."""
    _publicar(repo, {"expe-dump.service": "[Service]\nExecStart=/bin/true\n",
                     "expe-dump.timer": "# expe: no-habilitar (B567)\n[Timer]\nOnCalendar=daily\n",
                     "expe-otra.timer": "[Timer]\nOnCalendar=hourly\n"})
    _git(repo, "merge", "-q", "--ff-only", "origin/main")
    r, destino, registro = _sh(tmp_path, repo, "instalar_units expe-dump.service expe-dump.timer expe-otra.timer",
                               _funciones(DESPLEGAR))
    assert r.returncode == 0, r.stderr
    assert (destino / "expe-dump.timer").exists(), "se copia igual"
    log = registro.read_text().splitlines()
    assert "systemctl daemon-reload" in log
    assert "systemctl enable --now expe-dump.timer" not in log
    assert "systemctl enable --now expe-otra.timer" in log, "la que no lleva la marca se prende como siempre"
    assert "instalada sin habilitar: expe-dump.timer" in r.stdout


def test_expe_dump_timer_lleva_la_marca_de_no_habilitar():
    texto = (RAIZ / "despliegue" / "systemd" / "expe-dump.timer").read_text()
    assert any(l.startswith("# expe: no-habilitar") for l in texto.splitlines())
