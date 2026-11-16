"""Lo que la guía de oficinas le agrega a `sedes` sin pisar nada.

Dos cosas, y las dos son agregar: **completa los campos vacíos** y **marca las
sedes que la guía da por suprimidas**.

**No reemplaza nada.** Solo escribe donde la tabla no tiene nada, y el `update`
lleva `is null` además del chequeo previo: si entre el reporte y la carga
alguien llenó ese campo, no se pisa. Lo que difiere se mira y no se
toca.

**La marca de suprimida no vacía la fila**:
las 19 sedes así comparten domicilio con una sede que la guía no marca, o sea
que el dato lleva al edificio donde efectivamente hay que ir. Se marca con
quién lo dice y cuándo lo leímos, y la ficha lo muestra.

Las dos fuentes son del Poder Judicial —el PDF de autoridades y la guía— y a
ninguna la curó nadie a mano, así que no hay motivo para preferir una. Por eso
esto completa y no corrige.

    python3 -m scripts.completar_sedes # dice qué haría
    python3 -m scripts.completar_sedes --aplicar # respalda y escribe

**Se vuelve a correr después de cada carga del PDF, y eso no es opcional:**
`cargar_sedes.py --aplicar` hace `delete from sedes` y reinserta, así que se
lleva puesto lo completado **sin que nada falle**. Correrlo de nuevo es barato
—es idempotente, lo ya lleno no se toca— y no correrlo devuelve los huecos en
silencio, que es la 14.1.

El respaldo va antes de escribir y a `local/sedes/`, fuera del repo, porque es
una copia de la tabla de producción (R6).
"""
import argparse
import datetime
import os
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import psycopg
import psycopg.rows

from scripts import cruce_guia as C

# La excepción a «no reemplaza nada». Son cuatro
# diferencias de TELÉFONO: ahí el que
# publica la ficha en línea de la guía REEMPLAZA al del listado de autoridades.
# La regla general (la guía solo completa lo vacío) sigue valiendo para todo
# lo demás. Cada número se leyó en la ficha en línea, y esa fecha
# es hasta cuándo alguien lo verificó. Va acá y no como un `update` suelto
# porque `cargar_sedes --aplicar` borra y reinserta la tabla: un reemplazo
# hecho a mano se perdería sin que nada falle.
TELEFONO_EN_LINEA_VERIFICADO = "2026-10-18"
TELEFONO_EN_LINEA = {
    "JDO PAZ 11 SECC SORIANO": "4530 2164",
    "JDO PAZ 4 SECC FLORES": "1907 interno 6250",
    "JDO PAZ 6 SECC SORIANO": "1907 interno 6001",
    "JDO PAZ 8 SECC TREINTA Y TRES": "1907 interno 3803",
}

RESPALDOS = pathlib.Path(__file__).resolve().parent.parent / "local" / "sedes"
FUENTE = "guia-de-oficinas del Poder Judicial"


def propuestas(conn, fichas):
    """[(sede, campo, valor, ficha)] de lo que la tabla no tiene y la guía sí."""
    por_clave, por_estr = C.indices(fichas)
    salida = []
    for s in conn.execute("select * from sedes order by nombre").fetchall():
        par = C.par_de(s, por_clave, por_estr)
        if not par:
            continue
        f, turno = par
        g = C.de_la_guia(f, turno)
        for campo in C.CAMPOS:
            if not s[campo] and g[campo]:
                salida.append((s, campo, g[campo], f))
    return salida


def telefonos_en_linea(conn):
    """[(nombre, clave, anterior, nuevo)] de las sedes cuyo teléfono difiere
    del de la ficha en línea. Idempotente: la que ya lo tiene no aparece."""
    salida = []
    for clave, nuevo in TELEFONO_EN_LINEA.items():
        f = conn.execute("select nombre, telefono from sedes where clave = %s",
                         (clave,)).fetchone()
        if f and f["telefono"] != nuevo:
            salida.append((f["nombre"], clave, f["telefono"], nuevo))
    return salida


def suprimidas(conn, fichas):
    """[(sede, título de la ficha)] de las que la guía da por suprimidas y la
    tabla todavía no marca.

    **La guía no dice desde cuándo ni quién las atiende** (verificado ficha por
    ficha: solo traen departamento y localidad), así que lo único
    que se guarda es la marca, la fuente y la fecha en que la leímos.
    """
    por_clave, por_estr = C.indices(fichas)
    salida = []
    for s in conn.execute("select * from sedes order by nombre").fetchall():
        par = C.par_de(s, por_clave, por_estr)
        if par and "uprimid" in par[0]["titulo"] and not s["suprimida"]:
            salida.append((s, par[0]["titulo"]))
    return salida


def respaldar(url, cuando):
    """La tabla entera antes de tocarla. Sin respaldo no se escribe."""
    RESPALDOS.mkdir(parents=True, exist_ok=True)
    destino = RESPALDOS / f"sedes-antes-de-completar-{cuando}.sql"
    r = subprocess.run(["pg_dump", "--table=sedes", "--table=cargas_sedes",
                        "-f", str(destino), url],
                       capture_output=True, text=True)
    if r.returncode != 0 or not destino.exists() or destino.stat().st_size < 1000:
        raise SystemExit("NO SE ESCRIBIÓ NADA: el respaldo falló.\n" + r.stderr)
    return destino


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--guia", default=str(C.GUIA),
                    help="el JSON de la guía (por defecto, el de local/guia/)")
    args = ap.parse_args()

    url = os.environ.get("DATABASE_URL", "postgresql:///expe")
    fichas = C.fichas(args.guia)
    with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as conn:
        pendientes = propuestas(conn, fichas)
        for s, campo, valor, f in pendientes:
            print(f"  {s['nombre']:44} {campo:10} {valor}")
            print(f"  {'':44} {'':10} desde: {f['titulo']}")
        print(f"{len(pendientes)} campos vacíos que la guía completa, "
              f"en {len({s['nombre'] for s, *_ in pendientes})} sedes")
        marcar = suprimidas(conn, fichas)
        for s, titulo in marcar:
            print(f"  SUPRIMIDA  {s['nombre']:44} {titulo}")
        print(f"{len(marcar)} sedes que la guía da por suprimidas y la tabla "
              f"todavía no marca")
        cambios = telefonos_en_linea(conn)
        for nombre, _c, antes, nuevo in cambios:
            print(f"  TELÉFONO   {nombre:44} {antes} -> {nuevo}")
        print(f"{len(cambios)} teléfonos que la ficha en línea reemplaza "
              f"(verificados el {TELEFONO_EN_LINEA_VERIFICADO})")
        if not args.aplicar:
            print("nada escrito: falta --aplicar")
            return
        if not pendientes and not marcar and not cambios:
            print("nada que agregar")
            return

        cuando = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        print("respaldo:", respaldar(url, cuando))
        escritos = []
        with conn.transaction():
            for s, campo, valor, f in pendientes:
                # `Is null` otra vez: entre el reporte y esto puede haber
                # pasado cualquier cosa, y lo que no se pisa no se pisa.
                # El campo no viene de nadie de afuera: es uno de
                # `cruce_guia.CAMPOS`, y se verifica acá antes de interpolarlo.
                assert campo in C.CAMPOS, campo
                n = conn.execute(
                    f"update sedes set {campo} = %s "
                    f"where clave = %s and {campo} is null",
                    (valor, s["clave"])).rowcount
                escritos.append((s["nombre"], campo, valor, f["titulo"], n))
            for s, titulo in marcar:
                # `not suprimida` por lo mismo que el `is null` de arriba.
                n = conn.execute(
                    "update sedes set suprimida = true, suprimida_fuente = %s, "
                    "suprimida_leida_at = %s where clave = %s and not suprimida",
                    (FUENTE, C.DIA, s["clave"])).rowcount
                escritos.append((s["nombre"], "suprimida", C.DIA, titulo, n))
            for nombre, clave, antes, nuevo in cambios:
                # El valor anterior queda en el respaldo y en el reporte.
                n = conn.execute(
                    "update sedes set telefono = %s where clave = %s "
                    "and telefono is distinct from %s",
                    (nuevo, clave, nuevo)).rowcount
                escritos.append((nombre, "telefono (reemplazo B389, antes: "
                                 f"{antes}; verificado {TELEFONO_EN_LINEA_VERIFICADO})",
                                 nuevo, "ficha en línea", n))
        hechos = sum(n for *_x, n in escritos)
        reporte = RESPALDOS / f"completadas-{cuando}.md"
        reporte.write_text(
            f"# Sedes completadas desde la guía, {cuando}\n\n"
            f"Fuente: {FUENTE}. Campos vacíos, más los teléfonos de B389, que reemplazan.\n\n"
            + "".join(f"- {n} · {c} · {v} · desde «{t}» · filas: {k}\n"
                      for n, c, v, t, k in escritos),
            encoding="utf-8")
        print(f"escritos: {hechos} campos   reporte: {reporte}")


if __name__ == "__main__":
    main()
