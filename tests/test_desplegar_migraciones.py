"""El despliegue le pregunta a la BASE si las migraciones están aplicadas (B134).

Hasta el 20/09/2026, `--migraciones-aplicadas` era una afirmación de quien
corre el script y el script le creía. Eso es lo que el ítem dice que no vale:
**una opción que saltee el chequeo sin nombrar nada sería el `--no-verify` del
despliegue**. Una migración que se creyó aplicada y no lo está deja el código
nuevo pidiéndole a la base algo que no está, y el síntoma aparece lejos: un 500
en la página o un bot que no contesta (14.7).

LO QUE LO DESTRABÓ fue B143: desde que cada migración declara la consulta que
prueba que está aplicada, la pregunta tiene respuesta en la base y no hace
falta ni una tabla de migraciones ni creerle a nadie.
"""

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
    # Y la consulta corre contra el CÓDIGO QUE VIENE, no contra el desplegado:
    # las migraciones nuevas todavía no están en el árbol. ENTERO desde el
    # 20/09/2026: la lista de archivos se quedó corta en producción (lo
    # sostiene `test_el_chequeo_corre_con_SOLO_lo_que_el_guion_extrae`).
    assert 'extraer_lo_que_viene "$TMPMIG"' in GUION


def test_si_la_base_dice_que_no_el_despliegue_no_sigue():
    """La salida del chequeo decide, y el mensaje dice qué hacer."""
    assert 'dijiste --migraciones-aplicadas y la base dice que no' in GUION
    i = GUION.index("dijiste --migraciones-aplicadas")
    assert "exit 3" in GUION[i:i + 400]


def test_el_freno_sin_bandera_dice_como_seguir():
    """Un freno que no dice la salida se termina salteando a mano (B134)."""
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
    """Toca un global: si lo dejara movido, el arranque miraría el lugar
    equivocado y diría que no falta ninguna.

    CON UN DIRECTORIO DISTINTO DEL SUYO, y eso es lo único que hace al test
    capaz de fallar. La primera versión le pasaba `db/migraciones`, que es
    **el mismo que ya tiene** `esquema.DIRECTORIO`: no restaurarlo dejaba el
    global con el mismo valor y la aserción daba verde igual. Es el caso que se
    lee igual dado vuelta (14.3), adentro del test que verifica la
    restauración. Lo destapó la mutación, no leerlo.
    """
    otro = tmp_path / "migraciones"
    otro.mkdir()
    # Vacío a propósito: lo que se verifica es dónde queda el global, no qué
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


# --- el primer despliegue que usó esto (20/09/2026) --------------------------

import subprocess


def _decidir(codigo):
    """Corre DE VERDAD el tramo del guion que decide, con `codigo` como salida
    del chequeo. Lo que devuelve es lo que pasó: si siguió, y qué dijo.

    Se corre el tramo y no se busca su texto, porque el error del 20/09/2026 no
    estaba en el texto: las dos salidas estaban escritas y bien, y el guion
    elegía la equivocada. Un test que busca la cadena en el archivo habría
    pasado igual (14.3, un test que verifica cómo se declara algo).
    """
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
    """EL CASO DEL 20/09/2026, EN PRODUCCIÓN, CON LA BASE YA MIGRADA.

    `mktemp -d` crea el directorio en 700 y dueño root, el chequeo corre como
    `sudo -u expe`, y `import esquema` falló. El guion sacaba cualquier error
    por la misma puerta que "faltan migraciones", y dijo «la base dice que no»
    **con las dos columnas puestas**. Quien lo lee va a aplicar migraciones que
    ya están, o a buscar un problema de la base que no existe (14.5, un mismo
    texto para dos estados).

    Frenar sigue siendo lo correcto —no se sabe, y un despliegue que sigue sin
    saber es la verificación que dice OK sin verificar nada—; lo que cambia es
    que diga la verdad sobre por qué.
    """
    codigo, siguio, dijo = _decidir(1)
    assert not siguio and codigo == 3, "sin poder preguntar, no se sigue"
    assert "la base dice que no" not in dijo, "no puede decir que faltan: no se sabe"
    assert "no se pudo preguntarle a la base" in dijo


def test_el_directorio_que_se_consulta_es_legible_por_quien_pregunta():
    """EL `chmod` VA ENTRE LA EXTRACCIÓN Y LA PREGUNTA.

    LO QUE ESTE TEST NO CUBRE, y es lo que falló: que `expe` pueda leer de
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
    esquema que aplicarlas (B143)."""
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
    """EL ENTORNO DEL DESPLIEGUE, REPRODUCIDO, que es lo que les faltó a todos
    los tests de arriba (20/09/2026).

    En producción el chequeo cayó dos veces seguidas, y ninguna la podía ver un
    test que corre con el repo entero en el path: primero un permiso, después
    `No module named 'worker'`, porque para leer la declaración de la 001
    `esquema` la importa entera y la 001 importa `worker.reglas` al tope. El
    guion extraía `db esquema.py bases.py` y nada más.

    ACÁ SE EXTRAE EXACTAMENTE LO QUE EL GUION EXTRAE —la línea se lee del
    guion, no se copia— y el chequeo corre en un proceso con `-I`, que no pone
    el repo en el path: lo único que ve es el directorio extraído, como en el
    servidor. Si la extracción se queda corta, este test se pone rojo.

    LO QUE NO CUBRE: el permiso entre usuarios, que pide `sudo`. Ese lo cubre
    `test_si_no_se_pudo_preguntar_frena_y_NO_dice_que_faltan` del lado del
    mensaje.
    """
    import sys

    # Desde B1313 (12/12/2026) la línea es la de `archivo_lo_que_viene`, que extrae sin `informes/`, `docs/` ni `tests/`;
    # el chequeo de abajo extrae con `extraer_lo_que_viene "$TMPMIG"`, que la usa.
    assert 'extraer_lo_que_viene "$TMPMIG"' in GUION
    funcion = GUION[GUION.index("archivo_lo_que_viene() {"):]
    linea = next(x for x in funcion.splitlines() if "g archive origin/main" in x)
    rutas = linea.split("g archive origin/main", 1)[1].split("|", 1)[0].split()
    # SE COPIA DEL ÁRBOL DE TRABAJO Y NO DE `HEAD` (05/10/2026). Era
    # `git archive HEAD`, y el esquema de `base_completa` sale del árbol: dos
    # fuentes distintas para el mismo hecho (14.4), que daban igual mientras no
    # cambiara ninguna migración de lugar. **Al mover la 022 de `espera/` al
    # directorio, el test se puso rojo sobre un árbol correcto** —HEAD todavía
    # tenía la 018 adentro— así que un cambio de migraciones no se podía
    # verificar antes de commitearlo, que es justo cuando hace falta.
    #
    # LO QUE EL TEST VERIFICA NO CAMBIA: qué RUTAS pide el guion, que es lo que
    # se queda corto. De qué ref las saca el servidor es otra cosa.
    #
    # `ls-files` DICE QUÉ Y EL ÁRBOL PONE EL CONTENIDO: lo versionado, con lo
    # que hay escrito ahora. Sin `ls-files` habría que copiar el directorio
    # entero, que acá trae `.venv` y `local/`.
    copiar = (f'git -C "{RAIZ}" ls-files -z {" ".join(rutas)}'
              f' | tar -c -C "{RAIZ}" --null -T - | tar -x -C "{tmp_path}"')
    subprocess.run(copiar, shell=True, check=True)

    i = GUION.index("-c '\nimport sys")
    bloque = GUION[i + len("-c '"):GUION.index("\n' \"$TMPMIG\"", i)]
    r = subprocess.run([sys.executable, "-I", "-c", bloque,
                        str(tmp_path), str(tmp_path / "db" / "migraciones")],
                       env={"DATABASE_URL": base_completa, "PATH": "/usr/bin:/bin",
                            # LAS COORDENADAS DE CONEXIÓN SE PASAN (17/10/2026, B379).
                            # El entorno vacío es a propósito —reproduce el servidor y
                            # el `-I` protege el path de Python—, pero sin `PGHOST`,
                            # `PGUSER` y compañía la conexión cae al socket por defecto,
                            # y en un runner con Postgres por TCP el test falla con
                            # «database does not exist» sobre un servidor que no es.
                            # Lo destapó ensayar el CI contra un Postgres vacío.
                            **{k: v for k, v in os.environ.items() if k.startswith("PG")}},
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "la base tiene todas las migraciones" in r.stdout


# --- el freno de dependencias, que no tenía salida (14/10/2026, B360 parte 2) --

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
    """EL CASO DEL 14/10/2026: EL FRENO NO TENÍA SALIDA.

    El freno mira el DIFF, y el diff sigue distinto hasta que el merge pasa
    —y el merge está después del freno—, así que **instalar las dependencias no
    lo apagaba**: el despliegue quedaba trabado para siempre. Y el mensaje
    decía «si ya las instalaste, volvé a correr esto», que es mandar a repetir
    el comando que acababa de frenar (14.5, un texto que pide algo que el propio
    sistema va a rechazar).

    Pasó con `pypdf==6.19.0`, que era justamente el arreglo de seis
    vulnerabilidades, así que el freno estaba trabando una actualización de
    seguridad. Y no lo agarró nadie antes porque desde que existe (22/09/2026)
    ningún despliegue había subido una dependencia: una regla escrita que nada
    ejercitaba (14.3).
    """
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


# --- la autocopia no va a /tmp (14/10/2026, B360 parte 2) ---------------------

def _autocopia(guion, nombre, repo, destino, mutado=False, tope=10):
    """Corre DE VERDAD el tramo que se copia y sigue desde la copia.

    Devuelve (código, qué archivo terminó ejecutándose).

    EL GUION DE JUGUETE VIVE SOLO EN `tmp_path`, Y EL `cwd` TAMBIÉN
    (16/10/2026): corría con el `cwd` de la suite, que es la raíz del repo, así
    que cualquier ruta relativa que el tramo copiado escribiera —hoy ninguna, y
    mañana no se sabe— terminaba en el repo. El 15/10 apareció un
    `desplegar.sh` sin trackear en la raíz; de dónde salió no quedó
    establecido, y esto cierra el camino por el que un test puede escribir
    afuera de su carpeta.
    """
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
    # cuelga, y un cuelgue no es un rojo —el harness lo leería como que la
    # mutación la agarró el test (ver `verificar.Colgado`)—.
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
    """EL VECTOR, ENCONTRADO EL 14/10/2026 LEYENDO EL GUION.

    Los dos scripts corren como ROOT y se copiaban a `/tmp/expe-desplegar.sh`,
    con nombre fijo. `/tmp` lo escribe cualquiera, así que entre el `cp` y el
    `exec` había una ventana para cambiarle el contenido, y el nombre se podía
    dejar preparado de antemano. Eso es escalada a root para cualquier usuario
    local —incluido `expe`, que es la cuenta que tendría quien entre por la
    web—, y no hace falta ningún `sudo` mal configurado para usarlo.

    ES UNA ASERCIÓN SOBRE EL TEXTO, y se dice: el modo de `/run` no se puede
    mirar desde una Mac, que es donde corre la suite. Lo que el test de arriba
    verifica por comportamiento es que la copia se usa; lo que acá se verifica
    es DE DÓNDE sale, que es la decisión.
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
    """UN TEST QUE ESCRIBE AFUERA DE SU CARPETA (16/10/2026).

    El 15/10 quedó un `desplegar.sh` sin trackear en la raíz del repo: era el
    guion de juguete de una corrida de mutaciones, con la línea mutada adentro.
    **De dónde salió no quedó establecido** —por este camino no se reproduce— y
    eso es justamente por qué el test mira el efecto y no el mecanismo: la raíz
    no tiene que cambiar, pase lo que pase adentro del `sh`.

    LAS DOS DIRECCIONES, con y sin la mutación: con ella el `sh` entra en el
    bucle de `exec` y lo corta el tope, que es el caso en que algo quedó a
    medias y es donde un archivo suelto es más probable.
    """
    antes = set(os.listdir(RAIZ))
    destino = tmp_path / "copias"
    destino.mkdir()
    for mutado in (False, True):
        repo = tmp_path / ("repo-mutado" if mutado else "repo-sano")
        _autocopia("desplegar.sh", "desplegar", repo, destino,
                   mutado=mutado, tope=3)
        nuevos = set(os.listdir(RAIZ)) - antes
        if os.environ.get("PYTEST_XDIST_WORKER"):
            # B1037: con otros workers corriendo, otro test puede crear un archivo en la raíz a la vez; acá solo importa lo que dejaría este guion
            nuevos = {n for n in nuevos if n.endswith(".sh") or n.startswith("desplegar")}
        assert not nuevos, (
            f"con mutado={mutado} el guion dejó {sorted(nuevos)} en la raíz")


# --- B372 (19/10/2026): la copia de /run se borra al salir -------------------------------------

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
