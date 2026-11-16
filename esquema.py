"""Qué migraciones tiene la base, y qué hace el arranque cuando falta alguna.

Por qué existe. Aplicar una
migración es un paso a mano, y **a las bases que no son producción no se las
aplica nadie**: `desplegar.sh` frena cuando el commit trae una, así que
producción las recibe al desplegar, y la de prueba y la de desarrollo quedan
atrás sin que nada lo diga. **El síntoma aparece lejos de la causa** (un bot que deja de
contestar con `UndefinedColumn`, una página que da 500): un esquema viejo se ve como un bug del código.

**El esquema también es configuración**, y toda falla de
configuración muere al arrancar.

Qué decide, y de dónde saca la respuesta. Cada migración declara al lado de su
DDL la consulta que prueba que está aplicada —la columna, la tabla o el `check`
que deja—, en `APLICADA`. El criterio no se escribe acá: si viviera en este
módulo sería el mismo hecho en dos lugares, y el que quedaría viejo es
este, porque quien agrega una migración toca su archivo y no este.

Qué hace al arrancar, y son dos cosas distintas según la base:

- **Contra una base de prueba** (`bases.es_base_de_prueba`), una que falte
  **no deja arrancar**, con su nombre. Ahí el costo de parar es nada y el de
  seguir es un diagnóstico que apunta al lugar equivocado;
- **En producción avisa y arranca.** Ahí las migraciones las aplica el
  despliegue, y negarse a arrancar por una que falta apagaría el sistema
  entero por algo que el resumen puede decir. **Lo que no puede es pasar en
  silencio.**

Lo que no cubre, y se escribe porque es una afirmación que nadie verifica:

- **La 001 no deja nada en el esquema.** Recalcula hashes, que son función pura
  de la fila, así que no hay columna, tabla ni `check` que la delate. Lo declara
  ella misma en `SIN_VERIFICACION`, con su motivo, y acá se cuenta aparte: un
  archivo sin `APLICADA` **y sin ese motivo escrito** pone rojo un test.
- **Una consulta que mira la cosa equivocada dice que está aplicada y no lo
  está.** Es una afirmación sobre el esquema como cualquier otra, y lo que la
  sostiene es la mutación del test, no este comentario.
- **No dice si la migración corrió entera.** Dice que lo que declara dejar está.
  Con migraciones idempotentes y en una sola transacción es lo mismo; el día que
  haya una que no lo sea, hace falta el registro que `db/migraciones/__init__.py`
  todavía dice que no hace falta.
"""

import logging
import pathlib

import bases

log = logging.getLogger(__name__)

DIRECTORIO = pathlib.Path(__file__).resolve().parent / "db" / "migraciones"


def nombres():
    """Los nombres de archivo de las migraciones del repo, en orden.

    Sale del directorio y no de una lista escrita a mano: una lista a
    mano deja una afuera y el hueco no aparece como hueco, aparece como nada.
    """
    return sorted(p.stem for p in DIRECTORIO.glob("[0-9][0-9][0-9]_*.py"))


_CARGADAS = {}


def _modulo(nombre):
    # Se cachea porque cargar una migración la EJECUTA (importa psycopg, y la
    # 001 además se agrega al path), y acá se la consulta varias veces por
    # arranque. El contenido no cambia mientras el proceso vive.
    if nombre not in _CARGADAS:
        from db.migraciones import _cargar_migracion
        _CARGADAS[nombre] = _cargar_migracion(nombre)
    return _CARGADAS[nombre]


def consulta(nombre):
    """La consulta que prueba que esa migración está aplicada, o None."""
    return getattr(_modulo(nombre), "APLICADA", None)


def sin_verificacion(nombre):
    """El motivo escrito por el que esa migración no se puede verificar."""
    return getattr(_modulo(nombre), "SIN_VERIFICACION", "")


def faltan(conn):
    """Los nombres de las migraciones verificables que la base NO tiene."""
    ausentes = []
    for nombre in nombres():
        sql = consulta(nombre)
        if not sql:
            continue
        if not conn.execute(sql).fetchone()[0]:
            ausentes.append(nombre)
    return ausentes


def ultima_aplicada(conn):
    """La más nueva que la base tiene, mirando de la más nueva a la más vieja.

    NO ES «la última antes del primer hueco»: con una que falta en el medio, lo
    que hay que ver es que falta, y eso lo dice `faltan`. Acá lo que se reporta
    es hasta dónde llegó la base.
    """
    for nombre in reversed(nombres()):
        sql = consulta(nombre)
        if sql and conn.execute(sql).fetchone()[0]:
            return nombre
    return None


def revisar(conn, dsn):
    """Escribe en el log qué tiene la base, y devuelve el motivo si no arranca.

    Devuelve None cuando se puede seguir. Contra una base de prueba, el motivo
    nombra las que faltan; en producción no devuelve motivo nunca, y el aviso
    queda en el log en WARNING.
    """
    ausentes = faltan(conn)
    log.info("migraciones: la base tiene hasta %s, la última del repo es %s",
             ultima_aplicada(conn) or "ninguna", nombres()[-1])
    if not ausentes:
        return None
    detalle = ", ".join(ausentes)
    if bases.es_base_de_prueba(dsn):
        return (f"A la base le faltan migraciones: {detalle}. "
                f"Aplicalas con "
                f"`DATABASE_URL=... .venv/bin/python db/migraciones/{ausentes[0]}.py` "
                f"(y las demás) antes de usarla.")
    log.warning("migraciones: FALTAN en esta base: %s. Las aplica el "
                "despliegue; hasta que se apliquen, el código puede pedirle a "
                "la base algo que no está.", detalle)
    return None


# Las tablas y secuencias que el rol actual no puede usar. Una
# migración corre como `postgres` y la tabla que crea es de `postgres`: si no
# trae su `grant`, el servicio la ve existir —`APLICADA` dice que está— y cada
# consulta falla con «permission denied». El banco, donde todo es del mismo
# usuario, no lo puede mostrar: por eso se mira acá.
SIN_PERMISO = """
    select c.relname
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'public'
       and ((c.relkind = 'r' and not has_table_privilege(
                current_user, c.oid, 'select,insert,update,delete'))
         or (c.relkind = 'S' and not has_sequence_privilege(
                current_user, c.oid, 'usage')))
     order by 1"""


def sin_permiso(conn):
    """Los nombres de lo que el rol de esta conexión no puede usar."""
    return [fila[0] for fila in conn.execute(SIN_PERMISO).fetchall()]


def faltan_en(directorio, dsn=None):
    """Las migraciones de OTRO directorio que la base no tiene.

    PARA QUÉ: el despliegue verifica contra la base que las migraciones del
    commit que VIENE estén aplicadas, y esas todavía no están en el árbol
    desplegado. `nombres` mira el directorio de este repo; acá se le dice
    cuál mirar, que es el que se extrajo de `origin/main`.

    Por qué no alcanza con una bandera del despliegue: sería una afirmación de
    quien corre el script, y el script le creería: una opción que
    saltee el chequeo sin nombrar nada sería un `--no-verify` del despliegue. Una migración que se creyó aplicada y no lo está deja el código
    nuevo pidiéndole a la base algo que no está, y el síntoma aparece lejos.

    LANZA si la base no contesta, a diferencia de `revisar_al_arrancar`: acá
    no poder preguntar **no puede leerse como que está todo bien**. Un
    despliegue que sigue porque la verificación no pudo correr es la
    verificación que dice OK sin verificar nada.
    """
    import os
    import pathlib as _p

    import psycopg

    global DIRECTORIO
    anterior = DIRECTORIO
    DIRECTORIO = _p.Path(directorio)
    _CARGADAS.clear()
    try:
        dsn = os.environ["DATABASE_URL"] if dsn is None else dsn
        with psycopg.connect(dsn) as conn:
            return faltan(conn)
    finally:
        DIRECTORIO = anterior
        _CARGADAS.clear()


def revisar_al_arrancar(dsn=None):
    """El control que corre al arrancar la web y el bot. None si se sigue.

    Abre su propia conexión y la cierra: es un control de arranque, no algo que
    quiera colgarse del pool del proceso.

    Si la base no contesta, no decide nada. Un problema de conexión no es una
    migración que falta, y contestarlo acá sería el mismo texto para dos
    estados distintos: lo que sigue —el propio proceso al conectarse—
    tiene el error de verdad.
    """
    import os

    import psycopg

    dsn = os.environ["DATABASE_URL"] if dsn is None else dsn
    try:
        with psycopg.connect(dsn) as conn:
            motivo = revisar(conn, dsn)
            if motivo:
                return motivo
            return _revisar_permisos(conn, dsn)
    except psycopg.Error as e:
        log.warning("migraciones: no se pudo revisar el esquema (%s)",
                    e.__class__.__name__)
        return None


def _revisar_permisos(conn, dsn):
    """Contra una base de prueba no deja arrancar; en producción avisa fuerte.

    En producción NO se niega a arrancar, por el mismo motivo que con las
    migraciones: apagaría todo por algo que afecta a una tabla. Pero **no puede
    quedar solo en el log**, donde nadie lo mira: avisa a quien opera.
    """
    ausentes = sin_permiso(conn)
    if not ausentes:
        return None
    detalle = ", ".join(ausentes)
    if bases.es_base_de_prueba(dsn):
        return (f"El rol de esta base no puede usar: {detalle}. Falta el "
                f"`grant` de la migración que la creó.")
    log.error("esquema: el rol del servicio NO puede usar: %s. Falta el grant "
              "de la migración que la creó.", detalle)
    import alertas
    alertas.avisar(f"Expe: el servicio no tiene permiso sobre {detalle}. "
                   f"Falta un grant en la migración que la creó.")
    return None
