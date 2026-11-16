"""Datos SINTÉTICOS para el banco de pruebas de seguridad.

    DATABASE_URL=postgresql:///expe_banco_prueba python3 scripts/sembrar_banco.py [--cuentas 20] [--semilla 7]
    DATABASE_URL=postgresql:///expe_banco_prueba python3 scripts/sembrar_banco.py --limpiar

PARA QUÉ. Los bloques 2 y 3 del programa de pruebas de seguridad (aislamiento entre cuentas, R8 bajo
entrada hostil, carga) necesitan VARIAS cuentas, expedientes y nombres vigilados contra los que
correr, y tienen que correr sin tocar producción ni datos reales (R6). Esto los
genera.

Todo es inventado entero (R5), y se prueba:
- Las IUE son de la familia inventada (sede `9NN`, año 2099), así que `verificar.inventada` las
  reconoce y el escaneo R5 nunca las toma por un expediente real;
- Los apellidos y nombres salen de sílabas sueltas que no forman nombres de nadie (`Zarbulo`,
  `Quenfi`): ni uno solo se saca de una lista de nombres reales;
- Los chat_id de Telegram son de un rango alto (>= 9.000.000.000) y los mails no existen. NO se
  afirma que Telegram no asigne nunca ese rango (sus ids crecen y no está verificado): por eso lo
  que reconoce lo sembrado NO es el rango sino la marca `optin_texto` (ver `OPTIN`).

Solo en una base de prueba. Se niega a correr si el nombre de la base no termina en `_test`,
`_integracion` o `_prueba` (`bases.es_base_de_prueba`): la base local de desarrollo tiene
expedientes de personas reales (R6) y producción tiene más. Lo que siembra se reconoce y se borra
con `--limpiar` por su marca `optin_texto`, sin tocar nada más.

DETERMINISTA: la misma semilla da las mismas cuentas, para que un hallazgo se pueda reproducir.
"""
import argparse
import os
import pathlib
import random
import sys

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import bases  # noqa: E402

CHAT_ID_BASE = 9_000_000_000          # Telegram no asigna ids de este rango
ANIO_INVENTADO = 2099
SILABAS = ("zar", "bu", "lo", "quen", "fi", "tro", "mal", "vu", "re", "xi", "nok", "pa", "dre", "ul", "sa", "gwe")
OPTIN = "(sintético) consentimiento de prueba del banco"


def _palabra(rng, minimo=2, maximo=3):
    return "".join(rng.choice(SILABAS) for _ in range(rng.randint(minimo, maximo))).capitalize()


def generar(cuentas=20, semilla=7, max_expedientes=3):
    """El plan, sin tocar ninguna base: [{chat_id, mail, alias_base, expedientes:[iue], nombres:[(apellidos, nombres)]}]."""
    rng = random.Random(semilla)
    usadas = set()
    plan = []
    for i in range(cuentas):
        expedientes = []
        for _ in range(rng.randint(1, max_expedientes)):
            while True:
                iue = f"9{rng.randint(10, 99)}-{rng.randint(10000, 99999)}/{ANIO_INVENTADO}"
                if iue not in usadas:
                    usadas.add(iue)
                    expedientes.append(iue)
                    break
        nombres = [(f"{_palabra(rng)} {_palabra(rng)}", _palabra(rng, 1, 2))
                   for _ in range(rng.randint(0, 2))]
        plan.append({"chat_id": str(CHAT_ID_BASE + i), "mail": f"cuenta{i}@banco.invalido",
                     "expedientes": expedientes, "nombres": nombres})
    return plan


def _exigir_base_de_prueba(dsn):
    if not bases.es_base_de_prueba(dsn):
        raise SystemExit(
            f"NO: {bases.nombre_de_base(dsn)!r} no es una base de prueba (termina en "
            f"{', '.join(bases.SUFIJOS_DE_PRUEBA)}). Esto no siembra donde puede haber datos reales (R6).")


def sembrar(conn, plan):
    """Inserta el plan. Devuelve (cuentas, expedientes, nombres) sembrados."""
    n_exp = n_nom = 0
    for cuenta in plan:
        uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
        conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at, optin_texto) "
                     "values (%s, 'telegram', %s, now(), %s)", (uid, cuenta["chat_id"], OPTIN))
        for k, iue in enumerate(cuenta["expedientes"], 1):
            sede = iue.split("-")[0]
            eid = conn.execute(
                "insert into expedientes (iue, iue_original, sede) values (%s, %s, %s) "
                "on conflict (iue) do update set iue = excluded.iue returning id", (iue, iue, sede)).fetchone()[0]
            conn.execute("insert into suscripciones (usuario_id, expediente_id, alias, optin_texto) "
                         "values (%s, %s, %s, %s)", (uid, eid, f"expediente {k}", OPTIN))
            n_exp += 1
        for j, (apellidos, nombres) in enumerate(cuenta["nombres"], 1):
            conn.execute("insert into edictos_seguimientos (usuario_id, apellidos, nombres, alias) "
                         "values (%s, %s, %s, %s)", (uid, apellidos, nombres, f"nombre {j}"))
            n_nom += 1
    return len(plan), n_exp, n_nom


def limpiar(conn):
    """Borra SOLO lo sembrado: las cuentas cuyo destino lleva la marca `OPTIN` (texto literal propio, que
    ninguna cuenta real tiene), y los expedientes del año inventado que quedaron sin suscripciones.
    No se usa el rango del chat_id: un `valor::bigint` sin garantía de orden de evaluación, y la
    suposición de que un id real nunca llega a 9e9."""
    ids = [r[0] for r in conn.execute(
        "select usuario_id from destinos where tipo = 'telegram' and optin_texto = %s", (OPTIN,)).fetchall()]
    if ids:
        conn.execute("delete from usuarios where id = any(%s)", (ids,))  # Cascada: destinos, suscripciones, nombres
    huerfanos = conn.execute(
        "delete from expedientes e where e.iue like %s and not exists "
        "(select 1 from suscripciones s where s.expediente_id = e.id) returning 1",
        (f"9__-_____/{ANIO_INVENTADO}",)).fetchall()
    return len(ids), len(huerfanos)


def main(argv):
    p = argparse.ArgumentParser()
    p.add_argument("--cuentas", type=int, default=20)
    p.add_argument("--semilla", type=int, default=7)
    p.add_argument("--limpiar", action="store_true")
    a = p.parse_args(argv)
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("Falta DATABASE_URL (la de una base de prueba)")
    _exigir_base_de_prueba(dsn)
    import psycopg
    with psycopg.connect(dsn) as conn:
        if a.limpiar:
            print("borrado: %d cuentas, %d expedientes huérfanos" % limpiar(conn))
        else:
            print("sembrado: %d cuentas, %d suscripciones, %d nombres vigilados" % sembrar(conn, generar(a.cuentas, a.semilla)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
