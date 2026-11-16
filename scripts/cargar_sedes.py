#!/usr/bin/env python3
"""
Carga la tabla `sedes` desde el listado de autoridades del PJ.

Por defecto no carga nada: arma el reporte de anomalías y la muestra para
verificar a mano, y los deja en `local/sedes/`. Cargar es `--aplicar`, y
recién después de revisar el reporte.

**Al aplicar se borra la tabla y se reinserta, así que se lleva puesto lo que
completó `scripts/completar_sedes.py` desde la guía de oficinas**. No falla nada: los campos vuelven a quedar vacíos y nadie lo ve,
que es la 14.1. **Después de cada `--aplicar` se vuelve a correr
`python3 -m scripts.completar_sedes --aplicar`**, que es idempotente y solo
escribe donde no hay nada.

Las guardas de la carga:

1. **Reproducible y registrada.** Cada carga guarda cuándo se hizo, la huella
   del PDF (sha256) y la fecha que el PDF imprime en su encabezado. El PDF lo
   genera el sistema del PJ el día que se consulta y no trae versión: la
   huella es la versión.
2. **Si trae menos sedes que la anterior, no sobrescribe.** Avisa y termina
   sin tocar nada. Una recarga con menos puede ser un cambio real o un PDF que
   se extrajo mal, y desde acá no se distingue: lo decide una persona, con
   `--aceptar-menos`, que queda anotado en la carga.
3. **El mismo PDF dos veces no hace nada.**
4. **Una carga vacía no se aplica nunca**, con o sin `--aceptar-menos`.
5. **Todo o nada**: la carga es una transacción.

Lo que entra lo decide `sedes_pj.tabla`, que ya falla ante un registro de
prueba. Acá se agrega: solo las sedes con dirección usable, sin el correo
cuando dos sedes lo comparten, y con la estructura solo si es de una sede.

El reporte no lleva las notas del PDF. Una nota "Asumió" puede traer el nombre
de una persona, y el reporte se lee fuera del código.

Uso (desde la raíz del repo):
    python3 -m scripts.cargar_sedes listaautoridades.pdf
    python3 -m scripts.cargar_sedes listaautoridades.pdf --con-sedes-de-la-base
    DATABASE_URL=... python3 -m scripts.cargar_sedes listaautoridades.pdf --aplicar
"""

import argparse
import collections
import hashlib
import json
import os
import pathlib
import random
import re
import sys
from datetime import date, datetime

import sedes as mod_sedes
from scripts import sedes_pj

FUENTE = ("https://www.poderjudicial.gub.uy/sites/default/files/autoridades/"
          "listaautoridades.pdf")
RAIZ = pathlib.Path(__file__).resolve().parents[1]
_FECHA = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
TAMANO_MUESTRA = 10


class MenosSedes(RuntimeError):
    """La carga nueva trae menos sedes que la anterior."""


class CargaVacia(RuntimeError):
    """La carga nueva no trae ninguna sede."""


def huella(ruta):
    return hashlib.sha256(pathlib.Path(ruta).read_bytes()).hexdigest()


def fecha_del_pdf(lineas):
    """La fecha que imprime el PDF arriba de las páginas, o None.

    Está en la página 2: la 1 no la trae, y buscarla solo ahí daba "no se
    encontró" con la fecha a la vista. Ojo con lo que dice: es el día en que
    el sistema del PJ GENERÓ el PDF, o sea el día en que lo bajamos. No dice
    cuándo se actualizaron los datos, así que no dice cuán viejo es lo que
    cargamos. Lo único que versiona la carga es la huella.
    """
    for n, linea in lineas:
        if n > 2:
            break
        m = _FECHA.match(linea.strip())
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def filas_para_cargar(filas):
    """Lo que entra a la tabla. Solo las sedes con dirección usable."""
    estructuras = collections.Counter(
        e for e in (mod_sedes.clave_estructura(f["sede"]) for f in filas) if e)
    salida, claves = [], set()
    for f in filas:
        if f["usable_direccion"] != "sí":
            continue
        clave = mod_sedes.clave(f["sede"])
        if clave in claves:
            raise ValueError(f"dos sedes con el mismo nombre normalizado: {clave}")
        claves.add(clave)
        estructura = mod_sedes.clave_estructura(f["sede"])
        salida.append({
            "clave": clave,
            "nombre": f["sede"],
            "tipo_juzgado": f["tipo_juzgado"] or None,
            "direccion": f["direccion"],
            "localidad": f["localidad"] or None,
            "telefono": f["telefono"] or None,
            # Un correo que figura para dos sedes no se carga.
            # Antes quedaba marcado como dudoso; ahora entra vacío. Mostrarle a
            # alguien el correo de otro juzgado es peor que no mostrarle
            # ninguno: escribe, le contesta quien no tiene su expediente, o no
            # le contesta nadie. Sin correo, la pantalla no dice nada de correo.
            "mail": (f["mail"] or None) if not f["mail_dudoso"] else None,
            "estructura": (estructura if estructura and estructuras[estructura] == 1
                           else None),
        })
    return salida


def huella_filas(cargar):
    """La huella de lo que se cargaría, independiente del orden."""
    texto = json.dumps(sorted(cargar, key=lambda f: f["clave"]),
                       sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def leer(ruta_pdf):
    lineas = sedes_pj.lineas_de_pdf(ruta_pdf)
    filas = sedes_pj.tabla(lineas)
    cargar = filas_para_cargar(filas)
    return {"sha256": huella(ruta_pdf), "fecha": fecha_del_pdf(lineas),
            "filas": filas, "cargar": cargar, "filas_sha256": huella_filas(cargar)}


def aplicar(conn, datos, aceptar_menos=False):
    """Carga la tabla. Devuelve un resumen, o levanta sin haber escrito nada."""
    nuevas = datos["cargar"]
    if not nuevas:
        raise CargaVacia("la carga no trae ninguna sede con dirección usable")
    with conn.transaction():
        conn.execute("lock table cargas_sedes in exclusive mode")
        anterior = conn.execute(
            "select id, pdf_sha256, sedes, filas_sha256 from cargas_sedes "
            "order by id desc limit 1").fetchone()
        # SIN CAMBIOS es el mismo PDF Y la misma extracción: con el extractor
        # mejorado, el mismo PDF se vuelve a cargar.
        if (anterior is not None and anterior[1] == datos["sha256"]
                and anterior[3] == datos["filas_sha256"]):
            return {"resultado": "sin cambios", "carga_id": anterior[0],
                    "sedes": anterior[2]}
        menos = anterior is not None and len(nuevas) < anterior[2]
        if menos and not aceptar_menos:
            raise MenosSedes(
                f"la carga anterior tiene {anterior[2]} sedes y esta trae "
                f"{len(nuevas)}. No se cargó nada. Revisá el reporte y, si es "
                f"correcto, volvé a correr con --aceptar-menos.")
        carga_id = conn.execute(
            "insert into cargas_sedes (fuente, pdf_sha256, pdf_fecha, sedes, "
            "aceptada_con_menos, filas_sha256) values (%s, %s, %s, %s, %s, %s) "
            "returning id",
            (FUENTE, datos["sha256"], datos["fecha"], len(nuevas), menos,
             datos["filas_sha256"])
        ).fetchone()[0]
        conn.execute("delete from sedes")
        for f in nuevas:
            conn.execute(
                "insert into sedes (clave, nombre, tipo_juzgado, direccion, "
                "localidad, telefono, mail, estructura, carga_id) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (f["clave"], f["nombre"], f["tipo_juzgado"], f["direccion"],
                 f["localidad"], f["telefono"], f["mail"], f["estructura"],
                 carga_id))
    return {"resultado": "cargada", "carga_id": carga_id, "sedes": len(nuevas),
            "anterior": anterior[2] if anterior else None,
            "aceptada_con_menos": menos}


def _renglon(f):
    """Lo verificable de una fila, con la página del PDF donde mirarla."""
    return (f"- {f['sede']} · {f['direccion'] or '(sin dirección)'} · "
            f"{f['localidad'] or '-'} · tel. {f['telefono'] or '-'} · "
            f"{f['mail'] or '(sin correo)'} · página {f['pagina']}")


def coincidencia(nombre, filas, cargar):
    """Cómo se encontraría una sede del web service: (forma, fila del PDF)."""
    por_clave = {f["clave"]: f for f in cargar}
    por_estructura = {f["estructura"]: f for f in cargar if f["estructura"]}
    pdf = {mod_sedes.clave(f["sede"]): f for f in filas}
    fila = por_clave.get(mod_sedes.clave(nombre))
    if fila:
        return "por nombre", pdf[fila["clave"]]
    fila = por_estructura.get(mod_sedes.clave_estructura(nombre))
    if fila:
        return "por tipo, lugar y número", pdf[fila["clave"]]
    return "no se encuentra", None


def reporte(datos, reales=(), hoy=None):
    filas, cargar = datos["filas"], datos["cargar"]
    c = collections.Counter
    estados = c(f["estado"] for f in filas)
    ambiguas = sum(1 for n in c(e for e in (mod_sedes.clave_estructura(f["sede"])
                                            for f in filas) if e).values() if n > 1)
    r = [f"# Sedes: reporte de la carga, {(hoy or date.today()):%d/%m/%Y}", "",
         f"- fuente: {FUENTE}",
         f"- huella del PDF (sha256): {datos['sha256']}",
         f"- fecha en el encabezado del PDF: "
         f"{datos['fecha']:%d/%m/%Y}" if datos["fecha"] else
         "- fecha en el encabezado del PDF: NO SE ENCONTRÓ", "",
         "## Conteos", "",
         f"- filas de juzgados y tribunales en el PDF: {len(filas)}",
         f"- vigentes {estados['vigente']} · a revisar {estados['revisar']} · "
         f"suprimidas {estados['suprimida']}",
         f"- **se cargarían: {len(cargar)}**, las de dirección usable",
         f"- con tipo, lugar y número únicos: "
         f"{sum(1 for f in cargar if f['estructura'])}",
         f"- estructuras compartidas por más de una sede: {ambiguas}",
         f"- correos que figuran para más de una sede (no se cargan): "
         f"{sum(1 for f in filas if f['mail_dudoso'])}",
         f"- grupos con una línea en posición de dirección que no parecía una "
         f"calle: {sum(1 for f in filas if f['dir_no_reconocida'])}",
         f"- sin tipo de juzgado: {sum(1 for f in filas if not f['tipo_juzgado'])}",
         "", "## Anomalías", "",
         "Las notas del PDF no se copian: pueden traer nombres de personas. "
         "Se nombra el motivo y la página.", ""]
    for f in sorted((f for f in filas if f["estado"] == "revisar"),
                    key=lambda f: (f["pagina"], f["sede"])):
        r.append(f"- {f['sede']} · {f['motivos']} · página {f['pagina']}")
    r += ["", "### Dirección no reconocida", ""]
    r += [f"- {f['sede']} · página {f['pagina']}"
          for f in filas if f["dir_no_reconocida"]]

    r += ["", "## Muestra para verificar a mano contra el PDF", "",
          "Para cada una: que la dirección, el teléfono y el correo sean los de "
          "esa sede en la página indicada.", "",
          "### Sedes que comparten edificio", ""]
    r += [_renglon(f) for f in filas
          if f["origen_direccion"] == "edificio" and f["usable_direccion"] == "sí"]
    r += ["", "### Un juzgado de paz de sección", ""]
    seccion = sorted((f for f in filas if f["usable_direccion"] == "sí"
                      and sedes_pj.clasificar(f["sede"])[0] == "paz de sección"),
                     key=lambda f: f["sede"])
    r += [_renglon(seccion[0])] if seccion else ["- (no hay ninguno usable)"]
    # Al azar pero reproducible: la semilla es la huella del PDF, así que el
    # mismo PDF da siempre la misma muestra.
    usables = sorted((f for f in filas if f["usable_direccion"] == "sí"),
                     key=lambda f: f["sede"])
    azar = random.Random(datos["sha256"]).sample(
        usables, min(TAMANO_MUESTRA, len(usables)))
    r += ["", f"### {len(azar)} más, al azar (semilla: la huella del PDF)", ""]
    r += [_renglon(f) for f in azar]

    if reales:
        r += ["", "## Las sedes de los expedientes de la base", "",
              "Cómo se encontraría cada una. Una coincidencia por tipo, lugar y "
              "número hay que confirmarla: es la que puede equivocarse.", ""]
        for nombre in sorted(reales):
            forma, f = coincidencia(nombre, filas, cargar)
            r.append(f"- {nombre} → {forma}" + (f": {_renglon(f)[2:]}" if f else ""))
    return "\n".join(r) + "\n"


def _destino_permitido(carpeta):
    """El reporte no puede quedar en un lugar del repo que se commitee."""
    ruta = pathlib.Path(carpeta).resolve()
    if ruta.is_relative_to(RAIZ) and not ruta.is_relative_to(RAIZ / "local"):
        raise SystemExit(f"el reporte va en local/ o fuera del repo, no en {ruta}")
    return ruta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pdf")
    ap.add_argument("--reporte", default=str(RAIZ / "local" / "sedes"))
    ap.add_argument("--con-sedes-de-la-base", action="store_true")
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--aceptar-menos", action="store_true")
    args = ap.parse_args(argv)

    carpeta = _destino_permitido(args.reporte)
    datos = leer(args.pdf)
    dsn = os.environ.get("DATABASE_URL")
    if (args.aplicar or args.con_sedes_de_la_base) and not dsn:
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1

    reales = ()
    if args.con_sedes_de_la_base:
        import psycopg
        with psycopg.connect(dsn) as conn:
            reales = {s for (s,) in conn.execute(
                "select sede from expedientes where sede is not null union "
                "select sede from movimientos where sede is not null")}

    carpeta.mkdir(parents=True, exist_ok=True)
    salida = carpeta / f"reporte-{datos['sha256'][:12]}.md"
    salida.write_text(reporte(datos, reales), encoding="utf-8")
    # A la pantalla solo conteos: los nombres quedan en el archivo.
    print(f"{len(datos['filas'])} filas · se cargarían {len(datos['cargar'])} · "
          f"reporte en {salida}")

    if not args.aplicar:
        return 0
    import psycopg
    with psycopg.connect(dsn) as conn:
        try:
            r = aplicar(conn, datos, aceptar_menos=args.aceptar_menos)
        except (MenosSedes, CargaVacia) as e:
            print(f"NO SE CARGÓ: {e}", file=sys.stderr)
            return 2
    print(f"{r['resultado']}: {r['sedes']} sedes (carga {r['carga_id']}, "
          f"{datetime.now():%d/%m/%Y %H:%M})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
