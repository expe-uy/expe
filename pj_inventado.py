"""Un Poder Judicial INVENTADO ENTERO para el banco, para recorrer todo con datos no reales.

Por qué existe. El banco consulta al Poder Judicial de verdad, y el texto de una resolución se trae en vivo y no se
guarda (R2): no hay forma de tener, cuando uno quiere, una resolución que cite una audiencia.

CÓMO SE PRENDE, Y POR QUÉ NO PUEDE PRENDERSE EN PRODUCCIÓN. Con `EXPE_PJ_INVENTADO=1`, `post_soap`
(`scripts/consulta_expedientes.py`) no sale a la red: contesta este módulo, desde los escenarios de `escenarios_pj.py`. Sin la
variable este módulo NO SE IMPORTA (lo sostiene un test en un proceso aparte). Con la variable, antes de contestar nada se
exige (`exigir`), y se niega y lo dice:
  - Si `DATABASE_URL` no es una base de prueba (`bases.es_base_de_prueba`: el mismo criterio que el banco y la suite);
  - Si `BASE_URL` no apunta a esta máquina o a una red privada (127.x, 10.x, 172.16-31.x, 192.168.x, `localhost`, un nombre
    `.local`): el de
    producción es un dominio, y un aviso con un enlace a un dominio saldría a una persona.
Falla cerrado: negado, tampoco sale al Poder Judicial de verdad. Los procesos que arrancan con la variable lo comprueban al
arrancar (`worker.chequeo.identificar_user_agent`), así que un servicio mal configurado no arranca en vez de fallar callado.

QUÉ CONTESTA. Cada escenario (en `escenarios_pj.py`; no en `.json`, que el escaneo de R5 frena) lleva una IUE inventada entera (R5), su carátula, su sede, sus PASOS (el paso 0 es el
estado inicial; cada paso siguiente suma movimientos) y los textos de sus resoluciones. El paso en que está cada escenario y
el momento en que llegó ahí viven en `local/pj_inventado/estado.json`, compartido por el worker, el sender, la web y el bot
del banco. `python3 pj_inventado.py avanzar <escenario>` suma el paso siguiente: el worker del banco lo ve en su
próxima corrida y el sender lo manda.

LAS FECHAS SON RELATIVAS AL MOMENTO DEL PASO, no a hoy: «{larga+8d}» es la fecha de ocho días después de que el escenario llegó
a ese paso, escrita como la escribe un juzgado («3 de noviembre de 2099»). Relativas a hoy, la fecha de un movimiento cambiaría
de un día al otro y el worker lo leería como un movimiento nuevo cada día. Las marcas: {barra±Nd} (dd/mm/aaaa), {larga±Nd}
(«3 de noviembre de 2099»), y con minutos ({larga+65m}, {hora+65m}, «10.30») para el recordatorio sin esperar una semana.
"""
import datetime
import ipaddress
import json
import os
import pathlib
import re
import urllib.parse
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import fechas
import politicas

RAIZ = pathlib.Path(__file__).resolve().parent
VARIABLE = "EXPE_PJ_INVENTADO"
ESTADO_ENCONTRADO = "DATOS DEL EXPEDIENTE"
ESTADO_NO_ENCONTRADO = "NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA"   # el de `consultar_iue`, que prueba las variantes
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre", "octubre", "noviembre",
         "diciembre"]


class Negado(RuntimeError):
    """El modo inventado se pidió donde no puede correr. Falla cerrado: no se contesta nada, ni inventado ni real."""


def pedido(entorno=None):
    return (entorno if entorno is not None else os.environ).get(VARIABLE) == "1"


def _host_local(base_url):
    host = (urllib.parse.urlsplit(base_url or "").hostname or "").lower()
    # El banco puede usar un nombre `.local` (mDNS), que solo resuelve en la red local; producción no
    # puede tenerlo porque `enlaces` lo rechaza contra una base que no es de prueba.
    if host == "localhost" or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


def motivo_de_negarse(entorno=None):
    """None si el modo puede correr acá; si no, por qué no, para decirlo."""
    import bases
    entorno = entorno if entorno is not None else os.environ
    dsn = entorno.get("DATABASE_URL") or ""
    if not dsn or not bases.es_base_de_prueba(dsn):
        return (f"{VARIABLE}=1 con una base que no es de prueba ({bases.nombre_de_base(dsn) if dsn else 'sin DATABASE_URL'!r}): "
                "el Poder Judicial inventado solo corre en el banco")
    base_url = entorno.get("BASE_URL") or ""
    if not _host_local(base_url):
        return (f"{VARIABLE}=1 con un BASE_URL que no es de esta máquina ni de una red privada ({base_url or 'vacío'!r}): "
                "un aviso con ese enlace le llegaría a una persona")
    return None


def exigir(entorno=None):
    motivo = motivo_de_negarse(entorno)
    if motivo:
        raise Negado(motivo)


# --- los escenarios y su estado ----------------------------------------------------------------------------------------

def archivo_de_estado():
    return pathlib.Path(os.environ.get("EXPE_PJ_INVENTADO_ESTADO") or RAIZ / "local" / "pj_inventado" / "estado.json")


def leer_estado():
    try:
        return json.loads(archivo_de_estado().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _guardar_estado(estado):
    destino = archivo_de_estado()
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(destino)


def escenarios(fuente=None):
    """{nombre: escenario}, de `escenarios_pj.ESCENARIOS` (o de `fuente`, para los tests)."""
    if fuente is None:
        import escenarios_pj
        fuente = escenarios_pj.ESCENARIOS
    return {nombre: {**e, "nombre": nombre} for nombre, e in fuente.items()}


def _por_iue(iue, fuente=None):
    return next((e for e in escenarios(fuente).values() if e["iue"] == iue), None)


def conoce(iue):
    """Si la IUE es de algún escenario. El worker saltea las que no: el inventado no sabe nada de un expediente real."""
    return _por_iue(iue) is not None


def listo_para_chequeo(dsn, iue):
    """Deja el expediente de un escenario para el próximo chequeo del worker, que si no lo saltea por intervalo hasta dos
    horas después del último. Devuelve cuántas filas tocó (0 si nadie lo sigue todavía)."""
    import psycopg
    with psycopg.connect(dsn, autocommit=True) as conn:
        return conn.execute("update expedientes set ultimo_chequeo_at = null, ultimo_fallo_at = null "
                            "where iue = %s or iue_original = %s", (iue, iue)).rowcount


def sembrar_sede(dsn):
    """Deja en la tabla de sedes de la base del banco la sede inventada de los escenarios, con su dirección, para que
    la caja de la audiencia muestre adónde ir como con un juzgado real. Solo en una base de prueba (`exigir` la cuida en
    `main`, y acá se vuelve a mirar). Si no hay ninguna carga de sedes, crea una marcada como del inventado. Devuelve la clave."""
    import bases
    import psycopg
    import sedes
    import escenarios_pj
    if not bases.es_base_de_prueba(dsn):
        raise Negado("sembrar_sede solo corre contra una base de prueba")
    d = escenarios_pj.SEDE_DATOS
    clave = sedes.clave(escenarios_pj.SEDE)
    with psycopg.connect(dsn, autocommit=True) as conn:
        fila = conn.execute("select id from cargas_sedes order by id desc limit 1").fetchone()
        carga = fila[0] if fila else conn.execute(
            "insert into cargas_sedes (fuente, pdf_sha256, sedes, filas_sha256) values ('pj_inventado (B910)', '-', 1, '-') "
            "returning id").fetchone()[0]
        conn.execute(
            "insert into sedes (clave, nombre, tipo_juzgado, direccion, localidad, telefono, mail, estructura, carga_id) "
            "values (%s, %s, %s, %s, %s, %s, %s, null, %s) on conflict (clave) do update set direccion = excluded.direccion, "
            "localidad = excluded.localidad, telefono = excluded.telefono, mail = excluded.mail, "
            "tipo_juzgado = excluded.tipo_juzgado",
            (clave, escenarios_pj.SEDE, d["tipo_juzgado"], d["direccion"], d["localidad"], d["telefono"], d["mail"], carga))
    return clave


def _ahora():
    """La hora de Montevideo, sin zona, como la escribe un juzgado (con la de una máquina en UTC, de 21 a 24 ya sería mañana)."""
    return datetime.datetime.now(politicas.TZ).replace(tzinfo=None, second=0, microsecond=0)


def _paso_y_anclas(e, ahora=None):
    """(paso, [ancla del paso 0, ancla del 1, …]). Un escenario que nadie tocó queda en el paso 0, anclado la primera vez
    que alguien lo consulta (y se guarda, para que la fecha no se corra)."""
    estado = leer_estado()
    fila = estado.get(e["nombre"])
    if not fila:
        fila = {"paso": 0, "anclas": [(ahora or _ahora()).isoformat()]}
        estado[e["nombre"]] = fila
        _guardar_estado(estado)
    return fila["paso"], [datetime.datetime.fromisoformat(a) for a in fila["anclas"]]


def avanzar(nombre, ahora=None, fuente=None):
    """Suma el paso siguiente del escenario. Devuelve el paso nuevo; ValueError si no quedan más."""
    e = escenarios(fuente)[nombre]
    paso, anclas = _paso_y_anclas(e, ahora)
    if paso + 1 >= len(e["pasos"]):
        raise ValueError(f"{nombre}: ya está en su último paso ({paso})")
    estado = leer_estado()
    estado[nombre] = {"paso": paso + 1, "anclas": [a.isoformat() for a in anclas] + [(ahora or _ahora()).isoformat()]}
    _guardar_estado(estado)
    return paso + 1


def reiniciar(nombre=None):
    estado = leer_estado()
    if nombre:
        estado.pop(nombre, None)
    else:
        estado = {}
    _guardar_estado(estado)


_MARCA = re.compile(r"\{(barra|larga|hora)([+-]\d+)([dm])\}")


def llenar(texto, ancla):
    """Las marcas de fecha y hora, relativas al ancla del paso."""
    def una(m):
        cuanto = int(m.group(2))
        t = ancla + (datetime.timedelta(days=cuanto) if m.group(3) == "d" else datetime.timedelta(minutes=cuanto))
        if m.group(1) == "barra":
            return t.strftime(fechas.CORTA_COMPLETA)
        if m.group(1) == "hora":
            return f"{t.hour}.{t.minute:02d}"
        return f"{t.day} de {MESES[t.month - 1]} de {t.year}"
    return _MARCA.sub(una, texto)


def movimientos(e, ahora=None):
    """Los movimientos visibles en el paso actual, del más nuevo al más viejo (como los lista el Poder Judicial)."""
    paso, anclas = _paso_y_anclas(e, ahora)
    salida = []
    for i in range(paso + 1):
        for m in e["pasos"][i]:
            fila = {"fecha": "", "tipo": "", "decreto": "", "vencimiento": "", "sede": e.get("sede", ""), **m}
            salida.append({k: llenar(str(v), anclas[i]) for k, v in fila.items()})
    return list(reversed(salida)), anclas


def texto_de_decreto(e, nro, ahora=None):
    paso, anclas = _paso_y_anclas(e, ahora)
    for i in range(paso + 1):
        if any(m.get("decreto") == nro for m in e["pasos"][i]):
            return llenar(e["decretos"].get(nro, ""), anclas[i])
    return ""


# --- la respuesta SOAP ---------------------------------------------------------------------------------------------------

def _valor(cuerpo, etiqueta):
    m = re.search(rf"<{etiqueta}[^>]*>(.*?)</{etiqueta}>", cuerpo, re.S)
    return (m.group(1).strip() if m else "").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")


def _sobre(interior):
    return ET.fromstring('<?xml version="1.0" encoding="UTF-8"?><Envelope><Body>' + interior + "</Body></Envelope>")


def responder(url, cuerpo, soap_action):
    """Lo que contestaría el Poder Judicial, como un árbol XML igual al que devuelve `post_soap`. Se exige antes que nada."""
    exigir()
    iue = _valor(cuerpo, "iue")
    e = _por_iue(iue)
    if "Decreto" in soap_action:
        texto = texto_de_decreto(e, _valor(cuerpo, "nro_decreto")) if e else ""
        return _sobre(f"<texto_decreto>{escape(texto)}</texto_decreto>")
    if not e:
        return _sobre(f"<resultado><estado>{ESTADO_NO_ENCONTRADO}</estado><movimientos/></resultado>")
    paso, _ = _paso_y_anclas(e)
    otro = (e.get("estados") or [None] * (paso + 1))[paso]
    if otro:
        return _sobre(f"<resultado><estado>{escape(otro)}</estado><movimientos/></resultado>")
    movs, _ = movimientos(e)
    items = "".join("<item>" + "".join(f"<{k}>{escape(v)}</{k}>" for k, v in m.items()) + "</item>" for m in movs)
    return _sobre(
        "<resultado>"
        f"<estado>{ESTADO_ENCONTRADO}</estado><origen>{escape(e.get('origen', ''))}</origen>"
        f"<expediente>{escape(e['iue'])}</expediente><caratula>{escape(e['caratula'])}</caratula>"
        f"<abogado_actor>{escape(e.get('abogado_actor', ''))}</abogado_actor>"
        f"<abogado_demandante>{escape(e.get('abogado_demandante', ''))}</abogado_demandante>"
        f"<movimientos>{items}</movimientos></resultado>")


def main(argv):
    """python3 pj_inventado.py lista | avanzar <escenario> | listo <escenario> | reiniciar [<escenario>] | sede"""
    import sys
    if os.environ.get("DATABASE_URL"):
        exigir({**os.environ, VARIABLE: "1", "BASE_URL": os.environ.get("BASE_URL") or "http://127.0.0.1"})
    if not argv or argv[0] == "lista":
        estado = leer_estado()
        for nombre, e in escenarios().items():
            paso = (estado.get(nombre) or {}).get("paso", 0)
            print(f"{nombre:28} {e['iue']:16} paso {paso} de {len(e['pasos']) - 1}  {e.get('descripcion', '')}")
        return 0
    if argv[0] == "avanzar" and len(argv) == 2:
        print(f"{argv[1]}: paso {avanzar(argv[1])}")
        if os.environ.get("DATABASE_URL"):
            n = listo_para_chequeo(os.environ["DATABASE_URL"], escenarios()[argv[1]]["iue"])
            print(f"listo para el próximo chequeo del worker ({n} expediente{'s' if n != 1 else ''})")
            print(f"sede inventada con dirección en la tabla de sedes ({sembrar_sede(os.environ['DATABASE_URL'])})")
        return 0
    if argv[0] == "listo" and len(argv) == 2:
        if not os.environ.get("DATABASE_URL"):
            print("listo necesita DATABASE_URL (la base del banco)", file=sys.stderr)
            return 2
        n = listo_para_chequeo(os.environ["DATABASE_URL"], escenarios()[argv[1]]["iue"])
        print(f"listo para el próximo chequeo del worker ({n} expediente{'s' if n != 1 else ''})")
        return 0
    if argv[0] == "reiniciar":
        reiniciar(argv[1] if len(argv) > 1 else None)
        print("reiniciado")
        return 0
    if argv[0] == "sede":
        if not os.environ.get("DATABASE_URL"):
            print("sede necesita DATABASE_URL (la base del banco)", file=sys.stderr)
            return 2
        print(f"sede inventada con dirección en la tabla de sedes ({sembrar_sede(os.environ['DATABASE_URL'])})")
        return 0
    print(main.__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
