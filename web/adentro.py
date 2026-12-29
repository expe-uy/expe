"""Las páginas públicas abiertas desde adentro (una cuenta, un expediente, un edicto o lo compartido).

`/<m|v|e>/<enlace>/info/<página>` es la misma página pública con la barra de abajo, y sus enlaces y formularios siguen bajo
esa dirección, para que la barra no se pierda. No hay cookies ni sesión: el enlace de quien mira va en el path, como todo
token, así que nginx lo tapa en el log. Desde la web pública todo queda igual.
"""

import re
from urllib.parse import urlsplit

from flask import g, redirect, request
from werkzeug.exceptions import HTTPException

import textos

# Además de las de posicionamiento, que las pasa la app. Cada una vale también para lo que cuelga de ella.
PAGINAS = ("/alta", "/edictos", "/faqs", "/contacto", "/mis-expedientes", "/privacidad", "/terminos", "/licencia",
           "/ayuda-gratuita", "/instalar")
_BAJO_INFO = re.compile(r"(/[mve]/[A-Za-z0-9_-]+)/info(/.+)")
_DE_UN_ENLACE = re.compile(r"(/[mve]/[A-Za-z0-9_-]+)(/.*)?")
_CLAVE = "expe.adentro"


def registrar(app, paginas_extra, mirar):
    """`mirar(zona, enlace)` devuelve (si el enlace sirve, a dónde lleva «Inicio» o None)."""
    paginas = "|".join(re.escape(p) for p in (*PAGINAS, *paginas_extra))
    es_publica = re.compile(rf"(?:{paginas})(?:/.*)?").fullmatch
    # Relativos, o completos como los arma `textos` (los mismos textos salen por correo).
    enlaces = re.compile(rf'\b(href|action|formaction)="(?:https://expe\.com\.uy)?((?:{paginas})(?=["?#/])[^"]*)"')

    # Se le saca el prefijo antes de buscar la ruta: cada página es la de siempre, con su mismo `request.path`.
    siguiente = app.wsgi_app

    def sin_prefijo(environ, start_response):
        m = _BAJO_INFO.fullmatch(environ.get("PATH_INFO", ""))
        if m and es_publica(m[2]):
            environ[_CLAVE], environ["PATH_INFO"] = m[1], m[2]
        return siguiente(environ, start_response)

    app.wsgi_app = sin_prefijo

    def _atras(prefijo):
        """La página propia desde la que se llegó, según el Referer del sitio; si no, el principio. Una informativa no
        cuenta: dos que se apuntan entre sí encerrarían a la persona. No se guarda ni se loguea (lleva el token)."""
        origen = urlsplit(request.headers.get("Referer") or "")
        propios = {request.host, urlsplit(app.config.get("BASE_URL") or "").netloc} - {""}
        ruta = origen.path
        if (origen.netloc not in propios or not ruta.startswith(prefijo + "/")
                or _BAJO_INFO.fullmatch(ruta) or ruta.endswith("/faqs")):
            return prefijo
        try:
            app.url_map.bind(request.host).match(ruta, method="GET")
        except HTTPException:
            return prefijo
        return ruta

    @app.before_request
    def _entrar():
        bajo_info = request.environ.get(_CLAVE)
        if bajo_info:
            prefijo = bajo_info
        elif request.endpoint == "faqs_con_vuelta":
            prefijo = f"/v/{request.view_args['token']}"
        else:
            m = _DE_UN_ENLACE.fullmatch(request.path)
            # Pedir un enlace nuevo sale de uno vencido: esa respuesta no repite ninguno.
            if m and not request.path.endswith(("/nuevo", "/renovar")):
                g.prefijo = m[1]      # una página de adentro: sus enlaces a las informativas van por `/info`
            return None
        sirve, inicio = mirar(prefijo[1], prefijo[3:])
        if not sirve:
            # Con un enlace que no sirve se va a la pública, así no se lo repite.
            return redirect(request.full_path.rstrip("?"), 303) if bajo_info and request.method == "GET" else None
        g.prefijo = prefijo
        g.barra_de_adentro = {"atras": _atras(prefijo), "atras_texto": textos.VOLVER, "inicio": inicio}
        return None

    @app.after_request
    def _seguir_adentro(resp):
        prefijo = g.get("prefijo")
        if not prefijo:
            return resp
        con_barra = g.get("barra_de_adentro") is not None
        destino = resp.headers.get("Location", "")
        if con_barra and es_publica(urlsplit(destino).path) and destino.startswith("/"):
            resp.headers["Location"] = f"{prefijo}/info{destino}"
        if resp.mimetype == "text/html" and not resp.direct_passthrough and (con_barra or resp.status_code in (200, 400)):
            resp.set_data(enlaces.sub(lambda m: f'{m[1]}="{prefijo}/info{m[2]}"', resp.get_data(as_text=True)))
        return resp

    @app.context_processor
    def _barra():
        return {"barra_de_adentro": g.get("barra_de_adentro")}
