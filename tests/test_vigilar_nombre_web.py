"""Buscar un nombre desde el enlace de un expediente (B186-a, 13/10/2026).

Quien ya sigue un expediente abre su enlace y busca un nombre sin pasar por el
correo: el token de vista dice de quién es y el canal está probado. DETRÁS DE
LAS DOS PUERTAS del alta web de edictos, que en producción están apagadas.
"""

import datetime

import pytest

import politicas
from tests._base_css import con_hojas
import textos
from bot import sesion as bot_sesion

AHORA = datetime.datetime.now(datetime.timezone.utc)
FILA = {"token": "tok", "tipo": "vista", "usuario_id": 7, "suscripcion_id": 3,
        "vence_at": AHORA + datetime.timedelta(days=10), "usado_at": None,
        "envio_id": None}


@pytest.fixture
def web(monkeypatch):
    from web import app as mod_app
    import dobles

    estado = {"fila": dict(FILA), "seguimiento": None, "activados": [],
              "apagados": [], "resultado": bot_sesion.ACTIVADO,
              "cuantos": 0, "buscados": [], "tipos": {"telegram"}}

    class Repo:
        def resolver(self, conn, token, tipo):
            return estado["fila"] if token == "tok" else None

        def tipos_de_destino(self, conn, usuario_id):
            return estado["tipos"]

    monkeypatch.setattr(mod_app, "repo", Repo())
    monkeypatch.setattr(mod_app.psycopg, "connect",
                        lambda *a, **k: dobles.ConexionFalsa())
    monkeypatch.setattr(mod_app.bot_repo, "seguimiento_edictos",
                        lambda conn, uid: estado["seguimiento"])
    # LA FIRMA DEL REAL, QUE PIDE EL `seg_id` (B186-a): el doble lo tomaba con
    # dos argumentos, así que tapaba un `TypeError` de la ruta de apagar.
    monkeypatch.setattr(mod_app.bot_repo, "token_de_cuenta",
                        lambda conn, uid, vence, minimo_dias=0: "tcuenta")
    monkeypatch.setattr(mod_app.bot_repo, "apagar_edictos",
                        lambda conn, uid, seg_id: estado["apagados"].append(
                            (uid, seg_id)))
    monkeypatch.setattr(mod_app.bot_repo, "cuantos_nombres_vigilados",
                        lambda conn, uid: estado["cuantos"], raising=False)
    # LA LISTA Y LA FICHA DE UNO, con la firma del real (14.3). `nombres_vigilados`
    # NO devuelve el nombre, y eso es R8: la lista muestra el alias.
    monkeypatch.setattr(mod_app.bot_repo, "nombres_vigilados",
                        lambda conn, uid: estado["buscados"], raising=False)
    monkeypatch.setattr(
        mod_app.bot_repo, "nombre_vigilado",
        lambda conn, uid, seg_id: next(
            (v for v in estado["buscados"] if v["id"] == seg_id), None),
        raising=False)

    def activar(conn, repo, uid, apellidos, nombres, alias=None):
        # LA FIRMA ES LA DEL REAL, `alias` INCLUIDO (14.3: mirar la firma en vez
        # de suponerla). La web todavía no lo pregunta —entra en la revisión de
        # la etapa 5— y el doble lo anota para que el día que lo pase se vea.
        estado["activados"].append((uid, apellidos, nombres, alias))
        return estado["resultado"]
    monkeypatch.setattr(mod_app.bot_sesion, "edictos_activar", activar)

    def cliente(abiertas=True):
        monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", abiertas)
        monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", abiertas)
        app = mod_app.crear_app(dsn="postgresql://inventada/expe_test")
        app.config["TESTING"] = True
        return app.test_client()
    return cliente, estado


def test_con_las_puertas_cerradas_no_existe(web):
    c, _ = web
    c = c(abiertas=False)
    assert c.get("/v/tok/buscar-nombre").status_code == 404
    assert c.post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria"}).status_code == 404


def test_el_GET_muestra_el_formulario_y_no_guarda(web):
    c, estado = web
    r = c(True).get("/v/tok/buscar-nombre")
    assert r.status_code == 200
    assert b'name="apellidos"' in r.data and b'name="nombres"' in r.data
    assert estado["activados"] == []


def test_un_token_que_no_existe_es_enlace_invalido(web):
    c, _ = web
    assert c(True).get("/v/otro/buscar-nombre").status_code == 404


def test_la_confirmacion_muestra_el_nombre_y_no_guarda_nada(web):
    c, estado = web
    r = c(True).post("/v/tok/buscar-nombre", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria"})
    assert r.status_code == 200
    assert "Maria Ejemplo Inventado".encode() in r.data
    assert estado["activados"] == [], "el nombre se ve antes de guardar (R8)"


def test_sin_nombre_vuelve_al_formulario(web):
    c, estado = web
    r = c(True).post("/v/tok/buscar-nombre", data={"apellidos": "", "nombres": "Maria"})
    assert r.status_code == 400
    assert estado["activados"] == []


def test_confirmar_activa_al_usuario_del_token_CON_SU_ALIAS(web):
    """EL ALIAS LO PREGUNTA LA WEB desde la revisión de la etapa 5 (14/10/2026).
    Antes iba en `None` y la fila tomaba el automático: con dos nombres el aviso
    los distingue por el alias, así que un «nombre 2» puesto por el sistema es
    peor que uno que la persona eligió."""
    c, estado = web
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    assert r.status_code == 200
    assert estado["activados"] == [(7, "Ejemplo Inventado", "Maria", "mamá")]
    assert textos.EDICTOS_WEB_VIGILAR_PARA_DEJAR.encode() in r.data.replace(
        b"&#39;", b"'")


@pytest.mark.parametrize("estado_final,frase", [
    (bot_sesion.ACTIVADO_SIN_ARCHIVO, "Todavía no tenemos las publicaciones"),
    (bot_sesion.ACTIVADO_DEMORADO, "puede demorar"),
])
def test_cada_estado_dice_lo_suyo_y_siempre_la_salida(web, estado_final, frase):
    c, estado = web
    estado["resultado"] = estado_final
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    cuerpo = r.data.decode()
    assert frase in cuerpo
    assert "dejar de buscarlo" in cuerpo, "la salida va en todos los estados"


def test_con_un_nombre_ya_vigilado_se_suma_el_segundo(web):
    """«buscar nuevo nombre» decía que sí y no guardaba nada: una guarda vieja de «ya hay un nombre»
    devolvía a la lista. Hay lugar para dos."""
    c, estado = web
    estado["seguimiento"] = {"apellidos": "Otro Inventado", "nombres": "Ana"}
    estado["cuantos"] = 1
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    assert r.status_code == 200
    assert estado["activados"] == [(7, "Ejemplo Inventado", "Maria", "mamá")]


def test_el_mismo_nombre_dos_veces_vuelve_a_la_lista_sin_duplicar(web):
    c, estado = web
    estado["cuantos"] = 1
    estado["resultado"] = bot_sesion.ACTIVADO_YA_VIGILADO
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    assert r.status_code == 303 and r.headers["Location"].endswith("/v/tok/buscar-nombre")


def test_el_GET_con_nombres_vigilados_muestra_LA_LISTA_por_alias(web):
    """REVISIÓN DE LA ETAPA 5 (14/10/2026): la lista, como la del bot.

    **MUESTRA EL ALIAS Y NUNCA EL NOMBRE** (R8): `nombres_vigilados` no devuelve
    el nombre justamente para que ninguna pantalla pueda mostrarlo por descuido,
    y acá se verifica que la página no lo imprima."""
    c, estado = web
    estado["buscados"] = [
        {"id": 11, "alias": "mamá", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "solo_busqueda": False},
        {"id": 12, "alias": "yo", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "solo_busqueda": False}]
    estado["cuantos"] = 2
    r = c(True).get("/v/tok/buscar-nombre")
    cuerpo = r.get_data(as_text=True)
    assert "mamá" in cuerpo and "yo" in cuerpo
    assert f">{textos.BOTON_EDICTOS_DEJAR}<" in cuerpo, "una salida por nombre"
    assert cuerpo.count('name="id"') == 2, "cada botón lleva SU nombre"
    assert estado["apagados"] == [], "un GET nunca apaga"
    # CON EL TOPE ALCANZADO NO SE OFRECE AGREGAR: el botón que no puede cumplir
    # es la falla de 14.5, y en su lugar va el texto del tope, el del bot.
    assert textos.BOTON_EDICTOS_VIGILAR_OTRO not in cuerpo


def test_con_lugar_la_lista_ofrece_vigilar_otro_nombre(web):
    c, estado = web
    estado["buscados"] = [{"id": 11, "alias": "mamá", "rastreo_pedido_at": None,
                            "rastreo_hecho_at": None, "solo_busqueda": False}]
    estado["cuantos"] = 1
    cuerpo = c(True).get("/v/tok/buscar-nombre").get_data(as_text=True)
    assert textos.BOTON_EDICTOS_VIGILAR_OTRO in cuerpo
    # Y ESE BOTÓN LLEVA AL FORMULARIO, con la lista detrás
    otro = c(True).get("/v/tok/buscar-nombre?otro=1").get_data(as_text=True)
    assert textos.EDICTOS_WEB_APELLIDOS in otro


def test_con_el_tope_alcanzado_la_direccion_del_formulario_no_lo_abre(web):
    """Un botón es un mensaje congelado y una URL todavía más (14.6): escribir
    `?otro=1` a mano no puede saltear el tope que el botón respeta."""
    c, estado = web
    estado["buscados"] = [
        {"id": 11, "alias": "a", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "solo_busqueda": False},
        {"id": 12, "alias": "b", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "solo_busqueda": False}]
    cuerpo = c(True).get("/v/tok/buscar-nombre?otro=1").get_data(as_text=True)
    assert textos.EDICTOS_WEB_APELLIDOS not in cuerpo


def test_el_POST_de_apagar_apaga_ESE_nombre_y_no_otro(web):
    """POR NOMBRE Y NO «EL DE LA CUENTA» (B186-a): con dos nombres, «el de la
    cuenta» no existe. Y la ruta llamaba a `apagar_edictos` con dos argumentos
    donde el real pide tres, o sea reventaba: lo tapaba un doble con la firma
    vieja (14.3)."""
    c, estado = web
    estado["buscados"] = [
        {"id": 11, "alias": "mamá", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "solo_busqueda": False},
        {"id": 12, "alias": "yo", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "solo_busqueda": False}]
    r = c(True).post("/v/tok/buscar-nombre/apagar", data={"id": "12"})
    assert r.status_code == 200
    assert estado["apagados"] == [(7, 12)], "el que la persona eligió"


def test_un_id_que_no_es_de_la_cuenta_no_borra_nada(web):
    """EL ID VIENE DEL CLIENTE (sección 7): `nombre_vigilado` filtra por cuenta,
    igual que el bot con el `callback_data`. Sin eso, un id ajeno borraría el
    nombre de otra persona."""
    c, estado = web
    estado["buscados"] = [{"id": 11, "alias": "mamá", "rastreo_pedido_at": None,
                            "rastreo_hecho_at": None, "solo_busqueda": False}]
    r = c(True).post("/v/tok/buscar-nombre/apagar", data={"id": "999"})
    assert estado["apagados"] == [], "un id ajeno no borra nada"
    assert r.status_code == 303, "vuelve a la lista en vez de decir que existe"


def test_apagar_sin_id_no_borra_nada(web):
    """Un POST sin el campo —una pestaña vieja de la pantalla de un solo
    nombre— no puede elegir por la persona (14.6)."""
    c, estado = web
    estado["buscados"] = [{"id": 11, "alias": "mamá", "rastreo_pedido_at": None,
                            "rastreo_hecho_at": None, "solo_busqueda": False}]
    assert c(True).post("/v/tok/buscar-nombre/apagar").status_code == 303
    assert estado["apagados"] == []


def test_el_enlace_vencido_ofrece_uno_nuevo(web):
    c, estado = web
    estado["fila"]["vence_at"] = AHORA - datetime.timedelta(days=1)
    assert c(True).get("/v/tok/buscar-nombre").status_code == 410



def test_los_homonimos_salen_una_sola_vez_con_la_variante_de_los_apellidos(web):
    """13/10/2026 (segunda pasada de /buscar): UN párrafo, no dos seguidos. Con un
    apellido sale la variante de un apellido; con dos, la común."""
    c, _ = web
    c = c(True)
    un = c.post("/v/tok/buscar-nombre", data={"apellidos": "Fuente", "nombres": "Juan"}
                ).get_data(as_text=True)
    dos = c.post("/v/tok/buscar-nombre", data={"apellidos": "Rodríguez Silva",
                                         "nombres": "María"}).get_data(as_text=True)
    plano = lambda t: " ".join(t.replace("<", " <").split())
    assert textos.EDICTOS_HOMONIMOS_UN_APELLIDO in plano(un)
    assert textos.EDICTOS_HOMONIMOS not in plano(un), "salen los dos seguidos"
    assert textos.EDICTOS_HOMONIMOS in plano(dos)
    assert textos.EDICTOS_HOMONIMOS_UN_APELLIDO not in plano(dos)


def test_el_boton_de_confirmar_es_el_de_telegram_y_va_separado_del_texto(web):
    """13/10/2026: «Sí, buscalo» en los dos canales (una palabra por concepto,
    B313), y 16 px entre el último párrafo y el botón: `p:last-child` no lleva
    margen, así que sin la regla el botón queda pegado al texto."""
    c, _ = web
    r = c(True).post("/v/tok/buscar-nombre", data={"apellidos": "Fuente", "nombres": "Juan"})
    cuerpo = r.get_data(as_text=True)
    assert f">{textos.BOTON_EDICTOS_ACTIVAR}<" in cuerpo
    assert textos.EDICTOS_WEB_CONFIRMAR_BOTON == textos.BOTON_EDICTOS_ACTIVAR
    css = con_hojas(c(True), c(True).get("/v/tok/buscar-nombre").get_data(as_text=True))
    assert ".entrada + form { margin-top: var(--e-4); }" in css


def test_con_el_tope_de_nombres_la_pagina_NO_activa_uno_mas(web):
    """TERCERA PUERTA AL MISMO `activar_edictos`, y la guarda estaba en las otras
    dos: el bot (`sesion`) y el alta web (`web/alta.py`, con su motivo escrito).
    Acá faltaba. Es 14.2: el arreglo entró por el camino que dio el síntoma y el
    tercero no lo dio porque nadie lo recorrió.

    Y NO LO TAPABA `_nombre_vigilado`: `seguimiento_edictos` **devuelve None con
    varias filas** (etapa 5), así que con dos nombres la página se comporta como
    si no hubiera ninguno."""
    c, estado = web
    estado["cuantos"] = politicas.MAX_NOMBRES_VIGILADOS
    estado["seguimiento"] = None   # con dos filas, el repositorio devuelve None
    cliente = c()
    r = cliente.post("/v/tok/buscar-nombre/confirmar",
                     data={"apellidos": "Perez Gomez", "nombres": "Ana"})
    assert estado["activados"] == [], "activó un tercer nombre saltándose el tope"
    assert r.status_code == 409


def test_un_alias_que_no_sirve_vuelve_a_preguntar_y_no_activa(web):
    """LA MISMA VALIDACIÓN QUE EL BOT (14.4): un alias no puede ser un número ni
    una IUE ni repetir otro de la cuenta, y los textos son los mismos que el
    alias de un expediente, porque es el mismo hecho."""
    c, estado = web
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "2"})
    assert estado["activados"] == [], "con un alias que no sirve no se activa"
    assert r.status_code == 400
    # COMPARADO COMO SE LEE y no como está escrito: el texto trae el corte duro
    # del ancho del correo y `parrafos` lo junta (sección 6).
    assert "Ese nombre es solo un número" in r.get_data(as_text=True)


def test_un_alias_repetido_lo_dice_con_el_texto_del_bot(web):
    c, estado = web
    estado["buscados"] = [{"id": 11, "alias": "mamá", "rastreo_pedido_at": None,
                            "rastreo_hecho_at": None, "solo_busqueda": False}]
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    assert estado["activados"] == []
    assert textos.EDICTOS_ALIAS_REPETIDO in r.get_data(as_text=True)


def test_la_pantalla_del_nombre_a_la_vista_pregunta_el_alias(web):
    """EL ALIAS VA EN EL SEGUNDO PASO Y NO EN EL PRIMERO: lo que frena el error
    de tipeo es ver el nombre escrito (R8), y un campo más en ese paso lo tapa.
    Y la pregunta es LA MISMA constante que el bot."""
    c, _ = web
    cuerpo = c(True).post("/v/tok/buscar-nombre", data={
        "apellidos": "Fuente", "nombres": "Juan"}).get_data(as_text=True)
    assert textos.EDICTOS_PREGUNTA_ALIAS.split("\n")[0] in cuerpo
    assert 'name="alias"' in cuerpo
    # Y EL PRIMER PASO NO LO PIDE
    primero = c(True).get("/v/tok/buscar-nombre").get_data(as_text=True)
    assert 'name="alias"' not in primero


# --- B618 (2): la confirmación dice por qué canal se avisa y UNA sola forma de dejar de vigilar ---------

def _confirmar(web, tipos):
    c, estado = web
    estado["tipos"] = tipos
    return c(True).post("/v/tok/buscar-nombre", data={"apellidos": "Fuente", "nombres": "Juan"}).get_data(as_text=True)


def test_la_confirmacion_dice_el_canal_de_la_cuenta(web):
    assert "te vamos a avisar por Telegram cada vez" in _confirmar(web, {"telegram"})
    assert "te vamos a avisar por correo cada vez" in _confirmar(web, {"email"})


def test_ninguna_confirmacion_promete_los_dos_canales(web):
    """Telegram y el correo son cuentas separadas: ninguna tiene los dos destinos, y el texto no lo promete aunque la base trajera los dos."""
    r = _confirmar(web, {"email", "telegram"})
    assert "por Telegram y por correo" not in r
    assert "te vamos a avisar por Telegram cada vez" in r


def test_sin_canal_conocido_no_inventa_uno(web):
    cuerpo = _confirmar(web, set())
    assert "por el medio que elegiste al empezar" in cuerpo and "por correo cada vez" not in cuerpo


def test_la_confirmacion_dice_una_sola_forma_de_dejar_de_vigilar(web):
    cuerpo = _confirmar(web, {"telegram"})
    assert textos.EDICTOS_WEB_VIGILAR_PARA_DEJAR in cuerpo
    assert "enlace que va en cada aviso" not in cuerpo


# --- B618 (5): el mismo error asociado, `novalidate` y `foco.js` del alta -------------------------------

def test_el_error_de_vigilar_un_nombre_va_en_la_tarjeta_y_asociado_a_los_campos(web):
    c, _ = web
    r = c(True).post("/v/tok/buscar-nombre", data={"apellidos": "", "nombres": ""})
    cuerpo = r.get_data(as_text=True)
    assert r.status_code == 400 and "novalidate" in cuerpo and " required" not in cuerpo
    assert 'id="error-alta" role="alert"' in cuerpo and 'data-foco' in cuerpo
    assert cuerpo.count('aria-invalid="true" aria-describedby="error-alta"') == 2
    assert 'aria-required="true"' in cuerpo and '/static/foco.js' in cuerpo
    # y la tarjeta es el formulario: el error va ADENTRO
    assert cuerpo.index('<form method="post" action="/v/tok/buscar-nombre"') < cuerpo.index('id="error-alta"') < cuerpo.index("</form>")


def test_sin_error_el_formulario_no_marca_nada(web):
    c, _ = web
    cuerpo = c(True).get("/v/tok/buscar-nombre").get_data(as_text=True)
    cuerpo = cuerpo[cuerpo.index("<body"):]       # el CSS de la base nombra `aria-invalid`: se mira solo el cuerpo
    assert "aria-invalid" not in cuerpo and 'role="alert"' not in cuerpo and "novalidate" in cuerpo


def test_el_boton_enviar_del_alta_apunta_al_parrafo_que_dice_lo_que_pasa_despues():
    import pathlib
    h = (pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas" / "alta.html").read_text(encoding="utf-8")
    assert 'aria-describedby="despues-del-boton">{{ textos.ALTA_BOTON_PEDIR }}' in h
    assert '<p class="tenue" id="despues-del-boton">{{ textos.ALTA_DESPUES_DEL_BOTON }}</p>' in h
    assert h.index('id="despues-del-boton"') < h.index('aria-describedby="despues-del-boton"'), "B642 (7): la explicación va arriba del botón"


def test_la_pantalla_de_listo_vuelve_a_mi_cuenta(web):
    """al terminar de buscar un nombre, un botón al tablero (esa pantalla sale de un POST, no se comparte)."""
    c, estado = web
    r = c(True).post("/v/tok/buscar-nombre/confirmar", data={
        "apellidos": "Ejemplo Inventado", "nombres": "Maria", "alias": "mamá"})
    assert f'href="/m/tcuenta">{textos.CUENTA_VOLVER_A_MI_CUENTA}</a>' in r.get_data(as_text=True)
    # La página que se abre con GET (compartible) no lleva el enlace a la cuenta.
    assert "/m/tcuenta" not in c(True).get("/v/tok/buscar-nombre").get_data(as_text=True)
