"""`despliegue/podar_respaldos.sh` (D1, 21/10/2026): las copias de la base se guardan
15 días, con fechas inventadas y sin tocar ningún directorio real."""
import os
import pathlib
import subprocess
import time

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PODAR = RAIZ / "despliegue" / "podar_respaldos.sh"
SANA = "\n".join(f"CREATE TABLE t{i} ();" for i in range(20)) + "\n"


def _copia(carpeta, nombre, dias, contenido=SANA):
    f = carpeta / nombre
    f.write_text(contenido)
    t = time.time() - dias * 86400 - 3600
    os.utime(f, (t, t))
    return f


def _podar(carpeta, dias=15, dueno=None):
    env = dict(os.environ)
    if dueno:
        env["PODA_DUENO"] = dueno
    return subprocess.run(["sh", str(PODAR), str(carpeta), str(dias)],
                          capture_output=True, text=True, env=env)


def test_se_borran_las_de_16_dias_y_quedan_las_de_14(tmp_path):
    vieja = _copia(tmp_path, "expe-20261005-100000.sql", 16)
    justa = _copia(tmp_path, "expe-20261006-100000.sql", 15)
    joven = _copia(tmp_path, "expe-20261007-100000.sql", 14)
    nueva = _copia(tmp_path, "expe-20261021-100000.sql", 0)
    r = _podar(tmp_path)
    assert r.returncode == 0, r.stderr
    assert not vieja.exists()
    assert justa.exists() and joven.exists() and nueva.exists()
    assert "1 copia(s)" in r.stdout


def test_nunca_se_borra_la_unica_copia_aunque_sea_vieja(tmp_path):
    unica = _copia(tmp_path, "expe-20260901-100000.sql", 50)
    r = _podar(tmp_path)
    assert r.returncode == 0 and unica.exists()


def test_si_la_mas_nueva_no_se_lee_no_se_borra_ninguna(tmp_path):
    vieja = _copia(tmp_path, "expe-20261001-100000.sql", 20)
    rota = _copia(tmp_path, "expe-20261021-100000.sql", 0, contenido="CREATE TABLE a ();\n")
    r = _podar(tmp_path)
    assert r.returncode == 1 and "no se lee bien" in r.stderr
    assert vieja.exists() and rota.exists()


def test_solo_toca_las_copias_de_la_base(tmp_path):
    ajena = _copia(tmp_path, "otra-cosa.txt", 100)
    _copia(tmp_path, "expe-20261021-100000.sql", 0)
    assert _podar(tmp_path).returncode == 0
    assert ajena.exists()


def test_sin_directorio_o_sin_copias_no_falla(tmp_path):
    assert _podar(tmp_path / "no-existe").returncode == 0
    assert _podar(tmp_path).returncode == 0


def test_desplegar_poda_despues_de_un_despliegue_sano_y_no_antes():
    s = (RAIZ / "despliegue" / "desplegar.sh").read_text()
    poda = s.index("podar_respaldos.sh")
    assert poda > s.index("puerta_salud.py"), "la poda va después de la puerta de salud"
    assert poda < s.index('echo "desplegado:'), "y antes de dar por desplegado, sin frenarlo"
    assert '"$RESPALDOS" 15' in s


def test_con_barra_final_en_el_directorio_tampoco_borra_la_mas_nueva(tmp_path):
    """El verificador: `ls` y `find` escriben distinto la ruta si el
    directorio termina en `/`, y la guarda comparaba cadenas."""
    nueva = _copia(tmp_path, "expe-20260901-100000.sql", 50)
    for dir_ in (str(tmp_path) + "/", str(tmp_path) + "//"):
        assert _podar(dir_).returncode == 0
        assert nueva.exists()


# --- «la más nueva» es la de fecha más nueva, no la de nombre más grande --------

def test_con_nombres_de_dos_familias_la_mas_nueva_es_la_de_fecha(tmp_path):
    """Medido en el servidor: `expe-antes-b210-20260921-...` (del 21/09) ordena DESPUÉS de `expe-2026102...` por nombre
    y la poda la tomaba por «la más nueva»."""
    vieja_a_mano = _copia(tmp_path, "expe-antes-b210-20260921-134449.sql", 32)
    de_hoy = _copia(tmp_path, "expe-20261023-134512.sql", 0)
    r = _podar(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "la más nueva: expe-20261023-134512.sql" in r.stdout, r.stdout
    assert not vieja_a_mano.exists() and de_hoy.exists()


def test_la_guarda_de_lectura_mira_la_copia_verdaderamente_nueva(tmp_path):
    """Con el orden por nombre la guarda leía la copia vieja y daba el visto bueno a una nueva rota."""
    vieja = _copia(tmp_path, "expe-antes-b210-20260921-134449.sql", 32)
    rota_nueva = _copia(tmp_path, "expe-20261023-134512.sql", 0, contenido="CREATE TABLE a ();\n")
    r = _podar(tmp_path)
    assert r.returncode == 1 and "no se lee bien" in r.stderr
    assert vieja.exists() and rota_nueva.exists()


def test_si_todas_son_viejas_se_conserva_la_de_fecha_mas_nueva_aunque_su_nombre_ordene_primero(tmp_path):
    mas_vieja = _copia(tmp_path, "expe-antes-b210-20260921-134449.sql", 40)
    mas_nueva = _copia(tmp_path, "expe-20261001-100000.sql", 20)
    _podar(tmp_path)
    assert mas_nueva.exists() and not mas_vieja.exists()


# --- «otro dueño» es otro que el dueño del directorio, no otro que quien corre --------

def test_el_dueno_esperado_es_el_del_directorio_y_no_quien_corre(tmp_path):
    """En el servidor corre root y las copias son de `postgres`: con `id -un` las doce quedaban «aparte» y nada se borraba.
    Acá el dueño del directorio es otro que quien corre (PODA_DUENO): las copias de quien corre son ajenas y no se tocan."""
    vieja = _copia(tmp_path, "expe-20261005-100000.sql", 20)
    _copia(tmp_path, "expe-20261021-100000.sql", 0)
    # OTRO DUEÑO QUE QUIEN CORRE, que exista: `find -user` rechaza un usuario inexistente. Si la suite corriera como root, «root» sería el mismo y el test
    # no probaría nada: se elige otro.
    otro = "root" if os.getuid() != 0 else "nobody"
    r = _podar(tmp_path, dueno=otro)
    assert r.returncode == 0, r.stderr
    assert vieja.exists()
    assert "aparte, sin tocar: expe-20261005-100000.sql" in r.stdout, r.stdout


def test_las_del_dueno_del_directorio_se_podan_sin_inyectar_nada(tmp_path):
    vieja = _copia(tmp_path, "expe-20261005-100000.sql", 20)
    _copia(tmp_path, "expe-20261021-100000.sql", 0)
    r = _podar(tmp_path)
    assert r.returncode == 0, r.stderr
    assert not vieja.exists() and "aparte" not in r.stdout, r.stdout


def test_las_copias_hechas_a_mano_tambien_se_borran_a_los_15_dias(tmp_path):
    viejas = [_copia(tmp_path, n, 90) for n in ("antes-008-inventada.sql", "antes-inventada.dump")]
    joven = _copia(tmp_path, "antes-reciente.dump", 3)
    _copia(tmp_path, "expe-20261021-100000.sql", 0)
    assert _podar(tmp_path).returncode == 0
    assert not any(f.exists() for f in viejas) and joven.exists()


def test_la_tarea_diaria_poda_a_los_15_dias():
    unidades = RAIZ / "despliegue" / "systemd"
    assert "podar_respaldos.sh /var/lib/postgresql/respaldos 15" in (unidades / "expe-podar.service").read_text()
    assert "OnCalendar=*-*-* 04:15:00" in (unidades / "expe-podar.timer").read_text()
