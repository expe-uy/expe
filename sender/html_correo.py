"""La parte HTML de cada correo, a partir del texto plano: `a_html(texto, asunto)`.
Agrega forma: la marca, un `<h1>` (el asunto, o «Novedad en «apodo»», porque el asunto no lleva el apodo, R1), botones con
`textos.CORREO_BOTONES` y enlace de respaldo, firma, tarjeta de 600 px en claro y oscuro, `role="main"`, pie separado, días de
la lista con barra, secciones del resumen con `<h2>` y enlaces secundarios subrayados (por contraste). Saca lo que pasa a otro
lugar.
Sin imágenes remotas salvo el logo propio, sin fuentes ni hojas externas, sin rastreo y sin preheader (R1).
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
             borde_sec="#d6c9a4", boton="#e8c46a", sobre_boton="#1a1606", barra="#e8c46a", enlace="#1f1e1a",
             realce="#fdf5e0")
OSCURO = dict(fondo="#12120e", superficie="#1a1a15", texto="#f2f0ea", apoyo="#b3aea3", resp="#a39e93", legal="#a39e93", linea="#302f28",
              borde_sec="#6b5f3a", boton="#e8c46a", sobre_boton="#1a1606", barra="#e8c46a", enlace="#e8c46a",
              realce="#2a2413")
C = CLARO

_PREFIJO_DIA, _RESTO_DIA = textos.LINEA_DIA.split("{fecha}")
_DIA = re.compile("^" + re.escape(_PREFIJO_DIA) + r"(\d{1,2}/\d{1,2}/\d{4})("
                  + re.escape(_RESTO_DIA.split("{titulo}")[0]) + ")")
_CUENTA = textos.CUENTA_PIE.split("{")[0]
_MENOS = textos.CORREO_MENOS_AVISOS.split("{")[0]
# Un renglón que empieza así es un dato aparte: nunca se junta con el de arriba, aunque sea largo.
_DATO_PROPIO = (textos.AUDIENCIA_AVISO_EXPEDIENTE.split("{")[0], textos.AUDIENCIA_AVISO_TEL.split("{")[0])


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
    return any(t in url for t in _SECUNDARIOS)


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
    return None


def _etiqueta_del_boton(frase):
    """Lo que dice el botón, según la frase que lo precede; sin frase conocida, el texto por defecto (nunca una frase que termina en dos puntos)."""
    plano = _sin_marcas(frase or "")
    for expresion, etiqueta in textos.CORREO_BOTONES:
        if re.search(expresion, plano):
            return etiqueta
    return textos.CORREO_BOTON_POR_DEFECTO


class _PideEntrar(str):
    """Un renglón con un enlace que la frase anterior presentaba como «entrá acá»: su texto es «Entrar a expe»."""


def _ancla(url, texto, corte=""):
    return (f'<a class="x-enlace" href="{html.escape(url, quote=True)}" style="color:{C["enlace"]};'
            f'text-decoration:underline;{corte}overflow-wrap:anywhere">{html.escape(texto)}</a>')


def _enlazar(linea, entrar=False):
    """Escapa la línea y convierte cada dirección en un enlace subrayado con su propio texto.

    Un enlace secundario que cierra la línea es un enlace con texto («Ver todos tus expedientes») y reemplaza a la línea entera, que es la frase y la dirección."""
    partes, ultimo = [], 0
    for m in _URL.finditer(linea):
        url, resto = _partir(m.group(0))
        etiqueta = _texto_del_enlace(url) if _es_secundario(url) and not resto and not linea[m.end():].strip() else None
        if etiqueta == textos.CORREO_ENLACE_CUENTA and entrar:
            etiqueta = textos.CORREO_ENLACE_ENTRAR  # puede ser de quien solo busca edictos: no es «Tus expedientes»
        if etiqueta:
            partes = []
            texto_del_enlace = etiqueta
        else:
            partes.append(html.escape(linea[ultimo:m.start()]))
            texto_del_enlace = url
        partes.append(_ancla(url, texto_del_enlace, "word-break:break-all;") + html.escape(resto))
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
            sigue = lineas[i + 1].startswith(_DATO_PROPIO)
            salida.append(" " if len(l.rstrip()) >= LARGO_DE_CORTE and not sigue else "<br>")
    return "".join(salida)


def _parrafo(lineas, clase="x-texto", margen="0 0 16px", tamano="16px"):
    return f'<p class="{clase}" style="margin:{margen};font-size:{tamano};line-height:1.55">{_unir(lineas)}</p>'


# El botón ocupa el ancho en el teléfono; en una computadora no pasa de acá y queda centrado.
_BOTON_ANCHO_MAXIMO = 320


def _boton(linea, frase=None, margen="24px auto 16px"):
    """El enlace principal: el botón del diseño (ámbar `#e8c46a`, texto `#1a1606`, 12 px por 20 px, 15 px en 600, esquinas de 8 px), a todo el ancho hasta 320 px, en una celda con
    `bgcolor` para Outlook. El botón dice la ACCIÓN; la dirección de respaldo va al pie, detrás de «Abrí este enlace»."""
    url, resto = _partir(linea.strip())
    # El de «primero el detalle» trae una frase larga delante, que no entra como rótulo: lo dice la dirección.
    rotulo = (textos.CORREO_BOTONES[0][1] if "/edictos/alta/verificar/" in url and url.endswith("/detalle")
              # La frase del cambio de términos queda a la vista, así que el rótulo también sale de la dirección.
              else textos.TERMINOS_CORREO_BOTON if url == textos.TERMINOS_CAMBIOS_URL
              # La confirmación de dirección: su frase es larga y queda a la vista, así que el rótulo sale de la dirección.
              else textos.CORREO_BOTONES[0][1] if frase is None and "/alta/verificar/" in url
              else _etiqueta_del_boton(frase))
    return (f'<table role="presentation" width="100%" align="center" cellpadding="0" cellspacing="0" border="0" style="margin:{margen};max-width:{_BOTON_ANCHO_MAXIMO}px;border-collapse:separate"><tr>'
            f'<td class="x-boton" bgcolor="{C["boton"]}" style="background:{C["boton"]};border-radius:8px">'
            f'<a class="x-boton-a" href="{html.escape(url, quote=True)}" style="display:block;padding:12px 20px;font-size:15px;font-weight:600;line-height:1;'
            f'color:{C["sobre_boton"]};text-decoration:none;text-align:center;font-family:{PILA_DE_LETRA}">{html.escape(rotulo)}</a></td></tr></table>'
            + (f'<p class="x-texto" style="margin:0 0 16px;font-size:16px;line-height:1.55">{html.escape(resto)}</p>' if resto else ""))


def _boton_secundario(url, etiqueta, *otros, arriba="12px"):
    """El botón secundario del diseño (borde de 1,5 px `#d6c9a4`, texto `#1f1e1a`, mismo tamaño que el principal). Con más de uno (`otros` = pares (url, etiqueta)) van uno debajo del otro,
    con 10 px de aire, todos a todo el ancho hasta 320 px."""
    filas = []
    pares = ((url, etiqueta),) + otros
    for k, (u, e) in enumerate(pares):
        filas.append(f'<tr><td class="x-boton-2" style="border:1.5px solid {C["borde_sec"]};border-radius:8px;background:{C["superficie"]}">'
                     f'<a class="x-boton-2-a" href="{html.escape(u, quote=True)}" style="display:block;padding:12px 20px;font-size:15px;font-weight:600;line-height:1;'
                     f'color:{C["texto"]};text-decoration:none;text-align:center;font-family:{PILA_DE_LETRA}">{html.escape(e)}</a></td></tr>'
                     + ('<tr><td style="height:10px;line-height:10px;font-size:0">&nbsp;</td></tr>' if k < len(pares) - 1 else ""))
    return (f'<table role="presentation" width="100%" align="center" cellpadding="0" cellspacing="0" border="0" style="margin:{arriba} auto 0;max-width:{_BOTON_ANCHO_MAXIMO}px;border-collapse:separate">'
            + "".join(filas) + '</table>')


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


_ROTULOS_DEL_EXPEDIENTE = tuple(t.split("{")[0] for t in (textos.EXPEDIENTE_NUMERO, textos.EXPEDIENTE_JUZGADO))
_ES_RESOLUCION = re.compile(r"resoluci(ón|ones) del juzgado", re.I)


def _cuerpo_del_movimiento(bloques, ubicacion):
    """El cuerpo del aviso de novedad: número y juzgado en gris; la resolución sola en su caja, con su botón
    adentro; los demás movimientos en una lista de fecha y paso."""
    datos, dias, otros, principal = [], [], [], None
    for bloque in bloques:
        if _es_datos(bloque):
            datos += bloque
            continue
        resto, dia = [], None
        for l in bloque:
            m = _DIA.match(l)
            url = _partir(l.strip())[0]
            if m:
                titulo = l[m.end():].strip().rstrip(".")
                dia = [m.group(1), titulo, []]
                dias.append(dia)
            elif dia is not None and l.startswith(" "):
                dia[2].append(l.strip())
            elif principal is None and _URL.fullmatch(url) and "/v/" in url:
                frase = resto.pop() if resto and resto[-1].rstrip().endswith(":") else None
                principal = (l, frase)
                dia = None
            else:
                resto.append(l)
                dia = None
        if resto:
            otros.append(_bloque(resto, ubicacion=ubicacion))

    def esta_en(fecha):
        return f"{fecha} · ahora está en {ubicacion[0]}" if ubicacion and ubicacion[1] == fecha else ""

    def aclaraciones(lineas):
        return "".join(f'<br><span class="x-apoyo" style="font-size:15px;color:{C["apoyo"]}">{html.escape(l)}</span>' for l in lineas if l)

    boton = _boton(*principal, margen="14px auto 0") if principal else ""
    nuevas = [d for d in dias if _ES_RESOLUCION.search(d[1])]
    resto_dias = [d for d in dias if d not in nuevas]
    salida = []
    if datos:
        salida.append(_datos(datos))
    if nuevas:
        dentro = "".join(f'<p class="x-texto" style="margin:{"0" if k == 0 else "14px 0 0"};font-size:18px;line-height:1.35"><b>{html.escape(t)}</b><br>'
                         f'<span class="x-apoyo" style="font-size:15px;color:{C["apoyo"]}">{html.escape(esta_en(f) or f)}</span>{aclaraciones(l)}</p>'
                         for k, (f, t, l) in enumerate(nuevas))
        salida.append(_caja(dentro + boton))
    if resto_dias:
        if nuevas:
            salida.append(f'<h2 class="x-apoyo" style="margin:24px 0 4px;font-size:14px;line-height:1.4;color:{C["apoyo"]}">'
                          f'{html.escape(textos.CORREO_TAMBIEN_SE_MOVIO)}</h2>')
        celda = f'class="x-fila" style="padding:10px 0;border-top:1px solid {C["linea"]};font-size:15px;line-height:1.45;vertical-align:top'
        filas = "".join(f'<tr><td {celda};width:56px"><span class="x-apoyo" style="color:{C["apoyo"]}">{html.escape(f[:5])}</span></td>'
                        f'<td {celda}"><span class="x-texto">{html.escape(t)}</span>{aclaraciones([esta_en(f)] + l)}</td></tr>' for f, t, l in resto_dias)
        salida.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:{0 if nuevas else "20px"} 0 0;border-collapse:collapse">{filas}</table>')
    if otros:
        salida.append('<div style="margin:20px 0 0">' + "\n".join(otros) + "</div>")
    if boton and not nuevas:
        salida.append(boton)
    return "\n".join(salida)


def _datos(lineas):
    """El número y el juzgado, en gris y sin rótulos."""
    valores = [l[len(next(r for r in _ROTULOS_DEL_EXPEDIENTE if l.startswith(r))):] for l in lineas]
    return (f'<p class="x-apoyo" style="margin:0 0 16px;font-size:15px;line-height:1.55;color:{C["apoyo"]}">'
            + "<br>".join(html.escape(v) for v in valores) + "</p>")


def _es_datos(bloque):
    return all(l.startswith(_ROTULOS_DEL_EXPEDIENTE) for l in bloque)


def _caja(dentro):
    """La caja de color: lo que importa del correo."""
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:20px 0 0;border-collapse:separate"><tr>'
            f'<td class="x-nueva" bgcolor="{C["realce"]}" style="background:{C["realce"]};border-radius:12px;padding:16px">{dentro}</td></tr></table>')


def _frase_con_alias(plantilla):
    return re.compile(re.escape(plantilla).replace(re.escape("{alias}"), "(?P<alias>.+?)"))


_EDICTO_ENCONTRADO = tuple(map(_frase_con_alias, (textos.EDICTOS_CORREO_ENCONTRADO_ALIAS, textos.EDICTOS_CORREO_ENCONTRADOS_ALIAS)))


def _cuerpo_en_bloques(bloques, ubicacion):
    """El cuerpo de los demás correos: número y juzgado arriba; el nombre del edicto, o qué hacer si el expediente
    dejó de verse, en su caja."""
    salida = [_datos(b) for b in bloques if _es_datos(b)]
    bloques = [b for b in bloques if not _es_datos(b)]
    saber, k = None, 0
    while k < len(bloques):
        b = bloques[k]
        texto = " ".join(l.strip() for l in b)
        encontrado = next(filter(None, (r.fullmatch(texto) for r in _EDICTO_ENCONTRADO)), None)
        if encontrado:
            dentro = (f'<p class="x-texto" style="margin:0 0 6px;font-size:18px;line-height:1.35"><b>'
                      f'{html.escape(textos.CORREO_NOMBRE_GUARDADO.format(alias=encontrado["alias"]))}</b></p>')
            k += 1
            while k < len(bloques):
                if any(_URL.search(l) for l in bloques[k]):
                    dentro += _bloque(bloques[k]).replace("margin:24px auto 16px", "margin:14px auto 0")
                    k += 1
                    break
                dentro += _parrafo(bloques[k], "x-apoyo", "0", "15px")
                k += 1
            salida.append(_caja(dentro))
            continue
        if texto == textos.DESAPARECIDO_PREGUNTAR:
            dentro = f'<p class="x-texto" style="margin:0;font-size:16px;line-height:1.55"><b>{html.escape(texto)}</b></p>'
            saber, k = _caja(dentro), k + 1
            continue
        if texto.startswith("Para saber "):
            saber, k = _caja(_bloque(b).replace("margin:0 0 16px", "margin:0")), k + 1
            continue
        # La caja de «qué hacer» va después de la explicación y antes del botón.
        if saber and any(_URL.fullmatch(l.strip()) for l in b):
            salida.append(saber)
            saber = None
        salida.append(_bloque(b, ubicacion=ubicacion))
        k += 1
    if saber:
        salida.append(saber)
    return "\n".join(salida)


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
            # El correo de «Entrar»: su enlace es el botón principal; la dirección entera va abajo, como en todos.
            soltar_dia()
            frase = texto.pop()
            soltar_texto()
            salida.append(_boton(l, frase))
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


def _de_la_audiencia(bloque):
    """«Ver en el mapa: https://…», «Agendar: …» y «Más información: …», cada uno en su bloque: `(rótulo, dirección)` o None."""
    m = re.fullmatch(r"(.+?): (https?://\S+)", bloque[0].strip()) if len(bloque) == 1 else None
    rotulos = (textos.AUDIENCIA_AVISO_MAPA, textos.AUDIENCIA_AVISO_AGENDAR, textos.AUDIENCIA_AVISO_MAS_INFO)
    return m.groups() if m and m.group(1) in rotulos else None


def _cuerpo_de_la_audiencia(bloques, ubicacion):
    """De quién es arriba; cuándo, grande, y dónde, en su caja. Las líneas son las de
    `textos.audiencia_recordatorio`: la primera frase, el número, el día y la hora, el juzgado y el teléfono."""
    primera, *resto = [l.strip() for l in bloques[0]]
    numero = next((l for l in resto if l.startswith(_ROTULOS_DEL_EXPEDIENTE)), None)
    cuando, *donde = [l for l in resto if l != numero]
    alias = re.search(r"«.+»", primera)
    salida = []
    if alias:
        salida.append(f'<p class="x-texto" style="margin:0 0 2px;font-size:18px;line-height:1.4"><b>{html.escape(alias.group(0))}</b></p>')
    if numero:
        salida.append(_datos([numero]).replace("margin:0 0 16px", "margin:0"))
    dia, _, hora = cuando.rpartition(", ") if cuando.endswith(" hs") else (cuando, "", "")
    dentro = "".join(f'<p class="x-texto" style="margin:0;font-size:21px;line-height:1.35"><b>{html.escape(x)}</b></p>' for x in (dia, hora) if x)
    if donde:
        nombre, _, direccion = donde[0].partition(" · ")
        dentro += (f'<p class="x-texto" style="margin:14px 0 0;font-size:16px;line-height:1.45"><b>{html.escape(nombre)}</b></p>'
                   + "".join(f'<p class="x-apoyo" style="margin:4px 0 0;font-size:15px;line-height:1.5">{_enlazar(x)}</p>'
                             for x in [direccion, *donde[1:]] if x))
    salida.append(_caja(dentro))
    salida += [_bloque(b, ubicacion=ubicacion) for b in bloques[1:]]
    return "\n".join(salida)


def _botones_de_la_audiencia(cuerpo, bloques):
    """Los tres enlaces del recordatorio como botones: «Más información», que abre la resolución, es el principal; los otros, secundarios."""
    pares = dict(filter(None, map(_de_la_audiencia, bloques)))
    if not pares:
        return cuerpo
    principal = pares.pop(textos.AUDIENCIA_AVISO_MAS_INFO, None)
    if principal:
        cuerpo += "\n" + _boton(principal, textos.AUDIENCIA_AVISO_MAS_INFO)
    otros = [(url, rotulo) for rotulo, url in pares.items()]
    return cuerpo + ("\n" + _boton_secundario(*otros[0], *otros[1:], arriba="0" if principal else "24px") if otros else "")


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
            f"{prefijo}.x-legal{{color:{c['legal']} !important}}"
            f"{prefijo}a.x-enlace{{color:{c['enlace']} !important}}"
            f"{prefijo}.x-boton{{background:{c['boton']} !important}}"
            f"{prefijo}.x-boton-a{{color:{c['sobre_boton']} !important}}"
            f"{prefijo}.x-boton-2{{border-color:{c['borde_sec']} !important;background:{c['superficie']} !important}}"
            f"{prefijo}a.x-boton-2-a{{color:{c['texto']} !important}}"
            f"{prefijo}.x-dia{{border-color:{c['barra']} !important}}"
            f"{prefijo}.x-nueva{{background:{c['realce']} !important}}"
            f"{prefijo}.x-fila{{border-color:{c['linea']} !important}}")


def _marca(texto, principal=None):
    """El logo como PNG (Gmail no muestra SVG), del mismo origen que los enlaces del correo y sin parámetros. El origen se toma del
    botón principal o del último enlace, nunca del primero, que puede ser un mapa.
    """
    estilo = f'margin:0 0 24px;font-size:18px;font-weight:700;letter-spacing:-.02em;line-height:1.2;color:{C["texto"]}'
    enlaces = _URL.findall(texto or "")
    de_expe = principal or (enlaces[-1] if enlaces else textos.AYUDA_GRATUITA_URL)
    origen = re.match(r"https?://[^/\s]+", de_expe)
    base = origen.group(0) + RUTA_DEL_LOGO
    return (f'<p class="x-marca x-texto" style="{estilo}"><img src="{html.escape(base)}correo-logo.png" srcset="{html.escape(base)}correo-logo-2x.png 2x" width="28" height="28" '
            f'alt="expe" style="display:inline-block;vertical-align:middle;border:0;margin:0 8px 0 0"><span aria-hidden="true" style="vertical-align:middle">expe</span></p>')


_FIRMAS = (textos.FIRMA_CORREO, "Muchas gracias,\nexpe\nexpe.com.uy", "Muchas gracias,\nexpe · expe.com.uy")
# La forma de `textos.BOT_DONDE_ESTA` («Desde el D está en X.»). Si el texto cambia y esto no, la línea deja de
# fundirse con su día y nada falla: lo sostiene test_los_21 con el texto armado desde la constante.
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
    antes, pie_bloques = bloques[:corte], bloques[corte:]
    # «Si no lo pediste, ignorá este correo.» va al pie, debajo de la caja.
    ignorar = [b for b in antes if " ".join(l.strip() for l in b).startswith("Si no lo pediste")]
    antes = [b for b in antes if b not in ignorar]
    visibles = [b for b in antes if not _de_la_audiencia(b)]
    armar = _cuerpo_del_movimiento if es_movimiento else _cuerpo_en_bloques
    if any(map(_de_la_audiencia, antes)):
        armar = _cuerpo_de_la_audiencia
    cuerpo = armar(visibles, ubicacion)
    cuenta = next((b for b in pie_bloques if len(b) == 1 and b[0].startswith(_CUENTA)), None)
    url_cuenta = None
    if cuenta:
        pie_bloques.remove(cuenta)
        url_cuenta = cuenta[0][len(_CUENTA):].strip()
    cuerpo = _botones_de_la_audiencia(cuerpo, antes)
    # La baja, «Dejar de buscar» y las demás salidas son enlaces del pie, fuera de la caja: como botón invitaban a irse.
    salidas = []
    etiqueta_baja = textos.CORREO_BOTON_DEJAR_DE_SEGUIR if es_movimiento else textos.CORREO_ENLACE_BAJA

    def al_pie(url):
        par = (url, etiqueta_baja if "/b/" in url and "/borrar" not in url else _texto_del_enlace(url))
        if par not in salidas:
            salidas.append(par)

    en_cuerpo = re.compile(r'<p class="x-(?:texto|apoyo)" style="[^"]*"><a class="x-enlace" href="([^"]*(?:/apagar|/b/)[^"]*)"[^>]*>[^<]*</a></p>')
    for m in en_cuerpo.finditer(cuerpo):
        al_pie(html.unescape(m.group(1)))
    cuerpo = en_cuerpo.sub("", cuerpo)
    resto_pie = []
    for b in pie_bloques:
        url = next((_partir(m.group(0))[0] for l in b for m in _URL.finditer(l)), None)
        if url and textos.ANCLA_MENOS_AVISOS in url:
            salidas.insert(0, (url, textos.CUENTA_BOTON_MENOS))
        elif url and _es_secundario(url) and _texto_del_enlace(url):
            al_pie(url)
        else:
            resto_pie.append(b)
    boton = re.search(r'class="x-boton-a" href="([^"]+)"[^>]*>([^<]*)</a>', cuerpo)
    if url_cuenta and es_movimiento:
        cuerpo += "\n" + _boton_secundario(url_cuenta, textos.CORREO_BOTON_VER_MOVIMIENTOS, arriba="24px")
    elif es_movimiento:
        vista = next((m.group(0) for m in _URL.finditer(texto) if "/v/" in m.group(0) and "/actual" not in m.group(0)), None)
        if vista:
            cuerpo += "\n" + _boton_secundario(vista.rstrip(".,") + "/actual", textos.CORREO_BOTON_VER_MOVIMIENTOS, arriba="24px")
    elif url_cuenta and boton and boton.group(2) == textos.CORREO_BOTON_VER_MOVIMIENTOS:
        # «Ver expediente» entra a la cuenta, que es donde está el expediente: un solo botón.
        cuerpo = cuerpo.replace(f'href="{boton.group(1)}"', f'href="{html.escape(url_cuenta, quote=True)}"')
    elif url_cuenta and boton:
        cuerpo += "\n" + _boton_secundario(url_cuenta, textos.ENTRAR_A_MI_CUENTA)
    elif url_cuenta:
        cuerpo += "\n" + _boton(url_cuenta, textos.ENTRAR_A_MI_CUENTA)
        cuerpo = cuerpo.replace(f">{textos.CORREO_BOTON_POR_DEFECTO}</a>", f">{textos.ENTRAR_A_MI_CUENTA}</a>")
    titulo = html.escape(asunto or "")
    encabezado = html.escape(titulo_propio) if titulo_propio else titulo
    principal = re.search(r'class="x-boton-a" href="([^"]+)"', cuerpo)
    marca = _marca(texto, html.unescape(principal.group(1)) if principal else None)
    # El pie, centrado: las salidas, los textos fijos y, si el botón no anda, el enlace.
    pie = []
    if salidas:
        fila = " · ".join(_ancla(u, e) for u, e in salidas)
        pie.append(f'<p class="x-legal" style="margin:0 0 10px;font-size:13px;line-height:1.8">{fila}</p>')
    pie += [_parrafo(b, "x-legal", "0 0 10px", "12px") for b in ignorar + resto_pie]
    if principal:
        pie.append(f'<p class="x-legal" style="margin:0;font-size:12px;line-height:1.6">{html.escape(textos.CORREO_NO_ANDA_EL_BOTON)} '
                   f'<a class="x-enlace" href="{principal.group(1)}" style="color:{C["enlace"]};text-decoration:underline">{html.escape(textos.CORREO_ABRIR_ESTE_ENLACE)}</a></p>')
    pie = "\n".join(pie)
    letra = f"font-family:{PILA_DE_LETRA};font-size:16px;line-height:1.55;color:{C['texto']}"
    fila_legal = (f'<tr><td class="x-legal-fila" style="padding:16px 16px 0;font-family:{PILA_DE_LETRA};font-size:12px;line-height:1.5;color:{C["legal"]};text-align:center">'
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
