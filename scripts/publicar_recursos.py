#!/usr/bin/env python3
"""
Armar `datos/recursos_legales.json` desde el directorio semilla.

Qué hace, y por qué no es un `cp`: el semilla trae
**`verificado_en` como UNA CADENA** —la fecha en que el agente lo armó— y
`recursos.py` espera **un diccionario por bloque**, porque la vigencia es por
bloque: al vencer se cae el bloque y no el recurso. Son dos formas distintas del
mismo campo, y nadie las había cruzado: medido, `recursos.vigente`
y `recursos.por_vencer` **revientan** con el semilla tal cual
(`'str' object has no attribute 'get'`), y `por_vencer` lo llama el resumen
diario.

**Las fechas del semilla no se copian, y esa es la decisión**: «fechas de verificación solo donde alguien nuestro verificó». La
fecha del semilla es del agente que lo armó leyendo las fuentes, y su propio
`_meta` lo dice: «el agente de seguimiento debe re-verificar contra la fuente y
marcar cambios». O sea que **no es una comprobación nuestra**, y escribirla como
si lo fuera es exactamente lo que la vigencia existe para no hacer: una fecha
dice hasta cuándo alguien VERIFICÓ, no hasta cuándo nos gustaría que valiera
(el corolario de R5).

**Así que salen todas en `null`, y eso no es un hueco: es lo diseñado.** `null`
no es vencido —el bloque se muestra— y la línea del resumen cuenta los que no
tienen fecha nuestra, «un número que si no baja dice que la re-verificación no
corre» (pieza 4). Con los 16 en `null`, ese número arranca en 16 y es la
señal de que falta verificar, en vez de un aviso que nunca suena.

**Lo que sí se conserva: `fuente_url`**, que es lo único que hace posible
re-verificar, y todo el resto del recurso tal como vino.

Es idempotente: con el mismo semilla produce el mismo archivo.

Uso:
    python3 scripts/publicar_recursos.py # dice qué haría
    python3 scripts/publicar_recursos.py --aplicar # escribe datos/
"""

import json
import pathlib
import re
import sys
import unicodedata

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SEMILLA = RAIZ / "local" / "defensorias" / "recursos_legales_uy.json"
EXTRACCION = RAIZ / "local" / "defensorias" / "defensorias.json"
GUIA = RAIZ / "local" / "guia"
DESTINO = RAIZ / "datos" / "recursos_legales.json"

BLOQUES = ("contacto", "personas")

# Las dos fuentes de oficinas, y por qué cada una.
# **el semilla no es una extracción: es un resumen.** Su `_meta` lista once
# `fuentes_madre` —entre ellas la página de ADEPU y la guía del Poder Judicial—
# y las resumió en **una entrada por SERVICIO** en vez de extraer sus oficinas.
# Medido: el semilla son 16 entradas con **1 dirección, 0
# teléfonos, 0 correos y 0 personas**, mientras la extracción de ADEPU tiene
# **46 oficinas con 294 personas** y la guía **42 defensorías con sus 42
# correos**. Con eso publicado, el directorio era la cáscara.
# La guía va de base y adepu completa, y no al revés: la guía es del propio
# Poder Judicial, se bajó y **las 42 tienen correo, teléfono,
# dirección, departamento y localidad**; el PDF de ADEPU es de **abril de 2025**
# y lo único que tiene y la guía no son **las personas**. Es la misma forma que
# `completar_sedes.py`: se llena el campo vacío, no se pisa nada.
# CÓMO APAREAN, medido: **33 de los 35 correos de ADEPU están en la guía** y
# **35 de los 46 títulos coinciden exactos**, así que la llave es el correo de
# oficina y, si no hay, el título normalizado.
FUENTE_ADEPU = "https://adepu.uy/servicio-de-la-defensoria-publica-en-el-uruguay/"
FUENTE_GUIA = "https://www.poderjudicial.gub.uy/guia-de-oficinas"


def _de_oficina(correos):
    """Los correos cuya PARTE LOCAL dice que son de una oficina, nunca por el
    dominio. La regla es la del extractor —una sola definición— y acá se
    aplica a los de la guía, que no pasaban por ella.
    """
    # Importado acá adentro y con la raíz en el path: este script corre tanto
    # como módulo (`python -m scripts.publicar_recursos`) como suelto.
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    from scripts.extraer_defensorias import CORREO_DE_OFICINA
    return [c for c in (correos or [])
            if c and CORREO_DE_OFICINA.match(c.split("@")[0])]


def _norm(s):
    """Minúsculas, sin tildes y sin puntuación: para aparear, nunca para mostrar."""
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _id(*partes):
    return "-".join(_norm(p).replace(" ", "-") for p in partes if p)


def defensorias(extraccion, fichas):
    """Una entrada por oficina de la Defensoría: la guía de base, ADEPU completando.

    DEVUELVE (recursos, cuántas aparearon). La guía manda en el contacto —es del
    propio Poder Judicial y más fresca— y de ADEPU entran **las personas**, que
    la guía no tiene, y las oficinas que la guía no lista por separado.

    La llave es el correo de oficina y si no el título, medido: 33 de los 35
    correos de ADEPU están en la guía y 35 de los 46 títulos coinciden exactos.
    """
    por_correo, por_titulo = {}, {}
    for o in extraccion:
        for c in o.get("correos") or []:
            por_correo.setdefault(c.lower(), o)
        por_titulo.setdefault(_norm(o.get("oficina")), o)

    salida, apareadas, usadas = [], 0, set()
    for f in fichas:
        correos = _de_oficina(f.get("correo_electronico"))
        par = next((por_correo[c.lower()] for c in correos if c.lower() in por_correo), None)
        par = par or por_titulo.get(_norm(f.get("titulo")))
        if par is not None:
            apareadas += 1
            usadas.add(id(par))
        salida.append(_recurso(
            ident=_id(f.get("titulo")),
            nombre=f.get("titulo"), lugar=f.get("departamento"),
            localidad=f.get("localidad"), direccion=f.get("direccion"),
            telefono=f.get("telefono"), correos=correos,
            personas=(par or {}).get("personas") or [],
            fuente=FUENTE_GUIA))

    # Las que la guía no lista: entran con lo de ADEPU y su propia fuente. Son
    # oficinas de verdad —DINADEF y las especializadas de la capital—, y dejarlas
    # afuera sería publicar menos de lo que sabemos.
    for o in extraccion:
        if id(o) in usadas:
            continue
        salida.append(_recurso(
            ident=_id(o.get("oficina"), o.get("lugar")),
            nombre=o.get("oficina"), lugar=o.get("lugar"), localidad=None,
            direccion=o.get("direccion"), telefono=o.get("telefono"),
            correos=o.get("correos") or [], personas=o.get("personas") or [],
            fuente=FUENTE_ADEPU))
    return salida, apareadas


SERVICIO_DEFENSORIA = "asesoramiento y representación en juicio"
SERVICIO_MEDIACION = "mediación, información, asesoramiento y derivación"


def _recurso(ident, nombre, lugar, localidad, direccion, telefono, correos,
             personas, fuente, servicio=SERVICIO_DEFENSORIA):
    """Un recurso con los campos que `recursos.CAMPOS` reparte entre los dos
    bloques: lo de contacto se cae junto y las personas por su lado."""
    r = {"id": ident, "nombre": nombre, "tipo": "estatal",
         "servicio": servicio,
         "cobertura": lugar, "fuente_url": fuente}
    if localidad and _norm(localidad) != _norm(lugar):
        r["cobertura"] = f"{lugar} ({localidad})"
    if direccion:
        r["direccion"] = direccion
    if telefono:
        r["telefono"] = telefono
    if correos:
        r["correos"] = correos
    if personas:
        r["personas"] = personas
    return r


def centros_de_mediacion(fichas):
    """Los centros de mediación de la guía, uno por oficina.

    No tienen personas —la guía no las trae— así que su bloque `personas` no
    existe y `recursos._tiene` no lo cuenta, que es lo correcto: un bloque vacío
    no vence.
    """
    return [_recurso(ident=_id(f.get("titulo")),
                     nombre=f.get("titulo"), lugar=f.get("departamento"),
                     localidad=f.get("localidad"), direccion=f.get("direccion"),
                     telefono=f.get("telefono"),
                     correos=_de_oficina(f.get("correo_electronico")),
                     personas=[], fuente=FUENTE_GUIA,
                     servicio=SERVICIO_MEDIACION)
            for f in fichas]


def sin_repetidos(oficinas):
    """Las oficinas con un `id` único, agregando el lugar al que choca.

    Un ID repetido no falla, pisa: dos oficinas con el mismo id se leen como una
    sola y la otra desaparece del directorio sin que nada lo diga. Los
    títulos de la guía son únicos, así que esto muerde con las de ADEPU, cuyo
    nombre se repite entre departamentos.
    """
    vistos, salida = set(), []
    for o in oficinas:
        base = o["id"]
        n = 2
        while o["id"] in vistos:
            o = dict(o, id=f"{base}-{n}")
            n += 1
        vistos.add(o["id"])
        salida.append(o)
    return salida


def convertir(semilla, oficinas=(), copiado_el=None):
    """El directorio publicable, con `verificado_en` por bloque y sin fechas.

    Devuelve (datos, cuántos recursos, cuántas fechas del semilla se dejaron
    afuera), para que quien corre esto vea lo segundo y no lo descubra después.

    `oficinas` son las que salen de las extracciones. Van
    DESPUÉS de los servicios: lo primero que alguien necesita leer es qué es
    cada servicio y quién puede usarlo, y recién después a dónde ir.

    `copiado_el` es el día en que se arma el archivo (una `date`), y va a `_meta.copiado_el`: /ayuda-gratuita lo da como
    la fecha de lo que publicaban las fuentes. No es una verificación nuestra, que va por bloque y en null.
    """
    recursos = list(semilla.get("recursos") or [])
    # `sedes_montevideo` se cae del paraguas cuando entran las oficinas: son las
    # mismas de la capital escritas en otra forma, y el mismo hecho en dos
    # lugares diverge solo.
    if oficinas:
        recursos = [{k: v for k, v in r.items() if k != "sedes_montevideo"}
                    if r.get("id") == "defensoria-publica" else r
                    for r in recursos]
    recursos += list(oficinas)
    descartadas = 0
    salida = []
    for recurso in recursos:
        copia = dict(recurso)
        crudo = copia.get("verificado_en")
        if crudo and not isinstance(crudo, dict):
            descartadas += 1
        # Por bloque y en `null`: la forma que `recursos.py` espera, y sin
        # ninguna fecha, porque ninguna es una comprobación nuestra.
        copia["verificado_en"] = {b: None for b in BLOQUES}
        salida.append(copia)
    return ({
        "_meta": {
            "descripcion": (
                "Directorio de asesoramiento jurídico gratuito que publica el "
                "pie de los avisos. Lo arma `scripts/publicar_recursos.py` "
                "desde el semilla de `local/`."),
            "de": SEMILLA.name,
            **({"copiado_el": copiado_el.isoformat()} if copiado_el else {}),
            "verificado_en": (
                "Las fechas van por bloque y en null hasta que alguien nuestro "
                "verifique contra la fuente: una fecha dice hasta cuándo "
                "alguien verificó, no hasta cuándo nos gustaría que valiera. "
                "null no es vencido y el bloque se muestra."),
        },
        "recursos": salida,
    }, len(salida), descartadas)


def _leer(ruta, clave):
    """La lista de esa clave, o vacía si el archivo no está o no se puede leer.
    Vive en `local/`, así que en otra máquina puede no existir."""
    if ruta is None or not ruta.exists():
        return []
    try:
        return json.loads(ruta.read_text(encoding="utf-8")).get(clave) or []
    except (json.JSONDecodeError, UnicodeDecodeError, OSError, AttributeError):
        return []


def _ultima_guia():
    """El volcado más nuevo de la guía de oficinas, o None."""
    volcados = sorted(GUIA.glob("guia-*.json")) if GUIA.exists() else []
    return volcados[-1] if volcados else None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    aplicar = "--aplicar" in argv

    if not SEMILLA.exists():
        print(f"no está el semilla: {SEMILLA}", file=sys.stderr)
        return 1
    try:
        semilla = json.loads(SEMILLA.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"el semilla no se puede leer: {type(e).__name__}", file=sys.stderr)
        return 1

    # Las oficinas, de las dos extracciones. Si alguna no está, se dice y se
    # publica lo que haya: un directorio con los servicios es menos de lo que
    # queremos y sigue siendo cierto. Lo que no se hace es publicar en silencio.
    oficinas, apareadas = [], 0
    extraccion = _leer(EXTRACCION, "oficinas")
    fichas = _leer(_ultima_guia(), "fichas")
    defs_guia = [f for f in fichas if "defensor" in _norm(f.get("titulo"))]
    med_guia = [f for f in fichas if "centro de mediacion" in _norm(f.get("titulo"))]
    if extraccion or defs_guia:
        oficinas, apareadas = defensorias(extraccion, defs_guia)
    oficinas = sin_repetidos(oficinas + centros_de_mediacion(med_guia))
    print(f"oficinas: {len(oficinas)} "
          f"(defensorías de la guía: {len(defs_guia)}, de ADEPU: {len(extraccion)}, "
          f"aparearon: {apareadas}; centros de mediación: {len(med_guia)})")
    con_personas = sum(1 for o in oficinas if o.get("personas"))
    print(f"  con personas: {con_personas} | con correo: "
          f"{sum(1 for o in oficinas if o.get('correos'))} | con teléfono: "
          f"{sum(1 for o in oficinas if o.get('telefono'))}")
    if not oficinas:
        print("  OJO: ninguna extracción disponible; se publica solo el semilla, "
              "que es la cáscara (B42)", file=sys.stderr)

    sys.path.insert(0, str(RAIZ))
    import fechas
    datos, cuantos, descartadas = convertir(semilla, oficinas, copiado_el=fechas.hoy())
    if not cuantos:
        print("el semilla no trae ningún recurso: no se publica nada",
              file=sys.stderr)
        return 1

    texto = json.dumps(datos, ensure_ascii=False, indent=2) + "\n"
    print(f"recursos: {cuantos}")
    print(f"fechas del semilla que NO se copian: {descartadas} "
          f"(son del agente que lo armó, no de una verificación nuestra)")
    print(f"destino: {DESTINO.relative_to(RAIZ)}")
    if not aplicar:
        print("\n(no se escribió nada: corré con --aplicar)")
        return 0

    # Se valida todo y se escribe una vez: si el resultado no se puede
    # cargar con el mismo lector que lo va a leer en producción, no se escribe.
    sys.path.insert(0, str(RAIZ))
    import recursos as mod
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        prueba = pathlib.Path(d) / "recursos_legales.json"
        prueba.write_text(texto, encoding="utf-8")
        cargados = mod.cargar(prueba)
        if not cargados or len(cargados) != cuantos:
            print("NO: el archivo que iba a escribir no lo carga `recursos.py`",
                  file=sys.stderr)
            return 1
        # Y que no reviente lo que el resumen llama todos los días
        mod.por_vencer(cargados)

    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    DESTINO.write_text(texto, encoding="utf-8")
    print("\nescrito, y verificado con el mismo lector que lo usa en producción")
    return 0


if __name__ == "__main__":
    sys.exit(main())
