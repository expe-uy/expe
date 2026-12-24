"""
Volver a ver un resultado de edictos que ya se entregó (B266, 24/09/2026).

EL CASO, del responsable: alguien encuentra un edicto, y a la semana quiere
volver a mirarlo cuando va al juzgado. Antes de esto **se quedaba sin nada**: el
único lugar que creaba un token de edictos era el sender al despachar el aviso,
así que un enlace perdido no se podía recuperar, y sin cupo no se puede pedir
otra búsqueda (B284 y la tabla B; antes era una sola por cuenta).

LO QUE NO CAMBIA, y es lo que hace que esto no toque R8: el resultado ya se
entregó, es el mismo aviso y el mismo nombre, y lo que sale **sale por el canal
verificado**, nunca por la pantalla del momento (R8, medida 2). No hay ninguna
búsqueda nueva, así que el límite sigue igual.

Nombres inventados (R5).
"""

import datetime

import pytest

import politicas
import textos
from bot import comandos, sesion
from tests import dobles
from tests.test_bot_edictos import SIN_CUPO, RepoEdictos

SEGUIMIENTO = {"apellidos": "INVENTADO EJEMPLO", "nombres": "NOMBREINVENTADO",
               "rastreo_pedido_at": datetime.datetime(2026, 9, 10),
               "rastreo_hecho_at": datetime.datetime(2026, 9, 10),
               "nombre_desde": None, "solo_busqueda": True}


class RepoConResultado(RepoEdictos):
    """El repositorio del bot con un resultado ya entregado."""

    def __init__(self, reenvios=0, hay_resultado=True, **kw):
        super().__init__(**kw)
        self._reenvios, self._hay = reenvios, hay_resultado

    def ultimo_resultado_edictos(self, conn, usuario_id):
        return {"id": 5, "reenvios": self._reenvios} if self._hay else None

    def reenviar_resultado_edictos(self, conn, usuario_id, tope):
        if not self._hay or self._reenvios >= tope:
            return False
        self._reenvios += 1
        self.hecho.append(("reenviar", usuario_id))
        return True


def hablar(repo, texto, explicito=True):
    return sesion.responder(dobles.ConexionFalsa(), repo, 1, texto,
                            lambda *a, **k: None, explicito=explicito)


@pytest.fixture(autouse=True)
def prendido(monkeypatch):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)


def test_ya_pediste_tu_busqueda_deja_de_terminar_en_una_puerta_cerrada():
    """Lo que pidió el responsable: el texto no puede terminar sin decir cómo
    volver a ver lo que ya se encontró."""
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO)
    r = hablar(repo, "buscar_edictos")
    assert textos.BUSCAR_EDICTOS_VOLVER_A_VER in r
    assert repo._estado["eligiendo"] == sesion.EDICTOS_REENVIAR


def test_sin_ningun_resultado_no_se_ofrece_nada():
    """Un ofrecimiento que el botón no puede cumplir es la falla de 14.5. Sin
    aviso con coincidencias no hay enlace que mandar, así que no se ofrece."""
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO, hay_resultado=False)
    r = hablar(repo, "buscar_edictos")
    assert textos.BUSCAR_EDICTOS_VOLVER_A_VER not in r
    assert repo._estado.get("eligiendo") is None


def test_con_los_reenvios_gastados_tampoco_se_ofrece():
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO,
                            reenvios=politicas.MAX_REENVIOS_ENLACE_EDICTOS)
    assert textos.BUSCAR_EDICTOS_VOLVER_A_VER not in hablar(repo, "buscar_edictos")


def test_con_la_busqueda_pendiente_no_se_ofrece_mandar_nada():
    """El aviso está en camino: ofrecer reenviarlo sería ofrecer adelantar algo
    que ya sale solo."""
    seg = {**SEGUIMIENTO, "rastreo_hecho_at": None}
    repo = RepoConResultado(seguimiento=seg, busquedas=SIN_CUPO)
    r = hablar(repo, "buscar_edictos")
    assert textos.BUSCAR_EDICTOS_VOLVER_A_VER not in r


def test_el_boton_vuelve_a_encolar_el_aviso_y_no_gasta_ninguna_busqueda():
    """EL MECANISMO ES EL DESPACHO QUE YA EXISTE: el aviso vuelve a la cola y el
    sender crea el token. Acá se verifica que se encoló y que no se tocó nada de
    la búsqueda."""
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO)
    r = hablar(repo, "buscar_edictos reenviar")
    assert r == textos.EDICTOS_REENVIADO
    assert ("reenviar", 1) in repo.hecho
    assert not any(h[0] == "activar" for h in repo.hecho), "no es una búsqueda nueva"


def test_el_boton_con_el_tope_alcanzado_lo_dice_y_no_encola():
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO,
                            reenvios=politicas.MAX_REENVIOS_ENLACE_EDICTOS)
    r = hablar(repo, "buscar_edictos reenviar")
    assert r == textos.EDICTOS_ENLACE_NUEVO_TOPE
    assert not any(h[0] == "reenviar" for h in repo.hecho)


def test_el_ofrecimiento_no_es_una_pregunta_y_cualquier_otra_cosa_lo_descarta():
    """Igual que el menú de /edictos: es un botón al lado de una respuesta, no
    una pregunta abierta, así que no queda colgado del mensaje siguiente."""
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO)
    hablar(repo, "buscar_edictos")
    assert repo._estado["eligiendo"] == sesion.EDICTOS_REENVIAR
    hablar(repo, "hola", explicito=False)
    assert repo._estado.get("eligiendo") is None


def test_el_boton_del_adaptador_manda_el_comando_y_lo_reconoce_el_parser(monkeypatch):
    """Las dos puntas: el botón que se dibuja y la forma que llega al núcleo.

    El adaptador lee el estado por su cuenta (`bot_repo`), así que se le pasa el
    mismo repositorio con el que habló el núcleo: si se le diera otro, el test
    verificaría un estado que nadie escribió."""
    from telegram import adaptador
    repo = RepoConResultado(seguimiento=SEGUIMIENTO, busquedas=SIN_CUPO)
    hablar(repo, "buscar_edictos")
    monkeypatch.setattr(adaptador, "bot_repo", repo)
    botones = adaptador.botones_pendientes(dobles.ConexionFalsa(), 1)
    assert botones == [[{"text": textos.BOTON_EDICTOS_VER_DE_NUEVO,
                         "callback_data": "BUSCAR_EDICTOS REENVIAR"}]]
    cmd = comandos.parsear(adaptador.normalizar_comando("BUSCAR_EDICTOS REENVIAR"))
    assert (cmd.nombre, cmd.argumento) == (comandos.BUSCAR_EDICTOS, "REENVIAR")


# --- LA WEB: el enlace vencido, el borrado y el tope --------------------------
#
# LOS TRES CASOS QUE ANTES DECÍAN LO MISMO (pedido del responsable, B266): el
# vencido a los 30 días, el inválido porque el nombre se borró, y el tope de
# aperturas. Cada uno tiene que decir qué pasó Y qué se puede hacer.

class RepoWeb:
    """Lo mínimo que las rutas de edictos le piden al repositorio."""

    def __init__(self, fila=None, reenviado=True, hecho=False):
        self.fila, self._reenviado, self._hecho = fila, reenviado, hecho
        self.reenviados, self.apagados = [], []

    def edicto_token(self, conn, token):
        return self.fila

    def resolver_edicto(self, conn, token):
        return self.fila

    def rastreo_edictos_hecho(self, conn, seg_id):
        return self._hecho

    def busqueda_sin_vigilar(self, conn, aviso_id):
        return None

    def apagar_edictos(self, conn, usuario_id, seg_id):
        self.apagados.append((usuario_id, seg_id))

    def tipos_de_destino(self, conn, usuario_id):
        return {"telegram"}

    def reenviar_aviso_edictos(self, conn, aviso_id, tope):
        if not self._reenviado:
            return False
        self.reenviados.append((aviso_id, tope))
        return True


VENCIDO = {"token": "t", "usuario_id": 7, "aviso_id": 5,
           "vence_at": datetime.datetime(2020, 1, 1,
                                         tzinfo=datetime.timezone.utc),
           "usado_at": None, "motivo": "rastreo", "publicaciones": [1],
           "fechas": [datetime.date(2026, 9, 10)],
           "publicacion_desde": 1, "publicacion_hasta": 1,
           "paginas_desde": None, "paginas_hasta": None,
           # DE QUÉ NOMBRE ES EL AVISO (etapa 5): `resolver_edicto` lo trae siempre.
           "seguimiento_id": 11}


@pytest.fixture
def web(monkeypatch):
    from web import app as mod_app

    def armar(repo):
        monkeypatch.setattr(mod_app, "repo", repo)
        monkeypatch.setattr(mod_app.psycopg, "connect",
                            lambda *a, **k: dobles.ConexionFalsa())
        app = mod_app.crear_app(dsn="postgresql://inventada/expe_test")
        app.config["TESTING"] = True
        return app.test_client()
    return armar


def test_el_enlace_vencido_ofrece_uno_nuevo_con_el_mecanismo_de_expedientes(web):
    """Reusa la página de confirmar y un POST, igual que el enlace de
    expedientes: el GET no manda nada."""
    repo = RepoWeb(VENCIDO)
    r = web(repo).get("/e/tok")
    assert r.status_code == 410
    html = r.get_data(as_text=True)
    assert textos.EDICTOS_ENLACE_VENCIDO_BOTON in html
    assert 'action="/e/tok/nuevo"' in html
    assert repo.reenviados == [], "el GET no puede mandar nada"


def test_el_texto_del_vencido_dice_cuanto_duro_y_que_podemos_mandar_otro(web):
    """Decía «los enlaces vencen después de unos días» y ahí terminaba."""
    html = web(RepoWeb(VENCIDO)).get("/e/tok").get_data(as_text=True)
    assert f"{politicas.TOKEN_VISTA_DIAS} días" in html


def test_el_post_vuelve_a_encolar_el_aviso_y_no_muestra_el_enlace(web):
    """R8, medida 2: el resultado llega por el canal verificado, nunca por esta
    pantalla."""
    repo = RepoWeb(VENCIDO)
    r = web(repo).post("/e/tok/nuevo")
    assert r.status_code == 200
    assert repo.reenviados == [(5, politicas.MAX_REENVIOS_ENLACE_EDICTOS)]
    html = r.get_data(as_text=True)
    assert "/e/" not in html.split("<body")[-1].replace('action="/e/tok/nuevo"', "")


def test_el_post_con_el_tope_alcanzado_lo_dice(web):
    r = web(RepoWeb(VENCIDO, reenviado=False)).post("/e/tok/nuevo")
    assert r.status_code == 429
    assert textos.EDICTOS_ENLACE_NUEVO_TOPE.split("\n")[0] in r.get_data(as_text=True)


def test_el_enlace_que_no_existe_nombra_LAS_DOS_causas(web):
    """Con la fila borrada no se pueden distinguir, así que el texto **cubre** las
    dos sin afirmar ninguna (14.5): el enlace incompleto y el borrado.

    **LA REDACCIÓN CAMBIÓ EL 06/10/2026** (B317, decisión del responsable: «me
    parece de excesiva explicación»), y lo que se verifica es la PROPIEDAD y no
    las palabras viejas: ya no se ENUMERAN las causas —eso era la lista con
    viñetas que se sacó— pero las dos siguen cubiertas, una por lo que hay que
    hacer y la otra por lo que pudo pasar.

    **Y NO SUPONE CUÁL DE LOS DOS CAMINOS FUE:** decía «el nombre que
    buscábamos», y por el camino del expediente (B269) no hay ningún nombre.
    """
    r = web(RepoWeb(None)).get("/e/tok")
    assert r.status_code == 404
    html = r.get_data(as_text=True)
    assert "de nuevo" in html, "qué hacer: abrirlo desde el mensaje que llegó"
    assert "borraste" in html.lower(), "y la otra causa, sin afirmarla"
    assert "nombre que buscábamos" not in html, (
        "por el camino del expediente no hay ningún nombre")
    assert textos.LINK_INVALIDO.split("\n")[0] not in html, "no es el genérico"


def test_la_confirmacion_de_borrar_el_nombre_en_la_web_dice_las_DOS_perdidas(web):
    """En el bot lo dice desde B224. Faltaba de este lado, que es el lado donde
    la persona no tiene un bot para preguntar."""
    con = web(RepoWeb(VENCIDO, hecho=True)).get("/e/tok/apagar").get_data(as_text=True)
    assert textos.EDICTOS_APAGAR_WEB_BUSCAR_DE_NUEVO in con
    sin = web(RepoWeb(VENCIDO, hecho=False)).get("/e/tok/apagar").get_data(as_text=True)
    assert textos.EDICTOS_APAGAR_WEB_BUSCAR_DE_NUEVO not in sin, \
        "sin búsqueda hecha sería falso"


def test_el_tope_por_enlace_no_dice_que_el_problema_es_la_conexion(web):
    """Los dos topes daban el mismo texto, y son dos cosas distintas: el del
    enlace no se arregla cambiando de conexión, y el enlace sigue sirviendo."""
    cliente = web(RepoWeb(VENCIDO))
    from web import app as mod_app
    for _ in range(mod_app.APERTURAS_POR_TOKEN + 1):
        r = cliente.get("/e/tok")
    assert r.status_code == 429
    assert textos.DEMASIADAS_APERTURAS.split("\n")[0] in r.get_data(as_text=True)
