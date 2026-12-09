"""
Qué base es de prueba. Una sola definición, para el test de integración (que
hace `drop schema public cascade`) y para la ventana reducida de edictos (que
solo se acepta en una prueba).

La base de desarrollo de este proyecto tiene expedientes REALES (R6), así que
todo lo que solo vale en una prueba se niega con cualquier base cuyo nombre no
la declare de prueba. Vive en el código y no en los tests porque la ventana reducida la necesita desde ahí, y dos copias del mismo
criterio divergen.
"""

SUFIJOS_DE_PRUEBA = ("_test", "_integracion", "_prueba")


# Cada carpeta con su propia base de pruebas: las fixtures hacen `drop schema public cascade`, y con una sola base compartida
# (`expe_integracion`) dos corridas de tests desde carpetas distintas se borrarían el esquema a mitad de camino (un rojo que no es de nadie). El nombre sale de la carpeta (su nombre más ocho letras de un hash de su ruta completa,
# así que dos carpetas con el mismo nombre no coinciden), termina en `_test` para que la guarda de `es_base_de_prueba` la acepte, y la base se crea sola y se migra
# en la fixture `base` de `tests/test_integracion.py`. `DATABASE_URL_TEST` en el entorno sigue mandando: es lo que usa el CI.
def sufijo_de_trabajador():
    """Con `pytest -n`, cada worker (`gw0`, `gw1`...) tiene su propia base: las fixtures hacen `drop schema public cascade` y dos workers sobre la misma se pisarían. Sin xdist, vacío."""
    import os
    trabajador = os.environ.get("PYTEST_XDIST_WORKER", "")
    return f"_{trabajador}" if trabajador else ""


def propia_de_la_carpeta(nombre, raiz=None):
    """Un nombre de base (o de rol) que un test crea y borra, propio de esta carpeta: `expe_<nombre>_<hash8>_prueba`.

    Un nombre fijo es el mismo para todas las carpetas, y un cierre y el catálogo corren a la vez en worktrees distintos: uno
    le borra la base al otro a mitad del test. Termina en `_prueba` para que `es_base_de_prueba` la acepte."""
    import hashlib
    import pathlib
    ruta = pathlib.Path(raiz or pathlib.Path(__file__).parent).resolve()
    huella = hashlib.sha1(bytes(str(ruta), "utf-8")).hexdigest()[:8] + sufijo_de_trabajador()
    return f"expe_{nombre}_{huella}_prueba"


def nombre_de_base_de_prueba(raiz):
    import hashlib
    import pathlib
    import re
    ruta = pathlib.Path(raiz).resolve()
    carpeta = re.sub(r"[^a-z0-9]+", "_", ruta.name.lower()).strip("_")[:30] or "w"
    return f"expe_{carpeta}_{hashlib.sha1(str(ruta).encode()).hexdigest()[:8]}{sufijo_de_trabajador()}_test"


def borrar_base_de_prueba(raiz, entorno=None):
    """Borra la base de pruebas de una carpeta TEMPORAL (la copia donde corren las mutaciones), si existe. Nunca la de `DATABASE_URL_TEST` ni una que no se declare de prueba.

    Sin esto cada corrida de las mutaciones, que trabaja en una carpeta nueva, dejaría una base de pruebas huérfana. Mejor esfuerzo: si no hay Postgres, no hace nada."""
    import os
    entorno = os.environ if entorno is None else entorno
    if entorno.get("DATABASE_URL_TEST"):
        return False
    nombre = nombre_de_base_de_prueba(raiz)
    if not nombre.endswith(SUFIJOS_DE_PRUEBA):
        return False
    try:
        import psycopg
        with psycopg.connect("postgresql:///postgres", autocommit=True, connect_timeout=3) as admin:
            admin.execute(f'drop database if exists "{nombre}" with (force)')
        return True
    except ImportError:
        import subprocess
        try:
            return subprocess.run(["dropdb", "--if-exists", "--force", nombre], capture_output=True, timeout=20).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    except Exception:
        return False


def asegurar_base(dsn):
    """Crea la base del DSN si no existe (cada carpeta tiene la suya y nadie la crea a mano). Solo si se declara de prueba. Devuelve True si existe al terminar."""
    import psycopg
    from psycopg.conninfo import make_conninfo
    nombre = nombre_de_base(dsn)
    if not es_base_de_prueba(dsn):
        return False
    with psycopg.connect(make_conninfo(dsn, dbname="postgres"), autocommit=True, connect_timeout=3) as admin:
        if not admin.execute("select 1 from pg_database where datname = %s", (nombre,)).fetchone():
            admin.execute(f'create database "{nombre}"')
    return True


def dsn_de_prueba(raiz, entorno=None):
    """El DSN de la base de pruebas de esta carpeta, o el de `DATABASE_URL_TEST` si está."""
    import os
    entorno = os.environ if entorno is None else entorno
    return entorno.get("DATABASE_URL_TEST") or f"postgresql:///{nombre_de_base_de_prueba(raiz)}"


def nombre_de_base(dsn):
    """El dbname REAL del DSN, no el último trozo después de una barra.

    Cortar `dsn.rsplit("/", 1)[1]` no sirve. Con un DSN por socket
    Unix —`postgresql:///expe?host=/var/run/postgresql`, que es exactamente la
    forma que usa el servidor de producción— ese corte devuelve "postgresql",
    o sea el final del path del socket, no el nombre de la base.

    Hacia el lado seguro parece que el guardia funciona: se niega a
    correr. Hacia el otro no se ve: con `?host=/var/run/postgresql_test` el
    corte devuelve "postgresql_test", termina en un sufijo declarado de
    prueba, el guardia da el visto bueno, **y el `drop schema public cascade`
    cae sobre la base que el DSN nombra de verdad**, que puede ser la de
    desarrollo con expedientes reales (R6).

    Ese corte mira una cadena parecida a la que tiene que mirar, y es una
    falla silenciosa: un DSN sin `?host=` la esconde.

    `conninfo_to_dict` es el parser de psycopg: entiende las cuatro formas de
    DSN y devuelve el dbname que la conexión va a usar de verdad. Si el DSN no
    nombra ninguna base, devuelve vacío, que no termina en ningún sufijo y por
    lo tanto el guardia se niega. Fallar cerrado es lo correcto acá.
    """
    from psycopg.conninfo import conninfo_to_dict
    return conninfo_to_dict(dsn).get("dbname") or ""


def es_base_de_prueba(dsn):
    return nombre_de_base(dsn).endswith(SUFIJOS_DE_PRUEBA)


def migrar_pendientes(dsn):
    """Pone al día una base de pruebas con las migraciones que le faltan, para que una migración nueva no frene el cierre por una base local atrasada.

    Solo si el nombre de la base termina en `_test`: con `_integracion`, `_prueba` u otra, no toca nada (la de desarrollo tiene expedientes reales, R6).
    Cada migración es idempotente y se corre con su propio guion. Devuelve los nombres que aplicó."""
    if not nombre_de_base(dsn).endswith("_test"):
        return []
    import os
    import pathlib
    import subprocess
    import sys

    import psycopg
    import esquema
    with psycopg.connect(dsn) as conn:
        if not conn.execute("select to_regclass('public.expedientes')").fetchone()[0]:
            return []
        faltan = esquema.faltan(conn)
    raiz = pathlib.Path(__file__).resolve().parent
    for nombre in faltan:
        subprocess.run([sys.executable, str(raiz / "db" / "migraciones" / f"{nombre}.py")],
                       env={**os.environ, "DATABASE_URL": dsn}, check=True, capture_output=True)
    return faltan

