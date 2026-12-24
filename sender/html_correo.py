"""La parte HTML de cada correo: mínima y linda, a partir del mismo texto.

`a_html(texto, asunto) -> str` devuelve el documento HTML completo. La parte `text/plain` es la fuente y
esta función la viste. Lo que la HTML AGREGA y el texto no tiene:
- La marca «expe» de arriba, `aria-hidden` (el lector de pantalla ya la oye en el remitente y en el pie);
- El `<h1>`, que repite el ASUNTO del correo (el test lo compara contra el asunto); en el aviso de
  novedad es la primera línea del cuerpo, «Novedad en «apodo»», porque el asunto no lleva el apodo (R1);
- El rótulo de cada botón (`textos.CORREO_BOTONES`, según la frase que lo precede) y, al final de la
  caja, la dirección de respaldo «Si el botón no funciona…»;
- La firma («Muchas gracias, / expe / expe.com.uy»), siempre al final de la caja;
- En un día de la lista, « · ahora está en …» cuando la ubicación es de ese día.
Y lo que SACA del texto, porque pasa a otro lugar: la primera línea del aviso de novedad (sube al
`<h1>`), la firma si el texto ya la trae, la frase corta que termina en «:» antes de un enlace (entra en
el botón) y la línea «Desde el D está en X.» cuando se funde con el día D.

Lo que agrega este diseño es todo de forma y nada de texto:
- **Una tarjeta sobre el fondo del sitio** (los colores de `web/plantillas/base.html`, en claro y oscuro),
  armada con tablas `role="presentation"` para que Outlook de escritorio respete los 600 px;
- **La marca arriba**, chica y sin línea debajo;
- **Todo el cuerpo es la región principal** (`<div role="main">`, sin estilo): el lector de pantalla puede saltar ahí;
- **El pie aparte**: desde «Ver todos tus expedientes» o desde el pie fijo (`textos.PIE`, la misma
  constante) hasta el final, en letra de 15 px y color de apoyo, separado por una línea;
- **El enlace principal es el botón lleno del sitio** (uno por correo); si el renglón de arriba es corto y
  termina en «:», ese renglón entra en el botón y le da nombre: el lector dice «Para leer la resolución
  completa, entrá acá:» antes de la dirección, que sigue a la vista debajo;
- **Cada día de la lista** (`textos.LINEA_DIA`) va con la fecha en negrita y una barra a la izquierda;
- **Las secciones del resumen diario** (un renglón en mayúsculas y renglones sangrados) van con su título
  marcado (`<h2>`) y los números en letra de ancho fijo, para que las columnas sigan alineadas;
- **Los enlaces secundarios** (la cuenta `/m/`, la baja `/b/`, apagar edictos `/apagar`) van subrayados:
  el oro del sitio da 2,7:1 contra el texto, y sin subrayado el enlace se distinguiría solo por el color.

Qué sigue sin hacer, a propósito: ninguna imagen embebida y ninguna remota que no sea el logo de expe (del mismo origen que los enlaces, sin rastreo); ninguna hoja de estilo ni fuente de
afuera; ningún enlace con rastreo; ningún preheader (R1 alcanza a la HTML entera).
"""
import html
import re

import textos

ANCHO_MAXIMO = 600
RUTA_DEL_LOGO = "/static/"  # `web/static/correo-logo.png` y `correo-logo-2x.png` (`scripts/generar_logo_correo.py`)
# Una línea de este largo o más es una línea que el texto cortó a ~70 columnas: sigue en la próxima.
LARGO_DE_CORTE = 55
LARGO_DE_FRASE_DE_ENLACE = 90  # La frase que antecede a un enlace secundario puede ser más larga que la de un botón («Si no querés recibir más estos avisos, dejá de recibirlos acá:»)
_URL = re.compile(r"https?://[^\s<>\"]+")
_FINALES = ".,;:)»"
# Los enlaces que NO son la acción principal del correo: van subrayados en el renglón, nunca como botón.
_SECUNDARIOS = ("/m/", "/c/", "/b/", "/apagar")
PILA_DE_LETRA = "-apple-system,'Segoe UI',Roboto,system-ui,sans-serif"
PILA_FIJA = "ui-monospace,Menlo,Consolas,'Liberation Mono',monospace"

# El diseño de los correos: fondo `#f4f2ec`, caja blanca de 12 px, botón ámbar `#e8c46a` con texto
# `#1a1606`, secundario con borde `#d6c9a4`, barra ámbar del movimiento. El gris del enlace de respaldo y el del aviso
# legal (`#6f6c63`) son más oscuros que los del diseño porque el objetivo de accesibilidad del producto es AA (4,5:1). El aviso
# legal va fuera de la caja: se mide contra `fondo`, no contra el blanco.
CLARO = dict(fondo="#f4f2ec", superficie="#ffffff", texto="#1f1e1a", apoyo="#555555", resp="#6f6c63", legal="#6f6c63", linea="#ece8de",
             borde_sec="#d6c9a4", boton="#e8c46a", sobre_boton="#1a1606", barra="#e8c46a", enlace="#1f1e1a")
OSCURO = dict(fondo="#12120e", superficie="#1a1a15", texto="#f2f0ea", apoyo="#b3aea3", resp="#a39e93", legal="#a39e93", linea="#302f28",
              borde_sec="#6b5f3a", boton="#e8c46a", sobre_boton="#1a1606", barra="#e8c46a", enlace="#e8c46a")
C = CLARO

_PREFIJO_DIA, _RESTO_DIA = textos.LINEA_DIA.split("{fecha}")
_DIA = re.compile("^" + re.escape(_PREFIJO_DIA) + r"(\d{1,2}/\d{1,2}/\d{4})("
                  + re.escape(_RESTO_DIA.split("{titulo}")[0]) + ")")
_CUENTA = textos.CUENTA_PIE.split("{")[0]
_MENOS = textos.CORREO_MENOS_AVISOS.split("{")[0]


def _normal(texto):
    return " ".join(texto.split())


def _partir(url):
    """La puntuación final no es parte de la dirección."""
    resto = ""
    while url and url[-1] in _FINALES:
        resto, url = url[-1] + resto, url[:-1]
    return url, resto


def _es_acceso(texto):
    """«Este es tu enlace de acceso a expe:» presenta el enlace de la cuenta como el botón principal del correo (con la dirección a la vista al pie)."""
    return bool(texto) and texto[-1].rstrip().endswith(":") and "enlace de acceso" in _sin_marcas(texto[-1])


def _es_secundario(url):
    return any(t in url for t in _SECUNDARIOS) or "/erroneo" in url  # «Edicto erróneo»


def _sin_marcas(texto):
    """La frase en minúscula y sin tildes, para compararla con las expresiones de `textos.CORREO_BOTONES`."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn").strip()


def _texto_del_enlace(url):
    """El texto de un enlace SECUNDARIO (la cuenta, la baja, apagar), o None: la dirección entera se corta en medio de una palabra en el teléfono."""
    # `/b/<token>/borrar` es BORRAR TODO y no la baja de un expediente: se mira primero, porque también contiene `/b/`
    if "/apagar#nombre" in url:
        return textos.CORREO_ENLACE_BORRAR_NOMBRE
    for fragmento, etiqueta in (("/borrar", textos.CORREO_ENLACE_BORRAR), (textos.ANCLA_MENOS_AVISOS, textos.CUENTA_BOTON_MENOS),
                                ("/m/", textos.CORREO_ENLACE_CUENTA), ("/b/", textos.CORREO_ENLACE_BAJA),
                                ("/apagar", textos.CORREO_ENLACE_APAGAR)):
        if fragmento in url:
            return etiqueta
    # «Edicto erróneo»: aparte, para no mover la tabla de arriba.
    return textos.CORREO_ENLACE_ERRONEO if "/erroneo" in url else None


def _etiqueta_del_boton(frase):
    """Lo que dice el botón, según la frase que lo precede; sin frase conocida, el texto por defecto (nunca una frase que termina en dos puntos)."""
    plano = _sin_marcas(frase or "")
    for expresion, etiqueta in textos.CORREO_BOTONES:
        if re.search(expresion, plano):
            return etiqueta
    return textos.CORREO_BOTON_POR_DEFECTO


class _PideEntrar(str):
    """Un renglón con un enlace que la frase anterior presentaba como «entrá acá»: su texto es «Entrar a expe»."""


def _enlazar(linea, entrar=False):
    """Escapa la línea y convierte cada dirección en un enlace subrayado con su propio texto.

    Un enlace secundario que cierra la línea es un enlace con texto («Ver todos tus expedientes») y reemplaza a la línea entera, que es la frase y la dirección."""
    partes, ultimo = [], 0
    for m in _URL.finditer(linea):
        url, resto = _partir(m.group(0))
        etiqueta = _texto_del_enlace(url) if _es_secundario(url) and not resto and not linea[m.end():].strip() else None
        if etiqueta == textos.CORREO_ENLACE_CUENTA and entrar:
            etiqueta = textos.CORREO_ENLACE_ENTRAR  # puede ser de quien solo vigila edictos: no es «Tus expedientes»
        if etiqueta:
            partes = []
            texto_del_enlace = etiqueta
        else:
            partes.append(html.escape(linea[ultimo:m.start()]))
            texto_del_enlace = url
        partes.append(f'<a class="x-enlace" href="{html.escape(url, quote=True)}" style="color:{C["enlace"]};'
                      f'text-decoration:underline;word-break:break-all;overflow-wrap:anywhere">'
                      f'{html.escape(texto_del_enlace)}</a>{html.escape(resto)}')
        ultimo = m.end()
    partes.append(html.escape(linea[ultimo:]))
    return "".join(partes)


def _unir(lineas):
    """Los renglones de un párrafo: los cortados por largo se juntan con un espacio, los cortos con `<br>`."""
    # La frase corta que antecede a un enlace secundario («Para dejar de seguir este expediente:») sale: el enlace ya trae su texto
    lineas = [l for i, l in enumerate(lineas)
              if not (l.rstrip().endswith(":") and len(l.strip()) < LARGO_DE_FRASE_DE_ENLACE and not _URL.search(l) and i + 1 < len(lineas)
                      and _URL.fullmatch(lineas[i + 1].strip()) and _es_secundario(lineas[i + 1]) and _texto_del_enlace(lineas[i + 1].strip()))]
    salida = []
    for i, l in enumerate(lineas):
        salida.append(_enlazar(l.strip(), isinstance(l, _PideEntrar)))
        if i < len(lineas) - 1:
            salida.append(" " if len(l.rstrip()) >= LARGO_DE_CORTE else "<br>")
    return "".join(salida)


def _parrafo(lineas, clase="x-texto", margen="0 0 16px", tamano="16px"):
    return f'<p class="{clase}" style="margin:{margen};font-size:{tamano};line-height:1.55">{_unir(lineas)}</p>'


def _boton(linea, frase=None):
    """El enlace principal: el botón del diseño (ámbar `#e8c46a`, texto `#1a1606`, 12 px por 20 px, 15 px en 600, esquinas de 8 px), centrado y del ancho de su texto, en una celda con
    `bgcolor` para Outlook. El botón dice la ACCIÓN; la dirección de respaldo («Si el botón no funciona…») va al final de la caja, después de la firma."""
    url, resto = _partir(linea.strip())
    # El de «primero el detalle» trae una frase larga delante, que no entra como rótulo: lo dice la dirección.
    rotulo = (textos.CORREO_BOTONES[0][1] if "/edictos/alta/verificar/" in url and url.endswith("/detalle")
              # La frase del cambio de términos queda a la vista, así que el rótulo también sale de la dirección.
              else textos.TERMINOS_CORREO_BOTON if url == textos.TERMINOS_CAMBIOS_URL
              # La confirmación de dirección: su frase es larga y queda a la vista, así que el rótulo sale de la dirección.
              else textos.CORREO_BOTONES[0][1] if frase is None and "/alta/verificar/" in url
              else _etiqueta_del_boton(frase))
    return (f'<table role="presentation" align="left" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0;border-collapse:separate"><tr>'
            f'<td class="x-boton" bgcolor="{C["boton"]}" style="background:{C["boton"]};border-radius:8px">'
            f'<a class="x-boton-a" href="{html.escape(url, quote=True)}" style="display:block;padding:12px 20px;font-size:15px;font-weight:600;line-height:1;'
            f'color:{C["sobre_boton"]};text-decoration:none;text-align:center;font-family:{PILA_DE_LETRA}">{html.escape(rotulo)}</a></td></tr></table><div style="clear:both;font-size:0;line-height:0">&nbsp;</div>'
            + (f'<p class="x-texto" style="margin:0 0 16px;font-size:16px;line-height:1.55">{html.escape(resto)}</p>' if resto else ""))


def _boton_secundario(url, etiqueta, *otros, arriba="24px"):
    """El botón secundario del diseño (borde de 1,5 px `#d6c9a4`, texto `#1f1e1a`, mismo tamaño que el principal). Con más de uno (`otros` = pares (url, etiqueta)) van uno debajo del otro,
    con 10 px de aire, todos del ancho del texto más largo, que sale de la tabla misma y NO de un ancho mínimo fijo."""
    filas = []
    pares = ((url, etiqueta),) + otros
    for k, (u, e) in enumerate(pares):
        filas.append(f'<tr><td class="x-boton-2" style="border:1.5px solid {C["borde_sec"]};border-radius:8px;background:{C["superficie"]}">'
                     f'<a class="x-boton-2-a" href="{html.escape(u, quote=True)}" style="display:block;padding:12px 20px;font-size:15px;font-weight:600;line-height:1;'
                     f'color:{C["texto"]};text-decoration:none;text-align:center;font-family:{PILA_DE_LETRA}">{html.escape(e)}</a></td></tr>'
                     + ('<tr><td style="height:10px;line-height:10px;font-size:0">&nbsp;</td></tr>' if k < len(pares) - 1 else ""))
    return (f'<table role="presentation" align="left" cellpadding="0" cellspacing="0" border="0" style="margin:{arriba} 0 24px;border-collapse:separate">'
            + "".join(filas) + '</table><div style="clear:both;font-size:0;line-height:0">&nbsp;</div>')


def _dia(lineas, ubicacion=None):
    """Un día de la lista, como el bloque del movimiento del diseño: barra ámbar de 3 px, arriba en negrita QUÉ PASÓ y debajo, en 15 px gris, «fecha · ahora está en …»."""
    m = _DIA.match(lineas[0])
    fecha = m.group(1)
    titulo = lineas[0][m.end():].strip().rstrip(".")
    sub = fecha + (f" · ahora está en {ubicacion[0]}" if ubicacion and ubicacion[1] == fecha else "")
    resto = "".join(f'<br><span class="x-apoyo" style="font-size:15px;color:{C["apoyo"]}">{html.escape(l.strip())}</span>' for l in lineas[1:])
    return (f'<div class="x-dia" style="margin:0 0 16px;padding:8px 0 8px 14px;border-left:3px solid {C["barra"]}">'
            f'<b class="x-texto" style="display:block;font-size:16px;font-weight:700">{html.escape(titulo)}</b>'
            f'<span class="x-apoyo" style="font-size:15px;color:{C["apoyo"]}">{html.escape(sub)}</span>{resto}</div>')


def _es_seccion(lineas):
    """Una sección del resumen diario: un renglón en mayúsculas y abajo renglones sangrados."""
    cabeza = lineas[0]
    return (len(lineas) > 1 and not cabeza.startswith(" ") and cabeza == cabeza.upper()
            and any(c.isalpha() for c in cabeza) and all(l.startswith("  ") for l in lineas[1:]))


def _seccion(lineas):
    filas = "\n".join(_enlazar(l.rstrip()) for l in lineas[1:])
    return (f'<h2 class="x-apoyo" style="margin:24px 0 6px;font-size:13px;line-height:1.3;letter-spacing:.06em;'
            f'color:{C["apoyo"]}">{html.escape(lineas[0].strip())}</h2>'
            f'<div style="margin:0 0 16px;font-family:{PILA_FIJA};font-size:14px;line-height:1.5;'
            f'white-space:pre-wrap;overflow-x:auto">{filas}</div>')


def _bloque(lineas, en_pie=False, ubicacion=None):
    """Un bloque de texto (entre líneas en blanco) a su forma: lista, sección, advertencia, días, botón o párrafo."""
    if all(l.lstrip().startswith(("- ", "* ")) for l in lineas):
        items = "".join(f'<li style="margin:0 0 6px">{_enlazar(l.lstrip()[2:])}</li>' for l in lineas)
        return f'<ul class="x-texto" style="margin:0 0 16px;padding-left:22px">{items}</ul>'
    if en_pie:
        return _parrafo(lineas, "x-apoyo", "0 0 12px")
    if lineas[0].startswith("Nota:"):
        # Una nota al pie del cuerpo: con menos peso que el texto (más chica y en gris de apoyo).
        return f'<p class="x-apoyo" style="margin:28px 0 16px;font-size:13px;line-height:1.5;color:{C["apoyo"]}">{_unir(lineas)}</p>'
    if _es_seccion(lineas):
        return _seccion(lineas)
    salida, texto, dia = [], [], None

    def soltar_texto():
        if texto:
            salida.append(_parrafo(texto))
            texto.clear()

    def soltar_dia():
        nonlocal dia
        if dia:
            salida.append(_dia(dia, ubicacion))
            dia = None

    for l in lineas:
        if _DIA.match(l):
            soltar_texto()
            soltar_dia()
            dia = [l]
        elif dia is not None and l.startswith(" "):
            dia.append(l)
        elif _URL.fullmatch(l.strip()) and _es_acceso(texto):
            # El correo de «Entrar»: la frase de arriba y la dirección COMPLETA a la vista, clickeable (no un botón).
            soltar_dia()
            soltar_texto()
            u = l.strip()
            salida.append(f'<p class="x-texto" style="margin:0 0 16px;font-size:13px;line-height:1.55;word-break:break-all;overflow-wrap:anywhere">'
                          f'<a class="x-enlace" href="{html.escape(u, quote=True)}" style="color:{C["enlace"]};text-decoration:underline">{html.escape(u)}</a></p>')
        elif _URL.fullmatch(l.strip()) and not _es_secundario(l):
            soltar_dia()
            frase = None
            if (texto and texto[-1].rstrip().endswith(":") and len(texto[-1].strip()) < LARGO_DE_CORTE
                    and not _URL.search(texto[-1])):
                frase = texto.pop()
            soltar_texto()
            salida.append(_boton(l, frase))
        elif _URL.fullmatch(l.strip()) and _es_secundario(l) and _texto_del_enlace(l.strip()):
            # El enlace secundario es un enlace con texto, y la frase corta que lo precede («Para dejar de seguir este expediente:») sale: el texto ya la dice
            if (texto and texto[-1].rstrip().endswith(":") and len(texto[-1].strip()) < LARGO_DE_FRASE_DE_ENLACE
                    and not _URL.search(texto[-1])):
                if "entr" in _sin_marcas(texto.pop()):
                    l = _PideEntrar(l)
            texto.append(l)
        elif (m_ := re.fullmatch(r"(.+?):\s+(https?://\S+)", l.strip())) and not _es_secundario(m_.group(2)) and len(m_.group(1)) < LARGO_DE_CORTE \
                and _etiqueta_del_boton(m_.group(1)) != textos.CORREO_BOTON_POR_DEFECTO:
            # «Ver la resolución: https://…» en UN renglón (el recordatorio de audiencia): también es un botón
            soltar_dia()
            soltar_texto()
            salida.append(_boton(m_.group(2), m_.group(1)))
        elif _VISTO.fullmatch(l.strip()):
            # Cuándo consultamos: su propio párrafo, gris y más chico, debajo de la línea que afirma.
            soltar_dia()
            soltar_texto()
            salida.append(f'<p class="x-apoyo" style="margin:0 0 16px;font-size:15px;line-height:1.55;color:{C["apoyo"]}">'
                          f'{html.escape(l.strip())}</p>')
        else:
            soltar_dia()
            texto.append(l)
    soltar_texto()
    soltar_dia()
    return "\n".join(salida)


def _bloques(texto):
    bloques, actual = [], []
    for linea in (texto or "").splitlines():
        if linea.strip():
            actual.append(linea)
        elif actual:
            bloques.append(actual)
            actual = []
    if actual:
        bloques.append(actual)
    return bloques


def _es_baja(bloque):
    """El bloque de la baja de un expediente (`textos.BAJA`): su frase y la dirección `/b/`, que no es la de borrar todo."""
    return bloque[0] == textos.BAJA.split("\n")[0] and len(bloque) == 2 and "/b/" in bloque[1] and "/borrar" not in bloque[1]


def _inicio_del_pie(bloques):
    """El pie empieza en «Menos avisos», en la línea de la cuenta, en la baja de un expediente o en el pie fijo, lo que venga primero. Sin ninguno, no hay pie."""
    pie = _normal(textos.PIE)
    for i, b in enumerate(bloques):
        if b[0].startswith((_MENOS, _CUENTA)) or _normal("\n".join(b)) == pie or _es_baja(b):
            return i
    return len(bloques)


def _reglas(c, prefijo=""):
    """Los colores del modo oscuro, sobre las clases. `!important` porque pisan estilos en línea."""
    return (f"{prefijo}.x-fondo{{background:{c['fondo']} !important}}"
            f"{prefijo}.x-tarjeta{{background:{c['superficie']} !important}}"
            f"{prefijo}.x-texto,{prefijo}.x-titulo{{color:{c['texto']} !important}}"
            f"{prefijo}.x-apoyo{{color:{c['apoyo']} !important}}"
            f"{prefijo}.x-resp,{prefijo}.x-resp a{{color:{c['resp']} !important}}"
            f"{prefijo}.x-resp{{border-color:{c['linea']} !important}}"
            f"{prefijo}.x-legal{{color:{c['legal']} !important}}"
            f"{prefijo}a.x-enlace,{prefijo}.x-firma a{{color:{c['enlace']} !important}}"
            f"{prefijo}.x-boton{{background:{c['boton']} !important}}"
            f"{prefijo}.x-boton-a{{color:{c['sobre_boton']} !important}}"
            f"{prefijo}.x-boton-2{{border-color:{c['borde_sec']} !important;background:{c['superficie']} !important}}"
            f"{prefijo}a.x-boton-2-a{{color:{c['texto']} !important}}"
            f"{prefijo}.x-dia{{border-color:{c['barra']} !important}}")


def _marca(texto, principal=None):
    """El logo de expe arriba de cada correo, como imagen PNG (Gmail no muestra SVG), de 28 px de alto, con `alt="expe"` y su versión de 2x. Como en el diseño
SIN línea debajo y con la palabra «expe» de 18 px al lado.

    La imagen sale del MISMO ORIGEN que los enlaces de expe del correo (`BASE_URL` no llega hasta acá y no se duplica), con una ruta fija y SIN
    parámetros ni token: no es un enlace con rastreo. El origen es el del botón principal (`principal`, siempre un enlace de expe) y, si el correo no tiene botón,
    el del ÚLTIMO enlace del texto (la baja o la cuenta, del pie). Nunca el del primero: en el recordatorio de audiencia y en el edicto de un expediente seguido el
    primer enlace es el mapa de la ficha del juzgado, y el logo se pediría a `www.google.com` y saldría roto. Un correo sin ningún enlace no lleva la imagen y
    queda con la palabra de siempre. La palabra «expe» va al lado, oculta al lector de pantalla, que oye el `alt`."""
    estilo = f'margin:0 0 24px;font-size:18px;font-weight:700;letter-spacing:-.02em;line-height:1.2;color:{C["texto"]}'
    enlaces = _URL.findall(texto or "")
    de_expe = principal or (enlaces[-1] if enlaces else None)
    origen = re.match(r"https?://[^/\s]+", de_expe) if de_expe else None
    if not origen:
        return f'<p class="x-marca x-texto" aria-hidden="true" style="{estilo}">expe</p>'
    base = origen.group(0) + RUTA_DEL_LOGO
    return (f'<p class="x-marca x-texto" style="{estilo}"><img src="{html.escape(base)}correo-logo.png" srcset="{html.escape(base)}correo-logo-2x.png 2x" width="28" height="28" '
            f'alt="expe" style="display:inline-block;vertical-align:middle;border:0;margin:0 8px 0 0"><span aria-hidden="true" style="vertical-align:middle">expe</span></p>')


_FIRMAS = (textos.FIRMA_CORREO, "Muchas gracias,\nexpe\nexpe.com.uy", "Muchas gracias,\nexpe · expe.com.uy")
# La forma de `textos.BOT_DONDE_ESTA` («Desde el D está en X.»). Si el texto cambia y esto no, la línea deja de
# fundirse con su día y nada falla: lo sostiene test_b907_los_21 con el texto armado desde la constante.
_UBICACION = re.compile(r"Desde el (?P<fecha>\d{2}/\d{2}/\d{4}) está en (?P<oficina>.+?)\.")
# El renglón de cuándo consultamos del aviso (`textos.AVISO_VISTO`), armado desde la constante: va en su párrafo, gris
# y más chico, y nunca se funde con la ubicación (sin esto, `_UBICACION` lo tomaba como parte del nombre de la oficina).
_VISTO = re.compile(re.escape(textos.AVISO_VISTO).replace(re.escape("{fecha}"), r"\d{2}/\d{2}/\d{4}")
                    .replace(re.escape("{hora}"), r"\d{2}:\d{2}"))


def a_html(texto, asunto):
    """El documento HTML completo de un correo, a partir de su texto y su asunto, con el diseño de los correos."""
    bloques = _bloques(texto)
    # LA FIRMA («Muchas gracias, / expe / expe.com.uy») es de la HTML y va siempre al final de la caja; si el texto ya la trae, no se repite.
    bloques = [b for b in bloques if "\n".join(l.strip() for l in b) not in _FIRMAS]
    # El título del aviso de novedad es «Novedad en «apodo»» (el diseño): la primera línea del cuerpo sube a ser el <h1> y deja de ser un párrafo. El asunto no lleva el apodo (R1).
    titulo_propio = None
    # El aviso de movimiento tiene dos asuntos: se mira la tupla, no uno solo.
    es_movimiento = asunto in textos.ASUNTOS_DEL_MOVIMIENTO
    if es_movimiento and bloques and len(bloques[0]) == 1 and bloques[0][0].startswith("Novedad en «"):
        titulo_propio = bloques[0][0].strip()
        bloques = bloques[1:]
    # «Desde el D está en X.» se funde en el bloque del día D («D · ahora está en X»), como en el diseño; si ningún día es ese, queda como párrafo.
    ubicacion = None
    for k, b in enumerate(bloques):
        visto = [l for l in b if _VISTO.fullmatch(l.strip())]
        sin_visto = [l for l in b if l not in visto]
        mu = _UBICACION.fullmatch(" ".join(l.strip() for l in sin_visto)) if sin_visto else None
        if mu and any(_DIA.match(l) and _DIA.match(l).group(1) == mu.group("fecha") for bb in bloques for l in bb):
            ubicacion = (mu.group("oficina"), mu.group("fecha"))
            # Se va la línea de ubicación; el renglón de cuándo consultamos queda en su lugar.
            if visto:
                bloques[k] = visto
            else:
                del bloques[k]
            break
    corte = _inicio_del_pie(bloques)
    cuerpo = "\n".join(_bloque(b, ubicacion=ubicacion) for b in bloques[:corte])
    pie_bloques = bloques[corte:]
    enlaces_baja = []
    if asunto == textos.ASUNTOS[textos.BIENVENIDA]:
        # En la bienvenida «Dejar de seguirlo» es un BOTÓN secundario, centrado, debajo de «Ver mi expediente» (`margin-top:0` en el diseño); sale del pie
        for i, b in enumerate(pie_bloques):
            url = next((l.strip() for l in b if _URL.fullmatch(l.strip()) and "/b/" in l and "/borrar" not in l), None)
            if url:
                cuerpo += "\n" + _boton_secundario(url, textos.CORREO_BOTON_DEJAR_DE_SEGUIRLO, arriba="0")
                del pie_bloques[i]
                break
    elif es_movimiento:
        # En el aviso, «Ver movimientos» es el botón secundario; «Dejar de seguir» va al pie como enlace (abajo)
        vista = next((m.group(0) for m in _URL.finditer(texto) if "/v/" in m.group(0) and "/actual" not in m.group(0)), None)
        if vista:
            cuerpo += "\n" + _boton_secundario(vista.rstrip(".,") + "/actual", textos.CORREO_BOTON_VER_MOVIMIENTOS)
    # La baja de un expediente es un enlace del pie, fuera de la caja y junto a «Menos avisos» y «Tus expedientes», antes del aviso legal: en la caja,
    # como botón o como lo único que se toca, invitaba a irse justo cuando la persona está desorientada. Los demás secundarios (apagar…) siguen en la caja.
    resto_pie, bajas = [], []
    for b in pie_bloques:
        url = next((l.strip() for l in b if _URL.fullmatch(l.strip()) and _es_secundario(l) and _texto_del_enlace(l.strip())), None)
        if url and "/b/" in url and "/borrar" not in url:
            bajas.append(url)
        elif url:
            enlaces_baja.append(url)
        else:
            resto_pie.append(b)
    pie_fijo = _normal(textos.PIE)
    donde = next((i for i, b in enumerate(resto_pie) if _normal("\n".join(b)) == pie_fijo), len(resto_pie))
    etiqueta_baja = textos.CORREO_BOTON_DEJAR_DE_SEGUIR if es_movimiento else textos.CORREO_ENLACE_BAJA
    parrafos = [_parrafo(b, "x-legal", "0", "12px") for b in resto_pie]
    parrafos[donde:donde] = [f'<p class="x-legal" style="margin:0;font-size:12px;line-height:1.55"><a class="x-enlace" href="{html.escape(u, quote=True)}" '
                             f'style="color:{C["enlace"]};text-decoration:underline">{html.escape(etiqueta_baja)}</a></p>' for u in bajas]
    pie = "\n".join(parrafos)
    # En los correos de edictos «Dejar de recibir estos avisos» es un botón secundario, centrado debajo de «Ver el edicto»
    if 'class="x-boton-a"' in cuerpo:
        cuerpo = re.sub(r'<p class="x-texto" style="[^"]*"><a class="x-enlace" href="([^"]*/apagar[^"]*)"[^>]*>[^<]*</a></p>',
                        lambda m: _boton_secundario(html.unescape(m.group(1)), _texto_del_enlace(m.group(1)), arriba="0"), cuerpo)
        apagar = [u for u in enlaces_baja if "/apagar" in u]
        if apagar:
            cuerpo += "\n" + _boton_secundario(apagar[0], _texto_del_enlace(apagar[0]), arriba="0")
            enlaces_baja = [u for u in enlaces_baja if u not in apagar]
    if enlaces_baja:
        cuerpo += "\n" + "".join(
            f'<p class="x-apoyo" style="margin:0 0 4px;font-size:14px;line-height:1.5;text-align:left;color:{C["apoyo"]}">'
            f'<a class="x-enlace" href="{html.escape(u, quote=True)}" style="color:{C["enlace"]};text-decoration:underline">{html.escape(_texto_del_enlace(u))}</a></p>' for u in enlaces_baja)
    titulo = html.escape(asunto or "")
    encabezado = html.escape(titulo_propio) if titulo_propio else titulo
    principal = re.search(r'class="x-boton-a" href="([^"]+)"', cuerpo)
    marca = _marca(texto, html.unescape(principal.group(1)) if principal else None)
    respaldo = (f'<p class="x-resp" style="margin:24px 0 0;padding-top:16px;border-top:1px solid {C["linea"]};font-size:13px;line-height:1.5;color:{C["resp"]};word-break:break-all;overflow-wrap:anywhere">'
                f'{html.escape(textos.CORREO_SI_EL_BOTON_NO_FUNCIONA)}<br><a href="{principal.group(1)}" style="color:{C["resp"]}">{principal.group(1)}</a></p>'
                if principal else "")
    firma = (f'<p class="x-firma x-texto" style="margin:28px 0 0;font-size:16px;line-height:1.55;color:{C["texto"]}">Muchas gracias,<br>expe<br>'
             f'<a href="https://expe.com.uy" style="color:{C["texto"]}">expe.com.uy</a></p>')
    letra = f"font-family:{PILA_DE_LETRA};font-size:16px;line-height:1.55;color:{C['texto']}"
    fila_legal = (f'<tr><td class="x-legal-fila" style="padding:16px 16px 0;font-family:{PILA_DE_LETRA};font-size:12px;line-height:1.5;color:{C["legal"]};text-align:left">'
                  f'{pie}</td></tr>' if pie else "")
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="x-apple-disable-message-reformatting">
<meta name="format-detection" content="telephone=no, date=no, address=no, email=no">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{titulo}</title>
<style>
:root {{ color-scheme:light dark; supported-color-schemes:light dark }}
body {{ margin:0; padding:0; -webkit-text-size-adjust:100%; text-size-adjust:100% }}
a:focus-visible {{ outline:3px solid currentColor; outline-offset:2px }}
a[x-apple-data-detectors] {{ color:inherit !important; text-decoration:none !important }}
@media (prefers-color-scheme: dark) {{
  {_reglas(OSCURO)}
}}
{_reglas(OSCURO, "[data-ogsc] ")}
</style>
</head>
<body class="x-fondo" style="margin:0;padding:0;background:{C['fondo']}">
<div role="main">
<table role="presentation" class="x-fondo" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{C['fondo']}">
<tr><td align="center" style="padding:24px 12px 28px">
<!--[if mso]><table role="presentation" width="{ANCHO_MAXIMO}" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:{ANCHO_MAXIMO}px;margin:0 auto;border-collapse:separate">
<tr><td class="x-tarjeta x-texto" style="background:{C['superficie']};border-radius:12px;padding:28px 24px;{letra}">
{marca}
<h1 class="x-titulo" style="margin:0 0 16px;font-size:21px;line-height:1.3;font-weight:700;letter-spacing:-.01em;color:{C['texto']}">{encabezado}</h1>
{cuerpo}
{firma}
{respaldo}
</td></tr>
{fila_legal}
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr>
</table>
</div>
</body>
</html>
"""
