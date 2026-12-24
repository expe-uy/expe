"""
Página de detalle, con base y WS falsos.

Lo que se verifica: que el token se trate como credencial, que el texto del
decreto no se escriba en ningún lado, que una caída del PJ no le muestre a la
persona un error técnico, y que el glosario no le cuelgue una definición
jurídica al apellido de un tercero.
"""

from worker import reglas
from html import escape as html_escape
import _base_css
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import threading
import time
from werkzeug.routing import IntegerConverter

import consulta_edictos as mod_consulta
import dias
import dobles
import edictos
import metricas
import politicas
import archivo_edictos as mod_archivo
import resultado_edictos as mod_resultado
import textos
import ventanilla
from sender import transporte
from web import app as mod_app
from web import decreto as mod_decreto

TEXTO_DECRETO = ("Montevideo, 3 de setiembre de 2026. Téngase presente, y "
                 "vista personal a la defensa de lo que luce a fs. 89. "
                 "Firmado: RODRIGUEZ VISTA, JUAN, JUEZ LETRADO.")

AHORA = datetime.now(politicas.TZ)


def ficha_estado(html):
    """Las líneas «Último movimiento» de la ficha (B975: una línea adentro de la ficha, sin tarjeta propia), con el
    texto sin etiquetas y los espacios juntados. Se mide el párrafo y no la página: la misma frase sale también en el
    título del día."""
    return [" ".join(re.sub(r"<[^>]+>", " ", f).split())
            for _, f in re.findall(r'<(p|li) class="ficha__estado">(.*?)</\1>', html, flags=re.S)]


def recorridos(html):
    """El renglón de cada día del recorrido (B1134), en el orden de la página, con su HTML."""
    return re.findall(r'<li class="recorrido">(.*?)</li>', html, flags=re.S)


def estado_dice(html, fecha, oficina):
    """La línea «Está en: {oficina}» de «Lo nuevo» (B1134), y la fecha en el recorrido."""
    return (ficha_estado(html) == [f"{textos.LO_NUEVO_ESTA_EN} {dias.nombre_de_oficina(oficina)}"]
            and any(fecha in r for r in recorridos(html)))


def fila(**cambios):
    base = dict(token="tok", tipo="vista", envio_id=42,
                lote=date(2026, 9, 8),
                vence_at=AHORA + timedelta(days=10), usado_at=None,
                suscripcion_id=1, alias="divorcio", nivel="CLAVE", activa=True,
                expediente_id=7, iue="999-99999/2099",
                sede="Jdo.Ldo. Ejemplo 2ºT", estado="DATOS DEL EXPEDIENTE")
    base.update(cambios)
    return base


def mov(tipo, decreto=None, fecha=date(2026, 9, 3)):
    return {"fecha": fecha, "tipo": tipo, "decreto": decreto}


class RepoFalso:
    def __init__(self, f=None, movimientos=(), ultimos=None, decretos=(),
                 edictos=()):
        self._fila = f
        self._movs = list(movimientos)
        self._ultimos = list(movimientos if ultimos is None else ultimos)
        self.edictos = list(edictos)
        self.reenvio_sale = True
        self._decretos = list(decretos)
        self.escrito = []
        self.pj = {}

    # B1123: la página ofrece los avisos solo a quien buscó sin vigilar.
    def busqueda_sin_vigilar(self, conn, aviso_id):
        return None

    # --- LO PRECALCULADO DEL PODER JUDICIAL (B383-d) ---
    # Imita a `web/repositorio.py`: la clave es el edicto, sin ninguna persona.
    # `edad` se mide con un reloj que el test puede adelantar (`_pj_pasa`).
    def pj_leer(self, conn, publicacion, edicto, pregunta):
        f = self.pj.get((publicacion, edicto, pregunta))
        return None if f is None else dict(f, edad=self._pj_reloj - f["t"])

    _pj_reloj = 0

    def _pj_pasa(self, segundos):
        self._pj_reloj += segundos

    def pj_reservar(self, conn, publicacion, edicto, pregunta, iue, tras_error,
                    tras_abandono, dias_vigencia):
        k = (publicacion, edicto, pregunta)
        f = self.pj.get(k)
        edad = None if f is None else self._pj_reloj - f["t"]
        if f is not None and not (
                (f["estado"] == "error" and edad >= tras_error)
                or (f["estado"] == "consultando" and edad >= tras_abandono)
                or (f["estado"] in ("ok", "sin_datos") and edad >= dias_vigencia * 86400)):
            return False
        self.pj[k] = {"estado": "consultando", "datos": None, "iue": iue,
                      "intentos": (f["intentos"] + 1) if f and f["estado"] == "error" else 1,
                      "t": self._pj_reloj}
        return True

    def pj_guardar(self, conn, publicacion, edicto, pregunta, estado, datos):
        self.pj[(publicacion, edicto, pregunta)].update(
            estado=estado, datos=datos, t=self._pj_reloj)

    def pj_soltar(self, conn, publicacion, edicto, pregunta):
        k = (publicacion, edicto, pregunta)
        if self.pj.get(k, {}).get("estado") == "consultando":
            del self.pj[k]

    # --- las que usa la página de resoluciones (viven en `bot_repo`) ---
    def expediente_para_refrescar(self, conn, expediente_id, desde):
        """None = se consultó hace poco, así que la lectura no va al PJ.

        Es el piso que evita que abrir la página veinte veces sean veinte
        consultas. Los tests que ejercen el refresco lo pisan.
        """
        return None

    def decretos(self, conn, expediente_id, limite=None):
        # Como el real (B162): None son todos, y quien pide menos recibe menos.
        filas = list(self._decretos)
        return filas if limite is None else filas[:limite]

    def tiene_decreto(self, conn, expediente_id, numero):
        return any(d["decreto"] == numero for d in self._decretos)

    def resolver(self, conn, token, tipo):
        if self._fila is None or self._fila["tipo"] != tipo:
            return None
        return dict(self._fila, token=token)

    def movimientos_del_lote(self, conn, expediente_id, fecha_lote, tz, optin_at=None):
        return list(self._movs)

    def movimientos_para_ver(self, conn, expediente_id):
        """Todo lo que sabemos, SIN filtrar `historico`.

        El doble los devuelve iguales porque en los tests no hay históricos;
        lo que importa es que la firma exista, que es lo que verifica
        `test_dobles_fieles`.
        """
        return list(self._ultimos)

    def edictos_del_expediente(self, conn, suscripcion_id):
        """B313 (5). Vacío por defecto, que es el caso normal: la mayoría de los
        expedientes no tiene ningún edicto. Los tests que lo prueban lo
        sobreescriben. `hallado` es el día en que se encontró (B328 (2)): el real
        SIEMPRE lo trae, y un test que no lo dice es un edicto hallado otro día,
        o sea sin banda."""
        return [{"hallado": None, **e} for e in self.edictos]

    def sin_edictos_tras_buscar(self, conn, suscripcion_id):
        """B909 n.º 6. False por defecto: sin decir que la búsqueda se hizo, la ficha no afirma nada. Los tests que
        lo prueban lo pisan."""
        return getattr(self, "sin_edictos", False)

    def reenviar_aviso_edictos(self, conn, aviso_id, tope):
        """B266, y B318 con `tope=None`. Anota el tope que recibió: es lo único
        que distingue el camino por IUE del camino por nombre."""
        self.escrito.append(("reenviar_aviso_edictos", aviso_id, tope))
        return self.reenvio_sale

    def destinos_verificados(self, conn, suscripcion_id):
        return [{"id": 10}]

    def usuario_de(self, conn, suscripcion_id):
        return 1

    def tipos_de_destino(self, conn, usuario_id):
        """B924: el canal que la caja de la audiencia nombra; la fila de prueba es de Telegram."""
        return {"telegram"}

    def encolar_renovacion(self, conn, suscripcion_id, destino_id, fecha_lote):
        self.escrito.append(("encolar_renovacion", suscripcion_id, fecha_lote))
        return 4242   # el real devuelve el id del envío (B257)

    def marcar_usado(self, conn, token):
        self.escrito.append(("marcar_usado", token))

    def dar_de_baja(self, conn, suscripcion_id):
        self.escrito.append(("dar_de_baja", suscripcion_id))

    def mantener_activa(self, conn, suscripcion_id):
        self.escrito.append(("mantener_activa", suscripcion_id))

    def pedir_consulta(self, conn, suscripcion_id, materia=None, departamento=None):
        nueva = ("consulta", suscripcion_id) not in self.escrito
        self.escrito.append(("consulta", suscripcion_id))
        return nueva


def _pagina_armada(cliente, token="tok"):
    """La página de `/e/<token>` YA ARMADA (B383-c): la corta que contesta enseguida
    más el cuerpo que llega por `/e/<token>/buscar` cuando termina la lectura en
    segundo plano. Es lo que ve la persona después del sondeo."""
    inicial = cliente.get(f"/e/{token}").get_data(as_text=True)
    for _ in range(200):
        r = cliente.get(f"/e/{token}/buscar")
        datos = r.get_json()
        if datos.get("listo"):
            return inicial + datos["html"]
        time.sleep(0.05)
    raise AssertionError("la lectura del aviso no terminó")


@pytest.fixture
def montar(monkeypatch):
    def _montar(f=None, movimientos=(), decreto_texto=TEXTO_DECRETO, rompe=False,
                ultimos=None, decretos=(), edictos=(), ahora=None):
        repo = RepoFalso(f, movimientos, ultimos, decretos, edictos)
        monkeypatch.setattr(mod_app, "repo", repo)
        # las lecturas de la página usan el núcleo del bot, no una versión propia
        monkeypatch.setattr(mod_app, "bot_repo", repo)
        # B257: lo que la persona pide se despacha en el acto. Acá se anota qué
        # se pidió despachar y con qué transportes; el despacho de verdad está
        # en `tests/test_envio.py` y en los de integración.
        repo.despachados = []
        monkeypatch.setattr(
            mod_app.sender_envio, "despachar_ahora",
            lambda conn, envio_id, transportes, base_url, remitente:
                repo.despachados.append((envio_id, sorted(transportes))))
        monkeypatch.setattr(mod_app.psycopg, "connect",
                            lambda *a, **k: dobles.ConexionFalsa())

        def consultar_falso(session, url, iue, nro):
            if rompe:
                raise TimeoutError("el PJ no contestó")
            return decreto_texto

        monkeypatch.setattr(mod_decreto.pj, "consultar_decreto", consultar_falso)
        app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(),
                                transporte=transporte.TransporteFalso(),
                                remitente="avisos@ej.uy", base_url="https://ej.uy",
                                ahora=ahora)
        app.config["TESTING"] = True
        return app.test_client(), repo

    return _montar


# --- el token como credencial ----------------------------------------------

@pytest.mark.parametrize("ruta", ["/v/tok", "/b/tok", "/s/tok"])
def test_cabeceras_en_todas_las_rutas(montar, ruta):
    cliente, _ = montar(fila(tipo=ruta[1]) if ruta[1] != "v" else fila())
    r = cliente.get(ruta)
    assert r.headers["Referrer-Policy"] == "same-origin"
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert "no-store" in r.headers["Cache-Control"]


def test_un_token_de_baja_no_abre_la_vista(montar):
    """El tipo se filtra en la consulta: pegar el token de baja en /v/ no
    abre la carátula ni el decreto."""
    cliente, _ = montar(fila(tipo="baja"))
    assert cliente.get("/v/tok").status_code == 404


def test_token_inexistente_no_muestra_nada_tecnico(montar):
    cliente, _ = montar(None)
    r = cliente.get("/v/tok")
    assert r.status_code == 404
    assert textos.LINK_INVALIDO_TITULO in r.get_data(as_text=True)


def test_token_vencido(montar):
    cliente, _ = montar(fila(vence_at=AHORA - timedelta(days=1)))
    r = cliente.get("/v/tok")
    assert r.status_code == 410
    assert textos.LINK_VENCIDO_TITULO in r.get_data(as_text=True)


def test_rate_limit_por_token(montar):
    cliente, _ = montar(fila(), [mov("Notificaciones")])
    codigos = {cliente.get("/v/tok").status_code for _ in range(35)}
    assert 429 in codigos


# --- el decreto -------------------------------------------------------------

def test_muestra_el_texto_literal(montar):
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "Téngase presente" in html
    # B1333: el párrafo del abogado sale de esta página; queda la pregunta.
    assert textos.PREGUNTA_SIN_ABOGADO in html


def test_el_decreto_no_se_escribe_en_ningun_lado(montar):
    """R2. Lo único que se muta es `tokens.usado_at`."""
    cliente, repo = montar(fila(), [mov("Decreto", "5/2026")])
    cliente.get("/v/tok")
    assert repo.escrito == [("marcar_usado", "tok")]
    assert "Téngase" not in repr(repo.escrito)


def test_si_el_ws_no_responde_muestra_el_movimiento_sin_texto(montar):
    """Nunca un error técnico: la persona no puede hacer nada con un timeout."""
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")], rompe=True)
    r = cliente.get("/v/tok")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    # B465: si SU consulta en vivo falla, la persona lee que el Poder Judicial no responde, no el genérico
    assert textos.PJ_CAIDO_SIN_DATO in html and textos.RESOLUCION_NO_DISPONIBLE not in html
    assert "Resolución:" in html
    for tecnico in ("Traceback", "TimeoutError", "no contestó", "500"):
        assert tecnico not in dobles.visible(html)


def test_decreto_reservado_degrada(montar):
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")],
                        decreto_texto=":: DECRETO RESERVADO ::")
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert textos.DECRETO_RESERVADO in html
    # Sección 6: degradar a "el juez resolvió, consultá en la sede". Se
    # verifican los dos elementos, no una redacción exacta.
    assert "Hay una resolución del juzgado" in html and "sede" in html
    # y el texto reservado no se filtra
    assert "DECRETO RESERVADO" not in html


def test_la_pagina_se_corta_por_dias_y_lo_dice(montar):
    """Agrupando por día ya no hace falta tope por decreto: son uno o dos por
    día. El tope es por días mostrados, y la página dice cuántos quedan,
    porque recortar sin decirlo es lo que hace la app oficial del PJ."""
    muchos = [mov("Decreto", f"{n}/2026", date(2026, 8, n)) for n in range(1, 16)]
    cliente, _ = montar(fila(nivel="MAS"), muchos)
    html = cliente.get("/v/tok").get_data(as_text=True)
    # SE CUENTA EL TÍTULO Y NO LA FRASE SUELTA: la hoja de estilo va inline en cada
    # página y un comentario suyo que dijera «Decreto del …» movía este número
    # (lo agarró la revisión de B326, y habría costado un cierre entero).
    assert html.count("<h2>Resolución ") == politicas.DIAS_POR_PAGINA
    assert textos.MAS_DIAS.format(n=5) in html
    assert textos.VER_MAS_DIAS in html
    # B329 (07/10/2026, criterios 1 y 7 de 6.2): UN HECHO POR LÍNEA Y EL ENLACE EN
    # LA SUYA. El enlace iba pegado al final de la oración, sin puntuación.
    assert re.search(
        r'<p class="tenue">' + re.escape(textos.MAS_DIAS.format(n=5)) + r'</p>\s*'
        r'<p class="acciones">\s*<a class="boton boton-accion" href="/v/tok\?desde=10">'
        + re.escape(textos.VER_MAS_DIAS) + r'</a>', html), "la paginación va en dos líneas: el hecho y, aparte, el enlace"

    siguiente = cliente.get("/v/tok?desde=10").get_data(as_text=True)
    assert siguiente.count("<h2>Resolución ") == 5
    assert textos.VER_DIAS_POSTERIORES in siguiente
    # La última página (revisión de B329): su enlace también va en su caja y es
    # un enlace como los otros. Antes solo se miraba la subcadena. Desde B334 (2)
    # el texto es «posteriores» y es lo ÚNICO que ofrece: ni la frase de «más
    # días» ni el enlace hacia atrás.
    assert re.search(
        r'<div class="paginacion">\s*<p class="acciones">\s*'
        r'<a class="boton boton-accion" href="/v/tok\?desde=0">'
        + re.escape(textos.VER_DIAS_POSTERIORES) + r'</a>\s*</p>\s*</div>', siguiente), (
        "la última página ofrece volver a los movimientos posteriores en su caja")
    assert textos.VER_MAS_DIAS not in siguiente


def test_la_navegacion_de_la_historia_ofrece_anteriores_y_posteriores_segun_la_pagina(
        montar):
    """B334 (2), 10/10/2026, decisión del responsable. Tres páginas, porque la del
    medio es la única que ofrece las dos y la única que ordena el sentido de cada
    una: «anteriores» va hacia atrás (desde + 10) y «posteriores» vuelve hacia la
    más reciente (desde - 10, nunca menos de 0).

    LA PRIMERA no ofrece «posteriores» —no hay nada más reciente— y la ÚLTIMA no
    ofrece «anteriores» ni la frase de «N días más», que desaparece cuando no hay
    más hacia atrás. Sin flechas (B326).
    """
    veinticinco = [mov("Decreto", f"{n}/2026", date(2026, 8, n)) for n in range(1, 26)]
    cliente, _ = montar(fila(nivel="MAS"), veinticinco)
    primera = cliente.get("/v/tok").get_data(as_text=True)
    media = cliente.get("/v/tok?desde=10").get_data(as_text=True)
    ultima = cliente.get("/v/tok?desde=20").get_data(as_text=True)

    def anteriores(d):
        return f'<a class="boton boton-accion" href="/v/tok?desde={d}">{textos.VER_MAS_DIAS}</a>'

    def posteriores(d):
        return f'<a class="boton boton-accion" href="/v/tok?desde={d}">{textos.VER_DIAS_POSTERIORES}</a>'

    # la primera: solo hacia atrás, con su frase
    assert textos.MAS_DIAS.format(n=15) in primera and anteriores(10) in primera
    assert textos.VER_DIAS_POSTERIORES not in primera
    # la del medio: la frase, «anteriores» y «posteriores», en ese orden
    frase = textos.MAS_DIAS.format(n=5)
    assert frase in media and anteriores(20) in media and posteriores(0) in media
    assert media.index(frase) < media.index(anteriores(20)) < media.index(posteriores(0)), \
        "el orden es la frase, hacia atrás y después hacia lo más reciente"
    # la última: solo volver, y la frase de «N días más» ya no tiene de qué hablar
    assert posteriores(10) in ultima
    assert textos.VER_MAS_DIAS not in ultima
    assert "días más con movimientos" not in ultima


def test_los_botones_de_la_historia_usan_el_componente_compartido(montar):
    """21/10/2026, pedido del responsable: «anteriores» y «posteriores» son dos
    botones del mismo componente que «Ver expediente completo» (B429), juntos
    en un solo `p.acciones`, y no enlaces sueltos."""
    veinticinco = [mov("Decreto", f"{n}/2026", date(2026, 8, n)) for n in range(1, 26)]
    cliente, _ = montar(fila(nivel="MAS"), veinticinco)
    media = cliente.get("/v/tok?desde=10").get_data(as_text=True)
    assert re.search(
        r'<p class="acciones">\s*<a class="boton boton-accion" href="/v/tok\?desde=20">'
        + re.escape(textos.VER_MAS_DIAS) + r'</a>\s*'
        r'<a class="boton boton-accion" href="/v/tok\?desde=0">'
        + re.escape(textos.VER_DIAS_POSTERIORES) + r'</a>\s*</p>', media)
    assert 'class="accion" href="/v/tok?desde=' not in media


def test_los_dias_sin_resolucion_van_solo_en_el_recorrido(montar):
    """B1134 (d): un solo recorrido con la fecha de cada paso; un día sin resolución ni edicto no tiene tarjeta."""
    movs = [mov("Mesa De Giro", None, date(2026, 9, 3)), mov("Oficina Actuaria", None, date(2026, 9, 2)),
            mov("Decreto", "5/2026", date(2026, 9, 1))]
    cliente, _ = montar(fila(nivel="MAS", movimientos_totales=3), movs)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert estado_dice(html, "03/09/2026", "Mesa De Giro")
    assert [r.split(":")[0].strip() for r in recorridos(html)] == ["03/09/2026", "02/09/2026"]
    assert "<h2>El " not in html and html.count("<h2>Resolución 5/2026 del 01/09/2026</h2>") == 1
    assert "3 movimientos en 3 días" not in html and 'class="ficha__movimientos"' not in html


def test_la_primera_pagina_cubre_diez_dias_en_el_recorrido(montar):
    """La página cubre diez días, y «Hay N días más» se cuenta sobre eso."""
    quince = [mov(["Mesa De Giro", "Oficina Actuaria"][n % 2], None, date(2026, 8, n)) for n in range(1, 16)]
    cliente, _ = montar(fila(nivel="MAS"), quince)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert textos.MAS_DIAS.format(n=5) in html, "quedan cinco"
    assert '<a class="boton boton-accion" href="/v/tok?desde=10">' in html
    assert len(recorridos(html)) == politicas.DIAS_POR_PAGINA


def test_el_dia_actual_se_muestra_si_la_tarjeta_de_estado_no_esta(montar):
    """B334 (3): ocultar el día actual vale SOLO donde está la tarjeta de estado,
    que es la primera página (B334 (1)). Con once edictos más nuevos que el día
    actual, ese día cae en la segunda página, donde no hay tarjeta de estado: ahí
    se muestra, porque ocultarlo dejaría a la persona sin saber dónde está.
    """
    quieto = [mov("Mesa De Giro", None, date(2026, 8, 3)),
              mov("Oficina Actuaria", None, date(2026, 8, 2))]
    edictos = [{"fecha": date(2026, 9, d), "hasta": date(2026, 9, d), "publicaciones": 1,
                "huella": f"h{d}", "token": f"t{d}"} for d in range(1, 12)]
    cliente, _ = montar(fila(nivel="MAS"), quieto, edictos=edictos)
    segunda = cliente.get("/v/tok?desde=10").get_data(as_text=True)
    assert not ficha_estado(segunda), "el control: no hay línea de estado"
    assert any("03/08/2026" in r and "Mesa de giro" in r for r in recorridos(segunda))


def test_la_tarjeta_de_estado_solo_va_en_la_primera_pagina(montar):
    """B334 (1), 10/10/2026, decisión del responsable: «Último movimiento:» dice
    dónde está el expediente AHORA, y en la segunda página en adelante se leía
    como lo último de esa página. Queda la carátula, que es la identidad.

    EL CASO TIENE QUE DAR LA TARJETA EN LA PRIMERA: doce días y el más nuevo con
    una sola oficina, así que `ubicacion` existe. Con un decreto al final no hay
    tarjeta ni en la primera y el test no podría fallar (14.3). Se cuenta el
    ELEMENTO y no la frase: la hoja de estilo va inline en cada página.
    """
    doce = [mov("Mesa De Giro", None, date(2026, 8, n)) for n in range(1, 13)]
    cliente, _ = montar(fila(nivel="MAS"), doce)
    primera = cliente.get("/v/tok").get_data(as_text=True)
    segunda = cliente.get("/v/tok?desde=10").get_data(as_text=True)
    [linea] = ficha_estado(primera)
    assert linea == f"{textos.LO_NUEVO_ESTA_EN} Mesa de giro", "el control: la primera sí la lleva"
    assert not ficha_estado(segunda), "la segunda página no repite el estado actual"
    assert textos.LO_NUEVO_ESTA_EN not in segunda
    assert "divorcio" in segunda and "999-99999/2099" in segunda, \
        "la carátula, que es la identidad, sigue en todas las páginas"


def test_el_recorrido_del_dia_se_ve_entero_y_cada_oficina_se_toca(montar):
    """El nivel decide qué días se muestran, no qué se ve dentro de un día:
    quien pidió menos avisos igual ve todas las oficinas del día que sí le
    avisamos. Desde B975 (respuesta 2 = B, 29/11/2026) cada oficina con explicación es un enlace a ella en
    el glosario plegado, y la explicación está ahí, con el `id` al que apunta el enlace."""
    from scripts.movimientos import clasificar
    cliente, _ = montar(fila(nivel="MENOS"),
                        [mov("Decreto", "5/2026"), mov("Mesa De Giro"),
                         mov("Oficina Actuaria")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    [linea] = recorridos(html)
    glosario = html[html.index('<details class="glosario" id="glosario">'):]
    for tipo in ("Mesa de giro", "Oficina actuaria"):
        ancla = dias.ancla_oficina(tipo)
        assert f'<a href="#{ancla}">{tipo}</a>' in linea
        assert f'<dt id="{ancla}">{tipo}</dt>' in glosario
        assert clasificar(tipo)["detalle"] in glosario
    # El decreto no es una oficina.
    assert "Decreto" not in linea


@pytest.mark.parametrize("oficinas, esperado", [
    (["Mesa De Giro", "Notificaciones"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones y por último a Oficina actuaria"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria", "Despacho Del Juez"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones, a Oficina actuaria y por "
     "último a Despacho del juez"),
])
def test_la_ficha_dice_el_recorrido_con_la_misma_frase_con_dos_tres_y_cuatro_oficinas(
        montar, oficinas, esperado):
    """B330 (b): `paso_oficinas`, la frase de la ficha, es uno de los tres
    lugares donde se arma aparte de la visible. El revisor la mutó a mano y los
    archivos de tests siguieron en verde. El último día termina en un decreto,
    que es cuando no hay una oficina que nombrar y la ficha dice el recorrido.
    **La frase está escrita acá** (14.3).

    **SE MIDE EL PÁRRAFO DE LA FICHA Y NO LA PÁGINA** (B330, lo encontró la
    mutación, no la lectura): la misma frase sale en tres lugares de `/v/tok` —la
    ficha, el título del día de «Qué pasó» (con «, y ahí quedó» detrás) y la línea
    del lector de pantalla—, así que `esperado in html` pasaba con la ficha rota
    porque lo decían los otros dos."""
    import re
    movs = [mov(o) for o in oficinas] + [mov("Decreto", "5/2026")]
    cliente, _ = montar(fila(nivel="MAS"), movs)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert ficha_estado(html) == [f"{textos.ESTADO_ROTULO} {esperado}."]


@pytest.mark.parametrize("oficinas, esperado", [
    (["Mesa De Giro", "Notificaciones"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones y por último a Oficina actuaria"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria", "Despacho Del Juez"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones, a Oficina actuaria y por "
     "último a Despacho del juez"),
])
def test_la_pagina_de_una_resolucion_no_lleva_el_ultimo_movimiento(
        montar, oficinas, esperado):
    """B975 (B973, E3: «todo con tus sugerencias»): «Último movimiento» no es de esa resolución y ya
    se leyó en el expediente, así que la página de una resolución no lo lleva. El control es la página del
    expediente con los mismos movimientos, que sí lo dice."""
    movs = [mov(o) for o in oficinas] + [mov("Decreto", "3031/2026")]
    cliente, _ = montar(fila(nivel="MAS"), movs, decretos=DECRETOS)
    assert ficha_estado(cliente.get("/v/tok").get_data(as_text=True)) == [f"{textos.ESTADO_ROTULO} {esperado}."]
    html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert not ficha_estado(html) and textos.ESTADO_ROTULO not in html and esperado not in html


def test_las_oficinas_del_dia_son_un_recorrido_ORDENADO(montar):
    """B228 (21/09/2026): desde B138 el orden dentro del día es dato, así que
    el recorrido vuelve a ser `ol` (B193 lo había pasado a `ul` cuando el orden
    no constaba). El rótulo lo dice, el lector de pantalla recibe la secuencia
    en palabras, las flechas le quedan ocultas y la última dice «acá quedó».

    Se mide sobre el HTML del recorrido y no sobre la página entera, porque la
    página tiene otra lista, la del índice de las preguntas, que no es esto.
    """
    cliente, _ = montar(fila(nivel="MAS"),
                        [mov("Mesa De Giro"), mov("Oficina Actuaria"),
                         mov("Despacho Del Juez")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    # B975 (B973, E4): una línea de texto, en el orden del Poder Judicial, con las flechas ocultas para el lector de
    # pantalla, que oye comas, y «acá quedó» solo para él después de la última.
    [recorrido] = recorridos(html)
    assert textos.RECORRIDO_LINEA not in recorrido
    FECHA = recorrido.split(":")[0].strip()
    visible = " ".join(re.sub(r'<span class="solo-lector">.*?</span>|<[^>]+>', "", recorrido).split())
    assert visible == f"{FECHA}: Mesa de giro → Oficina actuaria → Despacho del juez"
    oido = " ".join(re.sub(r'<span aria-hidden="true">.*?</span>|<[^>]+>', "", recorrido).split())
    assert oido == (f"{FECHA}: Mesa de giro, Oficina actuaria, Despacho del juez "
                    f"({textos.RECORRIDO_ULTIMA})")
    assert recorrido.count('<span aria-hidden="true"> → </span>') == 2, "una flecha entre cada par, oculta"


def test_si_el_dia_termina_en_una_resolucion_ninguna_oficina_dice_aca_quedo(montar):
    """B228: «acá quedó» es la última OFICINA solo si el día terminó ahí."""
    cliente, _ = montar(fila(nivel="MAS"), [mov("Mesa De Giro"), mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert 'class="paso paso--ultimo' not in html and textos.RECORRIDO_ULTIMA not in html


@pytest.mark.parametrize("movs, con_marca", [
    # Dos días que terminan en una oficina: solo el último.
    ([mov("Mesa De Giro", fecha=date(2026, 9, 8)), mov("Oficina Actuaria", fecha=date(2026, 9, 9))], ["09/09/2026"]),
    # Después hubo un día con solo una resolución, que no tiene renglón: ninguna oficina anterior es donde quedó.
    ([mov("Mesa De Giro", fecha=date(2026, 9, 8)), mov("Decreto", "5/2026", fecha=date(2026, 9, 9))], []),
])
def test_aca_quedo_va_en_un_solo_dia(montar, movs, con_marca):
    """B1147: «Por dónde pasó» decía «acá quedó» en cada día terminado en una oficina, y quien lo escucha no sabía
    dónde está el expediente. Va solo en el día de «Está en»."""
    cliente, _ = montar(fila(nivel="MAS"), movs, decretos=DECRETOS)
    renglones = recorridos(cliente.get("/v/tok").get_data(as_text=True))
    assert renglones, "sin recorrido el test no mira nada"
    assert [r.split(":")[0].strip() for r in renglones if textos.RECORRIDO_ULTIMA in r] == con_marca


def test_la_explicacion_va_una_vez_en_el_glosario_y_cada_dia_la_enlaza(montar):
    """LA REGLA CAMBIÓ el 14/09/2026 y otra vez el 29/11/2026 (B975, respuesta 2 = B). Hasta B975 la
    explicación iba adentro de cada oficina tocable, así que salía en cada día que pasó por ahí. Ahora va una sola vez
    por página, en el glosario plegado, y cada día que pasó por esa oficina la enlaza."""
    from scripts.movimientos import clasificar
    detalle = clasificar("Notificaciones")["detalle"]
    # DOS OFICINAS POR DÍA desde el 06/10/2026: con una sola el recorrido no se
    # dibuja, porque el chip repetiría el título del día (corrección del
    # responsable). Lo que este test mira —que la explicación viva adentro del
    # chip— necesita que el chip exista.
    cliente, _ = montar(fila(nivel="MAS"),
                        [mov("Notificaciones", fecha=date(2026, 9, 2)),
                         mov("Mesa De Giro", fecha=date(2026, 9, 2)),
                         mov("Notificaciones", fecha=date(2026, 9, 3)),
                         mov("Mesa De Giro", fecha=date(2026, 9, 3))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "02/09/2026" in html and "03/09/2026" in html
    ancla = dias.ancla_oficina("Notificaciones")
    assert html.count(detalle[:60]) == 1, "una vez, en el glosario"
    assert html.count(f'<dt id="{ancla}">') == 1
    assert sum(r.count(f'<a href="#{ancla}">Notificaciones</a>') for r in recorridos(html)) == 2, "un enlace por día"
    assert '<details class="oficina"' not in html and '<p class="explicacion">' not in html


def test_una_oficina_que_no_conocemos_va_sin_enlace_y_sin_inventarle_nada(montar):
    """No se le inventa una explicación, y desde B975 (B973, E3) tampoco se dice «Todavía no tenemos la explicación
    de esta oficina», que no le decía nada a nadie: va con su nombre, sin enlace, y no entra al glosario. La conocida
    del mismo día sí se enlaza (el control)."""
    cliente, _ = montar(fila(nivel="MAS"),
                        [mov("Casillero Inventado"), mov("Mesa De Giro")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    [linea] = recorridos(html)
    assert "Casillero inventado" in linea and "Casillero inventado</a>" not in linea
    assert f'<a href="#{dias.ancla_oficina("Mesa de giro")}">Mesa de giro</a>' in linea
    assert dias.ancla_oficina("Casillero inventado") not in html
    assert textos.OFICINA_SIN_EXPLICACION not in html


def test_la_oficina_de_senal_alta_se_marca_en_el_recorrido_y_no_se_repite(montar):
    """LA REGLA CAMBIÓ el 14/09/2026. Con el recorrido a la vista, la línea
    destacada repetía la oficina que ya estaba abajo. Ahora la oficina de
    señal alta se marca en el recorrido, y el decreto del día no la tapa."""
    import re
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "5/2026"),
                                            mov("Alguacil"), mov("Mesa De Giro")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert '<div class="destacado">' not in html
    assert "Estuvo con el alguacil" not in html
    # B975: en la línea del recorrido, en negrita.
    [linea] = recorridos(html)
    assert re.search(r'<strong>(<a href="#[^"]+">)?Alguacil(</a>)?</strong>', linea)
    assert not re.search(r'<strong>(<a href="#[^"]+">)?Mesa de giro', linea)


def test_ningun_dia_cuenta_las_oficinas_que_muestra_abajo(montar):
    """LA REGLA CAMBIÓ el 14/09/2026. Cada día decía "pasó por N oficinas" y
    abajo listaba esas mismas oficinas. Mismo caso, expectativa nueva: el
    conteo no está, y cada día sigue mostrando su recorrido."""
    cliente, _ = montar(fila(nivel="MAS"),
                        [mov("Decreto", "5/2026", date(2026, 9, 2)), mov("Mesa De Giro", fecha=date(2026, 9, 2)),
                         mov("Oficina Actuaria", fecha=date(2026, 9, 2)),
                         mov("Decreto", "6/2026", date(2026, 9, 3)), mov("Mesa De Giro", fecha=date(2026, 9, 3)),
                         mov("Oficina Actuaria", fecha=date(2026, 9, 3))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "oficinas del juzgado" not in html
    # Cada día sigue mostrando su recorrido (B975: una línea por día, cada oficina enlazada a su explicación).
    assert [("Mesa de giro</a>" in r, "Oficina actuaria</a>" in r) for r in recorridos(html)] == [(True, True)] * 2


def test_con_una_sola_oficina_no_se_cuenta_nada(montar):
    """El caso que importa: "pasó por 1 oficinas" es el error que se colaría.
    Este test existía con dos movimientos por día y se cambió para que
    pasara; el caso de una oficina quedó sin cubrir (sección 14.3)."""
    cliente, _ = montar(fila(nivel="MAS"),
                        [mov("Decreto", "5/2026", date(2026, 9, 2)),
                         mov("Mesa De Giro", fecha=date(2026, 9, 2)),
                         mov("Mesa De Giro", fecha=date(2026, 9, 2))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "oficinas del juzgado" not in html


# --- nivel y glosario -------------------------------------------------------

def test_la_pagina_muestra_TODOS_los_dias_aunque_el_nivel_sea_MENOS(montar):
    """LA REGLA CAMBIÓ el 20/09/2026 (B167, decisión del responsable, la
    salida (i)), no el test para que pase. Este test decía lo contrario —que el
    nivel decide qué días se muestran en la PÁGINA— y con eso **un día de pura
    Mesa De Giro no aparecía en la página de alguien en `MENOS`**: veía una
    nota diciendo que faltaban días y nada más. O sea que «el detalle está a un
    clic» era cierto solo en `MAS`.

    LA REGLA QUE MANDA YA ESTABA ESCRITA, y es la misma que pone `/ultimos` en
    `MAS`: **el nivel gobierna lo que EMPUJAMOS, no lo que la persona puede
    pedir** (secciones 7 y 8). Abrir esta página es pedir ver, y quien pidió
    menos mensajes es el que peor puede permitirse no encontrar lo que fue a
    buscar.

    LO QUE EL NIVEL SIGUE DECIDIENDO es qué días le avisamos, y eso pasa antes,
    al armar el aviso. Mismo caso, expectativa nueva.
    """
    cliente, _ = montar(fila(nivel="MENOS"),
                        [mov("Mesa De Giro", fecha=date(2026, 9, 2)),
                         mov("Decreto", "5/2026", fecha=date(2026, 9, 3))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "03/09/2026" in html
    assert "02/09/2026" in html


def test_el_glosario_no_resalta_el_apellido(montar):
    """'VISTA' es parte de un nombre propio en el decreto de prueba. Colgarle
    una definición jurídica al apellido de un tercero es el error a evitar."""
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert '<a class="termino" href="#def-fs">fs. 89</a>' in html
    assert ">VISTA<" not in html
    assert "RODRIGUEZ VISTA, JUAN" in html   # el nombre se muestra tal cual


def test_el_glosario_define_lo_que_encontro(montar):
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert textos.GLOSARIO_TITULO in html
    assert 'id="def-fs"' in html
    assert "fojas" in html


# --- baja y seguir ----------------------------------------------------------

def test_el_get_de_baja_no_ejecuta_nada(montar):
    """Los escáneres de correo hacen GET a los links del mail. Acá una baja
    accidental deja a la persona sin enterarse de su propio juicio, y sin
    enterarse de que dejó de enterarse."""
    cliente, repo = montar(fila(tipo="baja", vence_at=None))
    r = cliente.get("/b/tok")
    assert r.status_code == 200
    assert textos.BAJA_TITULO in r.get_data(as_text=True)
    assert repo.escrito == []


def test_el_post_de_baja_ejecuta(montar):
    """El mismo POST que manda List-Unsubscribe-Post: desde el cliente de mail
    sigue siendo un clic, sin pantalla intermedia."""
    cliente, repo = montar(fila(tipo="baja", vence_at=None))
    r = cliente.post("/b/tok")
    assert textos.BAJA_HECHA_TITULO in r.get_data(as_text=True)
    assert ("dar_de_baja", 1) in repo.escrito


def test_la_baja_es_idempotente(montar):
    cliente, repo = montar(fila(tipo="baja", vence_at=None))
    cliente.post("/b/tok")
    r = cliente.post("/b/tok")
    assert r.status_code == 200
    assert repo.escrito.count(("dar_de_baja", 1)) == 2


def test_la_baja_dice_de_que_expediente_y_deja_volver_a_seguirlo(montar):
    """Auditoría visual, 23/12/2026: «Baja hecha» no decía cuál expediente ni dejaba deshacer sin recordar el número."""
    cliente, repo = montar(fila(tipo="baja", vence_at=None, usuario_id=7))
    html = cliente.post("/b/tok").get_data(as_text=True)
    assert textos.BAJA_HECHA_EXPEDIENTE.format(iue=fila()["iue"]) in html
    assert 'action="/b/tok/volver"' in html and textos.BAJA_VOLVER_BOTON in html


def test_volver_a_seguirlo_reactiva_esa_suscripcion_y_respeta_el_tope(montar):
    cliente, repo = montar(fila(tipo="baja", vence_at=None, usuario_id=7))
    repo.expedientes_de_la_cuenta = lambda conn, uid: []
    repo.volver_a_seguir = lambda conn, uid, sid: repo.escrito.append(("volver", uid, sid)) or "alias"
    html = cliente.post("/b/tok/volver").get_data(as_text=True)
    assert ("volver", 7, 1) in repo.escrito and fila()["iue"] in html
    repo.expedientes_de_la_cuenta = lambda conn, uid: [{}] * 3
    r = cliente.post("/b/tok/volver")
    assert r.status_code == 409 and textos.BAJA_VOLVER_NO in r.get_data(as_text=True)


# --- el lote del aviso, y el estado actual ----------------------------------

def test_la_vista_muestra_el_lote_de_su_aviso(montar):
    """Alguien que abre un mail de hace tres semanas tiene que leer la
    resolución que ese mail anunciaba, no la última que haya."""
    cliente, _ = montar(fila(),
                        movimientos=[mov("Decreto", "5/2026")],
                        ultimos=[mov("Notificaciones"), mov("Despacho")])   # hay más que el aviso: el botón se ofrece
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "Resolución:" in html
    # Nada se movió después del aviso: «Último movimiento» ya lo dice, y la
    # tarjeta «Desde el aviso…» no sale (B714). La salida nuestra es el único
    # botón lleno, al pie.
    assert "Desde el aviso del" not in html
    assert "Acá tenés el detalle del aviso" not in html
    assert textos.VER_EXPEDIENTE_COMPLETO in html


def test_el_estado_actual_va_por_separado_y_dice_que_es(montar):
    cliente, _ = montar(fila(),
                        movimientos=[mov("Decreto", "5/2026")],
                        ultimos=[mov("Alguacil")])
    html = cliente.get("/v/tok/actual").get_data(as_text=True)
    # EL DÍA ACTUAL, QUIETO, YA NO TIENE TARJETA PROPIA (B334 (3), 10/10/2026,
    # decisión del responsable): una sola oficina, sin resolución y sin edicto,
    # y la tarjeta de estado de abajo ya dice la fecha y la oficina. ANTES este
    # test exigía su título «pasó por Alguacil», que era la repetición que se
    # sacó: el caso se conserva y lo que espera es lo nuevo. El título de un día
    # que SÍ se muestra (frase decidida de B228 y B300, sin punto final por
    # B247) lo ejercen los tests de las páginas con varios días.
    # B927: el título de ese día sería «El 03/09/2026: Alguacil».
    assert "<h2>El 03/09/2026: Alguacil</h2>" not in html and "pasó por Alguacil" not in html
    assert textos.DIA_TRAMITE not in html
    assert estado_dice(html, "03/09/2026", "Alguacil")
    # La ficha ya dice dónde está y cuándo lo miramos: no hace falta la nota
    assert "puede ser distinto de lo que decía el aviso" not in html
    assert textos.VOLVER_AL_AVISO in html


def test_token_sin_envio_cae_al_ultimo_lote(montar):
    """Tokens emitidos antes de que existiera `tokens.envio_id`."""
    cliente, _ = montar(fila(envio_id=None, lote=None),
                        movimientos=[], ultimos=[mov("Decreto", "5/2026")])
    assert "Resolución:" in cliente.get("/v/tok").get_data(as_text=True)


def test_sin_lote_no_dice_que_esto_decia_el_aviso(montar):
    """Cae al último lote, así que la nota del aviso sería falsa: no estamos
    mostrando lo que decía ningún aviso."""
    cliente, _ = montar(fila(envio_id=None, lote=None),
                        movimientos=[], ultimos=[mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "Acá tenés el detalle del aviso" not in html
    assert "aviso del" not in html, "sin lote no hay aviso que fechar"
    assert "puede ser distinto de lo que decía el aviso" not in html
    # y no se ofrece una salida que lleva al mismo lugar
    assert textos.VER_EXPEDIENTE_COMPLETO not in html
    assert textos.VOLVER_AL_AVISO not in html


# --- renovación del link ----------------------------------------------------

def test_link_vencido_ofrece_el_boton_y_no_manda_nada_solo(montar):
    cliente, repo = montar(fila(vence_at=AHORA - timedelta(days=1)))
    r = cliente.get("/v/tok")
    assert r.status_code == 410
    html = r.get_data(as_text=True)
    assert textos.LINK_VENCIDO_BOTON in html
    assert '/v/tok/renovar' in html
    assert repo.escrito == []


def test_el_post_de_renovar_encola_con_el_lote_del_aviso(montar):
    cliente, repo = montar(fila(vence_at=AHORA - timedelta(days=1)))
    r = cliente.post("/v/tok/renovar")
    assert textos.RENOVACION_PEDIDA_TITULO in r.get_data(as_text=True)
    # el lote es el del aviso original, no hoy: así el link nuevo abre lo mismo
    assert ("encolar_renovacion", 1, date(2026, 9, 8)) in repo.escrito


def test_renovar_despacha_en_el_acto_lo_que_encolo_y_solo_por_correo(montar):
    """B257 (10/10/2026): quien tocó «mandame un correo nuevo» lo está
    esperando, y el sender corre cada 15 minutos. Se despacha el id que
    devolvió el repositorio —el del envío recién encolado— y solo con el
    transporte de correo, que es el único que arma esta app."""
    cliente, repo = montar(fila(vence_at=AHORA - timedelta(days=1)))
    cliente.post("/v/tok/renovar")
    assert repo.despachados == [(4242, ["email"])]


def test_si_el_despacho_en_el_acto_falla_la_pagina_responde_igual(montar, monkeypatch):
    """Lo pedido ya está en la cola: si esto falla, el sender lo manda en su
    corrida y la persona ve lo mismo. Un 500 acá le diría que no se pidió."""
    cliente, repo = montar(fila(vence_at=AHORA - timedelta(days=1)))

    def rompe(*a, **k):
        raise RuntimeError("sin SES")

    monkeypatch.setattr(mod_app.sender_envio, "despachar_ahora", rompe)
    r = cliente.post("/v/tok/renovar")
    assert r.status_code == 200
    assert textos.RENOVACION_PEDIDA_TITULO in r.get_data(as_text=True)
    assert ("encolar_renovacion", 1, date(2026, 9, 8)) in repo.escrito


def test_renovar_tiene_rate_limit_propio_por_ip(montar):
    """Cada permiso acá es un mail que sale a una casilla que puede no ser
    de quien pide."""
    cliente, _ = montar(fila(vence_at=AHORA - timedelta(days=1)))
    codigos = [cliente.post("/v/tok/renovar").status_code for _ in range(8)]
    assert 429 in codigos


def test_renovar_pasa_por_el_tope_global_de_mails(montar, monkeypatch):
    """Además del tope de tres por día por suscripción, un tope por hora para
    todo el sistema: contra un programa con muchos links (sección 8). Sin
    encolar nada, y sin hablar del número."""
    monkeypatch.setattr(mod_app.politicas, "MAX_MAILS_RENOVACION_HORA", 0)
    cliente, repo = montar(fila(vence_at=AHORA - timedelta(days=1)))
    r = cliente.post("/v/tok/renovar")
    assert r.status_code == 503
    assert textos.RENOVACION_TOPE_GLOBAL_TITULO in r.get_data(as_text=True)
    assert not any(e[0] == "encolar_renovacion" for e in repo.escrito)


def test_seguir_mantiene_activa(montar):
    cliente, repo = montar(fila(tipo="seguir",
                                vence_at=AHORA + timedelta(days=5)))
    r = cliente.get("/s/tok")
    assert textos.SEGUIR_HECHO_TITULO in r.get_data(as_text=True)
    assert ("mantener_activa", 1) in repo.escrito


def test_seguir_ya_usado_muestra_igual_el_resultado(montar):
    """Si un prefetch lo consumió, la acción que ejecutó es la que la persona
    quería."""
    cliente, repo = montar(fila(tipo="seguir", usado_at=AHORA,
                                vence_at=AHORA + timedelta(days=5)))
    r = cliente.get("/s/tok")
    assert textos.SEGUIR_HECHO_TITULO in r.get_data(as_text=True)
    assert repo.escrito == []


def test_seguir_vencido_explica_que_ya_se_dio_de_baja(montar):
    cliente, _ = montar(fila(tipo="seguir", vence_at=AHORA - timedelta(days=1)))
    r = cliente.get("/s/tok")
    assert r.status_code == 410
    html = r.get_data(as_text=True)
    assert textos.SEGUIR_VENCIDO_TITULO in html
    assert "dejamos de seguir" in " ".join(html.split())


# --- B288: el contador de demanda de la explicación -------------------------
#
# R3 decide entre modelo local y comercial «cuando sepamos el volumen real de
# pedidos», y dice que ese número se mide desde el primer día sin implementar
# nada del modelo. No existía: ni botón, ni ruta, ni clave.


def test_el_boton_de_explicacion_cuenta_y_no_genera_nada(montar):
    """LO QUE ESTE ÍTEM NO HACE es tan importante como lo que hace: no llama a
    ningún modelo y no muestra nada nuevo del decreto."""
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    r = cliente.post("/v/tok/explicacion")
    html = r.get_data(as_text=True)
    assert textos.EXPLICACION_ANOTADA_TITULO in html
    assert textos.EXPLICACION_ANOTADA_CUERPO in " ".join(html.split())


def test_el_pedido_de_explicacion_se_cuenta_por_pantalla(montar):
    """Sin la pantalla, el número de hoy cambia de significado el día que el
    botón vaya a otro lado. Lo que NUNCA lleva es el expediente (R2)."""
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    conn = dobles.ConexionFalsa()
    mod_app.psycopg.connect = lambda *a, **k: conn
    cliente.post("/v/tok/explicacion")
    assert metricas.explicacion_pedida("decreto") in dobles.contadas(conn)


def _cobertura(conn):
    """Lo que se contó del glosario en esa conexión, por clave."""
    claves = (metricas.GLOSARIO_DECRETOS_ABIERTOS,
              metricas.GLOSARIO_DECRETOS_CON_TERMINOS, metricas.GLOSARIO_TERMINOS)
    return {k: sum(_contados(conn, k)) for k in claves}


def test_abrir_la_pagina_cuenta_la_cobertura_del_glosario_sin_guardar_ninguna_palabra(
        montar):
    """B53 (aprobada por el responsable el 10/10/2026 en esta forma): dos decretos
    abiertos, los dos con texto y tres términos resaltados cada uno. Solo se
    guardan NÚMEROS (R2): ninguna palabra y ningún dato de qué decreto fue."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026"),
                                              mov("Decreto", "2849/2026",
                                                  fecha=date(2026, 8, 27))])
    conn = dobles.ConexionFalsa()
    mod_app.psycopg.connect = lambda *a, **k: conn
    cliente.get("/v/tok")
    assert _cobertura(conn) == {metricas.GLOSARIO_DECRETOS_ABIERTOS: 2,
                                metricas.GLOSARIO_DECRETOS_CON_TERMINOS: 2,
                                metricas.GLOSARIO_TERMINOS: 6}
    for sql, params in conn.ejecutado:
        if params and "metricas_diarias" in sql and params[1].startswith("glosario"):
            assert isinstance(params[2], int), "solo conteos"


def test_un_decreto_sin_terminos_cuenta_como_abierto_y_no_como_cubierto(montar):
    """Es lo que da el denominador de la cobertura: sin esto, un glosario corto se
    leería igual que uno completo."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")],
                        decreto_texto="Agréguese. Cúmplase.")
    conn = dobles.ConexionFalsa()
    mod_app.psycopg.connect = lambda *a, **k: conn
    cliente.get("/v/tok")
    assert _cobertura(conn) == {metricas.GLOSARIO_DECRETOS_ABIERTOS: 1,
                                metricas.GLOSARIO_DECRETOS_CON_TERMINOS: 0,
                                metricas.GLOSARIO_TERMINOS: 0}


def test_un_decreto_que_no_llego_no_baja_la_cobertura(montar):
    """Sin texto no hay nada que cubrir: contarlo como abierto bajaría el número
    sin que el glosario tenga nada que ver (14.5)."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")], rompe=True)
    conn = dobles.ConexionFalsa()
    mod_app.psycopg.connect = lambda *a, **k: conn
    assert cliente.get("/v/tok").status_code == 200
    assert _cobertura(conn) == {metricas.GLOSARIO_DECRETOS_ABIERTOS: 0,
                                metricas.GLOSARIO_DECRETOS_CON_TERMINOS: 0,
                                metricas.GLOSARIO_TERMINOS: 0}


def test_la_pagina_de_una_resolucion_cuenta_la_cobertura_con_la_misma_definicion(
        montar):
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")],
                        decretos=DECRETOS)
    conn = dobles.ConexionFalsa()
    mod_app.psycopg.connect = lambda *a, **k: conn
    cliente.get("/v/tok/decreto/3031/2026")
    assert _cobertura(conn) == {metricas.GLOSARIO_DECRETOS_ABIERTOS: 1,
                                metricas.GLOSARIO_DECRETOS_CON_TERMINOS: 1,
                                metricas.GLOSARIO_TERMINOS: 3}


def test_el_boton_va_debajo_del_texto_de_la_resolucion(montar):
    """R3, condición 5: el orden fijo existe porque si una explicación se
    equivoca, el único que puede darse cuenta es quien leyó el original."""
    cliente, _ = montar(fila(), decretos=DECRETOS)
    cuerpo = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert textos.EXPLICACION_BOTON in cuerpo
    assert cuerpo.index("resolucion") < cuerpo.index(textos.EXPLICACION_BOTON)


def test_b618_la_linea_de_arriba_del_boton_dice_lo_que_hace_hoy(montar):
    """B618 (6), (auditoría visual: la aclaración iba en gris chico, después): una línea en letra normal ANTES del botón, asociada a él, que dice que todavía no se explican resoluciones y que tocarlo cuenta que se necesita."""
    cliente, _ = montar(fila(), decretos=DECRETOS)
    cuerpo = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert textos.EXPLICACION_AVISO == "Todavía no explicamos resoluciones; tocarlo nos dice que lo necesitás."
    assert f'<p id="explicacion-aviso">{textos.EXPLICACION_AVISO}</p>' in cuerpo
    assert cuerpo.index(textos.EXPLICACION_AVISO) < cuerpo.index(textos.EXPLICACION_BOTON)
    assert 'aria-describedby="explicacion-aviso"' in cuerpo


def test_sin_texto_del_juzgado_no_hay_boton(montar):
    """Un decreto que no se pudo traer no tiene nada que explicar: el botón ahí
    ofrecería entender algo que no está en la pantalla."""
    cliente, _ = montar(fila(), decretos=DECRETOS, rompe=True)
    cuerpo = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert textos.PJ_CAIDO_SIN_DATO in cuerpo      # B465: su propia consulta falló
    assert textos.EXPLICACION_BOTON not in cuerpo


def test_un_decreto_sin_texto_que_el_servicio_contesta_vacio_sigue_con_el_texto_generico(montar):
    """No toda falta de texto es una caída: si el servicio contestó y no hay nada, no se acusa al Poder Judicial."""
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto="")
    cuerpo = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert textos.RESOLUCION_NO_DISPONIBLE in cuerpo and textos.PJ_CAIDO_SIN_DATO not in cuerpo


def test_el_boton_no_promete_un_aviso(montar):
    """El contador no guarda quién apretó, así que no hay a quién avisarle: una
    promesa de acción futura necesita qué la cumple y quién se entera (14.5)."""
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    html = cliente.post("/v/tok/explicacion").get_data(as_text=True)
    bajo = " ".join(html.split()).lower()
    for promesa in ("te avisamos", "te vamos a avisar", "te avisaremos"):
        assert promesa not in bajo


# --- consulta con abogado ---------------------------------------------------

def test_la_ruta_del_boton_de_consulta_ya_no_existe(montar):
    """B144 (10/10/2026, decisión del responsable): el gancho queda solo en el
    bot, con /consulta. Un formulario que alguien dejó abierto antes del cambio
    no puede registrar un interés que la página ya no ofrece."""
    cliente, repo = montar(fila(), [mov("Decreto", "5/2026")])
    r = cliente.post("/v/tok/consulta")
    assert r.status_code in (404, 405)
    assert ("consulta", 1) not in repo.escrito


def test_un_dia_de_tramite_no_repite_el_titulo(montar):
    cliente, _ = montar(fila(nivel="MAS"), [mov("Mesa De Giro", fecha=date(2026, 8, 3)),
                                           mov("Oficina Actuaria", fecha=date(2026, 8, 3))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "Pasó por oficinas internas" not in html


# --- el glosario y las tildes ----------------------------------------------
#
# El PJ escribe sin tildes. El primer decreto real que se leyó dice "Tengase
# presente" y el término del glosario es "téngase presente": no matcheaba, y
# la persona se quedaba sin la explicación de una de las dos frases jurídicas
# de esa resolución. No falla nada: la página sale igual con un término menos
# resaltado, y nadie tiene cómo notarlo.

def test_el_glosario_tolera_que_falte_la_tilde():
    from web import glosario

    t = next(x for x in glosario.TERMINOS if x.frase == "téngase presente")
    assert t.regex().search("se tengase presente lo pedido")
    assert t.regex().search("se téngase presente lo pedido")


def test_tolerar_la_tilde_no_afloja_la_proteccion_de_los_nombres():
    """La protección de los nombres propios es la SENSIBILIDAD A MAYÚSCULAS,
    no la tilde: en estos documentos un apellido aparece como VISTA o Vista.
    Las clases de caracteres son todas minúsculas, así que son ortogonales.

    Quien vea `tolerar_tildes` y piense que ya que estamos conviene agregar
    `IGNORECASE` rompe esto, y desde afuera parece una mejora."""
    from web import glosario

    apellido = glosario.Termino("vista", "definición cualquiera")
    assert not apellido.regex().search("Declara VISTA, Maria")
    assert not apellido.regex().search("El testigo Vista declaro")
    assert apellido.regex().search("se dio vista del expediente")


def test_la_ene_con_virgulilla_no_se_funde():
    """Fundir `ñ` con `n` haría que `ano` y `año` sean lo mismo, y no vale la
    pena por un caso que todavía no vimos."""
    from web import glosario

    assert "ñ" not in glosario.VOCALES and "n" not in glosario.VOCALES


# --- la mayúscula inicial, solo en frases ----------------------------------
#
# El argumento es verificable, y es lo único que lo hace aceptable: un
# apellido es UNA palabra. `VISTA` y `Vista` pueden ser el nombre de un
# tercero; ninguna frase de varias palabras puede serlo.

def test_una_frase_matchea_al_abrir_la_oracion():
    """El primer decreto real dice "Tengase presente" al principio de la
    oración, y con la regla estricta no se resaltaba."""
    from web import glosario

    t = next(x for x in glosario.TERMINOS if x.frase == "téngase presente")
    assert t.regex().search("Tengase presente lo pedido")
    assert t.regex().search("Téngase presente lo pedido")
    assert t.regex().search("se tengase presente lo pedido")


def test_un_termino_de_una_palabra_sigue_con_la_regla_estricta():
    """Ahí está el riesgo entero y no se afloja: es donde un término puede
    coincidir con el apellido de un tercero."""
    from web import glosario

    una = glosario.Termino("vista", "definición cualquiera")
    assert not una.regex().search("Declara VISTA, Maria")
    assert not una.regex().search("Vista la solicitud, se resuelve")
    assert una.regex().search("se dio vista del expediente")


def test_ni_las_frases_matchean_todo_en_mayusculas():
    """Solo la inicial. Un bloque en mayúsculas no es una frase abriendo
    oración, y aflojar ahí no tiene ningún caso que lo justifique."""
    from web import glosario

    t = next(x for x in glosario.TERMINOS if x.frase == "téngase presente")
    assert not t.regex().search("TENGASE PRESENTE lo pedido")


def test_la_relajacion_se_decide_por_cantidad_de_palabras():
    from web import glosario

    assert glosario.Termino("vista", "x").es_frase() is False
    assert glosario.Termino("téngase presente", "x").es_frase() is True


# --- la página de resoluciones ---------------------------------------------

DECRETOS = [{"fecha": date(2026, 9, 8), "decreto": "3031/2026"},
            {"fecha": date(2026, 8, 27), "decreto": "2849/2026"}]


def _muchas_resoluciones(n=60):
    """Más que el tope del bot, de la más nueva a la más vieja."""
    return [{"fecha": date(2026, 9, 28) - timedelta(days=i),
             "decreto": f"{300 - i}/2026"} for i in range(n)]


def test_la_pagina_de_resoluciones_lista_todas_y_no_las_primeras_del_bot(montar):
    """B162 (10/10/2026). El bot, cuando recorta, manda a esta página con «Para
    ver todos», y la nota de la página dice «todas las que registramos». El
    repositorio cortaba en 50 por defecto y la página heredaba el corte sin
    saberlo. Se mira el efecto, que es lo que ve la persona: la más vieja y la
    número 51 tienen que estar."""
    muchas = _muchas_resoluciones()
    cliente, _ = montar(fila(), decretos=muchas)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)
    for d in muchas:
        assert f'/v/tok/decreto/{d["decreto"]}' in html, d["decreto"]
    assert len(muchas) > politicas.DECRETOS_EN_EL_BOT


def test_una_resolucion_mas_vieja_que_el_tope_abre_con_su_fecha(montar):
    """La fecha de la página de una resolución sale de la misma lista que la
    valida. Con el corte, una resolución fuera de las 50 abría sin fecha."""
    muchas = _muchas_resoluciones()
    vieja = muchas[-1]
    cliente, _ = montar(fila(), decretos=muchas)
    html = cliente.get(f'/v/tok/decreto/{vieja["decreto"]}').get_data(as_text=True)
    assert f'Resolución {vieja["decreto"]} del {vieja["fecha"]:%d/%m/%Y}' in html


def test_la_lista_de_resoluciones_no_consulta_al_pj(montar):
    """Traer los dieciocho textos de una serían dieciocho consultas al PJ por
    carga de página, que es la forma exacta de parecer una extracción masiva
    (sección 4). La lista sale de nuestra base."""
    cliente, _ = montar(fila(), decretos=DECRETOS, rompe=True)

    r = cliente.get("/v/tok/decretos")

    assert r.status_code == 200
    cuerpo = r.get_data(as_text=True)
    assert "3031/2026" in cuerpo and "2849/2026" in cuerpo
    # `rompe=True` haría estallar cualquier consulta al PJ.


def test_cada_resolucion_enlaza_a_su_texto(montar):
    cliente, _ = montar(fila(), decretos=DECRETOS)
    cuerpo = cliente.get("/v/tok/decretos").get_data(as_text=True)
    assert '/v/tok/decreto/3031/2026' in cuerpo


def test_abrir_una_resolucion_trae_el_texto_y_lo_glosa(montar):
    cliente, _ = montar(fila(), decretos=DECRETOS)

    cuerpo = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)

    assert "vista personal a la defensa" in cuerpo
    assert textos.GLOSARIO_TITULO in cuerpo


def test_un_decreto_de_otro_expediente_no_se_puede_pedir(montar):
    """El número viene de la URL y no es confiable. Sin el chequeo de
    pertenencia, este endpoint es un proxy para pedirle al PJ cualquier
    resolución de cualquier expediente, y el token deja de acotar a qué da
    acceso."""
    cliente, _ = montar(fila(), decretos=DECRETOS)

    r = cliente.get("/v/tok/decreto/9999/2026")

    assert r.status_code == 404
    assert TEXTO_DECRETO not in r.get_data(as_text=True)


def test_B674_con_un_decreto_ajeno_no_se_lee_nada_antes_del_404(montar, monkeypatch):
    """La pertenencia se comprueba antes que cualquier otra lectura: con un número de otro expediente no se consulta al
    Poder Judicial ni se leen los movimientos ni los edictos (R1 y R2)."""
    cliente, repo = montar(fila(), decretos=DECRETOS)
    pedidos = []
    monkeypatch.setattr(mod_decreto.pj, "consultar_decreto", lambda *a, **k: pedidos.append(a) or TEXTO_DECRETO)

    def no_se_lee(*a, **k):
        raise AssertionError("se leyó antes de comprobar la pertenencia")
    monkeypatch.setattr(repo, "movimientos_para_ver", no_se_lee)
    monkeypatch.setattr(repo, "edictos_del_expediente", no_se_lee)

    assert cliente.get("/v/tok/decreto/9999/2026").status_code == 404
    assert pedidos == []


def test_un_token_de_baja_no_abre_las_resoluciones(montar):
    cliente, _ = montar(fila(tipo="baja"), decretos=DECRETOS)
    assert cliente.get("/v/tok/decretos").status_code == 404


def test_la_pagina_de_resoluciones_lleva_las_cabeceras(montar):
    cliente, _ = montar(fila(), decretos=DECRETOS)
    r = cliente.get("/v/tok/decretos")
    assert r.headers["Referrer-Policy"] == "same-origin"
    assert "no-store" in r.headers["Cache-Control"]


def test_la_pagina_dice_cuando_se_armo(montar):
    """La página trae el texto del decreto EN VIVO y no se cachea, así que lo
    que se ve es de este momento. Sin la marca, alguien que deja la pestaña
    abierta dos días no tiene cómo saber que está mirando algo viejo."""
    import re

    cliente, _ = montar(fila(ultimo_chequeo_at=AHORA), decretos=DECRETOS)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)

    assert 'class="pie-sitio__actualizada"' in html
    assert "Información actualizada al " in html


def test_la_hora_no_dice_de_qué_expediente_es(montar):
    """Va en las tres páginas, y en ninguna agrega nada identificable."""
    cliente, _ = montar(fila(ultimo_chequeo_at=AHORA), decretos=DECRETOS)
    # B1333: la página del expediente dice de cuándo es la información, no cuándo se abrió.
    for ruta, clase in (("/v/tok", "pie-sitio__actualizada"), ("/v/tok/decretos", "pie-sitio__actualizada")):
        html = cliente.get(ruta).get_data(as_text=True)
        assert f'class="{clase}"' in html, ruta


def test_el_pie_de_las_paginas_ya_no_dice_que_no_somos_el_poder_judicial(montar):
    """LA REGLA CAMBIÓ el 14/09/2026, por decisión del responsable: la frase
    salió del pie de las tres páginas. Mismo caso, expectativa nueva. El pie de
    los correos la sigue llevando (sección 7)."""
    cliente, _ = montar(fila(), decretos=DECRETOS)
    for ruta in ("/v/tok", "/v/tok/decretos"):
        html = dobles.visible(cliente.get(ruta).get_data(as_text=True))
        assert "no es el Poder Judicial" not in html, ruta
        assert "leemos su sistema público" not in html, ruta


def test_la_persona_puede_verificar_contra_la_fuente(montar):
    """No es atribución, es control: puede ir al sitio del PJ, ver SU
    expediente y comparar con lo que le mostramos. Es la única forma que tiene
    de controlarnos.

    Lo hace el botón, que además llega al expediente concreto. El párrafo que
    explicaba lo mismo y el enlace suelto al sitio se sacaron: eran dos
    caminos al mismo lugar, uno peor.
    """
    cliente, _ = montar(fila(), decretos=DECRETOS)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)

    assert textos.PREGUNTA_VER_EN_PJ in html
    assert f'action="{textos.PJ_BUSCADOR}"' in html


def test_el_formulario_al_pj_no_puede_llevarse_el_token(montar):
    """`Referrer-Policy: no-referrer` ya lo cubre; el `rel` es el cinturón
    sobre los tirantes, porque el token va en la URL (sección 6)."""
    cliente, _ = montar(fila(), decretos=DECRETOS)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)

    i = html.index(f'action="{textos.PJ_BUSCADOR}"')
    assert "noreferrer" in html[i:i + 200]


def test_el_link_de_volver_dice_a_donde_va(montar):
    """Decía siempre "volver a lo que decía el aviso", y con un token sin
    envío atado —el que crean DECRETOS y ULTIMOS desde el bot— ese destino no
    muestra ningún aviso, muestra el estado actual.

    Es la misma familia que la nota que afirmaba "esto es lo que decía el
    aviso" sin tener lote: el texto se lee bien y describe algo que no está.
    """
    cliente, _ = montar(fila(lote=None), decretos=DECRETOS)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)
    assert textos.VOLVER_AL_AVISO not in html
    assert textos.VER_ESTADO_ACTUAL in html


def test_con_aviso_atado_el_link_si_nombra_el_aviso(montar):
    cliente, _ = montar(fila(lote=date(2026, 9, 8)), decretos=DECRETOS)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)
    assert textos.VOLVER_AL_AVISO in html


@pytest.mark.parametrize("ruta", ["/v/tok", "/v/tok/decretos",
                                   "/v/tok/decreto/3031/2026"])
def test_ninguna_pagina_del_expediente_ofrece_el_gancho_de_consulta(montar, ruta):
    """B144 (10/10/2026, decisión del responsable: «sacar del todo el gancho de
    la página»). Las tres páginas lo ofrecían, y el comando /consulta del bot
    conserva todo: anota en el acto y contesta lo mismo que antes. Se mira lo
    que la persona ve y a dónde apunta, no la ausencia de una constante."""
    cliente, _ = montar(fila(), decretos=DECRETOS)
    html = " ".join(cliente.get(ruta).get_data(as_text=True).split())
    assert "/v/tok/consulta" not in html, ruta
    assert "red de abogados" not in html, ruta
    assert "Sí, me interesaría" not in html, ruta


# --- qué puede indexar un buscador ------------------------------------------

def test_ninguna_pagina_con_token_puede_indexarse(montar):
    """UN TOKEN EN UNA BÚSQUEDA DE GOOGLE ES LA CARÁTULA DE ALGUIEN PUBLICADA.

    El token es una credencial y viaja en el path, así que una página con
    token indexada no expone solo el contenido: expone el camino de entrada, a
    cualquiera, para siempre.

    Y es la clase de cosa que se rompe en silencio. Nadie prueba "¿esto se
    indexa?" al agregar una ruta; se nota cuando ya apareció en un buscador.

    El test recorre el mapa de rutas ENTERO en vez de una lista escrita a
    mano: una ruta nueva con token entra sola, sin que nadie se acuerde de
    agregarla acá.
    """
    from web import app as mod_app

    cliente, _ = montar(fila())
    con_token = [r for r in cliente.application.url_map.iter_rules()
                 if "<token>" in str(r)]
    assert con_token, "no encontré ninguna ruta con token: el test no prueba nada"

    for regla in con_token:
        assert regla.endpoint not in mod_app.INDEXABLES, (
            f"{regla} quedó en la lista blanca de indexables y lleva un token")


def test_la_lista_blanca_es_chica_y_explicita(montar):
    """Lista BLANCA y no negra, que es la dirección que importa.

    Con lista negra una ruta nueva nace indexable y hay que acordarse de
    excluirla. Con lista blanca nace afuera, y lo peor que pasa es que una
    página pública no se indexe, que se ve enseguida.

    `alta.formulario` SALIÓ EL 20/09/2026 (decisión del responsable): `/alta`
    redirige a la portada, y una URL que redirige no puede ser indexable ni
    entrar al sitemap.
    """
    from web import app as mod_app
    assert mod_app.INDEXABLES == {"portada", "faqs", "privacidad", "terminos", *mod_app.PAGINAS_PUBLICAS}  # B458, B636 (la página de privacidad), B697 (la de términos)


def test_las_publicas_se_indexan_y_el_resto_no(montar):
    """Las dos direcciones. Sin la primera, el sistema es invisible para quien
    lo busca; sin la segunda, se publica lo que no puede publicarse."""
    cliente, _ = montar(fila())
    for ruta in ("/", "/faqs"):
        r = cliente.get(ruta)
        assert r.headers["X-Robots-Tag"] == "index, follow", ruta

    # `/alta` REDIRIGE DESDE EL 20/09/2026, así que va del otro lado: una URL
    # que redirige no se indexa, y lo que hay que anunciar es su destino.
    for ruta in ("/alta", "/salud", "/v/loquesea", "/b/loquesea"):
        r = cliente.get(ruta)
        assert r.headers["X-Robots-Tag"] == "noindex, nofollow", ruta


def test_cada_pregunta_de_la_faq_esta_en_la_pagina_con_su_ancla(montar):
    """UNA LISTA INCOMPLETA NO FALLA: OMITE (14.3). Con el acordeón (B249) la
    lista de preguntas ES la página, así que lo que hay que exigir es que estén
    TODAS, cada una con su ancla y sin repetir ninguna: una pregunta que no se
    dibuja no se ve de ninguna forma, y un `id` repetido manda al primero.

    Se mira sobre el HTML RENDERIZADO y no sobre la plantilla: lo que importa
    es lo que llega al navegador.
    """
    import textos as mod_textos
    cliente, _ = montar(fila())
    html = cliente.get("/faqs").get_data(as_text=True)
    for titulo, pares in textos.FAQ_AGRUPADA:
        assert html_escape(titulo) in html, f"la página no nombra el grupo {titulo!r}"
        for pregunta, _ in pares:
            assert html_escape(pregunta) in html, f"la página no nombra {pregunta!r}"
            assert f'id="{mod_textos.ancla_faq(pregunta)}"' in html, pregunta

    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), "un ancla repetida lleva a la primera"


def test_la_faq_se_pliega_sola_sin_javascript_y_ninguna_abierta(montar):
    """B249: el plegado lo hace el navegador con `details`/`summary`. Sin
    scripts, así esta página no tiene que abrir la política de permisos (6.3).
    Y ninguna arranca abierta: con una abierta, las de abajo salen corridas y
    esa primera pesa más que las demás sin que nadie lo haya decidido."""
    cliente, _ = montar(fila())
    html = cliente.get("/faqs").get_data(as_text=True)
    assert html.count('<details class="faq"') == len(textos.FAQ)
    assert "<summary>" in html
    assert re.findall(r'<script src="([^"?]+)\?v=[0-9a-f]{10}"', html) == ["/static/menu.js"]   # B626: solo el de la barra
    assert not re.search(r'<details class="faq"[^>]*\sopen', html)

def test_el_meta_de_la_plantilla_dice_lo_mismo_que_la_cabecera(montar):
    """Dos caminos que arman el mismo mensaje: la cabecera la pone
    `after_request` y el `meta` lo pone la plantilla. Si divergen, cuál gana
    depende del robot, y eso no falla: se ve bien y hace otra cosa
    (sección 14)."""
    cliente, _ = montar(fila())
    html = cliente.get("/faqs").get_data(as_text=True)
    assert 'content="index, follow"' in html

    html = cliente.get("/salud").get_data(as_text=True)
    # /salud no renderiza plantilla; alcanza con la cabecera
    assert cliente.get("/salud").headers["X-Robots-Tag"] == "noindex, nofollow"


def test_robots_txt_no_invita_a_las_rutas_con_token(montar):
    """`robots.txt` es una cortesía, no una protección: quien no lo respeta
    igual se come el `X-Robots-Tag`. Pero tiene que ser coherente, porque un
    Disallow que falta manda al buscador a pedir páginas con credencial."""
    cliente, _ = montar(fila())
    r = cliente.get("/robots.txt")
    assert r.status_code == 200
    assert r.headers["Content-Type"].startswith("text/plain")
    cuerpo = r.get_data(as_text=True)
    # LA LISTA SE DERIVA DEL `url_map` Y ACÁ NO SE COPIA NINGUNA (B365,
    # 15/10/2026). Antes este test decía exactamente eso en un comentario y
    # **cuatro líneas después copiaba las seis a mano**; las dos listas
    # envejecieron juntas, le faltó `/edictos/alta/verificar/` a las dos, y el
    # test pasó en verde igual. Ahora el único hecho que se afirma es que cada
    # ruta REGISTRADA que recibe un token aparece en el archivo.
    prefijos = mod_app.rutas_con_token(cliente.application)
    assert prefijos, "tiene que haber rutas con token registradas"
    for prefijo in prefijos:
        assert f"Disallow: {prefijo}" in cuerpo, prefijo
    # Y las que el archivo nombra no pueden ser más que las registradas: un
    # Disallow de una ruta que no existe no protege nada y hace creer que sí.
    nombrados = {l.split(": ", 1)[1] for l in cuerpo.splitlines()
                 if l.startswith("Disallow: ")} - {"/salud", "/ses/"}
    assert nombrados == set(prefijos), (
        f"el archivo y las rutas registradas no coinciden: "
        f"sobra {nombrados - set(prefijos)}, falta {set(prefijos) - nombrados}")


def test_el_sitemap_anuncia_las_publicas_y_nada_mas(montar):
    """El sitemap sale de la lista blanca: todo lo que anuncia se indexa y
    contesta 200 sin redirigir, y no aparece nada con token. Si divergieran,
    el sitemap invitaría a un buscador a lo que la cabecera le prohíbe."""
    import re
    cliente, _ = montar(fila())
    r = cliente.get("/sitemap.xml")
    assert r.status_code == 200
    assert r.headers["Content-Type"].startswith("application/xml")
    locs = re.findall(r"<loc>([^<]+)</loc>", r.get_data(as_text=True))
    # LAS DOS SE CRUZARON EL 20/09/2026 (B198), por la MISMA regla y en
    # direcciones opuestas: **una URL que redirige no se anuncia**. `/` entró
    # cuando dejó de redirigir a `/alta`, y `/alta` salió cuando empezó a
    # redirigir a `/`. Lo que se anuncia es el destino, no el desvío.
    # B458: más las tres páginas que contestan lo que la gente busca.
    assert sorted(locs) == sorted(
        ["https://ej.uy/", "https://ej.uy/faqs", "https://ej.uy/privacidad", "https://ej.uy/terminos"]  # B636: la página de privacidad; B697: la de términos
        + [f"https://ej.uy{v[0]}" for v in mod_app.PAGINAS_PUBLICAS.values()])

    for loc in locs:
        ruta = loc.removeprefix("https://ej.uy")
        pagina = cliente.get(ruta)
        assert pagina.status_code == 200, f"{ruta} no puede redirigir"
        assert pagina.headers["X-Robots-Tag"] == "index, follow", ruta


def test_robots_txt_anuncia_el_sitemap_con_direccion_completa(montar):
    """La línea `Sitemap` de robots.txt tiene que ser absoluta: una relativa
    se ignora, y el buscador no se entera de que el sitemap existe."""
    cliente, _ = montar(fila())
    cuerpo = cliente.get("/robots.txt").get_data(as_text=True)
    assert "Sitemap: https://ej.uy/sitemap.xml" in cuerpo


def test_ninguna_pagina_publica_queda_sin_salida(montar):
    """UNA PANTALLA SIN SALIDA EN UN TELÉFONO ES UNA PANTALLA CERRADA.

    Sin un volver, quien llega a `/faqs` desde la portada, o a un mensaje de
    error, o a la confirmación de un expediente que tipeó mal, no tiene más
    camino que el botón del navegador. El volver estaba SOLO cuando había
    token, así que toda la parte pública quedaba sin salida.

    A dónde vuelve depende del token y lo decide `_volver.html`, no cada
    plantilla: escrito en siete lugares son siete decisiones que en un año
    dicen cosas distintas.
    """
    cliente, _ = montar(fila())
    for ruta in ("/faqs",):
        html = cliente.get(ruta).get_data(as_text=True)
        assert textos.VOLVER_A_LA_PORTADA in html, f"{ruta} sin salida"
        assert 'href="/"' in html

    # con token, la salida es el expediente y NO la portada: la persona está
    # mirando su juicio, no navegando el sitio
    html = cliente.get("/v/tok/faqs").get_data(as_text=True)
    assert textos.VOLVER_AL_EXPEDIENTE in html
    assert textos.VOLVER_A_LA_PORTADA not in html, (
        "con expediente abierto, volver a la portada lo saca de su juicio")



# --- la FAQ para las máquinas -----------------------------------------------

def _jsonld(html):
    import json
    import re
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert m, "la página no trae JSON-LD"
    return json.loads(m.group(1))


def test_el_jsonld_dice_lo_mismo_que_la_pagina(montar):
    """Buscadores y asistentes leen el JSON-LD y no la página. Si dijera algo
    distinto de lo que ve la persona, no fallaría nada: las dos versiones se
    leen bien. Por eso sale de `textos.FAQ` y este test lo cruza."""
    cliente, _ = montar(fila())
    html = cliente.get("/faqs").get_data(as_text=True)
    datos = _jsonld(html)

    assert datos["@type"] == "FAQPage"
    entidades = datos["mainEntity"]
    assert [e["name"] for e in entidades] == [p for p, _ in textos.FAQ]
    for e, (_, respuesta) in zip(entidades, textos.FAQ):
        # Para las máquinas el enlace va como texto (`sin_enlaces`: «página de privacidad: https://…»), igual que en los otros canales sin enlaces (B636).
        assert " ".join(e["acceptedAnswer"]["text"].split()) == \
            " ".join(textos.sin_enlaces(respuesta).split())
    for pregunta, _ in textos.FAQ:
        assert pregunta in html, f"la página no muestra: {pregunta}"


def test_el_jsonld_no_puede_cerrar_su_propia_etiqueta(monkeypatch):
    """Un `</script>` dentro de una respuesta cerraría la etiqueta y lo que
    sigue se leería como HTML. Se escapa todo `<`.

    SE PRUEBA CON UNA RESPUESTA QUE LO TRAE A PROPÓSITO. La FAQ real no tiene
    ningún `<`, así que contra ella este test pasaba igual sin el escape y no
    probaba nada: verde por casualidad (sección 14.3).
    """
    import json

    from web import app as mod_app
    texto = "Texto con </script><b>x</b> adentro."
    monkeypatch.setattr(mod_app.textos, "FAQ", (("¿Pregunta?", texto),))
    salida = str(mod_app.faq_jsonld())
    assert "<" not in salida, "un < sin escapar puede cerrar la etiqueta"
    assert json.loads(salida)["mainEntity"][0]["acceptedAnswer"]["text"] == texto


def test_en_las_paginas_con_token_el_pj_abre_en_la_misma_pestana(montar):
    """LA OTRA MITAD de abrir el Poder Judicial en otra pestaña desde el alta.

    Las páginas con token se abren desde los links de Telegram, dentro de su
    navegador interno, que abre los `_blank` como un GET nuevo y pierde el
    POST: la persona cae en la portada del PJ en vez de en su expediente, sin
    ningún error. Si alguien "unifica" el botón para que abra siempre en otra
    pestaña, este test se pone rojo y le dice por qué.
    """
    import re
    cliente, _ = montar(fila(), decretos=DECRETOS)
    html = cliente.get("/v/tok/decretos").get_data(as_text=True)
    forms = re.findall(r'<form[^>]*action="https://expedientes\.poderjudicial[^"]*"[^>]*>', html)
    assert forms, "la página no trae el botón del Poder Judicial"
    assert not any('target="_blank"' in f for f in forms), (
        "en una página abierta desde Telegram, otra pestaña pierde el POST")


def test_el_endpoint_de_rebotes_esta_montado_y_fuera_de_los_buscadores(montar):
    """Si el blueprint no se registra en la app de verdad, SNS recibe 404,
    reintenta, abandona, y los rebotes se pierden igual que antes."""
    cliente, _ = montar(fila())
    rutas = {str(r) for r in cliente.application.url_map.iter_rules()}
    assert "/ses/eventos" in rutas
    assert "Disallow: /ses/" in cliente.get("/robots.txt").get_data(as_text=True)


# --- la ficha no se repite en prosa -----------------------------------------

def test_el_total_de_movimientos_va_en_la_pagina_del_EXPEDIENTE_y_no_en_la_del_aviso(montar):
    """B300 (02/10/2026, corrección del responsable): «124 en 58 días» no le
    dice nada a quien viene a leer UN aviso —es nuestro conteo, no su novedad—.

    **NO SE BORRA: SE QUEDA DONDE SIRVE.** Es el único número que la persona
    puede verificar contra la web del Poder Judicial (sección 9), así que va en
    la página del expediente entero.

    Y SIGUE CONTANDO LOS DÍAS DEL EXPEDIENTE Y NO LOS DEL LOTE, que es el bug
    que este test traía: decía «25 en 1 días» porque los días salían del lote y
    el total del expediente.
    """
    cliente, _ = montar(fila(movimientos_totales=5),
                        movimientos=[mov("Decreto", "5/2026")],
                        ultimos=[mov("Decreto", "5/2026"),
                                 mov("Notificaciones", fecha=date(2026, 9, 4))])
    # **EL 06/10/2026 EL RESPONSABLE LO DIO VUELTA**: «se perdió la cantidad de
    # movimientos que tenía el expediente», y el conteo volvió a las cuatro
    # páginas. **Y EL 26/10/2026 SE SACÓ** (B528, texto 15, aprobado por el responsable
    # sobre la propuesta de la revisión de diseño: «29 movimientos en 2 días» no
    # le dice nada a la persona). Lo que queda de B300 es la dirección: el
    # conteo no vuelve a ninguna de las dos páginas, ni con los días del lote.
    for ruta in ("/v/tok", "/v/tok/actual"):
        html = cliente.get(ruta).get_data(as_text=True)
        assert "5 movimientos en" not in html and 'class="ficha__movimientos"' not in html, ruta


def test_los_totales_no_se_repiten_en_prosa(montar):
    cliente, _ = montar(fila(movimientos_totales=1, nivel="MAS"),
                        movimientos=[mov("Mesa De Giro")],
                        ultimos=[mov("Mesa De Giro")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "movimientos en total" not in html
    # La nota de los días filtrados se cayó entera con B167.
    assert "faltan algunos de esos días" not in html


def test_ya_no_hay_nota_de_dias_filtrados_porque_no_se_filtra(montar):
    """LA NOTA SE CAYÓ el 20/09/2026 (B167, decisión del responsable).

    Este test exigía que, con el nivel dejando días afuera, la página lo
    explicara. Ahora la página no filtra, así que **no hay ninguna diferencia
    entre lo que dice la ficha y lo que se lista abajo**, y una nota que
    explica una diferencia que no existe es peor que ninguna: le dice a la
    persona que le estamos escondiendo algo cuando no es cierto.

    Se verifica lo que reemplaza a la nota, que es más fuerte: **que los días
    estén**. `PAGINA_DIAS_FILTRADOS` dejó de existir.
    """
    movs = [mov("Decreto", "5/2026"), mov("Mesa De Giro", fecha=date(2026, 9, 2))]
    cliente, _ = montar(fila(movimientos_totales=2, nivel="MENOS"),
                        movimientos=movs, ultimos=movs)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "02/09/2026" in html
    assert not hasattr(textos, "PAGINA_DIAS_FILTRADOS")
    assert "faltan algunos de esos días" not in html


def test_preguntas_frecuentes_EN_LA_BARRA_y_una_sola_vez(montar):
    """B620 (01/11/2026, el responsable): «al final de la página sacamos el link a preguntas frecuentes, dado que la tenemos arriba en el menú». Da vuelta B324 (que lo había
    puesto al final) y B611 (que lo dejó en el pie). Lo que NO cambia es «una sola vez»: el marcado está en un parcial (`_barra_enlaces.html`) y la página pone solo su
    dirección. En las páginas con token, la dirección es la de ese token."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert html.count('href="/v/tok/faqs"') == 1
    assert html.index('href="/v/tok/faqs"') < html.index("<main"), "arriba, en la barra"
    assert 'href="/contacto"' in html, "y «Contacto» va al formulario (B627)"


# --- el pie -----------------------------------------------------------------

def test_el_pie_dice_a_quien_consultar_antes_del_boton_del_pj(montar):
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    # B1333: a quién consultar es una pregunta que lleva a /ayuda-gratuita, y la del Poder
    # Judicial va debajo, como otra pregunta. Antes era una nota con el párrafo del abogado.
    final = html[html.index('class="preguntas-finales"'):html.index("</main>")]
    assert final.index(textos.PREGUNTA_SIN_ABOGADO) < final.index(textos.PREGUNTA_VER_EN_PJ)
    # B329 (07/10/2026): sin línea de aclaración debajo del enlace.
    assert "Abre el sitio" not in html
    salida = re.search(r'<div class="pregunta-final">(.*?)</div>', final, re.S)
    assert salida, "no está la salida al Poder Judicial"
    assert "<p" not in salida.group(1), "el enlace al Poder Judicial va solo, sin línea debajo"
    assert "\u2197" not in html and "\\2197" not in html, "ninguna flecha de salida en la página"
    assert "consultá con un abogado" not in html
    assert "tal como figura en el expediente" not in html
    # SIN ENLACE A LA PREGUNTA (14/09/2026): suelto no se entendía.
    assert "faqs#" not in final


def test_el_isologo_lleva_a_la_portada(montar):
    """A `/` DESDE EL 20/09/2026 (B198), y antes a `/alta`: el alta ERA la
    portada. Con la provisoria, el logo tiene que llevar a la misma pantalla
    que ve quien entra por el dominio, y no a una puerta que se paró."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    cabecera = html[html.index('<header class="marca">'):html.index("</header>")]
    assert 'href="/"' in cabecera and "marca__iso" in cabecera


# --- el juzgado en la ficha y en la página del decreto ------------------------

def _caratula_de(cliente, ruta, entera=False):
    """La carátula de una página, **como sale** y sin el
    relleno que `compacta` existe para cambiar.

    DESDE B975 la página de una resolución no lleva «Último movimiento» (B973, E3), y con él va la hora de la
    consulta, que en la del expediente sale debajo de esa línea y en la de la resolución arriba. Sin `entera`, se
    sacan esas tres líneas y queda la identidad, que es lo que tiene que ser idéntico; con `entera`, la ficha tal cual.

    CORTA EN EL PRIMER TÍTULO QUE NO SEA EL DE LA TARJETA DE ESTADO. Cortaba en el
    primer `<h2`, y desde que el rótulo «Último movimiento:» es un `<h2` (B326,
    revisión de WCAG 1.3.1) ese corte caía adentro de la propia tarjeta de estado:
    **la comparación seguía en verde y miraba una tarjeta menos** (14.3: una
    verificación que valida de menos no falla). Lo agarró la revisión del
    tercer cierre.
    """
    import re
    html = cliente.get(ruta).get_data(as_text=True)
    i = html.index('<div class="ficha')
    # HASTA LO PRIMERO QUE VENGA DESPUÉS: en la página del expediente la
    # tarjeta del día abre ANTES del primer título, así que cortar en el
    # título le dejaba adentro media etiqueta de más.
    cortes = []
    dia = html.find('<div class="dia', i)
    if dia != -1:
        cortes.append(dia)
    titulo = re.search(r'<h2(?! class="estado__rotulo")', html[i:])
    if titulo:
        cortes.append(i + titulo.start())
    nuevo = html.find('<section class="ficha__nuevo"', i)
    if nuevo != -1:
        cortes.append(nuevo)
    assert cortes, "no hay dónde cortar la carátula: la página cambió de forma"
    fin = min(cortes)
    # Sin las clases de relleno y con los espacios colapsados: lo que se
    # compara es el contenido, no cómo quedó indentada cada plantilla.
    ficha = html[i:fin]
    if not entera:
        ficha = re.sub(r'<p class="(meta ficha__consulta|ficha__estado|meta ficha__explicacion)">.*?</p>', "", ficha,
                       flags=re.S)
    ficha = re.sub(r"\s+", " ", ficha).replace(" ficha--compacta", "").strip()
    return ficha.removesuffix("</div>").strip()


def test_la_caratula_es_LA_MISMA_en_la_pagina_del_expediente_y_en_la_del_decreto(
        montar, monkeypatch):
    """B310-b, decisión 4: «la del decreto queda IDÉNTICA».

    ESTABA COPIADA EN LAS DOS PLANTILLAS y las dos copias ya habían divergido
    en tres cosas, una de ellas un bug: la página del decreto escribía
    `/e/None` cuando el edicto del día todavía no tenía token (14.2, el
    arreglo que cubre un camino y deja el otro). Hoy sale de `_ficha.html`.

    NO COMPARA LAS PLANTILLAS, COMPARA LO QUE SALE: un test de cómo se declara
    algo puede dar falso verde (14.3). Lo único que se le permite diferir es
    el relleno de la tarjeta, que es lo que `compacta` existe para cambiar.
    """
    import juzgados
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: {
        "nombre": sede, "direccion": "Calle Inventada 123",
        "localidad": "Villa Inventada", "telefono": "1907 Int. 9901",
        "mail": "jinventado@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia"})
    from datetime import datetime, timedelta
    import politicas
    cliente, _ = montar(
        fila(movimientos_totales=29,
             ultimo_chequeo_at=datetime.now(politicas.TZ) - timedelta(hours=2)),
        movimientos=[mov("Decreto", "3031/2026"), mov("Alguacil")],
        decretos=DECRETOS)

    assert _caratula_de(cliente, "/v/tok") == _caratula_de(
        cliente, "/v/tok/decreto/3031/2026")
    # Y QUE LA COMPARACIÓN NO SEA VACÍA: la carátula trae sus líneas.
    d = _caratula_de(cliente, "/v/tok")
    # Sin «29 movimientos» desde B528 (26/10/2026): el conteo se sacó de la ficha.
    assert "999-99999/2099" in d and "29 movimientos" not in d
    assert textos.JUZGADO_MAS_INFO_NOMBRE in d
    # La hora de la consulta va al pie en las dos.
    expediente = cliente.get("/v/tok").get_data(as_text=True)
    decreto = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    consulta = textos.FICHA_CONSULTADO_HOY.split(" fue ")[0]
    assert consulta not in expediente and consulta not in decreto
    assert "Información actualizada al " in expediente and "Información actualizada al " in decreto
    assert textos.LO_NUEVO_TITULO in expediente and textos.LO_NUEVO_TITULO not in decreto


def test_la_banda_del_hallazgo_es_la_misma_en_las_dos_paginas(montar):
    """B326, revisión del tercer cierre. `edictos_hoy` se arma en DOS lugares de
    `web/app.py` —la página del expediente y la del decreto— con el mismo filtro
    escrito dos veces (14.4), y **ningún test miraba el de la página del
    decreto**: un revisor lo mutó a `list(edictos)` y la suite siguió en verde.

    B328 (2): «hoy» es el día en que LO ENCONTRAMOS (`hallado`) y no el de su
    publicación (`fecha`). Se ejercen los tres casos que separan las dos ideas:
    publicado hace días y hallado hoy (el que la regla vieja perdía: el alta de
    hoy sobre un edicto que ya estaba), publicado hoy y hallado ayer (el que la
    regla vieja encendía de más) y los dos hoy. La banda sale en las dos páginas
    o en ninguna, y es la misma.
    """
    hoy = datetime.now(politicas.TZ).date()
    ayer = hoy - timedelta(days=1)
    casos = (
        (ayer, hoy, True, "publicado antes y hallado hoy"),
        (hoy, ayer, False, "publicado hoy y hallado ayer"),
        (hoy, hoy, True, "publicado y hallado hoy"),
    )
    for fecha, hallado, sale, caso in casos:
        cliente, _ = montar(
            f=fila(),
            movimientos=[mov("Decreto", "3031/2026"), mov("Alguacil")],
            decretos=DECRETOS,
            edictos=[{"fecha": fecha, "hallado": hallado, "hasta": hoy,
                      "publicaciones": 10, "token": "tok-e", "huella": "abc"}])
        expediente = cliente.get("/v/tok").get_data(as_text=True)
        decreto = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
        assert ('class="hallazgo"' in expediente) is sale, ("expediente", caso)
        assert ('class="hallazgo"' in decreto) is sale, ("decreto", caso)
        if sale:
            assert (_caratula_de(cliente, "/v/tok")
                    == _caratula_de(cliente, "/v/tok/decreto/3031/2026"))


@pytest.mark.parametrize("sede,esperado,ausentes", [
    ("Jdo.Paz Dptal. Cap. 3 T", "Horario de la oficina: L a V, 9 a 18",
     ("Consultá el horario por teléfono",)),
    ("Jdo.Paz Dptal. Cap. 22 T", "Consultá el horario por teléfono",
     ("9 a 18", "Horario de la oficina")),
])
def test_la_ficha_de_un_juzgado_de_la_ofgecen_dice_donde_se_atiende(
        montar, monkeypatch, sede, esperado, ausentes):
    """B230 (10/10/2026): en la página, en el desplegable del juzgado, con el
    mismo bloque que usan la ficha y la página de una resolución. **Y desde el
    11/10/2026 el horario lleva el rótulo de a quién pertenece**, igual que en el
    bot."""
    import datetime

    import juzgados
    import politicas
    # LA VIGENCIA SE FIJA ACÁ, Y ESTE TEST SE PUSO ROJO SOLO EL 16/10/2026
    # (14.3, «un test que depende del reloj pasa o falla según la hora»):
    # `HORARIO_VIGENTE_HASTA` es el 15/10/2026, la página pide el horario con la
    # fecha de hoy, y al día siguiente dejó de mostrarlo —que es lo CORRECTO, un
    # horario vencido no se muestra— así que el rojo no era de la página sino de
    # un test que afirmaba algo con fecha de vencimiento. Lo que este test mide
    # es que la ficha muestre el horario de la oficina CUANDO está vigente; que
    # vencido no se muestre lo mide
    # `test_juzgados.py::test_vencido_el_horario_la_oficina_tampoco_lo_muestra`,
    # y ése ya se escribía contra la constante y no contra el reloj.
    monkeypatch.setattr(politicas, "HORARIO_VIGENTE_HASTA",
                        datetime.date.today() + datetime.timedelta(days=30))
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, s: {
        "nombre": s, "direccion": "Calle Inventada 500", "localidad": "Ejemplo",
        "telefono": "1907 Int. 9900", "mail": "jinventado3@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado de Paz Departamental de la Capital"})
    cliente, _ = montar(fila(sede=sede), movimientos=[mov("Decreto", "3031/2026")],
                        decretos=DECRETOS)
    for ruta in ("/v/tok", "/v/tok/decreto/3031/2026"):
        html = cliente.get(ruta).get_data(as_text=True)
        assert "Los trámites de este juzgado se atienden en:" in html, ruta
        assert "Oficina de Gestión Centralizada (OFGECEN)" in html, ruta
        assert esperado in html, ruta
        for ausente in ausentes:
            assert ausente not in html, (ruta, ausente)
        assert "13 a 18" not in html, ruta


def test_la_ficha_y_la_pagina_del_decreto_muestran_el_juzgado(montar, monkeypatch):
    import juzgados
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: {
        "nombre": sede, "direccion": "Calle Inventada 123", "localidad": "Villa Inventada",
        "telefono": "1907 Int. 9901 | 2 Tº Texto 4999 | Tel:1907 Int. 9972 - 9973",
        "mail": "jinventado@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia"})
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")], decretos=DECRETOS)
    html = cliente.get("/v/tok").get_data(as_text=True)
    # "Tel:" e "Interno", desde las mismas constantes que el bot (14/09/2026).
    assert 'Tel: <a href="tel:1907">1907</a> Interno 9901' in html
    assert "Int. 9901" not in html
    assert 'Correo: <a href="mailto:jinventado@poderjudicial.gub.uy"' in html
    # El mapa busca la dirección de la sede y nada más (15/09/2026).
    assert ('href="https://www.google.com/maps/search/?api=1&amp;query='
            'Calle+Inventada+123%2C+Villa+Inventada%2C+Uruguay" rel="noreferrer"') in html
    assert textos.JUZGADO_MAPA in html
    assert "Tel: 2º Turno Texto 4999" in html and "tel:24999" not in html
    assert "Tel: Tel:" not in html
    sede = fila()["sede"]
    assert juzgados.nombre_legible(sede) in html
    # EN LA PÁGINA DEL DECRETO EL JUZGADO SUBIÓ A LA FICHA (06/10/2026, pedido
    # del responsable: «queda el juzgado abajo y nuevamente todo desprolijo»).
    # La sección del pie se fue; el nombre ya estaba arriba y lo que bajó es el
    # desplegable con la dirección y el teléfono.
    d = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert juzgados.nombre_legible(sede) in d, "el nombre sigue, en la ficha"
    assert d.index(juzgados.nombre_legible(sede)) < d.index('class="preguntas-finales"'), (
        "y va ARRIBA del pie, no después")
    assert textos.JUZGADO_MAS_INFO_NOMBRE in d, "con la dirección plegada"
    assert "servicio de consultas" not in d


def test_en_la_pagina_del_aviso_la_ubicacion_NO_va_arriba(montar):
    """B300 (02/10/2026, reportado por el responsable con una captura).

    LAS DOS TARJETAS SE CONTRADECÍAN SIN DECIRLO: arriba «Ahora está en Mesa De
    Giro» —del expediente entero— y abajo el día del aviso, que es otra fecha.
    Las dos ciertas, y nadie diciendo que el aviso había quedado viejo. Ahora
    arriba va el aviso que la persona abrió, y lo que pasó después va **abajo,
    con su fecha**, que es el bloque que resuelve la contradicción.

    **Y EL 06/10/2026 EL RESPONSABLE LO DIO VUELTA, con su motivo:** la línea
    «aviso del {fecha}» que ocupaba ese lugar **no se entendía** —«¿qué es un
    aviso?»—, así que la ficha pasó a ser la misma en las tres páginas y la
    fecha del aviso se fue al título del bloque de abajo.

    **LA CONTRADICCIÓN NO VUELVE, Y POR ESO SE PUEDE:** lo que B300 arreglaba
    era que nadie dijera que el aviso había quedado viejo, y eso ahora lo dice
    el bloque, que **nombra la oficina, la fecha del aviso y cuándo miramos**.
    Lo que cambió no es la regla sino quién la cumple.

    LAS DOS DIRECCIONES: la ubicación SÍ va arriba, y el bloque de abajo dice
    desde cuándo se cuenta lo que vino después.
    """
    cliente, _ = montar(fila(nivel="MAS"),
                        [mov("Notificaciones", fecha=date(2026, 9, 8)),
                         mov("Mesa De Giro", fecha=date(2026, 9, 8))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert estado_dice(html, "08/09/2026", "Mesa De Giro"), (
        "la ficha es la misma en las tres páginas, con la línea del 06/10")
    assert "aviso del" not in html.split("Desde el aviso")[0], (
        "la línea suelta «aviso del …» se fue de la ficha: no se entendía")
    assert [r.split(":")[0].strip() for r in recorridos(html)] == ["08/09/2026"], "el día, en el recorrido"
    assert "Desde el aviso del" not in html, (
        "sin movimientos después del aviso la tarjeta no sale: la ficha ya lo dice (B714)")


def test_sin_movimientos_posteriores_no_hay_tarjeta_del_aviso_y_la_ficha_dice_donde_y_cuando(montar):
    """Cuando no se movió desde el aviso, la tarjeta «Desde el aviso…» no sale: la
    de «Último movimiento» nombra la oficina y dice cuándo miramos, y repetirlo
    era lo que la página decía tres veces (B714). Se verifica la PROPIEDAD y no
    el literal.
    """
    # CON LA MARCA PUESTA: sin `ultimo_chequeo_at` no hay nada que afirmar y la
    # línea sale sin ella, que también es correcto. Lo que este test mira es el
    # caso donde sí consta.
    cliente, _ = montar(fila(nivel="MAS", ultimo_chequeo_at=AHORA - timedelta(hours=2)),
                        [mov("Mesa De Giro", fecha=date(2026, 9, 8))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "Desde el aviso del" not in html
    assert estado_dice(html, "08/09/2026", "Mesa De Giro"), "tiene que nombrar la oficina"
    assert html.count("Información actualizada al ") == 1, "y decir cuándo miramos, una vez"


def test_en_la_pagina_del_expediente_la_ubicacion_SI_va_arriba(montar):
    """Ahí no hay aviso contra qué compararla: es lo que esa página contesta."""
    cliente, _ = montar(fila(nivel="MAS"), [mov("Mesa De Giro", fecha=date(2026, 9, 8))],
                        ultimos=[mov("Mesa De Giro", fecha=date(2026, 9, 8))])
    html = cliente.get("/v/tok/actual").get_data(as_text=True)
    assert estado_dice(html, "08/09/2026", "Mesa De Giro")
    assert textos.MOV_DESPUES_TITULO not in html, (
        "sin aviso no hay «qué pasó después»: no hay contra qué comparar")



# --- la página del resultado de edictos (R8) ----------------------------------

FECHA_EDICTO = date(2099, 1, 5)
_PUBLICACION_REAL = mod_resultado.publicacion
IUE_EDICTO = "999-99999/2099"
NUMERO_EDICTO = 10
DIRECCION_PDF = "https://sigesartools.poderjudicial.gub.uy/getPDFCEVU.php?id=SECRETO-INVENTADO"


def _montar_edicto(montar, monkeypatch, fila_token):
    cliente, repo = montar(fila())
    monkeypatch.setattr(repo, "edicto_token", lambda conn, token: fila_token, raising=False)
    monkeypatch.setattr(repo, "marcar_edicto_usado",
                        lambda conn, token: repo.escrito.append(("edicto_usado", token)),
                        raising=False)
    # DESDE LA ETAPA 5 LA PÁGINA BUSCA EL NOMBRE DE ESE AVISO (`seguimiento_id`)
    # y no «el de la cuenta»: con dos vigilados el segundo no existe. La firma es
    # la de `bot/repositorio.py`, abierta antes de escribir el doble (14.3).
    monkeypatch.setattr(repo, "nombre_vigilado",
                        lambda conn, usuario_id, seg_id: {"id": seg_id,
                                                          "apellidos": "Inventado Ejemplo",
                                                          "nombres": "Ana"},
                        raising=False)
    # B216: lo que la cuenta ya sigue, y el alta desde el edicto. La firma es la
    # de `bot/repositorio.py`, abierta antes de escribir el doble (14.3).
    repo.seguidas = []
    repo.puede = True
    repo.tokens_pedidos = []
    monkeypatch.setattr(repo, "suscripciones",
                        lambda conn, usuario_id: [{"id": 100 + n, "iue": i}
                                                  for n, i in enumerate(repo.seguidas)],
                        raising=False)
    # B367. Las firmas son las de `bot/repositorio.py`, abiertas antes de
    # escribir el doble (14.3).
    monkeypatch.setattr(repo, "puede_seguir", lambda conn, usuario_id: repo.puede,
                        raising=False)
    monkeypatch.setattr(repo, "token_de_vista",
                        lambda conn, sus_id, vence: (repo.tokens_pedidos.append(sus_id)
                                                     or "vista%d" % sus_id),
                        raising=False)

    def alta(conn, usuario_id, iue, iue_original, sede, optin_texto,
             ultimo_mov_at=None, movimientos=None):
        repo.escrito.append(("alta", usuario_id, iue, optin_texto, movimientos is not None))
        return {"id": 1}

    monkeypatch.setattr(repo, "alta", alta, raising=False)
    return cliente, repo


def _token_edicto(**cambios):
    base = dict(token="tok", usuario_id=5, aviso_id=9, vence_at=AHORA + timedelta(days=10),
                usado_at=None, motivo="rastreo", publicacion_desde=1, publicacion_hasta=30,
                publicaciones=[5], fechas=[FECHA_EDICTO],
                # LAS DOS DE LA ETAPA 3 DE B269: el select real las trae
                # siempre, y nulas es el camino por nombre (14.3, un doble
                # que no imita al real da confianza falsa).
                suscripcion_id=None, iue=None)
    base.update(cambios)
    # LA TERCERA, DE LA ETAPA 5: de qué nombre es el aviso. El select real la
    # trae siempre; un aviso por nombre la tiene y uno por IUE no (14.3, un doble
    # que no imita al real da confianza falsa).
    base.setdefault("seguimiento_id", 11 if base["suscripcion_id"] is None else None)
    return base


def _ficha(iue=IUE_EDICTO, texto="Lo que dice el edicto inventado.", iues=1):
    return mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, True, iue, texto, iues)


def _consulta(estado=mod_consulta.OK, direccion=DIRECCION_PDF):
    if estado != mod_consulta.OK:
        return mod_consulta.Consulta(estado)
    medio = mod_consulta.Medio("Diario Inventado de Ejemplo", "2099-01-07", 7,
                               "2099-01-20", 16)
    return mod_consulta.Consulta(mod_consulta.OK, (medio,), "RUBRO INVENTADO",
                                 "Juzgado Letrado de Villa Inventada de 2º Turno",
                                 "Departamento Inventado", direccion)


def _pj_resuelto(cliente, url, intentos=200):
    """El pedido a `/pj` y, mientras conteste `pendiente`, el mismo con `sondeo=1`,
    como hace la página (B383-d). Devuelve la primera respuesta que no es pendiente."""
    r = cliente.get(url)
    for _ in range(intentos):
        if not r.get_json().get("pendiente"):
            return r
        time.sleep(0.02)
        r = cliente.get(url + "&sondeo=1")
    raise AssertionError("la consulta en segundo plano no terminó")


def _con_edicto(montar, monkeypatch, consulta=None, ficha=None, pdf=b"%PDF-1.4 inventado",
                fila_token=None):
    """La página con una coincidencia: la publicación y la búsqueda del nombre
    salen de dobles, y lo que se ejerce es la ruta con los cuatro estados."""
    cliente, repo = _montar_edicto(montar, monkeypatch, fila_token or _token_edicto())
    monkeypatch.setattr(mod_resultado, "publicacion",
                        lambda *a, **k: (b"%PDF", mod_resultado.ARCHIVO))
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: ([ficha or _ficha()], 1))
    monkeypatch.setattr(mod_resultado, "ubicacion",
                        lambda session, iue: ventanilla.Ubicacion(
                            ventanilla.OK, "Juzgado Letrado de Villa Inventada de 2º Turno",
                            "Calle Inventada 123", "Villa Inventada", "1907 Interno 7771"))
    pedidos = []

    def consultar(session, iue, numero_edicto, **kw):
        pedidos.append((iue, numero_edicto))
        return consulta or _consulta()

    monkeypatch.setattr(mod_consulta, "consultar", consultar)
    monkeypatch.setattr(mod_consulta, "bajar_pdf", lambda session, c, **k: pdf)
    return cliente, repo, pedidos


def test_la_pagina_de_edictos_se_abre_con_la_salvedad_y_como_credencial(montar, monkeypatch):
    cliente, repo = _montar_edicto(montar, monkeypatch, _token_edicto())
    r = cliente.get("/e/tok?completo=1")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert textos.EDICTOS_PAGINA_TITULO in html
    assert "puede ser de" in html and "otra persona que se llama igual" in " ".join(html.split())
    assert r.headers["Referrer-Policy"] == "same-origin"
    assert "noindex" in r.headers["X-Robots-Tag"]
    assert "no-store" in r.headers["Cache-Control"]
    assert ("edicto_usado", "tok") in repo.escrito


def test_la_pagina_de_edictos_con_token_invalido_o_vencido(montar, monkeypatch):
    cliente, _ = _montar_edicto(montar, monkeypatch, None)
    r = cliente.get("/e/tok?completo=1")
    assert r.status_code == 404 and textos.LINK_INVALIDO_TITULO in r.get_data(as_text=True)
    cliente, repo = _montar_edicto(montar, monkeypatch,
                                   _token_edicto(vence_at=AHORA - timedelta(days=1)))
    r = cliente.get("/e/tok?completo=1")
    assert r.status_code == 410
    assert ("edicto_usado", "tok") not in repo.escrito


def test_la_pagina_trae_la_tabla_por_medio_el_rubro_y_el_documento(montar, monkeypatch):
    """El estado 1: con la tabla y el documento firmado no va ningún texto
    nuestro de los otros estados (R8, extensión)."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "RUBRO INVENTADO" in html
    # LA FECHA SALE A LA NUESTRA, NO EN EL ISO DEL PODER JUDICIAL (B102). El
    # caso se conserva con la expectativa nueva, que es lo que pide 14.3.
    assert "Diario Inventado de Ejemplo" in html
    assert "07/01/2099" in html and "2099-01-07" not in html
    assert textos.EDICTOS_PAGINA_PDF in html
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)], "se consulta por el número del edicto"
    for otro in (textos.EDICTOS_PAGINA_SIN_RESULTADO, textos.EDICTOS_PAGINA_SIN_CONSULTA):
        assert otro.split("\n")[0] not in " ".join(html.split())


class _ClienteVivo:
    """El cliente de la publicación diaria, contando como el real: la página del
    estado y el evento son dos pedidos, y el PDF un tercero."""

    def __init__(self, session, **kw):
        self.pedidos, self.fechas = 0, []

    def publicacion(self, fecha):
        self.fechas.append(fecha)
        self.pedidos += 3
        return mod_archivo.LEIDA, 5, b"%PDF-en-vivo"


def _sin_archivo(monkeypatch, tmp_path, cliente=_ClienteVivo):
    """El archivo vacío y el cliente falso: la publicación ya rotó."""
    monkeypatch.setattr(mod_resultado, "publicacion", _PUBLICACION_REAL)
    monkeypatch.setattr(mod_archivo, "directorio", lambda: tmp_path)
    ultimo = {}
    monkeypatch.setattr(mod_archivo, "Cliente",
                        lambda *a, **k: ultimo.setdefault("c", cliente(*a, **k)))
    return ultimo


def _contados(conn, clave):
    return [p[2] for sql, p in conn.ejecutado
            if p and "metricas_diarias" in sql and p[1] == clave]


def test_la_publicacion_que_ya_roto_se_pide_en_vivo_y_esos_pedidos_se_cuentan(
        montar, monkeypatch, tmp_path):
    """LA TERCERA RUTA QUE LE PEDÍA AL PODER JUDICIAL SIN CONTAR (15/09/2026).

    Se arregló la apertura, después el documento firmado, y quedaba esta: una
    publicación que ya salió del archivo se pide en vivo, y esos pedidos no
    entraban en `metricas.PEDIDOS_PJ` ni pasaban por el tope global. Es la
    sección 14.2 por tercera vez, y por eso el test mira el NÚMERO y no solo que
    se haya contado algo: la consulta por IUE y la Ventanilla ya contaban, así
    que "se contó" pasa igual con la lectura en vivo afuera.
    """
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    vivo = _sin_archivo(monkeypatch, tmp_path)
    cliente.get("/e/tok?completo=1")

    assert vivo["c"].fechas == [FECHA_EDICTO], "se pide en vivo esa sola publicación"
    assert sum(_contados(conn, metricas.PEDIDOS_PJ)) == 3 + 2 + 2, \
        "los tres de la lectura en vivo, más la consulta por IUE y la Ventanilla"


def test_con_el_tope_global_alcanzado_la_publicacion_no_se_pide_en_vivo(
        montar, monkeypatch, tmp_path):
    """El tope de lo que pide una persona vale para los tres pedidos de la
    página (R8, extensión), y este era el único que no lo miraba."""
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    vivo = _sin_archivo(monkeypatch, tmp_path)
    monkeypatch.setattr(mod_app.topes, "permitir_consulta",
                        lambda *a, **k: mod_app.topes.BLOQUEO_GLOBAL)
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)

    assert vivo["c"].pedidos == 0, "con el tope alcanzado no se le pide nada al PJ"
    assert _primer_bloque(textos.EDICTOS_PAGINA_NO_DISPONIBLE) in " ".join(html.split())


def _primer_bloque(texto):
    """El primer bloque del texto como sale en la página: los cortes de línea de
    adentro los deshace la plantilla, porque son del ancho del correo."""
    return " ".join(texto.split("\n\n")[0].split())


class _ClienteOtroNumero(_ClienteVivo):
    """La publicación pedida en vivo vuelve con OTRO número.

    Es otra publicación, así que no se acepta (R8, extensión): la página se queda
    sin ninguna entrada que mostrar, que es el caso de B111.
    """

    def publicacion(self, fecha):
        super().publicacion(fecha)
        # Un número que no es NINGUNO de los del aviso: con el de la otra
        # coincidencia, esa publicación se aceptaría y la página tendría un
        # bloque, que es el caso de al lado y no este.
        return mod_archivo.LEIDA, 99, b"%PDF-otra-publicacion"


def test_sin_ninguna_publicacion_leida_la_pagina_igual_dice_las_fechas_y_el_enlace(
        montar, monkeypatch, tmp_path):
    """B111 (16/09/2026). La pantalla que no pudo leer nada NO queda casi vacía.

    Cuando ninguna publicación se puede leer —ya rotó y la que vuelve en vivo
    trae otro número—, la página decía "no podemos mostrarte el detalle" y nada
    más: **perdía las fechas y el enlace**, que los otros tres estados sí dan y
    que no dependen de ninguna consulta, porque van en el aviso. Es la forma que
    R8 nombra: una página casi vacía no deja saber si no hay nada o si fallamos.

    Lo que el test mira es lo que se ve, no el estado que cae: el rango con
    nuestro sujeto, la dirección del enlace y su etiqueta.
    """
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    fila = _token_edicto(publicaciones=[5, 6],
                         fechas=[FECHA_EDICTO, FECHA_EDICTO + timedelta(days=2)])
    cliente, _, _ = _con_edicto(montar, monkeypatch, fila_token=fila)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    vivo = _sin_archivo(monkeypatch, tmp_path, cliente=_ClienteOtroNumero)
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())

    assert vivo["c"].fechas, "se pidieron en vivo: el archivo está vacío"
    assert _primer_bloque(textos.EDICTOS_PAGINA_NO_DISPONIBLE) in html
    assert textos.EDICTOS_PAGINA_PUBLICACIONES.replace("{n}", "2") in html, \
        "cuántas publicaciones, con nuestro sujeto"
    assert "05/01/2099" in html and "07/01/2099" in html, "el rango completo"
    assert mod_resultado.URL_PUBLICACIONES in html, "a dónde ir sin depender de nosotros"
    assert textos.EDICTOS_ENLACE_PUBLICACIONES in html


def _con_rotadas(montar, monkeypatch, en_archivo, con_texto=True):
    """La página con tres publicaciones, y `en_archivo` dice cuáles están.

    El doble de `publicacion` imita al real en lo que decide acá: **sin cliente
    solo mira el archivo**, y en vivo solo se pide lo que no está (14.3).
    """
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    fechas = [FECHA_EDICTO + timedelta(days=n) for n in range(3)]
    fila = _token_edicto(publicaciones=[5, 6, 7], fechas=fechas)
    cliente, _, _pedidos = _con_edicto(montar, monkeypatch, fila_token=fila)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    vivos = []

    def publicacion(carpeta, numero, fecha, cli, permitir=None):
        if numero in en_archivo:
            return b"%PDF", mod_resultado.ARCHIVO
        if cli is None:                      # rotada: el archivo no la tiene
            return None, mod_resultado.NO_DISPONIBLE
        vivos.append(numero)
        return b"%PDF", mod_resultado.EN_VIVO

    monkeypatch.setattr(mod_resultado, "publicacion", publicacion)
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda datos, fecha, numero, *a, **k: (
                            [mod_resultado.Ficha(
                                fecha, numero, NUMERO_EDICTO, False, IUE_EDICTO,
                                "El texto del edicto." if con_texto else "", 1)], 1))
    return cliente, vivos


def test_con_las_publicaciones_rotadas_se_pide_UNA_sola_en_vivo(montar, monkeypatch):
    """LA LECTURA EN VIVO ACOTADA (BACKLOG B89 (a)).

    Un edicto se publica diez días seguidos, así que un aviso puede tener diez
    publicaciones rotadas. Se pedían TODAS —unos 22 MB en una apertura— para
    mostrar lo mismo: `agrupar` se queda con una representante por edicto y el
    resto no aporta una línea de lo que se ve.
    """
    cliente, vivos = _con_rotadas(montar, monkeypatch, en_archivo=())
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)

    assert len(vivos) == 1, f"una sola publicación en vivo, se pidieron {vivos}"
    assert vivos == [7], "la más nueva, o sea la de la fecha más reciente"
    assert textos.EDICTOS_PAGINA_MEDIOS in html, "y la página igual muestra el edicto"


def test_si_el_archivo_ya_trae_el_texto_no_se_pide_nada_en_vivo(montar, monkeypatch):
    """La otra dirección, que es la que evita que el arreglo pida siempre uno:
    con una publicación guardada que ya trae el texto, las rotadas no se piden.
    """
    cliente, vivos = _con_rotadas(montar, monkeypatch, en_archivo=(6,))
    cliente.get("/e/tok?completo=1")
    assert vivos == [], "el archivo ya alcanzaba: no se le pide nada al PJ"


def test_si_lo_que_hay_en_el_archivo_quedo_sin_texto_se_pide_una(montar, monkeypatch):
    """El corte de la firma puede fallar un día y salir bien en otro (R8), así
    que un edicto sin texto todavía justifica un pedido."""
    cliente, vivos = _con_rotadas(montar, monkeypatch, en_archivo=(6,), con_texto=False)
    cliente.get("/e/tok?completo=1")
    assert len(vivos) == 1, "vale gastar uno cuando lo guardado no trajo texto"


def test_la_ultima_publicacion_se_dice_cuando_consta(montar, monkeypatch):
    """LO MÁS CONSECUENTE DE LA PÁGINA (BACKLOG B89 (c)).

    La notificación por edicto se tiene por cumplida el día de la última
    publicación (artículo 89 del CGP, sección 5) y desde ahí corre el plazo.
    `Grupo.ultima` se calculaba desde el principio y no se mostraba: era una
    decisión escrita en R8 que nunca se cableó a la plantilla.

    Y el texto dice DESDE CUÁNDO se cuenta el plazo, no cuánto: eso lo fija
    cada edicto y el sistema no lo trae (14.5).
    """
    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=_ficha())
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "Estuvo publicado en el sitio del Poder Judicial hasta el" in html
    assert "última" not in html.split("Estuvo publicado en el sitio del Poder Judicial hasta el")[1][:40]
    assert "se cuenta desde" not in html  # B756: ningún texto dice desde cuál fecha corre el plazo


def test_la_pagina_dice_en_que_zona_aparecio_el_nombre(montar, monkeypatch):
    """B229, B237 y B245: en la carátula es una parte del juicio; NOMBRADO es el
    tramo donde el juzgado nombra a las personas del caso; mencionado es
    cualquier otro lugar del texto. Cada zona su texto, y sin zona ninguno."""
    import edictos
    for zona, dice, no_dice in (
            (edictos.CARATULA, textos.EDICTOS_PAGINA_ZONA_CARATULA, textos.EDICTOS_PAGINA_ZONA_MENCIONADO),
            (edictos.NOMBRADO, textos.EDICTOS_PAGINA_ZONA_NOMBRADO, textos.EDICTOS_PAGINA_ZONA_MENCIONADO),
            (edictos.MENCIONADO, textos.EDICTOS_PAGINA_ZONA_MENCIONADO, textos.EDICTOS_PAGINA_ZONA_NOMBRADO)):
        ficha = mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, False, IUE_EDICTO,
                                    "Lo que dice el edicto inventado.", 1, zona=zona)
        cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=ficha)
        html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
        assert html_escape(dice) in html and html_escape(no_dice) not in html


def test_la_pagina_dice_el_tipo_de_edicto_de_la_publicacion(montar, monkeypatch):
    """B237 (4): el tipo sale del título de su grupo, sin esperar al Poder
    Judicial. Sin tipo reconocido, no se dice nada."""
    for tipo in ("DIVORCIOS", None):
        ficha = mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, False, IUE_EDICTO,
                                    "Lo que dice el edicto inventado.", 1, tipo=tipo)
        cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=ficha)
        html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
        assert ("<strong>DIVORCIOS</strong>" in html) == (tipo is not None)


def test_sin_la_marca_de_ultima_no_se_afirma_lo_contrario(montar, monkeypatch):
    """La otra dirección, y no es simetría: con la marca ausente NO se dice que
    no sea la última, porque puede ser un día que no pudimos leer."""
    ficha = mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, False, IUE_EDICTO,
                                "Lo que dice el edicto inventado.", 1)
    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=ficha)
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "Estuvo publicado en el sitio del Poder Judicial hasta el" not in html
    assert "se cuenta desde" not in html
    # y la página sigue mostrando el edicto: lo que falta es la línea, no el bloque
    assert textos.EDICTOS_PAGINA_MEDIOS in html


def test_un_edicto_en_varias_publicaciones_es_un_bloque_y_una_consulta(montar, monkeypatch):
    """EL BUG QUE ENCONTRÓ LA PRUEBA DEL FLOW (15/09/2026), y que ningún test
    veía porque todos usaban un aviso de una sola publicación.

    Un edicto se publica varios días con el mismo número. La ruta llamaba a
    `armar` una vez por publicación, así que el límite de aperturas se gastaba
    una vez por publicación: con diez apariciones, la primera apertura se
    cortaba por la mitad y la persona leía "ya consultamos varias veces" la
    primera vez que entraba.
    """
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    fila = _token_edicto(publicaciones=[5, 6],
                         fechas=[FECHA_EDICTO, FECHA_EDICTO + timedelta(days=1)])
    cliente, _, pedidos = _con_edicto(montar, monkeypatch, fila_token=fila)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    # Una ficha por publicación, las dos del MISMO edicto: es un edicto que
    # salió dos días, no dos edictos.
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda datos, fecha, numero, *a, **k: (
                            [mod_resultado.Ficha(fecha, numero, NUMERO_EDICTO, False,
                                                 IUE_EDICTO, "El texto del edicto.", 1)], 1))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)

    assert len(pedidos) == 1, "una sola consulta al PJ: es el mismo edicto"
    assert html.count(textos.EDICTOS_PAGINA_MEDIOS) == 1, "un solo bloque"
    # LAS DOS FECHAS, o el test no distingue "juntó las dos publicaciones" de
    # "se quedó con una": con una sola ficha las otras aserciones pasan igual.
    for fecha in (FECHA_EDICTO, FECHA_EDICTO + timedelta(days=1)):
        assert fecha.strftime("%d/%m/%Y") in html, \
            "las fechas de todas las apariciones van en el bloque"
    # SOLO LAS QUE ESCRIBEN: desde B137 mirar el tope es un `select` sobre la
    # misma tabla, y contarlo diría dos donde hay una.
    aperturas = [p for sql, p in conn.ejecutado
                 if "insert into topes_por_hora" in sql
                 and p[0].startswith("edicto:preguntas:")]
    assert len(aperturas) == 1, "la apertura se gasta una vez, no una por publicación"
    # LA FECHA SE MIRA EN EL MOMENTO Y NO AL IMPORTAR EL ARCHIVO. `AHORA` se
    # evalúa cuando pytest carga el módulo, y el código cuenta con su propio
    # reloj: una corrida que empieza antes de medianoche y llega acá después
    # comparaba dos días distintos. Pasó el 17/09/2026 a las 00:0x —la suite
    # entera en rojo por un test que solo falla de madrugada, que es la clase de
    # rojo que después se lee como un bug del código.
    hoy = datetime.now(politicas.TZ).date()
    assert (metricas.PEDIDOS_PJ, hoy) in conn.contados, \
        "los pedidos de esta página también se cuentan"


def test_la_direccion_del_documento_no_llega_a_la_pagina(montar, monkeypatch):
    """Es una credencial: quien la tiene baja el documento. La página muestra un
    botón a nuestra ruta, que la vuelve a conseguir en el momento."""
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "SECRETO-INVENTADO" not in html and DIRECCION_PDF not in html


def test_el_unico_valor_con_forma_de_credencial_es_el_token_de_la_persona(montar, monkeypatch):
    """La otra mitad de la garantía, y hay que decirla con precisión: el token
    propio SÍ va en el HTML, en el enlace al documento, y tiene que ir. Lo que
    no puede aparecer es ningún otro valor con forma de credencial, que es como
    se filtraría la dirección del documento o un identificador del Poder
    Judicial.

    SIN MUTACIÓN, y es un límite del harness, no una deuda: lo que habría que
    romper para ver este test en rojo vive en la plantilla (poner la dirección
    del documento en un `href`), y `scripts/mutaciones.py` muta archivos Python.
    """
    import re
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    # SE MIRAN LAS DIRECCIONES, no el HTML entero: una credencial se filtra en
    # un enlace, y buscar "cadenas largas" marcaba los nombres de propiedades
    # CSS y las líneas de guiones del `<style>`. Un test que grita por nada se
    # deja de escuchar (sección 14.3).
    direcciones = re.findall(r'(?:href|src)="([^"]+)"', html)
    assert direcciones, "la página tiene enlaces: si no, el test no mira nada"
    assert not [d for d in direcciones if "sigesartools" in d], \
        "la dirección del documento firmado no sale en ningún enlace"
    # Lo que tiene forma de credencial en un enlace tiene que ser el token
    # propio: mezcla de mayúsculas, minúsculas y dígitos, largo de token.
    forma = re.compile(r"[A-Za-z0-9_-]{20,}")
    ajenos = {t for d in direcciones for t in forma.findall(d)
              if t != "tok" and any(c.isdigit() for c in t) and any(c.isupper() for c in t)}
    assert not ajenos, f"credenciales ajenas en un enlace: {ajenos}"


def _partes(texto):
    """Los pedazos del texto que sí aparecen seguidos en el HTML.

    El texto entero no aparece nunca: en el medio de un bloque va el `<a>`, y
    entre bloques van los `</p><p>`. Se corta por los dos, así que lo que queda
    es lo que de verdad se puede buscar como una cadena."""
    return [" ".join(p.split())
            for bloque in texto.split("\n\n")
            for p in bloque.split("{enlace}") if p.strip()]


@pytest.mark.parametrize("estado, texto, otro", [
    (mod_consulta.SIN_RESULTADO, textos.EDICTOS_PAGINA_SIN_RESULTADO,
     textos.EDICTOS_PAGINA_SIN_CONSULTA),
    (mod_consulta.NO_DISPONIBLE,
     textos.EDICTOS_PAGINA_SIN_CONSULTA_DIRECTO.replace("{iue}", "999-99999/2099"),
     textos.EDICTOS_PAGINA_SIN_RESULTADO),
])
def test_cada_estado_de_la_consulta_tiene_su_texto(montar, monkeypatch, estado,
                                                   texto, otro):
    """Un mismo texto para dos estados es la forma de la sección 14.5, y acá
    "no muestra ese edicto" y "no pudimos consultar" son dos hechos distintos.

    SE EXIGE ADEMÁS QUE EL OTRO NO ESTÉ: con solo mirar el propio, un texto que
    los cubriera a los dos pasaría igual, que es justo lo que este test existe
    para impedir."""
    cliente, _, _ = _con_edicto(montar, monkeypatch, consulta=_consulta(estado))
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    for parte in _partes(texto):
        assert parte in html
    assert _partes(otro)[0] not in html
    assert textos.EDICTOS_PAGINA_PDF not in html


# El estado 3 (NO_DISPONIBLE) con una IUE lleva el enlace directo y no el
# buscador: B385, test de abajo.
@pytest.mark.parametrize("estado", [mod_consulta.SIN_RESULTADO])
def test_los_estados_sin_tabla_ofrecen_la_consulta_de_edictos(montar, monkeypatch,
                                                              estado):
    """Sin la tabla por medio, lo único que le queda a la persona es ir al
    sistema del Poder Judicial por su cuenta (16/09/2026). En el estado 2 esto
    reemplaza a "en el juzgado te pueden decir en qué medios se publicó", que
    la mandaba a preguntar por algo que el juzgado no registra."""
    cliente, _, _ = _con_edicto(montar, monkeypatch, consulta=_consulta(estado))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert mod_resultado.URL_CONSULTA_IUE in html
    assert textos.EDICTOS_ENLACE_CONSULTA_IUE in html


def test_el_error_de_la_consulta_lleva_el_numero_y_el_enlace_directo(montar, monkeypatch):
    """B385 (17/10/2026, prueba del responsable en producción): el bloque de
    error mandaba al buscador de edictos sin decir qué escribir. Con UNA IUE, el
    número va DENTRO del texto y el enlace es el directo al expediente, no el
    buscador. Se exige en los tres lugares donde el bloque se dibuja: el estado
    3 de la página completa, el respaldo de CSS y la plantilla del script."""
    cliente, _, _ = _con_edicto(montar, monkeypatch,
                                consulta=_consulta(mod_consulta.NO_DISPONIBLE))
    completa = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    diferida = " ".join(_pagina_armada(cliente).split())
    directo = f"{textos.PJ_BUSCADOR}?sede=999&amp;numero=99999&amp;anio=2099&amp;bAceptar=Ver+Datos"
    frase = f"el expediente de este edicto es el {IUE_EDICTO}: <a href=\"{directo}\""
    assert frase in completa
    assert completa.count(frase) == 1
    assert mod_resultado.URL_CONSULTA_IUE not in completa
    # La diferida: el respaldo y la plantilla del edicto, y ninguna con el buscador.
    assert diferida.count(frase) == 2
    assert f'id="pj-error-{NUMERO_EDICTO}"' in diferida
    assert mod_resultado.URL_CONSULTA_IUE not in diferida.split('id="pj-error"')[0]


def test_el_error_sin_direccion_directa_sigue_con_el_buscador_y_el_numero(montar, monkeypatch):
    """B385: si la IUE no tiene la forma que arma la dirección directa, queda el
    buscador con el número pegado al texto (lo que ya había): ni sin enlace ni
    sin número."""
    cliente, _, _ = _con_edicto(montar, monkeypatch,
                                consulta=_consulta(mod_consulta.NO_DISPONIBLE),
                                ficha=_ficha(iue="sin-forma"))
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    assert mod_resultado.URL_CONSULTA_IUE in html
    assert "sin-forma" in html
    assert "el expediente de este edicto es el sin-forma:" not in html


# El estado 3 (NO_DISPONIBLE) con una IUE lleva el enlace directo y no el
# buscador: B385, test de abajo.
@pytest.mark.parametrize("estado", [mod_consulta.SIN_RESULTADO])
def test_los_estados_sin_tabla_nombran_la_publicacion_del_poder_judicial(
        montar, monkeypatch, estado):
    """LA FILA DEL PODER JUDICIAL LA TENEMOS SIN CONSULTAR NADA: las fechas
    están en el aviso y la página ya las imprime.

    B262 (24/09/2026, redacción del responsable): la frase «el aviso salió en la
    publicación diaria… en las fechas que ves arriba» SE FUE, porque repetía lo
    que dice el renglón de arriba —«Lo encontramos en N publicaciones, del X al
    Y»—, y lo que se pidió fue agrupar. Lo que el test cuida es que el HECHO
    siga en la pantalla y que lo que falta se siga diciendo: el alcance dicho
    (14.5), sin afirmar que NO haya salido en otro lado."""
    cliente, _, _ = _con_edicto(montar, monkeypatch, consulta=_consulta(estado))
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    assert "Lo encontramos en" in html, "las fechas de la publicación siguen"
    assert "no podemos mostrarte en qué otros medios" in html or \
           "no sabemos si también se publicó" in html


def _primera_oracion(texto):
    """La primera oración del texto de un estado, como la imprime la página.

    Comparar el texto CRUDO contra el HTML no sirve para nada: los cuatro
    llevan la marca `{enlace}`, que la plantilla reemplaza, así que una
    aserción sobre el texto entero no puede fallar nunca (14.3)."""
    return " ".join(texto.split("{enlace}")[0].split()).split(". ")[0] + "."


@pytest.mark.parametrize("texto", [textos.EDICTOS_PAGINA_SIN_RESULTADO,
                                   textos.EDICTOS_PAGINA_SIN_CONSULTA,
                                   textos.EDICTOS_PAGINA_NO_DISPONIBLE])
def test_una_entrada_sin_corte_de_firma_con_tabla_y_pdf_no_lleva_texto_nuestro(
        montar, monkeypatch, texto):
    """B1a: QUÉ SE MUESTRA SE RESUELVE POR QUÉ LLEGÓ, no por si hubo corte.

    Con la tabla por medio y el documento firmado, el documento dice lo que el
    texto cortado habría dicho, así que no va ningún texto nuestro; sin ellos va
    el del estado, para que la página no se lea como que no hay nada (R8,
    extensión). Estaba escrito en la plantilla y en R8 y no lo ejercía nada.

    LAS DOS DIRECCIONES VAN JUNTAS a propósito: la mitad negativa sola pasaría
    igual si la página dejara de imprimir cualquier texto (14.3)."""
    sin_texto = _ficha(texto=None)
    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=sin_texto)
    con_tabla = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    assert _primera_oracion(texto) not in con_tabla
    assert textos.EDICTOS_PAGINA_PDF in con_tabla, "el documento firmado es lo que reemplaza al texto"

    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=sin_texto,
                                consulta=_consulta(mod_consulta.NO_DISPONIBLE))
    sin_tabla = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    assert _primera_oracion(textos.EDICTOS_PAGINA_SIN_CONSULTA) in sin_tabla
    assert textos.EDICTOS_PAGINA_PDF not in sin_tabla


def test_la_pagina_de_edictos_ofrece_a_donde_ir(montar, monkeypatch):
    """17/09/2026, pedido del responsable. Era la única página con texto largo
    que no ofrecía Defensoría ni consultorios, y es la pantalla donde alguien
    acaba de enterarse de que lo emplazaron.

    VA UNA VEZ, no por cada edicto: con varias coincidencias un pie repetido
    deja de leerse.

    Y NO SE LE AGREGA NADA SOBRE PLAZOS: la urgencia ya está en la salvedad de
    arriba, y un número es lo que 14.5 prohíbe mientras el abogado no conteste.
    """
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    pie = " ".join(textos.PIE_PAGINA.split())
    assert pie in html
    assert html.count("consultá con un abogado") == 1
    assert "días" not in pie, "el pie no afirma ningún plazo"


def test_sin_una_sola_iue_la_pagina_no_consulta_y_ofrece_el_enlace(montar, monkeypatch):
    """El quinto caso: no falló nada, así que no va el texto del estado 3."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch, ficha=_ficha(iue=None, iues=0))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert pedidos == []
    assert textos.EDICTOS_ENLACE_PUBLICACIONES in html and "verpublicaciones" in html
    assert " ".join(textos.EDICTOS_PAGINA_SIN_CONSULTA.split()) not in " ".join(html.split())


def test_el_documento_se_pide_con_la_iue_que_sale_de_la_publicacion(montar, monkeypatch):
    """La IUE se vuelve a derivar del archivo y del nombre declarado: la
    dirección que se tocó es del cliente y no es confiable."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    r = cliente.get(f"/e/tok/pdf/5/{NUMERO_EDICTO}")
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert r.get_data() == b"%PDF-1.4 inventado"
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)]


@pytest.mark.parametrize("directo", [True, False])
def test_la_falla_del_documento_lleva_el_enlace_y_no_la_marca(montar, monkeypatch, directo):
    """B1179: la página de la falla mostraba «{enlace}» escrito. Va el mismo
    bloque que en la página del edicto: el enlace directo al expediente, o el
    buscador con el número si la dirección directa no se puede armar."""
    iue = IUE_EDICTO if directo else "sin forma de IUE"
    cliente, _, pedidos = _con_edicto(montar, monkeypatch, ficha=_ficha(iue=iue), pdf=None)
    r = cliente.get(f"/e/tok/pdf/5/{NUMERO_EDICTO}")
    html = " ".join(r.get_data(as_text=True).split())
    assert r.status_code == 200 and pedidos == [(iue, NUMERO_EDICTO)]
    assert "{enlace}" not in html and "{iue}" not in html
    texto = textos.EDICTOS_PAGINA_SIN_CONSULTA_DIRECTO if directo else textos.EDICTOS_PAGINA_SIN_CONSULTA
    for parte in _partes(texto.replace("{iue}", iue)):
        assert parte in html
    if directo:
        assert f'href="{textos.PJ_BUSCADOR}?sede=' in html and textos.EDICTOS_ENLACE_EXPEDIENTE_PJ in html
    else:
        assert f'href="{mod_resultado.URL_CONSULTA_IUE}"' in html and textos.EDICTOS_ENLACE_CONSULTA_IUE in html
        assert " ".join(textos.EDICTOS_PAGINA_ESCRIBIR_IUE.replace("{iue}", iue).split()) in html


@pytest.mark.parametrize("ruta", ["/e/tok/pdf/99/10", "/e/tok/pdf/5/77"])
def test_el_documento_de_otra_publicacion_o_de_otro_edicto_no_existe(montar, monkeypatch, ruta):
    """Sin esto el endpoint es un proxy para pedir publicaciones y edictos que
    no son los de esta persona."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    assert cliente.get(ruta).status_code == 404 and pedidos == []


# El del fin de búsqueda (B218) lo cubre `test_sender_edictos`, ya armado.
@pytest.mark.parametrize("texto", [textos.EDICTOS_AVISO_NUEVO])
def test_el_mensaje_de_edictos_no_dice_de_que_se_trata(texto):
    """R1: aparece en la pantalla bloqueada. Ni "edicto", ni juzgado, ni un
    número; y tampoco vacío: dice qué hacer. Decía "tocá", y desde el 15/09/2026
    nombra el resultado y no el gesto (sección 15): lo que se exige es que lleve
    al botón."""
    import re
    bajo = texto.lower()
    assert "edicto" not in bajo and "juzgado" not in bajo and "expediente" not in bajo
    assert not re.search(r"\d", texto)
    assert "botón" in bajo


def test_con_un_decreto_solo_el_ultimo_dia_igual_dice_cuando_consultamos(montar):
    """Con un decreto solo no hay oficina que nombrar, y la página dice igual cuándo consultamos: al pie (B1134)."""
    cliente, _ = montar(fila(ultimo_chequeo_at=AHORA - timedelta(hours=2)),
                        [mov("Decreto", "5/2026")])
    for ruta in ("/v/tok", "/v/tok/actual"):
        html = cliente.get(ruta).get_data(as_text=True)
        assert html.count("Información actualizada al ") == 1, ruta
        assert "se encuentra en:" not in html and textos.LO_NUEVO_ESTA_EN not in html, ruta


def test_la_cuenta_de_dias_habiles_de_la_pagina_recibe_la_sede(montar, monkeypatch):
    """B48, del lado de la página: la cuenta tiene que saber de qué sede es el
    expediente para descontar sus días inhábiles propios."""
    import calendario
    import web.app as mod_app
    recibidas = []
    real = calendario.dias_habiles
    monkeypatch.setattr(calendario, "dias_habiles",
                        lambda d, h, sede=None: recibidas.append(sede) or real(d, h, sede))
    monkeypatch.setattr(mod_app.anomalia, "se_puede_mostrar", lambda *a: True)
    cliente, _ = montar(fila(envio_id=None, lote=None), movimientos=[],
                        ultimos=[mov("Mesa De Giro")])
    cliente.get("/v/tok")
    assert recibidas and set(recibidas) == {"Jdo.Ldo. Ejemplo 2ºT"}


def test_la_pagina_de_edictos_pasa_las_paginas_guardadas_de_cada_publicacion(montar, monkeypatch):
    """B128: cada publicación se lee en las páginas que guardó la tanda, y la que
    no tiene página —un aviso viejo, o una entrada que no se pudo ubicar— entera."""
    fila = _token_edicto(publicaciones=[5, 6], fechas=[FECHA_EDICTO, date(2099, 1, 6)],
                         paginas_desde=[3, None], paginas_hasta=[4, None])
    cliente, repo, _ = _con_edicto(montar, monkeypatch, fila_token=fila)
    pedidas = {}

    def fichas(datos, fecha, numero, buscador, paginas=None):
        pedidas[numero] = paginas
        return [_ficha()], 1

    monkeypatch.setattr(mod_resultado, "fichas", fichas)
    assert cliente.get("/e/tok?completo=1").status_code == 200
    assert pedidas == {5: (3, 4), 6: None}


# --- B130: la página se ve enseguida, y lo del Poder Judicial llega después ----

def _normal(html):
    return " ".join(html.split())


def test_la_pagina_de_edictos_se_dibuja_sin_consultar_al_poder_judicial(montar, monkeypatch):
    """Lo del archivo —el texto, las fechas— sale enseguida; el juzgado, los
    medios y el documento los trae `/e/<token>/pj`. La página no consulta."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    r = cliente.get("/e/tok")
    html = _normal(_pagina_armada(cliente))
    assert pedidos == [], "la página no le pide nada al Poder Judicial"
    assert "Lo que dice el edicto inventado." in html
    # B301: lo que la página trae son los dos botones, no una espera arrancada
    # sola. Los rótulos son los que aprobó el responsable.
    assert textos.EDICTOS_PAGINA_PREGUNTA_JUZGADO in html
    assert textos.EDICTOS_PAGINA_PREGUNTA_MEDIOS in html
    assert 'data-pj="/e/tok/pj"' in html and 'src="/static/edicto.js?v=' in html
    assert 'url=/e/tok?completo=1' in html, "sin JavaScript, la página completa"
    assert "RUBRO INVENTADO" not in html and textos.EDICTOS_PAGINA_PDF not in html
    assert ("edicto_usado", "tok") in repo.escrito


def test_lo_que_trae_la_consulta_diferida_es_lo_mismo_que_la_pagina_completa(montar, monkeypatch):
    """Una sola forma de dibujarlo: los pedazos de `/pj` son los de la página
    completa, letra por letra."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    r = cliente.get("/e/tok/pj")
    assert r.status_code == 200
    (g,) = r.get_json()["grupos"]
    assert g["edicto"] == NUMERO_EDICTO
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)], "acá sí se consulta, una vez"
    assert "RUBRO INVENTADO" in g[JUZGADO] and textos.EDICTOS_PAGINA_PDF in g[MEDIOS]
    assert ("edicto_usado", "tok") not in repo.escrito, "usar el enlace es abrir la página"
    completo = _normal(cliente.get("/e/tok?completo=1").get_data(as_text=True))
    assert _normal(g[JUZGADO]) in completo and _normal(g[MEDIOS]) in completo


def test_la_consulta_diferida_con_token_invalido_o_vencido(montar, monkeypatch):
    cliente, repo = _montar_edicto(montar, monkeypatch, None)
    assert cliente.get("/e/tok/pj").status_code == 404
    cliente, repo = _montar_edicto(montar, monkeypatch,
                                   _token_edicto(vence_at=AHORA - timedelta(days=1)))
    assert cliente.get("/e/tok/pj").status_code == 410


def test_el_unico_script_del_sitio_es_propio_y_solo_en_la_pagina_del_edicto(montar, monkeypatch):
    """La política de scripts se abre en esta página y en ninguna otra, y solo a
    archivos propios: nada en línea, nada de afuera."""
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    csp = cliente.get("/e/tok").headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "connect-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("script-src")[1]
    # B626: el menú de la barra (`menu.js`) está en todas las páginas, así que todas permiten un script PROPIO, y solo la del edicto tiene además `connect-src`.
    csp_faqs = cliente.get("/faqs").headers["Content-Security-Policy"]
    assert csp_faqs.endswith("; script-src 'self'") and "connect-src" not in csp_faqs
    # B319: la portada registra el service worker, sin `connect-src`.
    csp_portada = cliente.get("/").headers["Content-Security-Policy"]
    assert csp_portada.endswith("; script-src 'self'")
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "web" / "static" / "edicto.js").read_text()
    assert "http" not in js, "el script no habla con nadie de afuera"
    plantillas = Path(__file__).resolve().parent.parent / "web" / "plantillas"
    con_script = sorted(p.name for p in plantillas.glob("*.html")
                        if re.search(r"<script(?![^>]*application/ld\+json)", p.read_text()))
    # B486: `_medios.html` carga `medios.js`. B577: `alta_edictos.html` carga `prueba_de_trabajo.js` (la prueba de trabajo de la búsqueda por nombre).
    # B590: `foco.js` (lleva el foco al error o al resultado) en `alta.html`, `alta_edictos.html` y `alta_edictos_resultado.html`, y `espera.js` (anuncia la espera de la búsqueda de expedientes) en `alta.html`.
    # B626: `base.html` carga `menu.js`, el menú ☰ de la barra.
    # B972: `llano.js` (la espera de «¿Querés que te lo expliquemos?») en `detalle.html` y `un_decreto.html`, solo con la llave prendida.
    # B975: `_glosario.html` carga `glosario.js`, que abre el glosario plegado al tocar una palabra subrayada.
    assert con_script == ["_glosario.html", "_medios.html", "alta.html", "alta_confirmar.html", "alta_edictos.html", "alta_edictos_resultado.html", "alta_reconocer.html", "alta_resultado.html", "base.html", "contacto.html", "cuenta.html", "decretos.html", "detalle.html", "edicto.html", "mensaje.html", "mis_expedientes.html", "portada.html", "un_decreto.html", "vigilar_nombre.html", "vigilar_nombre_confirmar.html"]   # B618 (5): `foco.js` también en las dos pantallas de vigilar un nombre; B702: y en la cuenta, al recibo o al error


# --- B130, las cuatro condiciones del responsable (18/09/2026) --------------------

JUZGADO, MEDIOS = mod_resultado.JUZGADO, mod_resultado.MEDIOS


def _zona(html, que, edicto):
    """La etiqueta de apertura de la zona donde cae la respuesta de `que`."""
    m = re.search(r'<div id="pj-%s-%s"[^>]*>' % (que, edicto), html)
    assert m, "falta la zona %s" % que
    return m.group(0)


def test_sin_javascript_la_pagina_trae_el_contenido_entero(montar, monkeypatch):
    """CONDICIÓN (d): SIN SCRIPTS, LA PÁGINA COMPLETA. Se pide como la pide un
    navegador sin JavaScript: no se ejecuta nada, se sigue la única instrucción
    que un navegador así obedece —el `<meta refresh>` de adentro del
    `<noscript>`— y lo que llega tiene que traer lo que la página diferida deja
    para el script: el juzgado, el rubro, los medios y el documento.

    No alcanza con que exista `?completo=1`: si el `<noscript>` no lleva ahí, o
    si esa dirección vuelve a diferir, quien no tiene scripts se queda con la
    espera, y este test se pone rojo."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    html = _pagina_armada(cliente)
    noscript = re.findall(r"<noscript>(.*?)</noscript>", html, re.S)
    assert noscript, "la página diferida no le dice nada a un navegador sin scripts"
    destino = re.search(r'http-equiv="refresh" content="0; url=([^"]+)"', noscript[0])
    assert destino, "el <noscript> no lleva a ningún lado"
    completo = cliente.get(destino.group(1).replace("&amp;", "&"))
    assert completo.status_code == 200
    texto = _normal(completo.get_data(as_text=True))
    # B626 y B1220: quedan el de «Copiar» (sin él no hay botón) y el de la barra; ninguno hace falta para leer la página.
    assert re.findall(r"<script[^>]*>", re.sub(r"\?v=[0-9a-f]{10}", "", texto)) == ['<script src="/static/copiar.js" defer>', '<script src="/static/menu.js" defer>'], "la página sin scripts no puede depender de uno"
    assert "RUBRO INVENTADO" in texto and "Calle Inventada 123" in texto
    assert "Diario Inventado de Ejemplo" in texto and textos.EDICTOS_PAGINA_PDF in texto
    # B301: sin scripts no hay botón que apretar, así que la página pide las dos
    # al cargar y no muestra ninguno. Un botón que no puede hacer nada es peor
    # que no estar.
    for rotulo in (textos.EDICTOS_PAGINA_PREGUNTA_JUZGADO, textos.EDICTOS_PAGINA_PREGUNTA_MEDIOS):
        assert rotulo not in texto, rotulo
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)]


def test_lo_que_llega_despues_se_anuncia_y_cada_boton_dice_cuanto_puede_tardar(montar, monkeypatch):
    """CONDICIÓN (a). La zona de cada pregunta es una región viva
    (`aria-live="polite"`): el script le pone `aria-busy` al pedir y la baja al
    dibujar, así que el lector de pantalla espera y lee lo nuevo.

    LLEGAN SIN `aria-busy` (B301): antes la página arrancaba la consulta sola, y
    ahora no hay nada en camino hasta que alguien aprieta. Cuánto puede tardar lo
    dice la línea de cada botón, con el plazo real.

    LO QUE ESTE TEST NO CUBRE, dicho: que el script baje `aria-busy` y que un
    lector de pantalla de verdad lo anuncie. Eso se miró en el navegador (el
    árbol de accesibilidad de Chromium), no con VoiceOver ni NVDA."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    html = _pagina_armada(cliente)
    for que in (JUZGADO, MEDIOS):
        zona = _zona(html, que, NUMERO_EDICTO)
        assert 'aria-live="polite"' in zona, que
        assert "aria-busy" not in zona, "nada está en camino hasta que alguien pregunta"
    for espera in (textos.EDICTOS_PAGINA_ESPERA_JUZGADO, textos.EDICTOS_PAGINA_ESPERA_MEDIOS):
        for linea in espera.split("\n"):
            assert _normal(linea) in _normal(html)
        assert espera == textos.EDICTOS_PAGINA_ESPERA, "una sola espera para toda la página (14.4)"
    js = (Path(__file__).resolve().parent.parent / "web" / "static" / "edicto.js").read_text()
    assert 'setAttribute("aria-busy", "true")' in js
    assert 'setAttribute("aria-busy", "false")' in js


def test_si_lo_del_poder_judicial_no_vuelve_la_pagina_lo_dice(montar, monkeypatch):
    """CONDICIÓN (b). El plazo del script sale de `politicas` y llega a la
    página; la zona de abajo trae el estado 3 dibujado —el script lo usa si
    falla o se agota el plazo, y el CSS lo muestra si el script no llega—; y el
    script tiene su reloj, corta el pedido y completa lo que no llegó."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    html = _pagina_armada(cliente)
    assert 'data-espera="%d"' % politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO in html
    estado_3 = _normal(textos.EDICTOS_PAGINA_SIN_CONSULTA.split("\n\n")[0])
    assert 'class="pj-respaldo"' in html and estado_3 in _normal(html)
    assert "animation: pj-respaldo 0s %ds forwards" % politicas.SEGUNDOS_ESPERA_PAGINA_EDICTO in _base_css.con_hojas(cliente, html)
    # B301: cada pregunta tiene su texto de fallo, y el del juzgado no habla de
    # medios ni al revés (14.5).
    assert 'id="pj-sin-juzgado"' in html
    assert _normal(textos.EDICTOS_PAGINA_SIN_JUZGADO) in _normal(html)
    js = (Path(__file__).resolve().parent.parent / "web" / "static" / "edicto.js").read_text()
    assert "setTimeout" in js and "abort()" in js and "completar(que, todas)" in js
    base = _base_css.leer(Path(__file__).resolve().parent.parent / "web" / "plantillas" / "base.html")
    assert "html[data-pj] .pj-respaldo { animation: none; }" in base


def test_el_permiso_de_scripts_se_abre_en_una_sola_direccion_y_solo_a_lo_propio(montar, monkeypatch):
    """CONDICIÓN (c), sobre TODAS las rutas del sitio y no sobre dos elegidas:
    `script-src` aparece solo en la página del edicto, y ahí dice exactamente
    `'self'`. Recorre el mapa de rutas de Flask, así que una ruta nueva entra
    sola. Y ningún script de afuera: el único archivo de scripts es el propio, no
    nombra ninguna dirección, y ninguna plantilla carga otro."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    app = cliente.application
    # EL LITERAL ENTERO, A PROPÓSITO: cualquier agregado a la CSP pone este test
    # en rojo y obliga a mirarlo, que es para lo que existe. `frame-ancestors
    # 'none'` entró el 14/10/2026 (B360 punto 5) y reemplaza a
    # `X-Frame-Options`; **las dos a la vez serían dos lugares con la misma
    # política** (14.4).
    esperada = ("default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; "
                "frame-ancestors 'none'; manifest-src 'self'; script-src 'self'; connect-src 'self'")
    con_scripts, solo_script = [], []
    armar = app.url_map.bind("localhost")
    for regla in app.url_map.iter_rules():
        valores = {a: (1 if isinstance(regla._converters.get(a), IntegerConverter) else "x")
                   for a in regla.arguments}
        with app.test_request_context(armar.build(regla.endpoint, valores)):
            csp = app.process_response(app.response_class()).headers["Content-Security-Policy"]
        if "connect-src" in csp:
            con_scripts.append(regla.endpoint)
            assert csp == esperada, csp
        else:    # B626: TODAS las demás permiten un script propio (el menú de la barra), sin `connect-src`
            solo_script.append(regla.endpoint)
            assert csp == esperada.replace("; connect-src 'self'", ""), csp
    assert con_scripts == ["edicto"], con_scripts
    assert len(solo_script) == len(list(app.url_map.iter_rules())) - 1, solo_script
    raiz = Path(__file__).resolve().parent.parent / "web"
    assert sorted(p.name for p in (raiz / "static").rglob("*.js")) == ["audiencia.js", "copiar.js", "demo.js", "edicto.js", "espera.js", "foco.js", "glosario.js", "llano.js", "medios.js", "menu.js", "plegar.js", "prueba_de_trabajo.js", "registro.js", "sw.js"]
    js = (raiz / "static" / "edicto.js").read_text()
    assert not re.search(r"https?:|//[a-z0-9-]+\.[a-z]", js), "el script no nombra direcciones"
    # B1220: lo que se copia queda en el teléfono: ni red ni nada guardado (R2).
    copiar = (raiz / "static" / "copiar.js").read_text()
    assert not re.search(r"https?:|fetch|XMLHttpRequest|sendBeacon|Storage|indexedDB|cookie|\.src\b", copiar)
    # B1329: las casillas de la audiencia mandan solo a la ruta de su propio formulario y no guardan nada en el teléfono.
    casillas = (raiz / "static" / "audiencia.js").read_text()
    assert not re.search(r"https?:|XMLHttpRequest|sendBeacon|Storage|indexedDB|cookie|\.src\b", casillas)
    assert casillas.count("fetch(") == 1 and 'fetch(form.getAttribute("action")' in casillas
    for p in (raiz / "plantillas").glob("*.html"):
        for etiqueta in re.findall(r"<script\b[^>]*>", p.read_text()):
            if "application/ld+json" in etiqueta:
                continue    # datos, no código: no se ejecuta y la política no lo deja
            assert p.name in ("edicto.html", "portada.html", "_medios.html", "alta.html", "alta_edictos.html", "alta_edictos_resultado.html", "alta_reconocer.html", "base.html", "contacto.html", "vigilar_nombre.html", "vigilar_nombre_confirmar.html", "cuenta.html", "un_decreto.html", "decretos.html", "detalle.html", "_glosario.html", "alta_confirmar.html", "alta_resultado.html", "mensaje.html", "mis_expedientes.html"), p.name
            assert re.fullmatch(r"""<script src="\{\{ estatico\('(audiencia|copiar|demo|edicto|registro|medios|menu|prueba_de_trabajo|foco|espera|llano|glosario|plegar)\.js'\) \}\}" defer>""", etiqueta), etiqueta
    # B590: `foco.js` y `espera.js` corren sin `connect-src` también: no nombran direcciones ni usan ninguna API de red, y no guardan nada.
    # B972: `llano.js` (la espera de «¿Querés que te lo expliquemos?»), lo mismo.
    # B975: `glosario.js` (abre el glosario plegado), lo mismo.
    for nombre in ("demo.js", "foco.js", "espera.js", "menu.js", "glosario.js", "plegar.js"):   # B626: `menu.js` también: ni direcciones ni red ni almacenamiento
        propio = (raiz / "static" / nombre).read_text()
        assert not re.search(r"https?:|//[a-z0-9-]+\.[a-z]", propio), nombre
        assert not re.search(r"\b(fetch|XMLHttpRequest|WebSocket|sendBeacon|EventSource|importScripts|eval|localStorage|sessionStorage|document\.cookie)\b|new Function", propio), nombre
    # B1223: `llano.js` pide la explicación sin cambiar de página. Es el único pedido que hace, a la ruta del propio
    # formulario, y no guarda nada ni ejecuta texto.
    llano = (raiz / "static" / "llano.js").read_text()
    assert not re.search(r"https?:|//[a-z0-9-]+\.[a-z]", llano)
    assert re.findall(r"fetch\(([^,]*),", llano) == ['form.getAttribute("action")']
    assert not re.search(r"\b(XMLHttpRequest|WebSocket|sendBeacon|EventSource|importScripts|eval|localStorage|sessionStorage|document\.cookie)\b|new Function", llano)
    # B577: la prueba de trabajo corre SIN `connect-src` (la política de las páginas del alta no lo trae), así que además de no nombrar direcciones
    # no puede usar ninguna API de red: manda el formulario con `form.submit()` y nada más.
    pt = (raiz / "static" / "prueba_de_trabajo.js").read_text()
    assert not re.search(r"https?:|//[a-z0-9-]+\.[a-z]", pt), "el script no nombra direcciones"
    assert not re.search(r"\b(fetch|XMLHttpRequest|WebSocket|sendBeacon|EventSource|importScripts|eval|localStorage|sessionStorage|document\.cookie)\b|new Function", pt), \
        "el script no habla con nadie, no guarda nada y no ejecuta texto"



# --- B301: nada sale solo, y cada pregunta cuenta una --------------------------

def test_la_pagina_no_le_pide_nada_al_poder_judicial_hasta_que_alguien_pregunta(montar, monkeypatch):
    """B301. Hasta hoy la página se dibujaba sin consultar **y el script pedía
    igual, solo porque la página había cargado**: eso es consultar al cargar con
    otra cara. Ahora el script pide al apretar un botón y no antes.

    Se mira sobre el archivo del script, que es lo único que decide cuándo sale
    el pedido: que el pedido cuelgue de un `click` y que no haya ninguna llamada
    a `preguntar` o a `pedir` que arranque sola."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    cliente.get("/e/tok")
    assert pedidos == []
    js = (Path(__file__).resolve().parent.parent / "web" / "static" / "edicto.js").read_text()
    assert 'addEventListener("click"' in js
    cuerpo = js[js.index("(function ()"):]
    arranque = [l for l in cuerpo.splitlines()
                if re.match(r"  (preguntar|pedir)\(", l)]
    assert arranque == [], arranque


def test_cada_pregunta_consulta_solo_lo_suyo(montar, monkeypatch):
    """Un botón por pregunta quiere decir una consulta por pregunta: el juzgado
    sale de la Ventanilla y los medios de la consulta por IUE, y pedir uno no
    paga el otro. Y la respuesta trae solo la zona de lo que se preguntó: si
    trajera las dos, la página dibujaría algo que nadie pidió."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    ubicadas = []
    monkeypatch.setattr(mod_resultado, "ubicacion",
                        lambda session, iue: ubicadas.append(iue))
    (g,) = cliente.get("/e/tok/pj?que=%s" % MEDIOS).get_json()["grupos"]
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)] and ubicadas == []
    assert g[MEDIOS] and g[JUZGADO] is None
    del pedidos[:]
    (g,) = cliente.get("/e/tok/pj?que=%s" % JUZGADO).get_json()["grupos"]
    assert pedidos == [] and ubicadas == [IUE_EDICTO]
    assert g[JUZGADO] and g[MEDIOS] is None


def test_una_pregunta_desconocida_trae_las_dos_y_no_deja_la_pagina_a_medias(montar, monkeypatch):
    """Una dirección que alguien toca no puede dejar la pantalla sin nada: con
    `que` desconocido se contesta como antes de B301, las dos."""
    cliente, _, pedidos = _con_edicto(montar, monkeypatch)
    (g,) = cliente.get("/e/tok/pj?que=cualquiera").get_json()["grupos"]
    assert g[JUZGADO] and g[MEDIOS]


def test_el_mensaje_del_tope_habla_de_preguntas_y_no_de_busquedas(montar, monkeypatch):
    """EL LÍMITE CUENTA POR PREGUNTA (B301), así que el mensaje habla de
    preguntas, que es lo que la persona ve: un botón.

    Y NUNCA DE «BÚSQUEDAS», que es como estaba escrito: la búsqueda por nombre
    es otra cosa y es una sola por cuenta (R8), así que ese nombre acá podía
    leerse como que se gastó eso. Tampoco de «aperturas», que es vocabulario
    nuestro y no algo que nadie pueda contar.

    Que cada pregunta gaste exactamente una y que el tope sean doce se ejerce
    contra la cuenta en `tests/test_resultado_edictos.py`: acá la conexión es un
    doble y no cuenta nada."""
    texto = _normal(textos.EDICTOS_PAGINA_LIMITE).lower()
    assert "pregunt" in texto
    assert "apertura" not in texto and "búsqueda" not in texto
    assert politicas.MAX_PREGUNTAS_EDICTO_HORA == 12


def test_si_la_pregunta_del_juzgado_no_vuelve_con_nada_la_pagina_lo_dice(montar, monkeypatch):
    """Un botón que se aprieta y deja la pantalla igual es la 14.5. El texto no
    afirma nada del expediente: solo que no pudimos consultar."""
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    monkeypatch.setattr(mod_resultado, "ubicacion", lambda session, iue: None)
    (g,) = cliente.get("/e/tok/pj?que=%s" % JUZGADO).get_json()["grupos"]
    assert _normal(textos.EDICTOS_PAGINA_SIN_JUZGADO) in _normal(g[JUZGADO])


def test_el_tope_lo_dice_la_zona_que_se_dibuja_y_no_dos_veces(montar, monkeypatch):
    """Con las dos preguntas, el texto del tope lo dice la zona de abajo: en las
    dos sería decir dos veces lo mismo. Preguntando SOLO por el juzgado no hay
    otra zona, así que va ahí: una pregunta que no dice qué pasó es la 14.5."""
    cliente, _, _ = _con_edicto(montar, monkeypatch, consulta=_consulta(mod_consulta.NO_DISPONIBLE))
    monkeypatch.setattr(mod_resultado, "ubicacion", lambda session, iue: None)
    monkeypatch.setattr(mod_resultado.topes, "permitir_pregunta_edicto",
                        lambda *a, **k: False)
    tope = _normal(textos.EDICTOS_PAGINA_LIMITE.split("{hora}")[0])
    (g,) = cliente.get("/e/tok/pj?que=%s" % JUZGADO).get_json()["grupos"]
    assert tope in _normal(g[JUZGADO]), "preguntando solo por el juzgado, lo dice acá"
    (g,) = cliente.get("/e/tok/pj").get_json()["grupos"]
    assert tope not in _normal(g[JUZGADO]) and tope in _normal(g[MEDIOS])


def test_los_botones_de_las_preguntas_no_se_ven_sin_el_script(montar, monkeypatch):
    """Un botón que no puede hacer nada es peor que no estar: quien los muestra
    es el script, marcando `<html>` al arrancar, y sin él queda el respaldo."""
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    html = _pagina_armada(cliente)
    assert 'class="pj-preguntas"' in html
    base = _base_css.leer(Path(__file__).resolve().parent.parent / "web" / "plantillas" / "base.html")
    assert ".pj-preguntas { display: none; }" in base
    assert "html[data-pj] .pj-preguntas" in base
    js = (Path(__file__).resolve().parent.parent / "web" / "static" / "edicto.js").read_text()
    assert 'setAttribute("data-pj", "vivo")' in js
    # Y el botón se va al pedir: nadie puede gastar dos preguntas del tope por
    # la misma respuesta.
    assert '.pj-pregunta[data-pj-pedido] > button { display: none; }' in base
    assert 'setAttribute("data-pj-pedido", "si")' in js


# --- B216: los edictos como puerta a los expedientes -------------------------

IUE_OTRA = "998-99999/2099"


def _con_iues(montar, monkeypatch, todas, seguidas=(), estado=None, rompe=False):
    ficha = mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, True,
                                todas[0] if len(todas) == 1 else None,
                                "Lo que dice el edicto inventado.", len(todas), tuple(todas))
    cliente, repo, _ = _con_edicto(montar, monkeypatch, ficha=ficha)
    repo.seguidas = list(seguidas)
    consultas = []

    def datos(sesion_pj, iue):
        consultas.append(iue)
        if rompe:
            raise TimeoutError("el PJ no contestó")
        return {"estado": estado or reglas.ESTADO_OK, "iue": iue,
                "sede": "Juzgado Inventado", "ultimo_mov_at": None,
                "movimientos": [], "pedidos": 1}

    monkeypatch.setattr(mod_app.alta, "_datos_del_expediente", datos)
    return cliente, repo, consultas


def test_la_pagina_ofrece_seguir_cada_expediente_que_nombra_el_edicto(montar, monkeypatch):
    """B216: un botón por número, y con varios la persona elige; la dirección
    lleva la posición, no la IUE."""
    cliente, _, consultas = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA])
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert textos.EDICTOS_SEGUIR_VARIOS.format(n=2) in html
    for i, iue in enumerate((IUE_EDICTO, IUE_OTRA)):
        assert textos.EDICTO_BOTON_SEGUIR in html
        assert f"/e/tok/seguir/5/{NUMERO_EDICTO}/{i}" in html
    assert "/seguir/5/10/999-" not in html, "la IUE no va en la dirección"
    assert consultas == [], "abrir la página no le pide nada al PJ por esto"


def test_el_bloque_del_expediente_lo_enlaza_al_poder_judicial(montar, monkeypatch):
    """B256 (22/09/2026, pedido del responsable): un bloque, el número UNA vez y
    un enlace directo al expediente en el sistema del Poder Judicial —que es la
    salida que queda cuando no se puede seguir acá por el tope—.

    Esa consulta acepta GET, verificado con la IUE inventada el 22/09/2026: con
    los tres campos en la dirección contesta, y sin ellos da el formulario."""
    sede, numero, anio = IUE_EDICTO.replace("/", "-").split("-")
    esperado = (f"{textos.PJ_BUSCADOR}?sede={sede}&amp;numero={numero}"
                f"&amp;anio={anio}&amp;bAceptar=Ver+Datos")
    for seguidas in ([], [f"99{i}-99999/2099" for i in range(politicas.TOPE_EXPEDIENTES)]):
        cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=seguidas)
        html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
        assert esperado in html, "sin enlace al expediente no queda salida"
        assert html_escape(textos.EDICTOS_VER_FUENTES_PJ) in html
        # B424: con UN solo expediente, una frase con las dos fuentes: «Edictos»
        # (la consulta, sin enlace directo) con la IUE, y el Poder Judicial.
        assert html_escape(textos.EDICTOS_VER_FUENTES_IUE.format(iue=IUE_EDICTO)) in html
        assert estados_url_edictos() in html
        plano = " ".join(html.split())
        assert "<strong>%s</strong>" % IUE_EDICTO not in plano, "sin el renglón aparte"

    # Y CON VARIOS, CADA UNO EN SU RENGLÓN, CON SU NÚMERO Y SU ENLACE: ahí la
    # frase del título no puede nombrarlos a todos. Los dos casos van en el
    # mismo test porque son la misma regla escrita en dos ramas, y con una sola
    # rama ejercida la otra podía dejar de enlazar sin que nada se pusiera rojo.
    sede_otra, numero_otra, anio_otra = IUE_OTRA.replace("/", "-").split("-")
    esperado_otra = (f"{textos.PJ_BUSCADOR}?sede={sede_otra}&amp;numero={numero_otra}"
                     f"&amp;anio={anio_otra}&amp;bAceptar=Ver+Datos")
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA])
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    plano = " ".join(html.split())
    for iue, url in ((IUE_EDICTO, esperado), (IUE_OTRA, esperado_otra)):
        assert url in html, "sin enlace al expediente no queda salida"
        assert "<strong>%s</strong>" % iue in plano, "con varios, cada uno en su renglón"


def test_en_el_tope_se_dice_y_no_salen_los_botones(montar, monkeypatch):
    seguidas = [f"99{i}-99999/2099" for i in range(politicas.TOPE_EXPEDIENTES)]
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=seguidas)
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    assert " ".join(textos.EDICTOS_SEGUIR_TOPE.split()) in html
    assert "/e/tok/seguir/" not in html


def test_el_que_ya_sigue_no_tiene_boton_NI_FRASE_Y_SI_ENLACE(montar, monkeypatch):
    """B186 (3), 03/10/2026, decisión del responsable: la frase se va y el
    enlace queda. Las tres direcciones, porque sacar la frase sin dejar el
    enlace deja el renglón vacío y sin salida."""
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA], seguidas=[IUE_EDICTO])
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert textos.EDICTOS_SEGUIR_YA.format(iue=IUE_EDICTO) not in html
    sede, numero, anio = IUE_EDICTO.replace("/", "-").split("-")
    assert (f"{textos.PJ_BUSCADOR}?sede={sede}&amp;numero={numero}"
            f"&amp;anio={anio}&amp;bAceptar=Ver+Datos") in html, (
        "sin enlace al expediente no queda salida")
    assert f"/e/tok/seguir/5/{NUMERO_EDICTO}/0" not in html
    assert f"/e/tok/seguir/5/{NUMERO_EDICTO}/1" in html


# --- B367: el botón al expediente, al final de la página del edicto ----------

def _plano(cliente):
    return " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())


def test_b367_el_que_ya_sigue_ve_los_movimientos_y_no_el_de_seguir(montar, monkeypatch):
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=[IUE_EDICTO])
    html = _plano(cliente)
    assert html_escape(textos.EDICTO_BOTON_VER_MOVIMIENTOS) in html
    assert 'href="/v/vista100"' in html, "va a la página del expediente, no a la del edicto"
    assert html_escape(textos.EDICTO_BOTON_SEGUIR) not in html
    assert "/e/tok/seguir/" not in html
    # Y el enlace al Poder Judicial queda DEBAJO del botón, como segunda opción.
    assert html.index(textos.EDICTO_BOTON_VER_MOVIMIENTOS) < html.index(textos.PJ_BUSCADOR)


def test_b367_el_que_no_lo_sigue_ve_seguir_y_no_los_movimientos(montar, monkeypatch):
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO])
    html = _plano(cliente)
    assert html_escape(textos.EDICTO_BOTON_SEGUIR) in html
    assert f"/e/tok/seguir/5/{NUMERO_EDICTO}/0" in html
    assert html_escape(textos.EDICTO_BOTON_VER_MOVIMIENTOS) not in html
    assert "/v/" not in html
    assert repo.tokens_pedidos == [], "sin expediente seguido no se crea ninguna credencial"
    assert html.index(textos.EDICTO_BOTON_SEGUIR) < html.index(textos.PJ_BUSCADOR)


def test_b367_sin_capacidad_de_seguir_no_hay_ningun_boton(montar, monkeypatch):
    for seguidas in ([], [IUE_EDICTO]):
        cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=seguidas)
        repo.puede = False
        html = _plano(cliente)
        assert html_escape(textos.EDICTO_BOTON_SEGUIR) not in html
        assert html_escape(textos.EDICTO_BOTON_VER_MOVIMIENTOS) not in html
        assert "/e/tok/seguir/" not in html and "/v/" not in html
        assert repo.tokens_pedidos == []
        assert textos.PJ_BUSCADOR in html, "el enlace al Poder Judicial sigue"


def test_b367_con_varios_cada_expediente_lleva_su_boton(montar, monkeypatch):
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA], seguidas=[IUE_OTRA])
    html = _plano(cliente)
    assert html.count(html_escape(textos.EDICTO_BOTON_SEGUIR)) == 1
    assert html.count(html_escape(textos.EDICTO_BOTON_VER_MOVIMIENTOS)) == 1
    assert f"/e/tok/seguir/5/{NUMERO_EDICTO}/0" in html
    assert f"/e/tok/seguir/5/{NUMERO_EDICTO}/1" not in html


def test_b419_la_constancia_del_alta_es_lo_que_la_pagina_muestra(montar, monkeypatch):
    """B419: lo guardado en `optin_texto` es el rótulo MÁS la línea que la
    página muestra junto al botón; si el texto de la pantalla cambia, la
    constancia cambia con él. No lleva la IUE (R1)."""
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO])
    html = _plano(cliente)
    cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/0")
    guardado = next(e for e in repo.escrito if e[0] == "alta")[3]
    rotulo, linea = guardado.split(". ", 1)
    assert html_escape(rotulo) in html and html_escape(linea) in html
    assert IUE_EDICTO not in guardado


def test_el_boton_consulta_al_pj_y_da_de_alta_sin_decir_que_vino_de_un_edicto(montar, monkeypatch):
    """La consulta queda DETRÁS de la pregunta; el alta guarda el texto del
    botón, que no nombra el edicto (B216 (d))."""
    cliente, repo, consultas = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA])
    r = cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/1")
    assert r.status_code == 200
    assert textos.EDICTOS_SEGUIR_LISTO.split("{")[0] in r.get_data(as_text=True)
    assert consultas == [IUE_OTRA]
    alta = next(e for e in repo.escrito if e[0] == "alta")
    assert alta[2] == IUE_OTRA and "edicto" not in alta[3].lower()
    assert alta[3] == textos.EDICTO_SEGUIR_CONSTANCIA
    assert alta[4], "lo consultado se guarda: sella el historial (B29)"


def test_b591_seguir_desde_un_edicto_pasa_lo_consultado(montar, monkeypatch):
    """B591: el alta recibe las filas enteras que consultó, no solo la marca de que consultó."""
    filas = [("fecha-1", "Decreto", "11/2026"), ("fecha-2", "Decreto", "88/2026")]
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA])
    visto = []
    monkeypatch.setattr(repo, "alta", lambda conn, usuario_id, iue, iue_original, sede, optin_texto,
                        ultimo_mov_at=None, movimientos=None: visto.append(movimientos) or {"id": 1}, raising=False)
    monkeypatch.setattr(mod_app.alta, "_datos_del_expediente", lambda s, iue: {
        "estado": reglas.ESTADO_OK, "iue": iue, "sede": "Juzgado Inventado",
        "ultimo_mov_at": None, "movimientos": filas, "pedidos": 1})
    assert cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/1").status_code == 200
    assert visto == [filas]


@pytest.mark.parametrize("estado, texto", [
    ("EL EXPEDIENTE MANTIENE RESERVA", "EDICTOS_SEGUIR_RESERVA"),
    ("NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA", "EDICTOS_SEGUIR_NO_ENCONTRADO")])
def test_con_reserva_o_sin_el_expediente_se_dice_y_no_se_sigue(montar, monkeypatch, estado, texto):
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], estado=estado)
    html = " ".join(cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/0").get_data(as_text=True).split())
    assert " ".join(getattr(textos, texto).format(iue=IUE_EDICTO).split()) in html
    assert not any(e[0] == "alta" for e in repo.escrito)


def test_si_el_pj_no_contesta_se_sigue_igual_sin_los_datos(montar, monkeypatch):
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], rompe=True)
    assert cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/0").status_code == 200
    alta = next(e for e in repo.escrito if e[0] == "alta")
    assert alta[4] is False, "sin datos no se sella nada"


def test_una_posicion_que_no_existe_o_una_publicacion_ajena_no_sigue_nada(montar, monkeypatch):
    cliente, repo, consultas = _con_iues(montar, monkeypatch, [IUE_EDICTO])
    assert cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/1").status_code == 404
    assert cliente.post(f"/e/tok/seguir/77/{NUMERO_EDICTO}/0").status_code == 404
    assert cliente.get(f"/e/tok/seguir/5/{NUMERO_EDICTO}/0").status_code == 405
    assert consultas == [] and not any(e[0] == "alta" for e in repo.escrito)


def test_en_el_tope_el_boton_no_da_de_alta(montar, monkeypatch):
    seguidas = [f"99{i}-99999/2099" for i in range(politicas.TOPE_EXPEDIENTES)]
    cliente, repo, consultas = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=seguidas)
    assert cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/0").status_code == 409
    assert consultas == [] and not any(e[0] == "alta" for e in repo.escrito)


def test_la_ficha_nombra_el_juzgado_de_la_tabla_y_el_mapa_va_al_costado(montar, monkeypatch):
    """B231: el nombre completo sale de la tabla de sedes, igual que en
    /ultimos. Y el mapa, desde el 22/09/2026, va como «(mapa)» chico al costado
    de la ciudad (pedido del responsable): en su renglón la ficha se leía
    desordenada. El caso es el mismo y la expectativa es la nueva (14.3)."""
    import juzgados
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: {
        "nombre": "Jdo.Paz Dptal. Cap. 97 T", "direccion": "Calle Inventada 123",
        "localidad": "Villa Inventada", "telefono": None, "mail": None,
        "tipo_juzgado": None})
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    # EL NOMBRE YA NO VA EN `<strong>` (06/10/2026, B310 tercera vuelta): subió
    # a la ficha y lleva el peso por CSS, porque nada de la historia puede pesar
    # más que el alias. Lo que el test defiende es QUE EL NOMBRE SALGA DE LA
    # TABLA, no cómo se marca.
    assert "Juzgado de Paz Departamental de la Capital de 97º Turno" in html
    assert re.search(r'<span class="con-mapa">Inventada <a class="mapa-chico" href="https://www\.google\.com/maps', html), "«(mapa)» no queda solo"
    assert f'aria-label="{textos.JUZGADO_MAPA}">{textos.JUZGADO_MAPA_PAGINA}</a>' in html


def test_aca_quedo_va_solo_para_el_lector(montar):
    """22/09/2026, pedido del responsable: «acá quedó» sale de las cajas. Queda
    para el lector de pantalla, que no ve el borde."""
    cliente, _ = montar(fila(nivel="MAS"), [mov("Mesa De Giro", fecha=date(2026, 9, 8)),
                                            mov("Oficina Actuaria", fecha=date(2026, 9, 8))])
    html = cliente.get("/v/tok").get_data(as_text=True)
    # B975: entre paréntesis, después de la última oficina de la línea del recorrido.
    [linea] = recorridos(html)
    assert linea.strip().endswith(f'<span class="solo-lector"> ({textos.RECORRIDO_ULTIMA})</span>')
    assert "paso__marca" not in html


def test_cuando_mandamos_al_poder_judicial_decimos_que_numero_escribir(montar, monkeypatch):
    """B251 (22/09/2026): esa consulta es un formulario de GeneXus y no se puede
    precargar por la dirección —probado con la IUE inventada, el campo vuelve
    vacío—, así que el número va pegado al enlace y no más arriba. Con varias
    IUE no se dice ninguna: elegir una sería elegir por la persona."""
    import edictos
    for iue, dice in ((IUE_EDICTO, True), (None, False)):
        ficha = mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, False, iue,
                                    "Lo que dice el edicto inventado.", 0 if iue is None else 1,
                                    zona=edictos.MENCIONADO)
        cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=ficha,
                                    consulta=_consulta(mod_consulta.SIN_RESULTADO))
        html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
        esperado = textos.EDICTOS_PAGINA_ESCRIBIR_IUE.replace("{iue}", iue or "")
        assert (html_escape(esperado) in html) is dice


def test_la_pagina_del_edicto_consulta_de_a_tandas(montar, monkeypatch):
    """B252 (22/09/2026): un resultado con varios edictos tarda más que el plazo
    de un pedido —115 s contra 60, medido en el banco—, así que cada pedido
    consulta lo que entra en el presupuesto y dice desde cuál sigue. La apertura
    se gasta UNA vez, en el primero (R8, extensión)."""
    import resultado_edictos as mod_r
    llamadas = []
    real = mod_r.armar

    def espiar(conn, aviso_id, grupos, session, ahora, **kw):
        llamadas.append((len(grupos), kw.get("gastar"), kw.get("presupuesto")))
        return real(conn, aviso_id, grupos, session, ahora,
                    **{k: v for k, v in kw.items() if k != "presupuesto"})

    monkeypatch.setattr(mod_app.resultado_edictos, "armar", espiar)
    cliente, _, _ = _con_edicto(montar, monkeypatch)
    r = cliente.get("/e/tok/pj")
    assert r.status_code == 200 and r.get_json()["siguiente"] is None
    assert llamadas[0][1] is True, "el primero gasta la apertura"
    assert llamadas[0][2] == politicas.SEGUNDOS_PRESUPUESTO_PJ

    cliente.get("/e/tok/pj?desde=1")
    assert llamadas[1][1] is False, "el que continúa no gasta otra apertura"


def test_el_pedido_por_edicto_lee_solo_su_publicacion_y_no_las_del_aviso(montar, monkeypatch):
    """B383, parte 2 (17/10/2026): `/pj` releía las 158 publicaciones del aviso
    en cada pregunta (~38 s medidos). Con `edicto` y `pub` lee la de ese edicto
    y nada más; una `pub` que no es del aviso no se lee, y se cae al camino de
    siempre; `sigue` no gasta la apertura."""
    leidas, gastos = [], []
    cliente, _, _ = _con_edicto(
        montar, monkeypatch,
        fila_token=_token_edicto(publicaciones=[5, 6, 7],
                                 fechas=[FECHA_EDICTO, FECHA_EDICTO - timedelta(days=1),
                                         FECHA_EDICTO - timedelta(days=2)]))
    monkeypatch.setattr(mod_resultado, "publicacion",
                        lambda c, numero, f, cl, **k: (leidas.append(numero) or b"%PDF", mod_resultado.ARCHIVO))
    real = mod_app.topes.gastar_pregunta_edicto
    monkeypatch.setattr(mod_app.topes, "gastar_pregunta_edicto",
                        lambda *a, **k: (gastos.append(True), real(*a, **k))[1])
    # `pub` dice dónde está pero la ficha doble sale con cualquier publicación.
    r = _pj_resuelto(cliente, "/e/tok/pj?que=%s&edicto=%d&pub=5" % (JUZGADO, NUMERO_EDICTO))
    assert r.status_code == 200 and [g["edicto"] for g in r.get_json()["grupos"]] == [NUMERO_EDICTO]
    assert set(leidas) == {5}, "leyó solo la publicación pedida"
    assert gastos == [True]
    # Ya está precalculado: la continuación (`sigue`) lo dibuja sin gastar otra.
    _pj_resuelto(cliente, "/e/tok/pj?que=%s&edicto=%d&pub=5&sigue=1" % (JUZGADO, NUMERO_EDICTO))
    assert gastos == [True] and set(leidas) == {5}
    # Una publicación ajena al aviso, o que no trae el edicto, no se lee ni
    # relee las del aviso (B383-b): contesta vacío.
    leidas.clear()
    r = cliente.get("/e/tok/pj?que=%s&edicto=%d&pub=999" % (JUZGADO, NUMERO_EDICTO))
    assert r.status_code == 200 and r.get_json()["grupos"] == [] and leidas == []
    r = cliente.get("/e/tok/pj?que=%s&edicto=%d&pub=5" % (JUZGADO, NUMERO_EDICTO + 1))
    assert r.status_code == 200 and r.get_json()["grupos"] == []
    assert set(leidas) <= {5}, "no leyó las otras publicaciones del aviso"


def test_las_continuaciones_de_una_pregunta_no_cortan_la_pantalla_de_30_edictos(montar, monkeypatch):
    """B383-b: un pedido por edicto no puede agotar el tope de aperturas del
    token. Treinta edictos y dos preguntas son 60 pedidos; solo el primero de
    cada pregunta cuenta como apertura."""
    cliente, _, _ = _con_edicto(montar, monkeypatch, fila_token=_token_edicto(publicaciones=[5], fechas=[FECHA_EDICTO]))
    monkeypatch.setattr(mod_resultado, "publicacion",
                        lambda c, numero, f, cl, **k: (b"%PDF", mod_resultado.ARCHIVO))
    url = "/e/tok/pj?que=%s&edicto=%d&pub=5" % (JUZGADO, NUMERO_EDICTO)
    codigos = [cliente.get(url + ("&sigue=1" if i else "")).status_code for i in range(60)]
    assert 429 not in codigos, "la pantalla se corta a la mitad"
    # El tope de siempre sigue valiendo para quien no declara una continuación.
    sin = [cliente.get(url).status_code for _ in range(mod_app.APERTURAS_POR_TOKEN + 1)]
    assert sin[-1] == 429


def test_abrir_todas_dibuja_las_respuestas_para_que_el_buscador_las_encuentre(montar):
    """B249: plegadas, el buscador del navegador no encuentra el texto en varios
    navegadores. Abiertas, la página es la de siempre y las encuentra en
    cualquiera: no depende del navegador sino de que el texto esté dibujado.
    Es un enlace, así que sigue sin haber JavaScript."""
    cliente, _ = montar(fila())
    plegada = cliente.get("/faqs").get_data(as_text=True)
    assert html_escape(textos.FAQ_ABRIR_TODAS) in plegada
    assert not re.search(r'<details class="faq"[^>]*\sopen', plegada)

    abierta = cliente.get("/faqs?todas=1").get_data(as_text=True)
    assert len(re.findall(r'<details class="faq"[^>]*\sopen', abierta)) == len(textos.FAQ)
    assert html_escape(textos.FAQ_PLEGAR_TODAS) in abierta
    assert re.findall(r'<script src="([^"?]+)\?v=[0-9a-f]{10}"', abierta) == ["/static/menu.js"]   # B626: solo el de la barra
    # Con token, el enlace vuelve a la página con token.
    con_token = cliente.get("/v/tok/faqs").get_data(as_text=True)
    assert 'href="/v/tok/faqs?todas=1"' in con_token


def test_en_la_pagina_de_un_decreto_el_boton_lleva_a_ese_decreto(montar):
    """B253 (22/09/2026): acá la persona está mirando UN decreto, así que el
    botón lleva a ese decreto en el sistema del Poder Judicial y no a la
    búsqueda del expediente. La IUE va en el formato interno del sistema: año
    con cuatro, número con relleno a seis y sede con relleno a cuatro."""
    cliente, _ = montar(fila(iue="999-99999/2099"), decretos=DECRETOS)
    html = cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)
    assert "VerDecreto.php?DecId=3031/2026&amp;iue=20990999990999" in html
    assert html_escape(textos.PREGUNTA_VER_RESOLUCION_EN_PJ) in html
    assert textos.PJ_BUSCADOR not in html, "no es la búsqueda del expediente"


def test_toda_funcion_que_las_rutas_le_piden_al_repositorio_existe():
    """B266 (24/09/2026), y lo destapó un bug de producción.

    `/e/<token>/apagar` llamaba a `repo.resolver_edicto`, que **no existía en
    `web/repositorio.py`**: las dos rutas daban AttributeError, o sea un 500 en
    la única salida que tiene quien recibe los avisos de edictos por correo,
    desde que esa ruta existe (B9, 16/09/2026).

    POR QUÉ NO LO VIO NADIE: su test usa un repositorio falso que sí la trae, así
    que el doble no mentía sobre una firma —mentía sobre la EXISTENCIA—, y
    `test_dobles_fieles.py` compara las firmas de los métodos que los dos tienen.
    Es la familia de 14.3, el doble infiel que funciona: nada falla hasta que
    alguien recorre esa ruta de verdad.

    LO QUE ESTE TEST MIRA es el fuente y no el runtime, a propósito: recorrer las
    rutas con un cliente pediría una base y un caso por ruta, y lo que hay que
    verificar es más simple —que cada nombre que el módulo le pide a un
    repositorio exista en el módulo real—.

    LO QUE NO CUBRE, y va escrito: que la firma coincida (eso es
    `test_dobles_fieles.py`), y que un nombre llamado a través de una variable
    intermedia se vea. Acá se buscan las llamadas escritas como `repo.x(`.
    """
    import re
    from bot import repositorio as bot_repositorio
    from sender import repositorio as sender_repositorio
    from web import repositorio as web_repositorio

    fuente = (Path(__file__).resolve().parent.parent / "web" / "app.py").read_text()
    reales = {"repo": web_repositorio, "bot_repo": bot_repositorio,
              "sender_repo": sender_repositorio}
    faltan = []
    for alias, modulo in reales.items():
        for nombre in set(re.findall(rf"\b{alias}\.(\w+)\(", fuente)):
            if not hasattr(modulo, nombre):
                faltan.append(f"{alias}.{nombre} -> {modulo.__name__}")
    assert not faltan, f"las rutas llaman a funciones que no existen: {faltan}"

# --- EL EDICTO ENCONTRADO POR IUE (ETAPA 3 DE B269) ---------------------------

def test_por_IUE_la_pagina_no_lleva_la_salvedad_del_homonimo(montar, monkeypatch):
    """La IUE la declaró la propia persona al dar de alta el expediente, es
    única y no tiene homónimos: «puede ser de otra persona que se llama igual»
    sería una duda inventada sobre un dato que no la admite (14.5)."""
    cliente, _ = _montar_edicto(montar, monkeypatch,
                                _token_edicto(suscripcion_id=1, iue=IUE_EDICTO,
                                              motivo="nuevo"))
    html = " ".join(cliente.get("/e/tok?completo=1").get_data(as_text=True).split())
    assert "otra persona que se llama igual" not in html
    assert "un expediente que seguís" in html
    assert "La publicación de un edicto puede valer" in html, (
        "lo que vale por los dos caminos no se pierde: una publicación puede"
        " notificar aunque no se haya enterado")


def test_por_IUE_la_pagina_busca_el_numero_y_no_el_nombre(montar, monkeypatch):
    """ACÁ MUERE LA SUPOSICIÓN DE QUE TODO AVISO VIENE DE UN NOMBRE: con una
    suscripción, lo que se busca adentro de la publicación es la IUE, y el
    seguimiento por nombre no se mira ni una vez."""
    cliente, repo = _montar_edicto(montar, monkeypatch,
                                   _token_edicto(suscripcion_id=1, iue=IUE_EDICTO))
    buscadores = []
    monkeypatch.setattr(mod_resultado, "publicacion",
                        lambda *a, **k: (b"%PDF", mod_resultado.ARCHIVO))
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda datos, fecha, numero, buscador, **k: (
                            buscadores.append(buscador) or ([_ficha()], 1)))
    monkeypatch.setattr(repo, "nombre_vigilado",
                        lambda conn, usuario_id, seg_id: pytest.fail(
                            "por IUE no se mira el seguimiento por nombre"),
                        raising=False)
    cliente.get("/e/tok?completo=1")
    assert [type(b).__name__ for b in buscadores] == ["PorIue"]
    assert buscadores[0].clave == edictos.clave_iue(IUE_EDICTO)


def test_la_pagina_busca_el_nombre_de_ese_aviso_y_no_el_de_la_cuenta(montar, monkeypatch):
    """ETAPA 5 DE B269 (07/10/2026). Con dos nombres buscados, «el nombre
    declarado de la cuenta» no existe, y buscar el otro no encuentra nada: la
    página sale vacía sin error y se lee igual que «no hay ningún edicto tuyo»
    (14.1). El aviso trae de qué fila es, y esa es la que se busca."""
    cliente, repo = _montar_edicto(montar, monkeypatch, _token_edicto(seguimiento_id=12))
    pedidos, buscadores = [], []
    monkeypatch.setattr(repo, "nombre_vigilado",
                        lambda conn, usuario_id, seg_id: (
                            pedidos.append((usuario_id, seg_id)) or
                            {"id": seg_id, "apellidos": "Segundo Inventado",
                             "nombres": "Beto"}),
                        raising=False)
    monkeypatch.setattr(repo, "seguimiento_edictos",
                        lambda conn, usuario_id: pytest.fail(
                            "con varios nombres «el de la cuenta» no existe"),
                        raising=False)
    monkeypatch.setattr(mod_resultado, "publicacion",
                        lambda *a, **k: (b"%PDF", mod_resultado.ARCHIVO))
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda datos, fecha, numero, buscador, **k: (
                            buscadores.append(buscador) or ([_ficha()], 1)))
    cliente.get("/e/tok?completo=1")
    assert pedidos == [(5, 12)], "pide la fila del aviso, de ESA cuenta"
    assert [type(b).__name__ for b in buscadores] == ["PorNombre"]


def test_un_aviso_por_nombre_sin_nombre_vigilado_no_busca_nada(montar, monkeypatch):
    """Un aviso anterior a la migración 027 que no se pudo rellenar, o de un
    nombre que ya se borró: no se inventa uno (14.6). Buscar «el único que haya»
    daría el nombre equivocado si la cuenta ya tiene otro."""
    cliente, repo = _montar_edicto(montar, monkeypatch, _token_edicto(seguimiento_id=None))
    monkeypatch.setattr(repo, "nombre_vigilado",
                        lambda *a: pytest.fail("sin fila no se pide ningún nombre"),
                        raising=False)
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: pytest.fail("sin nombre no se busca nada"))
    assert cliente.get("/e/tok?completo=1").status_code == 200


def test_sin_la_iue_del_expediente_no_se_muestra_nada(montar, monkeypatch):
    """La cascada se lleva el aviso con la suscripción, así que no debería
    pasar; si pasa, la página no busca «lo que sea» en una publicación con los
    nombres de miles de terceros."""
    cliente, _ = _montar_edicto(montar, monkeypatch,
                                _token_edicto(suscripcion_id=1, iue=None))
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: pytest.fail("sin IUE no se busca nada"))
    assert cliente.get("/e/tok?completo=1").status_code == 200


def test_con_la_linea_guardada_la_pagina_no_lee_la_publicacion(montar, monkeypatch):
    """B307: con la línea y su huella, la ficha sale del precomputado y la
    publicación no se lee ni del archivo ni en vivo.

    SE EJERCE EL EFECTO (14.3): `publicacion` revienta si alguien la llama. Un
    test que mirara qué devuelve la página pasaría igual por los dos caminos.
    """
    fila = _token_edicto(lineas=[7], huellas=["abc123"])
    cliente, repo, _ = _con_edicto(montar, monkeypatch, fila_token=fila)

    def no_se_llama(*a, **k):
        raise AssertionError("se leyó la publicación teniendo la línea guardada")

    monkeypatch.setattr(mod_resultado, "publicacion", no_se_llama)
    monkeypatch.setattr(mod_resultado, "fichas_por_linea",
                        lambda carpeta, fecha, numero, buscador, lineas: ([_ficha()], 1))
    assert cliente.get("/e/tok?completo=1").status_code == 200


def test_sin_lineas_pero_con_precomputado_la_pagina_no_abre_el_pdf(montar, monkeypatch):
    """B408: un aviso sin líneas guardadas (un rastreo) lee el `.pre` entero y NO
    extrae el PDF, que era casi todo lo que tardaba la apertura.

    SE EJERCE EL EFECTO (14.3): `publicacion` y `fichas` —el camino del PDF—
    revientan si alguien los llama.
    """
    cliente, repo, _ = _con_edicto(montar, monkeypatch, fila_token=_token_edicto())

    def no_se_llama(*a, **k):
        raise AssertionError("se abrió el PDF teniendo el precomputado")

    monkeypatch.setattr(mod_resultado, "publicacion", no_se_llama)
    monkeypatch.setattr(mod_resultado, "fichas", no_se_llama)
    monkeypatch.setattr(mod_resultado, "fichas_por_precomputado",
                        lambda carpeta, fecha, numero, buscador: ([_ficha()], 1))
    r = cliente.get("/e/tok?completo=1")
    assert r.status_code == 200 and "Lo que dice el edicto inventado." in " ".join(
        r.get_data(as_text=True).split())


def test_sin_precomputado_la_pagina_sigue_por_el_pdf_de_siempre(montar, monkeypatch):
    """B408: el `.pre` que no está o no se lee NO deja la página vacía: cae al
    camino de hoy. Sin esto, el camino nuevo sería el único y un archivo roto
    diría «no encontramos»."""
    cliente, repo, _ = _con_edicto(montar, monkeypatch, fila_token=_token_edicto())
    monkeypatch.setattr(mod_resultado, "fichas_por_precomputado", lambda *a, **k: None)
    leidas = []
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: leidas.append(1) or ([_ficha()], 1))
    assert cliente.get("/e/tok?completo=1").status_code == 200
    assert leidas, "sin `.pre` se leyó el PDF"


def test_una_linea_vieja_cae_a_la_pagina_y_SE_CUENTA(montar, monkeypatch):
    """Nada falla —la persona ve lo mismo y más lento— así que si no se cuenta,
    el archivo regenerado deja todas las líneas viejas y no lo ve nadie (14.1).
    """
    fila = _token_edicto(lineas=[7], huellas=["abc123"])
    cliente, repo, _ = _con_edicto(montar, monkeypatch, fila_token=fila)
    monkeypatch.setattr(mod_resultado, "fichas_por_linea", lambda *a, **k: None)
    monkeypatch.setattr(mod_resultado, "fichas_por_precomputado", lambda *a, **k: None)
    monkeypatch.setattr(mod_app.archivo_edictos, "ruta_precomputado",
                        lambda carpeta, fecha: _CualquierRuta())
    contadas = []
    monkeypatch.setattr(mod_app.metricas, "contar",
                        lambda conn, dia, clave, n=1: contadas.append(clave))
    assert cliente.get("/e/tok?completo=1").status_code == 200
    assert mod_app.metricas.EDICTOS_LINEA_VIEJA in contadas


class _CualquierRuta:
    """Un `.pre` que existe: lo que distingue la línea vieja de la publicación
    rotada es justamente si el precomputado está."""

    def exists(self):
        return True


def test_un_edicto_del_expediente_es_un_dia_MAS_en_la_pagina_con_su_enlace(montar):
    """B313 (5), decisión del responsable: en la página del aviso y en la de «lo
    último» un edicto del expediente es un día más, con su marca y su enlace.

    SE EJERCE EL EFECTO, no la forma: que el día salga ENTRE los movimientos y
    ordenado por fecha, y que el enlace lleve al token que el sender ya mandó.
    Un test que solo mirara que el texto aparece no distinguiría una sección
    aparte al final, que es lo que esta decisión descarta.
    """
    cliente, _ = montar(
        f=fila(),
        movimientos=[{"fecha": date(2026, 9, 8), "tipo": "Decreto",
                      "decreto": "1/2026"},
                     {"fecha": date(2026, 10, 2), "tipo": "Decreto",
                      "decreto": "2/2026"}],
        edictos=[{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": "tok-edicto"}])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "10 publicaciones" in html
    assert "/e/tok-edicto" in html and textos.DIA_EDICTO_VER in html
    # UN DÍA MÁS Y NO UNA SECCIÓN: entre el 02/10 y el 08/09, por fecha.
    assert (html.index("del 02/10/2026</h2>") < html.index("<h2>Edicto del 30/09/2026")
            < html.index("del 08/09/2026</h2>")), "el edicto no quedó en su fecha"


def test_ningun_enlace_de_la_pagina_lleva_flecha(montar, monkeypatch):
    """B326 (07/10/2026, decisión del responsable): «Ver el edicto» sale
    subrayado y nada más, **en todos los enlaces o en ninguno**. Había tres con
    `→` pegado: la banda del hallazgo de la carátula, la tarjeta del día de
    edicto y los hechos de «Qué pasó después». **La banda perdió su enlace el
    mismo día** (corrección del responsable: apuntaba a un solo edicto y con dos
    mentía), así que hoy son dos; el test sigue recorriendo TODOS.

    SE EJERCE EL RENDER, no la plantilla: se arma la página con un edicto de HOY
    —que es lo único que enciende la banda, y **la banda no tenía ningún test
    que la renderizara**— y se mira el texto de TODOS los enlaces. Eso agarra
    también un enlace nuevo con flecha que nadie haya pensado en listar.

    LO QUE NO ES UN ENLACE QUEDA, y se dice por qué: las flechas entre las
    oficinas del recorrido son un separador de una secuencia ordenada
    (`aria-hidden`), no un enlace, y el triángulo de los desplegables es su
    marcador.
    """
    import re
    hoy = datetime.now(politicas.TZ).date()
    cliente, _ = montar(
        f=fila(),
        movimientos=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                      "decreto": None}],
        edictos=[{"fecha": hoy, "hallado": hoy, "hasta": hoy, "publicaciones": 10,
                  "token": "tok-hoy", "huella": "abc"},
                 {"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": "tok-edicto"}])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert 'class="hallazgo"' in html, "con un edicto hallado hoy tiene que salir la banda"
    # SOLO EL <body>: la hoja de estilo va inline y un comentario suyo con un
    # `<a>` entre comillas inversas hacía que `findall` abriera ahí y se tragara
    # hasta el primer `</a>` real, devolviendo basura en vez del enlace de la marca
    # (lo midió la revisión de B326). El recorrido no puede depender de lo que
    # alguien escriba en un comentario CSS.
    cuerpo = html[html.index("<body"):]
    anclas = re.findall(r"<a\b[^>]*>(.*?)</a>", cuerpo, flags=re.S)
    assert len(anclas) >= 4, "el recorrido no leyó los enlaces de la página"
    con_flecha = [" ".join(a.split()) for a in anclas
                  if re.match(r"\s*[→←↑↓↗↘↖↙›»▸▶➜]", a)]
    assert not con_flecha, "enlaces con flecha: %s" % con_flecha
    # Y el enlace del edicto sigue existiendo, solo que sin adorno.
    verlos = [" ".join(a.split()) for a in anclas if textos.DIA_EDICTO_VER in a]
    assert verlos and all(a == textos.DIA_EDICTO_VER for a in verlos), verlos

    # EL TERCER ENLACE, el de «Qué pasó después» (`h.etiqueta`), SOLO SALE CON
    # EL EDICTO FUERA DE LA LISTA —un edicto que ya tiene su día arriba no se
    # repite abajo—. Se arma achicando la paginación a un día: la primera
    # versión de este test no lo cubría, y volver a poner la flecha en ese enlace
    # lo dejaba en verde. Lo agarró correr la mutación enlace por enlace (14.3).
    monkeypatch.setattr(politicas, "DIAS_POR_PAGINA", 1)
    cliente, _ = montar(
        f=fila(),
        movimientos=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                      "decreto": None}],
        edictos=[{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": "tok-edicto", "huella": "abc"},
                 {"fecha": date(2026, 10, 1), "hasta": date(2026, 10, 14),
                  "publicaciones": 10, "token": "tok-2", "huella": "def"}])
    html = cliente.get("/v/tok").get_data(as_text=True)
    hechos = re.search(r'<ul class="hechos">.*?</ul>', html, flags=re.S)
    assert hechos and "/e/tok-edicto" in hechos.group(0), (
        "el edicto no salió en «Qué pasó después»: el caso no se armó")
    enlaces = re.findall(r"<a\b[^>]*>(.*?)</a>", hechos.group(0), flags=re.S)
    assert enlaces and all(" ".join(a.split()) == textos.DIA_EDICTO_VER
                           for a in enlaces), enlaces


def test_los_chips_de_la_tarjeta_de_estado_llevan_el_nombre_crudo_y_su_explicacion(montar):
    """B323 (07/10/2026). **ENCONTRADO AL DEROGAR B294 Y YA ESTABA EN PRODUCCIÓN**:
    cuando el último día tuvo varias oficinas, la tarjeta de estado armaba sus
    chips con los nombres decorados («la Oficina Actuaria», «la oficina
    Notificaciones»), `explicar_oficina` no los reconocía, y al tocarlos decía
    «Todavía no tenemos la explicación de esta oficina» **sobre oficinas que SÍ la
    tienen** (14.5: una afirmación falsa). Medido sobre el commit desplegado.

    No fallaba nada y no lo vio nadie: el chip se renderizaba, y el texto de que
    falta la explicación se lee como un dato más (14.1).

    **ESTE TEST EJERCE UNA SOLA FORMA** (B330 (d): su docstring decía que ejercía
    las dos): la de varias oficinas («El … pasó…»), que armaba los chips desde
    `paso_por`. La de una oficina sola («Desde el…») la ejerce el test de al lado.
    """
    import re
    d = date(2026, 9, 8)
    # EL ÚLTIMO DÍA TERMINA EN UN DECRETO: ahí no hay una oficina que sea «la
    # última», y la tarjeta cuenta el recorrido («El … pasó…»), que es la rama que
    # arma los chips desde `paso_por`. Con dos oficinas SIN decreto al final sale
    # «Desde el…» con la oficina sola, y esa nunca tuvo el defecto.
    movs = [mov("Notificaciones", fecha=d), mov("Oficina Actuaria", fecha=d),
            mov("Decreto", "5/2026", d)]
    cliente, _ = montar(fila(nivel="MAS"), movs, ultimos=movs)
    html = cliente.get("/v/tok/actual").get_data(as_text=True)
    # B975: la tarjeta pasó a ser una línea de la ficha; los nombres siguen crudos, y cada uno tiene su explicación
    # en el glosario, que las dos tienen.
    assert ficha_estado(html) == [
        "Último movimiento: El 08/09/2026 pasó de Notificaciones a Oficina actuaria."], ficha_estado(html)
    for oficina in ("Notificaciones", "Oficina actuaria"):
        assert f'<dt id="{dias.ancla_oficina(oficina)}">{oficina}</dt>' in html, oficina
    assert textos.OFICINA_SIN_EXPLICACION not in html


@pytest.mark.parametrize("oficina", ["Notificaciones", "Oficina Actuaria", "Archivo"])
def test_el_chip_de_la_tarjeta_con_una_sola_oficina_lleva_el_nombre_crudo_y_su_explicacion(
        montar, oficina):
    """B330 (d): la otra forma de la tarjeta, «Desde el … se encuentra en …». El
    defecto de B323 era más ancho que el último día terminado en un decreto
    (revisión independiente del 07/10/2026): alcanzaba a cualquier tarjeta cuyo
    chip llevara el nombre con artículo o con «oficina» antepuesta. Medido en
    producción ese día: 0 chips decorados de 2 expedientes, así que no le pasó a
    nadie, y acá queda ejercido con las tres oficinas que la decoración tocaba."""
    import re
    d = date(2026, 9, 8)
    movs = [mov(oficina, fecha=d)]
    cliente, _ = montar(fila(nivel="MAS"), movs, ultimos=movs)
    html = cliente.get("/v/tok/actual").get_data(as_text=True)
    # B1134: «Está en» enlaza la oficina a su explicación, que va en el glosario y no en la ficha.
    nombre = dias.nombre_de_oficina(oficina)
    assert ficha_estado(html) == [f"{textos.LO_NUEVO_ESTA_EN} {nombre}"], ficha_estado(html)
    explicacion = dias.explicacion_oficina(oficina)
    assert explicacion, "el caso necesita una oficina con explicación"
    assert f'<dt id="{dias.ancla_oficina(oficina)}">{nombre}</dt>' in html
    assert 'ficha__explicacion' not in html
    assert textos.OFICINA_SIN_EXPLICACION not in html


def test_la_banda_del_hallazgo_es_la_frase_sola_con_punto_y_sin_enlace(montar):
    """B326, corrección del responsable sobre la captura: «en la primera caja con
    la novedad del edicto me muestra un link (ver edicto) cuando en realidad luego
    encuentra dos edictos». **La banda apuntaba al PRIMERO y con dos mentía**; el
    enlace vive en la tarjeta de cada edicto, que es una por edicto.

    Queda la frase sola, **con punto final**; con varios, cuántos. Las frases van
    ESCRITAS ACÁ y no leídas de `textos`: comparar contra la constante que se
    verifica no puede fallar si alguien le saca el punto (14.3).

    SE EJERCEN LOS DOS CASOS, uno y dos edictos de hoy, porque el singular y el
    plural salen de dos constantes y de una condición, y arreglar una dejaba la
    otra sin mirar.
    """
    import re
    hoy = datetime.now(politicas.TZ).date()

    def banda(edictos):
        cliente, _ = montar(
            f=fila(), movimientos=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                                     "decreto": None}], edictos=edictos)
        html = cliente.get("/v/tok").get_data(as_text=True)
        m = re.search(r'<p class="hallazgo">(.*?)</p>', html, flags=re.S)
        assert m, "no salió la banda: el caso no se armó"
        return m.group(1)

    uno = banda([{"fecha": hoy, "hallado": hoy, "hasta": hoy, "publicaciones": 10,
                  "token": "tok-1", "huella": "abc"}])
    assert " ".join(uno.split()) == "Hoy encontramos un edicto de este expediente."
    assert "<a" not in uno, "la banda no lleva enlace"

    dos = banda([{"fecha": hoy, "hallado": hoy, "hasta": hoy, "publicaciones": 10,
                  "token": "tok-1", "huella": "abc"},
                 {"fecha": hoy, "hallado": hoy, "hasta": hoy, "publicaciones": 10,
                  "token": "tok-2", "huella": "def"}])
    assert " ".join(dos.split()) == "Hoy encontramos 2 edictos de este expediente."
    assert "<a" not in dos, "con dos, menos que nunca: apuntaría a uno solo"

    # LO QUE HACE VERDADERO EL «HOY» (revisión de B326, y B328 (2): el día del
    # HALLAZGO y no el de la publicación): la banda sale SOLO el día en que lo
    # encontramos, y sin edictos no sale. La primera versión de este test solo
    # probaba que salía, con edictos de hoy, así que mostrar «Hoy encontramos…» un
    # día cualquiera, o «Hoy encontramos 0 edictos», dejaba toda la suite en
    # verde. Lo midió un revisor mutando la condición.
    def hay_banda(edictos):
        cliente, _ = montar(
            f=fila(), movimientos=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                                     "decreto": None}], edictos=edictos)
        return 'class="hallazgo"' in cliente.get("/v/tok").get_data(as_text=True)

    ayer = hoy - timedelta(days=1)
    assert not hay_banda([{"fecha": hoy, "hallado": ayer, "hasta": hoy,
                           "publicaciones": 10, "token": "tok-ayer",
                           "huella": "ghi"}]), (
        "un edicto hallado ayer no enciende la banda, aunque se publique hoy: "
        "«hoy» es el día del hallazgo")
    assert not hay_banda([]), "sin edictos no hay banda, y menos «0 edictos»"


def test_esta_en_es_una_linea_de_lo_nuevo_con_su_rotulo(montar):
    """B1134 y B1334: «Actualmente el expediente se encuentra en: Mesa de giro» con una oficina; con un día que terminó en un decreto, «Último movimiento: El …
    pasó …». Las frases van escritas acá y no leídas de `textos` (14.3)."""
    cliente, _ = montar(fila(nivel="MAS"), [mov("Mesa De Giro", fecha=date(2026, 9, 8))],
                        ultimos=[mov("Mesa De Giro", fecha=date(2026, 9, 8))])
    html = cliente.get("/v/tok/actual").get_data(as_text=True)
    assert ficha_estado(html) == ["Actualmente el expediente se encuentra en: Mesa de giro"]
    assert '<li class="ficha__estado"><strong>Actualmente el expediente se encuentra en:</strong>' in html

    movs = [mov("Mesa De Giro", fecha=date(2026, 9, 8)),
            mov("Decreto", fecha=date(2026, 9, 8), decreto="5/2026")]
    cliente, _ = montar(fila(nivel="MAS"), movs, ultimos=movs)
    html = cliente.get("/v/tok/actual").get_data(as_text=True)
    assert ficha_estado(html) == ["Último movimiento: El 08/09/2026 pasó por Mesa de giro."]


def test_sin_token_vigente_el_dia_del_edicto_OFRECE_UNO_NUEVO(montar):
    """B318, 07/10/2026, decisión del responsable, Y DA VUELTA LO QUE ESTE TEST
    EXIGÍA: decía que sin token el día salía sin enlace, por 14.5 —no ofrecer un
    botón que no puede cumplir—. Ahora el botón SÍ puede cumplir, porque pide un
    enlace nuevo por el camino de B266, así que lo que era prudencia pasó a ser
    un día de edicto propio que después de 30 días no se podía volver a abrir.

    EL DÍA SIGUE SALIENDO IGUAL, que es la mitad que no cambió: lo que se agrega
    es el botón, no el contenido.
    """
    cliente, _ = montar(
        f=fila(),
        movimientos=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                      "decreto": None}],
        edictos=[{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": None, "aviso": 7}])
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "10 publicaciones" in html, "el día tiene que salir igual"
    # NI EL ENLACE DIRECTO NI UNA DIRECCIÓN INVENTADA: el token no existe.
    assert textos.DIA_EDICTO_VER not in html and "/e/None" not in html
    assert '/v/tok/edicto/7/nuevo' in html
    assert textos.EDICTOS_ENLACE_VENCIDO_BOTON in html


def test_el_boton_del_edicto_de_la_historia_no_mira_el_tope(montar):
    """B318: el tope de reenvíos es del camino por NOMBRE —homónimos y consultas
    al Poder Judicial en cada apertura— y por IUE no aplica ninguna de las dos
    cosas. Lo que acota es el reuso del token, no un contador.

    SE SIGUE CONTANDO EN `reenvios`, y eso lo verifica el test del repositorio:
    acá lo que importa es que la página NO le pase ningún tope.
    """
    cliente, repo = montar(
        f=fila(),
        edictos=[{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": None, "aviso": 7}])
    r = cliente.post("/v/tok/edicto/7/nuevo")
    assert r.status_code == 200
    assert textos.EDICTOS_ENLACE_NUEVO_TITULO in r.get_data(as_text=True)
    assert ("reenviar_aviso_edictos", 7, None) in repo.escrito, repo.escrito


def test_el_boton_del_edicto_no_reenvia_el_aviso_de_otro(montar):
    """El id viene del cliente y no es confiable (R8, extensión). Se verifica
    contra la lista que ya salió de la suscripción de este token: sin eso el
    endpoint reenvía el aviso de cualquiera, y el aviso lleva el edicto."""
    cliente, repo = montar(
        f=fila(),
        edictos=[{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": None, "aviso": 7}])
    r = cliente.post("/v/tok/edicto/99/nuevo")
    assert r.status_code == 404
    assert not [e for e in repo.escrito if e[0] == "reenviar_aviso_edictos"]


def test_el_boton_del_edicto_es_POST_y_el_GET_no_existe(montar):
    """6.3: manda un mensaje, así que un escáner de correo que hace GET no puede
    dispararlo (RFC 8058)."""
    cliente, repo = montar(
        f=fila(),
        edictos=[{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                  "publicaciones": 10, "token": None, "aviso": 7}])
    assert cliente.get("/v/tok/edicto/7/nuevo").status_code == 405
    assert not repo.escrito


def test_con_una_oficina_o_con_dos_la_persona_puede_saber_que_es_cada_una(montar):
    """La persona no se puede quedar sin la forma de saber qué es la oficina: «Está en» y cada renglón del recorrido
    enlazan a la explicación del glosario."""
    for oficinas in (["Mesa De Giro"], ["Mesa De Giro", "Notificaciones"]):
        cliente, _ = montar(fila(nivel="MAS"), [mov(o, fecha=date(2026, 9, 2)) for o in oficinas])
        html = cliente.get("/v/tok").get_data(as_text=True)
        [linea] = recorridos(html)
        for oficina in oficinas:
            nombre = dias.nombre_de_oficina(oficina)
            assert f'<a href="#{dias.ancla_oficina(oficina)}">{nombre}</a>' in linea, oficina
            assert f'<dt id="{dias.ancla_oficina(oficina)}">{nombre}</dt>' in html, oficina
            assert html_escape(dias.explicacion_oficina(oficina), quote=False) in html, oficina


@pytest.mark.parametrize("estado", ["cerrado", "abierto"])
@pytest.mark.parametrize("ruta", ["/v/tok", "/v/tok/decreto/3031/2026"])
def test_el_mas_info_del_juzgado_no_dibuja_ningun_signo_propio(
        montar, monkeypatch, ruta, estado):
    """B310-b, 08/10/2026: el «+ Info» del juzgado no termina en un «−» suelto.

    EL BUG: con «+ Info» abierto, el nombre del juzgado terminaba en un «−». Lo
    ponía `details.oficina[open] summary::before`, una regla general con la MISMA
    especificidad que la del juzgado y MÁS ABAJO en la hoja, o sea que ganaba por
    orden. **Se vio mirando y no leyendo**, y el arreglo (una regla con más
    especificidad que apaga el signo) lo sostenía solo el comentario que lo
    explicaba (14.3).

    LA PREGUNTA ES LA DEL EFECTO, NO LA DE LA FORMA: no «¿está declarada la regla
    que lo apaga?», que se cumple con una regla que no gana, sino **«¿qué
    `content` gana para ESTE elemento?»**, calculado por `tests/cascada.py` sobre
    el HTML y la hoja que sirve la app de verdad, en cada una de las dos páginas
    que llevan la ficha y en los dos estados del `details`.

    **Y TIENE SU CONTROL, para que no pase en vacío:** los demás desplegables de la página (desde B975 el glosario
    plegado; antes, las oficinas del recorrido) SÍ dibujan un signo en los dos estados. Un
    resolvedor que contestara siempre «ninguno» pasaría el primer chequeo y se
    pondría rojo en éste.

    LO QUE NO CUBRE: el `::marker` nativo del `details` (la hoja lo apaga con
    `list-style: none`), la hoja del navegador y los estados dinámicos.
    """
    import cascada
    import juzgados
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: {
        "nombre": sede, "direccion": "Calle Inventada 123",
        "localidad": "Villa Inventada", "telefono": "1907 Int. 9901",
        "mail": "jinventado@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia"})
    cliente, _ = montar(
        fila(movimientos_totales=29,
             ultimo_chequeo_at=datetime.now(politicas.TZ) - timedelta(hours=2)),
        movimientos=[mov("Decreto", "3031/2026"), mov("Alguacil")],
        decretos=DECRETOS)

    html = cliente.get(ruta).get_data(as_text=True)
    css = _base_css.con_hojas(cliente, html)
    assert css.strip(), "la página no trae su hoja de estilo"
    reglas = cascada.hoja(css)
    resumenes = [n for n in cascada.recorrer(cascada.arbol(html)) if n.tag == "summary"]
    del_juzgado = [n for n in resumenes if "juzgado--mas" in n.padre.clases]
    comunes = [n for n in resumenes if "juzgado--mas" not in n.padre.clases]
    assert len(del_juzgado) == 1, f"{ruta}: tiene que haber un «+ Info» del juzgado"
    assert comunes, f"{ruta}: sin un desplegable común no hay control"

    def poner_estado(nodo):
        if estado == "abierto":
            nodo.padre.attrs["open"] = ""
        else:
            nodo.padre.attrs.pop("open", None)

    for n in del_juzgado:
        poner_estado(n)
        for pseudo in ("before", "after"):
            g = cascada.ganador(reglas, n, pseudo)
            valor = None if g is None else g.valor
            assert not cascada.dibuja_texto(valor), (
                f"{ruta} ({estado}): el «+ Info» del juzgado dibuja {valor} en "
                f"::{pseudo} por «{g.selector}» {g.especificidad}; "
                f"le ganó a: {g.candidatos[1:]}")
    for n in comunes:
        poner_estado(n)
        g = cascada.ganador(reglas, n, "before")
        assert g is not None and cascada.dibuja_texto(g.valor), (
            f"{ruta} ({estado}): el control no dibuja ningún signo; el "
            "resolvedor no está viendo la cascada real")


def test_salud_informa_el_commit_y_el_pid_del_worker_que_atiende(montar):
    """B363: lo que el verificador puede leer desde afuera. Son dos campos y no
    uno: el `pid` dice QUIÉN contestó —gunicorn corre con dos workers y `/salud`
    es del proceso que atienda— y el `commit`, QUÉ está corriendo. Sin el
    segundo no hay nada que comparar contra lo desplegado."""
    cliente, _ = montar(fila())
    cuerpo = json.loads(cliente.get("/salud").get_data(as_text=True))
    assert cuerpo["pid"] > 0
    assert "commit" in cuerpo
    assert "al_dia" in cuerpo and "atraso_minutos" in cuerpo


def test_las_rutas_con_token_y_el_enmascarado_de_nginx_no_divergen(montar):
    """LAS DOS FUENTES DEL MISMO HECHO, CRUZADAS (B365, 15/10/2026).

    Qué rutas llevan un token se declara en dos lados que no se pueden derivar
    uno del otro: **el `url_map` de la aplicación** y **el `map` de
    `despliegue/nginx/expe-log.conf`**, que es configuración de otra máquina. Si
    divergen no falla nada: el token de la familia que al map le falta **queda
    en texto plano en el log**, que es persistencia igual que una tabla
    (sección 3). Pasó, y se midió: eran 12 líneas con token en 3 archivos.

    SE CRUZAN LAS DOS DIRECCIONES. Que al map le falte una ruta registrada es
    el agujero; que el map nombre una que no existe no filtra nada pero es
    divergencia igual, y el día que alguien borre una ruta hay que saberlo.

    LO QUE ESTE TEST NO CUBRE, y se dice: que el archivo del repo sea el que
    está instalado en `/etc/nginx/conf.d/`. Eso es la máquina, y se verifica
    pidiendo una URL con una marca falsa y buscándola en `/var/log`
    (`despliegue/nginx/README.md`).
    """
    hoja = (Path(__file__).resolve().parents[1]
            / "despliegue" / "nginx" / "expe-log.conf").read_text(encoding="utf-8")
    # Solo el bloque del map, y sin los comentarios: arriba hay una cita del
    # patrón VIEJO (`~^/(v|b|s)/`), y tomarla como regla viva sería leer la
    # historia como si fuera el estado (14.3).
    cuerpo = hoja.split("map $uri $ruta_sin_token {", 1)[1].split("}", 1)[0]
    familias = set()
    for linea in cuerpo.splitlines():
        if linea.lstrip().startswith("#") or "~^" not in linea:
            continue
        m = re.search(r"~\^/\(([^)]+)\)/", linea)
        assert m, f"regla del map que no se pudo leer: {linea.strip()!r}"
        familias.update(f"/{alt}/" for alt in m.group(1).split("|"))
    assert familias, "no se leyó ninguna familia del map de nginx"

    cliente, _ = montar(fila())
    registradas = set(mod_app.rutas_con_token(cliente.application))

    assert not registradas - familias, (
        f"el map de nginx NO enmascara {sorted(registradas - familias)}: el "
        f"token de esas rutas queda en texto plano en el log")
    assert not familias - registradas, (
        f"el map de nginx enmascara rutas que la aplicación no registra: "
        f"{sorted(familias - registradas)}")


# --- B383-c: la página se arma al instante y la lectura corre en segundo plano --

def _con_lectura_bloqueada(montar, monkeypatch):
    """La lectura del aviso, simulada como lenta: `fichas` espera a que el test
    la suelte (en lugar de dormir 60 s) y anota en qué hilo corrió."""
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    soltar = threading.Event()
    hilos, llamadas = [], []
    original = mod_resultado.fichas

    def lenta(*a, **k):
        llamadas.append(1)
        hilos.append(threading.get_ident())
        assert soltar.wait(10), "el test no soltó la lectura"
        return original(*a, **k)

    monkeypatch.setattr(mod_resultado, "fichas", lenta)
    return cliente, repo, soltar, hilos, llamadas


def test_la_pagina_responde_al_instante_con_la_lectura_trabada_y_la_lectura_no_corre_en_el_pedido(
        montar, monkeypatch):
    cliente, repo, soltar, hilos, _ = _con_lectura_bloqueada(montar, monkeypatch)
    try:
        inicio = time.monotonic()
        r = cliente.get("/e/tok")
        b = cliente.get("/e/tok/buscar")
        assert time.monotonic() - inicio < 1, "ni la página ni el sondeo esperan a la lectura"
        html = " ".join(r.get_data(as_text=True).split())
        assert r.status_code == 200 and all(l in html for l in textos.EDICTOS_PAGINA_BUSCANDO.split("\n"))
        assert 'data-buscar="/e/tok/buscar"' in html
        assert "Lo que dice el edicto inventado." not in html
        assert b.get_json() == {"listo": False}
        # La lectura corrió, y no en el hilo del pedido.
        for _ in range(100):
            if hilos:
                break
            time.sleep(0.02)
        assert hilos and threading.get_ident() not in hilos
    finally:
        soltar.set()
    assert "Lo que dice el edicto inventado." in _pagina_armada(cliente)


def test_el_resultado_se_sirve_una_vez_y_se_descarta_sin_guardar_nada(montar, monkeypatch):
    """R2 y R8: lo encontrado vive en memoria el tiempo del sondeo. Servido el
    cuerpo, el siguiente sondeo tiene que volver a leer (no hay caché), y lo
    único que se escribió en la base es que el enlace se usó."""
    cliente, repo, soltar, _, llamadas = _con_lectura_bloqueada(montar, monkeypatch)
    soltar.set()
    _pagina_armada(cliente)
    leidas = len(llamadas)
    assert leidas >= 1
    _pagina_armada(cliente)
    assert len(llamadas) > leidas, "lo servido no se guarda: se vuelve a leer"
    assert set(repo.escrito) <= {("edicto_usado", "tok")}, (
        "la lectura en segundo plano no escribe nada de lo encontrado")


def test_el_sondeo_no_gasta_la_apertura_y_aguanta_el_minuto_de_espera(montar, monkeypatch):
    """Un sondeo cada 3 s durante 60 s son 20 pedidos: no pueden salir del tope
    de aperturas (30 por 10 minutos) ni cortar la pantalla."""
    cliente, _, soltar, _, _ = _con_lectura_bloqueada(montar, monkeypatch)
    try:
        cliente.get("/e/tok")
        codigos = {cliente.get("/e/tok/buscar").status_code for _ in range(
            politicas.SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO // politicas.SEGUNDOS_ENTRE_SONDEOS_EDICTO)}
        assert codigos == {200}
    finally:
        soltar.set()


def test_el_sondeo_de_un_token_invalido_o_vencido_no_lee_nada(montar, monkeypatch):
    cliente, _ = _montar_edicto(montar, monkeypatch, None)
    assert cliente.get("/e/tok/buscar").status_code == 404
    cliente, _ = _montar_edicto(montar, monkeypatch,
                                _token_edicto(vence_at=AHORA - timedelta(days=1)))
    assert cliente.get("/e/tok/buscar").status_code == 410


def test_si_la_lectura_falla_el_sondeo_lo_dice_y_la_pagina_muestra_su_texto(montar, monkeypatch):
    cliente, _, _ = _con_edicto(montar, monkeypatch)

    def rota(*a, **k):
        raise RuntimeError("la lectura reventó")

    monkeypatch.setattr(mod_resultado, "fichas", rota)
    cliente.get("/e/tok")
    for _ in range(100):
        r = cliente.get("/e/tok/buscar")
        if r.status_code != 200 or r.get_json()["listo"]:
            break
        time.sleep(0.02)
    assert r.status_code == 500
    html = " ".join(cliente.get("/e/tok").get_data(as_text=True).split())
    assert 'id="pj-busqueda-perdida"' in html


def test_la_espera_de_la_pagina_del_edicto_se_mueve_y_dice_cargando(montar, monkeypatch):
    """B395 (17/10/2026, pedido del responsable): una línea fija de «buscando» se leía como un error."""
    cliente, repo, soltar, hilos, _ = _con_lectura_bloqueada(montar, monkeypatch)
    try:
        html = cliente.get("/e/tok").get_data(as_text=True)
        assert 'class="puntos" aria-hidden="true"' in html, "tres puntos decorativos"
        assert textos.EDICTOS_PAGINA_BUSCANDO.startswith("Cargando")
        assert textos.EDICTOS_PAGINA_BUSCANDO == textos.EDICTOS_PAGINA_ESPERA
        # B407 (decisión del responsable, 19/10/2026): UNA SOLA LÍNEA. B1100 saca «Gracias por esperar.»
        assert textos.EDICTOS_PAGINA_ESPERA == "Cargando la información del Poder Judicial."
        assert "Poder Judicial.</p>" in " ".join(html.split()), "una sola línea"
        assert "<br>" not in html.split('class="puntos"')[1].split("</p>")[0]
        assert "Un momento, por favor" not in html
        # B395-b: la línea es un bloque propio, no está dentro del párrafo de arriba, y tiene margen
        assert re.search(r'</(p|div)>\s*<p class="tenue cargando">', html), "bloque propio"
        assert re.search(r"\.cargando \{ margin-top: var\(--e-4\)", _base_css.leer(Path(__file__).resolve().parents[1] / "web" / "plantillas" / "base.html"))
        assert "Cargando" in " ".join(html.split())
        base = _base_css.leer(Path(__file__).resolve().parents[1] / "web" / "plantillas" / "base.html")
        assert "@keyframes punto" in base
        # y con «reducir movimiento» no se mueven
        assert re.search(r"prefers-reduced-motion: reduce\)\s*\{\s*\.puntos > i \{ animation: none", base)
    finally:
        soltar.set()


# --- B383-d: lo del Poder Judicial se precalcula por edicto, la página no espera --

def _pj_trabado(monkeypatch):
    """Un Poder Judicial que no contesta: las dos consultas esperan al `Event`,
    que el test suelta al terminar (60 s en la vida real)."""
    suelto = threading.Event()
    llamadas = []

    def trabada(*a, **k):
        llamadas.append(1)
        suelto.wait(60)
        raise TimeoutError("el PJ no contestó")

    monkeypatch.setattr(mod_consulta, "consultar", trabada)
    monkeypatch.setattr(mod_resultado, "ubicacion", trabada)
    return suelto, llamadas


def test_con_el_pj_trabado_pj_responde_en_menos_de_un_segundo(montar, monkeypatch):
    """EL CRITERIO DE B383-d: con un Poder Judicial que tarda 60 s, el pedido
    contesta enseguida —`pendiente`— y no espera. Y no gasta la pregunta: nadie
    vio una respuesta."""
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    suelto, llamadas = _pj_trabado(monkeypatch)
    gastos = []
    monkeypatch.setattr(mod_app.topes, "gastar_pregunta_edicto",
                        lambda *a, **k: gastos.append(1))
    try:
        for que in (JUZGADO, MEDIOS):
            inicio = time.monotonic()
            r = cliente.get("/e/tok/pj?que=%s&edicto=%d&pub=5" % (que, NUMERO_EDICTO))
            assert time.monotonic() - inicio < 1, "el pedido esperó al Poder Judicial"
            assert r.status_code == 200 and r.get_json()["pendiente"] is True
            assert r.get_json()["grupos"] == []
        # El sondeo tampoco espera, y no arranca otra consulta mientras corre una.
        inicio = time.monotonic()
        r = cliente.get("/e/tok/pj?que=%s&edicto=%d&pub=5&sondeo=1" % (JUZGADO, NUMERO_EDICTO))
        assert time.monotonic() - inicio < 1 and r.get_json()["pendiente"] is True
        time.sleep(0.1)
        assert len(llamadas) == 2, "una consulta por pregunta, no una por sondeo"
        assert gastos == []
    finally:
        suelto.set()


def test_lo_precalculado_no_se_vuelve_a_consultar(montar, monkeypatch):
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    url = "/e/tok/pj?que=%s&edicto=%d&pub=5" % (MEDIOS, NUMERO_EDICTO)
    primera = _pj_resuelto(cliente, url).get_json()["grupos"][0][MEDIOS]
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)]
    segunda = cliente.get(url + "&sigue=1").get_json()["grupos"][0][MEDIOS]
    assert pedidos == [(IUE_EDICTO, NUMERO_EDICTO)], "lo guardado no se vuelve a pedir"
    assert _normal(primera) == _normal(segunda) and "Diario Inventado" in segunda
    # LO GUARDADO NO LLEVA LA CREDENCIAL DEL PDF: solo que hay documento.
    (fila,) = [f for f in repo.pj.values()]
    assert DIRECCION_PDF not in repr(fila)
    assert textos.EDICTOS_PAGINA_PDF in segunda


def test_lo_precalculado_no_apunta_a_ninguna_persona(montar, monkeypatch):
    """R8: la fila es del edicto. Ni el usuario, ni el aviso, ni el token, ni el
    nombre buscado. (El del esquema real está en `test_precalculo_edictos.py`.)"""
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    _pj_resuelto(cliente, "/e/tok/pj?que=%s&edicto=%d&pub=5" % (JUZGADO, NUMERO_EDICTO))
    (clave, fila), = repo.pj.items()
    assert clave == (5, NUMERO_EDICTO, JUZGADO)
    volcado = repr((clave, fila))
    for persona in ("usuario", "tok", "Inventado Ejemplo"):
        assert persona not in volcado
    assert fila["iue"] == IUE_EDICTO


def test_un_error_se_dice_y_se_reintenta_pasado_un_minuto(montar, monkeypatch):
    cliente, repo, pedidos = _con_edicto(montar, monkeypatch)
    # Los dos intentos de la consulta (uno más tras la pausa) fallan: queda en
    # error. El tercer pedido, ya desde la página, contesta.
    estados = [mod_consulta.NO_DISPONIBLE, mod_consulta.NO_DISPONIBLE, mod_consulta.OK]

    def consultar(session, iue, numero_edicto, **kw):
        pedidos.append((iue, numero_edicto))
        return _consulta(estados.pop(0))

    monkeypatch.setattr(mod_consulta, "consultar", consultar)
    monkeypatch.setattr(politicas, "SEGUNDOS_ANTES_DEL_REINTENTO_PJ", 0)
    url = "/e/tok/pj?que=%s&edicto=%d&pub=5" % (MEDIOS, NUMERO_EDICTO)
    primera = _pj_resuelto(cliente, url).get_json()["grupos"][0][MEDIOS]
    assert len(pedidos) == 2 and repo.pj[(5, NUMERO_EDICTO, MEDIOS)]["estado"] == "error"
    assert textos.EDICTOS_PAGINA_SIN_CONSULTA.split("{enlace}")[0].split()[0] in primera
    # Un error reciente no vuelve a preguntar...
    cliente.get(url + "&sigue=1")
    assert len(pedidos) == 2
    # ...y pasado el minuto sí, y esa vez contesta.
    repo._pj_pasa(politicas.SEGUNDOS_ESPERA_REINTENTO_PJ + 1)
    r = _pj_resuelto(cliente, url + "&sigue=1")
    assert len(pedidos) == 3 and "Diario Inventado" in r.get_json()["grupos"][0][MEDIOS]


def test_la_respuesta_dice_que_preguntas_fallaron(montar, monkeypatch):
    """B1174: el error llega con HTTP 200 y ya dibujado; `fallo` es lo que le devuelve el botón a la página. También cuando
    se repite el error reciente sin consultar. Lo que contestó bien no lo lleva."""
    cliente, _repo, _pedidos = _con_edicto(montar, monkeypatch, consulta=_consulta(mod_consulta.NO_DISPONIBLE))
    monkeypatch.setattr(politicas, "SEGUNDOS_ANTES_DEL_REINTENTO_PJ", 0)
    url = "/e/tok/pj?que=%s&edicto=%d&pub=5"
    medios = url % (MEDIOS, NUMERO_EDICTO)
    assert _pj_resuelto(cliente, medios).get_json()["grupos"][0]["fallo"] == [MEDIOS]
    assert cliente.get(medios).get_json()["grupos"][0]["fallo"] == [MEDIOS]
    juzgado = url % (JUZGADO, NUMERO_EDICTO)
    assert _pj_resuelto(cliente, juzgado).get_json()["grupos"][0]["fallo"] == []


def test_el_juzgado_que_no_responde_tambien_se_marca(montar, monkeypatch):
    cliente, _repo, _pedidos = _con_edicto(montar, monkeypatch)
    monkeypatch.setattr(politicas, "SEGUNDOS_ANTES_DEL_REINTENTO_PJ", 0)
    monkeypatch.setattr(mod_resultado, "ubicacion",
                        lambda session, iue: ventanilla.Ubicacion(ventanilla.NO_DISPONIBLE))
    r = _pj_resuelto(cliente, "/e/tok/pj?que=%s&edicto=%d&pub=5" % (JUZGADO, NUMERO_EDICTO))
    assert r.get_json()["grupos"][0]["fallo"] == [JUZGADO]


def test_los_sondeos_no_gastan_las_continuaciones(montar, monkeypatch):
    """Cada sondeo tiene su tope y no come el de las continuaciones: un aviso con
    el Poder Judicial lento no puede cortar la pantalla de los demás edictos."""
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    suelto, _llamadas = _pj_trabado(monkeypatch)
    try:
        url = "/e/tok/pj?que=%s&edicto=%d&pub=5" % (JUZGADO, NUMERO_EDICTO)
        cliente.get(url)
        codigos = [cliente.get(url + "&sondeo=1").status_code for _ in range(
            mod_app.CONTINUACIONES_POR_TOKEN + 40)]
        assert 429 not in codigos
        assert cliente.get(url + "&sigue=1").status_code == 200
    finally:
        suelto.set()


# --- B403: la lectura del archivo, una a la vez en el servidor, y el plazo de la página ---

def test_el_plazo_de_la_pagina_cubre_la_lectura_medida_en_produccion(montar, monkeypatch):
    """B403 (18/10/2026): en producción la lectura de 30 edictos tardó 84 s (journal) y la
    página se rendía a los 60: la lectura terminaba igual y al refrescar aparecía. El plazo
    tiene que cubrir ese caso con holgura, y el resultado tiene que vivir más que el plazo
    (si no, el último sondeo no lo encuentra)."""
    assert politicas.SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO >= 150
    assert politicas.SEGUNDOS_VIDA_BUSQUEDA_EDICTO > politicas.SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO
    cliente, repo, soltar, hilos, _ = _con_lectura_bloqueada(montar, monkeypatch)
    try:
        html = cliente.get("/e/tok").get_data(as_text=True)
        assert f'data-maximo="{politicas.SEGUNDOS_MAXIMO_BUSQUEDA_EDICTO}"' in html
    finally:
        soltar.set()


def test_el_texto_de_la_lectura_perdida_dice_que_fecha_elegir(montar, monkeypatch):
    """B403: `verpublicaciones` NO acepta la fecha en la dirección (probado el 18/10/2026 con
    dos formas: siempre abre la publicación de hoy), así que el texto del enlace tiene que
    decir qué fecha elegir. Sin eso, un domingo dice «no hay publicaciones» (14.5)."""
    cliente, repo, soltar, hilos, _ = _con_lectura_bloqueada(montar, monkeypatch)
    try:
        html = " ".join(cliente.get("/e/tok").get_data(as_text=True).split())
        i = html.index('id="pj-busqueda-perdida"')
        plantilla = html[i:html.index("</template>", i)]
        assert "elegí la fecha en que salió el edicto" in plantilla
        assert "{fechas}" not in plantilla, "el marcador no puede quedar sin reemplazar"
        assert re.search(r"\(\d{2}/\d{2}/\d{2,4}", plantilla) or "la del edicto" in plantilla
    finally:
        soltar.set()


def test_dos_lecturas_no_corren_a_la_vez_aunque_sean_de_procesos_distintos(tmp_path, monkeypatch):
    """B403: un semáforo por proceso dejaba que los dos workers leyeran juntos (84 s cada uno
    con 30 edictos, en un servidor de 2 núcleos). El cerrojo es un archivo: dos objetos con la
    misma ruta —lo que son dos procesos— se esperan."""
    import time
    monkeypatch.setenv("EXPE_LOCK_LECTURA", str(tmp_path / "lock"))
    a, b = mod_app.UnaLecturaPorServidor(), mod_app.UnaLecturaPorServidor()
    adentro, orden = threading.Event(), []

    def segunda():
        with b:
            orden.append("b")
    with a:
        hilo = threading.Thread(target=segunda, daemon=True)
        hilo.start()
        time.sleep(0.3)
        assert orden == [], "la segunda lectura entró con la primera adentro"
        orden.append("a")
    hilo.join(5)
    assert orden == ["a", "b"]


def test_si_el_archivo_del_cerrojo_no_se_puede_abrir_la_lectura_sigue(tmp_path, monkeypatch):
    """El cerrojo no puede romper la página: sin archivo queda el semáforo del proceso."""
    monkeypatch.setenv("EXPE_LOCK_LECTURA", str(tmp_path / "no_existe" / "lock"))
    candado = mod_app.UnaLecturaPorServidor()
    with candado:
        pass
    with candado:
        pass


# --- B418: LA PÁGINA Y EL AVISO MUESTRAN LO MISMO ------------------------------
# El aviso de una búsqueda hacia atrás cuenta las coincidencias débiles (palabras
# cercanas que no son una persona). La página las callaba —buscaba con el valor
# por defecto, que ahora devuelve solo fuertes—, y el fixture que lo habría
# mostrado se había reescrito para que pasara. Ahora las pliega y las dice.

NUMERO_DEBIL = NUMERO_EDICTO + 1


def _debil(iue=None):
    return mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_DEBIL, False, iue,
                               "Texto que NO se muestra.", 0, fuerte=False)


def test_la_pagina_muestra_la_fuerte_y_pliega_la_debil_diciendo_cuantas(montar, monkeypatch):
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: ([_ficha(), _debil()], 2))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "Lo que dice el edicto inventado." in html
    assert "En un edicto aparecen las palabras pero no como una misma persona." in html
    # LA DÉBIL NO SE DIBUJA COMO UN EDICTO: ni su texto, ni su bloque, ni botones.
    assert "Texto que NO se muestra." not in html
    assert f'id="e-{mod_resultado.edictos.huella(NUMERO_DEBIL, None)}"' not in html
    assert f"Edicto {NUMERO_DEBIL}:" in html


def test_varias_debiles_se_cuentan_por_edicto_y_no_por_dia(montar, monkeypatch):
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    otra = mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_DEBIL + 1, False, None, None, 0,
                               fuerte=False)
    dia_antes = mod_resultado.Ficha(FECHA_EDICTO - timedelta(days=1), 4, NUMERO_DEBIL,
                                    False, None, None, 0, fuerte=False)
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: ([_debil(), dia_antes, otra], 3))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "En 2 edictos aparecen las palabras pero no como una misma persona." in html


def test_con_solo_debiles_no_dice_que_no_pudo_leer(montar, monkeypatch):
    """Sin ninguna fuerte la página quedaba en «no podemos mostrarte el detalle»,
    que es decir que falló algo cuando no falló nada (14.5)."""
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    monkeypatch.setattr(mod_resultado, "fichas", lambda *a, **k: ([_debil()], 1))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "En un edicto aparecen las palabras" in html
    assert "no podemos mostrarte el detalle" not in html


def test_sin_debiles_la_pagina_no_dice_nada_de_debiles(montar, monkeypatch):
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "pero no como una misma persona" not in html


def test_el_documento_firmado_de_un_edicto_debil_no_se_sirve(montar, monkeypatch):
    """Una débil no se dibuja como edicto, así que no tiene botón; y la ruta, por
    si alguien arma la dirección a mano, tampoco la sirve."""
    cliente, repo, _ = _con_edicto(montar, monkeypatch)
    # CON IUE: sin ella la ruta daría 404 por otro motivo y el test pasaría
    # aunque la débil se sirviera.
    monkeypatch.setattr(mod_resultado, "fichas",
                        lambda *a, **k: ([_debil(iue=IUE_EDICTO)], 1))
    assert cliente.get(f"/e/tok/pdf/5/{NUMERO_DEBIL}").status_code == 404


def estados_url_edictos():
    from resultado_edictos import URL_CONSULTA_IUE
    return html_escape(URL_CONSULTA_IUE)


# --- B319: la web instalable ------------------------------------------------------

def test_la_web_es_instalable_y_el_service_worker_no_guarda_nada(montar):
    cliente, *_ = montar()
    m = cliente.get("/manifest.json")
    assert m.status_code == 200 and m.mimetype == "application/manifest+json"
    datos = m.get_json(force=True)
    assert datos["display"] == "standalone" and datos["start_url"] == "/"
    tamanios = {i["sizes"] for i in datos["icons"]}
    assert {"192x192", "512x512"} <= tamanios
    for i in datos["icons"]:
        assert cliente.get(i["src"]).status_code == 200
    sw = cliente.get("/sw.js")
    assert sw.status_code == 200 and "javascript" in sw.mimetype
    # Los enlaces son credenciales (6.3): el worker no cachea ni intercepta.
    codigo = sw.get_data(as_text=True)
    codigo = re.sub(r"/\*.*?\*/", "", codigo, flags=re.S)
    assert not re.search(r"caches|\bCache\b|fetch|push|showNotification", codigo)
    assert "manifest-src 'self'" in cliente.get("/").headers["Content-Security-Policy"]
    html = cliente.get("/").get_data(as_text=True)
    assert 'rel="manifest"' in html and 'rel="apple-touch-icon"' in html
    # B480 (24/10/2026): la portada ya no lleva la línea de instalar; la web sigue siendo instalable (manifest y service worker).
    assert "/faqs?abrir=instalar" not in html


# ---------------------------------------------------------------- B163 (el responsable, 02/11/2026): el número de expediente, primero en la ficha del edicto

def _ficha_con(*numeros):
    return mod_resultado.Ficha(FECHA_EDICTO, 5, NUMERO_EDICTO, True, numeros[0] if numeros else None, "Lo que dice el edicto inventado.",
                               len(numeros), todas=tuple(numeros))


def test_B163_la_ficha_del_edicto_empieza_por_el_numero_de_expediente_antes_de_la_sede(montar, monkeypatch):
    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=_ficha_con(IUE_EDICTO))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert f"<dt>{textos.EDICTOS_PAGINA_NUMERO}</dt><dd>{IUE_EDICTO}</dd>" in html
    assert html.index(textos.EDICTOS_PAGINA_NUMERO) < html.index("<dt>Sede</dt>")


def test_B163_con_dos_numeros_van_los_dos_uno_por_renglon_en_el_mismo_dato(montar, monkeypatch):
    otro = IUE_OTRA
    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=_ficha_con(IUE_EDICTO, otro))
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert f"<dd>{IUE_EDICTO}<br>{otro}</dd>" in html
    assert html.count(f"<dt>{textos.EDICTOS_PAGINA_NUMERO}</dt>") == 1


def test_B163_sin_numero_en_el_edicto_el_dato_no_aparece(montar, monkeypatch):
    cliente, _, _ = _con_edicto(montar, monkeypatch, ficha=_ficha())     # con una IUE a consultar y sin `todas`: la ficha se dibuja sin el dato
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    assert "<dt>Sede</dt>" in html, "la ficha se dibuja igual: solo falta el número"
    assert f"<dt>{textos.EDICTOS_PAGINA_NUMERO}</dt>" not in html


# --- B402: el conteo del lenguaje en las dos rutas del decreto ---------------------------------------------------------------------------

@pytest.mark.parametrize("ruta", ["/v/tok", "/v/tok/decreto/3031/2026"])
def test_b402_las_dos_rutas_del_decreto_cuentan_veces_y_no_fuentes(montar, monkeypatch, ruta):
    import politicas
    visto = []
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    monkeypatch.setattr(mod_app.lenguaje, "registrar_seguro",
                        lambda conn, texto, fuente, unidad_nueva, **k: visto.append((texto, fuente, unidad_nueva)))
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")], decretos=DECRETOS)
    mod_app.psycopg.connect = lambda *a, **k: dobles.ConexionFalsa()
    assert cliente.get(ruta).status_code == 200
    assert visto and all(f == "decretos" and nueva is False for _, f, nueva in visto)


def test_b402_un_decreto_que_no_llego_no_se_cuenta(montar, monkeypatch):
    import politicas
    visto = []
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    monkeypatch.setattr(mod_app.lenguaje, "registrar_seguro", lambda *a, **k: visto.append(a))
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")], rompe=True)
    mod_app.psycopg.connect = lambda *a, **k: dobles.ConexionFalsa()
    assert cliente.get("/v/tok").status_code == 200
    assert visto == []


def test_b402_si_la_base_no_abre_la_pagina_del_decreto_igual_se_ve(montar, monkeypatch):
    import politicas
    monkeypatch.setattr(politicas, "LENGUAJE_ACTIVO", True)
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "3031/2026")], decretos=DECRETOS)
    import sys

    def connect(*a, **k):
        # Solo la conexión que abre el conteo del lenguaje (`_conectar` la llama desde `_contar_lenguaje`) falla; las demás de la página siguen.
        if sys._getframe(2).f_code.co_name == "_contar_lenguaje":
            raise OSError("la base no abre")
        return dobles.ConexionFalsa()

    mod_app.psycopg.connect = connect
    assert cliente.get("/v/tok/decreto/3031/2026").status_code == 200


def test_B1134_la_ficha_no_dice_que_no_encontramos_edictos(montar, monkeypatch):
    """B1134 (k): no se avisa que no hay edictos, ni con la búsqueda hecha."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    cliente, repo = montar(f=fila(), movimientos=[mov("Decreto", "3031/2026"), mov("Alguacil")], decretos=DECRETOS)
    repo.sin_edictos = True
    for ruta in ("/v/tok", "/v/tok/actual", "/v/tok/decreto/3031/2026"):
        assert "No encontramos edictos" not in cliente.get(ruta).get_data(as_text=True), ruta


def test_sin_nada_mas_que_el_aviso_no_se_ofrece_ver_el_expediente_completo(montar):
    """Auditoría visual, 23/12/2026: el botón llevaba a una página igual y quien lo tocaba creía que no había pasado nada."""
    cliente, _ = montar(fila(), movimientos=[mov("Decreto", "5/2026")], ultimos=[mov("Decreto", "5/2026")])
    assert textos.VER_EXPEDIENTE_COMPLETO not in cliente.get("/v/tok").get_data(as_text=True)
