"""El despliegue le pregunta a la base si las migraciones están aplicadas, sin creerle a quien lo corre."""

import os
import pathlib

import psycopg
import pytest

import bases
import esquema

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUION = (RAIZ / "despliegue" / "desplegar.sh").read_text()

BASE = bases.propia_de_la_carpeta("desplegar")
DSN = f"postgresql:///{BASE}"


def test_la_bandera_sola_ya_no_alcanza():
    """El freno tiene que consultar la base, no solo mirar la bandera."""
    assert "faltan = esquema.faltan_en(sys.argv[2])" in GUION and "faltan_en" in GUION, (
        "con --migraciones-aplicadas el script tiene que preguntarle a la base")
    # Y la consulta corre contra el CÓDIGO QUE VIENE, no contra el desplegado: las migraciones nuevas todavía no están
    # en el árbol. ENTERO: la lista de archivos se quedó corta en producción (lo sostiene
    # `test_el_chequeo_corre_con_SOLO_lo_que_el_guion_extrae`).
    assert 'extraer_lo_que_viene "$TMPMIG"' in GUION


def test_si_la_base_dice_que_no_el_despliegue_no_sigue():
    """La salida del chequeo decide, y el mensaje dice qué hacer."""
    assert 'dijiste --migraciones-aplicadas y la base dice que no' in GUION
    i = GUION.index("dijiste --migraciones-aplicadas")
    assert "exit 3" in GUION[i:i + 400]


def test_el_freno_sin_bandera_dice_como_seguir():
    """Un freno que no dice la salida se termina salteando a mano."""
    assert "--migraciones-aplicadas, y el script le" in GUION


@pytest.fixture
def base_a_medio_migrar():
    assert bases.es_base_de_prueba(DSN)
    try:
        admin = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres")
    with admin:
        admin.execute(f'drop database if exists "{BASE}"')
        admin.execute(f'create database "{BASE}"')
        try:
            with psycopg.connect(DSN) as conn:
                with open(RAIZ / "db" / "schema.sql") as f:
                    conn.execute(f.read())
                conn.execute("alter table edictos_seguimientos drop column solo_busqueda")
                conn.commit()
            yield DSN
        finally:
            admin.execute(f'drop database if exists "{BASE}"')


def test_faltan_en_mira_el_directorio_que_se_le_dice(base_a_medio_migrar):
    """Es lo que el despliegue necesita: las migraciones del commit que VIENE."""
    faltan = esquema.faltan_en(RAIZ / "db" / "migraciones", base_a_medio_migrar)
    assert faltan == ["013_busqueda_sin_seguimiento"]


def test_y_deja_el_directorio_como_estaba(base_a_medio_migrar, tmp_path):
    """El chequeo restaura `esquema.DIRECTORIO`; se prueba con un directorio distinto del suyo."""
    otro = tmp_path / "migraciones"
    otro.mkdir()
    # Vacío: lo que se verifica es dónde queda el global, no qué
    # encontró. Sin migraciones, `faltan_en` devuelve la lista vacía.
    antes = esquema.DIRECTORIO
    assert otro != antes

    esquema.faltan_en(otro, base_a_medio_migrar)
    assert esquema.DIRECTORIO == antes

    # Y también si lanza.
    with pytest.raises(psycopg.Error):
        esquema.faltan_en(otro, "postgresql:///no_existe_expe")
    assert esquema.DIRECTORIO == antes


def test_sin_base_lanza_y_no_dice_que_esta_todo_bien():
    """No poder preguntar NO se puede leer como que está todo aplicado.

    Es la diferencia con el control de arranque, que ahí sí deja seguir: un
    despliegue que sigue porque la verificación no pudo correr es la
    verificación que dice OK sin verificar nada (14.3).
    """
    with pytest.raises(psycopg.Error):
        esquema.faltan_en(RAIZ / "db" / "migraciones", "postgresql:///no_existe_expe")


# --- El primer despliegue que usó esto --------------------------

import subprocess


def _decidir(codigo):
    """Corre DE VERDAD el tramo del guion que decide, con `codigo` como salida
    del chequeo. Lo que devuelve es lo que pasó: si siguió, y qué dijo.

    Se corre el tramo y no se busca su texto, porque el error no estaba en el texto: las dos salidas estaban
    escritas y bien, y el guion elegía la equivocada. Un test que busca la cadena en el archivo habría pasado igual
    (14.3, un test que verifica cómo se declara algo)."""
    i = GUION.index("    verificado=$?")
    j = GUION.index("    fi", GUION.index('elif [ "$verificado" != 0 ]'))
    tramo = GUION[i:j + len("    fi")].replace("verificado=$?", f"verificado={codigo}", 1)
    r = subprocess.run(["sh", "-c", tramo + "\necho SIGUE"],
                       capture_output=True, text=True)
    return r.returncode, "SIGUE" in r.stdout, r.stderr


def test_si_la_base_tiene_todo_el_despliegue_sigue():
    codigo, siguio, _ = _decidir(0)
    assert siguio and codigo == 0


def test_si_faltan_migraciones_frena_y_dice_que_faltan():
    codigo, siguio, dijo = _decidir(3)
    assert not siguio and codigo == 3
    assert "la base dice que no" in dijo


def test_si_no_se_pudo_preguntar_frena_y_NO_dice_que_faltan():
    """Si no se pudo preguntar, frena y dice por qué, sin afirmar que faltan migraciones."""
    codigo, siguio, dijo = _decidir(1)
    assert not siguio and codigo == 3, "sin poder preguntar, no se sigue"
    assert "la base dice que no" not in dijo, "no puede decir que faltan: no se sabe"
    assert "no se pudo preguntarle a la base" in dijo


def test_el_directorio_que_se_consulta_es_legible_por_quien_pregunta():
    """EL `chmod` VA ENTRE LA EXTRACCIÓN Y LA PREGUNTA.

    LO QUE ESTE TEST NO CUBRE, y es lo que falló: que `expe` pueda leer
    verdad. Eso pide dos usuarios y `sudo`, y acá corre uno solo. Por eso el
    caso de arriba existe aparte: si el permiso vuelve a faltar, el guion por lo
    menos dice la verdad sobre lo que pasó.
    """
    extrae = GUION.index('extraer_lo_que_viene "$TMPMIG"')
    permiso = GUION.index('chmod -R a+rX "$TMPMIG"')
    pregunta = GUION.index('sudo -u expe env DATABASE_URL')
    assert extrae < permiso < pregunta


@pytest.fixture
def base_completa():
    """Una base con TODAS las migraciones: `db/schema.sql` deja el mismo
    esquema que aplicarlas."""
    nombre = bases.propia_de_la_carpeta("desplegar_completa")
    dsn = f"postgresql:///{nombre}"
    assert bases.es_base_de_prueba(dsn)
    try:
        admin = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres")
    with admin:
        admin.execute(f'drop database if exists "{nombre}"')
        admin.execute(f'create database "{nombre}"')
        try:
            with psycopg.connect(dsn) as conn:
                with open(RAIZ / "db" / "schema.sql") as f:
                    conn.execute(f.read())
                conn.commit()
            yield dsn
        finally:
            admin.execute(f'drop database if exists "{nombre}"')


def test_el_chequeo_corre_con_SOLO_lo_que_el_guion_extrae(tmp_path, base_completa):
    """El chequeo corre con solo lo que el guion extrae (la línea se lee del guion) y con `-I`, como en el servidor. No cubre
    permisos entre usuarios.
    """
    import sys

    # La línea es la de `archivo_lo_que_viene`, que extrae sin `informes/`, `docs/` ni `tests/`; el chequeo de abajo
    # extrae con `extraer_lo_que_viene "$TMPMIG"`, que la usa.
    assert 'extraer_lo_que_viene "$TMPMIG"' in GUION
    funcion = GUION[GUION.index("archivo_lo_que_viene() {"):]
    linea = next(x for x in funcion.splitlines() if "g archive origin/main" in x)
    rutas = linea.split("g archive origin/main", 1)[1].split("|", 1)[0].split()
    # Se copian los archivos versionados con el contenido del árbol de trabajo, para probar un cambio de migraciones antes del
    # commit.
    copiar = (f'git -C "{RAIZ}" ls-files -z {" ".join(rutas)}'
              f' | tar -c -C "{RAIZ}" --null -T - | tar -x -C "{tmp_path}"')
    subprocess.run(copiar, shell=True, check=True)

    i = GUION.index("-c '\nimport sys")
    bloque = GUION[i + len("-c '"):GUION.index("\n' \"$TMPMIG\"", i)]
    r = subprocess.run([sys.executable, "-I", "-c", bloque,
                        str(tmp_path), str(tmp_path / "db" / "migraciones")],
                       env={"DATABASE_URL": base_completa, "PATH": "/usr/bin:/bin",
                            # LAS COORDENADAS DE CONEXIÓN SE PASAN.
                            # El entorno vacío es intencional (reproduce el servidor y
                            # el `-I` protege el path de Python), pero sin `PGHOST`,
                            # `PGUSER` y compañía la conexión cae al socket por defecto,
                            # y en un runner con Postgres por TCP el test falla con
                            # «database does not exist» sobre un servidor que no es.
                            # Lo destapó ensayar el CI contra un Postgres vacío.
                            **{k: v for k, v in os.environ.items() if k.startswith("PG")}},
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "la base tiene todas las migraciones" in r.stdout


# --- El freno de dependencias, que no tenía salida --

def _freno_dependencias(cambio, bandera):
    """Corre DE VERDAD el tramo que frena por dependencias.

    `cambio` es qué contesta el diff de `requirements.txt` (1 = cambió) y
    `bandera` es si se pasó `--dependencias-instaladas`. Se corre el tramo y no
    se busca su texto, por lo mismo que `_decidir` de arriba: el error estaba en
    lo que el guion HACÍA, no en lo que decía.
    """
    i = GUION.index("if ! g diff --quiet HEAD origin/main -- requirements.txt")
    j = GUION.index("\nfi", i) + len("\nfi")
    tramo = (f"g() {{ return {cambio}; }}\n"
             f"REPO=/opt/expe\n"
             f"dependencias_instaladas={bandera}\n"
             + GUION[i:j] + "\necho SIGUE")
    r = subprocess.run(["sh", "-c", tramo], capture_output=True, text=True)
    return r.returncode, "SIGUE" in r.stdout, r.stderr


def test_si_trae_dependencias_nuevas_frena():
    codigo, siguio, dijo = _freno_dependencias(cambio=1, bandera="no")
    assert not siguio and codigo == 6
    assert "trae dependencias nuevas" in dijo


def test_con_la_bandera_de_instaladas_sigue():
    """Con la bandera de dependencias instaladas, el despliegue sigue: el diff no cambia hasta el merge."""
    codigo, siguio, dijo = _freno_dependencias(cambio=1, bandera="si")
    assert siguio and codigo == 0, "con la bandera tiene que seguir"
    assert "trae dependencias nuevas" not in dijo


def test_el_mensaje_no_manda_a_repetir_el_comando_que_acaba_de_frenar():
    _, _, dijo = _freno_dependencias(cambio=1, bandera="no")
    assert "volvé a correr esto" not in dijo, (
        "repetir el comando frena igual: el diff no cambia por instalar")
    assert "--dependencias-instaladas" in dijo, (
        "el mensaje tiene que decir cómo seguir, y la salida es la bandera")


def test_sin_dependencias_nuevas_no_frena_ni_con_bandera_ni_sin_ella():
    for bandera in ("no", "si"):
        codigo, siguio, _ = _freno_dependencias(cambio=0, bandera=bandera)
        assert siguio and codigo == 0, bandera


# --- La autocopia no va a /tmp ---------------------

def _autocopia(guion, nombre, repo, destino, mutado=False, tope=10):
    """Corre el tramo que se copia y sigue desde la copia, con `cwd` en `tmp_path`, y devuelve (código, archivo ejecutado)."""
    texto = (RAIZ / "despliegue" / guion).read_text()
    i = texto.index('case "$0" in')
    j = texto.index("esac", i) + len("esac")
    tramo = texto[i:j]
    if mutado:
        # LA MUTACIÓN DEL CATÁLOGO, que es la que deja el bucle de `exec`.
        tramo = tramo.replace('exec sh "$COPIA"', 'exec sh "$0"')
    falso = repo / "despliegue" / guion
    falso.parent.mkdir(parents=True, exist_ok=True)
    # El guion de juguete: el mismo `case`, y después dice qué archivo corre.
    falso.write_text(f'REPO={repo}\n' + tramo + '\necho "CORRE $0"\n')
    # EL TOPE NO ES PRECAUCIÓN, ES LO QUE HACE QUE LA MUTACIÓN DÉ ROJO
    # (15/10/2026, y costó seis horas de un cierre). Con `exec sh "$0"` en vez
    # de `exec sh "$COPIA"` el guion de juguete **vuelve a entrar en el mismo
    # `case` y se re-ejecuta para siempre**: sin tope, el test no falla, se
    # cuelga, y un cuelgue no es un rojo (el harness lo leería como que la
    # mutación la agarró el test (ver `verificar.Colgado`)).
    try:
        r = subprocess.run(["sh", str(falso)], capture_output=True, text=True,
                           timeout=tope, cwd=str(repo),
                           env={**os.environ, "EXPE_COPIA_DIR": str(destino)})
    except subprocess.TimeoutExpired:
        return None, "SE COLGÓ: el guion se re-ejecuta a sí mismo", ""
    return r.returncode, r.stdout.strip(), r.stderr


def test_el_guion_sigue_desde_una_copia_y_no_desde_el_repo(tmp_path):
    """La copia tiene que existir: el archivo vive en el repo que va a cambiar.

    Sin ella, el merge le cambia el script por debajo mientras `sh` lo lee de a
    partes y se ejecuta media versión de cada uno.
    """
    destino = tmp_path / "copias"; destino.mkdir()
    for guion, nombre in (("desplegar.sh", "desplegar"), ("volver.sh", "volver")):
        repo = tmp_path / f"repo-{nombre}"
        codigo, dijo, err = _autocopia(guion, nombre, repo, destino)
        assert codigo is not None, (
            f"{guion} {dijo}: tiene que seguir desde LA COPIA, no desde `$0`, "
            "o entra en un bucle de exec sobre sí mismo")
        assert codigo == 0, f"{guion}: {err}"
        assert str(destino) in dijo, (
            f"{guion} tiene que seguir desde la copia, y corrió {dijo!r}")
        assert str(repo) not in dijo, f"{guion} siguió desde el repo"


def test_la_copia_que_root_ejecuta_no_sale_de_un_directorio_de_todos():
    """La copia que root ejecuta no sale de un directorio escribible por todos, como `/tmp` con nombre fijo. Es una aserción sobre
    el texto porque en la Mac no se puede mirar `/run`.
    """
    for guion in ("desplegar.sh", "volver.sh"):
        texto = (RAIZ / "despliegue" / guion).read_text()
        i = texto.index('case "$0" in')
        tramo = texto[i:texto.index("esac", i)]
        assert "/tmp" not in tramo, (
            f"{guion}: la copia que root ejecuta no sale de /tmp")
        assert "mktemp" in tramo, (
            f"{guion}: un nombre fijo se puede dejar preparado; va mktemp")
        assert ':-/run}' in tramo, (
            f"{guion}: el destino por defecto es /run, que es de root y es tmpfs")


def test_el_guion_de_juguete_no_deja_nada_en_la_raiz_del_repo(tmp_path):
    """El guion de juguete no deja nada en la raíz del repo, con y sin mutación."""
    antes = set(os.listdir(RAIZ))
    destino = tmp_path / "copias"
    destino.mkdir()
    for mutado in (False, True):
        repo = tmp_path / ("repo-mutado" if mutado else "repo-sano")
        _autocopia("desplegar.sh", "desplegar", repo, destino,
                   mutado=mutado, tope=3)
        nuevos = set(os.listdir(RAIZ)) - antes
        if os.environ.get("PYTEST_XDIST_WORKER"):
            # Con otros workers corriendo, otro test puede crear un archivo en la raíz a la vez; acá solo importa lo que dejaría este guion
            nuevos = {n for n in nuevos if n.endswith(".sh") or n.startswith("desplegar")}
        assert not nuevos, (
            f"con mutado={mutado} el guion dejó {sorted(nuevos)} en la raíz")


# --- La copia de /run se borra al salir -------------------------------------

def _correr_arranque(guion, repo, destino, cuerpo_despues="", salir_con=0):
    """Corre DE VERDAD el arranque del guion (el `case` de la copia + la limpieza) y después `cuerpo_despues`."""
    texto = (RAIZ / "despliegue" / guion).read_text()
    i = texto.index('case "$0" in')
    j = texto.index("# COPIA-LIMPIEZA-FIN")
    falso = repo / "despliegue" / guion
    falso.parent.mkdir(parents=True, exist_ok=True)
    falso.write_text(f'REPO={repo}\n' + texto[i:j] + f'\necho "CORRE $0"\n{cuerpo_despues}\nexit {salir_con}\n')
    r = subprocess.run(["sh", str(falso)], capture_output=True, text=True, timeout=30, cwd=str(repo),
                       env={**os.environ, "EXPE_COPIA_DIR": str(destino)})
    return r


@pytest.mark.parametrize("guion", ["desplegar.sh", "volver.sh"])
def test_la_copia_se_borra_al_salir_sea_cual_sea_el_codigo(tmp_path, guion):
    for salir_con in (0, 3):
        destino = tmp_path / f"copias{salir_con}"
        destino.mkdir()
        repo = tmp_path / f"repo{salir_con}"
        r = _correr_arranque(guion, repo, destino, salir_con=salir_con)
        assert r.returncode == salir_con, r.stderr
        assert str(destino) in r.stdout, "siguió desde la copia"
        assert list(destino.iterdir()) == [], f"quedó la copia de {guion} (salida {salir_con}): {list(destino.iterdir())}"


@pytest.mark.parametrize("guion", ["desplegar.sh", "volver.sh"])
def test_la_copia_existe_mientras_el_guion_corre(tmp_path, guion):
    """No se borra al arrancar sino al salir: `sh` lee el archivo de a partes mientras corre."""
    destino = tmp_path / "copias"
    destino.mkdir()
    r = _correr_arranque(guion, tmp_path / "repo", destino, cuerpo_despues=f'ls "{destino}" | wc -l')
    assert r.stdout.strip().splitlines()[-1].strip() == "1"
    assert list(destino.iterdir()) == []


def test_un_guion_hijo_no_hereda_la_ruta_de_la_copia_del_padre(tmp_path):
    """Si el hijo la heredara, al salir borraría la copia del padre mientras el padre sigue corriendo."""
    destino = tmp_path / "copias"
    destino.mkdir()
    r = _correr_arranque("desplegar.sh", tmp_path / "repo", destino,
                         cuerpo_despues='echo "HEREDA=${EXPE_COPIA_PROPIA:-vacio}"')
    assert "HEREDA=vacio" in r.stdout


def test_desplegar_no_tiene_un_segundo_trap_que_pise_al_de_la_copia():
    """Un segundo `trap ... EXIT` reemplaza al primero: el de `$TMPMIG` pisaba la limpieza de la copia."""
    texto = (RAIZ / "despliegue" / "desplegar.sh").read_text()
    codigo = [l for l in texto.splitlines() if l.strip().startswith("trap ")]
    assert codigo == ["trap limpiar_al_salir EXIT"], codigo
