#!/usr/bin/env python3
"""La aplicación web: `crear_app` registra las rutas de portada, alta, páginas de expediente y resolución, edictos, preguntas y
páginas públicas.
El token abre la carátula y el decreto, así que se trata como credencial. El texto del decreto se trae en vivo y no se escribe
(R2).
"""

import enlaces
import errores
import esquema
import fechas
import fcntl
import gzip
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import types
from collections import defaultdict, deque

import psycopg
import requests
from urllib.parse import quote, urlsplit, urlunsplit
from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request,\
    send_from_directory

import actividad
import anomalia
import audiencia_decreto
import audiencias_db
import archivo_edictos
import calendario
import dataclasses
import css_servido
import edictos
import formulas_llano
import llano_ia
import fuentes_pj
import juzgados
import resultado_edictos
import metricas
import lenguaje
import politicas
import precalculo_edictos
import recursos
import version
import direcciones
import textos
import dias
import topes
import ur
from bot import comandos
from bot import repositorio as bot_repo
from bot import sesion as bot_sesion
from worker import reglas
from sender import envio as sender_envio
from sender import transporte as mod_transporte
from worker import chequeo
from web import adentro
from web import alta
from web import contacto
from web import ses
from web import decreto as mod_decreto
from web import glosario
from web import repositorio as repo

log = logging.getLogger("web")

# Un número de expediente suelto dentro de un texto (`sin_cortar_iue`): la forma que escribe la web, sin espacios.
RE_IUE_SUELTA = re.compile(r"\b\d{1,4}-\d{1,6}/\d{4}\b")

# Qué puede indexar un buscador: lista blanca por endpoint (una ruta nueva no nace indexable ni puede salir un token). Las tres
# páginas de preguntas frecuentes de búsqueda salen de acá.
PAGINAS_PUBLICAS = {
    "como_ver_un_expediente": (
        "/como-ver-un-expediente", textos.PAGINA_VER_TITULO,
        textos.PAGINA_VER_DESCRIPCION, textos.PAGINA_VER_RESPUESTA,
        textos.PAGINA_VER_SECCIONES, textos.PAGINA_VER_FUENTES),
    "edictos_info": (
        "/edictos", textos.PAGINA_EDICTOS_TITULO,
        textos.PAGINA_EDICTOS_DESCRIPCION, textos.PAGINA_EDICTOS_RESPUESTA,
        textos.PAGINA_EDICTOS_SECCIONES, textos.PAGINA_EDICTOS_FUENTES),
    "sobre_expe": (
        "/sobre-expe", textos.PAGINA_SOBRE_TITULO,
        textos.PAGINA_SOBRE_DESCRIPCION, textos.PAGINA_SOBRE_RESPUESTA,
        textos.PAGINA_SOBRE_SECCIONES, textos.PAGINA_SOBRE_FUENTES),
}
INDEXABLES = frozenset({"portada", "faqs", "privacidad", "terminos", "ayuda_gratuita", *PAGINAS_PUBLICAS})


def paginas_indexables():
    """Título y descripción de cada página indexable, por endpoint. Una sola tabla para las metas de cada página y para
    `llms.txt`: con dos, lo que lee un buscador y lo que lee un asistente se separarían sin que nadie lo note."""
    return {"portada": (textos.NOMBRE, textos.PORTADA_DESCRIPCION),
            "faqs": (textos.TITULO_QUE_ES, textos.FAQS_DESCRIPCION),
            "privacidad": (textos.PAGINA_PRIVACIDAD_TITULO, textos.PAGINA_PRIVACIDAD_DESCRIPCION),
            "terminos": (textos.PAGINA_TERMINOS_TITULO, textos.PAGINA_TERMINOS_DESCRIPCION),
            "ayuda_gratuita": (textos.AYUDA_GRATUITA_TITULO, textos.AYUDA_GRATUITA_RESPUESTA),
            **{e: (v[1], v[2]) for e, v in PAGINAS_PUBLICAS.items()}}

# Ninguna página se guarda en caché, sin excepciones. Ir atrás en el alta puede
# dar "Documento expirado", y se acepta: es menos grave que dejar una copia de una
# página que cuelga de un token.

# Las rutas que llevan un token salen del `url_map` de flask, que es donde una
# ruta nueva se registra: `robots.txt` y el test las leen de acá, y no hay una
# lista que acordarse de actualizar. El cruce con el enmascarado del log de nginx,
# que es config, lo hace
# `tests/test_web.py::test_las_rutas_con_token_y_el_enmascarado_de_nginx_no_divergen`.
def rutas_con_token(app):
    """Los prefijos de las rutas que llevan un token, sacados del `url_map`.

    El prefijo es lo que va ANTES del segmento del token: `/v/<token>/faqs` da
    `/v/`, y `/edictos/alta/verificar/<token>` da `/edictos/alta/verificar/`.
    Se devuelve ordenado para que el archivo no cambie de orden entre corridas.
    """
    prefijos = set()
    for regla in app.url_map.iter_rules():
        partes = str(regla.rule).split("/")
        i = next((n for n, p in enumerate(partes)
                  if p.startswith("<") and "token" in p), None)
        if i is None:  # El token no viaja en el path: no es de acá
            continue
        prefijos.add("/".join(partes[:i]) + "/")
    return tuple(sorted(prefijos))


def robots_txt(app):
    """El cuerpo de `robots.txt` menos la línea del Sitemap, que lleva BASE_URL."""
    return ("User-agent: *\n"
            + "".join(f"Disallow: {ruta}\n" for ruta in rutas_con_token(app))
            + "Disallow: /salud\nDisallow: /ses/\n")

# Lo que va en `sitemap.xml` sale de `INDEXABLES`: dos listas de «qué es público»
# divergen solas, y una página fuera de la lista blanca que quedara en el sitemap
# sería un buscador invitado a algo que la cabecera le prohíbe. Sin `lastmod`: una
# fecha que nadie mantiene es una afirmación que envejece sola.
EN_SITEMAP = INDEXABLES


def sitio_jsonld(base):
    """`Organization` y `WebSite` de la portada, como <script> de schema.org.

    Sale de las mismas constantes que el texto de la portada (nombre, título, descripción, logo) y
    de `BASE_URL`. El nombre del sitio es el nombre, no el título de la página: los buscadores
    lo usan como tal. `sameAs` lleva el bot solo si se anuncia y el repositorio solo si está
    publicado, de las mismas constantes que los botones: un perfil que no existe sería falso.
    """
    import json

    from markupsafe import Markup

    organizacion = {"@type": "Organization", "name": textos.NOMBRE, "url": base + "/",
                    "logo": base + textos.SITIO_LOGO,
                    "description": textos.PORTADA_DESCRIPCION}
    perfiles = ([politicas.CODIGO_URL] if politicas.CODIGO_URL else []) + (
        [textos.BOT_TELEGRAM_URL] if politicas.BOT_PUBLICO else [])
    if perfiles:
        organizacion["sameAs"] = perfiles
    datos = {
        "@context": "https://schema.org",
        "@graph": [
            organizacion,
            {"@type": "WebSite", "name": textos.NOMBRE, "alternateName": textos.SITIO_NOMBRE_ALTERNATIVO,
             "url": base + "/",
             "description": textos.PORTADA_DESCRIPCION, "inLanguage": "es-UY"},
        ],
    }
    return Markup(json.dumps(datos, ensure_ascii=False).replace("<", "\\u003c"))


def faq_jsonld():
    r"""La FAQ como FAQPage de schema.org, desde `textos.FAQ`. Todo `<` va como `\\u003c` para que no cierre el `<script>`."""
    import json

    from markupsafe import Markup

    def plano(texto):
        return "\n\n".join(" ".join(b.split())
                           for b in texto.split("\n\n") if b.strip())

    datos = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": pregunta,
             "acceptedAnswer": {"@type": "Answer",
                                "text": plano(textos.sin_enlaces(respuesta))}}
            for pregunta, respuesta in textos.FAQ],
    }
    return Markup(json.dumps(datos, ensure_ascii=False).replace("<", "\\u003c"))

# No hay tope por decreto. Agrupando por día son uno o dos por día, así que
# el tope es por días mostrados y vive en politicas.py. La página dice cuántos
# días quedan: recortar sin decirlo es lo que hace la app oficial del PJ.


class Limite:
    """Ventana deslizante en memoria.

    Es por proceso: con más de una instancia el límite real se multiplica por
    la cantidad de instancias. Alcanza para frenar el raspado de un token; si
    hace falta algo serio va con estado compartido.
    """

    def __init__(self, maximo, ventana_seg):
        self.maximo, self.ventana = maximo, ventana_seg
        self._visto = defaultdict(deque)

    def permite(self, clave):
        ahora = time.monotonic()
        cola = self._visto[clave]
        while cola and ahora - cola[0] > self.ventana:
            cola.popleft()
        if len(cola) >= self.maximo:
            return False
        cola.append(ahora)
        return True


class IPReal:
    """La IP real detrás de nginx: `X-Real-IP` solo si el pedido llega desde la propia máquina, así no se puede inventar. Sin esto
    los topes por IP serían uno solo.
    """

    LOCALES = frozenset({"127.0.0.1", "::1"})

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        real = (environ.get("HTTP_X_REAL_IP") or "").strip()
        if real and environ.get("REMOTE_ADDR") in self.LOCALES:
            environ["REMOTE_ADDR"] = real
        return self.app(environ, start_response)


# Cuántas veces se puede abrir un mismo enlace, y en cuánto tiempo. Con nombre,
# para que el test que verifica el texto del tope no copie el número.
APERTURAS_POR_TOKEN = 30
VENTANA_LIMITE_SEG = 600
APERTURAS_POR_IP = 120
# Cada permiso de estos tres es un mail que sale (la renovación, el alta) o un formulario de contacto: por eso son pocos y por hora.
VENTANA_HORA_SEG = 3600
RENOVACIONES_POR_IP_HORA = 5
ALTAS_POR_IP_HORA = 10
CONTACTOS_POR_IP_HORA = 10
# Las continuaciones de una pregunta: con un edicto por
# pedido, una pregunta sobre un aviso de 30 edictos son 30 pedidos, y con
# `APERTURAS_POR_TOKEN` en 30 la pantalla se cortaría a la mitad. Cuenta lo que
# la persona hace (una pregunta) y no los pedidos HTTP: el primero pasa por el
# tope general de aperturas y los que continúan (`sigue=1`) por este, que alcanza para
# las 12 preguntas de la hora sobre 30 edictos y no más. Lo que acota lo que se
# le pide al Poder Judicial sigue siendo el tope global de consultas.
CONTINUACIONES_POR_TOKEN = 360
CONTINUACIONES_POR_IP = 720
VENTANA_CONTINUACIONES_SEG = 3600
# El sondeo de `/pj`: la página repite el pedido cada 3 s mientras la
# consulta corre en segundo plano, hasta `SEGUNDOS_MAXIMO_SONDEO_PJ`. Tiene su
# propio tope: entre las continuaciones, unas pocas aperturas con el Poder
# Judicial lento agotarían las 360 por hora y cortarían la pantalla. No toca lo que
# se le pide al Poder Judicial (un sondeo no consulta): eso lo acotan el tope por
# pregunta del aviso y el global.
SONDEOS_POR_TOKEN = 1200
SONDEOS_POR_IP = 2400


class _Busqueda:
    """La lectura de un aviso de edictos en curso, en memoria del proceso.
    `resultado` es ([Detalle], diferido) cuando terminó."""
    __slots__ = ("empezo", "resultado", "fallo")

    def __init__(self, empezo):
        self.empezo = empezo
        self.resultado = None
        self.fallo = False


class UnaLecturaPorServidor:
    """Una lectura del archivo a la vez en todo el servidor (hay dos workers). Es un `flock` sobre un archivo vacío (R2, R8); si no
    se puede abrir queda el semáforo del proceso. `EXPE_LOCK_LECTURA` separa a los tests.
    """

    def __init__(self):
        self._hilos = threading.Semaphore(1)
        self._ruta = os.environ.get("EXPE_LOCK_LECTURA") or os.path.join(
            tempfile.gettempdir(), "expe-lectura-aviso.lock")
        self._archivo = None

    def __enter__(self):
        self._hilos.acquire()
        try:
            self._archivo = open(self._ruta, "a")
            fcntl.flock(self._archivo, fcntl.LOCK_EX)
        except OSError:
            if self._archivo is not None:
                self._archivo.close()
            self._archivo = None
        return self

    def __exit__(self, *_):
        try:
            if self._archivo is not None:
                fcntl.flock(self._archivo, fcntl.LOCK_UN)
                self._archivo.close()
        finally:
            self._archivo = None
            self._hilos.release()


def crear_app(dsn=None, sesion_pj=None, transporte=None,
              remitente=None, base_url=None, ahora=None, llano_cliente=None, valor_ur=None):
    app = Flask(__name__, template_folder="plantillas")
    # El cliente del modelo que explica una resolución en lenguaje llano, con la llave de `politicas`
    # (`EXPE_LLANO_IA=1`); apagada, el botón cuenta el pedido como siempre. Prendida y sin clave, no arranca.
    llano_ia.exigir_clave()
    llano_cliente = llano_cliente if llano_cliente is not None else llano_ia.cliente_del_entorno()
    llano_activo = llano_cliente is not None and llano_ia.habilitado()
    # Lo que se sirve no lleva los comentarios del CSS, que son buena parte del peso de la página; la fuente los conserva.
    app.jinja_loader = css_servido.CargadorSinComentariosCss(os.path.join(app.root_path, "plantillas"))
    # El estilo vive en `static/base.css` (todas las páginas) y `static/portada.css` (la portada), no en un bloque
    # de estilo de la plantilla: así la CSP no necesita `'unsafe-inline'`. Las hojas se sirven sin comentarios.
    # Las hojas y los scripts no dicen nada de nadie: se leen una vez, se comprimen una vez y el teléfono los puede
    # guardar. La URL lleva la huella del contenido para que un despliegue nunca deje una página con el archivo viejo.
    estaticos = {}
    for nombre in sorted(os.listdir(app.static_folder)):
        if not nombre.endswith((".css", ".js")):
            continue
        with open(os.path.join(app.static_folder, nombre), encoding="utf-8") as f:
            texto = f.read()
        if nombre.endswith(".css"):
            texto = css_servido.quitar_comentarios_de_hoja(texto)
            # El plazo del respaldo de la página del edicto: el mismo del script, de una sola constante.
            texto = texto.replace("{{ espera_pagina_edicto }}", str(politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO))
        datos = texto.encode()
        estaticos[nombre] = (datos, gzip.compress(datos, 9, mtime=0), css_servido.huella(texto))
    app.jinja_env.globals["estatico"] = lambda nombre: f"/static/{nombre}?v={estaticos[nombre][2]}"

    def estatico():
        nombre = request.path.rsplit("/", 1)[1]
        datos, comprimido, huella = estaticos[nombre]
        tipo = "text/css" if nombre.endswith(".css") else "text/javascript"
        con_gzip = request.accept_encodings["gzip"] > 0
        resp = Response(comprimido if con_gzip else datos, mimetype=tipo)
        if con_gzip:
            resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
        # Solo la URL con la huella de ESTE contenido: en medio de un despliegue, un proceso viejo al que le piden
        # la huella nueva no deja guardado lo viejo bajo esa dirección.
        resp.se_guarda = request.args.get("v") == huella
        return resp

    for _nombre in estaticos:
        app.add_url_rule(f"/static/{_nombre}", "estatico", estatico)

    app.wsgi_app = IPReal(app.wsgi_app)
    app.config["DSN"] = dsn or os.environ.get("DATABASE_URL")
    # Los datos de contacto van en configuración, no hardcodeados,
    # y se verifican antes de lanzar.
    app.config["CONTACTOS"] = os.environ.get("CONTACTOS", "")
    # `textos` para todas las plantillas, una vez al crear la app: el `<title>` de
    # `base.html` lo necesita en cada página, y una ruta que no lo pasara dejaría
    # la pestaña diciendo " · " sin fallar.
    app.jinja_env.globals["textos"] = textos
    # Con la llave prendida, cada resolución lleva una sola caja, «En lenguaje llano», con su botón; la usan la
    # página de la resolución y los días de la del expediente (`_dias.html`).
    app.jinja_env.globals["llano_activo"] = llano_activo
    app.jinja_env.globals["llano_ia"] = llano_ia
    app.jinja_env.globals["codigo_url"] = politicas.CODIGO_URL
    app.jinja_env.globals["faq_jsonld"] = faq_jsonld()
    app.jinja_env.globals["sitio_jsonld"] = sitio_jsonld
    # La línea de «el Poder Judicial no responde», para las plantillas que la muestran. Una sola
    # función (`fuentes_pj.linea`), que nunca lanza: si la base no contesta, la página sale sin esa línea.
    def _linea_pj(fuente, cuando=None):
        try:
            with _conectar() as conn:
                return fuentes_pj.linea(conn, fuente, cuando)
        except Exception:                     # noqa: BLE001
            return ""
    def _edictos_sin_mirar():
        try:
            with _conectar() as conn, conn.transaction():
                desde = archivo_edictos.inicio_ventana(_ahora().date())
                return textos.edictos_faltan(fuentes_pj.dias_sin_leer(conn, desde),
                                             fuentes_pj.dias_sin_leer(conn, desde, agotados=True))
        except Exception:                     # noqa: BLE001
            return ""
    app.jinja_env.globals["linea_pj"] = _linea_pj
    app.jinja_env.globals["edictos_sin_mirar"] = _edictos_sin_mirar
    def _enlace_resolucion(token, numero=None):
        """El enlace del evento a la resolución que citó la audiencia: `/v/<token>/decreto/<número>`, con el token
        de esta vista y ningún otro; sin el número, la lista de resoluciones del mismo expediente."""
        sitio = (app.config.get("BASE_URL") or request.url_root).rstrip("/")
        base = urlunsplit(urlsplit(sitio)[:2] + ("", "", ""))
        return f"{base}/v/{token}/decreto/{numero}" if numero else f"{base}/v/{token}/decretos"
    def _enlaces_calendario(a, juzgado=None, iue=None, token=None):
        """Google Calendar y Outlook para la caja de la audiencia: el título con el número, el juzgado como en la caja y
        el enlace a la resolución con el token de esta página (`audiencias_db.enlaces_externos`). Nunca lanza."""
        try:
            nombre = (juzgado.get("nombre_completo") or juzgados.nombre_legible(juzgado["nombre"])) if juzgado else None
            return audiencias_db.enlaces_externos(a, nombre, juzgado.get("direccion") if juzgado else None, iue=iue,
                                                  enlace=(_enlace_resolucion(token).removesuffix("/decretos") if a.get("de_edicto")
                                                          else _enlace_resolucion(token, a.get("decreto"))) if token else None)
        except Exception as e:                # noqa: BLE001
            log.warning("enlaces de calendario no disponibles (%s)", type(e).__name__)
            return None
    app.jinja_env.globals["enlaces_calendario"] = _enlaces_calendario
    # «Seguir un expediente» en la barra, con la llave de la puerta de la portada y de `/alta`. Se lee en cada
    # página y no al crear la app: así la barra ofrece lo mismo que la ruta, aunque cambie un interruptor.
    app.jinja_env.globals["alta_abierta"] = lambda: bool(politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO)
    # La misma llave que la puerta de edictos de la portada: el menú no ofrece una página que redirige.
    app.jinja_env.globals["puerta_edictos_abierta"] = lambda: bool(
        (politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO) and politicas.EDICTOS_ACTIVO)
    # La entrada a la cuenta es por correo: sin el alta por correo no hay a quién mandarle el enlace.
    app.jinja_env.globals["entrar_abierta"] = lambda: bool(politicas.ALTA_WEB_ACTIVA)

    def _enlace_de_la_cuenta():
        """Dentro de la cuenta (`/m/<token>…`), el «Entrar» del menú es «Mi cuenta» y vuelve al tablero, no pide el correo."""
        barra = g.get("barra_de_adentro")
        if barra:
            return barra["inicio"]
        token = (request.view_args or {}).get("token") if request.path.startswith("/m/") else None
        if token:
            return f"/m/{token}"
        token = (request.view_args or {}).get("token") if request.path.startswith("/v/") else None
        if not token:
            return None
        # Solo con un enlace que existe: la página de un token inventado no lo repite en ninguna dirección.
        try:
            with _conectar() as conn:
                fila = repo.resolver(conn, token, "vista")
        except Exception as e:                # noqa: BLE001
            log.warning("el menú no pudo mirar el enlace (%s)", type(e).__name__)   # el menú no tumba una página de error
            return None
        return f"/v/{token}/cuenta" if fila and fila.get("usuario_id") is not None else None
    app.jinja_env.globals["enlace_de_la_cuenta"] = _enlace_de_la_cuenta
    app.jinja_env.globals["fuente_expedientes"] = fuentes_pj.EXPEDIENTES
    app.jinja_env.globals["fuente_edictos"] = fuentes_pj.EDICTOS
    # Los enlaces a las tres páginas, con el título de cada una: portada, `/faqs`
    # y las tres se enlazan entre sí desde esta lista y de ninguna otra.
    app.jinja_env.globals["paginas_publicas"] = [
        (v[0], v[1], e) for e, v in PAGINAS_PUBLICAS.items()]
    app.jinja_env.globals["explicar_oficina"] = dias.explicacion_oficina
    app.jinja_env.globals["oficina_alta"] = dias.oficina_alta
    # El recorrido del día en una línea, cada oficina con explicación enlazada a ella en el glosario plegado.
    app.jinja_env.globals["oficinas_de"] = dias.oficinas_de
    app.jinja_env.globals["ancla_oficina"] = dias.ancla_oficina
    app.jinja_env.globals["oficinas_explicadas"] = dias.oficinas_explicadas
    app.jinja_env.globals["resaltar_edictos"] = glosario.resaltar_varios
    app.jinja_env.globals["juzgado_del_texto"] = edictos.juzgado_del_texto
    # El título del día en la página lleva DOS PUNTOS cuando hay decreto:
    # abajo va el texto, y los dos puntos abren lo que sigue.
    app.jinja_env.globals["titulo_pagina"] = dias.titulo_pagina
    # El plazo del respaldo de CSS de la página del edicto: el mismo del
    # script, de una sola constante, y en `static/base.css`.
    app.jinja_env.globals["espera_pagina_edicto"] = politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO
    app.jinja_env.globals["sondeo_pj"] = politicas.SEGUNDOS_MAXIMO_SONDEO_PJ

    @app.context_processor
    def cuando():
        """La hora de Montevideo en que se armó la página, distinta de `visto`, para que quien deja la pestaña abierta sepa que
        mira algo viejo.
        """
        return {"generada": fechas.con_hora(_ahora())}

    @app.template_filter("partes_iue")
    def partes_iue(iue):
        """`999-99999/2099` -> los tres campos del buscador del PJ.

        Devuelve None si la IUE no tiene la forma esperada: sin los tres
        números el formulario no se puede armar, y es mejor no mostrar el
        botón que mostrar uno que lleva a una búsqueda vacía.
        """
        m = comandos.RE_IUE.match((iue or "").strip())
        if not m:
            return None
        return {"sede": m.group(1), "numero": m.group(2), "anio": m.group(3)}

    @app.template_filter("enlace_expediente_pj")
    def enlace_expediente_pj(iue):
        """La dirección del expediente en la consulta del PJ (acepta GET), o None si la IUE no tiene la forma esperada."""
        partes = partes_iue(iue)
        if partes is None:
            return None
        return (f"{textos.PJ_BUSCADOR}?sede={partes['sede']}&numero={partes['numero']}"
                f"&anio={partes['anio']}&bAceptar=Ver+Datos")

    @app.template_filter("iue_pj")
    def iue_pj(iue):
        """La IUE como la escribe el sistema del Poder Judicial en la dirección
        de un decreto: año con cuatro cifras, número con relleno a seis y sede
        con relleno a cuatro, pegados.

        `999-99999/2099` -> `20990999990999`. La forma está confirmada con dos
        casos, no deducida de uno. None si la IUE no tiene la forma esperada.
        """
        partes = partes_iue(iue)
        if partes is None:
            return None
        return f"{partes['anio']}{int(partes['numero']):06d}{int(partes['sede']):04d}"

    # Los números del directorio de ayuda gratuita: fijos, 0800, celulares y los centrales 19XX seguidos de su interno.
    numero_suelto = re.compile(r"(?<![\d$./])(0800 ?\d{4}|0\d{2} \d{3} \d{3}|[24]\d{3}[ .]\d{4}|19\d{2}(?=\s*(?:[Ii]nt|opci|$)))(?![\d])")
    correo_suelto = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

    @app.template_filter("contactos")
    def contactos(valor, con_telefonos=False):
        """Cada correo como `mailto:` y, donde el renglón es de teléfono, cada número como `tel:`. El interno queda como texto."""
        from markupsafe import Markup, escape
        html = str(escape(valor))
        if con_telefonos:
            html = numero_suelto.sub(lambda m: f'<a href="tel:{re.sub(r"[ .]", "", m.group(1))}">{m.group(1)}</a>', html)
        return Markup(correo_suelto.sub(lambda m: f'<a href="mailto:{m.group(0)}">{m.group(0)}</a>', html))

    @app.template_filter("telefono")
    def telefono(t):
        """"Tel: 1907 Interno 7771", con el enlace en la central, desde las
        mismas constantes que el bot. Sin forma de teléfono, "Tel:" y el texto
        tal cual, sin enlace."""
        from markupsafe import Markup, escape
        if not t.get("tel"):
            if juzgados.ya_dice_tel(t["texto"]):
                return t["texto"]
            return textos.JUZGADO_TEL.format(numero=t["texto"])
        enlace = Markup('<a href="tel:{}">{}</a>').format(t["tel"], t["central"])
        if t.get("interno"):
            return Markup(escape(textos.JUZGADO_TEL_INTERNO)).format(
                central=enlace, interno=t["interno"])
        return Markup(escape(textos.JUZGADO_TEL)).format(numero=enlace)

    @app.template_filter("fecha_corta")
    def fecha_corta(f):
        """`date` a dd/mm/aaaa. Las fechas de un edicto van juntas en una línea
        (un edicto se publica varios días), así que se escriben cortas."""
        return fechas.corta(f)

    # La fecha que llega como texto del Poder Judicial: la tabla de la consulta
    # de edictos trae las fechas en ISO, y este filtro las escribe igual que el
    # resto de la pantalla.
    app.template_filter("fecha_de_texto")(fechas.de_texto)

    # El nombre de la sede escrito entero, como en el bot: todo cambio en un
    # canal se revisa contra el otro.
    app.template_filter("sede_legible")(juzgados.nombre_legible)
    app.template_filter("enlace_mapa")(juzgados.enlace_mapa)
    # El teléfono que devuelve la Ventanilla viene como un texto con internos:
    # se parte con la misma función que la tabla de sedes, y cada parte pasa por
    # el filtro de arriba. Una sola idea de qué es un teléfono.
    app.template_filter("telefonos")(juzgados.telefonos)

    # La línea de las sedes del mismo domicilio, con la misma función
    # que el bot: dos redacciones del mismo hecho serían dos hechos.
    app.template_filter("linea_vecinas")(
        lambda vecinas: juzgados.linea_vecinas(vecinas, textos))
    # Y la del horario: con rótulo solo en los que se atienden en la
    # OFGECEN, con la misma función que el bot.
    app.template_filter("linea_horario")(
        lambda juzgado: juzgados.linea_horario(juzgado, textos))

    @app.template_filter("con_enlaces")
    def con_enlaces(texto):
        """Un texto de una línea (un ítem de lista) con sus enlaces, sin párrafo alrededor."""
        from markupsafe import Markup, escape
        return Markup(_con_enlaces(escape(texto)))

    @app.template_filter("parrafos")
    def parrafos(texto):
        """Texto de `textos.py` a HTML: descarta el corte duro del mail y respeta las líneas en blanco."""
        from markupsafe import Markup, escape
        bloques = [" ".join(b.split())
                   for b in (texto or "").split("\n\n") if b.strip()]
        return Markup("".join(f"<p>{_con_enlaces(escape(b))}</p>" for b in bloques))

    @app.template_filter("sin_cortar_iue")
    def sin_cortar_iue(html):
        """Cada número de expediente de un HTML ya armado (`parrafos`, o un texto escapado) en un `<span>` que no
        se parte al final del renglón, porque «1-» arriba y «12345/2025» abajo no se leen como un número. Solo toca el
        texto, nunca lo de adentro de una etiqueta (un `href`)."""
        from markupsafe import Markup, escape
        partes = re.split(r"(<[^>]*>)", str(escape(html)))
        return Markup("".join(
            p if p.startswith("<") else RE_IUE_SUELTA.sub(r'<span class="sin-corte">\g<0></span>', p)
            for p in partes))

    @app.template_filter("parrafos_con_anclas")
    def parrafos_con_anclas(texto, pregunta):
        """Lo mismo que `parrafos`, con el `id` puesto EN el párrafo que le toca: el enlace de la portada a
        «Android» o «iPhone» cae en el párrafo de su aparato y no en el título de la pregunta. La lista de
        párrafos con ancla sale de `textos.ANCLAS_EN_PARRAFO`."""
        from markupsafe import Markup, escape
        html = str(parrafos(texto))
        for prefijo, ancla in textos.ANCLAS_EN_PARRAFO.get(pregunta, ()):
            marca = "<p>" + str(escape(prefijo))
            html = html.replace(marca, f'<p id="{ancla}">' + str(escape(prefijo)), 1)
        return Markup(html)

    def _con_enlaces(escapado):
        """Convierte `[texto](url)` en enlace después de escapar, solo hacia `textos.HOSTS_DE_ENLACES_PROPIOS`, `BASE_URL` o
        `politicas.CODIGO_URL` exacta: también corre sobre lo que alguien escribió, y sería phishing dentro del dominio.
        """
        propios = set(textos.HOSTS_DE_ENLACES_PROPIOS)
        base = urlsplit(app.config.get("BASE_URL") or "").hostname
        if base:
            propios.add(base)

        def _uno(m):
            host = (urlsplit(m.group(2)).hostname or "").lower()
            # `mailto:` solo a una dirección nuestra, exacta: nunca a una que haya escrito alguien.
            if m.group(2).startswith("mailto:"):
                if m.group(2)[len("mailto:"):] == direcciones.HOLA.direccion:
                    return f'<a href="{m.group(2)}">{m.group(1)}</a>'
                return m.group(0)
            if m.group(2) in textos.ENLACES_DE_AFUERA_EXACTOS:  # la dirección exacta, no el sitio
                return f'<a href="{m.group(2)}" rel="noreferrer">{m.group(1)}</a>'
            if host in propios or (politicas.CODIGO_URL and m.group(2) == politicas.CODIGO_URL):
                return f'<a href="{m.group(2)}" rel="noreferrer">{m.group(1)}</a>'
            return m.group(0)
        return textos.ENLACE_EN_TEXTO.sub(_uno, str(escapado))
    sesion = sesion_pj or requests.Session()
    app.config["BASE_URL"] = base_url or os.environ.get("BASE_URL", "")
    # Las etiquetas de verificación de propiedad de Search Console y Bing, de `/etc/expe/env`. Sin la variable no
    # sale la etiqueta. Solo se acepta un valor con la forma de un código (letras, números, `_` y `-`): lo que no la
    # tiene se descarta y se dice, en vez de meterlo en el HTML.
    for _variable in ("VERIFICACION_GOOGLE", "VERIFICACION_BING"):
        _valor = os.environ.get(_variable, "").strip()
        if _valor and not re.fullmatch(r"[A-Za-z0-9_\-]{10,128}", _valor):
            log.warning("%s no tiene la forma de un código de verificación: se ignora", _variable)
            _valor = ""
        app.config[_variable] = _valor
    app.config["REMITENTE"] = remitente or os.environ.get("REMITENTE", "")
    # El transporte de producción se arma al construir la app. Si el correo no está configurado la web no muere (quien lee su
    # resolución no manda correos): queda un transporte que falla siempre y en ERROR.
    if transporte is None:
        from sender.transporte import TransporteSES, TransporteSinConfigurar
        try:
            transporte = TransporteSES()
        except Exception as e:
            log.error("SIN CORREO: %s. La página anda; el alta por web no "
                      "puede mandar la verificación.", e)
            transporte = TransporteSinConfigurar(f"sin transporte de mail: {e}")

    # Igual que el bot: el proceso vivo puede quedar atrás del disco y eso no
    # se ve como "hay que reiniciar", se ve como 500 en unas rutas y 200 en
    # otras. Queda en el log al arrancar y en `/salud`.
    marca = version.Version()

    # Los pedidos al PJ que hace la web (decretos, alta, lecturas) salen con
    # el User-Agent identificable, igual que los del worker.
    chequeo.identificar_user_agent()

    por_token = Limite(APERTURAS_POR_TOKEN, VENTANA_LIMITE_SEG)
    por_ip = Limite(APERTURAS_POR_IP, VENTANA_LIMITE_SEG)
    por_token_sigue = Limite(CONTINUACIONES_POR_TOKEN, VENTANA_CONTINUACIONES_SEG)
    por_ip_sigue = Limite(CONTINUACIONES_POR_IP, VENTANA_CONTINUACIONES_SEG)
    por_token_sondeo = Limite(SONDEOS_POR_TOKEN, VENTANA_CONTINUACIONES_SEG)
    por_ip_sondeo = Limite(SONDEOS_POR_IP, VENTANA_CONTINUACIONES_SEG)
    # Más chico: cada permiso acá es un mail que sale.
    por_ip_renovacion = Limite(RENOVACIONES_POR_IP_HORA, VENTANA_HORA_SEG)
    # El alta también manda mails, y a direcciones que todavía no confirmaron
    # nada. Mismo criterio que la renovación.
    por_ip_alta = Limite(ALTAS_POR_IP_HORA, VENTANA_HORA_SEG)
    por_cuenta_entrada = Limite(3, 24 * VENTANA_HORA_SEG)

    @app.before_request
    def _solo_del_mismo_origen():
        """Un POST de otro sitio no gasta nuestros topes ni manda un correo (lo tiene toda ruta POST de la app, `/contacto`,
        `/v`, `/m`, `/e`, `/b`, `/s` incluidas). No hay un CSRF clásico (sin cookies ni sesión), pero un sitio ajeno podría armar un formulario que mandara a cada visitante
        a una de estas rutas. Se rechaza con 403 lo que declara venir de otro origen (`Sec-Fetch-Site`) o cuyo `Origin` no es el nuestro. Un cliente que no manda
        ninguno de los dos pasa (el aviso de SES/SNS, un programa, un iPhone viejo)."""
        if request.method != "POST":
            return None
        sitio = request.headers.get("Sec-Fetch-Site")
        if sitio is not None and sitio not in ("same-origin", "none"):
            abort(403)
        origen = request.headers.get("Origin")
        if origen == "null":
            # `null` es siempre 403, con o sin `Sec-Fetch-Site`: la web manda `Referrer-Policy: same-origin` (abajo), con la que un formulario del
            # propio sitio lleva su origen real; un `null` no se puede atribuir a nadie.
            abort(403)
        if origen is not None:
            propios = {request.host_url.rstrip("/")}
            base = (app.config.get("BASE_URL") or "").rstrip("/")
            if base:
                propios.add(base)
            if origen.rstrip("/") not in propios:
                abort(403)
        return None

    @app.after_request
    def cabeceras(resp):
        # Que el token no viaje a terceros al seguir cualquier link. `same-origin` y no `no-referrer`: con `no-referrer` el navegador
        # manda `Origin: null` en CADA POST, también al propio sitio, y la regla de origen rechaza `null`: no andaría ningún formulario. Con
        # `same-origin` el POST al propio sitio lleva el origen real, y hacia otro sitio no se manda referer (los enlaces ajenos llevan además
        # `rel="noreferrer"`). El referer que ve nuestro propio servidor no se registra: el log de nginx no tiene `$http_referer`.
        resp.headers["Referrer-Policy"] = "same-origin"
        # Lista blanca: lo que no está nombrado no se indexa. La cabecera es
        # lo que MANDA; `robots.txt` solo pide, y un robot que no lo respeta
        # igual ve esto.
        resp.headers["X-Robots-Tag"] = (
            "index, follow" if request.endpoint in INDEXABLES and not g.get("barra_de_adentro")
            else "noindex, nofollow")
        # Carátula, decreto, fragmento o token: no se guarda en ningún caché,
        # en ninguna página. Lo único que se guarda son las hojas y los scripts
        # pedidos con su huella, que son iguales para todo el mundo.
        resp.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if getattr(resp, "se_guarda", False)
            else "no-store, max-age=0")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # `frame-ancestors 'none'` reemplaza a `X-Frame-Options`, para que la política viva en un solo lugar.
        resp.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none';"
            " frame-ancestors 'none'; manifest-src 'self'")
        # La página del edicto suma `connect-src 'self'`: su script trae lo del
        # Poder Judicial después de dibujar. Propio y en un archivo: nada en línea
        # y nada de afuera.
        if request.endpoint == "edicto":
            resp.headers["Content-Security-Policy"] += "; script-src 'self'; connect-src 'self'"
        # Las demás páginas permiten un script PROPIO (`'self'`: nada en línea y nada
        # de afuera) sin `connect-src`: `menu.js` abre el menú ☰ del celular desde la
        # barra de todas ellas, y la portada (`registro.js`) y el alta (`medios.js`)
        # traen el suyo. Ninguno pide nada a ningún lado.
        else:
            resp.headers["Content-Security-Policy"] += "; script-src 'self'"
            # Salvo las que muestran las casillas de aviso de una audiencia (`audiencia.js` guarda cada una) o, con la
            # llave prendida, el botón de explicar (`llano.js`): las dos piden a la ruta del propio formulario.
            if request.environ.get("expe.casillas") or (
                    llano_activo and request.endpoint in ("vista", "vista_actual", "un_decreto", "explicacion", "compartido_expediente", "compartido_resolucion",
                                                          "compartido_explicar_resolucion", "compartido_edictos", "compartido_explicar_edicto")):
                resp.headers["Content-Security-Policy"] += "; connect-src 'self'"
        return resp

    # La lectura del aviso de edictos corre en segundo plano, en un hilo, fuera del pedido.
    def _lanzar(f):
        threading.Thread(target=f, daemon=True).start()
    _busquedas = {}
    _busquedas_cerrojo = threading.Lock()
    _lectura_a_la_vez = UnaLecturaPorServidor()

    def _limitar(token, continuacion=False, sondeo=False):
        # Dos topes y dos textos: el de la conexión y el del
        # enlace darían el mismo, y decirle «desde tu conexión» a quien abrió el
        # mismo enlace muchas veces describe otra cosa. Lo que cambia es
        # qué tiene que hacer, y en el segundo caso el enlace sigue sirviendo.
        tope_ip, tope_token = ((por_ip_sondeo, por_token_sondeo) if sondeo
                               else (por_ip_sigue, por_token_sigue) if continuacion
                               else (por_ip, por_token))
        if not tope_ip.permite(request.remote_addr or "?"):
            abort(429)
        if not tope_token.permite(token):
            abort(429, description=textos.DEMASIADAS_APERTURAS)

    def _llano(res):
        """La frase en llano de cada fórmula frecuente que trae el texto recién traído, para la caja de debajo.
        Se calcula en memoria y no se guarda (R2); sin texto, nada."""
        return formulas_llano.encontrar(res.texto) if res.estado == mod_decreto.OK else []

    def _audiencia_del_decreto(res, fila, fecha_decreto, numero=None):
        """La audiencia que el texto recién traído convoca, guardada (solo fecha y hora, R2) y lista para ofrecer.

        Nunca lanza: si algo falla la página sigue sin la oferta. Devuelve el dict de `audiencias_db.guardar` más
        la frase, o None."""
        if res.estado != mod_decreto.OK or fecha_decreto is None:
            return None
        try:
            aud = audiencia_decreto.extraer(res.texto, fecha_decreto)
            if aud is None:
                return None
            with _conectar() as conn:
                g = audiencias_db.guardar(conn, fila["expediente_id"], aud, None, fecha_decreto, _ahora().date())
                if g is None:
                    return None
                if aud.hora is None and g["nueva"]:  # Una vez por audiencia, no por cada vez que se abre la página
                    metricas.contar(conn, _ahora().date(), metricas.AUDIENCIA_SIN_HORA)
            if g["hora"] is not None:
                request.environ["expe.casillas"] = True
            # `en_persona` sale del texto recién traído y vive lo que dura la página: no va a la base (R2, R7).
            # `decreto`: el número de la resolución, para el enlace del evento; vive lo que dura la página, la base no lo guarda.
            return {**g, "decreto": numero, "frase": textos.audiencia_frase(g), "con_hora": g["hora"] is not None,
                    **textos.audiencia_renglones(g),
                    "cuando": textos.audiencia_corta(g),
                    "en_persona": audiencia_decreto.pide_ir_en_persona(res.texto), **_avisos_de_la_caja(g, fila)}
        except Exception as e:
            log.warning("audiencia del decreto no disponible: %s", type(e).__name__)
            return None

    def _audiencias_guardadas(fila, ya_vistas):
        """Las audiencias que vienen de este expediente (solo fecha y hora, R2) y que ninguna resolución visible muestra,
        listas para la misma caja. Sin el número de la resolución ni si pide ir en persona: eso se lee del texto, y el
        texto no se guarda. Nunca lanza."""
        try:
            with _conectar() as conn:
                guardadas = audiencias_db.de_la_suscripcion(conn, fila["suscripcion_id"], _ahora().date())
            salida = []
            for guardada in guardadas:
                if guardada["uid"] in ya_vistas:
                    continue
                if guardada["hora"] is not None:
                    request.environ["expe.casillas"] = True
                salida.append({**guardada, "decreto": None, "frase": textos.audiencia_frase(guardada), "con_hora": guardada["hora"] is not None,
                               **textos.audiencia_renglones(guardada), "cuando": textos.audiencia_corta(guardada),
                               "en_persona": False, **_avisos_de_la_caja(guardada, fila)})
            return salida
        except Exception as e:
            log.warning("audiencias guardadas no disponibles: %s", type(e).__name__)
            return []

    def _avisos_de_la_caja(g, fila):
        """Los avisos ya guardados de esta audiencia, para que las casillas salgan como están. Sin hora no hay recordatorio
        y no se lee nada. Si la lectura falla salen sin marcar: marcar de nuevo no duplica (`recordar` es `on conflict do
        nothing`), una casilla sin marcar no saca nada, y queda la línea en el log."""
        if g["hora"] is None:
            return {}
        try:
            with _conectar() as conn:
                avisos = {"avisos_pedidos": audiencias_db.avisos_pedidos(conn, g["id"], fila["suscripcion_id"])}
                enviados = getattr(audiencias_db, "avisos_enviados", None)
                if enviados:
                    avisos["avisos_enviados"] = enviados(conn, g["id"], fila["suscripcion_id"])
                return avisos
        except Exception as e:
            log.warning("avisos de la audiencia no disponibles: %s", type(e).__name__)
            return {"avisos_pedidos": []}

    def _mensaje(titulo, cuerpo, codigo=200, token=None, volver_texto=None, salidas=(),
                 reintentar=None, enviado=False, aviso=None,
                 sin_documento=None, cuenta=None, otro_intento=None, primera_vez=False, accion_extra=None, edicto=None,
                 inicio_cuenta=None):
        # `edicto`: el token del edicto desde el que se llegó, para ofrecer «Volver al edicto» y no el inicio.
        # `sin_documento`: la ficha del edicto cuyo documento no se pudo traer; reemplaza a `cuerpo` por el bloque de
        # «no pudimos consultar» de la página del edicto, que arma el enlace.
        # `enviado`: la pantalla de «correo enviado»; `aviso`: lo que pasó con un pedido repetido, anunciado como estado.
        # `volver_texto`: el rótulo del botón de volver cuando no es «Volver al expediente» (el recordatorio).
        # `reintentar`: los campos del formulario que se manda otra vez con «Probar de nuevo» (el correo que no salió).
        if edicto and not inicio_cuenta:   # «Inicio» de la barra: la cuenta de quien está mirando ese edicto
            with _conectar() as conn:
                inicio_cuenta = _inicio_desde_edicto(conn, repo.edicto_token(conn, edicto) or {})
        return render_template("mensaje.html", titulo=titulo, cuerpo=cuerpo, volver_texto=volver_texto,
                               textos=textos, token=token, enviado=enviado, aviso=aviso,
                               salidas=salidas, reintentar=reintentar, sin_documento=sin_documento,
                               estados=resultado_edictos, cuenta=cuenta, otro_intento=otro_intento, primera_vez=primera_vez,
                               volver_a=(f"/e/{edicto}", textos.EDICTO_LLANO_VOLVER) if edicto else None,
                               accion_extra=accion_extra, inicio_cuenta=inicio_cuenta), codigo

    def _estado_del_nombre(estado, solo_busqueda):
        """Los renglones (rótulo, dato) de la caja «Lo último» de un nombre buscado. «No lo encontramos» solo sale si la búsqueda hacia atrás se hizo
        y no quedan días sin leer."""
        if not estado:
            return {"ver": None, "hallado": None, "hallado_at": None, "renglones": []}
        renglones, hallado = [], None
        if estado["token"]:
            hallado = textos.CUENTA_EDICTO_HALLADO.format(fecha=fechas.corta(estado["hallado_at"].astimezone(politicas.TZ)))
        elif estado["rastreo_hecho_at"] and not estado["sin_leer"]:
            desde = estado["nombre_desde"]
            renglones.append(("", textos.CUENTA_EDICTO_NADA_DESDE.format(fecha=fechas.corta(desde)) if desde
                              else textos.CUENTA_EDICTO_NADA.format(dias=politicas.DIAS_NOMBRE_EDICTOS)))
        elif estado["rastreo_pedido_at"] and not estado["rastreo_hecho_at"]:
            return {"ver": None, "hallado": None, "hallado_at": None, "renglones": [("", textos.CUENTA_EDICTO_BUSCANDO)]}
        if not solo_busqueda:
            renglones.append((textos.CUENTA_EDICTO_DESDE_ROTULO, fechas.corta(estado["activado_at"].astimezone(politicas.TZ))))
            # La última vez: la de la tanda de cada noche o, si todavía no pasó ninguna, la de la búsqueda hacia atrás.
            ultima = max(filter(None, (estado.get("revisado_at"), estado["rastreo_hecho_at"])), default=None)
            if ultima is not None:
                renglones.append((textos.CUENTA_EDICTO_ULTIMA_ROTULO,
                                  textos.CUENTA_EDICTO_ULTIMA.format(fecha=fechas.corta(ultima.astimezone(politicas.TZ)))))
        return {"ver": f"/e/{estado['token']}" if estado["token"] else None, "hallado": hallado,
                "hallado_at": estado["hallado_at"], "renglones": renglones}

    def _vencido(fila):
        return fila["vence_at"] is not None and fila["vence_at"] < _ahora()

    def _habiles_desde(conn, ubicacion, sede=None):
        """Días hábiles desde el último movimiento (no son días de plazo), o None si el calendario no está vigente o hay una
        anomalía abierta: mejor no mostrar el número que mostrarlo mal.
        """
        if not ubicacion:
            return None
        hoy = _ahora().date()
        if not anomalia.se_puede_mostrar(conn, hoy, hoy):
            return None
        return calendario.dias_habiles(ubicacion[1], hoy, sede)

    def _ahora():
        # `Ahora` existe para los tests: un test que compara dos
        # respuestas enteras no puede depender de en qué minuto cae cada pedido.
        if ahora is not None:
            return ahora()
        from datetime import datetime
        return datetime.now(politicas.TZ)

    def _contar_lenguaje(texto):
        """Cuenta las palabras y fórmulas del decreto que se acaba de leer, ANTES de que `res.texto` se descarte y sin guardarlo (R2). Apagado, no abre ni la base.
        Los decretos suman veces y nunca fuentes distintas: la misma persona puede abrir el mismo decreto veinte veces. Un error no rompe la página (`registrar_seguro`)."""
        if not politicas.LENGUAJE_ACTIVO:
            return
        try:
            with _conectar() as conn:
                lenguaje.registrar_seguro(conn, texto, "decretos", False, hoy=_ahora().date())
        except Exception as exc:
            errores.loguear(log, "lenguaje: no se pudo abrir la base para contar (%s)", exc, "decretos")

    def _conectar():
        return psycopg.connect(app.config["DSN"], autocommit=True)

    def _despachar_en_el_acto(conn, envio_ids):
        """Despacha ya los correos recién encolados. Nunca rompe la página: si falla, el sender los manda."""
        try:
            for envio_id in envio_ids:
                if envio_id:
                    sender_envio.despachar_ahora(
                        conn, envio_id, {"email": transporte},
                        app.config["BASE_URL"], app.config["REMITENTE"])
        except Exception as e:
            errores.loguear(log, "no se pudo despachar en el acto; sale en la corrida del sender", e)

    def _solo_por_correo(conn, usuario_id):
        """El destino de correo si es el ÚNICO canal de la cuenta, o None: con Telegram, la pantalla no habla de la casilla."""
        if repo.tipos_de_destino(conn, usuario_id) != {"email"}:
            return None
        return repo.destino_de_correo(conn, usuario_id)

    def _enviado(titulo, cuerpo, aviso=None, codigo=200, token=None):
        """La pantalla de «enviado», sin botón para repetirlo. Un POST marcado como reenvío sale de una página que ya estaba abierta."""
        if aviso is None and request.form.get("reenvio"):
            aviso = textos.ALTA_REENVIADO
        return _mensaje(titulo, cuerpo, codigo, token=token, enviado=True, aviso=aviso)

    def _frenar_reenvio(conn, destino, titulo, cuerpo, token=None):
        """La respuesta del freno si el botón se tocó antes de tiempo o de más, o None. Los topes son los de las altas."""
        if not destino or not request.form.get("reenvio"):
            return None
        tope = topes.permitir_reenvio(conn, f"destino:{destino}", _ahora().astimezone(politicas.TZ))
        if not tope:
            return None
        aviso = textos.ALTA_REENVIO_PRONTO if tope == topes.PRONTO else textos.ALTA_REENVIO_DIA
        return _enviado(titulo, cuerpo, aviso, 429, token)

    def _lote_o_ultimo(conn, fila):
        """Los movimientos del aviso que abrió la persona.

        Si el token no tiene envío atado, no hay aviso que mostrar: devuelve todo lo que sabemos del expediente
        (`movimientos_para_ver`) y la página dice que es el estado actual.
        """
        if fila.get("lote") is not None and fila.get("lote_corrido"):
            # El aviso corrido mostró también lo del día anterior que llegó después de aquel aviso.
            return repo.movimientos_del_corrido(conn, fila["expediente_id"], fila["lote"], str(politicas.TZ),
                                                fila.get("optin_at"), fila["suscripcion_id"], fila["lote_destino_id"])
        if fila.get("lote") is not None:
            return repo.movimientos_del_lote(conn, fila["expediente_id"],
                                             fila["lote"], str(politicas.TZ), fila.get("optin_at"))
        # No el último lote: excluye `historico`, y en un expediente recién dado de alta sería la lista vacía.
        return repo.movimientos_para_ver(conn, fila["expediente_id"])

    def _render_detalle(fila, movs, volver, ver_completo, desde=0, lote=None, todo=False, explicar=None, lectura=None):
        # Con `explicar` (el número de una resolución, del botón «Explicar esta resolución»), esa resolución
        # trae su resumen en su caja y la persona sigue en la misma página. Si no está entre las que se ven,
        # devuelve None y quien llama decide adónde va.
        # Una línea por DÍA. El nivel decide qué días se muestran, no qué se ve
        # dentro de un día: el recorrido plegado trae todas las oficinas.
        with _conectar() as conn:
            todos = repo.movimientos_para_ver(conn, fila["expediente_id"])
            # Los edictos de este expediente son días más: para la persona, que salga un edicto de su
            # expediente es algo que pasó ese día, igual que un decreto, y
            # separarlo en otra sección la obligaría a cruzar dos listas por
            # fecha. El nivel no los filtra: un edicto puede valer como
            # notificación (artículo 89).
            edictos = repo.edictos_del_expediente(conn, fila["suscripcion_id"])
            if lectura:   # en lo compartido se dice que hay un edicto, sin el enlace con el que se apaga
                edictos = [{**e, "token": None, "aviso": None, "ancla": None} for e in edictos]
            # DÓNDE ESTÁ es independiente del aviso que la persona abrió, y
            # por eso mira todo: el último movimiento es la ubicación actual
            # aunque sea histórico.
            ubicacion = dias.donde_esta(todos)
            # Varias oficinas el último día: el recorrido en orden.
            paso = None if ubicacion else dias.paso_por(todos)
            habiles = _habiles_desde(conn, ubicacion or paso, fila.get("sede"))
            juzgado = juzgados.ficha(conn, _ahora().date(), sede=fila.get("sede"))
        # El día que es la ubicación actual del expediente va en presente
        # (`dias.agrupar`). En la página de un aviso viejo ese día no está en
        # la lista, y todo queda en pasado, que es lo cierto.
        # Sin filtrar por nivel: el nivel gobierna lo que empujamos, no lo que la
        # persona puede pedir, y abrir esta página es pedir ver. Con el filtro,
        # quien está en MENOS no encontraría un día de pura Mesa De Giro. El nivel
        # sigue decidiendo qué días le avisamos, al armar el aviso.
        jornadas = dias.con_edictos(
            dias.agrupar(movs, "MAS", actual=dias.donde_esta(todos)), edictos)
        pagina = jornadas[desde:desde + politicas.DIAS_POR_PAGINA]

        # Dónde está ahora, arriba de todo: para nuestro usuario puede ser la
        # primera pregunta, y una lista de movimientos no la contesta.
        # No dice "activo" ni "cerrado": eso es estado procesal y el ruteo no
        # lo tiene. Dice el lugar, la fecha y cuántos días hábiles
        # pasaron, que son tres cosas que sí nos constan.
        coletilla = textos.habiles(habiles) if (ubicacion or paso) else ""

        # Las tarjetas son de resoluciones y edictos; por dónde pasó va todo junto en una sola (`recorridos`).
        vistas = pagina
        # Un solo recorrido, con la fecha de cada paso: los días de esta página y, en la del aviso, los de después.
        posteriores = []
        if lote and desde == 0:
            fecha_aviso = max(m["fecha"] for m in lote)
            posteriores = dias.agrupar([m for m in todos if m["fecha"] > fecha_aviso], "MAS")
        recorridos, con_fecha = [], set()
        for j in sorted([*posteriores, *pagina], key=lambda j: j.hasta or j.fecha, reverse=True):
            if j.recorrido and j.fecha not in con_fecha:
                con_fecha.add(j.fecha)
                recorridos.append(j)

        terminos = []
        resaltados = []  # Términos distintos por decreto con texto
        explicada = False
        for jornada in vistas:
            jornada.resoluciones = []
            for nro in jornada.decretos:
                res = mod_decreto.traer(sesion, fila["iue"], nro)
                html, encontrados = ("", [])
                if res.estado == mod_decreto.OK:
                    html, encontrados = glosario.resaltar(res.texto)
                    _contar_lenguaje(res.texto)
                    resaltados.append(len(encontrados))
                en_llano = None
                if explicar is not None and dias.numero_para_leer(nro) == dias.numero_para_leer(explicar) and res.estado == mod_decreto.OK:
                    en_llano, explicada = _explicar(res), True
                jornada.resoluciones.append({"res": res, "html": html, "audiencia":
                                             None if lectura else _audiencia_del_decreto(res, fila, jornada.fecha, nro),
                                             "nro": nro,
                                             "llano": _llano(res), "numero": dias.numero_para_leer(nro), "en_llano": en_llano})
                for par in encontrados:
                    if par not in terminos:
                        terminos.append(par)

        # Un pedido al PJ por cada texto de decreto traído.
        traidos = sum(len(j.decretos) for j in vistas)
        if traidos:
            with _conectar() as conn:
                metricas.contar(conn, _ahora().date(), metricas.PEDIDOS_PJ, traidos)
                metricas.glosario_cobertura(conn, _ahora().date(), resaltados)

        if explicar is not None and not explicada:
            return None

        # De la página. Repetirlo en cada día lo vuelve ruido y deja de leerse.
        quedan = len(jornadas) - (desde + len(pagina))
        desaparecido = reglas.dejo_de_aparecer(fila.get("estado"))
        # Lo nuevo, arriba de todo: la resolución, el edicto y la audiencia de los días de esta página. Solo datos
        # que ya están extraídos; un expediente que dejó de aparecer no tiene nada «nuevo» que anunciar.
        lo_nuevo = None
        audiencias_aparte = []
        if desde == 0 and not desaparecido:
            audiencias = [r["audiencia"] for j in vistas for r in j.resoluciones if r["audiencia"]]
            # Las que vienen y ya están guardadas, aunque la resolución que las convocó no sea de las que se ven: sin
            # esto una audiencia citada hace unos días desaparece de la página cuando entran resoluciones nuevas.
            audiencias_aparte = _audiencias_guardadas(fila, {a["uid"] for a in audiencias})
            audiencias = audiencias + audiencias_aparte
            audiencia = min(audiencias, key=lambda a: (a["fecha"], str(a["hora"] or "")), default=None)
            lo_nuevo = {"resolucion": (next((j for j in vistas if j.decretos), None)
                                       or _ultima_resolucion(dias.agrupar(todos, "MAS"), vistas)),
                        "edicto": next((j for j in vistas if j.edicto), None),
                        "audiencia": textos.audiencia_corta(audiencia) if audiencia else "",
                        "audiencia_uid": audiencia["uid"] if audiencia else ""}
        # Cuándo consultamos va siempre al pie; si pasó más de un día sin poder consultar, además se avisa arriba.
        cuando = None if desaparecido else fila.get("ultimo_chequeo_at")
        from datetime import timedelta
        atrasado = bool(cuando) and _ahora() - cuando > timedelta(hours=politicas.HORAS_SIN_CONSULTAR_PARA_AVISAR)
        # «C/» de la carátula, subrayado como las palabras de las resoluciones; va primero porque está arriba.
        caratula, de_caratula = glosario.resaltar_caratula(_caratula(fila))
        terminos = de_caratula + terminos
        if lectura:
            volver_cuenta = lectura["inicio"]
        else:
            with _conectar() as conn:
                volver_cuenta = _volver_a_mi_cuenta(conn, fila)
        return render_template(
            "detalle.html", lectura=lectura, volver_cuenta_texto=textos.VOLVER if lectura else None, volver_cuenta=volver_cuenta, sus=fila, dias=vistas, terminos=terminos, caratula=caratula,
            ubicacion=ubicacion, coletilla=coletilla, juzgado=juzgado, audiencias_aparte=audiencias_aparte,
            paso=paso, paso_oficinas=dias.frase_paso(paso[0]) if paso else "",
            lo_nuevo=lo_nuevo, recorridos=recorridos,
            atrasado=textos.sin_consultar_desde(cuando, bool(fila.get("activa"))) if atrasado else "",
            consultado=textos.consultado_al_pie(cuando),
            mirar_pj=bool(cuando),
            desaparecido=(textos.desaparecido_desde(fila.get("estado_avisado_at")) if desaparecido else ""),
            # Para la banda de la ficha y el enlace desde la resolución que habla de un edicto.
            edictos_exp=edictos,
            decreto=mod_decreto, textos=textos,
            volver=volver, ver_completo=ver_completo,
            # La vista de todo lo registrado lo dice arriba y en la pestaña: sin eso se ve igual que la del aviso.
            todo=todo,
            # Qué pasó después del aviso, solo en la página del aviso: arriba dice
            # dónde está hoy y abajo lo que decía el aviso, y esto dice que quedó viejo.
            fecha_aviso=(max(m["fecha"] for m in lote) if lote else None),
            # Solo se muestran los hechos (`despues[1]`): por dónde pasó ya está en el recorrido.
            despues=(dias.frase_despues(
                todos, max(m["fecha"] for m in lote), edictos=edictos,
                visto=textos.visto(fila.get("ultimo_chequeo_at"), pegado=True),
                # Los días que esta página puso arriba: un edicto
                # que ya tiene su día en la lista no se repite como renglón de
                # este bloque. Sale de `pagina` y no de `jornadas`, porque la
                # condición es «está visible» y no «existe»: con la lista
                # cortada por la paginación su renglón vuelve a ser lo único
                # que lo nombra.
                mostrados={d.fecha for d in vistas})
                     if lote else None),
            quedan=quedan, desde=desde, por_pagina=politicas.DIAS_POR_PAGINA,
            contactos=app.config["CONTACTOS"])

    def _refrescar_pj(conn, exp):
        """El mismo chequeo del worker antes de mostrar, para que la lista y el texto en vivo no queden corridos un día.
        `penalizar=False` y timeout corto.
        """
        hoy = _ahora().date()
        return chequeo.procesar(conn, sesion, exp, hoy, penalizar=False,
                                timeout=politicas.SEGUNDOS_ESPERA_LECTURA)

    # La carátula de cada expediente que se abrió, en la memoria de este proceso y por los mismos minutos que el
    # piso entre lecturas: dentro del piso la lectura no vuelve a consultar, y sin esto la carátula aparecería en la
    # primera apertura y faltaría en la segunda. No se escribe en la base ni en un log.
    caratulas = {}
    caratulas_lock = threading.Lock()

    def _recordar_caratula(expediente_id, traido):
        texto = " ".join(re.sub(r"<[^>]+>", " ", (traido or {}).get("caratula") or "").split())
        if not texto:
            return
        ahora = time.monotonic()
        with caratulas_lock:
            for clave in [k for k, (t, _) in caratulas.items() if ahora - t > politicas.MINUTOS_ENTRE_LECTURAS * 60]:
                del caratulas[clave]
            caratulas[expediente_id] = (ahora, texto)

    def _caratula(fila):
        """La carátula completa, para la ficha de las páginas con token, o vacío.

        Si la lectura de recién no consultó (el piso entre lecturas), sale de lo que este proceso trajo hace menos de
        ese piso; si tampoco, se pide al Poder Judicial, dentro del tope global de consultas. Si no contesta o no la
        trae, la ficha no muestra nada en su lugar.
        """
        with caratulas_lock:
            guardada = caratulas.get(fila["expediente_id"])
        if guardada and time.monotonic() - guardada[0] <= politicas.MINUTOS_ENTRE_LECTURAS * 60:
            return guardada[1]
        try:
            with _conectar() as conn:
                if topes.permitir_consulta(conn) is not None:
                    return ""
                datos = chequeo.pj.consultar_iue(sesion, chequeo.pj.EP_IUE, fila.get("iue_original") or fila["iue"],
                                                 timeout=politicas.SEGUNDOS_ESPERA_LECTURA)
                metricas.contar(conn, _ahora().date(), metricas.PEDIDOS_PJ, (datos or {}).get("pedidos", 1))
        except Exception as e:
            log.warning("ficha: el Poder Judicial no dio el cabezal del expediente (%s)", type(e).__name__)
            return ""
        _recordar_caratula(fila["expediente_id"], datos)
        with caratulas_lock:
            guardada = caratulas.get(fila["expediente_id"])
        return guardada[1] if guardada else ""

    def _abrir_vista(token):
        """(fila, respuesta_de_error), una de las dos None. Toda lectura con token pasa por acá y primero va al PJ."""
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "vista")
            if fila is None:
                return None, _mensaje(textos.LINK_INVALIDO_TITULO,
                                      textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return None, (render_template(
                    "confirmar.html", titulo=textos.LINK_VENCIDO_TITULO, vencido=True,
                    cuerpo=textos.LINK_VENCIDO, boton=textos.LINK_VENCIDO_BOTON,
                    accion=f"/v/{token}/renovar"), 410)
            actividad.anotar(conn, fila.get("usuario_id"))
            traido = bot_sesion.refrescar(conn, bot_repo, fila["expediente_id"],
                                          _refrescar_pj)
            _recordar_caratula(fila["expediente_id"], traido)
            return fila, None

    # ---------------------------------------------------------------- Vista
    @app.get("/salud")
    def salud():
        """Si el proceso corre código más viejo que el disco, lo dice.

        Sin token y sin datos de nadie: es sobre el proceso, no sobre ningún
        expediente. Lo mira `despliegue/desplegar.sh` y cualquiera que se
        pregunte por qué la página hace algo raro.
        """
        atraso = marca.atraso()
        # El `pid` y el `commit` son del worker de Gunicorn que atiende, no del
        # servicio: con `--workers 2`, dos pedidos seguidos pueden contestar desde
        # workers distintos. Por eso el despliegue no se conforma con un 200 suelto
        # (`despliegue/puerta_salud.py`).
        return ({"al_dia": not marca.viejo(),
                 "atraso_minutos": round(atraso / 60, 1),
                 "commit": marca.commit,
                 "pid": marca.pid}, 200 if not marca.viejo() else 503)

    @app.get("/favicon.ico")
    def favicon():
        """El ícono que piden google y los navegadores por costumbre: sin esta ruta el resultado de búsqueda sale
        con un globo genérico. Es el PNG de 48×48 con tipo de imagen; ambos entienden un PNG servido en esta dirección."""
        return send_from_directory(app.static_folder, "icono-48.png", mimetype="image/png",
                                   max_age=86400)

    @app.get("/manifest.json")
    def manifest():
        """La web instalable. Sin token ni dato de nadie."""
        cuerpo = {
            "name": textos.TITULO_SITIO, "short_name": textos.TITULO_SITIO,
            "description": textos.QUE_ES_EXPE,
            "lang": "es", "start_url": "/", "scope": "/",
            "display": "standalone",
            "background_color": "#f7f5f2", "theme_color": "#f7f5f2",  # el fondo claro de la portada
            "icons": [
                {"src": "/static/icono-192.png", "sizes": "192x192",
                 "type": "image/png", "purpose": "any maskable"},
                {"src": "/static/icono-512.png", "sizes": "512x512",
                 "type": "image/png", "purpose": "any maskable"},
            ],
        }
        return json.dumps(cuerpo), 200, {
            "Content-Type": "application/manifest+json; charset=utf-8"}

    @app.get("/sw.js")
    def service_worker():
        """El service worker mínimo: se sirve desde la raíz para que su
        alcance sea todo el sitio, y no cachea nada (ver `static/sw.js`)."""
        return send_from_directory(app.static_folder, "sw.js",
                                   mimetype="text/javascript")

    @app.get(f"/{politicas.INDEXNOW_CLAVE}.txt")
    def indexnow_clave():
        """La clave de IndexNow, pública por diseño: el buscador la pide acá para comprobar que el sitio
        es de quien avisa. Solo la clave, en texto plano."""
        return politicas.INDEXNOW_CLAVE, 200, {"Content-Type": "text/plain; charset=utf-8"}

    @app.get("/robots.txt")
    def robots():
        """`robots.txt` es una cortesía, no una protección: lo que se indexa lo decide la cabecera. `Sitemap` necesita la dirección
        completa, por eso usa `BASE_URL`.
        """
        cuerpo = f"{robots_txt(app)}\nSitemap: {_base()}/sitemap.xml\n"
        return cuerpo, 200, {"Content-Type": "text/plain; charset=utf-8"}

    @app.get("/sitemap.xml")
    def sitemap():
        """Las páginas públicas, para que un buscador sepa que existen.

        Un dominio nuevo no aparece en ningún buscador hasta que alguien se lo
        presenta, y mientras tanto los asistentes que se apoyan en ese índice
        dicen que no pueden ver el sitio aunque esté andando. Se anuncia en
        `robots.txt` y se le da a Google en Search Console.
        """
        # Sin `lastmod`: la fecha real del último cambio de cada página no se puede saber con confianza, porque sus
        # textos viven en `textos.py`, que comparten todas, y la del despliegue no es la del cambio.
        from flask import url_for
        from xml.sax.saxutils import escape
        urls = "".join(
            f"  <url><loc>{escape(_base() + url_for(e))}</loc></url>\n"
            for e in sorted(EN_SITEMAP))
        xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               f"{urls}</urlset>\n")
        return xml, 200, {"Content-Type": "application/xml; charset=utf-8"}

    @app.get("/llms.txt")
    def llms_txt():
        """Qué es expe, para quién, qué hace y qué no, y sus páginas públicas, para los asistentes de IA (llmstxt.org).

        Sale de las constantes de la portada y de la misma lista que el sitemap: una página nueva entra sola, y nada
        con token puede aparecer, porque no está en esa lista."""
        from flask import url_for
        paginas = paginas_indexables()
        lineas = [f"# {textos.NOMBRE}", "", f"> {textos.PORTADA_DESCRIPCION}", "",
                  textos.LLMS_QUE_HACE, "", textos.LLMS_PARA_QUIEN, "", "## Lo que expe no hace", "",
                  *(f"- {x}" for x in textos.LLMS_QUE_NO), "", "## Páginas", ""]
        lineas += [f"- [{paginas[e][0]}]({_base() + url_for(e)}): {paginas[e][1]}" for e in sorted(EN_SITEMAP)]
        return "\n".join(lineas) + "\n", 200, {"Content-Type": "text/plain; charset=utf-8"}

    def _base():
        """`BASE_URL` sin la barra final, o el host del pedido si no hay.

        Sin `BASE_URL` (desarrollo) se usa el host con el que llegó el pedido:
        un sitemap con direcciones relativas no es válido."""
        return (app.config["BASE_URL"] or request.host_url).rstrip("/")

    @app.context_processor
    def indexable():
        """Para que el `meta robots` de la plantilla diga lo mismo que la
        cabecera. Dos caminos que arman el mismo mensaje: si divergen, una
        página dice una cosa en el HTML y otra en la respuesta, y cuál gana
        depende del robot."""
        indexable_ = request.endpoint in INDEXABLES and not g.get("barra_de_adentro")
        # Canonical, descripción y Open Graph SOLO de las indexables, con las
        # descripciones de abajo (`textos.PORTADA_DESCRIPCION` para la portada):
        # una página que sale de la lista blanca no puede seguir diciéndole a un
        # buscador cuál es su dirección. Absoluta, con `BASE_URL`.
        from flask import url_for
        meta = None
        if indexable_:
            meta = {"canonical": _base() + url_for(request.endpoint),
                    "descripcion": paginas_indexables()[request.endpoint][1],
                    # La imagen del enlace compartido: la misma para todas, absoluta (`og:image` no admite relativa).
                    "imagen": _base() + url_for("static", filename="compartir-1200x630.png")}
        return {"indexable": indexable_, "meta_pagina": meta}

    @app.get("/")
    def portada():
        """La portada.

        No lleva formulario: las puertas al alta son dos botones, que salen
        solo con un canal para avisar (`puerta_expedientes`, `puerta_edictos`).
        Las limitaciones viven en un solo lugar, `/faqs`, enlazado desde acá.
        """
        # Las dos puertas se ofrecen con cualquiera de los dos medios prendidos (el correo o Telegram); cada
        # página de acción decide qué ofrece. Y la línea gris de abajo dice cuáles hay, sin prometer el que no está.
        _hay_medio = politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO
        _por_ahora = (textos.PORTADA_POR_AHORA_CON_CORREO
                      if politicas.ALTA_WEB_ACTIVA and politicas.BOT_PUBLICO
                      else textos.PORTADA_POR_AHORA if politicas.BOT_PUBLICO else None)
        return render_template(
            "portada.html", textos=textos, token=None,
            # Las dos puertas, cada una detrás de los mismos interruptores que
            # gobiernan sus rutas: con unos propios, la portada ofrecería una puerta
            # que su ruta redirige.
            puerta_expedientes=_hay_medio,
            puerta_edictos=_hay_medio and politicas.EDICTOS_ACTIVO,
            por_ahora=_por_ahora,
            llano=politicas.LLANO_IA_ACTIVO,
            # El correo se nombra como canal con el MISMO interruptor que la línea de arriba
            puntos=textos.PORTADA_PUNTOS_CON_CORREO if politicas.ALTA_WEB_ACTIVA else textos.PORTADA_PUNTOS,
            # Los tres pasos de «Cómo funciona» nombran el correo con el mismo interruptor.
            pasos=textos.portada_pasos(politicas.ALTA_WEB_ACTIVA))

    def _botones_buscar_edictos():
        """Los botones para buscar un nombre en /edictos, con las mismas llaves que abren `/edictos/alta`
        (`alta._edictos_puerta_abierta`): el bot si `BOT_PUBLICO`, el correo si `ALTA_WEB_ACTIVA`, y nada sin
        `EDICTOS_ACTIVO`. Se lee en cada pedido: una llave que cambia no deja un botón a una página que redirige."""
        if not politicas.EDICTOS_ACTIVO or not (politicas.BOT_PUBLICO or politicas.ALTA_WEB_ACTIVA):
            return None
        return {"telegram": textos.bot_telegram_url("edictos") if politicas.BOT_PUBLICO else None,
                "correo": politicas.ALTA_WEB_ACTIVA}

    def _boton_para_hacerlo(endpoint):
        """El botón de /edictos y de /como-ver-un-expediente, `(dirección, rótulo)`; None en las demás o con la puerta cerrada."""
        if endpoint == "edictos_info" and _botones_buscar_edictos():
            return "/edictos/alta", textos.BOTON_BUSCAR_NOMBRE_EN_EDICTOS
        if endpoint == "como_ver_un_expediente" and (politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO):
            return "/alta", textos.BOTON_BUSCAR_EXPEDIENTE
        return None

    def _pagina_publica(titulo, respuesta, secciones, fuentes, endpoint="",
                       revisada=textos.PAGINA_REVISADA_EL):
        def vista():
            return render_template(
                "pagina_publica.html", textos=textos, token=None,
                titulo=titulo, respuesta=respuesta, secciones=secciones,
                fuentes=fuentes, revisada=revisada,
                buscar=_boton_para_hacerlo(endpoint))
        return vista

    for _endpoint, (_ruta, _t, _d, _r, _s, _f) in PAGINAS_PUBLICAS.items():
        app.add_url_rule(_ruta, _endpoint, _pagina_publica(_t, _r, _s, _f,
                                                           endpoint=_endpoint,
                                                           revisada=textos.PAGINA_SOBRE_REVISADA_EL if _endpoint == "sobre_expe"
                                                           else textos.PAGINA_REVISADA_EL))

    @app.get("/instalar")
    def instalar():
        """Cómo poner expe en la pantalla de inicio. Sale elegido el celular de quien mira, según lo que dice su navegador, o
        el que pidió con `?en=`; no se guarda ni se loguea. Sin token: no habla de ningún expediente."""
        celular = request.args.get("en")
        if celular not in ("android", "iphone"):
            celular = "iphone" if re.search(r"iPhone|iPad|iPod", request.headers.get("User-Agent", "")) else "android"
        return render_template("instalar.html", textos=textos, token=None, celular=celular)

    @app.get("/privacidad")
    def privacidad():
        """Qué datos guarda expe, para qué, con quién, cuánto tiempo y cómo se borran. Sin token: no habla de ningún expediente."""
        return render_template("privacidad.html", textos=textos, token=None)

    @app.get("/licencia")
    def licencia():
        """Qué es el código abierto y el texto de la EUPL v. 1.2. Sin token: no habla de ningún expediente."""
        return render_template("licencia.html", textos=textos, token=None)

    @app.get("/terminos")
    def terminos():
        """Qué se puede esperar de expe y qué no, y cómo se usa. Sin token: no habla de ningún expediente."""
        with _conectar() as conn:
            desde = metricas.terminos_rigen_desde(conn)
        actualizada, secciones = textos.TERMINOS_ACTUALIZADA, textos.PAGINA_TERMINOS_SECCIONES
        if desde and _ahora().date() >= desde:
            if desde > textos.TERMINOS_ACTUALIZADA_EL:
                actualizada = textos.TERMINOS_ACTUALIZADA_NUEVA.format(fecha=f"{fechas.dia_de_mes(desde)} de {desde.year}")
            secciones = textos.PAGINA_TERMINOS_SECCIONES_NUEVAS
        return render_template("terminos.html", textos=textos, token=None, titulo=textos.PAGINA_TERMINOS_TITULO,
                               actualizada=actualizada, respuesta=textos.PAGINA_TERMINOS_RESPUESTA, secciones=secciones)

    @app.get("/terminos/cambios")
    def terminos_cambios():
        """Lo que cambia en los términos, antes y después. La fecha sale recién cuando el aviso se mandó."""
        with _conectar() as conn:
            desde = metricas.terminos_rigen_desde(conn)
        rige = textos.TERMINOS_CAMBIOS_RIGE.format(fecha=f"{fechas.dia_de_mes(desde)} de {desde.year}") if desde else None
        return render_template("terminos.html", textos=textos, token=None, titulo=textos.TERMINOS_CAMBIOS_TITULO,
                               actualizada=None, respuesta=rige, secciones=textos.TERMINOS_CAMBIOS_SECCIONES)

    @app.get("/ayuda-gratuita")
    def ayuda_gratuita():
        """El directorio de asesoramiento legal gratuito, con la fuente de cada recurso. Sin token: no habla de
        ningún expediente. Se lee el archivo en cada pedido, como el calendario: corregir un dato es cambiar
        `datos/recursos_legales.json`, sin reiniciar. Sin directorio, la página lo dice y manda a la guía del Poder
        Judicial en vez de quedar vacía."""
        departamento = request.args.get("departamento")
        if departamento not in recursos.DEPARTAMENTOS:
            departamento = recursos.DEPARTAMENTOS[0]
        grupos, fuentes = recursos.del_departamento(recursos.para_la_pagina(recursos.cargar()), departamento)
        copiado = recursos.copiado_el()
        de_donde = (textos.AYUDA_GRATUITA_DE_DONDE.format(fecha=f"{copiado.day}/{copiado.month}/{copiado.year}")
                    if copiado else None)
        return render_template("ayuda_gratuita.html", textos=textos, token=None, grupos=grupos, fuentes=fuentes,
                               departamentos=recursos.DEPARTAMENTOS, departamento=departamento, de_donde=de_donde,
                               volver_a=_expediente_de_donde_vino())

    def _expediente_de_donde_vino():
        """La ruta del expediente desde el que se llegó, según el Referer del propio sitio, o None. No se guarda ni se
        loguea (lleva el token). `/explicacion` solo acepta POST: se vuelve a la página del aviso."""
        origen = urlsplit(request.headers.get("Referer") or "")
        propios = {request.host, urlsplit(app.config.get("BASE_URL") or "").netloc} - {""}
        ruta = re.fullmatch(r"(/v/[A-Za-z0-9_-]+)(/actual|/explicacion)?", origen.path)
        if origen.netloc not in propios or not ruta:
            return None
        return ruta[1] + ("/actual" if ruta[2] == "/actual" else "")

    def _volver_a_mi_cuenta(conn, fila):
        """El enlace de «Volver a mi cuenta» de las páginas de un edicto, un expediente o una resolución. Sale siempre: quien reciba o vea esa página
        puede entrar a la cuenta. Si se llegó desde la cuenta, vuelve a la misma dirección."""
        origen = urlsplit(request.headers.get("Referer") or "")
        propios = {request.host, urlsplit(app.config.get("BASE_URL") or "").netloc} - {""}
        if origen.netloc in propios and re.fullmatch(r"/m/[A-Za-z0-9_-]+(/edictos)?", origen.path):
            return origen.path
        try:
            return f"/m/{bot_repo.token_de_cuenta(conn, fila['usuario_id'], None, minimo_dias=politicas.DIAS_MINIMOS_ENLACE_CUENTA)}"
        except Exception as e:
            # Sin el botón, pero con el edicto: la vuelta nunca tira la página.
            errores.loguear(log, "página del edicto sin la vuelta a la cuenta", e)
            return None

    def _inicio_desde_edicto(conn, fila):
        """«Inicio» en las preguntas que salen de la página de un edicto: la cuenta, la misma de «Volver a mi cuenta»."""
        cuenta = _volver_a_mi_cuenta(conn, fila) if fila.get("usuario_id") is not None else None
        return cuenta.removesuffix("/edictos") if cuenta else None

    @app.get("/faqs")
    def faqs():
        """Qué es expe y qué no puede hacer, sin token, para explicar las limitaciones con espacio. El texto sale de `textos.FAQ`,
        la misma fuente que el bot y el JSON-LD.
        """
        return render_template("que_es.html", textos=textos, token=None,
                               todas=request.args.get("todas") == "1",
                               abrir=textos.PREGUNTAS_QUE_SE_ABREN.get(request.args.get("abrir", "")))

    @app.get("/v/<token>/faqs")
    def faqs_con_vuelta(token):
        """La misma página con enlace de vuelta. El token va en el path, no en el query string, y no se valida porque no se muestra
        nada del expediente.
        """
        return render_template("que_es.html", textos=textos, token=token,
                               todas=request.args.get("todas") == "1",
                               abrir=textos.PREGUNTAS_QUE_SE_ABREN.get(request.args.get("abrir", "")))

    # `/que-es` redirige a `/faqs`. REDIRECCIÓN PERMANENTE, para que los buscadores tomen la
    # dirección nueva y los enlaces viejos sigan andando. El ancla no se toca: el
    # fragmento (`#p22`) no llega al servidor, así que no hay nada que
    # traducir acá, y el navegador lo conserva al seguir la redirección. Lo que
    # lo sostiene es que `/faqs` declare cada ancla vieja
    # (`textos.ANCLAS_ANTERIORES`). Se conserva la consulta, si vino alguna.
    def _a_faqs(destino):
        consulta = request.query_string.decode()
        return redirect(destino + (f"?{consulta}" if consulta else ""), code=301)

    @app.get("/que-es")
    def que_es_vieja():
        return _a_faqs("/faqs")

    @app.get("/v/<token>/que-es")
    def que_es_vieja_con_vuelta(token):
        return _a_faqs(f"/v/{token}/faqs")

    @app.get("/v/<token>/cuenta")
    def vista_cuenta(token):
        """«Mi cuenta» del menú de un aviso: el token de vista dice de quién es, y de ahí sale el tablero. No consulta al PJ."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "vista")
            if fila is None or fila.get("usuario_id") is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return render_template("confirmar.html", titulo=textos.LINK_VENCIDO_TITULO, vencido=True, cuerpo=textos.LINK_VENCIDO,
                                       boton=textos.LINK_VENCIDO_BOTON, accion=f"/v/{token}/renovar"), 410
            cuenta = bot_repo.token_de_cuenta(conn, fila["usuario_id"], None)
        return redirect(f"/m/{cuenta}", 303)

    @app.get("/m/<token>")
    def cuenta(token):
        """La página de la CUENTA: el índice de expedientes de quien entra por correo.

        El token es la credencial más poderosa del sistema: abre la lista de todos los expedientes de la cuenta.
        Por eso vence siempre, tiene el mismo límite por token que las demás páginas y no muestra IUE ni carátula (R1):
        solo el alias de cada expediente, con el enlace propio de ese expediente (el de vista, con su vencimiento).
        Una cuenta SOLO ve lo suyo: el usuario sale del token y nunca de la dirección."""
        return _pagina_cuenta(token)

    def _ultima_resolucion(jornadas, vistas):
        """El día de la resolución más nueva, para «Lo último», o None. Solo números y fecha: el texto no se pide ni se
        guarda (R2). Si ese día está entre los que muestra la primera página del expediente, el renglón lleva a su caja;
        si es más viejo (`aparte`), a la página de esa resolución."""
        dia = next((j for j in jornadas if j.decretos), None)
        if dia is None:
            return None
        aparte = dia not in vistas
        resoluciones = [{"numero": dias.numero_para_leer(n),
                         "aparte": f"/decreto/{quote(n, safe='/')}" if aparte else None}
                        for n in dia.decretos]
        return {"fecha": dia.fecha, "resoluciones": resoluciones}

    def _lo_ultimo_de(conn, e):
        """Lo mismo que «Lo último» de la página del expediente, para la caja de «Tus expedientes»: la audiencia que viene, el
        edicto y la resolución más nuevos, y la oficina donde está. Sale de lo que ya está guardado (nada del texto de los
        decretos, R2) y mira el expediente entero, como la página sin aviso."""
        todos = repo.movimientos_para_ver(conn, e["expediente_id"])
        ubicacion = dias.donde_esta(todos)
        paso = None if ubicacion else dias.paso_por(todos)
        edictos = repo.edictos_del_expediente(conn, e["suscripcion_id"])
        jornadas = dias.con_edictos(dias.agrupar(todos, "MAS", actual=ubicacion), edictos)
        vistas = jornadas[:politicas.DIAS_POR_PAGINA]
        desaparecido = reglas.dejo_de_aparecer(e.get("estado"))
        audiencias = [] if desaparecido else audiencias_db.de_la_suscripcion(conn, e["suscripcion_id"], _ahora().date())
        audiencia = min(audiencias, key=lambda a: (a["fecha"], str(a["hora"] or "")), default=None)
        lo_nuevo = None
        if not desaparecido:
            lo_nuevo = {"resolucion": _ultima_resolucion(jornadas, vistas),
                        "edicto": next((j for j in vistas if j.edicto), None),
                        "audiencia": textos.audiencia_corta(audiencia) if audiencia else "",
                        "audiencia_uid": audiencia["uid"] if audiencia else ""}
        return {"lo_nuevo": lo_nuevo, "ubicacion": ubicacion, "paso": paso,
                "paso_oficinas": dias.frase_paso(paso[0]) if paso else ""}

    @app.get("/m/<token>/edictos")
    def cuenta_edictos(token):
        """La solapa «Tus edictos» de la cuenta."""
        return _pagina_cuenta(token, solapa="edictos")

    @app.get("/m/<token>/configuracion")
    def cuenta_configuracion(token):
        """La solapa «Configuración»: el enlace personal y borrar todo."""
        return _pagina_cuenta(token, solapa="configuracion")

    def _caratulas_de(filas):
        """{suscripcion_id: carátula} de varios expedientes, pedidas a la vez para que la página no espere de a una."""
        if not filas:
            return {}
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(filas)) as pool:
            hechas = pool.map(lambda e: _caratula({"expediente_id": e["expediente_id"], "iue": e["iue"],
                                                   "iue_original": e.get("iue_original")}), filas)
            return {e["suscripcion_id"]: c for e, c in zip(filas, hechas)}

    def _pagina_cuenta(token, accion=None, solapa="expedientes"):
        """La página de la cuenta, y lo que la persona hace en ella. `accion(conn, usuario_id, expedientes)` corre con la
        cuenta ya abierta y devuelve (recibo, error, alias_pedido, suscripcion_id): el recibo sale arriba, como `status`; el
        error, junto al campo del expediente que lo tuvo. La cuenta sale SIEMPRE del token, y la acción solo puede tocar
        un expediente de esa lista."""
        _limitar(token)
        recibo = error = alias_pedido = sid_error = None
        with _conectar() as conn:
            fila = repo.cuenta_token(conn, token)
            if fila is None:
                # El de compartir solo mira: no entra por ninguna solapa ni por ningún formulario.
                compartido = getattr(repo, "compartir_usuario", None)
                usuario = compartido(conn, token) if compartido and accion is None and solapa == "expedientes" else None
                if usuario is not None:
                    return _pagina_compartida(conn, usuario, token)
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return _cuenta_vencida(conn, fila, token)
            vez_anterior = repo.marcar_cuenta_usada(conn, token)
            actividad.anotar(conn, fila.get("usuario_id"))
            if accion is not None:
                recibo, error, alias_pedido, sid_error = accion(
                    conn, fila["usuario_id"], repo.expedientes_de_la_cuenta(conn, fila["usuario_id"]))
            from datetime import timedelta
            vence = _ahora() + timedelta(days=politicas.TOKEN_VISTA_DIAS)
            filas = repo.expedientes_de_la_cuenta(conn, fila["usuario_id"])
            # La carátula, tal como la da el Poder Judicial y como se ve en la página del expediente: se pide en vivo, de a
            # varios a la vez, y no se guarda (R1). Si no contesta, la caja sale sin ella. Solo en la solapa que la muestra.
            caratulas_vivas = _caratulas_de(filas) if solapa == "expedientes" else {}
            expedientes = [
                {"id": e["suscripcion_id"], "alias": e["alias"], "caratula": caratulas_vivas.get(e["suscripcion_id"], ""),
                 "enlace": f"/v/{bot_repo.token_de_vista(conn, e['suscripcion_id'], vence, minimo_dias=1)}",
                 "iue": e.get("iue"),
                 "sede": juzgados.nombre_legible(e.get("sede")) if e.get("sede") else None,
                 "ultimo": fechas.corta(e["ultimo_mov_at"]) if e.get("ultimo_mov_at") else None,
                 "menos": e.get("nivel") == reglas.MENOS,
                 **(_lo_ultimo_de(conn, e) if solapa == "expedientes" else {}),
                 "nuevo": solapa == "expedientes" and _hay_novedad(conn, e, vez_anterior),
                 "error": error if e["suscripcion_id"] == sid_error else None,
                 "alias_pedido": alias_pedido if e["suscripcion_id"] == sid_error else None}
                for e in filas]
            dejados = repo.expedientes_dejados_de_la_cuenta(conn, fila["usuario_id"]) if solapa == "expedientes" else []
            # Los nombres que busca en los edictos. Esta página es la de la persona y solo se abre con su enlace: acá sí
            # se le muestra su propio nombre (a ella, nunca en una lista ni en un aviso). Sin alias propio, el nombre
            # hace de título.
            vigilados = []
            # «Borrar todo» no depende de que la puerta de edictos esté abierta.
            tiene_nombres = solapa == "configuracion" and bool(bot_repo.nombres_vigilados(conn, fila["usuario_id"]))
            puerta_edictos = _puerta_nombre()
            enlaces = {e["iue"]: e["enlace"] for e in expedientes}
            if puerta_edictos:
                for v in bot_repo.nombres_vigilados(conn, fila["usuario_id"]):
                    entero = bot_repo.nombre_vigilado(conn, fila["usuario_id"], v["id"]) if solapa == "edictos" else None
                    propio = not bot_repo.es_alias_automatico(v["alias"])
                    nombre = f"{entero['nombres'].strip()} {entero['apellidos'].strip()}" if entero else ""
                    estado = bot_repo.estado_vigilado(conn, fila["usuario_id"], v["id"]) if solapa == "edictos" else None
                    visto = _estado_del_nombre(estado, v["solo_busqueda"])
                    numeros = _expedientes_del_edicto(conn, estado["token"]) if visto["ver"] else []
                    vigilados.append({**visto, "varios": bool(estado and (estado.get("cuantos") or 0) > 1), "numeros": [(n, enlaces.get(n)) for n in numeros], "id": v["id"], "alias": v["alias"] if propio else "", "nombre": nombre,
                                      "alias_actual": v["alias"], "solo_busqueda": v["solo_busqueda"]})
        # Los edictos, el último encontrado primero. Es nuevo el que apareció después de la visita anterior; recién buscado un
        # nombre, solo el suyo.
        hallados = sorted((v for v in vigilados if v["ver"]), key=lambda v: v["hallado_at"], reverse=True)
        recien = request.args.get("listo") == "hallado"
        for i, v in enumerate(hallados):
            v["nuevo"] = i == 0 if recien else vez_anterior is None or v["hallado_at"] > vez_anterior
        vigilados = hallados + [v for v in vigilados if not v["ver"]]
        compartir = None
        if solapa == "configuracion":
            with _conectar() as conn:
                prendido = getattr(repo, "compartir_de", None)
                de_compartir = prendido(conn, fila["usuario_id"]) if prendido else None
                compartir = f"{_base()}/m/{de_compartir}" if de_compartir else None
        if recibo is None:
            recibo = textos.CUENTA_LISTO.get(request.args.get("listo"))
        return render_template("cuenta.html", textos=textos, compartir=compartir, expedientes=expedientes, token=None, cuenta=token,
                               solapa=solapa, puerta_edictos=puerta_edictos,
                               vez_anterior=fechas.con_hora(vez_anterior.astimezone(politicas.TZ)) if vez_anterior else None,
                               recibo=recibo, dejados=dejados,
                               lo_que_avisa=reglas.lo_que_avisa(reglas.MENOS), max_alias=politicas.MAX_ALIAS,
                               tope=politicas.TOPE_EXPEDIENTES, vigilados=vigilados, tiene_nombres=tiene_nombres, puede_otro_nombre=len(vigilados) < politicas.MAX_NOMBRES_VIGILADOS, max_nombres=politicas.MAX_NOMBRES_VIGILADOS), (409 if error else 200)

    def _hay_novedad(conn, e, desde):
        """Si el expediente se movió desde la visita anterior: es el que lleva el botón lleno."""
        hay = getattr(repo, "hay_movimiento_desde", None)
        return hay is None or hay(conn, e["expediente_id"], desde)

    def _pagina_compartida(conn, usuario_id, token):
        """Lo que ve quien recibe el enlace para compartir: las mismas tarjetas que la cuenta, sin ningún comando. Todo enlace
        queda bajo el de compartir."""
        ajeno = f"/m/{token}"
        visita = getattr(repo, "ultima_visita", None)
        desde = visita(conn, usuario_id) if visita else None
        filas = repo.expedientes_de_la_cuenta(conn, usuario_id)
        caratulas_vivas = _caratulas_de(filas)
        expedientes = [
            {"id": e["suscripcion_id"], "alias": e["alias"], "caratula": caratulas_vivas.get(e["suscripcion_id"], ""),
             "enlace": f"{ajeno}/ver/{e['suscripcion_id']}", "iue": e.get("iue"),
             "sede": juzgados.nombre_legible(e.get("sede")) if e.get("sede") else None,
             "ultimo": fechas.corta(e["ultimo_mov_at"]) if e.get("ultimo_mov_at") else None,
             "nuevo": _hay_novedad(conn, e, desde), **_lo_ultimo_de(conn, e)}
            for e in filas]
        nombres = []
        if _puerta_nombre():
            enlaces = {e["iue"]: e["enlace"] for e in expedientes}
            for v in bot_repo.nombres_vigilados(conn, usuario_id):
                entero = bot_repo.nombre_vigilado(conn, usuario_id, v["id"])
                estado = bot_repo.estado_vigilado(conn, usuario_id, v["id"])
                visto = _estado_del_nombre(estado, v["solo_busqueda"])
                propio = not bot_repo.es_alias_automatico(v["alias"])
                numeros = _expedientes_del_edicto(conn, estado["token"]) if visto["ver"] else []
                nombres.append({**visto, "ver": f"{ajeno}/ver-edictos/{v['id']}" if visto["ver"] else None,
                                "nuevo": bool(visto["ver"]) and (desde is None or visto["hallado_at"] > desde),
                                "varios": bool(estado and (estado.get("cuantos") or 0) > 1),
                                "numeros": [(n, enlaces.get(n)) for n in numeros], "id": v["id"], "alias": v["alias"] if propio else "",
                                "nombre": f"{entero['nombres'].strip()} {entero['apellidos'].strip()}" if entero else "",
                                "solo_busqueda": v["solo_busqueda"]})
        hallados = sorted((v for v in nombres if v["ver"]), key=lambda v: v["hallado_at"], reverse=True)
        return render_template("compartido.html", textos=textos, lectura=True, expedientes=expedientes,
                               nombres=hallados + [v for v in nombres if not v["ver"]])

    def _compartido(conn, token):
        """De qué cuenta es el enlace para compartir; con cualquier otro enlace, 404."""
        _limitar(token)
        usuario = repo.compartir_usuario(conn, token)
        if usuario is None:
            abort(404)
        return usuario

    def _expediente_compartido(conn, token, suscripcion_id):
        usuario = _compartido(conn, token)
        e = next((e for e in repo.expedientes_de_la_cuenta(conn, usuario) if e["suscripcion_id"] == suscripcion_id), None)
        if e is None:
            abort(404)
        return e

    def _lectura(token, e):
        """El expediente compartido como lo esperan las páginas de `/v`: sin token propio, así que sin nada que cambie algo."""
        fila = {**e, "token": None, "lote": None, "activa": True}
        base = f"/m/{token}/ver/{e['suscripcion_id']}"
        return fila, {"base": base, "inicio": f"/m/{token}", "explicar": f"/m/{token}/explicar/{e['suscripcion_id']}/"}

    @app.get("/m/<token>/ver/<int:suscripcion_id>")
    def compartido_expediente(token, suscripcion_id):
        """La página del expediente, para quien recibió el enlace de compartir. Solo lectura."""
        with _conectar() as conn:
            fila, lectura = _lectura(token, _expediente_compartido(conn, token, suscripcion_id))
            movs = repo.movimientos_para_ver(conn, fila["expediente_id"])
        return _render_detalle(fila, movs, None, None, desde=request.args.get("desde", 0, type=int), lectura=lectura)

    @app.get("/m/<token>/ver/<int:suscripcion_id>/decretos")
    def compartido_decretos(token, suscripcion_id):
        """La lista de resoluciones, para quien recibió el enlace de compartir."""
        with _conectar() as conn:
            fila, lectura = _lectura(token, _expediente_compartido(conn, token, suscripcion_id))
            filas = bot_repo.decretos(conn, fila["expediente_id"])
            cabecera, terminos = _cabecera(conn, fila)
        return render_template("decretos.html", lectura=lectura, volver_cuenta=lectura["inicio"], volver_cuenta_texto=textos.VOLVER,
                               sus=fila, decretos=filas, token=None, textos=textos, volver=textos.VOLVER_AL_EXPEDIENTE,
                               terminos=terminos, **cabecera)

    @app.get("/m/<token>/ver/<int:suscripcion_id>/<path:numero>")
    def compartido_resolucion(token, suscripcion_id, numero):
        """El texto de una resolución, traído en vivo y sin guardarlo (R2)."""
        return _resolucion_compartida(token, suscripcion_id, numero)

    @app.post("/m/<token>/explicar/<int:suscripcion_id>/<path:numero>")
    def compartido_explicar_resolucion(token, suscripcion_id, numero):
        """Lo mismo, con la explicación en llano (R3). No cambia nada de la cuenta."""
        if not llano_activo:
            abort(404)
        return _resolucion_compartida(token, suscripcion_id, numero, explicar=True)

    def _resolucion_compartida(token, suscripcion_id, numero, explicar=False):
        with _conectar() as conn:
            fila, lectura = _lectura(token, _expediente_compartido(conn, token, suscripcion_id))
            if explicar:
                metricas.contar(conn, _ahora().date(), metricas.explicacion_pedida("decreto"))
        return _pagina_decreto(None, fila, numero, pedir_llano=explicar, lectura=lectura)

    @app.get("/m/<token>/ver-edictos/<int:nombre_id>")
    def compartido_edictos(token, nombre_id):
        """Los edictos encontrados para un nombre, para quien recibió el enlace de compartir. Solo lectura."""
        return _edictos_compartidos(token, nombre_id)

    @app.post("/m/<token>/explicar-edicto/<int:nombre_id>/<int:edicto>")
    def compartido_explicar_edicto(token, nombre_id, edicto):
        """Lo mismo, con la explicación en llano de uno de esos edictos (R3). El texto vive lo que dura la respuesta (R2, R8)."""
        if not llano_activo:
            abort(404)
        return _edictos_compartidos(token, nombre_id, explicar=edicto)

    def _edictos_compartidos(token, nombre_id, explicar=None):
        if not _puerta_nombre():
            abort(404)
        with _conectar() as conn:
            usuario = _compartido(conn, token)
            entero = bot_repo.nombre_vigilado(conn, usuario, nombre_id)
            estado = bot_repo.estado_vigilado(conn, usuario, nombre_id)
            fila = repo.edicto_token(conn, estado["token"]) if entero and estado and estado.get("token") else None
            if fila is None:
                abort(404)
            detalles = _leer_aviso(conn, fila, _ahora(), diferible=False)[0]
            sacadas = repo.marcas_del_aviso(conn, fila["aviso_id"])[1]
            detalles = [d for d in detalles if d.grupo.ancla not in (sacadas or ())]
            juzgados_de = [juzgados.ficha(conn, _ahora().date(), sede=edictos.juzgado_del_texto(d.grupo.ficha.texto)) for d in detalles]
            if explicar is not None:
                metricas.contar(conn, _ahora().date(), metricas.explicacion_pedida("edicto"))
        en_llano = None
        if explicar is not None:
            texto = next((d.grupo.ficha.texto for d in detalles if d.grupo.edicto == explicar and d.grupo.ficha.texto), None)
            if texto is None:
                abort(404)
            en_llano = _explicar(types.SimpleNamespace(texto=texto), edicto=True)
        return render_template("compartido_edictos.html", textos=textos, base=f"/m/{token}", juzgados_de=juzgados_de,
                               nombre=f"{entero['nombres'].strip()} {entero['apellidos'].strip()}", detalles=detalles,
                               explicado=explicar, en_llano=en_llano, llano_ia=llano_ia,
                               explicar_en=f"/m/{token}/explicar-edicto/{nombre_id}")

    @app.post("/m/<token>/compartir")
    def cuenta_compartir(token):
        """Prende el enlace para compartir de esta cuenta."""
        def accion(conn, usuario_id, expedientes):
            repo.crear_compartir(conn, usuario_id, secrets.token_urlsafe(32))
            return textos.COMPARTIR_HECHO, None, None, None
        return _pagina_cuenta(token, accion, solapa="configuracion")

    @app.post("/m/<token>/compartir/dejar")
    def cuenta_dejar_de_compartir(token):
        def accion(conn, usuario_id, expedientes):
            repo.dejar_de_compartir(conn, usuario_id)
            return textos.COMPARTIR_DEJADO, None, None, None
        return _pagina_cuenta(token, accion, solapa="configuracion")

    def _agregar(token, nombre, error=None, codigo=200):
        """El formulario de «Seguir otro expediente» o «Buscar otro nombre», con lo que se escribió si hubo un error."""
        return render_template("cuenta_agregar.html", textos=textos, cuenta=token, es_edicto=nombre, error=error,
                               **{c: (request.form.get(c) or "").strip() for c in ("iue", "apellidos", "nombres")}), codigo

    def _cuenta_para_agregar(conn, token):
        """(fila de la cuenta, None), o (None, la respuesta) si el enlace no sirve."""
        fila = repo.cuenta_token(conn, token)
        if fila is None:
            return None, _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
        if _vencido(fila):
            return None, _cuenta_vencida(conn, fila, token)
        return fila, None

    @app.route("/m/<token>/agregar", methods=["GET", "POST"])
    def cuenta_agregar(token):
        """«Seguir otro expediente» desde la cuenta. El número se consulta al Poder Judicial antes de guardarlo, con el tope
        por cuenta y el global; si no contesta no se guarda, porque nadie lo vio todavía."""
        _limitar(token)
        with _conectar() as conn:
            fila, error = _cuenta_para_agregar(conn, token)
            if error:
                return error
            if request.method == "GET":
                return _agregar(token, False)
            encontradas = comandos.iues_en((request.form.get("iue") or "").strip())
            if len(encontradas) != 1:
                return _agregar(token, False, textos.BOT_IUE_AMBIGUA if encontradas else textos.ALTA_IUE_MAL_FORMADA, 400)
            iue, usuario_id = encontradas[0], fila["usuario_id"]
            seguidas = {s["iue"] for s in bot_repo.suscripciones(conn, usuario_id)}
            if iue in seguidas:
                return redirect(f"/m/{token}?listo=ya-expediente", code=303)
            maximo = textos.CUENTA_MAXIMO.format(n=politicas.TOPE_EXPEDIENTES)
            if len(seguidas) >= politicas.TOPE_EXPEDIENTES:
                return _agregar(token, False, maximo, 409)
            datos = alta.consultar_o_nada(conn, sesion, iue, usuario_id)
            if not datos:
                return _agregar(token, False, textos.BOT_PJ_SIN_RESPUESTA, 503)
            if bot_sesion.estado_reserva(datos.get("estado")):
                return _agregar(token, False, textos.BOT_RESERVA, 409)
            if not bot_sesion.estado_ok(datos.get("estado")):
                return _agregar(token, False, textos.ALTA_NO_ENCONTRADO_AVISO.format(iue=iue), 404)
            if not request.form.get("confirmado"):
                partes, tipo = textos.caratula_y_tipo(bot_sesion._caratula(datos.get("caratula")))
                return render_template("cuenta_confirmar.html", textos=textos, cuenta=token, iue=datos.get("iue") or iue,
                                       caratula=partes, tipo_juicio=tipo, juzgado=juzgados.nombre_legible(datos.get("sede")),
                                       ultimo=fechas.corta(datos.get("ultimo_mov_at")))
            try:
                nueva = bot_repo.alta(conn, usuario_id, iue, datos.get("iue") or iue, datos.get("sede"),
                                      textos.CUENTA_SEGUIR_OTRO, datos.get("ultimo_mov_at"), datos.get("movimientos"))
            except psycopg.errors.CheckViolation:
                return _agregar(token, False, maximo, 409)  # El trigger del tope es la autoridad
        return redirect(f"/m/{token}?listo=" + ("expediente" if nueva is not None else "ya-expediente"), code=303)

    @app.route("/m/<token>/edictos/agregar", methods=["GET", "POST"])
    def cuenta_agregar_nombre(token):
        """«Buscar otro nombre» desde la cuenta: se guarda, se busca en el momento y el resultado está en «Tus edictos»."""
        if not _puerta_nombre():
            abort(404)
        _limitar(token)
        with _conectar() as conn:
            fila, error = _cuenta_para_agregar(conn, token)
            if error:
                return error
            if request.method == "GET":
                return _agregar(token, True)
            apellidos, nombres = (" ".join((request.form.get(c) or "").split())[:120] for c in ("apellidos", "nombres"))
            motivo, _ = edictos.validar(apellidos, nombres)
            if motivo:
                return _agregar(token, True, textos.EDICTOS_APELLIDO_INCOMPLETO if motivo == edictos.APELLIDO_INCOMPLETO else textos.EDICTOS_WEB_SIN_NOMBRE, 400)
            usuario_id = fila["usuario_id"]
            if bot_repo.cuantos_nombres_vigilados(conn, usuario_id) >= politicas.MAX_NOMBRES_VIGILADOS:
                return _agregar(token, True, textos.EDICTOS_TOPE_NOMBRES.format(
                    n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS)), 409)
            quedan = bot_sesion._cupo_edictos(conn, bot_repo, usuario_id)[0]
            listo = "nombre" if quedan else "nuevas"
            try:
                if quedan:
                    seg_id = alta.buscar_para_la_cuenta(conn, lambda: bot_repo.activar_edictos(
                        conn, usuario_id, apellidos, nombres, True))
                    listo = alta.recibo_de_la_busqueda(conn, usuario_id, seg_id, listo)
                else:
                    bot_repo.activar_edictos(conn, usuario_id, apellidos, nombres, False)
            except bot_repo.YaVigilado:
                listo = "ya-nombre"
            except bot_repo.TopeDeCambios:
                return _agregar(token, True, bot_sesion.tope_de_cambios(conn, bot_repo, usuario_id), 409)
        return redirect(f"/m/{token}/edictos?listo={listo}", code=303)

    @app.post("/m/<token>/edicto/avisar")
    def cuenta_edicto_avisar(token):
        """«Avisame si sale otro»: la búsqueda de una sola vez pasa a ser de todos los días."""
        def accion(conn, usuario_id, expedientes):
            v = _vigilado_pedido(conn, usuario_id)
            if v is None:
                return None, None, None, None
            bot_repo.seguir_ademas_de_buscar(conn, v["id"])
            return textos.CUENTA_LISTO["nombre"], None, None, None
        return _pagina_cuenta(token, accion, solapa="edictos")

    def _cuenta_vencida(conn, fila, token):
        """El enlace de cuenta vencido. Con algún expediente activo ofrece «Mandame un enlace nuevo»; sin ninguno no
        hay a quién mandarle, y queda el texto solo. No muestra nada de la cuenta: ni alias, ni número, ni dirección."""
        if not repo.expedientes_de_la_cuenta(conn, fila["usuario_id"]):
            return _mensaje(textos.CUENTA_VENCIDA_TITULO,
                            textos.CUENTA_VENCIDA + "\n\n" + textos.CUENTA_VENCIDA_TELEGRAM, 410)
        return render_template(
            "confirmar.html", titulo=textos.CUENTA_VENCIDA_TITULO, vencido=True,
            cuerpo="\n\n".join((textos.CUENTA_VENCIDA, textos.CUENTA_VENCIDA_NUEVO, textos.CUENTA_VENCIDA_TELEGRAM)),
            boton=textos.LINK_VENCIDO_BOTON, accion=f"/m/{token}/nuevo"), 410

    @app.post("/m/<token>/nuevo")
    def cuenta_enlace_nuevo(token):
        """«Mandame un enlace nuevo» desde el enlace de cuenta vencido.

        Reusa el camino de `/v/<token>/renovar`, con sus topes: por IP, el global por hora y el de tres por día por
        suscripción. La cuenta sale del token y el correo va solo a los destinos verificados de esa cuenta, nunca a una
        dirección que venga del formulario. Se toma su primera suscripción activa: el correo de renovación lleva al pie
        «Tus expedientes» con un enlace de cuenta nuevo. Un token que no existe responde lo mismo que el GET; uno
        vigente vuelve a la cuenta sin mandar nada."""
        _limitar(token)
        if not por_ip_renovacion.permite(request.remote_addr or "?"):
            abort(429)
        with _conectar() as conn:
            fila = repo.cuenta_token(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if not _vencido(fila):
                return redirect(f"/m/{token}", code=303)
            expedientes = repo.expedientes_de_la_cuenta(conn, fila["usuario_id"])
            if not expedientes:
                return _cuenta_vencida(conn, fila, token)
            return _mandar_renovacion(conn, expedientes[0]["suscripcion_id"], _ahora().astimezone(politicas.TZ).date(),
                                      textos.CUENTA_NUEVO_TOPE_TITULO)

    def _expediente_pedido(expedientes):
        """El expediente del formulario, solo si es de esta cuenta; si no, None."""
        sid = request.form.get("expediente", type=int)
        return next((e for e in expedientes if e["suscripcion_id"] == sid), None)

    def _vigilado_pedido(conn, usuario_id):
        """El nombre buscado del formulario, solo si es de esta cuenta; si no, None."""
        sid = request.form.get("edicto", type=int)
        return next((v for v in bot_repo.nombres_vigilados(conn, usuario_id) if v["id"] == sid), None)

    @app.post("/m/<token>/nivel")
    def cuenta_nivel(token):
        """Menos o más avisos de un expediente: lo que en Telegram son /menos y /mas, con el mismo `cambiar_nivel` y el
        mismo recibo. Se puede deshacer con el otro botón, así que no pide confirmación."""
        def accion(conn, usuario_id, expedientes):
            e = _expediente_pedido(expedientes)
            nivel = request.form.get("nivel")
            if e is None or nivel not in (reglas.MAS, reglas.MENOS):
                return None, None, None, None
            bot_repo.cambiar_nivel(conn, e["suscripcion_id"], nivel)
            if nivel == reglas.MAS:
                return textos.CUENTA_NIVEL_MAS.format(alias=e["alias"]), None, None, None
            return textos.CUENTA_NIVEL_MENOS.format(alias=e["alias"], avisa=reglas.lo_que_avisa(reglas.MENOS)), None, None, None
        return _pagina_cuenta(token, accion)

    def _medios_para_entrar():
        """Por dónde entrar: con el bot anunciado se elige Telegram o correo; sin él, solo el correo. El `start` no es de la lista de
        puertas, así que el bot contesta como a un `/start` y muestra lo que la persona sigue."""
        return {"modo": "ambos" if politicas.BOT_PUBLICO else "correo", "bot_url": textos.bot_telegram_url("cuenta")}

    @app.get("/mis-expedientes")
    def mis_expedientes():
        """Cómo llegar por primera vez al enlace de «Tus expedientes»: se pide con el correo y llega por correo."""
        return render_template("mis_expedientes.html", textos=textos, error=None, email="", medios=_medios_para_entrar())

    @app.post("/mis-expedientes")
    def mis_expedientes_pedir():
        """Manda el enlace de la cuenta al correo escrito, si sigue algún expediente. Responde lo MISMO exista o no: la
        página no confirma de quién es un correo. Reusa el envío del enlace nuevo, con sus topes."""
        if not por_ip_renovacion.permite(request.remote_addr or "?"):
            abort(429)
        email = (request.form.get("email") or "").strip().lower()
        if not alta.RE_EMAIL.match(email) or len(email) > 254:
            return render_template("mis_expedientes.html", textos=textos, error=textos.MIS_EXPEDIENTES_ERROR,
                                   email=email, medios=_medios_para_entrar()), 400
        # Manda un correo a la dirección escrita: pasa por la misma prueba de trabajo que el alta.
        sin_prueba = alta.motivo_de_la_prueba(_conectar, request.form, _ahora())
        if sin_prueba:
            return render_template("mis_expedientes.html", textos=textos, error=sin_prueba, email=email,
                                   medios=_medios_para_entrar()), 400
        with _conectar() as conn:
            usuario = repo.usuario_de_email(conn, email)
            if usuario:
                _mandar_entrada(conn, usuario, email)
        # nada de «Volver a enviar correo» (repetía un correo mal escrito): lo que se ofrece es volver a pedir el acceso.
        return _mensaje(textos.ENTRAR_ENVIADO_TITULO, textos.ENTRAR_ENVIADO, primera_vez=True)

    def _mandar_entrada(conn, usuario_id, email):
        """El enlace para entrar a la cuenta (el tablero, no un expediente), para quien sigue expedientes o busca nombres. No dice
        nada a quien lo pidió: la pantalla es la misma haya o no cuenta."""
        if (repo.destino_de_correo(conn, usuario_id) is None
                or not por_cuenta_entrada.permite(usuario_id)
                or not topes.permitir_mail(conn, topes.MAILS_RENOVACION, politicas.MAX_MAILS_RENOVACION_HORA,
                                           metricas.TOPE_MAILS_RENOVACION)):
            return False
        token = bot_repo.token_de_cuenta_nuevo(conn, usuario_id)
        enlace = f"{_base()}/m/{token}"
        try:
            enviado = transporte.enviar(mod_transporte.armar_mensaje_simple(
                app.config["REMITENTE"], email, textos.ASUNTO_ENTRAR, textos.CUERPO_ENTRAR.format(link=enlace)))
        except Exception as e:
            errores.loguear(log, "no se pudo mandar el enlace para entrar", e)
            return False
        salio = bool(getattr(enviado, "ok", True))
        if salio:
            bot_repo.anular_otros_enlaces(conn, token)
        return salio

    @app.post("/m/<token>/baja")
    def cuenta_baja(token):
        """«Dejar de seguir»: lo que en Telegram es /baja, con el mismo `baja`. Pide confirmar en la misma tarjeta."""
        def accion(conn, usuario_id, expedientes):
            e = _expediente_pedido(expedientes)
            if e is None:
                return None, None, None, None
            bot_repo.baja(conn, e["suscripcion_id"])
            return textos.CUENTA_BAJA_HECHA.format(alias=e["alias"]), None, None, None
        return _pagina_cuenta(token, accion)

    @app.post("/m/<token>/volver")
    def cuenta_volver(token):
        """«Volver a seguir» un expediente que se dio de baja. Solo uno de esta cuenta; con el tope de siempre."""
        def accion(conn, usuario_id, expedientes):
            sid = request.form.get("expediente", type=int)
            if sid is None or len(expedientes) >= politicas.TOPE_EXPEDIENTES:
                return (textos.CUENTA_MAXIMO.format(n=politicas.TOPE_EXPEDIENTES) if sid is not None else None), None, None, None
            alias = repo.volver_a_seguir(conn, usuario_id, sid)
            return (textos.CUENTA_VOLVER_HECHO.format(alias=alias) if alias else None), None, None, None
        return _pagina_cuenta(token, accion)

    @app.post("/m/<token>/edicto/baja")
    def cuenta_edicto_baja(token):
        """«Dejar de buscar» un nombre desde la cuenta: el mismo `apagar_edictos` de la página de edictos. El id sale del
        formulario y se valida contra los nombres de esta cuenta (R8)."""
        def accion(conn, usuario_id, expedientes):
            v = _vigilado_pedido(conn, usuario_id)
            if v is None:
                return None, None, None, None
            bot_repo.apagar_edictos(conn, usuario_id, v["id"])
            return textos.CUENTA_EDICTO_BAJA_HECHA, None, None, None
        return _pagina_cuenta(token, accion, solapa="edictos")

    @app.post("/m/<token>/edicto/alias")
    def cuenta_edicto_alias(token):
        """El alias con el que la persona llama a un nombre buscado. No cambia qué se busca."""
        def accion(conn, usuario_id, expedientes):
            v = _vigilado_pedido(conn, usuario_id)
            if v is None:
                return None, None, None, None
            alias, error = bot_sesion.alias_valido(conn, bot_repo, usuario_id, request.form.get("alias") or "",
                                                   excluir=v["id"])
            if error:
                return error, None, None, None
            if alias and alias != v["alias"]:
                bot_repo.cambiar_alias_vigilado(conn, usuario_id, v["id"], alias)
                return textos.CUENTA_ALIAS_HECHO.format(alias=alias), None, None, None
            return None, None, None, None
        return _pagina_cuenta(token, accion, solapa="edictos")

    @app.post("/m/<token>/borrar")
    def cuenta_borrar(token):
        """«Borrar todo» desde la cuenta. NO BORRA: manda el correo que lo confirma, con el mismo pedido y los mismos topes
        que el enlace de baja de un aviso (`/b/<token>/borrar`); el que ejecuta es `/borrar/<token>`."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.cuenta_token(conn, token)
            if fila is None or _vencido(fila):
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            expedientes = repo.expedientes_de_la_cuenta(conn, fila["usuario_id"])
            destino = repo.destino_de_correo(conn, fila["usuario_id"])
            # Sin expedientes no hay correo de confirmación (cuelga de una suscripción): con solo nombres buscados
            # se confirma en la propia página.
            if (not expedientes and request.form.get("confirmar") == "si"
                    and bot_repo.nombres_vigilados(conn, fila["usuario_id"])):
                bot_repo.borrar_todo(conn, fila["usuario_id"])
                return _mensaje(textos.BORRAR_HECHO_TITULO, textos.BORRAR_HECHO)
            if not expedientes or destino is None:
                return _mensaje(textos.BORRAR_SIN_CORREO_TITULO, textos.BORRAR_SIN_CORREO, inicio_cuenta=f"/m/{token}")
            hoy = _ahora().astimezone(politicas.TZ).date()
            if repo.pedidos_de_borrar(conn, fila["usuario_id"], hoy) >= politicas.MAX_PEDIDOS_BORRAR_DIA:
                return _mensaje(textos.BORRAR_TOPE_TITULO, textos.BORRAR_TOPE, 429, inicio_cuenta=f"/m/{token}")
            envio_id = repo.encolar_borrar(conn, expedientes[0]["suscripcion_id"], destino, hoy)
            metricas.contar(conn, hoy, metricas.BORRAR_PEDIDOS)
            _despachar_en_el_acto(conn, [envio_id])
        return _mensaje(textos.BORRAR_PEDIDO_TITULO, textos.BORRAR_PEDIDO, inicio_cuenta=f"/m/{token}")

    @app.post("/m/<token>/alias")
    def cuenta_alias(token):
        """El nombre de un expediente: lo que en Telegram es /alias, con las mismas reglas (`sesion.alias_de_expediente`)."""
        def accion(conn, usuario_id, expedientes):
            e = _expediente_pedido(expedientes)
            if e is None:
                return None, None, None, None
            alias, error = bot_sesion.alias_de_expediente(conn, bot_repo, usuario_id, request.form.get("alias"),
                                                          excluir=e["suscripcion_id"])
            if error:
                return None, error, alias, e["suscripcion_id"]
            if alias is None or alias == e["alias"]:
                return None, None, None, None
            bot_repo.poner_alias(conn, e["suscripcion_id"], alias)
            return textos.CUENTA_ALIAS_HECHO.format(alias=alias), None, None, None
        return _pagina_cuenta(token, accion)

    @app.get("/v/<token>")
    def vista(token):
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        with _conectar() as conn:
            repo.marcar_usado(conn, token)
        return _vista_aviso(token, fila, request.args.get("desde", 0, type=int))

    def _vista_aviso(token, fila, desde, explicar=None):
        """La página de `/v/<token>`, con lo que abrió la persona: el aviso o, sin envío atado, lo último."""
        with _conectar() as conn:
            # El enlace del correo de desaparición está atado a ese envío, que no trae movimientos: lo que promete es «lo
            # último que registramos», o sea todo lo guardado, como la página sin aviso.
            desaparecido = reglas.dejo_de_aparecer(fila.get("estado"))
            movs = repo.movimientos_para_ver(conn, fila["expediente_id"]) if desaparecido else _lote_o_ultimo(conn, fila)

        if fila.get("lote") is None or desaparecido:
            # Sin envío atado no estamos mostrando el lote de ningún aviso,
            # estamos mostrando lo último. Decir "esto es lo que decía el
            # aviso que abriste" sería falso, y no hay a dónde enlazar.
            return _render_detalle(fila, movs, None, None, desde=desde, explicar=explicar)

        # La página del aviso: la cabecera dice qué es, y la salida nuestra va al
        # pie, que es el único botón lleno.
        # «Ver el expediente completo» solo si hay algo más que lo que ya se ve: si el aviso trae todo lo registrado, el botón
        # llevaba a una página igual y quien lo tocaba creía que no había pasado nada.
        with _conectar() as conn:
            hay_mas = len(repo.movimientos_para_ver(conn, fila["expediente_id"])) > len(movs)
        return _render_detalle(fila, movs, None, f"/v/{token}/actual" if hay_mas else None, desde=desde,
                               lote=movs, explicar=explicar)

    # Buscar un nombre desde la cuenta va detrás de las mismas dos puertas que el alta web de edictos.
    def _puerta_nombre():
        return politicas.ALTA_WEB_ACTIVA and politicas.EDICTOS_ACTIVO

    @app.get("/v/<token>/actual")
    def vista_actual(token):
        """Lo último que registramos. Va por separado y dice qué es: el aviso
        y el estado actual son dos cosas, y ninguna se hace pasar por la otra.
        """
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        return _vista_todo(token, fila, request.args.get("desde", 0, type=int))

    def _vista_todo(token, fila, desde, explicar=None):
        """La página de `/v/<token>/actual`: todo lo registrado."""
        with _conectar() as conn:
            movs = repo.movimientos_para_ver(conn, fila["expediente_id"])
        # Si el token no tiene lote propio, volver al aviso no lleva a ningún
        # lado distinto: no se ofrece el enlace.
        volver = None if fila.get("lote") is None else {
            "href": f"/v/{token}", "texto": textos.VOLVER_AL_AVISO}
        return _render_detalle(fila, movs, volver, None, desde=desde, todo=True, explicar=explicar)

    @app.get("/v/<token>/decretos")
    def decretos(token):
        """Todas las resoluciones, sin texto: la base guarda solo el número (R2) y traerlos todos parecería una extracción masiva."""
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        with _conectar() as conn:
            # TODAS, sin límite: es adonde manda el «Para ver todos» del bot
            # cuando recorta, y la nota de la página dice «todas».
            filas = bot_repo.decretos(conn, fila["expediente_id"])
            cabecera, terminos = _cabecera(conn, fila)
            volver_cuenta = _volver_a_mi_cuenta(conn, fila)
        # El link dice a dónde va: con un token sin envío atado (el que
        # crean DECRETOS y ULTIMOS desde el bot) el destino muestra el estado
        # actual, no un aviso.
        volver = (textos.VOLVER_AL_AVISO if fila.get("lote") is not None
                  else textos.VOLVER_AL_EXPEDIENTE)
        return render_template("decretos.html", volver_cuenta=volver_cuenta, sus=fila, decretos=filas,
                               token=token, textos=textos, volver=volver,
                               terminos=terminos, **cabecera)

    def _cabecera(conn, fila):
        """Lo que la cabecera y el pie de la página del expediente necesitan, para las de resoluciones: son la misma."""
        cuando = fila.get("ultimo_chequeo_at")
        from datetime import timedelta
        atrasado = bool(cuando) and _ahora() - cuando > timedelta(hours=politicas.HORAS_SIN_CONSULTAR_PARA_AVISAR)
        caratula, terminos = glosario.resaltar_caratula(_caratula(fila))
        datos = {"caratula": caratula,
                 "juzgado": juzgados.ficha(conn, _ahora().date(), sede=fila.get("sede")),
                 "edictos_exp": repo.edictos_del_expediente(conn, fila["suscripcion_id"]),
                 "atrasado": textos.sin_consultar_desde(cuando, bool(fila.get("activa"))) if atrasado else "",
                 "consultado": textos.consultado_al_pie(cuando),
                 "mirar_pj": bool(cuando)}
        return datos, terminos

    @app.get("/v/<token>/decreto/<path:numero>")
    def un_decreto(token, numero):
        """El texto de UNA resolución, traído en vivo.

        El número viene de la URL y no es confiable. Sin el chequeo de
        pertenencia, este endpoint es un proxy para pedirle al PJ cualquier
        decreto de cualquier expediente, y el token dejaría de acotar a qué da
        acceso: valdría para leer resoluciones de expedientes ajenos.
        """
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        return _pagina_decreto(token, fila, numero)

    def _explicar(res, edicto=False):
        """El resumen en llano de una resolución recién traída, y la cuenta de cómo terminó."""
        en_llano = llano_ia.explicar(res.texto, llano_cliente, edicto=edicto)
        if en_llano.estado == llano_ia.OK:
            en_llano = dataclasses.replace(en_llano, texto=ur.con_pesos(en_llano.texto, _ahora().date(), valor_ur or ur.valor_del_mes))
        # Cuántos pedidos y cómo terminó cada uno, por día; el estado es de una lista cerrada y nunca lleva
        # texto de la resolución ni del resumen (R2).
        with _conectar() as conn:
            estado = metricas.LLANO_PARCIAL if en_llano.sin_explicar else en_llano.estado
            metricas.contar(conn, _ahora().date(), metricas.llano_ia_resultado(estado))
            if en_llano.sin_explicar:
                metricas.contar(conn, _ahora().date(), metricas.LLANO_PUNTOS_SIN_EXPLICAR, en_llano.sin_explicar)
            # Para el vigía: la API contestó (hay tokens) o rechazó por la cuenta. Solo la hora.
            marca = int(_ahora().timestamp())
            if en_llano.entrada or en_llano.salida:
                metricas.maximo(conn, _ahora().date(), metricas.LLANO_API_ULTIMO_OK, marca)
            if en_llano.estado == llano_ia.FALLO and en_llano.cuenta:
                metricas.maximo(conn, _ahora().date(), metricas.llano_api_falla(en_llano.cuenta), marca)
        return en_llano

    def _pagina_decreto(token, fila, numero, pedir_llano=False, lectura=None):
        """La página de una resolución. Con `pedir_llano` (el botón) le suma el bloque «En llano» arriba del
        texto; el resumen se genera acá, vive lo que dura la respuesta y no se guarda (R2, condición 4 de R3)."""
        with _conectar() as conn:
            # La pertenencia va primero: con un número que no es de este expediente no se lee nada más, ni de la base
            # ni del Poder Judicial.
            if not bot_repo.tiene_decreto(conn, fila["expediente_id"], numero):
                log.warning("decreto %s pedido con un token de otro expediente",
                            numero)
                return _mensaje(textos.LINK_INVALIDO_TITULO,
                                textos.LINK_INVALIDO, 404)
            # La fecha sale de la lista de decretos del expediente: un
            # número de decreto solo no ubica a nadie en el tiempo.
            fecha = next((d["fecha"] for d in
                          bot_repo.decretos(conn, fila["expediente_id"])
                          if d["decreto"] == numero), None)
            cabecera, de_caratula = _cabecera(conn, fila)
            volver_cuenta = lectura["inicio"] if lectura else _volver_a_mi_cuenta(conn, fila)
        res = mod_decreto.traer(sesion, fila["iue"], numero)
        html, terminos = ("", [])
        if res.estado == mod_decreto.OK:
            html, terminos = glosario.resaltar(res.texto)
            _contar_lenguaje(res.texto)
        with _conectar() as conn:
            metricas.contar(conn, _ahora().date(), metricas.PEDIDOS_PJ)
            if res.estado == mod_decreto.OK:
                metricas.glosario_cobertura(conn, _ahora().date(), [len(terminos)])
        audiencia = None if lectura else _audiencia_del_decreto(res, fila, fecha, numero)
        en_llano = _explicar(res) if pedir_llano and res.estado == mod_decreto.OK else None
        # Con la llave prendida la caja de frases no sale: lo decide la plantilla, igual que en `_dias.html`.
        return render_template("un_decreto.html", lectura=lectura, volver_cuenta_texto=textos.VOLVER if lectura else None, volver_cuenta=volver_cuenta, sus=fila, numero=numero, audiencia=audiencia,
                               llano=_llano(res),
                               en_llano=en_llano, llano_ia=llano_ia, llano_activo=llano_activo,
                               pedido=pedir_llano and llano_activo,
                               fecha=fecha, res=res, html=html,
                               terminos=de_caratula + terminos,
                               token=token, decreto=mod_decreto, textos=textos, **cabecera)

    def _ficha_para_ics(conn, sede):
        """La ficha del juzgado para el `.ics`, o None. Nunca frena el archivo: sin ficha sale con el nombre de la sede."""
        if not sede:
            return None
        try:
            with conn.transaction():
                return juzgados.ficha(conn, _ahora().date(), sede=sede)
        except Exception as e:
            log.warning("ics sin la ficha del juzgado (%s)", type(e).__name__)
            return None

    @app.get("/v/<token>/audiencia/<uid>.ics")
    def audiencia_ics(token, uid):
        """El `.ics` de una audiencia del expediente de este enlace: el UID es el aleatorio; el número, el juzgado y su
        dirección van adentro, y la carátula no. Sin la ficha del juzgado, sale con el alias, como antes."""
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        with _conectar() as conn:
            f = next((a for a in audiencias_db.de_la_suscripcion(conn, fila["suscripcion_id"], _ahora().date())
                      if a["uid"] == uid), None)
            if f is None:
                abort(404)
            ficha = _ficha_para_ics(conn, fila.get("sede"))
            # La base no guarda el número de la resolución (R2, `audiencias_db.guardar`): sale de la lista de resoluciones
            # del expediente por la fecha; con ninguna o con dos ese día, el enlace es a la lista.
            del_dia = [d["decreto"] for d in bot_repo.decretos(conn, fila["expediente_id"]) if d["fecha"] == f["decreto_fecha"]]
        enlace = _enlace_resolucion(token, del_dia[0] if len(del_dia) == 1 else None)
        if f.get("de_edicto"):
            enlace = enlace.removesuffix("/decretos").split("/decreto/")[0]
        return Response(audiencias_db.ics(f, fila["alias"], iue=fila.get("iue"),
                                          juzgado=juzgados.nombre_legible(ficha["nombre"]) if ficha else
                                          (juzgados.nombre_legible(fila["sede"]) if fila.get("sede") else None),
                                          direccion=ficha.get("direccion") if ficha else None, enlace=enlace),
                        mimetype="text/calendar",
                        headers={"Content-Disposition": "attachment; filename=audiencia.ics"})

    @app.post("/v/<token>/audiencia/<uid>/recordar")
    def audiencia_recordar(token, uid):
        """Los recordatorios que la persona pide o saca (semana, día y hora antes, combinables).

        Con `solo` (`audiencia.js`, al tocar una casilla) se guarda o se saca ese aviso y nada más, y contesta JSON. Sin
        `solo` (sin JavaScript) se guardan los marcados y se sacan los que venían con la casilla puesta (`estaba`) y se desmarcaron."""
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        cuando = [c for c in request.form.getlist("antes") if c in audiencias_db.ANTES]
        solo = request.form.get("solo")
        solo = solo if solo in audiencias_db.ANTES else None
        if solo:
            cuando = [c for c in cuando if c == solo]
            sacar = [] if cuando else [solo]
        else:
            sacar = [c for c in request.form.getlist("estaba") if c in audiencias_db.ANTES and c not in cuando]
        with _conectar() as conn:
            f = next((a for a in audiencias_db.de_la_suscripcion(conn, fila["suscripcion_id"], _ahora().date())
                      if a["uid"] == uid), None)
            if f is None:
                abort(404)
            if f["hora"] is None:
                abort(400)  # Sin hora no hay recordatorio: la plantilla no lo ofrece y un POST directo tampoco lo crea
            ahora = _ahora()
            tarde = [c for c in cuando if not audiencias_db.a_tiempo(f["fecha"], f["hora"], c, ahora)]
            if sacar:
                audiencias_db.quitar(conn, f["id"], fila["suscripcion_id"], sacar)
            n = audiencias_db.recordar(conn, f["id"], fila["suscripcion_id"], cuando, ahora)
            # Lo que quedó es lo que la base tiene pendiente, no lo que se marcó: incluye los que ya estaban pedidos.
            pedidos = audiencias_db.avisos_pedidos(conn, f["id"], fila["suscripcion_id"]) if n else []
        if solo:
            if sacar or n:
                # La línea de arriba de la caja, con lo que quedó en la base.
                with _conectar() as conn:
                    quedan = audiencias_db.avisos_pedidos(conn, f["id"], fila["suscripcion_id"])
                resumen = textos.audiencia_avisos_puestos(quedan) if quedan else ""
                return jsonify(ok=True, resumen=resumen, texto=textos.audiencia_aviso_cambiado(solo, puesto=not sacar))
            return jsonify(ok=False, texto=textos.audiencia_aviso_tarde(solo))
        if request.headers.get("X-En-El-Lugar") == "1":
            # El primer pedido con `audiencia.js`: se contesta en la caja, sin pasar por la pantalla de «Listo».
            if n:
                quedaron = pedidos or [c for c in cuando if c not in tarde]
                # La misma línea que se ve al volver a entrar; si alguno no llega a tiempo, se suma.
                linea = textos.audiencia_avisos_puestos(quedaron)
                if tarde:
                    linea += " " + " ".join(textos.audiencia_aviso_tarde(c) for c in tarde)
                return jsonify(ok=True, pedidos=quedaron, texto=linea,
                               cambiar=textos.AUDIENCIA_AVISOS_CAMBIAR, elegir=textos.AUDIENCIA_AVISOS_ELEGIR)
            return jsonify(ok=False, texto=textos.AUDIENCIA_RECORDATORIOS_VENCIDOS if cuando
                           else textos.AUDIENCIA_RECORDATORIOS_NINGUNO)
        if sacar:
            lineas = [textos.audiencia_aviso_cambiado(c, puesto=False) for c in sacar]
            if n:
                lineas.append(textos.audiencia_avisos_listos(pedidos, tarde))
            return _mensaje(textos.AUDIENCIA_RECORDATORIOS_LISTOS_TITULO, "\n\n".join(lineas), 200, token=token,
                            volver_texto=textos.VOLVER)
        if n:
            # «Listo», cuáles quedaron y cuál no llega a tiempo; nada más.
            return _mensaje(textos.AUDIENCIA_RECORDATORIOS_LISTOS_TITULO,
                            textos.audiencia_avisos_listos(pedidos or [c for c in cuando if c not in tarde], tarde),
                            200, token=token, volver_texto=textos.VOLVER)
        return _mensaje(textos.AUDIENCIA_RECORDATORIOS_ERROR_TITULO,
                        textos.AUDIENCIA_RECORDATORIOS_VENCIDOS if cuando else textos.AUDIENCIA_RECORDATORIOS_NINGUNO,
                        400, token=token, volver_texto=textos.VOLVER)

    @app.post("/v/<token>/renovar")
    def renovar(token):
        _limitar(token)
        # Un envío que dispara una página pública es vector de abuso: con un
        # link vencido ajeno se puede bombardear una casilla que no es tuya.
        if not por_ip_renovacion.permite(request.remote_addr or "?"):
            abort(429)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "vista")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            # Un enlace que no vino de un aviso (la cuenta, Telegram, el alta, el recordatorio) no tiene lote: se encola con
            # la fecha de hoy, y el sender no ata el enlace nuevo a ningún aviso (`hubo_aviso_del_lote`), así que abre lo
            # mismo que abría el vencido.
            lote = fila["lote"] if fila["lote"] is not None else _ahora().astimezone(politicas.TZ).date()
            return _mandar_renovacion(conn, fila["suscripcion_id"], lote, textos.RENOVACION_TOPE_TITULO)

    def _mandar_renovacion(conn, suscripcion_id, lote, titulo_tope):
        """Encola y despacha el enlace nuevo de una suscripción, a los destinos verificados de SU cuenta. Lo usan el enlace
        de expediente vencido y el de cuenta vencido, con los mismos topes: el de la IP lo mira quien llama, antes de
        abrir nada; acá van el global por hora y el de tres por día por suscripción, que pone el trigger de la base."""
        por_correo = _solo_por_correo(conn, repo.usuario_de(conn, suscripcion_id))
        frenado = _frenar_reenvio(conn, por_correo, textos.RENOVACION_PEDIDA_TITULO, textos.ENLACE_POR_CORREO)
        if frenado:
            return frenado
        # Tope global de mails de link nuevo por hora, además
        # del de tres por día que impone la base por suscripción.
        if not topes.permitir_mail(conn, topes.MAILS_RENOVACION,
                                   politicas.MAX_MAILS_RENOVACION_HORA,
                                   metricas.TOPE_MAILS_RENOVACION):
            return _mensaje(textos.RENOVACION_TOPE_GLOBAL_TITULO,
                            textos.RENOVACION_TOPE_GLOBAL, 503)
        encolados = []
        try:
            for destino in repo.destinos_verificados(conn, suscripcion_id):
                encolados.append(repo.encolar_renovacion(
                    conn, suscripcion_id, destino["id"], lote))
        except psycopg.errors.CheckViolation:
            # El tope de 3 lo impone el trigger, no este endpoint.
            return _mensaje(titulo_tope, textos.RENOVACION_TOPE, 429)
        # En el acto: quien tocó «mandame un correo nuevo» lo está
        # esperando.
        _despachar_en_el_acto(conn, encolados)
        if por_correo:
            return _enviado(textos.RENOVACION_PEDIDA_TITULO, textos.ENLACE_POR_CORREO)
        return _mensaje(textos.RENOVACION_PEDIDA_TITULO, textos.RENOVACION_PEDIDA)

    @app.post("/v/<token>/edicto/<int:aviso>/nuevo")
    def edicto_de_la_historia(token, aviso):
        """Un enlace nuevo para un día de edicto vencido, con el token del expediente y sin tope de reenvíos (ver
        `repo.reenviar_aviso_edictos`). `aviso` viene del cliente, así que se verifica contra la lista de esa suscripción (R8).
        """
        _limitar(token)
        # El mismo motivo que en `renovar`: un envío que dispara una página
        # pública es vector de abuso.
        if not por_ip_renovacion.permite(request.remote_addr or "?"):
            abort(429)
        fila, error = _abrir_vista(token)
        if error:
            return error
        with _conectar() as conn:
            propios = {e["aviso"] for e in
                       repo.edictos_del_expediente(conn, fila["suscripcion_id"])}
            if aviso not in propios:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO,
                                404)
            por_correo = _solo_por_correo(conn, fila.get("usuario_id"))
            frenado = _frenar_reenvio(conn, por_correo, textos.EDICTOS_ENLACE_NUEVO_TITULO, textos.ENLACE_POR_CORREO, token)
            if frenado:
                return frenado
            if not repo.reenviar_aviso_edictos(conn, aviso, None):
                # El aviso no está en un estado desde el que se pueda mandar:
                # o está en camino, o lo está mandando el sender ahora.
                return _mensaje(textos.EDICTOS_ENLACE_EN_CAMINO_TITULO,
                                textos.EDICTOS_ENLACE_EN_CAMINO, token=token)
        if por_correo:
            return _enviado(textos.EDICTOS_ENLACE_NUEVO_TITULO, textos.ENLACE_POR_CORREO, token=token)
        return _mensaje(textos.EDICTOS_ENLACE_NUEVO_TITULO,
                        textos.EDICTOS_ENLACE_NUEVO, token=token)

    @app.post("/v/<token>/entendio")
    def entendio(token):
        """La respuesta a «¿Se entendió?». Cuenta una respuesta de una lista cerrada, por versión del prompt, y
        nada más: ni el texto, ni la resolución, ni el expediente, ni quién respondió (R2). Sin identificador no hay
        forma de saber si alguien ya respondió. Contesta 204 sin cuerpo: el navegador no cambia de página y
        `llano.js` esconde los botones y dice «Gracias por responder.» en el mismo lugar."""
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        respuesta = request.form.get("respuesta", "")
        if llano_activo and respuesta in metricas.ENTENDIO_RESPUESTAS:
            with _conectar() as conn:
                metricas.contar(conn, _ahora().date(), metricas.llano_entendio(respuesta))
        return "", 204

    @app.post("/v/<token>/explicacion")
    def explicacion(token):
        """Cuenta el pedido del resumen y no genera nada (R3): solo un agregado por día en `metricas_diarias`, sin usuario, IUE ni
        contenido (R2).
        """
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        with _conectar() as conn:
            metricas.contar(conn, _ahora().date(),
                            metricas.explicacion_pedida("decreto"))
            # Con la llave prendida, el botón genera la explicación. El número viene
            # del formulario y no es confiable: la misma pertenencia que la página (sin ella, esto le pide al modelo
            # que explique resoluciones de otro expediente).
            numero = request.form.get("numero", "")
            if llano_activo and numero:
                if not bot_repo.tiene_decreto(conn, fila["expediente_id"], numero):
                    return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
        if llano_activo and numero:
            # Desde la página del expediente, la respuesta es esa misma página, con el resumen en la caja de esa
            # resolución y todo lo demás («Ver movimientos anteriores» incluido). Si la resolución no está entre
            # las que se ven, o el pedido vino de la página de la resolución, va la página de la resolución.
            pagina = request.form.get("pagina")
            desde = max(0, request.form.get("desde", 0, type=int) or 0)
            vista_de = {"aviso": _vista_aviso, "actual": _vista_todo}.get(pagina)
            if vista_de is not None:
                respuesta = vista_de(token, fila, desde, explicar=numero)
                if respuesta is not None:
                    return respuesta
            return _pagina_decreto(token, fila, numero, pedir_llano=True)
        # Con el token, para que vuelva a lo que estaba leyendo: el texto del
        # juzgado sigue siendo el producto y no se va a ningún lado.
        return _mensaje(textos.EXPLICACION_ANOTADA_TITULO,
                        textos.EXPLICACION_ANOTADA_CUERPO, token=token)

    @app.post("/e/<token>/nuevo")
    def edicto_enlace_nuevo(token):
        """Vuelve a la cola el aviso para mandar un enlace nuevo por el canal verificado, nunca en esta pantalla. No exige token
        vigente, solo que el aviso exista. Mismo límite por IP que el de expedientes.
        """
        _limitar(token)
        if not por_ip_renovacion.permite(request.remote_addr or "?"):
            abort(429)
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO,
                                textos.EDICTOS_ENLACE_INVALIDO, 404)
            por_correo = _solo_por_correo(conn, fila["usuario_id"])
            frenado = _frenar_reenvio(conn, por_correo, textos.EDICTOS_ENLACE_NUEVO_TITULO, textos.ENLACE_POR_CORREO)
            if frenado:
                return frenado
            if not repo.reenviar_aviso_edictos(
                    conn, fila["aviso_id"], politicas.MAX_REENVIOS_ENLACE_EDICTOS):
                return _mensaje(textos.EDICTOS_ENLACE_NUEVO_TOPE_TITULO,
                                textos.EDICTOS_ENLACE_NUEVO_TOPE, 429)
        if por_correo:
            return _enviado(textos.EDICTOS_ENLACE_NUEVO_TITULO, textos.ENLACE_POR_CORREO)
        return _mensaje(textos.EDICTOS_ENLACE_NUEVO_TITULO,
                        textos.EDICTOS_ENLACE_NUEVO)

    # ----------------------------------------------------------------- Baja
    # La salida del seguimiento de edictos desde el correo: sin ella, quien
    # recibe los avisos por correo no tiene cómo dejar de recibirlos. En dos
    # pasos, como la baja de suscripciones: los escáneres de correo hacen GET a
    # los enlaces (RFC 8058), y apagar borra el nombre y los avisos.
    @app.get("/e/<token>/apagar")
    def edicto_apagar_confirmar(token):
        """Solo muestra el botón. NO ejecuta."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver_edicto(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO,
                                textos.EDICTOS_ENLACE_INVALIDO, 404)
            # Lo que se pierde, completo, con el texto del bot: la búsqueda usada
            # no vuelve, porque la cuenta sobrevive a apagar. De este lado la
            # persona no tiene un bot para preguntar.
            if fila.get("seguimiento_id") is None:
                return _mensaje(textos.EDICTOS_APAGAR_SIN_NOMBRE_TITULO,
                                textos.EDICTOS_APAGAR_SIN_NOMBRE)
            solo = repo.busqueda_sin_vigilar(conn, fila["aviso_id"]) is not None
            cuerpo = textos.EDICTOS_BORRAR_BUSCADO if solo else textos.EDICTOS_APAGAR_CONFIRMAR
            if not fila.get("hay_edicto", True):
                cuerpo = textos.CUENTA_EDICTO_SE_BORRA_NOMBRE
            if repo.rastreo_edictos_hecho(conn, fila.get("seguimiento_id")):
                cuerpo = f"{cuerpo}\n\n{textos.EDICTOS_APAGAR_WEB_BUSCAR_DE_NUEVO}"
            inicio = _inicio_desde_edicto(conn, fila)
        return render_template("confirmar.html", inicio_cuenta=inicio,
                               titulo=textos.EDICTOS_BORRAR_BUSCADO_TITULO if solo else textos.EDICTOS_APAGAR_WEB_TITULO,
                               cuerpo=cuerpo,
                               boton=textos.EDICTOS_BORRAR_BUSCADO_BOTON if solo else textos.EDICTOS_APAGAR_WEB_BOTON,
                               no=textos.EDICTOS_BORRAR_BUSCADO_NO if solo else textos.EDICTOS_APAGAR_WEB_NO,
                               no_href=f"/e/{token}", accion=f"/e/{token}/apagar")

    @app.post("/e/<token>/apagar")
    def edicto_apagar(token):
        """Ejecuta; es el mismo POST que usará `List-Unsubscribe-Post`. No exige token vigente: nadie puede quedar sin forma de
        parar los avisos.
        """
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver_edicto(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if fila.get("seguimiento_id") is None:
                return _mensaje(textos.EDICTOS_APAGAR_SIN_NOMBRE_TITULO,
                                textos.EDICTOS_APAGAR_SIN_NOMBRE)
            solo = repo.busqueda_sin_vigilar(conn, fila["aviso_id"]) is not None
            repo.apagar_edictos(conn, fila["usuario_id"], fila["seguimiento_id"])
            inicio = _inicio_desde_edicto(conn, fila)
        if solo:
            return _mensaje(textos.EDICTOS_BORRADO_BUSCADO_TITULO, textos.EDICTOS_BORRADO_BUSCADO, inicio_cuenta=inicio)
        return _mensaje(textos.EDICTOS_APAGADO_WEB_TITULO, textos.EDICTOS_APAGADO_WEB, inicio_cuenta=inicio)

    # «Primero el detalle»: el «sí» a los avisos, con el edicto ya visto. En dos pasos como apagar: el enlace del correo solo
    # muestra el botón (los escáneres hacen GET) y el POST es el que empieza a buscar.
    def _avisos_del_edicto(token, ejecutar):
        _limitar(token)
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None or fila.get("seguimiento_id") is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
            if _vencido(fila):
                return _mensaje(textos.LINK_VENCIDO_TITULO, textos.EDICTOS_ENLACE_VENCIDO, 410)
            seg_id = repo.busqueda_sin_vigilar(conn, fila["aviso_id"])
            if seg_id is not None and ejecutar:
                bot_repo.seguir_ademas_de_buscar(conn, seg_id)
            inicio = _inicio_desde_edicto(conn, fila)
        if seg_id is not None and not ejecutar:
            return render_template("confirmar.html", inicio_cuenta=inicio, titulo=textos.EDICTOS_OTRO_PREGUNTA, cuerpo=textos.EDICTOS_OTRO_LISTO,
                                   boton=textos.EDICTOS_OTRO_BOTON, no=textos.EDICTO_LLANO_VOLVER, no_href=f"/e/{token}",
                                   accion=f"/e/{token}/buscar-nombre")
        return _mensaje(textos.EDICTOS_WEB_VIGILAR_LISTO_TITULO, textos.EDICTOS_OTRO_LISTO, edicto=token, inicio_cuenta=inicio)

    @app.get("/e/<token>/buscar-nombre")
    def edicto_vigilar_confirmar(token):
        return _avisos_del_edicto(token, ejecutar=False)

    @app.post("/e/<token>/buscar-nombre")
    def edicto_vigilar(token):
        return _avisos_del_edicto(token, ejecutar=True)

    @app.get("/e/<token>")
    def edicto(token):
        """El resultado del seguimiento de edictos (R8), detrás del token: ahí van juzgado y número, que distinguen un homónimo (el
        mensaje no dice de qué se trata, R1). Se lee de las publicaciones guardadas, y la rotada se pide en vivo; el nombre se
        vuelve a buscar. El PDF va en su botón.
        """
        _limitar(token)
        ahora = _ahora()
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                # Su propio texto, con las dos causas: el genérico habla
                # de una lista de expedientes, que acá no existe, y no nombra
                # la causa que más pasa: borrar el nombre borra los resultados.
                return _mensaje(textos.LINK_INVALIDO_TITULO,
                                textos.EDICTOS_ENLACE_INVALIDO, 404)
            if _vencido(fila):
                # El vencido ofrece uno nuevo, con el mismo mecanismo que el de
                # expedientes: la página de confirmar y un POST.
                return render_template(
                    "confirmar.html", titulo=textos.LINK_VENCIDO_TITULO, vencido=True,
                    cuerpo=textos.EDICTOS_ENLACE_VENCIDO,
                    boton=textos.EDICTOS_ENLACE_VENCIDO_BOTON,
                    accion=f"/e/{token}/nuevo"), 410
            repo.marcar_edicto_usado(conn, token)
            seguir = _seguir(conn, fila)
            ofrecer_avisos = repo.busqueda_sin_vigilar(conn, fila["aviso_id"]) is not None
            if request.args.get("completo") != "1":
                # La página se arma enseguida y la lectura va en segundo plano:
                # leer las publicaciones del aviso tarda lo que tarda el archivo,
                # así que se arranca la lectura, se contesta con lo que ya está en
                # la base (las fechas) y la página sondea `/e/<token>/buscar`. No
                # se guarda nada de lo encontrado: vive en memoria del proceso
                # mientras dura el sondeo (R2, R8).
                _iniciar_busqueda(token, fila)
                return render_template(
                    "edicto.html", textos=textos, detalles=[], buscando=True,
                    fechas=[f for _, f in _publicaciones_del_aviso(fila)],
                    estados=resultado_edictos, token=token, diferido=False,
                    espera=politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO,
                    entre_sondeos=politicas.SEGUNDOS_ENTRE_SONDEOS_EDICTO,
                    maximo_busqueda=politicas.SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO,
                    seguir=seguir, ofrecer_avisos=ofrecer_avisos, por_iue=fila.get("suscripcion_id") is not None,
                    volver_cuenta=_volver_a_mi_cuenta(conn, fila))
            # `?completo=1`: SIN JAVASCRIPT no hay quien sondee, así que acá la
            # lectura sí se hace en el pedido.
            detalles, diferido, debiles = _leer_aviso(conn, fila, ahora, diferible=False)
            seguir = _seguir(conn, fila, detalles)
            marcables, sacadas = repo.marcas_del_aviso(conn, fila["aviso_id"])
            volver_cuenta = _volver_a_mi_cuenta(conn, fila)
        # Las fechas van aunque no haya ningún detalle: si no se pudo
        # leer ninguna publicación, la pantalla sigue diciendo en qué fechas la
        # encontramos y a dónde ir, porque eso está en el aviso y no depende de
        # ninguna consulta. Sin ellas quedaría una sola línea (R8: una página
        # casi vacía no deja saber si no hay nada o si fallamos).
        return render_template("edicto.html", textos=textos, detalles=detalles,
                               fechas=[f for _, f in _publicaciones_del_aviso(fila)],
                               estados=resultado_edictos, token=token, diferido=diferido,
                               espera=politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO,
                               seguir=seguir, buscando=False, debiles=debiles, ofrecer_avisos=ofrecer_avisos,
                               marcables=marcables, sacadas=sacadas,
                               por_iue=fila.get("suscripcion_id") is not None, alias_nombre=_alias_propio(fila),
                               volver_cuenta=volver_cuenta)

    def _alias_propio(fila):
        """El nombre que la persona le puso a su búsqueda, o None: la etiqueta automática («nombre 1») no la eligió nadie."""
        alias = fila.get("alias_nombre")
        return alias if alias and not bot_repo.es_alias_automatico(alias) else None

    def _leer_aviso(conn, fila, ahora, diferible=True):
        """([Detalle], diferido, [Debil]). Las débiles (las palabras pero no como una persona) se muestran plegadas. `diferido`
        indica que la página dibuja botones para lo del Poder Judicial: no con `?completo=1` ni si hubo que pedir una
        publicación en vivo.
        """
        cliente = archivo_edictos.Cliente(sesion)
        fuertes, debiles = resultado_edictos.plegar_debiles(
            _fichas_del_aviso(conn, fila, cliente))
        grupos = resultado_edictos.agrupar(fuertes)
        diferido = (diferible and not cliente.pedidos
                    and any(resultado_edictos.aviso_sin_consulta(g.ficha) is None
                            for g in grupos))
        if diferido:
            detalles = [resultado_edictos.Detalle(
                g, aviso=resultado_edictos.aviso_sin_consulta(g.ficha)) for g in grupos]
            pedidos = 0
        else:
            detalles, pedidos = resultado_edictos.armar(
                conn, fila["aviso_id"], grupos, sesion, ahora)
        # Los pedidos de la lectura en vivo también se cuentan.
        pedidos += cliente.pedidos
        if pedidos:
            metricas.contar(conn, ahora.date(), metricas.PEDIDOS_PJ, pedidos)
        return detalles, diferido, debiles

    def _iniciar_busqueda(token, fila):
        """Arranca la lectura en un hilo, una por token y proceso, en memoria (R2, R8). Con dos workers puede haber una de más. Una
        lectura a la vez en todo el servidor.
        """
        ahora_m = time.monotonic()
        with _busquedas_cerrojo:
            for t in [t for t, b in _busquedas.items()
                      if ahora_m - b.empezo > politicas.SEGUNDOS_VIDA_BUSQUEDA_EDICTO]:
                del _busquedas[t]
            if token in _busquedas:
                return _busquedas[token]
            busqueda = _Busqueda(ahora_m)
            _busquedas[token] = busqueda
        ahora = _ahora()
        _lanzar(lambda: _correr_busqueda(busqueda, token, fila, ahora))
        return busqueda

    def _correr_busqueda(busqueda, token, fila, ahora):
        try:
            with _lectura_a_la_vez, _conectar() as conn:
                inicio = time.monotonic()
                busqueda.resultado = _leer_aviso(conn, fila, ahora)
                log.info("lectura del aviso de edictos: %d edictos en %d ms",
                         len(busqueda.resultado[0]),
                         (time.monotonic() - inicio) * 1000)
        except Exception as e:
            errores.loguear(log, "la lectura del aviso de edictos falló", e)
            busqueda.fallo = True

    @app.get("/e/<token>/buscar")
    def edicto_buscar(token):
        """El sondeo de la página: `{listo: false}` o `{listo: true, html}`. No espera ni gasta aperturas; si este proceso no tiene
        la lectura, la arranca. Se sirve una vez y se descarta.
        """
        _limitar(token, continuacion=True)
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return jsonify(listo=False), 404
            if _vencido(fila):
                return jsonify(listo=False), 410
            busqueda = _iniciar_busqueda(token, fila)
            if busqueda.fallo:
                with _busquedas_cerrojo:
                    _busquedas.pop(token, None)
                return jsonify(listo=False), 500
            if busqueda.resultado is None:
                return jsonify(listo=False)
            with _busquedas_cerrojo:
                _busquedas.pop(token, None)
            detalles, diferido, debiles = busqueda.resultado
            marcables, sacadas = repo.marcas_del_aviso(conn, fila["aviso_id"])
            # La lectura pudo empezar antes de que sacaran un edicto (la de otro proceso queda en memoria): lo sacado no vuelve.
            detalles = [d for d in detalles if d.grupo.ancla not in sacadas]
            debiles = [d for d in debiles if getattr(d, "huella", None) not in sacadas]
            seguir = _seguir(conn, fila, detalles)
        html = render_template(
            "_edicto_cuerpo.html", textos=textos, detalles=detalles, debiles=debiles,
            fechas=[f for _, f in _publicaciones_del_aviso(fila)],
            estados=resultado_edictos, token=token, diferido=diferido,
            seguir=seguir, alias_nombre=_alias_propio(fila), marcables=marcables, sacadas=sacadas)
        return jsonify(listo=True, html=html)

    @app.post("/e/<token>/no-es")
    def edicto_no_es(token):
        """El «No» de «¿Reconocés este edicto?»: saca ese edicto, por su huella, del nombre de ese aviso. Con «Cambiar el nombre», además lo pide de nuevo."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
            if _vencido(fila):
                return redirect(f"/e/{token}", code=303)
            huella = (request.form.get("huella") or "")[:200]
            repo.descartar_huella(conn, fila["aviso_id"], huella)
        return redirect(f"/e/{token}/precisar?huella={quote(huella)}" if request.form.get("cambiar") else f"/e/{token}", code=303)

    @app.route("/e/<token>/precisar", methods=["GET", "POST"])
    def edicto_precisar(token):
        """«¿Reconocés este edicto?», «Sí»: se toma el nombre como lo dice ese edicto. Después se puede corregir en los cuatro campos, que
        traen lo que ya sabemos. Los edictos ya avisados que dicen otro salen de su lista. Si cambia el primer nombre o los apellidos que se buscan, es un
        cambio de nombre y cuenta en el tope (R8). Solo en los avisos de un nombre."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
            huella = (request.values.get("huella") or "")[:200]
            seg_id = fila.get("seguimiento_id")
            nombre = bot_repo.nombre_vigilado(conn, fila["usuario_id"], seg_id) if seg_id else None
            marcables, sacadas = repo.marcas_del_aviso(conn, fila["aviso_id"])
            if _vencido(fila) or nombre is None or huella not in marcables:
                return redirect(f"/e/{token}", code=303)
            sacado = huella in sacadas   # se llega del «No»: de ese edicto no se toma nada
            apellidos, nombres = nombre["apellidos"], nombre["nombres"]
            (nombre1, nombre2), (apellido1, apellido2) = (edictos.primero_y_resto(t) for t in (nombres, apellidos))

            def formulario(campos, error=None, codigo=200):
                return render_template("edicto_precisar.html", textos=textos, token=token, huella=huella, listo=None,
                                       error=error, sacado=sacado, volver_cuenta=_volver_a_mi_cuenta(conn, fila), **campos), codigo
            def del_edicto():
                """Cada campo como lo dice ese edicto; lo que no dice, "". Con las palabras como las escribe, con sus tildes."""
                suyos = [] if sacado else [f.texto for f in _fichas_del_aviso(conn, fila, None) if f.huella == huella and f.texto]
                vistas = [v for t in suyos for v in edictos.apariciones(t, apellidos, nombres)]
                escritas = {"".join(edictos.palabras(w)): w.title() for t in suyos for w in re.findall(r"[^\W\d_]+", t)}
                leido = lambda partes: " ".join(escritas.get(w, w.title()) for w in max(partes, key=len, default=[]))
                return leido([m for m, _ in vistas]), leido([a for _, a in vistas])
            if request.method == "GET":
                # Para corregir: lo que ya escribió al darnos el nombre va primero; el edicto completa lo que falta.
                medio, otro = del_edicto()
                return formulario({"primer_nombre": nombre1.title(), "segundo_nombre": nombre2.title() or medio,
                                   "primer_apellido": apellido1.title(), "segundo_apellido": apellido2.title() or otro})
            if "segundo_nombre" not in request.form and "primer_nombre" not in request.form:
                # «Sí»: reconoce el edicto y se toma el nombre como está ahí, sin preguntar nada más.
                medio, otro = del_edicto()
                campos = {"primer_nombre": nombre1.title(), "segundo_nombre": medio or nombre2.title(),
                          "primer_apellido": apellido1.title(), "segundo_apellido": apellido2.title() or otro}
            else:
                campos = {c: " ".join((request.form.get(c, antes) or "").split())[:60] for c, antes in (
                    ("primer_nombre", nombre1), ("segundo_nombre", ""), ("primer_apellido", apellido1), ("segundo_apellido", ""))}
            n1, medio, a1, otro = campos.values()
            if not edictos.palabras(n1) or not edictos.palabras(a1):
                return formulario(campos, textos.PRECISAR_FALTA, 400)
            if not edictos.apellido_buscable(a1):
                return formulario(campos, textos.EDICTOS_APELLIDO_INCOMPLETO, 400)
            nuevos_nombres = f"{n1} {medio}".strip()
            # El segundo apellido forma parte de la búsqueda solo si ya se buscaba con él; si no, sirve para descartar.
            nuevos_apellidos = f"{a1} {otro}".strip() if apellido2 else a1
            cambia = (edictos.palabras(n1) != edictos.palabras(nombre1)
                      or edictos.palabras(nuevos_apellidos) != edictos.palabras(apellidos))
            if not cambia:
                nuevos_apellidos = apellidos
            if (nuevos_apellidos, nuevos_nombres) != (apellidos, nombres):
                if any(v["id"] != seg_id and (e := bot_repo.nombre_vigilado(conn, fila["usuario_id"], v["id"]))
                       and (e["apellidos"], e["nombres"]) == (nuevos_apellidos, nuevos_nombres)
                       for v in bot_repo.nombres_vigilados(conn, fila["usuario_id"])):
                    return formulario(campos, textos.PRECISAR_REPETIDO, 409)
                if cambia:
                    tope = bot_sesion._edictos_tope(conn, bot_repo, fila["usuario_id"])
                    if tope:
                        return formulario(campos, tope, 409)
                    bot_repo.cambiar_nombre_edictos(conn, seg_id, nuevos_apellidos, nuevos_nombres, True)
                else:
                    repo.corregir_nombres(conn, seg_id, nuevos_nombres)
            # Lo que ya se busca no se guarda además como segundo apellido para descartar.
            repo.precisar_nombre(conn, seg_id, medio, "" if apellido2 else otro)
            sacados = set()
            # Con otro nombre, los edictos de antes no se comparan: eran de la búsqueda anterior.
            for aviso in [] if cambia else repo.avisos_del_nombre(conn, seg_id):
                textos_de = {}
                for f in _fichas_del_aviso(conn, aviso, None):
                    if f.texto and f.huella != huella:
                        textos_de.setdefault(f.huella, []).append(f.texto)
                for otra, suyos in textos_de.items():
                    if all(edictos.es_de_otro(t, apellidos, nombres, medio, otro) for t in suyos):
                        repo.descartar_huella(conn, aviso["aviso_id"], otra)
                        sacados.add(otra)
            volver_cuenta = _volver_a_mi_cuenta(conn, fila)
        if not cambia:
            # Sin otra pantalla: se vuelve al edicto y ahí, en lugar de la pregunta, «Entendido.».
            destino = f"/e/{token}?si={quote(huella)}" + (f"&sacados={len(sacados)}" if sacados else "") + "#si"
            if not request.headers.get("X-En-El-Lugar"):
                return redirect(destino, code=303)
            if sacados:   # hay edictos que ya no van: la página se arma de nuevo
                return jsonify(recargar=destino)
            return jsonify(html=render_template("_reconocido.html", textos=textos, sacados=0, llegado=False))
        return render_template("edicto_precisar.html", textos=textos, token=token, listo=len(sacados), cambia=cambia,
                               completo=" ".join(filter(None, (n1, medio, a1, otro))), volver_cuenta=volver_cuenta, huella=huella,
                               sigue=not nombre["solo_busqueda"])

    @app.post("/e/<token>/explicacion")
    def edicto_explicacion(token):
        """«Explicar este edicto» en lenguaje llano (R3), solo con la llave prendida y solo si la persona lo pidió.

        El texto se vuelve a leer de las publicaciones en el pedido y vive lo que dura la respuesta: no se guarda ni se
        loguea (R2, R8). El número del edicto viene del formulario y no es confiable: solo se explica uno de los que
        este aviso trae. Se cuenta cuántos pedidos y cómo terminó cada uno, sin nada del contenido.
        """
        _limitar(token)
        if not llano_activo:
            abort(404)
        ahora = _ahora()
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
            if _vencido(fila):
                return _mensaje(textos.LINK_VENCIDO_TITULO, textos.EDICTOS_ENLACE_VENCIDO, 410)
            metricas.contar(conn, ahora.date(), metricas.explicacion_pedida("edicto"))
            detalles, _, _ = _leer_aviso(conn, fila, ahora, diferible=False)
            volver_cuenta = _volver_a_mi_cuenta(conn, fila)
        numero = request.form.get("edicto", "")
        texto = next((d.grupo.ficha.texto for d in detalles if str(d.grupo.edicto) == numero and d.grupo.ficha.texto), None)
        if texto is None:
            return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
        en_llano = _explicar(types.SimpleNamespace(texto=texto), edicto=True)
        return render_template("edicto_explicacion.html", textos=textos, token=token, edicto=numero, en_llano=en_llano,
                               llano_ia=llano_ia, volver_cuenta=volver_cuenta)

    @app.post("/e/<token>/entendio")
    def edicto_entendio(token):
        """«¿Se entendió?» debajo de la explicación de un edicto. Cuenta lo mismo que la de una resolución (`entendio`): una
        respuesta de una lista cerrada, sin el edicto ni quién contestó (R2, R8)."""
        _limitar(token)
        if not llano_activo:
            abort(404)
        ahora = _ahora()
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
            if _vencido(fila):
                return _mensaje(textos.LINK_VENCIDO_TITULO, textos.EDICTOS_ENLACE_VENCIDO, 410)
            respuesta = request.form.get("respuesta", "")
            if respuesta in metricas.ENTENDIO_RESPUESTAS:
                metricas.contar(conn, ahora.date(), metricas.llano_entendio(respuesta))
        return "", 204

    @app.get("/e/<token>/pj")
    def edicto_pj(token):
        """Lo que la página del edicto trae del Poder Judicial, dibujado con las
        mismas macros que la página completa (`_edicto_pj.html`). Es la apertura:
        acá se gasta el límite y se cuentan los pedidos.
        No marca el enlace como usado: eso es de abrir la página."""
        sondeo = request.args.get("sondeo") == "1" and request.args.get("edicto") is not None
        _limitar(token, sondeo=sondeo,
                 continuacion=(request.args.get("sigue") == "1"
                               and request.args.get("edicto") is not None))
        ahora = _ahora()
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None:
                return jsonify(grupos=[]), 404
            if _vencido(fila):
                return jsonify(grupos=[]), 410
            # Un edicto por pedido, sin releer el archivo entero:
            # `_fichas_del_aviso` extrae TODAS las publicaciones del aviso, y
            # con muchas sin líneas guardadas tarda más que el 504 de nginx. La página ya sabe de qué
            # publicación salió cada edicto y la manda (`pub`): acá se lee solo
            # esa. La publicación que llega es del cliente y no se confía: tiene
            # que ser una del aviso, igual que en `edicto_pdf`; y si el edicto
            # no sale de ella se cae al camino que lee todas.
            edicto_pedido = request.args.get("edicto", type=int)
            grupos = None
            if edicto_pedido is not None:
                grupos = _grupo_de_una_publicacion(
                    conn, fila, request.args.get("pub", type=int), edicto_pedido)
            por_edicto = edicto_pedido is not None
            if por_edicto and grupos is None:
                # La publicación pedida no trae el edicto: no se relee
                # el aviso entero, que tarda decenas de segundos. Se
                # contesta vacío y la página deja esa zona con su estado
                # inicial; la página inicial es quien lo resuelve.
                return jsonify(grupos=[])
            if grupos is not None and por_edicto:
                # El pedido nunca espera al poder judicial: se contesta
                # de lo precalculado, o se arranca la consulta y la página sondea.
                return _pj_de_un_edicto(conn, fila, token, grupos[0], ahora)
            if grupos is None:
                grupos = resultado_edictos.agrupar(resultado_edictos.solo_fuertes(
                    _fichas_del_aviso(conn, fila, None)))
            # De a uno a medida que llegan: cada pedido consulta lo que
            # entra en el presupuesto y devuelve desde dónde sigue. La apertura
            # se gasta una vez por página (R8, extensión): la gasta el primero.
            # Con un edicto por pedido, el primero es el que no trae `sigue`.
            desde = max(0, request.args.get("desde", default=0, type=int) or 0)
            gastar = desde == 0
            # QUÉ PREGUNTA: el juzgado o dónde más se publicó. Una desconocida
            # se trata como las dos: una dirección que alguien toca no puede
            # dejar la página a medias.
            que = request.args.get("que")
            preguntas = ({que} if que in resultado_edictos.LAS_DOS
                         else resultado_edictos.LAS_DOS)
            detalles, pedidos = resultado_edictos.armar(
                conn, fila["aviso_id"], grupos[desde:], sesion, ahora,
                gastar=gastar, preguntas=preguntas,
                presupuesto=politicas.SEGUNDOS_PRESUPUESTO_PJ)
            if pedidos:
                metricas.contar(conn, ahora.date(), metricas.PEDIDOS_PJ, pedidos)
        siguiente = desde + len(detalles)
        macros = app.jinja_env.get_template("_edicto_pj.html").make_module(
            {"textos": textos, "estados": resultado_edictos, "token": token})
        # Las claves son las preguntas y no "arriba" y "abajo": el
        # script busca la zona por la pregunta que pidió, así que dos
        # vocabularios para lo mismo serían dos ideas de qué es cada zona.
        return jsonify(
            grupos=[{"edicto": d.grupo.edicto,
                     "fallo": resultado_edictos.fallidas(d, preguntas),
                     resultado_edictos.JUZGADO: (
                         str(macros.arriba(d, sola=resultado_edictos.MEDIOS not in preguntas, con_numero=False))
                         if resultado_edictos.JUZGADO in preguntas else None),
                     resultado_edictos.MEDIOS: (
                         str(macros.abajo(d))
                         if resultado_edictos.MEDIOS in preguntas else None)}
                    for d in detalles if not d.aviso],
            siguiente=siguiente if siguiente < len(grupos) else None)

    def _preguntas_del_pedido():
        que = request.args.get("que")
        return ({que} if que in resultado_edictos.LAS_DOS else resultado_edictos.LAS_DOS)

    def _dibujar(token, detalle, preguntas):
        """El JSON de un edicto, con las mismas macros que la página."""
        macros = app.jinja_env.get_template("_edicto_pj.html").make_module(
            {"textos": textos, "estados": resultado_edictos, "token": token})
        return jsonify(
            grupos=[{"edicto": detalle.grupo.edicto,
                     "fallo": resultado_edictos.fallidas(detalle, preguntas),
                     resultado_edictos.JUZGADO: (
                         str(macros.arriba(detalle, sola=resultado_edictos.MEDIOS not in preguntas, con_numero=False))
                         if resultado_edictos.JUZGADO in preguntas else None),
                     resultado_edictos.MEDIOS: (
                         str(macros.abajo(detalle))
                         if resultado_edictos.MEDIOS in preguntas else None)}],
            siguiente=None)

    def _sesion_para_un_hilo():
        """La sesión del hilo de fondo. Con la del proceso inyectada (los tests)
        se usa esa; en producción una nueva por consulta: la del proceso guarda
        las cookies de GeneXus, y dos consultas a la vez las mezclarían."""
        return sesion if sesion_pj is not None else requests.Session()

    def _consultar_en_segundo_plano(publicacion, edicto, pregunta, iue):
        hoy = _ahora().date()

        def trabajo():
            with _conectar() as conn:
                precalculo_edictos.completar(conn, repo, _sesion_para_un_hilo(),
                                             publicacion, edicto, pregunta, iue, hoy)
        _lanzar(trabajo)

    def _pj_de_un_edicto(conn, fila, token, grupo, ahora):
        """Lo que el PJ dice de un edicto, sin esperarlo:
        1. Con el tope alcanzado, estado 4.
        2. Lo que hay en `edictos_pj` se dibuja; un error reciente se muestra sin volver a pedir.
        3. Lo que falta se consulta en un hilo y responde `pendiente`.
        La pregunta se gasta al mostrar una respuesta.
        """
        if resultado_edictos.aviso_sin_consulta(grupo.ficha) is not None:
            # Sin consulta (`aviso_sin_consulta`): no se consulta nada y la página ya lo dibuja.
            return jsonify(grupos=[], siguiente=None)
        preguntas = _preguntas_del_pedido()
        gastar = request.args.get("sigue") != "1"
        # `sigue=1` lo manda el cliente y decide solo que no se mire el tope de 12 preguntas por hora. Una continuación sigue siendo gratis (una pregunta es un botón,
        # y un botón recorre todos los edictos del aviso), pero tiene su propio techo por aviso y por hora: el del tope global de lo que pide una persona.
        if not gastar and not topes.permitir_continuacion_edicto(conn, fila["aviso_id"], ahora):
            return _dibujar(token, resultado_edictos.Detalle(
                grupo, estado=resultado_edictos.LIMITE,
                hora=topes.proxima_hora(ahora)), preguntas)
        if gastar and not topes.permitir_pregunta_edicto(conn, fila["aviso_id"], ahora):
            return _dibujar(token, resultado_edictos.Detalle(
                grupo, estado=resultado_edictos.LIMITE,
                hora=topes.proxima_hora(ahora)), preguntas)
        publicacion, edicto, iue = grupo.ficha.publicacion, grupo.edicto, grupo.ficha.iue
        filas, faltan = {}, []
        for pregunta in preguntas:
            guardada = repo.pj_leer(conn, publicacion, edicto, pregunta)
            vigente = (guardada is not None
                       and guardada["estado"] in (precalculo_edictos.OK, precalculo_edictos.SIN_DATOS)
                       and guardada["edad"] < politicas.DIAS_VIGENCIA_PJ * 86400)
            error_reciente = (guardada is not None
                              and guardada["estado"] == precalculo_edictos.ERROR
                              and guardada["edad"] < politicas.SEGUNDOS_ESPERA_REINTENTO_PJ)
            if vigente or error_reciente:
                filas[pregunta] = guardada
            else:
                faltan.append(pregunta)
        if faltan:
            # El tope global de lo que pide una persona se mira una vez, cuando
            # hay algo nuevo que consultar; el sondeo que sigue a una consulta ya
            # arrancada no vuelve a gastarlo.
            reservadas = [q for q in faltan if repo.pj_reservar(
                conn, publicacion, edicto, q, iue or "",
                politicas.SEGUNDOS_ESPERA_REINTENTO_PJ,
                politicas.SEGUNDOS_CONSULTA_PJ_ABANDONADA, politicas.DIAS_VIGENCIA_PJ)]
            if reservadas and topes.permitir_consulta(conn):
                for q in reservadas:
                    repo.pj_soltar(conn, publicacion, edicto, q)
                return _dibujar(token, resultado_edictos.Detalle(
                    grupo, estado=resultado_edictos.NO_CONSULTADO), preguntas)
            for q in reservadas:
                _consultar_en_segundo_plano(publicacion, edicto, q, iue or "")
            return jsonify(pendiente=True, grupos=[], siguiente=None)
        if gastar and precalculo_edictos.contesto(filas):
            topes.gastar_pregunta_edicto(conn, fila["aviso_id"], ahora)
        return _dibujar(token, precalculo_edictos.detalle(conn, ahora, grupo, filas),
                        preguntas)

    def _grupo_de_una_publicacion(conn, fila, numero, edicto):
        """[el grupo de ese edicto] leído de UNA sola publicación del aviso, o
        None si no se puede (publicación ajena al aviso, rotada, o sin ese
        edicto) y hay que leer todas. Solo el archivo: no pide nada en vivo."""
        fechas = dict(_publicaciones_del_aviso(fila))
        if numero not in fechas:
            return None
        fichas, _origen = _fichas_de(conn, fila, numero, fechas[numero], None)
        grupos = [g for g in resultado_edictos.agrupar(fichas) if g.edicto == edicto]
        return grupos or None

    def _seguir(conn, fila, detalles=()):
        """Lo que la página necesita para ofrecer seguir: cupo, los ya seguidos y `puede` (hay canal para recibir). El token de
        página se pide solo para los ya seguidos. Sale de la base.
        """
        subs = bot_repo.suscripciones(conn, fila["usuario_id"])
        seguidas = {s["iue"] for s in subs}
        puede = bot_repo.puede_seguir(conn, fila["usuario_id"])
        enlaces = {}
        if puede:
            del_edicto = {i for d in detalles for i in d.grupo.ficha.todas}
            from datetime import timedelta
            vence = _ahora() + timedelta(days=politicas.TOKEN_VISTA_DIAS)
            for s in subs:
                if s["iue"] in del_edicto and s["iue"] not in enlaces:
                    enlaces[s["iue"]] = "/v/%s" % bot_repo.token_de_vista(
                        conn, s["id"], vence)
        return {"lugar": politicas.TOPE_EXPEDIENTES - len(seguidas),
                "seguidas": seguidas, "puede": puede, "enlaces": enlaces,
                "correo": _solo_correo(conn, fila["usuario_id"])}

    def _solo_correo(conn, usuario_id):
        """Si a la cuenta no se le puede nombrar un comando de Telegram."""
        return "telegram" not in repo.tipos_de_destino(conn, usuario_id)

    def _fichas_del_aviso(conn, fila, cliente):
        """Las fichas de todas las publicaciones: el archivo primero y en vivo a lo sumo una (con `cliente=None`, solo archivo). Se
        juntan antes y `armar` corre una vez, para gastar un solo límite de aperturas, con un solo cliente.
        """
        fichas, rotadas = [], []
        sacadas = repo.marcas_del_aviso(conn, fila["aviso_id"])[1]
        for numero, fecha in _publicaciones_del_aviso(fila):
            nuevas, origen = _fichas_de(conn, fila, numero, fecha, None, con_debiles=True)
            fichas += nuevas
            if origen == resultado_edictos.NO_DISPONIBLE:
                rotadas.append((numero, fecha))
        # En vivo, como mucho una, y solo si hace falta. Un
        # edicto se publica diez días seguidos, así que con las diez rotadas la
        # apertura pediría diez publicaciones para mostrar lo mismo:
        # `agrupar` elige UNA representante por edicto. Lo que se pierde, y es
        # el lado barato: si la persona tiene DOS edictos distintos y el segundo
        # solo aparece en publicaciones rotadas, ese no se muestra.
        if cliente is not None and rotadas and _falta_texto(fichas):
            numero, fecha = rotadas[0]
            fichas += _fichas_de(conn, fila, numero, fecha, cliente, con_debiles=True)[0]
        return [f for f in fichas if f.huella not in sacadas]

    def _falta_texto(fichas):
        """¿Vale gastar un pedido en vivo?

        Sí cuando del archivo no salió ninguna coincidencia (la página no
        tendría nada que mostrar) y cuando alguna salió sin texto: el corte de
        la firma puede fallar un día y salir bien en otro (R8), y ahí otra
        publicación del mismo edicto puede traerlo.
        """
        # Solo las fuertes: una débil no se dibuja como edicto, así que no cuenta
        # como «algo que mostrar» ni como un texto que falta.
        grupos = resultado_edictos.agrupar(resultado_edictos.solo_fuertes(fichas))
        return not grupos or any(not g.ficha.texto for g in grupos)

    def _expedientes_del_edicto(conn, token):
        """Los números de expediente que nombran los edictos de ese aviso, en orden y sin repetir, para la tarjeta de la cuenta.

        Se leen en el momento de los precomputados del archivo y no se guardan (R8). Nada más que de ahí: son unos milisegundos
        por publicación, y ni el PDF ni el Poder Judicial entran en el pedido de la cuenta. Si no se pudo leer, la tarjeta sale sin
        número, que está igual en la página del edicto."""
        try:
            fila = repo.edicto_token(conn, token)
            buscador = _buscador_del_aviso(conn, fila) if fila else None
            if buscador is None:
                return []
            fichas = []
            for numero, fecha in _publicaciones_del_aviso(fila):
                leidas = resultado_edictos.fichas_por_precomputado(archivo_edictos.directorio(), fecha, numero, buscador)
                fichas += resultado_edictos.solo_fuertes(leidas[0]) if leidas else []
            sacadas = repo.marcas_del_aviso(conn, fila["aviso_id"])[1]
            return list(dict.fromkeys(n for g in resultado_edictos.agrupar(fichas) if g.ancla not in sacadas
                                      for n in g.ficha.todas))
        except Exception as e:
            # Solo la clase: el mensaje podría traer el nombre buscado.
            log.warning("edictos: no se pudo leer el número para la cuenta: %s", type(e).__name__)
            return []

    def _publicaciones_del_aviso(fila):
        """(número, fecha) de cada publicación, de la más nueva a la más vieja y sin repetir, para no leerla ni pedirla dos veces.
        La fecha permite pedir en vivo una que rotó.
        """
        pares = dict(zip(fila["publicaciones"] or [], fila["fechas"] or []))
        return sorted(pares.items(), key=lambda par: par[1], reverse=True)

    def _buscador_del_aviso(conn, fila):
        """Qué busca este aviso, o None. Por IUE (`suscripcion_id` no nulo) el dato viene con el token; por nombre sale del
        seguimiento, y apagarlo borra el nombre (R8).
        """
        if fila.get("suscripcion_id") is not None:
            return edictos.PorIue(fila["iue"]) if fila.get("iue") else None
        # El nombre es el de ese aviso y no «el de la cuenta»: con dos
        # buscados, buscar el otro no encuentra nada y la página sale vacía sin
        # error. Sin `seguimiento_id` (un aviso que no sabe de qué nombre
        # es) no se inventa uno: lo que no se puede
        # usar no está.
        if fila.get("seguimiento_id") is None:
            return None
        seguimiento = bot_repo.nombre_vigilado(
            conn, fila["usuario_id"], fila["seguimiento_id"])
        if seguimiento is None:
            return None
        return edictos.PorNombre(seguimiento["apellidos"], seguimiento["nombres"])

    def _fichas_de(conn, fila, numero, fecha, cliente, con_debiles=False):
        """Las coincidencias de esa publicación que son una PERSONA, o también las
        débiles con `con_debiles`. **Solo la página del resultado las
        pide** (`_fichas_del_aviso`): el documento firmado y el botón de seguir
        actúan sobre un edicto, y una débil no se dibuja como edicto."""
        fichas, origen = _leer_fichas(conn, fila, numero, fecha, cliente)
        return (fichas if con_debiles else resultado_edictos.solo_fuertes(fichas)), origen

    def _leer_fichas(conn, fila, numero, fecha, cliente):
        """(fichas fuertes y débiles, origen), leídas en memoria. Una publicación rotada se pide en vivo, con el tope global; con
        `cliente=None`, solo archivo. El origen distingue «sin coincidencias» de «ya no está».
        """
        buscador = _buscador_del_aviso(conn, fila)
        if buscador is None:
            return [], resultado_edictos.NO_DISPONIBLE
        # Primero las líneas guardadas: salen del precomputado, sin abrir
        # el PDF y sin leer una entrada de un tercero. None es «no se puede confiar en ellas» (la publicación rotó, o la
        # huella no coincide porque el `.pre` se regeneró) y entonces sigue el
        # camino de la lectura del `.pre` o del PDF.
        lineas = _lineas_del_aviso(fila).get(numero)
        if lineas:
            por_linea = resultado_edictos.fichas_por_linea(
                archivo_edictos.directorio(), fecha, numero, buscador, lineas)
            if por_linea is not None:
                metricas.contar(conn, _ahora().date(), metricas.EDICTOS_LINEA_USADA)
                return por_linea[0], resultado_edictos.ARCHIVO
            if archivo_edictos.ruta_precomputado(
                    archivo_edictos.directorio(), fecha).exists():
                # El `.pre` está y la línea no era la entrada: se cuenta, porque
                # la persona ve lo mismo y más lento, o sea que nada falla.
                metricas.contar(conn, _ahora().date(), metricas.EDICTOS_LINEA_VIEJA)
        # Sin líneas, el `.pre` entero antes que el PDF: abrir el
        # PDF y extraer su texto es casi todo lo que tarda una apertura, y lo que el `.pre` trae es
        # lo mismo ya partido. No guarda nada nuevo. Si no está o no se lee, sigue
        # la lectura del PDF.
        por_pre = resultado_edictos.fichas_por_precomputado(
            archivo_edictos.directorio(), fecha, numero, buscador)
        if por_pre is not None:
            return por_pre[0], resultado_edictos.ARCHIVO
        datos, origen = resultado_edictos.publicacion(
            archivo_edictos.directorio(), numero, fecha, cliente,
            permitir=lambda: topes.permitir_consulta(conn) is None)
        if datos is None:
            return [], origen
        leido = resultado_edictos.fichas(
            datos, fecha, numero, buscador,
            paginas=_paginas_del_aviso(fila).get(numero))
        if leido is None:
            # El PDF no se pudo extraer. La página muestra lo mismo que si no trajera a nadie, pero queda CONTADO y el resumen lo dice.
            metricas.contar(conn, _ahora().date(), metricas.EDICTOS_LECTURA_FALLIDA)
            return [], origen
        fichas, _total = leido
        return fichas, origen

    def _lineas_del_aviso(fila):
        """{número de publicación: [(línea, huella),...]} de las que la tanda
        guardó. Un aviso sin esas columnas no tiene ninguna, y
        entonces se lee por página.

        Las dos columnas o ninguna: el `check` de la tabla no admite una sola, así
        que acá no hay que decidir qué hacer con media fila.
        """
        lineas = fila.get("lineas") or []
        huellas = fila.get("huellas") or []
        if len(lineas) != len(huellas):
            return {}
        por_numero = {}
        for n, linea, huella in zip(fila["publicaciones"] or [], lineas, huellas):
            if linea is not None and huella:
                por_numero.setdefault(n, []).append((linea, huella))
        return por_numero

    def _paginas_del_aviso(fila):
        """{número de publicación: (página desde, página hasta)} de las que la
        tanda pudo ubicar. Una que falta se lee entera: es un aviso
        sin la columna, o una entrada que no se pudo ubicar."""
        return {n: (d, h) for n, d, h in zip(fila["publicaciones"] or [],
                                             fila.get("paginas_desde") or [],
                                             fila.get("paginas_hasta") or [])
                if d is not None and h is not None}

    @app.get("/e/<token>/pdf/<int:numero>/<int:numero_edicto>")
    def edicto_pdf(token, numero, numero_edicto):
        """El documento firmado, entero y sin tocar (R8, extensión).

        La IUE se vuelve a derivar acá, de la publicación y del nombre
        declarado: nunca sale de la dirección que se tocó, que es del cliente y
        no es confiable. Y el número de publicación tiene que ser uno de los del
        aviso: si no, este endpoint sería un proxy para pedir cualquier otra.
        """
        _limitar(token)
        ahora = _ahora()
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            if fila is None or numero not in (fila["publicaciones"] or []):
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return _mensaje(textos.LINK_VENCIDO_TITULO,
                                textos.EDICTOS_ENLACE_VENCIDO, 410)
            fecha = dict(_publicaciones_del_aviso(fila))[numero]
            cliente = archivo_edictos.Cliente(sesion)
            fichas, _origen = _fichas_de(conn, fila, numero, fecha, cliente)
            ficha = next((f for f in fichas if f.edicto == numero_edicto), None)
            iue = ficha.iue if ficha else None
            if not iue:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            datos, motivo, pedidos = resultado_edictos.pdf(
                conn, fila["aviso_id"], sesion, iue, numero_edicto, ahora)
            # Bajar el documento también le pide al PJ, y también se cuenta.
            # Derivar la IUE puede pedir la publicación en vivo: eso también.
            pedidos += cliente.pedidos
            if pedidos:
                metricas.contar(conn, ahora.date(), metricas.PEDIDOS_PJ, pedidos)
        if datos is None:
            titulo = (textos.EDICTOS_PAGINA_TITULO if fila.get("suscripcion_id") is None
                      else textos.EDICTOS_PAGINA_TITULO_IUE)
            if motivo == resultado_edictos.LIMITE:
                return _mensaje(titulo, textos.EDICTOS_PAGINA_LIMITE_PDF, edicto=token)
            return _mensaje(titulo, "", sin_documento=ficha, edicto=token)
        return Response(datos, mimetype="application/pdf",
                        headers={"Content-Disposition": "inline"})

    @app.post("/e/<token>/seguir/<int:numero>/<int:numero_edicto>/<int:indice>")
    def edicto_seguir(token, numero, numero_edicto, indice):
        """Seguir un expediente que nombra el edicto: no crea cuentas. Primero la pregunta, después la consulta; con reserva o
        inexistente no se sigue, y si el PJ no contesta se sigue igual. La IUE se vuelve a derivar acá (la URL trae la posición,
        nunca la IUE) y no se guarda que vino de un edicto.
        """
        _limitar(token)
        ahora = _ahora()
        with _conectar() as conn:
            fila = repo.edicto_token(conn, token)
            # Una publicación que no es del aviso no se deriva: sin esto la ruta
            # buscaría IUEs en cualquier publicación del archivo.
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if numero not in (fila["publicaciones"] or []):
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return _mensaje(textos.LINK_VENCIDO_TITULO,
                                textos.EDICTOS_ENLACE_VENCIDO, 410)
            fecha = dict(_publicaciones_del_aviso(fila))[numero]
            cliente = archivo_edictos.Cliente(sesion)
            fichas, _origen = _fichas_de(conn, fila, numero, fecha, cliente)
            pedidos = cliente.pedidos
            ficha = next((f for f in fichas if f.edicto == numero_edicto), None)
            if ficha is None or indice >= len(ficha.todas):
                if pedidos:
                    metricas.contar(conn, ahora.date(), metricas.PEDIDOS_PJ, pedidos)
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            iue = ficha.todas[indice]
            respuesta = _seguir_expediente(conn, fila["usuario_id"], iue, ahora)
            pedidos += respuesta[3]
            if pedidos:
                metricas.contar(conn, ahora.date(), metricas.PEDIDOS_PJ, pedidos)
        return _mensaje(*respuesta[:3], edicto=token)

    def _seguir_expediente(conn, usuario_id, iue, ahora):
        """(título, cuerpo, código, pedidos al Poder Judicial)."""
        seguidas = {s["iue"] for s in bot_repo.suscripciones(conn, usuario_id)}
        if iue in seguidas:
            return (textos.EDICTOS_SEGUIR_LISTO_TITULO,
                    textos.EDICTOS_SEGUIR_YA.format(iue=iue), 200, 0)
        correo = _solo_correo(conn, usuario_id)
        tope = textos.EDICTOS_SEGUIR_TOPE_CORREO if correo else textos.EDICTOS_SEGUIR_TOPE
        if len(seguidas) >= politicas.TOPE_EXPEDIENTES:
            return textos.EDICTOS_SEGUIR_NO_TITULO, tope, 409, 0
        datos, pedidos = {}, 0
        if topes.permitir_consulta(conn) is None:
            try:
                datos = alta._datos_del_expediente(sesion, iue)
                pedidos = datos.get("pedidos", 1)
            except Exception as e:
                pedidos = getattr(e, "pedidos", 1)
                log.warning("seguir desde el edicto: el PJ no respondió: %s",
                            type(e).__name__)
                datos = {}
        estado = datos.get("estado")
        if bot_sesion.estado_reserva(estado):
            return (textos.EDICTOS_SEGUIR_NO_TITULO,
                    textos.EDICTOS_SEGUIR_RESERVA.format(iue=iue), 200, pedidos)
        if estado and not bot_sesion.estado_ok(estado):
            return (textos.EDICTOS_SEGUIR_NO_TITULO,
                    textos.EDICTOS_SEGUIR_NO_ENCONTRADO.format(iue=iue), 200, pedidos)
        if not bot_sesion.estado_ok(estado):
            datos = {}
        try:
            bot_repo.alta(conn, usuario_id, iue, datos.get("iue") or iue,
                          datos.get("sede"), textos.EDICTO_SEGUIR_CONSTANCIA,
                          datos.get("ultimo_mov_at"), datos.get("movimientos"))
        except psycopg.errors.CheckViolation:
            # El trigger del tope es LA AUTORIDAD: la cuenta de arriba puede
            # quedar vieja con dos pedidos a la vez.
            return textos.EDICTOS_SEGUIR_NO_TITULO, tope, 409, pedidos
        return (textos.EDICTOS_SEGUIR_LISTO_TITULO,
                (textos.EDICTOS_SEGUIR_LISTO_CORREO if correo else textos.EDICTOS_SEGUIR_LISTO).format(iue=iue), 200, pedidos)

    @app.get("/b/<token>")
    def baja_confirmar(token):
        """Solo muestra el botón. NO ejecuta.

        Los escáneres de correo corporativo hacen GET a los links del mail, y
        acá una baja accidental es cara: la persona deja de enterarse de su
        propio juicio y no se entera de que dejó de enterarse.
        """
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "baja")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
        # Y debajo, borrar todo: quien se dio de alta por correo no tiene
        # otra forma. Va a una RUTA PROPIA: el POST de /b/<token> es el que
        # manda el cliente de correo con un clic (`List-Unsubscribe-Post`), y
        # colgar de ahí lo irreversible lo dispararía un cliente de correo.
        return render_template("confirmar.html", titulo=textos.BAJA_TITULO,
                               # La baja nombra el expediente que deja de seguir (alias y número). Cuelga del token del correo, y ahí la IUE sí va
                               # (lo que R1 prohíbe es la carátula y que viaje por un canal).
                               cuerpo=textos.BAJA_QUE_EXPEDIENTE.format(alias=fila["alias"], iue=fila["iue"]) + "\n\n" + textos.BAJA_CUERPO,
                               boton=textos.BAJA_BOTON, no=textos.BAJA_NO,
                               accion=f"/b/{token}",
                               otra={"titulo": textos.BORRAR_OFERTA_TITULO,
                                     "cuerpo": textos.BORRAR_OFERTA,
                                     "boton": textos.BORRAR_OFERTA_BOTON,
                                     "accion": f"/b/{token}/borrar"})

    @app.post("/b/<token>/borrar")
    def borrar_pedir(token):
        """NO BORRA: encola el correo que confirma. El enlace de baja no vence, así que lo tiene cualquiera
        con un correo viejo; la confirmación se hace desde la casilla de hoy."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "baja")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            usuario = repo.usuario_de(conn, fila["suscripcion_id"])
            destino = repo.destino_de_correo(conn, usuario)
            if destino is None:
                return _mensaje(textos.BORRAR_SIN_CORREO_TITULO, textos.BORRAR_SIN_CORREO)
            hoy = _ahora().astimezone(politicas.TZ).date()
            if repo.pedidos_de_borrar(conn, usuario, hoy) >= politicas.MAX_PEDIDOS_BORRAR_DIA:
                return _mensaje(textos.BORRAR_TOPE_TITULO, textos.BORRAR_TOPE, 429)
            envio_id = repo.encolar_borrar(conn, fila["suscripcion_id"], destino, hoy)
            metricas.contar(conn, hoy, metricas.BORRAR_PEDIDOS)
            # En el acto: es lo único irreversible y la persona está
            # esperando este correo para seguir.
            _despachar_en_el_acto(conn, [envio_id])
        return _mensaje(textos.BORRAR_PEDIDO_TITULO, textos.BORRAR_PEDIDO)

    @app.get("/borrar/<token>")
    def borrar_confirmar(token):
        """Muestra qué se borra y el botón. NO EJECUTA: un escáner de correo
        que abre el enlace no puede borrarle todo a nadie."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "borrar")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.BORRAR_ENLACE_INVALIDO, 404)
            if _vencido(fila) or fila["usado_at"] is not None:
                return _mensaje(textos.BORRAR_VENCIDO_TITULO, textos.BORRAR_VENCIDO, 410)
        # la confirmación es el título, una frase y los dos botones; sin listas ni avisos de más.
        return render_template("confirmar.html", titulo=textos.BORRAR_TITULO,
                               cuerpo=textos.BORRAR_CUERPO, boton=textos.BORRAR_BOTON,
                               no=textos.BORRAR_NO, no_href=f"/borrar/{token}/no", irreversible=True,
                               accion=f"/borrar/{token}")

    @app.get("/borrar/<token>/no")
    def borrar_no(token):
        """La salida de la confirmación: dice que no se borró nada y no escribe nada. Mira el token porque, si ya se
        borró (en otra pestaña), «tu cuenta sigue como estaba» sería falso: el token se va con la cascada."""
        _limitar(token)
        with _conectar() as conn:
            if repo.resolver(conn, token, "borrar") is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.BORRAR_ENLACE_INVALIDO, 404)
        return _mensaje(textos.BORRAR_NO_HECHO_TITULO, textos.BORRAR_NO_HECHO)

    @app.post("/borrar/<token>")
    def borrar(token):
        """Ejecuta, con la MISMA función que `/borrar_todo` en Telegram: «todo»
        es una sola definición. El token se va con la cascada, así que
        volver a abrir el enlace dice que no existe, que es cierto."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "borrar")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.BORRAR_ENLACE_INVALIDO, 404)
            if _vencido(fila) or fila["usado_at"] is not None:
                return _mensaje(textos.BORRAR_VENCIDO_TITULO, textos.BORRAR_VENCIDO, 410)
            usuario = repo.usuario_de(conn, fila["suscripcion_id"])
            bot_repo.borrar_todo(conn, usuario)
            metricas.contar(conn, _ahora().astimezone(politicas.TZ).date(),
                            metricas.BORRADOS_CORREO)
        return _mensaje(textos.BORRAR_HECHO_TITULO, textos.BORRAR_HECHO)

    @app.post("/b/<token>")
    def baja(token):
        """Ejecuta. Es el mismo POST que manda `List-Unsubscribe-Post`, así que
        desde el cliente de mail la baja sigue siendo un clic."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "baja")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            repo.dar_de_baja(conn, fila["suscripcion_id"])
            repo.marcar_usado(conn, token)
            from datetime import datetime
            metricas.contar(conn, datetime.now(politicas.TZ).date(),
                            metricas.BAJAS_LINK)
            solo_correo = (politicas.ALTA_WEB_ACTIVA and fila.get("usuario_id") is not None
                           and _solo_correo(conn, fila["usuario_id"]))
        cuerpo = textos.BAJA_HECHA_EXPEDIENTE.format(iue=fila["iue"]) + "\n\n" + (
            textos.BAJA_HECHA_CORREO if solo_correo else textos.BAJA_HECHA)
        # «Volver a seguirlo» ahí mismo, solo si hay una cuenta a la que reactivarle la suscripción.
        extra = ((f"/b/{token}/volver", textos.BAJA_VOLVER_BOTON) if fila.get("usuario_id") is not None else None)
        return _mensaje(textos.BAJA_HECHA_TITULO, cuerpo, accion_extra=extra)

    @app.post("/b/<token>/volver")
    def baja_volver(token):
        """Deshace la baja de recién desde la misma página: reactiva ESA suscripción de la cuenta del token, con el tope de siempre
        y un consentimiento nuevo (los avisos cuentan desde ahora). El token de baja no vence, así que no se mira el vencimiento."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "baja")
            if fila is None or fila.get("usuario_id") is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if len(repo.expedientes_de_la_cuenta(conn, fila["usuario_id"])) >= politicas.TOPE_EXPEDIENTES:
                return _mensaje(textos.BAJA_HECHA_TITULO, textos.BAJA_VOLVER_NO, 409)
            alias = repo.volver_a_seguir(conn, fila["usuario_id"], fila["suscripcion_id"])
        if not alias:
            return _mensaje(textos.BAJA_HECHA_TITULO, textos.BAJA_VOLVER_NO, 409)
        return _mensaje(textos.BAJA_VOLVER_BOTON, textos.BAJA_VOLVER_HECHO.format(iue=fila["iue"]))

    # --------------------------------------------------------------- Seguir
    @app.get("/ev/<token>")
    def nombre_confirmar(token):
        """La pregunta anual de un nombre buscado. El GET solo muestra el botón: que un antivirus abra el enlace no puede renovar la búsqueda."""
        _limitar(token)
        with _conectar() as conn:
            alias = repo.nombre_a_confirmar(conn, token)
        if alias is None:
            return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
        return render_template("confirmar.html", titulo=textos.CONFIRMAR_NOMBRE_TITULO,
                               cuerpo=textos.CONFIRMAR_NOMBRE_CUERPO.format(alias=alias), boton=textos.CONFIRMAR_NOMBRE_BOTON,
                               no=textos.CONFIRMAR_NOMBRE_NO, accion=f"/ev/{token}")

    @app.post("/ev/<token>")
    def nombre_confirmado(token):
        _limitar(token)
        with _conectar() as conn:
            if not repo.confirmar_nombre(conn, token):
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
        return _mensaje(textos.CONFIRMAR_NOMBRE_HECHO_TITULO, textos.CONFIRMAR_NOMBRE_HECHO)

    @app.route("/s/<token>", methods=["GET", "POST"])
    def seguir(token):
        """Acá el GET sí ejecuta, al revés que la baja, porque la dirección de
        la falla es la opuesta: si un escáner lo dispara, el resultado es
        seguir avisando, que es lo seguro."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "seguir")
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return _mensaje(textos.SEGUIR_VENCIDO_TITULO, textos.SEGUIR_VENCIDO, 410)
            # De un solo uso, pero si un prefetch lo consumió la acción que
            # ejecutó es la que la persona quería: se muestra el resultado.
            if fila["usado_at"] is None:
                repo.mantener_activa(conn, fila["suscripcion_id"])
                repo.marcar_usado(conn, token)
        return _mensaje(textos.SEGUIR_HECHO_TITULO, textos.SEGUIR_HECHO)

    def _limitar_alta():
        if not por_ip_alta.permite(request.remote_addr or "?"):
            abort(429)

    app.register_blueprint(alta.crear_blueprint(
        _conectar, sesion, transporte, app.config["REMITENTE"],
        app.config["BASE_URL"], _limitar_alta, _mensaje))

    # El formulario de contacto. Su propio límite por conexión por hora (no comparte el cupo del alta).
    por_ip_contacto = Limite(CONTACTOS_POR_IP_HORA, VENTANA_HORA_SEG)

    def _limitar_contacto():
        if not por_ip_contacto.permite(request.remote_addr or "?"):
            abort(429)

    app.register_blueprint(contacto.crear_blueprint(
        _conectar, transporte, app.config["REMITENTE"], _limitar_contacto, _mensaje))

    # Rebotes y quejas que SES avisa después de mandar (`web/ses.py`). El tema
    # de SNS va en configuración y no se adivina: sin él el endpoint no
    # procesa nada y lo dice en el log, en vez de aceptar eventos de cualquier
    # tema.
    app.register_blueprint(ses.crear_blueprint(
        _conectar, os.environ.get("SES_SNS_TOPIC_ARN", "")))

    @app.errorhandler(404)
    @app.errorhandler(405)
    def pagina_de_error(e):
        """404 y 405 con la página de expe (marca, título, salida) y no la de Flask. Lo que entra a estas rutas no lleva token ni datos: la dirección que falló no se repite."""
        # Debajo del título, las dos formas de empezar, con las mismas llaves que las puertas de la portada: sin
        # un canal prendido no se ofrece ninguna, y sin `EDICTOS_ACTIVO`, la de edictos no.
        hay_medio = politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO
        salidas = []
        if hay_medio:
            salidas.append(("/alta", textos.NO_ENCONTRADA_EXPEDIENTE))
            if politicas.EDICTOS_ACTIVO:
                salidas.append(("/edictos/alta", textos.NO_ENCONTRADA_EDICTO))
        return render_template("no_encontrada.html", textos=textos, token=None, salidas=salidas), e.code

    def _mirar_enlace(zona, token):
        """Para las páginas públicas abiertas desde adentro: si el enlace sirve y a dónde lleva «Inicio». Uno vencido no
        sirve: «Inicio» desde un edicto arma la entrada a la cuenta."""
        # El tope amplio: leer la ayuda no le gasta a la persona las aperturas de su expediente.
        _limitar(token, continuacion=True)
        with _conectar() as conn:
            if zona == "m":
                fila = repo.cuenta_token(conn, token)
                sirve = not _vencido(fila) if fila else repo.compartir_usuario(conn, token) is not None
                return sirve, f"/m/{token}"
            fila = repo.resolver(conn, token, "vista") if zona == "v" else repo.edicto_token(conn, token)
            if fila is None or _vencido(fila):
                return False, None
            if zona == "v":
                return True, f"/v/{token}/cuenta" if fila.get("usuario_id") is not None else None
            return True, _inicio_desde_edicto(conn, fila)

    adentro.registrar(app, [v[0] for v in PAGINAS_PUBLICAS.values()], _mirar_enlace)

    @app.errorhandler(500)
    def algo_fallo(e):
        return _mensaje(textos.ERROR_500_TITULO, textos.ERROR_500, 500)

    @app.errorhandler(429)
    def demasiadas(e):
        # Se compara contra nuestro texto y no se lee `description` a ciegas:
        # Flask le pone una descripción propia a todo 429, así que un `or` daría
        # la frase en inglés de la librería.
        propio = getattr(e, "description", None)
        cuerpo = (textos.DEMASIADAS_APERTURAS if propio == textos.DEMASIADAS_APERTURAS
                  else textos.DEMASIADOS_PEDIDOS)
        return _mensaje(textos.DEMASIADOS_PEDIDOS_TITULO, cuerpo, 429)

    return app


# El nivel del log, igual que en los otros procesos. Acá no hay `main`:
# la app la levanta gunicorn importando este módulo, y sin esta llamada
# Python deja pasar solo WARNING para arriba. Así se perdería, sin ningún
# error, la línea "suscripción de SNS confirmada" y todo `log.info` de la
# web. Va dentro de la misma condición que crear la app, para no tocar el
# log de los tests.
if os.environ.get("DATABASE_URL"):
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

# Una dirección local no llega a una persona (`enlaces.py`): la web
# arma los enlaces del correo de verificación y de la renovación. Sin `main`,
# el control va acá, donde gunicorn importa el módulo.
if os.environ.get("DATABASE_URL"):
    _motivo = enlaces.revisar_base_url()
    if _motivo:
        raise SystemExit(_motivo)

# Y el esquema también es configuración (`esquema.py`): a una base de prueba
# a la que le falta una migración, la web le daría 500 en la página del
# expediente, sin nada que nombre el esquema. Acá muere con el nombre de
# la que falta; en producción avisa en el log y arranca.
if os.environ.get("DATABASE_URL"):
    _motivo = esquema.revisar_al_arrancar()
    if _motivo:
        raise SystemExit(_motivo)

app = crear_app() if os.environ.get("DATABASE_URL") else None
