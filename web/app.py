#!/usr/bin/env python3
"""
La aplicación web de expe: `crear_app` arma la app Flask y registra las rutas de la portada, el alta,
la página de detalle de cada expediente y de cada resolución, los edictos, las preguntas frecuentes y
las páginas públicas.

Es pública por diseño: alguien sin abogado no se va a crear una cuenta. Pero
el token abre la carátula y el texto del decreto, así que se trata como
credencial y no como identificador.

El texto del decreto se trae en vivo del PJ en cada carga y no se escribe en
ningún lado (R2).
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
import tempfile
import threading
import time
import types
from collections import defaultdict, deque

import psycopg
import requests
from urllib.parse import quote, urlsplit, urlunsplit
from flask import Flask, Response, abort, jsonify, redirect, render_template, request,\
    send_from_directory

import actividad
import anomalia
import audiencia_decreto
import audiencias_db
import archivo_edictos
import calendario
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
from bot import comandos
from bot import repositorio as bot_repo
from bot import sesion as bot_sesion
from worker import reglas
from sender import envio as sender_envio
from sender import transporte as mod_transporte
from worker import chequeo
from web import alta
from web import contacto
from web import ses
from web import decreto as mod_decreto
from web import glosario
from web import repositorio as repo

log = logging.getLogger("web")

# Un número de expediente suelto dentro de un texto (`sin_cortar_iue`): la forma que escribe la web, sin espacios.
RE_IUE_SUELTA = re.compile(r"\b\d{1,4}-\d{1,6}/\d{4}\b")

# Qué páginas puede indexar un buscador: lista blanca por endpoint, y todo lo
# demás queda fuera. Con lista negra una ruta nueva nacería indexable, y un token
# podría salir en una búsqueda; con lista blanca, lo peor es que una página pública
# no se indexe, que se ve. Son endpoints y no rutas porque `/faqs` y
# `/v/<token>/faqs` muestran el mismo texto y la segunda lleva una credencial.
# `/salud` es de operación, y `/alta` redirige: una URL que redirige no entra.
# Las tres páginas que contestan lo que la gente busca: la ruta y los textos de
# cada una salen de acá (ruta, título, descripción, respuesta, secciones, fuentes).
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
INDEXABLES = frozenset({"portada", "faqs", "privacidad", "terminos", *PAGINAS_PUBLICAS})


def paginas_indexables():
    """Título y descripción de cada página indexable, por endpoint. Una sola tabla para las metas de cada página y para
    `llms.txt`: con dos, lo que lee un buscador y lo que lee un asistente se separarían sin que nadie lo note."""
    return {"portada": (textos.NOMBRE, textos.PORTADA_DESCRIPCION),
            "faqs": (textos.TITULO_QUE_ES, textos.FAQS_DESCRIPCION),
            "privacidad": (textos.PAGINA_PRIVACIDAD_TITULO, textos.PAGINA_PRIVACIDAD_DESCRIPCION),
            "terminos": (textos.PAGINA_TERMINOS_TITULO, textos.PAGINA_TERMINOS_DESCRIPCION),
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
    """La FAQ de `/faqs` como FAQPage de schema.org, lista para un <script>.

    Sale de `textos.FAQ` y de ningún otro lado. Buscadores y asistentes leen
    esto en vez de la página, así que si lo escribiéramos aparte, lo que ven
    las máquinas y lo que ve la persona podrían decir cosas distintas sin que
    nadie lo note: las dos versiones se leen bien.

    Todo `<` va escapado como `\\u003c`, que sigue siendo JSON válido. Sin
    eso, una respuesta que algún día diga `</script>` cierra la etiqueta y lo
    que sigue se interpreta como HTML.
    """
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
    """La IP de quien pide, detrás de nginx.

    Nginx le pasa los pedidos a gunicorn desde `127.0.0.1`, así que
    `REMOTE_ADDR` es siempre la del proxy: sin esto, todos los límites "por ip"
    serían uno solo para todo el mundo, y un programa solo dejaría sin alta a
    todos (contra la automatización).

    `X-Real-IP` se toma SOLO si el pedido llega desde la propia máquina. Nginx
    pisa esa cabecera con la IP real (`despliegue/nginx/expe.conf`), y un
    pedido que llega directo no puede inventarse una IP mandándola. No es
    `ProxyFix`: ese confía en la cabecera venga de donde venga, y dependería
    de una configuración para no activarlo fuera del servidor.
    """

    LOCALES = frozenset({"127.0.0.1", "::1"})

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        real = (environ.get("HTTP_X_REAL_IP") or "").strip()
        if real and environ.get("REMOTE_ADDR") in self.LOCALES:
            environ["REMOTE_ADDR"] = real
        return self.app(environ, start_response)


def hallados_hoy(edictos, hoy):
    """Los edictos que encontramos HOY: los que encienden la banda de la ficha.

    La banda dice «Hoy
    encontramos» y se enciende por el día en que LO ENCONTRAMOS (`hallado`, el
    `creado_at` del aviso) y no por el día en que el edicto salió: un edicto
    publicado antes y hallado hoy por la búsqueda hacia atrás la enciende hoy. UNA
    sola definición para la página del expediente y la de una resolución:
    el filtro escrito dos veces haría que un test mire solo una.
    """
    return [e for e in edictos if e["hallado"] == hoy]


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
# la persona hace —una pregunta— y no los pedidos HTTP: el primero pasa por el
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
# se le pide al Poder Judicial —un sondeo no consulta—: eso lo acotan el tope por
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
    """Una lectura del archivo a la vez en todo el servidor.

    Un semáforo por proceso no alcanza, porque hay dos workers: cada sondeo que
    cae en el otro arrancaría su propia lectura, y dos extracciones juntas se
    pisan en un servidor chico (y se pasan del plazo de la página).

    El cerrojo es un `flock` sobre un archivo VACÍO: no guarda nada de lo
    leído (R2, R8), solo ordena. Si el archivo no se puede abrir, queda el
    semáforo del proceso: el cerrojo no puede romper la
    página. `EXPE_LOCK_LECTURA` existe para que los tests no compartan archivo.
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
              remitente=None, base_url=None, ahora=None, llano_cliente=None):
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
                                                  enlace=_enlace_resolucion(token, a.get("decreto")) if token else None)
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
    # El título del día en la página lleva DOS PUNTOS cuando hay decreto:
    # abajo va el texto, y los dos puntos abren lo que sigue.
    app.jinja_env.globals["titulo_pagina"] = dias.titulo_pagina
    # El plazo del respaldo de CSS de la página del edicto: el mismo del
    # script, de una sola constante, y en `static/base.css`.
    app.jinja_env.globals["espera_pagina_edicto"] = politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO
    app.jinja_env.globals["sondeo_pj"] = politicas.SEGUNDOS_MAXIMO_SONDEO_PJ

    @app.context_processor
    def cuando():
        """La hora en que se armó la página, para todas las plantillas.

        Dice cuándo se armó esta página, que no es cuándo vimos el expediente: el
        texto del decreto se trae en vivo y la lista de movimientos sale de
        nuestra base y puede ser de ayer. Por eso las dos marcas van separadas:
        esta, y `visto` al lado de los movimientos. Sin ella, quien deja la
        pestaña abierta dos días no tiene cómo saber que mira algo viejo.

        Es del reloj de Montevideo, no del server.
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
        """La dirección del expediente en el sistema del Poder Judicial, para
        entrar directo: sirve a quien no puede seguirlo en nuestro sistema por
        ya seguir tres expedientes.

        Esa consulta acepta GET, verificado con una IUE inventada:
        con los tres campos en la dirección contesta que no se encuentra —o sea
        que la procesó—, y sin ellos devuelve el formulario vacío. None si la
        IUE no tiene la forma esperada.
        """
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
        """Texto de `textos.py` a HTML, respetando los párrafos.

        Los textos están escritos con corte duro a los ~70 caracteres porque
        el mail es de ancho fijo. En HTML ese corte no significa nada: con
        `white-space: pre-wrap` la frase se parte donde terminaba la línea del
        mail y no donde termina la columna, y queda "para saber qué / pasos
        siguen".

        Es el mismo problema que `reflow` resuelve para Telegram, y la misma
        respuesta: **el ancho es del medio, no del texto**. Las
        líneas en blanco sí son del texto y separan párrafos, así que esas se
        respetan.
        """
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
        """Los enlaces adentro de un texto («Probalo acá»), después de
        escapar: lo que se convierte ya no puede traer HTML, y solo pasa a
        enlace la forma `[texto](https://…)` de `textos.enlace`.

        **Solo hacia los sitios propios.** Este filtro corre también sobre
        lo que alguien escribió y se insertó con `.format` (un nombre, un correo): quien escriba
        `[Seguí acá](https://sitio-falso.example)` como nombre vería, en la página «Listo» de
        expe.com.uy, un enlace a su sitio dentro del dominio en el que confía quien lo recibe
        (phishing para gente que a veces lee con lector de pantalla). Una forma `[x](url)` cuyo
        sitio no es uno de `textos.HOSTS_DE_ENLACES_PROPIOS` (ni el de `BASE_URL`) queda como texto.
        La única dirección de afuera que pasa es `politicas.CODIGO_URL` exacta, la del repositorio
        (la sección del código de /terminos): el sitio entero no, porque cualquiera tiene un repo ahí."""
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
    # Si no se inyecta, se arma el de producción. Se arma al construir la app
    # y no al mandar el primer mail.
    # Pero no se muere la web por eso. El único mail que manda este proceso es
    # el de verificación del alta; la página de detalle, que es donde alguien
    # está leyendo la resolución de su juicio, no manda ninguno. Tirar abajo
    # el servidor entero porque el correo no está configurado deja sin leer a
    # todos los que ya están dados de alta, que es un daño mayor que el que
    # evita.
    # Lo que no se hace es seguir como si nada: queda un transporte que falla
    # siempre y en ERROR, así que el alta no acepta en silencio.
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
            "index, follow" if request.endpoint in INDEXABLES
            else "noindex, nofollow")
        # Carátula, decreto, fragmento o token: no se guarda en ningún caché,
        # en ninguna página. Lo único que se guarda son las hojas y los scripts
        # pedidos con su huella, que son iguales para todo el mundo.
        resp.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if getattr(resp, "se_guarda", False)
            else "no-store, max-age=0")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        # `Frame-ancestors 'none'`: nadie puede meter
        # estas páginas en un iframe. **Reemplaza a `X-Frame-Options`**, que es
        # la cabecera vieja para lo mismo: con las dos, dos lugares dicen una
        # política y el día que alguien cambie una sola el sitio sirve dos.
        # La CSP gana en todo navegador que entienda las dos.
        # **El riesgo que tapa es chico acá, dicho para no exagerarlo**: para
        # enmarcar una de estas páginas hay que conocer su URL, o sea el token,
        # y quien lo tiene no necesita el iframe. Entra igual porque es una
        # línea y porque el día que haya una página sin token —la portada ya lo
        # es— el argumento no vale.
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
                    llano_activo and request.endpoint in ("vista", "vista_actual", "un_decreto", "explicacion")):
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
            for g in guardadas:
                if g["uid"] in ya_vistas:
                    continue
                if g["hora"] is not None:
                    request.environ["expe.casillas"] = True
                salida.append({**g, "decreto": None, "frase": textos.audiencia_frase(g), "con_hora": g["hora"] is not None,
                               **textos.audiencia_renglones(g), "cuando": textos.audiencia_corta(g),
                               "en_persona": False, **_avisos_de_la_caja(g, fila)})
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
                return {"avisos_pedidos": audiencias_db.avisos_pedidos(conn, g["id"], fila["suscripcion_id"])}
        except Exception as e:
            log.warning("avisos de la audiencia no disponibles: %s", type(e).__name__)
            return {"avisos_pedidos": []}

    def _mensaje(titulo, cuerpo, codigo=200, token=None, instalar=False, volver_texto=None, salidas=(),
                 reintentar=None, reenviar=None, reenviar_a=None, aviso=None,
                 sin_documento=None, cuenta=None, otro_intento=None, primera_vez=False, accion_extra=None):
        # `sin_documento`: la ficha del edicto cuyo documento no se pudo traer; reemplaza a `cuerpo` por el bloque de
        # «no pudimos consultar» de la página del edicto, que arma el enlace.
        # `reenviar`: los campos de «Volver a mandar el correo»; `aviso`: lo que pasó con ese pedido, anunciado como estado.
        # `volver_texto`: el rótulo del botón de volver cuando no es «Volver al expediente» (el recordatorio).
        # `reintentar`: los campos del formulario que se manda otra vez con «Probar de nuevo» (el correo que no salió).
        return render_template("mensaje.html", titulo=titulo, cuerpo=cuerpo, volver_texto=volver_texto,
                               textos=textos, token=token, instalar=instalar, reenviar=reenviar, reenviar_a=reenviar_a, aviso=aviso,
                               salidas=salidas, reintentar=reintentar, sin_documento=sin_documento,
                               estados=resultado_edictos, cuenta=cuenta, otro_intento=otro_intento, primera_vez=primera_vez,
                               accion_extra=accion_extra), codigo

    def _estado_del_nombre(estado, solo_busqueda):
        """Los renglones de la caja de un nombre buscado. «No lo encontramos» solo sale si la búsqueda hacia atrás se hizo
        y no quedan días sin leer."""
        if not estado:
            return {"ver": None, "hallado": None, "renglones": []}
        renglones, hallado = [], None
        if estado["token"]:
            hallado = textos.CUENTA_EDICTO_HALLADO.format(fecha=fechas.corta(estado["hallado_at"].astimezone(politicas.TZ)))
        elif estado["rastreo_hecho_at"] and not estado["sin_leer"]:
            desde = estado["nombre_desde"]
            renglones.append(textos.CUENTA_EDICTO_NADA_DESDE.format(fecha=fechas.corta(desde)) if desde
                             else textos.CUENTA_EDICTO_NADA.format(dias=politicas.DIAS_NOMBRE_EDICTOS))
        if not solo_busqueda:
            renglones.append(textos.CUENTA_EDICTO_DESDE.format(
                fecha=fechas.corta(estado["activado_at"].astimezone(politicas.TZ))))
            # La última vez: la de la tanda de cada noche o, si todavía no pasó ninguna, la de la búsqueda hacia atrás.
            ultima = max(filter(None, (estado.get("revisado_at"), estado["rastreo_hecho_at"])), default=None)
            renglones.append(textos.CUENTA_EDICTO_TODOS_LOS_DIAS if ultima is None else
                             textos.CUENTA_EDICTO_ULTIMA.format(fecha=fechas.corta(ultima.astimezone(politicas.TZ)),
                                                                hora=f"{ultima.astimezone(politicas.TZ):%H:%M}"))
        return {"ver": f"/e/{estado['token']}" if estado["token"] else None, "hallado": hallado, "renglones": renglones}

    def _vencido(fila):
        return fila["vence_at"] is not None and fila["vence_at"] < _ahora()

    def _habiles_desde(conn, ubicacion, sede=None):
        """Días hábiles desde el último movimiento hasta hoy, o None.

        NO son días de plazo, y `calendario.py` explica por qué no van a
        serlo: el WS no dice si hay un plazo ni de quién es, así que contar
        hacia adelante sería inventar. Esto solo dice hace cuánto que el
        expediente está donde está.

        DEVUELVE None si no se puede afirmar, y son dos condiciones, no una:
        el calendario tiene que estar vigente Y no puede haber una anomalía
        abierta. La primera cubre el calendario viejo; la segunda, el
        calendario completo pero equivocado, que es lo que pasa cuando la
        Corte declara una feria extraordinaria.

        Preferimos no mostrar el número antes que mostrarlo mal: la persona
        lee "hace 4 días hábiles" y decide si su juicio está parado.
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
        """Despacha YA los envíos que la persona acaba de pedir.

        DESPUÉS de encolarlos, con la misma conexión: es autocommit, como la que
        usa el sender, así que `enviando` queda escrito antes de llamar al
        proveedor. **nunca rompe la página**: lo que se pidió ya está en la cola,
        así que si esto falla el sender lo manda en su corrida y la persona ve lo
        mismo. Solo el correo, que es el transporte que esta app arma: lo de otro
        canal queda para el sender.
        """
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
        """La pantalla de «enviado» con «Volver a mandar el correo», que repite el mismo POST marcado como reenvío."""
        if aviso is None and request.form.get("reenvio"):
            aviso = textos.ALTA_REENVIADO
        return _mensaje(titulo, cuerpo, codigo, token=token, reenviar=(("reenvio", "1"),), reenviar_a=request.path, aviso=aviso)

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

    def _render_detalle(fila, movs, volver, ver_completo, desde=0, lote=None, todo=False, explicar=None):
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
                                             _audiencia_del_decreto(res, fila, jornada.fecha, nro),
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
        return render_template(
            "detalle.html", sus=fila, dias=vistas, terminos=terminos, caratula=caratula,
            ubicacion=ubicacion, coletilla=coletilla, juzgado=juzgado, audiencias_aparte=audiencias_aparte,
            paso=paso, paso_oficinas=dias.frase_paso(paso[0]) if paso else "",
            lo_nuevo=lo_nuevo, recorridos=recorridos,
            atrasado=textos.sin_consultar_desde(cuando, bool(fila.get("activa"))) if atrasado else "",
            consultado=textos.consultado_al_pie(cuando),
            mirar_pj=bool(cuando),
            desaparecido=(textos.desaparecido_desde(fila.get("estado_avisado_at")) if desaparecido else ""),
            # Los edictos encontrados hoy: la banda de la ficha sale solo el día
            # del hallazgo (la fecha del hallazgo, no la de la primera publicación;
            # ver `hallados_hoy`), sin una marca guardada que haya que apagar.
            edictos_hoy=hallados_hoy(edictos, _ahora().date()),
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
        """El mismo chequeo del worker, para una lectura que alguien pidió.

        Idéntico al del bot y por el mismo motivo: la página trae el TEXTO
        del decreto en vivo, y sin esto la lista de movimientos de nuestra base
        mostraría la resolución de hoy sobre un listado de ayer, con la línea
        de "ahora está en" corrida un día.

        `penalizar=False` y timeout corto: hay alguien esperando y un PJ caído
        no puede subir `fallos`, que es exponencial.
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
        """Devuelve (fila, respuesta_de_error). Una de las dos es None.

        Y antes de devolverla, va a buscar al PJ. Pasa por acá toda página que
        se abre con un token, o sea toda lectura que una persona pidió: es el
        mismo punto único que `enviar` para el reflow de Telegram. Las dos
        guardas viven en otro lado —el piso de tiempo en el repositorio, el
        fallo tragado en `sesion.refrescar`— así que acá no se decide nada.
        """
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "vista")
            if fila is None:
                return None, _mensaje(textos.LINK_INVALIDO_TITULO,
                                      textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return None, (render_template(
                    "confirmar.html", titulo=textos.LINK_VENCIDO_TITULO,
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
        """Lo que se le PIDE a un robot. Lo que se le IMPONE es la cabecera.

        Van juntos a propósito y no es redundancia: `robots.txt` evita que un
        buscador pierda tiempo pidiendo páginas con token, y la cabecera es lo
        que decide qué se indexa aunque el robot no haya leído este archivo.
        Un `Disallow` acá NO es una protección: es una cortesía.

        La línea `Sitemap` tiene que ser una dirección completa, por eso el
        archivo se arma con `BASE_URL` y no es un texto fijo.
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
        indexable_ = request.endpoint in INDEXABLES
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

    def _pagina_publica(titulo, respuesta, secciones, fuentes, documento=False, buscar_edictos=False,
                       revisada=textos.PAGINA_REVISADA_EL):
        def vista():
            return render_template(
                "pagina_publica.html", textos=textos, token=None,
                titulo=titulo, respuesta=respuesta, secciones=secciones,
                fuentes=fuentes, documento=documento, revisada=revisada,
                buscar=_botones_buscar_edictos() if buscar_edictos else None)
        return vista

    for _endpoint, (_ruta, _t, _d, _r, _s, _f) in PAGINAS_PUBLICAS.items():
        # «Sobre expe» se lee entera, como privacidad y términos, y lleva su misma forma de documento.
        app.add_url_rule(_ruta, _endpoint, _pagina_publica(_t, _r, _s, _f, documento=_endpoint == "sobre_expe",
                                                           buscar_edictos=_endpoint == "edictos_info",
                                                           revisada=textos.PAGINA_SOBRE_REVISADA_EL if _endpoint == "sobre_expe"
                                                           else textos.PAGINA_REVISADA_EL))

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

    def _volver_a_la_cuenta():
        """«Volver a tus expedientes» si se llegó desde esa página, según el Referer del propio sitio (la cuenta no viaja en
        la dirección del expediente: es una credencial). No se guarda ni se loguea. Si no, None."""
        origen = urlsplit(request.headers.get("Referer") or "")
        propios = {request.host, urlsplit(app.config.get("BASE_URL") or "").netloc} - {""}
        if origen.netloc not in propios or not re.fullmatch(r"/m/[A-Za-z0-9_-]+", origen.path):
            return None
        return {"href": origen.path, "texto": textos.CUENTA_VOLVER}

    @app.get("/faqs")
    def faqs():
        """Qué es expe y qué no puede hacer.

        SIN TOKEN: no habla de ningún expediente, así que no hay nada que
        proteger.

        Existe para que las limitaciones se expliquen con espacio, en vez de
        repetirlas en cada pantalla. El pie de la página de detalle enlaza
        acá desde el nombre: ahí la persona acaba de leer una resolución sobre
        su vida y no es el momento de contarle de qué se trata el proyecto.

        El texto sale de `textos.FAQ`, la misma constante que usa el comando
        `QUE ES` del bot y el JSON-LD de la página. Tres copias dirían cosas
        distintas dentro de un año, y son justo las frases donde eso importa.
        """
        return render_template("que_es.html", textos=textos, token=None,
                               todas=request.args.get("todas") == "1",
                               abrir=textos.PREGUNTAS_QUE_SE_ABREN.get(request.args.get("abrir", "")))

    @app.get("/v/<token>/faqs")
    def faqs_con_vuelta(token):
        """La misma página, pero sabiendo a dónde volver.

        El token va en el PATH y no en un parámetro, igual que en el resto del
        sistema: una credencial en el query string se filtra por más lugares
        (referrer, logs de proxies) y acá no aporta nada.

        No se valida el token: esta página no muestra nada del expediente. Si
        estuviera vencido, el enlace de vuelta lleva a la pantalla que explica
        cómo pedir uno nuevo, que es exactamente lo que corresponde.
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
                return render_template("confirmar.html", titulo=textos.LINK_VENCIDO_TITULO, cuerpo=textos.LINK_VENCIDO,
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
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if _vencido(fila):
                return _cuenta_vencida(conn, fila, token)
            repo.marcar_cuenta_usada(conn, token)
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
                 "error": error if e["suscripcion_id"] == sid_error else None,
                 "alias_pedido": alias_pedido if e["suscripcion_id"] == sid_error else None}
                for e in filas]
            dejados = repo.expedientes_dejados_de_la_cuenta(conn, fila["usuario_id"]) if solapa == "expedientes" else []
            # Los nombres que busca en los edictos. Esta página es la de la persona y solo se abre con su enlace: acá sí
            # se le muestra su propio nombre (a ella, nunca en una lista ni en un aviso). Sin alias propio, el nombre
            # hace de título. Cambiarlos o sumar otro: la página de edictos que ya existe, con el enlace de vista de su
            # primer expediente (de ahí sale la cuenta).
            vigilados = []
            enlace_edictos = None
            # «Borrar todo» no depende de que la puerta de edictos esté abierta.
            tiene_nombres = solapa == "configuracion" and bool(bot_repo.nombres_vigilados(conn, fila["usuario_id"]))
            puerta_edictos = _puerta_nombre()
            if puerta_edictos:
                for v in bot_repo.nombres_vigilados(conn, fila["usuario_id"]):
                    entero = bot_repo.nombre_vigilado(conn, fila["usuario_id"], v["id"]) if solapa == "edictos" else None
                    propio = not bot_repo.es_alias_automatico(v["alias"])
                    nombre = f"{entero['nombres'].strip()} {entero['apellidos'].strip()}" if entero else ""
                    estado = bot_repo.estado_vigilado(conn, fila["usuario_id"], v["id"]) if solapa == "edictos" else None
                    vigilados.append({**_estado_del_nombre(estado, v["solo_busqueda"]),
                                      "id": v["id"], "alias": v["alias"] if propio else "", "nombre": nombre,
                                      "alias_actual": v["alias"], "solo_busqueda": v["solo_busqueda"]})
                if expedientes:
                    enlace_edictos = expedientes[0]["enlace"] + "/buscar-nombre"
                elif politicas.ALTA_WEB_ACTIVA:
                    # Sin expedientes no hay enlace de vista: el alta de edictos, que confirma por correo a la misma cuenta.
                    enlace_edictos = "/edictos/alta"
        enlace_nuevo = por_correo_nuevo = None
        if recibo is None and request.args.get("nuevo") == "1":
            recibo = textos.CUENTA_ENLACE_NUEVO_HECHO
            enlace_nuevo = f"{_base()}/m/{token}"
            por_correo_nuevo = request.args.get("correo") == "1"
        return render_template("cuenta.html", textos=textos, enlace_nuevo=enlace_nuevo, por_correo_nuevo=por_correo_nuevo, expedientes=expedientes, token=None, cuenta=token,
                               solapa=solapa, puerta_edictos=puerta_edictos,
                               recibo=recibo, dejados=dejados,
                               lo_que_avisa=reglas.lo_que_avisa(reglas.MENOS), max_alias=politicas.MAX_ALIAS,
                               tope=politicas.TOPE_EXPEDIENTES, vigilados=vigilados, tiene_nombres=tiene_nombres, enlace_edictos=enlace_edictos, puede_otro_nombre=len(vigilados) < politicas.MAX_NOMBRES_VIGILADOS, max_nombres=politicas.MAX_NOMBRES_VIGILADOS,
                               puerta_alta=politicas.ALTA_WEB_ACTIVA or politicas.BOT_PUBLICO), (409 if error else 200)

    def _cuenta_vencida(conn, fila, token):
        """El enlace de cuenta vencido. Con algún expediente activo ofrece «Mandame un enlace nuevo»; sin ninguno no
        hay a quién mandarle, y queda el texto solo. No muestra nada de la cuenta: ni alias, ni número, ni dirección."""
        if not repo.expedientes_de_la_cuenta(conn, fila["usuario_id"]):
            return _mensaje(textos.CUENTA_VENCIDA_TITULO,
                            textos.CUENTA_VENCIDA + "\n\n" + textos.CUENTA_VENCIDA_TELEGRAM, 410)
        return render_template(
            "confirmar.html", titulo=textos.CUENTA_VENCIDA_TITULO,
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

    @app.get("/mis-expedientes")
    def mis_expedientes():
        """Cómo llegar por primera vez al enlace de «Tus expedientes»: se pide con el correo y llega por correo."""
        return render_template("mis_expedientes.html", textos=textos, error=None, email="")

    @app.post("/mis-expedientes")
    def mis_expedientes_pedir():
        """Manda el enlace de la cuenta al correo escrito, si sigue algún expediente. Responde lo MISMO exista o no: la
        página no confirma de quién es un correo. Reusa el envío del enlace nuevo, con sus topes."""
        if not por_ip_renovacion.permite(request.remote_addr or "?"):
            abort(429)
        email = (request.form.get("email") or "").strip().lower()
        if not alta.RE_EMAIL.match(email) or len(email) > 254:
            return render_template("mis_expedientes.html", textos=textos, error=textos.MIS_EXPEDIENTES_ERROR,
                                   email=email), 400
        # Manda un correo a la dirección escrita: pasa por la misma prueba de trabajo que el alta.
        sin_prueba = alta.motivo_de_la_prueba(_conectar, request.form, _ahora())
        if sin_prueba:
            return render_template("mis_expedientes.html", textos=textos, error=sin_prueba, email=email), 400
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
        enlace = f"{_base()}/m/{bot_repo.token_de_cuenta(conn, usuario_id, None)}"
        try:
            enviado = transporte.enviar(mod_transporte.armar_mensaje_simple(
                app.config["REMITENTE"], email, textos.ASUNTO_ENTRAR, textos.CUERPO_ENTRAR.format(link=enlace)))
        except Exception as e:
            errores.loguear(log, "no se pudo mandar el enlace para entrar", e)
            return False
        return bool(getattr(enviado, "ok", True))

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
        """El nombre corto con el que la persona llama a un nombre buscado. No cambia qué se busca."""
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
                return _mensaje(textos.BORRAR_SIN_CORREO_TITULO, textos.BORRAR_SIN_CORREO)
            hoy = _ahora().astimezone(politicas.TZ).date()
            if repo.pedidos_de_borrar(conn, fila["usuario_id"], hoy) >= politicas.MAX_PEDIDOS_BORRAR_DIA:
                return _mensaje(textos.BORRAR_TOPE_TITULO, textos.BORRAR_TOPE, 429)
            envio_id = repo.encolar_borrar(conn, expedientes[0]["suscripcion_id"], destino, hoy)
            metricas.contar(conn, hoy, metricas.BORRAR_PEDIDOS)
            _despachar_en_el_acto(conn, [envio_id])
        return _mensaje(textos.BORRAR_PEDIDO_TITULO, textos.BORRAR_PEDIDO)

    @app.post("/m/<token>/enlace-nuevo")
    def cuenta_enlace_renovado(token):
        """«Generar un enlace nuevo»: anula todos los enlaces de esta cuenta y abre la página con el nuevo."""
        _limitar(token)
        with _conectar() as conn:
            fila = repo.cuenta_token(conn, token)
            if fila is None or _vencido(fila):
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            bot_repo.anular_enlaces_de_cuenta(conn, fila["usuario_id"])
            nuevo = bot_repo.token_de_cuenta(conn, fila["usuario_id"], None)
            # El enlace nuevo también por correo, si la cuenta tiene uno verificado (con los topes de «Entrar»).
            fila_correo = conn.execute("select valor from destinos where usuario_id = %s and tipo = 'email'"
                                       " and verificado_at is not null and bloqueado_at is null order by id limit 1",
                                       (fila["usuario_id"],)).fetchone()
            por_correo = bool(fila_correo) and _mandar_entrada(conn, fila["usuario_id"], fila_correo[0])
        return redirect(f"/m/{nuevo}/configuracion?nuevo=1" + ("&correo=1" if por_correo else ""), code=303)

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
            return _render_detalle(fila, movs, _volver_a_la_cuenta(), None, desde=desde, explicar=explicar)

        # La página del aviso: la cabecera dice qué es, y la salida nuestra va al
        # pie, que es el único botón lleno.
        # «Ver el expediente completo» solo si hay algo más que lo que ya se ve: si el aviso trae todo lo registrado, el botón
        # llevaba a una página igual y quien lo tocaba creía que no había pasado nada.
        with _conectar() as conn:
            hay_mas = len(repo.movimientos_para_ver(conn, fila["expediente_id"])) > len(movs)
        return _render_detalle(fila, movs, _volver_a_la_cuenta(), f"/v/{token}/actual" if hay_mas else None, desde=desde,
                               lote=movs, explicar=explicar)

    # ------------------------------------------------- Buscar un nombre
    # Quien ya sigue un expediente busca un nombre desde
    # su propio enlace: el token de vista dice de quién es (`usuario_id`), y el
    # canal está probado. Va detrás de las
    # mismas dos puertas que el alta web de edictos: prender la web es la decisión de
    # lanzamiento y se toma aparte.
    def _puerta_nombre():
        return politicas.ALTA_WEB_ACTIVA and politicas.EDICTOS_ACTIVO

    def _nombre_vigilado(conn, usuario_id):
        seg = bot_repo.seguimiento_edictos(conn, usuario_id)
        if not seg:
            return None
        return f"{seg['nombres'].strip()} {seg['apellidos'].strip()}"

    def _vigilar_formulario(token, error=None, apellidos="", nombres="", codigo=200):
        return render_template("vigilar_nombre.html", textos=textos, token=token,
                               error=error, apellidos=apellidos,
                               nombres=nombres), codigo

    def _vigilar_confirmacion(token, apellidos, nombres, aviso, alias="",
                              error_alias=None, codigo=200, usuario_id=None):
        """El nombre a la vista Y la pregunta del alias, en una pantalla.

        El alias va acá y no en el primer formulario: lo que frena el error de
        tipeo es ver el nombre escrito (R8), y meter un campo más en ese paso lo
        tapa. Acá ya se decidió que el nombre está bien.
        """
        # El canal de la cuenta, para que el texto diga por dónde se avisa.
        canal = textos.canal_de_aviso(None)
        if usuario_id is not None:
            with _conectar() as conn:
                canal = textos.canal_de_aviso(repo.tipos_de_destino(conn, usuario_id))
        return render_template(
            "vigilar_nombre_confirmar.html", textos=textos, token=token, canal=canal,
            apellidos=apellidos, nombres=nombres, alias=alias,
            error_alias=error_alias, max_alias=politicas.MAX_ALIAS,
            nombre=f"{nombres} {apellidos}",
            un_solo_apellido=(aviso == edictos.UN_SOLO_APELLIDO)), codigo

    def _vigilar_abrir(token):
        """(fila, error). Mismo token y mismo vencimiento que la página."""
        if not _puerta_nombre():
            abort(404)
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver(conn, token, "vista")
        if fila is None:
            return None, _mensaje(textos.LINK_INVALIDO_TITULO,
                                  textos.LINK_INVALIDO, 404)
        if _vencido(fila):
            return None, (render_template(
                "confirmar.html", titulo=textos.LINK_VENCIDO_TITULO,
                cuerpo=textos.LINK_VENCIDO, boton=textos.LINK_VENCIDO_BOTON,
                accion=f"/v/{token}/renovar"), 410)
        return fila, None

    def _a_mi_cuenta(usuario_id):
        """«Volver a mi cuenta» para la pantalla que sale de un envío de formulario (no se puede copiar como enlace): el tablero,
        con el token de la cuenta. Nunca en una página que se abre con GET, porque esas se comparten."""
        with _conectar() as conn:
            return (f"/m/{bot_repo.token_de_cuenta(conn, usuario_id, None)}", textos.CUENTA_VOLVER_A_MI_CUENTA)
    @app.get("/v/<token>/buscar-nombre")
    def vigilar_nombre(token):
        """La LISTA de los nombres que busca, o el formulario si no busca
        ninguno.

        Es una lista porque `seguimiento_edictos` devuelve None con varias filas, y
        con dos la página se comportaría como si no hubiera ninguno. La lista es la misma
        forma que el bot —alias y nunca el nombre (R8)— y es lo que hace que
        «Dejar de buscar» pueda ser por nombre.
        """
        fila, error = _vigilar_abrir(token)
        if error:
            return error
        with _conectar() as conn:
            vigilados = bot_repo.nombres_vigilados(conn, fila["usuario_id"])
        # «Buscar otro nombre» llega como `?otro=1`: es el formulario, con la
        # lista detrás. Con el tope alcanzado no se atiende, porque el botón no
        # sale y una dirección escrita a mano no puede saltear el tope (un
        # botón es un mensaje congelado, y una URL todavía más).
        hay_lugar = len(vigilados) < politicas.MAX_NOMBRES_VIGILADOS
        if not vigilados or (request.args.get("otro") and hay_lugar):
            return _vigilar_formulario(token)
        return render_template(
            "vigilar_nombres.html", textos=textos, token=token,
            vigilados=vigilados, hay_lugar=hay_lugar,
            tope=textos.EDICTOS_TOPE_NOMBRES.format(
                n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS)))

    @app.post("/v/<token>/buscar-nombre")
    def vigilar_nombre_confirmar(token):
        """El nombre a la vista, antes de guardar nada (R8: lo que frena el
        error de tipeo). Mismas validaciones que el bot y el alta web."""
        fila, error = _vigilar_abrir(token)
        if error:
            return error
        apellidos = " ".join((request.form.get("apellidos") or "").split())[:120]
        nombres = " ".join((request.form.get("nombres") or "").split())[:120]
        if not edictos.palabras(apellidos) or not edictos.palabras(nombres):
            return _vigilar_formulario(
                token, textos.EDICTOS_WEB_SIN_NOMBRE,
                (request.form.get("apellidos") or "").strip(),
                (request.form.get("nombres") or "").strip(), 400)
        _, aviso = edictos.validar(apellidos, nombres)
        return _vigilar_confirmacion(token, apellidos, nombres, aviso, usuario_id=fila["usuario_id"])

    @app.post("/v/<token>/buscar-nombre/confirmar")
    def vigilar_nombre_activar(token):
        fila, error = _vigilar_abrir(token)
        if error:
            return error
        apellidos = " ".join((request.form.get("apellidos") or "").split())[:120]
        nombres = " ".join((request.form.get("nombres") or "").split())[:120]
        if not edictos.palabras(apellidos) or not edictos.palabras(nombres):
            return _vigilar_formulario(token, textos.EDICTOS_WEB_SIN_NOMBRE,
                                       codigo=400)
        with _conectar() as conn:
            # El tope de nombres vale acá también: es la tercera puerta al mismo
            # `activar_edictos`, con el bot y `web/alta.py`. `_nombre_vigilado` no
            # lo tapa: `seguimiento_edictos` devuelve None con varias filas.
            if bot_repo.cuantos_nombres_vigilados(conn, fila["usuario_id"]) >= \
                    politicas.MAX_NOMBRES_VIGILADOS:
                return _mensaje(textos.EDICTOS_WEB_TOPE_TITULO,
                                textos.EDICTOS_TOPE_NOMBRES.format(
                                    n=textos.nombres_en_palabras(
                                        politicas.MAX_NOMBRES_VIGILADOS)), 409)
            # Un segundo nombre se suma (hay lugar para dos: el tope de arriba manda). El mismo nombre dos veces
            # lo frena `activar_edictos` (`ACTIVADO_YA_VIGILADO`), más abajo. Antes una guarda de «ya hay un nombre»
            # devolvía a la lista sin guardar nada: el segundo nombre nunca entraba.
            # El alias se valida con la misma función que el bot: un alias
            # no puede ser un número ni una IUE ni repetir otro de la cuenta, y
            # dos copias de esa regla divergirían. Los textos también son los
            # mismos, porque es el mismo hecho.
            alias, error_alias = bot_sesion.alias_valido(
                conn, bot_repo, fila["usuario_id"],
                request.form.get("alias") or "")
            if not alias or error_alias:
                _, aviso = edictos.validar(apellidos, nombres)
                return _vigilar_confirmacion(
                    token, apellidos, nombres, aviso, alias,
                    error_alias or textos.EDICTOS_WEB_SIN_NOMBRE, 400, usuario_id=fila["usuario_id"])
            estado = bot_sesion.edictos_activar(
                conn, bot_repo, fila["usuario_id"], apellidos, nombres,
                alias=alias)
            if estado == bot_sesion.ACTIVADO_YA_VIGILADO:
                return redirect(f"/v/{token}/buscar-nombre", code=303)
            if estado == bot_sesion.ACTIVADO_TOPE_CAMBIOS:
                return _mensaje(textos.EDICTOS_WEB_TOPE_TITULO,
                                bot_sesion.tope_de_cambios(conn, bot_repo, fila["usuario_id"]), 409)
        busqueda = {
            bot_sesion.ACTIVADO: textos.EDICTOS_BUSQUEDA_HACIA_ATRAS,
            bot_sesion.ACTIVADO_SOLO_NUEVAS: textos.EDICTOS_BUSQUEDA_SOLO_NUEVAS,
        }.get(estado)
        nombre = f"{nombres} {apellidos}"
        if estado == bot_sesion.ACTIVADO_SIN_ARCHIVO:
            cuerpo = "\n\n".join([
                textos.EDICTOS_WEB_VIGILAR_LISTO.split("\n\n{busqueda}")[0].format(nombre=nombre),
                textos.EDICTOS_WEB_VIGILAR_SIN_ARCHIVO,
                textos.EDICTOS_WEB_VIGILAR_PARA_DEJAR])
        elif estado == bot_sesion.ACTIVADO_DEMORADO:
            cuerpo = "\n\n".join([
                textos.EDICTOS_WEB_VIGILAR_LISTO.split("\n\n{busqueda}")[0].format(nombre=nombre),
                textos.EDICTOS_WEB_VIGILAR_DEMORADO,
                textos.EDICTOS_WEB_VIGILAR_PARA_DEJAR])
        else:
            cuerpo = textos.EDICTOS_WEB_VIGILAR_LISTO.format(
                nombre=nombre, busqueda=busqueda,
                salida=textos.EDICTOS_WEB_VIGILAR_PARA_DEJAR)
        return _mensaje(textos.EDICTOS_WEB_VIGILAR_LISTO_TITULO, cuerpo, otro_intento=_a_mi_cuenta(fila["usuario_id"]))

    @app.post("/v/<token>/buscar-nombre/apagar")
    def vigilar_nombre_apagar(token):
        """Deja de buscar ESE nombre y lo borra (R8). Es un POST: nunca un get.

        **Por nombre y no «el de la cuenta»**: con dos nombres, «el de la
        cuenta» no existe.

        **El ID viene del cliente, así que se valida contra la cuenta del
        token**: `nombre_vigilado` filtra por `usuario_id`, igual que el bot con
        el `callback_data`. Sin eso, un id ajeno borraría el nombre
        de otra persona.
        """
        fila, error = _vigilar_abrir(token)
        if error:
            return error
        try:
            seg_id = int(request.form.get("id") or 0)
        except ValueError:
            seg_id = 0
        with _conectar() as conn:
            seg = (bot_repo.nombre_vigilado(conn, fila["usuario_id"], seg_id)
                   if seg_id else None)
            if seg is None:
                return redirect(f"/v/{token}/buscar-nombre", code=303)
            bot_repo.apagar_edictos(conn, fila["usuario_id"], seg_id)
        return _mensaje(textos.EDICTOS_APAGADO_WEB_TITULO, textos.EDICTOS_APAGADO_WEB, otro_intento=_a_mi_cuenta(fila["usuario_id"]))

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
        """Todas las resoluciones del expediente, sin traer ningún texto.

        La lista sale de nuestra base, que guarda el NÚMERO y nunca el texto
        (R2). Traer los dieciocho textos de una serían dieciocho consultas al
        PJ por cada carga de página, que es exactamente la forma de parecer
        una extracción masiva. El texto se trae cuando la persona
        abre uno.
        """
        _limitar(token)
        fila, error = _abrir_vista(token)
        if error:
            return error
        with _conectar() as conn:
            # TODAS, sin límite: es adonde manda el «Para ver todos» del bot
            # cuando recorta, y la nota de la página dice «todas».
            filas = bot_repo.decretos(conn, fila["expediente_id"])
            cabecera, terminos = _cabecera(conn, fila)
        # El link dice a dónde va de verdad: con un token sin envío atado (el que
        # crean DECRETOS y ULTIMOS desde el bot) el destino muestra el estado
        # actual, no un aviso.
        volver = (textos.VOLVER_AL_AVISO if fila.get("lote") is not None
                  else textos.VER_ESTADO_ACTUAL)
        return render_template("decretos.html", sus=fila, decretos=filas,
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
                 "edictos_hoy": hallados_hoy(repo.edictos_del_expediente(conn, fila["suscripcion_id"]), _ahora().date()),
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

    def _explicar(res):
        """El resumen en llano de una resolución recién traída, y la cuenta de cómo terminó."""
        en_llano = llano_ia.explicar(res.texto, llano_cliente)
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

    def _pagina_decreto(token, fila, numero, pedir_llano=False):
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
        res = mod_decreto.traer(sesion, fila["iue"], numero)
        html, terminos = ("", [])
        if res.estado == mod_decreto.OK:
            html, terminos = glosario.resaltar(res.texto)
            _contar_lenguaje(res.texto)
        with _conectar() as conn:
            metricas.contar(conn, _ahora().date(), metricas.PEDIDOS_PJ)
            if res.estado == mod_decreto.OK:
                metricas.glosario_cobertura(conn, _ahora().date(), [len(terminos)])
        audiencia = _audiencia_del_decreto(res, fila, fecha, numero)
        en_llano = _explicar(res) if pedir_llano and res.estado == mod_decreto.OK else None
        # Con la llave prendida la caja de frases no sale: lo decide la plantilla, igual que en `_dias.html`.
        return render_template("un_decreto.html", sus=fila, numero=numero, audiencia=audiencia,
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
            if sacar:
                return jsonify(ok=True, texto=textos.audiencia_aviso_cambiado(solo, puesto=False))
            if n:
                return jsonify(ok=True, texto=textos.audiencia_aviso_cambiado(solo, puesto=True))
            return jsonify(ok=False, texto=textos.audiencia_aviso_tarde(solo))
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
        """Un enlace nuevo para un día de edicto cuyo enlace venció.

        Dos cosas lo separan del botón del enlace vencido (`/e/<token>/nuevo`): acá la persona entra con el token del EXPEDIENTE, no con el del
        edicto —que es justamente el que venció—, y **no se aplica el tope de
        reenvíos**, con el motivo escrito en `repo.reenviar_aviso_edictos`.

        El `aviso` viene del cliente y no es confiable, así que se verifica
        contra la lista que ya salió de la suscripción de este token (R8,
        extensión: «la dirección que se tocó es del cliente»). Sin eso el
        endpoint reenvía el aviso de cualquiera.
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
        """Cuenta el pedido y no genera nada.

        R3 (el resumen con IA, decidido y sin construir) elige entre un modelo
        local y uno comercial según el volumen real de pedidos, y esto es ese
        número, que se cuenta día a día.

        No llama a ningún modelo, no separa la parte resolutiva y no muestra
        nada nuevo del decreto: si R3 se construye, este botón pasa a generar la
        explicación y el contador ya tiene su serie.

        Lo que se guarda es el mínimo: cuántas veces y cuándo, en
        `metricas_diarias`, que es agregado por día. Sin usuario, sin IUE y sin
        nada del contenido (R2). La pantalla va en
        la clave; el expediente, nunca.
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
        """Vuelve a mandar el aviso, con un enlace nuevo.

        Reusa el mecanismo del enlace de expedientes: el vencido muestra un botón, el botón hace un POST, y lo
        que sale va **por el canal verificado** y nunca por esta pantalla. Acá
        eso es volver el aviso a la cola: el sender crea el token y lo manda.

        No exige que el token esté vigente, porque justamente se entra desde uno
        vencido. Lo que exige es que exista: con la fila borrada no hay aviso al
        que volver, y ahí el que corresponde es el texto del enlace inválido.

        El límite por IP es el mismo que el del enlace nuevo de expedientes: un
        envío que dispara una página pública es vector de abuso, y con un enlace
        ajeno se puede hacer sonar el teléfono de otro.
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
            if repo.rastreo_edictos_hecho(conn, fila.get("seguimiento_id")):
                cuerpo = f"{cuerpo}\n\n{textos.EDICTOS_APAGAR_WEB_BUSCAR_DE_NUEVO}"
        return render_template("confirmar.html",
                               titulo=textos.EDICTOS_BORRAR_BUSCADO_TITULO if solo else textos.EDICTOS_APAGAR_WEB_TITULO,
                               cuerpo=cuerpo,
                               boton=textos.EDICTOS_BORRAR_BUSCADO_BOTON if solo else textos.EDICTOS_APAGAR_WEB_BOTON,
                               no=textos.EDICTOS_BORRAR_BUSCADO_NO if solo else textos.EDICTOS_APAGAR_WEB_NO,
                               accion=f"/e/{token}/apagar")

    @app.post("/e/<token>/apagar")
    def edicto_apagar(token):
        """Ejecuta. Es el mismo POST que va a mandar `List-Unsubscribe-Post`.

        No exige que el token esté vigente: un token vencido sigue diciendo de
        quién es, y negarle la salida a alguien porque pasaron 30 días es
        dejarlo sin forma de parar los avisos, que es justo lo que esta ruta
        existe para no hacer. Es el mismo criterio que la baja, que no vence
        nunca.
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
        if solo:
            return _mensaje(textos.EDICTOS_BORRADO_BUSCADO_TITULO, textos.EDICTOS_BORRADO_BUSCADO)
        return _mensaje(textos.EDICTOS_APAGADO_WEB_TITULO, textos.EDICTOS_APAGADO_WEB)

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
        if seg_id is not None and not ejecutar:
            return render_template("confirmar.html", titulo=textos.EDICTOS_OTRO_PREGUNTA, cuerpo=textos.EDICTOS_OTRO_LISTO,
                                   boton=textos.EDICTOS_OTRO_BOTON, accion=f"/e/{token}/buscar-nombre")
        return _mensaje(textos.EDICTOS_WEB_VIGILAR_LISTO_TITULO, textos.EDICTOS_OTRO_LISTO)

    @app.get("/e/<token>/buscar-nombre")
    def edicto_vigilar_confirmar(token):
        return _avisos_del_edicto(token, ejecutar=False)

    @app.post("/e/<token>/buscar-nombre")
    def edicto_vigilar(token):
        return _avisos_del_edicto(token, ejecutar=True)

    # «Edicto erróneo»: en dos pasos como apagar, porque los escáneres de correo hacen GET a todos los enlaces. El GET solo muestra
    # el botón; el POST marca los edictos de ESE aviso (el token vale para su aviso y para nada más) y no toca la búsqueda del nombre.
    @app.get("/e/<token>/erroneo")
    def edicto_erroneo_confirmar(token):
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver_edicto(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
            if fila.get("seguimiento_id") is None or not repo.edictos_del_aviso(conn, fila["aviso_id"]):
                return _mensaje(textos.EDICTOS_ERRONEO_SIN_MARCA_TITULO, textos.EDICTOS_ERRONEO_SIN_MARCA)
        return render_template("confirmar.html",
                               titulo=textos.EDICTOS_ERRONEO_WEB_TITULO,
                               cuerpo=(textos.EDICTOS_ERRONEO_WEB_CUERPO_UNA_VEZ if fila.get("solo_busqueda")
                                       else textos.EDICTOS_ERRONEO_WEB_CUERPO),
                               boton=textos.EDICTOS_ERRONEO,
                               accion=f"/e/{token}/erroneo")

    @app.post("/e/<token>/erroneo")
    def edicto_erroneo(token):
        _limitar(token)
        with _conectar() as conn:
            fila = repo.resolver_edicto(conn, token)
            if fila is None:
                return _mensaje(textos.LINK_INVALIDO_TITULO, textos.LINK_INVALIDO, 404)
            if fila.get("seguimiento_id") is None or not repo.descartar_edicto(
                    conn, fila["seguimiento_id"], fila["aviso_id"]):
                return _mensaje(textos.EDICTOS_ERRONEO_SIN_MARCA_TITULO, textos.EDICTOS_ERRONEO_SIN_MARCA)
        return _mensaje(textos.EDICTOS_ERRONEO_LISTO_TITULO, textos.EDICTOS_ERRONEO_LISTO_UNA_VEZ
                        if fila.get("solo_busqueda") else textos.EDICTOS_ERRONEO_LISTO)

    @app.get("/e/<token>")
    def edicto(token):
        """El resultado del seguimiento de edictos (R8), detrás del token.

        El mensaje del bot no dice de qué se trata (R1): el juzgado y el número
        de expediente, que son lo único que permite distinguir un homónimo,
        van acá, igual que la carátula en la página del expediente.

        Se lee de las publicaciones guardadas, en el momento, y si alguna ya rotó se pide en vivo esa sola. El nombre se
        vuelve a buscar acá: de la coincidencia no se guardó la entrada (R8).

        El PDF no se baja al abrir: va un botón, y tiene su propia ruta con su
        propio límite por día.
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
                    "confirmar.html", titulo=textos.LINK_VENCIDO_TITULO,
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
                    alias_nombre=fila.get("alias_nombre"))
            # `?completo=1`: SIN JAVASCRIPT no hay quien sondee, así que acá la
            # lectura sí se hace en el pedido.
            detalles, diferido, debiles = _leer_aviso(conn, fila, ahora, diferible=False)
            seguir = _seguir(conn, fila, detalles)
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
                               por_iue=fila.get("suscripcion_id") is not None, alias_nombre=fila.get("alias_nombre"))

    def _leer_aviso(conn, fila, ahora, diferible=True):
        """Lo que la página del edicto necesita: ([Detalle], diferido, [Debil]).

        Las débiles van aparte: son los edictos donde aparecen las palabras
        pero no como una misma persona, y la página las dice plegadas. Sin esto el
        aviso de una búsqueda hacia atrás las cuenta y la página las calla.

        Lo corre el hilo de la lectura en segundo plano o, con `?completo=1`,
        el pedido. Una sola definición.

        La página se ve enseguida y nada sale solo: lo del Poder Judicial va detrás de un botón. `diferido` es
        «la página dibuja botones»; no lo es con `?completo=1` ni cuando hubo que
        pedir una publicación en vivo, porque `/pj` la volvería a pedir. Los
        pedidos de esta lectura también se cuentan.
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
        """Arranca la lectura del aviso en un hilo, UNA por token y proceso.

        Vive en memoria y se descarta (R2, R8): ni líneas, ni huellas, ni caché
        en disco. Hay dos workers de gunicorn, y cada uno tiene la suya: un
        sondeo que cae en el otro arranca su propia lectura, así que el costo en
        el peor caso es una lectura de más, y a cambio ningún estado se comparte.
        Una lectura a la vez en todo el servidor (`_lectura_a_la_vez`): el servidor
        tiene poca memoria y la extracción pesa mucho.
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
        """El sondeo de la página del edicto: `{listo: false}` mientras se lee y
        `{listo: true, html}` con el cuerpo de la página cuando terminó.

        Nunca espera a la lectura. Cada sondeo es una continuación (no gasta una
        apertura: la gasta abrir la página). Si este proceso no tiene la lectura
        —el pedido de la página cayó en el otro worker— la arranca. Lo que sale
        se saca de la memoria: se sirve una vez y se descarta.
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
            seguir = _seguir(conn, fila, detalles)
        html = render_template(
            "_edicto_cuerpo.html", textos=textos, detalles=detalles, debiles=debiles,
            fechas=[f for _, f in _publicaciones_del_aviso(fila)],
            estados=resultado_edictos, token=token, diferido=diferido,
            seguir=seguir)
        return jsonify(listo=True, html=html)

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
        numero = request.form.get("edicto", "")
        texto = next((d.grupo.ficha.texto for d in detalles if str(d.grupo.edicto) == numero and d.grupo.ficha.texto), None)
        if texto is None:
            return _mensaje(textos.LINK_INVALIDO_TITULO, textos.EDICTOS_ENLACE_INVALIDO, 404)
        en_llano = _explicar(types.SimpleNamespace(texto=texto))
        return render_template("edicto_explicacion.html", textos=textos, token=token, edicto=numero, en_llano=en_llano,
                               llano_ia=llano_ia)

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
                         str(macros.arriba(d, sola=resultado_edictos.MEDIOS not in preguntas))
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
                         str(macros.arriba(detalle, sola=resultado_edictos.MEDIOS not in preguntas))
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
        """Lo que el Poder Judicial dice de UN edicto, SIN ESPERARLO.

        1. Con el tope de preguntas del aviso alcanzado, el estado 4.
        2. De `edictos_pj`: lo vigente se dibuja, y una pregunta que terminó en
           error hace menos de `SEGUNDOS_ESPERA_REINTENTO_PJ` se dibuja como
           «no pudimos consultar» sin volver a pedir.
        3. Lo que falta se reserva y se consulta en un hilo; la respuesta es
           `pendiente` y la página repite el pedido (`sondeo=1`).

        La pregunta se gasta cuando la persona ve una respuesta: acá, al
        dibujar una fila que contestó. El sondeo lleva el
        mismo `sigue` que el pedido que lo originó, así que decide igual."""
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
        """Lo que la página necesita para ofrecer seguir los expedientes del
        edicto: cuántos le quedan a la cuenta y cuáles ya sigue. Sale de
        la base, sin pedirle nada al Poder Judicial.

        `puede` dice si la cuenta tiene por dónde recibir lo que sigue (sin
        eso no se ofrece ningún botón: nunca uno que lleve a un error) y
        `enlaces` lleva, de cada expediente del edicto que la cuenta YA sigue, la
        dirección de su página de movimientos. El token de esa página se pide
        solo para esos: abrir el edicto no deja credenciales de más."""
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
        """Las fichas de todas las publicaciones del aviso: primero el archivo,
        y en vivo como mucho una, solo si hace falta. Con `cliente=None`, solo
        el archivo.

        Las fichas de todas las publicaciones se juntan antes de armar, y `armar`
        se llama UNA VEZ. Llamarla por publicación gastaría el límite de
        aperturas una vez por publicación: con diez coincidencias del mismo
        edicto, la primera apertura se cortaría por la mitad. Un solo cliente para toda la apertura: con uno por
        publicación, cada una volvería a cargar la página del estado.
        """
        fichas, rotadas = [], []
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
        return fichas

    def _falta_texto(fichas):
        """¿Vale gastar un pedido en vivo?

        Sí cuando del archivo no salió ninguna coincidencia —la página no
        tendría nada que mostrar— y cuando alguna salió sin texto: el corte de
        la firma puede fallar un día y salir bien en otro (R8), y ahí otra
        publicación del mismo edicto puede traerlo.
        """
        # Solo las fuertes: una débil no se dibuja como edicto, así que no cuenta
        # como «algo que mostrar» ni como un texto que falta.
        grupos = resultado_edictos.agrupar(resultado_edictos.solo_fuertes(fichas))
        return not grupos or any(not g.ficha.texto for g in grupos)

    def _publicaciones_del_aviso(fila):
        """(número, fecha) de cada PUBLICACIÓN del aviso, de la más nueva a la
        más vieja, **sin repetir**.

        Van uno a uno en el aviso, y la fecha es la que sobrevive a la rotación:
        sin ella no se puede pedir en vivo una publicación que salió del archivo
        con el enlace todavía vigente (R8, extensión).

        DEDUPLICA, y hace falta: con una fila por coincidencia una
        publicación con dos entradas aparece dos veces, y esto es la lista de
        qué publicaciones LEER. Sin el dedup se leería dos veces la misma y, en
        el camino en vivo, se le pediría dos veces al Poder Judicial.
        """
        pares = dict(zip(fila["publicaciones"] or [], fila["fechas"] or []))
        return sorted(pares.items(), key=lambda par: par[1], reverse=True)

    def _buscador_del_aviso(conn, fila):
        """Qué busca este aviso adentro de una publicación, o None si ya no queda
        nada que mostrar.

        Un aviso de edictos viene de un nombre o de un expediente seguido. Los
        distingue `suscripcion_id`: nulo en los avisos de una búsqueda por nombre.

        Por IUE el dato viene en la misma fila del token y no hace falta
        mirar el seguimiento: la IUE la declaró la propia persona al dar de alta
        el expediente, así que no se puede quedar sin ella mientras siga el
        expediente, y si lo dio de baja la cascada se lleva el aviso.

        Por nombre sale del seguimiento, y ahí `None` es el caso real: apagarlo
        borra el nombre y la página no puede reconstruirlo (R8).
        """
        if fila.get("suscripcion_id") is not None:
            return edictos.PorIue(fila["iue"]) if fila.get("iue") else None
        # El nombre es el de ese aviso y no «el de la cuenta»: con dos
        # buscados, buscar el otro no encuentra nada y la página sale vacía sin
        # error. Sin `seguimiento_id` —un aviso que no sabe de qué nombre
        # es— no se inventa uno: lo que no se puede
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
        """Las coincidencias de esa publicación, fuertes y débiles, leídas en el
        momento y en memoria. Sin lo que ese aviso busca no queda nada que mostrar
        (`_buscador_del_aviso`).

        Si la publicación ya rotó se pide en vivo, y ese pedido pasa por el tope
        global de lo que pide una persona, igual que la consulta por IUE y el
        documento firmado. Quien llama cuenta `cliente.pedidos`. Con
        `cliente=None` no se pide nada: solo se mira el archivo.

        Devuelve (fichas, de dónde salió la publicación). El origen hace falta
        para distinguir dos cosas que se ven iguales desde afuera: que la
        publicación esté y no traiga ninguna coincidencia, y que ya no esté.
        """
        buscador = _buscador_del_aviso(conn, fila)
        if buscador is None:
            return [], resultado_edictos.NO_DISPONIBLE
        # Primero las líneas guardadas: salen del precomputado, sin abrir
        # el PDF y sin leer una entrada de un tercero. None es «no se puede confiar en ellas» —la publicación rotó, o la
        # huella no coincide porque el `.pre` se regeneró— y entonces sigue el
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
                return _mensaje(titulo, textos.EDICTOS_PAGINA_LIMITE_PDF)
            return _mensaje(titulo, "", sin_documento=ficha)
        return Response(datos, mimetype="application/pdf",
                        headers={"Content-Disposition": "inline"})

    @app.post("/e/<token>/seguir/<int:numero>/<int:numero_edicto>/<int:indice>")
    def edicto_seguir(token, numero, numero_edicto, indice):
        """Seguir un expediente que nombra el edicto.

        No es la web como puerta de entrada: no crea ninguna cuenta, es una acción de alguien que
        ya es usuario y ya tiene su token.

        El botón es la pregunta única, y recién después se consulta al Poder
        Judicial: con reserva o sin el expediente en el sistema, se dice y no se
        sigue; si el Poder Judicial no contesta, se sigue igual sin los datos,
        como el alta web.

        La IUE se vuelve a derivar acá, de la publicación y del nombre declarado,
        como en la ruta del documento: la dirección trae la posición en la lista
        de la entrada, nunca la IUE. Y el alta no guarda que vino de un edicto:
        lo único que queda es el texto del botón.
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
        return _mensaje(*respuesta[:3])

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
        app.config["BASE_URL"], _limitar_alta, _mensaje, _despachar_en_el_acto))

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
            salidas.append(("/alta", textos.PORTADA_PUERTA_EXPEDIENTES))
            if politicas.EDICTOS_ACTIVO:
                salidas.append(("/edictos/alta", textos.PORTADA_PUERTA_EDICTOS))
        return render_template("no_encontrada.html", textos=textos, token=None, salidas=salidas), e.code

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
