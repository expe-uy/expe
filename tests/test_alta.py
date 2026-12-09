"""
Alta web: el canal de entrada de la fase email.

Lo que más importa, en este orden:

- que nada se escriba en las tablas reales hasta que el mail esté verificado:
  si no, cualquiera podría ocupar la casilla de otro;
- y que nada se le pregunte al Poder Judicial hasta entonces (sección 8,
  "Contra la automatización"): si no, un programa usa nuestro servidor para
  recorrer números de expediente.
"""

import re
from datetime import datetime, timedelta

import pytest

import dobles
import politicas
import textos
from worker import reglas
from sender import transporte
from web import alta as mod_alta
from web import app as mod_app

AHORA = datetime.now(politicas.TZ)
IUE = "999-99999/2099"
# "desde" es la hora en que se armó el formulario; cero es hace mucho, o sea
# una persona que se tomó su tiempo (ver `_parece_programa`).
DATOS = {"email": "a@b.uy", "iue": IUE, "desde": "0"}
OK = "DATOS DEL EXPEDIENTE"


class RepoFalso:
    def __init__(self, pendiente=None, vigente=False, usuario=None):
        self._pendiente = pendiente
        self._vigente = vigente
        self._usuario = usuario
        self.escrito = []

    def hay_pendiente_vigente(self, conn, email, ahora): return self._vigente

    def borrar_altas_vencidas(self, conn, corte):
        self.escrito.append(("barrer",))
        return 0

    def crear_alta_pendiente(self, conn, token, email, iue, vence_at):
        self.escrito.append(("pendiente", email, iue))

    def crear_alta_pendiente_edictos(self, conn, token, email, apellidos,
                                     nombres, vence_at):
        self.escrito.append(("pendiente_edictos", email, apellidos, nombres))
    def alta_pendiente(self, conn, token): return self._pendiente
    def borrar_alta_pendiente(self, conn, token):
        self.escrito.append(("borrar_pendiente", token))
    def marcar_alta_usada(self, conn, token):
        self.escrito.append(("alta_usada", token))
    def actualizar_iue_pendiente(self, conn, token, iue):
        self.escrito.append(("iue_pendiente", iue))
    def usuario_de_email(self, conn, email): return self._usuario
    def crear_usuario_con_email(self, conn, email):
        self.escrito.append(("usuario", email)); return 1
    def verificar_email(self, conn, email):
        self.escrito.append(("verificar", email))

    # El correo de bienvenida (B33): el doble anota a quién se encoló, para
    # poder exigir que salga y que no salga cuando no corresponde.
    def destinos_verificados(self, conn, suscripcion_id):
        return [{"id": 7}]

    def encolar_bienvenida(self, conn, suscripcion_id, destino_id, fecha_lote):
        self.escrito.append(("bienvenida", suscripcion_id, destino_id))
        return 777   # el real devuelve el id del envío (B257)


class BotRepoFalso:
    def __init__(self, falla=None, activas=(), nombres_vigilados=0):
        self._falla = falla
        self._activas = list(activas)
        self._nombres = nombres_vigilados
        self.altas = []

    # LA CUENTA DE NOMBRES VIGILADOS (etapa 5 de B269), con la firma del real.
    def cuantos_nombres_vigilados(self, conn, usuario_id):
        return self._nombres

    # B1123: el «sí» mira si la cuenta ya tiene ese nombre; con la firma del real.
    def nombres_vigilados(self, conn, usuario_id):
        return []

    # B1130: el «listo» no dice «no apareció» sin las publicaciones enteras; con la firma del real.
    def ventana_edictos_cubierta(self, conn, hoy):
        return True

    def suscripciones(self, conn, usuario_id):
        return list(self._activas)

    def por_alias(self, conn, usuario_id, alias):
        return next((s for s in self._activas if (s.get("alias") or "").lower() == alias.lower()), None)

    # B515: el token de vista que la pantalla «Listo» ofrece; con la firma del real.
    def token_de_vista(self, conn, suscripcion_id, vence_at, minimo_dias=0):
        self.altas.append(("token_de_vista", suscripcion_id))
        return "vistaprueba%d" % suscripcion_id

    def alta(self, conn, usuario_id, iue, iue_original, sede, optin_texto,
             ultimo_mov_at=None, movimientos=None, alias=None):
        if self._falla:
            raise self._falla
        # Lo que el alta consultó, para poder exigir que se guarde (B29).
        self.altas.append((usuario_id, iue, optin_texto, sede, movimientos))
        self.alias_elegido = alias
        nueva = {"id": 1, "alias": alias or "Expediente 1"}
        # El real la deja visible en `suscripciones` enseguida.
        self._activas.append(nueva)
        return nueva

    def activar_edictos(self, conn, usuario_id, apellidos, nombres,
                        con_rastreo, solo_busqueda=False, alias=None):
        self.altas.append(("edictos", usuario_id, apellidos, nombres,
                           con_rastreo, solo_busqueda))
        # DEVUELVE EL ID DE LA FILA desde la etapa 5, como el real.
        return 11


def pendiente(**cambios):
    base = {"token": "tok", "email": "a@b.uy", "iue": IUE,
            "apellidos": None, "nombres": None,
            "vence_at": AHORA + timedelta(hours=5)}
    base.update(cambios)
    return base


def pendiente_edictos(**cambios):
    """El alta de edictos por web: `iue` nulo y el nombre en su lugar, que es
    la forma que el `check` de la migración 023 admite."""
    return pendiente(iue=None, apellidos="Inventado Ejemplo",
                     nombres="Ana", **cambios)


@pytest.fixture(autouse=True)
def _formulario_por_correo(monkeypatch):
    """Estos tests miran el formulario por correo: con el bot público prendido y el alta por web apagada, la página es la
    de Telegram. Corre antes del cuerpo de cada test, así que el que fija otra combinación (o la importa con `montar`)
    manda."""
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)


@pytest.fixture
def montar(monkeypatch):
    def _montar(repo=None, bot_repo=None, estado=OK, caratula=None):
        repo = repo or RepoFalso()
        bot_repo = bot_repo or BotRepoFalso()
        monkeypatch.setattr(mod_alta, "repo", repo)
        monkeypatch.setattr(mod_alta, "bot_repo", bot_repo)
        monkeypatch.setattr(mod_app, "repo", repo)
        # B257: la bienvenida se despacha en el acto. Acá se anota qué se pidió
        # despachar; el despacho de verdad se prueba contra la base.
        repo.despachados = []
        monkeypatch.setattr(
            mod_app.sender_envio, "despachar_ahora",
            lambda conn, envio_id, transportes, base_url, remitente:
                repo.despachados.append((envio_id, sorted(transportes))))
        conexiones = []

        def connect_falso(*a, **k):
            c = dobles.ConexionFalsa()
            conexiones.append(c)
            return c

        monkeypatch.setattr(mod_app.psycopg, "connect", connect_falso)
        # las métricas y los topes no pasan por el repositorio: se escriben
        # por la conexión, así que los tests las miran ahí
        repo.conexiones = conexiones
        # CADA CONSULTA AL PJ QUEDA ANOTADA: lo que se prueba acá es cuándo se
        # consulta, no solo qué se muestra.
        repo.consultas = []

        def consultar_iue(s, u, iue, timeout=None):
            repo.consultas.append(iue)
            respuesta = {"estado": estado, "iue_consultada": iue,
                         "movimientos": [{"fecha": "03/09/2026",
                                          "tipo": "Decreto",
                                          "sede": "Jdo.Ldo. Ejemplo 2ºT"}]}
            if caratula:
                respuesta["caratula"] = caratula
            return respuesta

        monkeypatch.setattr(mod_alta.pj, "consultar_iue", consultar_iue)
        transp = transporte.TransporteFalso()
        app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(),
                                transporte=transp, remitente="avisos@ej.uy",
                                base_url="https://ej.uy")
        app.config["TESTING"] = True
        return app.test_client(), repo, bot_repo, transp
    return _montar


def _plano(texto):
    return " ".join(texto.split()).lower()


# --- el formulario: pide dirección y número, y NO consulta ------------------

def formulario(cliente):
    """El HTML del formulario, por donde se sigue sirviendo.

    `/alta` REDIRIGE A LA PORTADA DESDE EL 20/09/2026 (B198, decisión del
    responsable): la web se paró como puerta de entrada, así que el GET ya no
    lo muestra. La plantilla sigue viva porque el POST con error la devuelve, y
    estos tests la miran por ahí en vez de desaparecer: el día que la web
    vuelva a ser puerta (sección 16, paso 3), la cobertura tiene que estar.
    """
    r = cliente.post("/alta", data={"email": "sin-arroba", "iue": IUE})
    assert r.status_code == 400, "el POST con error devuelve el formulario"
    return r.get_data(as_text=True)


@pytest.mark.usefixtures("llaves_apagadas")
def test_alta_manda_a_la_portada_y_la_verificacion_sigue_viva(montar):
    """B198, 20/09/2026. Lo que se para es la PUERTA, no el flujo: los correos
    de verificación ya mandados tienen que seguir funcionando."""
    cliente, *_ = montar()
    r = cliente.get("/alta")
    assert r.status_code == 303 and r.headers["Location"] == "/"
    # Un token que no existe da 404, no una redirección: la ruta sigue ahí.
    # 410 y no 404: la ruta existe y contesta que ese pedido ya no está.
    assert cliente.get("/alta/verificar/no-existe").status_code == 410


def test_con_la_puerta_prendida_el_formulario_del_alta_SE_SIRVE(
        montar, monkeypatch):
    """B186, 03/10/2026. El redirect del GET estaba escrito duro, así que con la
    puerta prendida en el banco la portada ofrecía «Seguí un expediente» y el
    botón volvía a la portada: un botón que no puede cumplir lo que dice (14.5),
    y la puerta de expedientes no se podía mirar en ningún lado.
    """
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    cliente, *_ = montar()
    r = cliente.get("/alta")
    assert r.status_code == 200, "con la puerta prendida, el formulario sale"
    cuerpo = r.get_data(as_text=True)
    assert 'name="iue"' in cuerpo and 'name="email"' in cuerpo
    # Y el campo trampa sigue estando: lo pone el context processor, así que
    # este camino no se saltea ninguna defensa del POST.
    assert 'name="desde"' in cuerpo


def test_el_formulario_pide_mail_y_expediente(montar):
    cliente, *_ = montar()
    html = formulario(cliente)
    assert dobles.en_html(textos.ALTA_CAMPO_EMAIL, html) and textos.ALTA_CAMPO_IUE in html
    assert dobles.en_html(textos.ALTA_BOTON_PEDIR, html)


def test_mail_mal_escrito(montar):
    cliente, repo, *_ = montar()
    r = cliente.post("/alta", data={"email": "sin-arroba", "iue": IUE})
    assert r.status_code == 400
    assert dobles.en_html(textos.ALTA_EMAIL_SIN_ARROBA, r.get_data(as_text=True))
    assert repo.escrito == [] and repo.consultas == []


def test_iue_mal_formada_usa_la_regla_del_bot_y_el_texto_de_la_web(montar):
    """La regla de formato sale del núcleo, no se reimplementa acá; el texto es el de la web, que dice de qué partes se
    arma el número (B935)."""
    cliente, *_ = montar()
    r = cliente.post("/alta", data={"email": "a@b.uy", "iue": "999-99999/99"})
    html = re.sub(r"</?span[^>]*>", "", r.get_data(as_text=True))   # el ejemplo va en un span que no se corta
    assert dobles.en_html(textos.ALTA_IUE_MAL_FORMADA, html)
    assert not dobles.en_html(textos.BOT_IUE_MAL_FORMADA, html)


def test_el_formulario_con_dos_iues_pide_una_sola(montar):
    cliente, *_ = montar()
    r = cliente.post("/alta", data={"email": "a@b.uy",
                                    "iue": "999-99999/2099 y 02-88888/2088"})
    assert dobles.en_html(textos.BOT_IUE_AMBIGUA, r.get_data(as_text=True))


def test_el_formulario_acepta_una_iue_pegada_con_texto(montar):
    cliente, repo, *_ = montar()
    r = cliente.post("/alta", data={"email": "a@b.uy", "desde": "0",
                                    "iue": "Expediente 999 - 99999 / 2099"})
    assert dobles.en_html(textos.ALTA_PEDIDA_TITULO, r.get_data(as_text=True))
    assert ("pendiente", "a@b.uy", IUE) in repo.escrito


def test_el_pedido_no_le_pregunta_nada_al_poder_judicial(montar):
    """LA PUERTA DE ATRÁS QUE SE CIERRA (sección 8).

    El formulario consultaba al PJ con cada número, antes de pedir nada: un
    programa podía recorrer números de expediente usando nuestro servidor y
    ver sede, fecha y principio de carátula de cada uno. Ahora el formulario
    no consulta, y la pantalla no puede mostrar nada del expediente porque no
    lo buscó.
    """
    cliente, repo, *_ = montar()
    r = cliente.post("/alta", data=DATOS)
    html = r.get_data(as_text=True)
    assert dobles.en_html(textos.ALTA_PEDIDA_TITULO, html)
    assert repo.consultas == []
    assert "Jdo.Ldo. Ejemplo" not in html


def test_la_pantalla_muestra_la_direccion_y_como_corregirla(montar):
    """B69: NO HABÍA SALIDA SI LA DIRECCIÓN ESTABA MAL. El único botón volvía al
    inicio, y quien se equivocó al tipear se enteraba al vencer el enlace.

    Ver la dirección escrita no revela nada —es lo que acaba de poner— y es lo
    único que le permite darse cuenta. Y cargarla de nuevo funciona: el pedido
    pendiente bloquea la dirección que se escribió, no la correcta.
    """
    cliente, *_ = montar()
    html = cliente.post("/alta", data=DATOS).get_data(as_text=True)
    assert "a@b.uy" in html, "la dirección a la que mandamos, a la vista"
    assert "mal escrita" in _plano(html), "y qué hacer si no es la suya"


def test_el_mail_y_la_pantalla_dicen_que_todavia_no_buscamos(montar):
    """Si la persona cree que el expediente ya está encontrado, el "no lo
    encontramos" después del clic se lee como que fallamos nosotros."""
    cliente, _, _, transp = montar()
    r = cliente.post("/alta", data=DATOS)
    assert "todavía no empezamos a buscar el expediente" in _plano(r.get_data(as_text=True))
    cuerpo = _plano(transp.enviados[0].get_content())
    # B651 (el responsable, 10/11/2026): el correo lleva SU texto, palabra por palabra; ya no dice «todavía no buscamos», «alguien pidió» ni «no somos el Poder Judicial».
    assert cuerpo.startswith("hola, somos expe.") and "confirmá tu dirección acá:" in cuerpo
    assert "si vos no iniciaste la solicitud, ignorá este mensaje." in cuerpo
    assert cuerpo.endswith("muchas gracias, expe expe.com.uy")   # B651: la firma en tres líneas (la maqueta)
    assert "alguien pidió" not in cuerpo and "1-12345/2025" not in cuerpo   # R1: ni el número ni nada del expediente


# --- el pedido de verificación ----------------------------------------------

def test_el_pedido_manda_el_mail_y_no_toca_las_tablas_reales(montar):
    cliente, repo, bot_repo, transp = montar()
    r = cliente.post("/alta", data=DATOS)
    assert dobles.en_html(textos.ALTA_PEDIDA_TITULO, r.get_data(as_text=True))
    assert [e[0] for e in repo.escrito] == ["barrer", "pendiente"]
    assert "altas_pedidas" in dobles.contadas(repo.conexiones[-1])
    assert bot_repo.altas == []                      # sin suscripción todavía
    assert ("usuario", "a@b.uy") not in repo.escrito  # sin usuario todavía
    assert len(transp.enviados) == 1
    assert "/alta/verificar/" in transp.enviados[0].get_content()


def test_el_mail_de_verificacion_le_dice_a_quien_no_pidio_nada_que_no_haga_nada(montar):
    cliente, _, _, transp = montar()
    cliente.post("/alta", data=DATOS)
    assert "Si vos no iniciaste la solicitud, ignorá este mensaje." in transp.enviados[0].get_content()   # B651


def test_un_solo_pendiente_vigente_por_direccion(montar):
    """Sin esto, alguien manda 200 altas contra la misma casilla y son 200
    mails de verificación, que es acoso igual aunque no se confirme ninguno."""
    cliente, repo, _, transp = montar(repo=RepoFalso(vigente=True))
    r = cliente.post("/alta", data=DATOS)
    assert r.status_code == 429
    assert dobles.en_html(textos.ALTA_YA_PEDIDA_TITULO, r.get_data(as_text=True))
    assert transp.enviados == []


def test_el_pedido_barre_las_vencidas_antes_de_decidir(montar):
    """Una fila vencida no puede seguir bloqueando ni seguir existiendo."""
    cliente, repo, _, _ = montar()
    cliente.post("/alta", data=DATOS)
    assert ("barrer",) in repo.escrito


def test_el_barrido_borra_pasada_la_gracia_y_cuenta(monkeypatch):
    """Sin barrido, la tabla que protege de ocupar una casilla ajena se
    convierte con el tiempo en el rastro que queríamos evitar."""
    import mantenimiento

    class RepoBarrido:
        def __init__(self): self.corte = None
        def borrar_altas_vencidas(self, conn, corte):
            self.corte = corte
            return 4

    r = RepoBarrido()
    monkeypatch.setattr(mantenimiento, "repo", r)
    conn = dobles.ConexionFalsa()
    assert mantenimiento.barrer(conn, AHORA) == {"altas_vencidas": 4}
    # el corte es anterior a ahora: durante la gracia la fila sigue sirviendo
    assert r.corte < AHORA
    assert dobles.contadas(conn) == ["altas_vencidas"]


def test_el_barrido_no_cuenta_cuando_no_borro_nada(monkeypatch):
    import mantenimiento

    class RepoVacio:
        def borrar_altas_vencidas(self, conn, corte): return 0

    monkeypatch.setattr(mantenimiento, "repo", RepoVacio())
    conn = dobles.ConexionFalsa()
    assert mantenimiento.barrer(conn, AHORA) == {"altas_vencidas": 0}
    assert dobles.contadas(conn) == []


def test_rate_limit_por_ip(montar):
    cliente, *_ = montar()
    codigos = [cliente.post("/alta", data=DATOS).status_code for _ in range(14)]
    assert 429 in codigos


def test_el_reintento_emite_un_mail_nuevo_y_descarta_el_viejo(montar):
    cliente, repo, _, transp = montar()
    r = cliente.post("/alta", data={**DATOS, "token_previo": "tok-viejo"})
    assert dobles.en_html(textos.ALTA_PEDIDA_TITULO, r.get_data(as_text=True))
    assert len(transp.enviados) == 1
    assert ("borrar_pendiente", "tok-viejo") in repo.escrito


def test_si_el_mail_de_verificacion_no_sale_no_decimos_que_lo_mandamos(montar):
    """EL PEOR BUG DE ESTE ARCHIVO, OTRA VEZ Y UNA CAPA MÁS ABAJO.

    El envío fallaba, se loggeaba un warning que nadie lee, y la página
    devolvía igual "Revisá tu mail". Del lado de la persona eso es idéntico a
    un correo que tardó o que cayó en spam (sección 14.1).

    Y EL PENDIENTE SE BORRA, que es la otra mitad. Si quedara, la regla de un
    pendiente vigente por dirección le cierra la puerta 48 horas por un fallo
    NUESTRO.
    """
    cliente, repo, _, transp = montar()
    transp.falla_con = transporte.Resultado(ok=False, error="sin credenciales")

    r = cliente.post("/alta", data={"email": "a@ej.uy", "iue": IUE, "desde": "0"})
    html = r.get_data(as_text=True)

    assert r.status_code == 502, "un fallo de envío no es un 200"
    assert dobles.en_html(textos.ALTA_NO_SALIO_TITULO, html)
    assert not dobles.en_html(textos.ALTA_PEDIDA_TITULO, html), (
        "le dijimos que revise el mail y el mail no salió")
    assert any(e[0] == "borrar_pendiente" for e in repo.escrito), (
        "el pendiente quedó vivo y le bloquea reintentar 48 horas")


def test_cuando_el_mail_sale_sigue_diciendo_que_revise(montar):
    """La otra dirección: el arreglo no puede tapar el camino bueno."""
    cliente, _, _, transp = montar()
    r = cliente.post("/alta", data={"email": "a@ej.uy", "iue": IUE, "desde": "0"})
    assert r.status_code == 200
    assert dobles.en_html(textos.ALTA_PEDIDA_TITULO, r.get_data(as_text=True))
    assert len(transp.enviados) == 1


# --- el link: el GET no hace nada -------------------------------------------

def test_el_enlace_del_correo_lleva_directo_a_la_pagina_del_expediente(montar):
    """B700, de una prueba a mano: el enlace del correo muestra el expediente, sin la pantalla intermedia («Confirmá que
    es tu expediente» con su botón). Consulta al PJ una vez, como la persona, y no suscribe a nadie: suscribirse es el
    POST del «sí»."""
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    r = cliente.get("/alta/verificar/tok")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert dobles.en_html(textos.ALTA_CONFIRMAR_BOTON, html) and 'action="/alta/verificar/tok"' in html
    assert "/alta/verificar/tok/buscar" not in html and "Confirmá que es tu expediente" not in html
    assert 'name="alias"' in html, "el nombre va en el mismo formulario del sí"
    assert bot_repo.altas == []


def test_el_numero_se_lee_en_todo_el_recorrido(montar):
    """B72: NO SE VEÍA HASTA LA ANTEÚLTIMA PANTALLA, así que quien se equivocó
    al tipear no tenía dónde darse cuenta hasta el final.

    Las pantallas del alta cuelgan del token del correo, y ahí la IUE sí va
    (sección 7): lo que R1 prohíbe es que viaje por un canal. Por eso el correo
    de verificación sigue sin el número y estas pantallas lo llevan.
    """
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    # 1. el enlace del correo: qué expediente vamos a buscar
    assert IUE in cliente.get("/alta/verificar/tok").get_data(as_text=True)
    # 2. lo que encontramos, antes del botón que da de alta (B66)
    assert IUE in cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    # 3. el cierre: de qué está listo, y a quién le avisamos
    cierre = cliente.post("/alta/verificar/tok").get_data(as_text=True)
    assert IUE in cierre and "a@b.uy" in cierre


def test_el_correo_de_verificacion_sigue_sin_el_numero(montar):
    """R1 Y SECCIÓN 7: la IUE no viaja por ningún canal. En los logs del
    proveedor liga una dirección con un expediente que cualquiera puede mirar en
    la web del Poder Judicial.

    B72 pedía el número en todo el recorrido; el correo es la excepción, y no
    por olvido.
    """
    cliente, _, _, transp = montar()
    cliente.post("/alta", data=DATOS)
    mensaje = transp.enviados[0]
    assert IUE not in mensaje.get_content()
    assert IUE not in mensaje["Subject"]


def test_el_numero_que_no_aparece_dice_cual_buscamos(montar):
    """Un dígito de más se ve en un segundo si el número está escrito (B72)."""
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()),
                         estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert IUE in html


# --- la búsqueda, con el mail verificado ------------------------------------

def test_con_el_link_recien_se_busca_y_se_pregunta_si_lo_reconoce(montar):
    """PASO 1 de tres (sección 8), ahora detrás del link del mail."""
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()), caratula="INVENTADA, ANA C/ OTRO, LUIS")
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert repo.consultas == [IUE]
    assert "Juzgado Letrado de Ejemplo de 2º Turno" in html and "03/09/2026" in html
    assert dobles.en_html(textos.ALTA_RECONOCER_TITULO, html)
    assert dobles.en_html(textos.ALTA_CONFIRMAR_BOTON, html)
    assert dobles.en_html(textos.ALTA_BOTON_NO_SEGURO, html)
    assert 'action="/alta/verificar/tok"' in html
    # PRIMERO LA INFORMACIÓN, DESPUÉS LA DECISIÓN: el título afirma, los
    # datos, y la pregunta pegada a los botones.
    # (Se mide sobre `<main>`: en el documento entero hay textos repetidos
    # antes, en la cabecera y el estilo.)
    main = dobles.visible(html)
    assert (main.index(textos.ALTA_RECONOCER_TITULO)
            < main.index("Juzgado Letrado de Ejemplo de 2º Turno")
            < main.index(textos.BOT_RECONOCES)
            < main.index(textos.ALTA_BOTON_NO_SEGURO))
    # La carátula y la fecha, cada una en su línea, no corridas (B79; la carátula entera desde B901).
    import re
    assert re.search(r"Nombre del juicio \(la carátula\):[^<]*<br>\s*Último movimiento", html)
    # EL NÚMERO SÍ SE LEE, desde B66: antes esta pantalla no lo mostraba y el
    # paso siguiente sí. Ahora el botón de acá da de alta, así que lo que se
    # acepta tiene que estar a la vista. Va detrás del token del correo, igual
    # que en la página del expediente (sección 7).
    assert f'<span class="iue">{IUE}</span>' in html
    # El Poder Judicial va al pie, después de lo nuestro, y sin el párrafo que lo ofrecía antes (B700).
    assert html.index(textos.ALTA_BOTON_NO_SEGURO) < html.index(textos.PJ_BUSCADOR)
    assert "Para salir de dudas" not in html
    assert bot_repo.altas == []


def test_la_busqueda_pasa_por_el_tope_global(montar):
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok/buscar")
    assert any("topes_por_hora" in sql
               for c in repo.conexiones for sql, _ in c.ejecutado)


def test_con_el_tope_global_alcanzado_no_se_consulta_y_el_link_sigue_sirviendo(
        montar, monkeypatch):
    """El problema es de volumen y es pasajero: se dice, no se consulta, y el
    pedido no se borra para que el mismo link sirva para reintentar."""
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    monkeypatch.setattr(mod_alta.topes, "permitir_consulta",
                        lambda conn, usuario_id=None, ahora=None: "global")
    r = cliente.post("/alta/verificar/tok/buscar")
    assert r.status_code == 503
    assert dobles.en_html(textos.ALTA_CONSULTAS_TOPE_TITULO, r.get_data(as_text=True))
    assert repo.consultas == []
    assert ("borrar_pendiente", "tok") not in repo.escrito


def test_expediente_con_reserva_no_se_ofrece_y_libera_la_direccion(montar):
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()),
                               estado=reglas.ESTADO_RESERVA)
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert dobles.en_html(textos.BOT_RESERVA, html)
    assert dobles.en_html(textos.ALTA_BUSCAR_OTRO, html)
    assert textos.ALTA_CONFIRMAR_BOTON not in html
    assert ("borrar_pendiente", "tok") in repo.escrito


def test_el_numero_que_no_aparece_deja_el_formulario_a_la_vista(montar):
    """B68: ERA UN TEXTO SIN SALIDA. Decía "cargalo de nuevo desde el inicio" y
    no había con qué: quien se equivocó de número tenía que ir a buscar la
    portada, justo después de que le dijéramos que su expediente no aparece.

    Reintentar sobre el MISMO enlace sigue rechazado, y por eso el camino es el
    formulario y no un botón que repita la búsqueda: una casilla verificada
    serviría para consultar número tras número (sección 8).
    """
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()),
                               estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert 'action="/alta"' in html and "name=\"iue\"" in html, "el formulario está ahí"
    assert 'value="a@b.uy"' in html, "con la dirección puesta: no hay que tipearla de nuevo"
    assert dobles.en_html(textos.ALTA_NO_ENCONTRADO_TITULO.format(iue=IUE), html), \
        "y el motivo se lee como título, con el número, no enterrado en un párrafo"


def test_el_error_de_numero_dice_donde_encontrarlo(montar):
    """B78: LA PORTADA DICE DÓNDE ESTÁ EL NÚMERO Y ESTA PANTALLA NO, que es
    justo donde hace falta. Y la doble negación —"puede pasar que no todos los
    expedientes estén en la consulta pública"— pasó a decir lo mismo en
    positivo."""
    import re
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()),
                         estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    # SOLO EL BLOQUE DEL ERROR: el formulario de abajo ya muestra la misma ayuda
    # bajo el campo del número, así que mirar la página entera pasaba igual con
    # el error sin ella. Lo destapó la mutación (sección 14.3).
    m = re.search(r'<div class="destacado[^"]*"[^>]*>(.*?)</div>', html, re.S)
    assert m, "no se encontró el bloque del error"
    bloque = _plano(m.group(1))
    assert "te lo da tu abogado o el juzgado" in bloque  # B500: una sola forma (B653: el texto del responsable)
    assert "no todos los expedientes" not in bloque, "sin la doble negación"


def test_expediente_inexistente_se_dice_despues_del_clic_y_libera_la_direccion(montar):
    """Si el pedido quedara vivo, la dirección no podría pedir otro número
    durante horas por la regla de un pendiente vigente."""
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()),
                               estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    r = cliente.post("/alta/verificar/tok/buscar")
    html = r.get_data(as_text=True)
    assert r.status_code == 404
    assert dobles.en_html(textos.ALTA_NO_ENCONTRADO_TITULO.format(iue=IUE), html)
    assert dobles.en_html(textos.WEB_NO_ENCONTRADO.split("\n\n")[0], html)
    assert '<a href="https://expedientes.poderjudicial.gub.uy" rel="noreferrer">sistema del Poder Judicial</a>' in html, "B590: la dirección del Poder Judicial es un enlace"
    assert dobles.en_html(textos.ALTA_BUSCAR_OTRO, html)
    assert ("borrar_pendiente", "tok") in repo.escrito


@pytest.mark.parametrize("p, codigo", [
    (pendiente(vence_at=AHORA - timedelta(hours=1)), 410),
    (None, 404),
])
def test_con_link_vencido_o_inexistente_no_se_consulta(montar, p, codigo):
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=p))
    for paso in ("buscar", "no-seguro"):
        assert cliente.post(f"/alta/verificar/tok/{paso}").status_code == codigo, paso
    # Y el POST que da de alta, que desde B66 es el botón de la primera
    # pantalla: con el link vencido tiene que contestar lo mismo.
    assert cliente.post("/alta/verificar/tok").status_code == codigo
    assert repo.consultas == []


def test_el_numero_queda_en_el_formato_que_acepto_el_pj(montar, monkeypatch):
    """Lo que antes viajaba del paso de búsqueda a la confirmación en un campo
    oculto: el formato que el PJ aceptó, que puede no ser el tipeado."""
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    monkeypatch.setattr(mod_alta, "_datos_del_expediente",
                        lambda s, iue: {"estado": OK, "iue": "02-88888/2088",
                                        "sede": "Jdo.Ldo. Ejemplo 2ºT",
                                        "ultimo_mov_at": None, "caratula": ""})
    cliente.post("/alta/verificar/tok/buscar")
    assert ("iue_pendiente", "02-88888/2088") in repo.escrito


# --- los pasos 2 y 3 ---------------------------------------------------------

def test_reconocer_y_confirmar_son_una_sola_pantalla(montar):
    """B66: ERAN DOS CONFIRMACIONES SEGUIDAS DE LO MISMO. "¿Es el que estás
    buscando? [Sí]" dibujaba otra pantalla con los mismos datos y otro botón, y
    la primera no escribía nada: el único POST que escribe en las tablas reales
    es `/alta/verificar/<token>`.

    Ahora el "Sí" es ese POST, y por eso la pantalla tiene que mostrar lo que se
    está aceptando ANTES del botón.
    """
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert 'action="/alta/verificar/tok"' in html, "el Sí da de alta"
    assert "/reconozco" not in html, "no hay una segunda confirmación"
    assert dobles.en_html(textos.ALTA_CONFIRMAR_BOTON, html)
    assert repo.escrito == [], "mirar la pantalla no escribe nada"


def test_si_no_esta_seguro_lo_manda_al_poder_judicial_y_puede_seguir_o_cambiar(montar):
    """PASO 2: la fuente oficial resuelve la duda mejor que nosotros. Sin
    consultar al PJ: no hace falta ningún dato del expediente para mandarla a
    mirarlo."""
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    html = cliente.post("/alta/verificar/tok/no-seguro").get_data(as_text=True)
    assert dobles.en_html(textos.ALTA_NO_RECONOCE, html)
    assert textos.PJ_BUSCADOR in html
    assert dobles.en_html(textos.PJ_VERIFICAR, html)
    assert dobles.en_html(textos.ALTA_CONFIRMAR_BOTON, html), \
        "desde acá también se da de alta, con el mismo opt-in"
    assert dobles.en_html(textos.ALTA_BOTON_OTRO_NUMERO, html)
    assert repo.consultas == [] and repo.escrito == []


def test_otro_numero_libera_la_direccion_y_vuelve_al_formulario(montar):
    """Otro número es otro mail. Cambiarlo sobre el mismo link dejaría a una
    casilla verificada consultar número tras número (sección 8)."""
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    html = cliente.post("/alta/verificar/tok/otro-numero").get_data(as_text=True)
    assert ("borrar_pendiente", "tok") in repo.escrito
    assert dobles.en_html(textos.ALTA_OTRO_NUMERO, html)
    assert 'value="a@b.uy"' in html
    assert dobles.en_html(textos.ALTA_CAMPO_IUE, html)
    assert repo.consultas == []


CARATULA = "APELLIDOLARGO, NOMBRE C/ OTROAPELLIDO - LEY 99.999"


def test_B901_la_caratula_entera_sale_solo_en_el_reconocimiento_despues_de_probar_el_canal(montar):
    """B901 (bandeja 24/11/2026 23:00, A): en «¿Es tu expediente?», detrás del token del correo (el canal probado), la
    carátula entera; B582 mostraba 15 caracteres. En «No estoy seguro» no sale: ahí la persona ya dijo que no la
    reconoce y va al Poder Judicial."""
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()), caratula=CARATULA)
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    assert CARATULA in html
    html = cliente.post("/alta/verificar/tok/no-seguro").get_data(as_text=True)
    assert CARATULA not in html and "LEY 99.999" not in html and "OTROAPELLIDO" not in html


def test_ninguna_pantalla_del_alta_se_guarda_en_cache(montar):
    """HUBO UNA EXCEPCIÓN y se fue con el cambio de orden.

    Los pasos del alta iban con `private, no-cache` para que el botón "atrás"
    no diera "Documento expirado": eran respuestas a un POST sin token ni
    carátula. Ahora cuelgan del token del link y muestran el fragmento, así
    que van con `no-store` como toda página con token (sección 6.3).
    """
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    rutas = ["/alta", "/alta/verificar/tok/buscar", "/alta/verificar/tok/no-seguro"]
    for ruta in rutas:
        r = cliente.post(ruta, data=DATOS if ruta == "/alta" else None)
        assert "no-store" in r.headers["Cache-Control"], ruta


# --- la confirmación ---------------------------------------------------------

def test_el_post_de_verificar_crea_todo(montar):
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    r = cliente.post("/alta/verificar/tok")
    assert textos.VERIFICADA_TITULO in r.get_data(as_text=True)
    assert ("usuario", "a@b.uy") in repo.escrito
    assert bot_repo.altas[0][1] == IUE
    # el opt-in queda registrable, con la dirección y la fecha
    assert "a@b.uy" in bot_repo.altas[0][2]
    assert ("alta_usada", "tok") in repo.escrito


def test_el_alta_web_guarda_lo_que_consulto(montar):
    """B29, Y NO ERA SOLO UNA MARCA QUE FALTABA.

    El alta web pasaba `sede=None` y ningún movimiento. Sin movimientos el
    núcleo no sella `historial_cargado_at`, así que la primera corrida del
    worker marcaba como histórico todo lo que encontrara, **incluido lo que el
    Poder Judicial publicó entre el alta y esa corrida**: novedades reales que
    no se avisaban nunca. Es el bug que la migración 005 arregló para el bot y
    que este canal seguía teniendo (sección 14.5).
    """
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok")
    _, _, _, sede, movimientos = bot_repo.altas[0]
    assert sede == "Jdo.Ldo. Ejemplo 2ºT", "la sede que acabamos de consultar"
    assert movimientos, "y los movimientos: con `None` no se sella el historial"
    assert len(movimientos) == 1 and movimientos[0][1] == "Decreto", "B591: las filas enteras que devolvió el WS"
    assert repo.consultas == [IUE], "se consulta al confirmar, como en el bot"


def test_si_el_pj_no_contesta_al_confirmar_el_alta_se_hace_igual(montar, monkeypatch):
    """Se pierde la mejora, no la suscripción: quien confirmó su dirección no
    puede quedarse sin seguir su expediente porque el PJ estaba caído."""
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))

    def revienta(*a, **k):
        raise RuntimeError("sin respuesta")

    monkeypatch.setattr(mod_alta.pj, "consultar_iue", revienta)
    r = cliente.post("/alta/verificar/tok")
    assert textos.VERIFICADA_TITULO in r.get_data(as_text=True)
    assert bot_repo.altas, "la suscripción se crea igual"
    assert bot_repo.altas[0][4] is None, "sin movimientos: la primera corrida hace lo de siempre"


def test_el_alta_deja_el_enlace_de_baja_en_la_casilla(montar):
    """B33: HASTA EL PRIMER AVISO NO HABÍA SALIDA.

    El primer aviso puede tardar semanas, y ni la pantalla del cierre ni el
    correo de verificación llevan un enlace de baja. Quien se arrepentía al
    minuto siguiente no tenía cómo.

    Va por la cola de `envios` y no como un mail suelto: cuando se manda, la
    suscripción ya existe, así que no necesita ser una excepción a la
    separación de la sección 10.
    """
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok")
    assert ("bienvenida", 1, 7) in repo.escrito


def test_la_bienvenida_sale_en_el_acto_y_no_espera_al_sender(montar):
    """B257 (10/10/2026): quien acaba de darse de alta es quien espera el
    correo. Se despacha el id del envío que devolvió la cola."""
    cliente, repo, _, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok")
    assert repo.despachados == [(777, ["email"])]


def test_si_ya_seguia_ese_expediente_no_se_manda_la_bienvenida(montar):
    """`alta` devuelve None cuando la suscripción ya existía: no pasó nada
    nuevo que contar, y un correo diciendo "ya estás siguiendo" sobre algo que
    ya seguía es ruido."""
    class YaSeguia(BotRepoFalso):
        def alta(self, conn, usuario_id, iue, iue_original, sede, optin_texto,
                 ultimo_mov_at=None, movimientos=None, alias=None):
            super().alta(conn, usuario_id, iue, iue_original, sede, optin_texto,
                         ultimo_mov_at, movimientos, alias)
            return None

    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()),
                               bot_repo=YaSeguia())
    cliente.post("/alta/verificar/tok")
    assert not [e for e in repo.escrito if e[0] == "bienvenida"]


def test_verificar_con_usuario_que_ya_existe_no_lo_duplica(montar):
    cliente, repo, bot_repo, _ = montar(
        repo=RepoFalso(pendiente=pendiente(), usuario=7))
    cliente.post("/alta/verificar/tok")
    assert ("usuario", "a@b.uy") not in repo.escrito
    assert ("verificar", "a@b.uy") in repo.escrito
    assert bot_repo.altas[0][0] == 7


def test_token_de_verificacion_vencido(montar):
    cliente, _, bot_repo, _ = montar(
        repo=RepoFalso(pendiente=pendiente(vence_at=AHORA - timedelta(hours=1))))
    r = cliente.post("/alta/verificar/tok")
    assert r.status_code == 410
    assert dobles.en_html(textos.VERIFICAR_VENCIDO_TITULO, r.get_data(as_text=True))
    assert bot_repo.altas == []


def test_token_de_verificacion_inexistente(montar):
    cliente, *_ = montar(repo=RepoFalso(pendiente=None))
    assert cliente.post("/alta/verificar/tok").status_code == 404


def test_el_cuarto_expediente_NO_dice_que_quedo_dado_de_alta(montar):
    """LO MÁS GRAVE QUE TUVO EL PROYECTO, y no fallaba nada.

    Un `except Exception` genérico se tragaba el rechazo del trigger y
    contestaba "Listo, ya está". La persona confirmaba su dirección, le
    prometíamos avisos, y no quedaba ninguna suscripción.
    """
    cliente, repo, bot_repo, _ = montar(
        repo=RepoFalso(pendiente=pendiente()),
        bot_repo=BotRepoFalso(activas=[{"id": 1}, {"id": 2}, {"id": 3}]))
    html = cliente.post("/alta/verificar/tok").get_data(as_text=True)
    assert "Te avisaremos a" not in html, "le prometió avisos que no van a llegar"
    assert dobles.en_html(textos.ALTA_TOPE, html)
    assert bot_repo.altas == []


def test_el_tope_lo_vuelve_a_atajar_el_trigger_si_la_cuenta_quedo_vieja(montar):
    """El trigger es LA AUTORIDAD: dos altas de la misma dirección que se
    confirman a la vez pasan las dos la cuenta de arriba."""
    import psycopg
    cliente, repo, bot_repo, _ = montar(
        repo=RepoFalso(pendiente=pendiente()),
        bot_repo=BotRepoFalso(falla=psycopg.errors.CheckViolation("tope")))
    html = cliente.post("/alta/verificar/tok").get_data(as_text=True)
    assert "Te avisaremos a" not in html
    assert dobles.en_html(textos.ALTA_TOPE, html)
    assert ("borrar_pendiente", "tok") in repo.escrito


def test_un_fallo_de_base_dice_que_no_se_pudo_y_NO_quema_el_link(montar):
    """Un error honesto es mejor que una promesa falsa, y el pendiente no se
    borra: el problema es nuestro y puede ser pasajero."""
    import psycopg
    cliente, repo, bot_repo, _ = montar(
        repo=RepoFalso(pendiente=pendiente()),
        bot_repo=BotRepoFalso(falla=psycopg.errors.OperationalError("caída")))
    html = cliente.post("/alta/verificar/tok").get_data(as_text=True)
    assert "Te avisaremos a" not in html
    assert dobles.en_html(textos.ALTA_FALLO, html)
    assert ("borrar_pendiente", "tok") not in repo.escrito


def test_la_confirmacion_se_cuenta(montar):
    cliente, repo, _, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok")
    assert "altas_confirmadas" in dobles.contadas(repo.conexiones[-1])


@pytest.mark.parametrize("ruta", ["/alta/verificar/tok", "/alta/verificar/tok/buscar",
                                  "/alta/verificar/tok/no-seguro"])
def test_el_enlace_vencido_siempre_ofrece_el_boton_y_no_dice_que_ya_mandamos(montar, ruta):
    """19/09/2026. Tocar un botón de una pantalla abierta antes de que el enlace
    venciera mostraba «Te mandamos uno nuevo» SIN botón, y no salía ningún
    correo: la pantalla afirmaba una acción que el sistema no hizo (14.5). Ahora
    las tres entradas reofrecen el mismo expediente con el botón, y el texto no
    dice que ya lo mandamos, porque sale recién al tocarlo."""
    cliente, repo, *_ = montar(
        repo=RepoFalso(pendiente=pendiente(vence_at=AHORA - timedelta(hours=1))))
    r = cliente.post(ruta)
    html = r.get_data(as_text=True)
    assert r.status_code == 410, ruta
    assert dobles.en_html(textos.VERIFICAR_VENCIDO_BOTON, html), ruta
    assert 'name="token_previo" value="tok"' in html, ruta
    assert repo.consultas == [], ruta
    assert "mandamos" not in textos.VERIFICAR_VENCIDO


# --- el link vencido no es una pared ----------------------------------------

def test_link_vencido_reofrece_el_mismo_expediente_en_un_clic(montar):
    """Un clic, sin volver a tipear: el vencimiento corto no puede costar
    altas perdidas. Y ahí sí sale un mail nuevo, así que se dice."""
    cliente, repo, bot_repo, _ = montar(
        repo=RepoFalso(pendiente=pendiente(vence_at=AHORA - timedelta(hours=1))))
    r = cliente.get("/alta/verificar/tok")
    html = r.get_data(as_text=True)
    assert r.status_code == 410
    assert dobles.en_html(textos.VERIFICAR_VENCIDO_BOTON, html)
    assert 'action="/alta"' in html
    assert IUE in html and "a@b.uy" in html
    assert 'name="token_previo" value="tok"' in html
    assert dobles.en_html(textos.ALTA_CONFIRMAR_DESPUES, html)
    assert bot_repo.altas == [] and repo.consultas == []


def test_pasada_la_gracia_muestra_el_formulario_y_no_un_error(montar):
    cliente, *_ = montar(repo=RepoFalso(pendiente=None))
    r = cliente.get("/alta/verificar/tok")
    html = r.get_data(as_text=True)
    assert r.status_code == 410
    assert dobles.en_html(textos.VERIFICAR_VENCIDO_SIN_DATOS, html)
    assert dobles.en_html(textos.ALTA_CAMPO_IUE, html)


# `test_la_portada_lleva_al_alta` VIVÍA ACÁ Y SE REESCRIBIÓ EL 20/09/2026 (B198):
# `/` dejó de redirigir a `/alta` y pasó a ser la portada provisoria, porque la
# web se paró como puerta de entrada (sección 16) y lo primero que ve quien
# llega al dominio no puede ser el formulario. Lo que ese test protegía —que la
# raíz lleve a algún lado y no dé el 404 en inglés de Flask— lo sigue
# protegiendo, con la decisión nueva, `tests/test_portada.py`.


# --- el tercer paso ----------------------------------------------------------

def _pantalla_del_alta(montar):
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente(email="a@ej.uy")))
    return cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)


def test_lo_que_se_acepta_se_lee_antes_del_boton(montar):
    """EL TEXTO DEL BOTÓN ES EL OPT-IN QUE QUEDA GUARDADO (B66), así que no
    alcanza con que el botón diga qué hace: el número y la dirección tienen que
    estar arriba. Un consentimiento que no dice a qué se aplica no lo es."""
    html = _pantalla_del_alta(montar)
    destino = textos.ALTA_CONFIRMAR_DESTINO.format(email="a@ej.uy")
    assert destino in html
    visible = dobles.visible(html)
    assert visible.index(destino) < visible.index(textos.ALTA_CONFIRMAR_BOTON), \
        "a quién avisamos tiene que leerse antes de confirmar"
    assert f'<span class="iue">{IUE}</span>' in html


def test_el_cierre_dice_que_mas_puede_hacer(montar):
    """B80: ERA LA ÚLTIMA PANTALLA Y LA QUE MENOS DECÍA. Ni de qué estaba
    "listo", ni que puede seguir más de uno, ni cómo salir.

    NO dice cada cuánto miramos, que también lo pedía la recorrida: ningún texto
    de usuario anuncia una cadencia (sección 14.4), y hay un test que lo
    sostiene. El número del tope sale de `politicas`, no escrito a mano.
    """
    import politicas as pol
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    html = _plano(cliente.post("/alta/verificar/tok").get_data(as_text=True))
    assert f"hasta {pol.TOPE_EXPEDIENTES} expedientes" in html
    assert "dejar de recibirlos" in html


def test_el_opt_in_guardado_es_el_texto_del_boton_que_se_toco(montar):
    """No es una etiqueta: es lo que queda escrito de que la persona aceptó, con
    su dirección y la fecha (`destinos.optin_texto`). Si alguien cambia el botón
    por "Sí", el opt-in guardado pasa a ser "Sí"."""
    cliente, _, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    cliente.post("/alta/verificar/tok")
    optin = bot_repo.altas[0][2]
    assert optin.startswith(textos.ALTA_CONFIRMAR_BOTON)
    assert "a@b.uy" in optin


def test_el_tercer_paso_no_tiene_texto_escrito_en_la_plantilla():
    """"Te vamos a avisar a..." estaba escrito a mano en la plantilla, fuera de
    `textos.py`, o sea fuera del conjunto que se revisa con el abogado
    (sección 15)."""
    from pathlib import Path
    plantilla = (Path(__file__).parent.parent / "web/plantillas/alta_confirmar.html").read_text()
    assert "Te vamos a avisar" not in plantilla


def test_desde_el_alta_el_poder_judicial_abre_en_otra_pestana(montar):
    """Sin esto, quien toca "Ver en el sitio del Poder Judicial" no tiene
    cómo volver al alta."""
    import re
    cliente, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    html = cliente.post("/alta/verificar/tok/buscar").get_data(as_text=True)
    forms = re.findall(r'<form[^>]*action="https://expedientes\.poderjudicial[^"]*"[^>]*>', html)
    assert forms, "la pantalla no trae el botón del Poder Judicial"
    assert all('target="_blank"' in f for f in forms)


def test_el_alta_ofrece_las_preguntas_frecuentes_EN_LA_BARRA_y_una_sola_vez(montar):
    """B324: el enlace se fue de la cabecera al cierre de la página.

    **ESTE TEST SE LLAMABA «la portada» Y NO ES LA PORTADA**: mira `/alta` por
    el POST con error (ver `formulario`). El nombre quedó de cuando el alta
    ERA la portada, hasta B198 (14.3), y corregirlo importa acá: B324 dice que
    **la portada no se toca**, y un test con ese nombre afirmando otra cosa
    haría pensar que sí.
    """
    cliente, *_ = montar()
    html = formulario(cliente)
    # B620 (01/11/2026, el responsable): el enlace está SOLO en la barra de arriba (la de la portada), una vez; el pie ya no lo lleva.
    assert html.count('href="/faqs"') == 1
    cuerpo = html[html.index("<body"):]
    assert cuerpo.index('href="/faqs"') < cuerpo.index("<main") and 'href="/contacto"' in cuerpo
    assert dobles.en_html(textos.ALTA_PREGUNTAS_FRECUENTES, html)


def test_arriba_del_boton_se_explica_por_que_confirmar_antes_de_buscar(montar):   # B642 (7): antes iba debajo
    cliente, *_ = montar()
    html = formulario(cliente)
    cuerpo = html[html.index("<body"):]
    assert dobles.en_html(textos.ALTA_DESPUES_DEL_BOTON, cuerpo)
    assert cuerpo.index(textos.ALTA_DESPUES_DEL_BOTON) < cuerpo.index(textos.ALTA_BOTON_PEDIR)


def test_el_formulario_pide_primero_el_numero_y_despues_el_mail(montar):
    """Quien llega tiene el número en la mano y todavía no decidió si quiere
    dar su dirección: pedirle primero lo que ya tiene lo hace avanzar."""
    cliente, *_ = montar()
    html = formulario(cliente)
    assert html.index('name="iue"') < html.index('name="email"')


def test_la_portada_no_suena_a_folleto_y_telegram_no_compite_con_ella():
    """TELEGRAM DEJÓ DE VENDER CONTRA LA PROPIA PÁGINA (B74, 15/09/2026). Desde B1100 el bloque
    es el título, el botón y la ayuda: ninguno compara los canales.
    """
    plano = _plano(textos.ALTA_TELEGRAM_TITULO + " " + textos.ALTA_TELEGRAM_BOTON)
    assert "más rápido" not in plano and "no necesita" not in plano


def test_la_portada_dice_que_avisamos_solos_y_que_pasa_despues():
    """B74: LA PORTADA DESCRIBÍA LA BÚSQUEDA Y NO EL PRODUCTO. Que avisamos
    solos es el producto entero, y no estaba dicho; tampoco cuántos avisos
    llegan ni cómo salir.

    Sin cadencia: "un aviso por día como mucho" es el tope que aplica la base,
    no cada cuánto miramos (sección 14.4).
    """
    # B490 (25/10/2026): el párrafo «Lo seguís una vez… te escribimos nosotros» SE FUE de la página por decisión del responsable (la línea es
    # «Te avisamos cuando se mueva. Elegí cómo:»); lo que sigue en pie es lo que pasa después del botón.
    despues = _plano(textos.ALTA_DESPUES_DEL_BOTON)
    assert "un aviso por día como mucho" in despues
    assert "dejar de recibirlos" in despues


def test_el_tope_esta_en_la_pregunta_frecuente_y_no_en_la_portada(montar):
    """EL TOPE PASÓ DE LA PORTADA A LA PREGUNTA FRECUENTE (19/09/2026, decisión
    del responsable). Sigue siendo característica y no restricción: se puede
    leer antes de buscar el número. Lo que no puede pasar es que se vaya de los
    dos lados, y que la primera noticia del límite sea el rechazo (sección 8).
    El número es el de `politicas`, que es el que aplica el trigger (14.4)."""
    tope = f"hasta {politicas.TOPE_EXPEDIENTES} a la vez"
    for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS):
        respuesta = _plano(dict(faq)["¿Cuántos expedientes puedo seguir al mismo tiempo?"])
        # B397: el CSV revisado dice «hasta N a la vez» y «con ese tope también
        # evitamos hacerle consultas de más al Poder Judicial» (el porqué).
        assert tope in respuesta and "evitamos hacerle consultas de más" in respuesta
    cliente, *_ = montar()
    visible = dobles.visible(cliente.get("/alta").get_data(as_text=True))
    assert tope not in visible
    assert not hasattr(textos, "ALTA_APOYO")


def test_el_boton_de_la_portada_es_nuestra_accion():
    """"Mandame el correo para confirmar" se leía al revés, como si la persona
    tuviera que mandar algo (B74)."""
    assert "mandame" not in _plano(textos.ALTA_BOTON_PEDIR)


def test_el_optin_de_los_dos_canales_dice_a_que_se_aplica():
    """LOS DOS CANALES DIVERGEN DESDE B66, Y ESTÁ DECIDIDO ASÍ.

    Antes este test cruzaba los dos botones de reconocimiento, que decían "Sí"
    los dos. En la web ese botón dejó de existir: al fusionar las dos
    confirmaciones, el que quedó **da de alta**, y su texto es el opt-in que se
    guarda. En el bot siguen siendo dos pasos, y el opt-in es la pregunta más lo
    que la persona contestó, literal.

    Por qué no se fusionó también el bot: en un chat los dos mensajes quedan a
    la vista, uno arriba del otro, y el segundo no obliga a recargar nada. El
    costo que B66 saca en la web —una pantalla más para decir lo mismo— ahí no
    existe. **Decisión mía, marcada para revisar** (15/09/2026).

    Lo que sí tiene que valer en los dos: que lo guardado diga a qué se aplica.
    """
    assert textos.ALTA_CONFIRMAR_BOTON.strip().lower() not in ("sí", "si"), \
        "en la web el texto del botón ES el opt-in guardado"
    assert textos.BOT_RECONOCES.strip() and textos.BOTON_RECONOZCO.strip().lower() not in ("sí", "si"), \
        "en el bot el opt-in es la pregunta más el botón (B527) o la respuesta escrita"


# --- la IP real detrás de nginx (sección 8) ---------------------------------

def _pedir(cliente, ip=None, remoto=None):
    return cliente.post("/alta", data=DATOS,
                        headers={"X-Real-IP": ip} if ip else {},
                        environ_base={"REMOTE_ADDR": remoto} if remoto else {}
                        ).status_code


def test_detras_de_nginx_cada_ip_tiene_su_propio_limite(montar):
    """EL LÍMITE POR IP ERA UNO SOLO PARA TODOS: nginx pasa los pedidos desde
    `127.0.0.1`, y la app leía esa dirección como si fuera la de la persona."""
    cliente, *_ = montar()
    assert 429 in [_pedir(cliente, "203.0.113.1") for _ in range(14)]
    assert _pedir(cliente, "203.0.113.2") != 429, "otra persona quedó bloqueada"


def test_un_pedido_directo_no_puede_inventarse_la_ip(montar):
    """Si la cabecera valiera venga de donde venga, cambiarla en cada pedido
    saltearía el límite."""
    cliente, *_ = montar()
    codigos = [_pedir(cliente, f"203.0.113.{i}", remoto="198.51.100.7")
               for i in range(14)]
    assert 429 in codigos


def test_nginx_manda_la_ip_real_que_la_app_espera():
    """La app confía en `X-Real-IP` porque nginx la pisa. Si alguien saca esa
    línea de la configuración, la app vuelve a ver una sola IP (14.4)."""
    import re
    from pathlib import Path
    conf = (Path(__file__).parent.parent / "despliegue/nginx/expe.conf").read_text()
    assert re.search(r"proxy_set_header\s+X-Real-IP\s+\$remote_addr;", conf)
    assert "proxy_pass http://127.0.0.1:5000" in conf


def test_el_429_no_habla_de_un_link(montar):
    """El mismo mensaje sale en el alta, donde no hay ningún link."""
    cliente, *_ = montar()
    for _ in range(14):
        r = cliente.post("/alta", data=DATOS)
    assert r.status_code == 429
    assert dobles.en_html(textos.DEMASIADOS_PEDIDOS, r.get_data(as_text=True))
    assert "link" not in _plano(textos.DEMASIADOS_PEDIDOS)


# --- contra programas ingenuos (sección 8) ----------------------------------

def test_el_formulario_trae_la_hora_y_la_trampa_escondida(montar):
    cliente, *_ = montar()
    html = formulario(cliente)
    assert 'name="desde"' in html and 'name="sitio"' in html
    assert 'class="trampa"' in html


@pytest.mark.parametrize("cambio", ["trampa", "sin hora", "recien", "basura"])
def test_un_programa_ingenuo_no_dispara_el_mail_y_se_le_dice(montar, cambio):
    """NO ES UN DESCARTE EN SILENCIO. Quien llenó rápido de verdad, o a quien
    el navegador le completó el campo escondido, ve el formulario de nuevo con
    un mensaje: si no, espera un mail que no existe (sección 14.1)."""
    import time
    cliente, repo, _, transp = montar()
    datos = dict(DATOS)
    if cambio == "trampa":
        datos["sitio"] = "https://ejemplo.invalid"
    elif cambio == "sin hora":
        del datos["desde"]
    elif cambio == "recien":
        datos["desde"] = str(int(time.time()))
    else:
        datos["desde"] = "nunca"
    r = cliente.post("/alta", data=datos)
    assert r.status_code == 400
    assert dobles.en_html(textos.ALTA_FRENADA, r.get_data(as_text=True))
    assert transp.enviados == []
    assert not any(e[0] == "pendiente" for e in repo.escrito)
    # POR FILTRO desde el 14/09/2026: eran tres filtros contados como uno.
    import metricas
    esperada = {"trampa": metricas.ALTAS_FRENADAS_TRAMPA,
                "recien": metricas.ALTAS_FRENADAS_RAPIDO}.get(
        cambio, metricas.ALTAS_FRENADAS_SIN_HORA)
    assert esperada in [k for c in repo.conexiones for k in dobles.contadas(c)]


def test_con_el_tope_de_mails_alcanzado_no_sale_ni_queda_el_pedido(montar, monkeypatch):
    """Sin pedido vivo, la misma dirección puede reintentar en un rato."""
    cliente, repo, _, transp = montar()
    monkeypatch.setattr(politicas, "MAX_MAILS_VERIFICACION_HORA", 0)
    r = cliente.post("/alta", data=DATOS)
    assert r.status_code == 503
    assert dobles.en_html(textos.ALTA_MAILS_TOPE_TITULO, r.get_data(as_text=True))
    assert transp.enviados == []
    assert not any(e[0] == "pendiente" for e in repo.escrito)


# --- el tope de 3, apenas se abre el enlace ---------------------------------

def test_con_el_maximo_alcanzado_se_dice_apenas_se_abre_el_enlace(montar):
    """Antes se enteraba al final, después del correo, la búsqueda, el
    reconocimiento y la confirmación. Con la dirección ya probada no es un
    oráculo, y se ahorran una consulta al PJ y dos pantallas."""
    tres = [{"id": 1}, {"id": 2}, {"id": 3}]
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente(), usuario=7),
                                        bot_repo=BotRepoFalso(activas=tres))
    r = cliente.get("/alta/verificar/tok")
    assert r.status_code == 409
    assert dobles.en_html(textos.ALTA_TOPE, r.get_data(as_text=True))
    # el GET no borra el pedido: un escáner que abre el enlace no lo consume
    assert repo.escrito == [] and repo.consultas == []

    r = cliente.post("/alta/verificar/tok/buscar")
    assert r.status_code == 409
    assert dobles.en_html(textos.ALTA_TOPE, r.get_data(as_text=True))
    assert repo.consultas == [], "consultó al PJ para un expediente que no se puede seguir"
    assert ("borrar_pendiente", "tok") in repo.escrito
    assert not any("topes_por_hora" in sql
                   for c in repo.conexiones for sql, _ in c.ejecutado)
    assert bot_repo.altas == []


def test_ya_pedida_dice_el_plazo_que_el_sistema_aplica():
    """Decía "dentro de unas horas", y el pedido bloquea la dirección hasta
    que vence su enlace (sección 14.5)."""
    plano = _plano(textos.ALTA_YA_PEDIDA)
    assert "unas horas" not in plano
    assert f"{politicas.HORAS_VERIFICACION_ALTA} horas" in plano


def test_si_el_pj_no_responde_se_dice_y_el_enlace_sigue_sirviendo(montar, monkeypatch):
    """Antes la excepción subía entera y la persona veía un error del
    servidor. Ahora se dice, y el pedido no se borra."""
    cliente, repo, _, _ = montar(repo=RepoFalso(pendiente=pendiente()))

    def cae(*a, **k):
        raise TimeoutError()
    monkeypatch.setattr(mod_alta.pj, "consultar_iue", cae)
    r = cliente.post("/alta/verificar/tok/buscar")
    assert r.status_code == 503
    assert dobles.en_html(textos.ALTA_PJ_SIN_RESPUESTA, r.get_data(as_text=True))
    assert ("borrar_pendiente", "tok") not in repo.escrito


def test_la_frenada_dice_que_filtro_la_freno():
    """Tres filtros distintos, tres contadores (sección 14.5)."""
    import metricas
    ahora = 1_000_000
    assert mod_alta._parece_programa({"sitio": "x", "desde": "0"}, ahora) == metricas.ALTAS_FRENADAS_TRAMPA
    assert mod_alta._parece_programa({"desde": "nunca"}, ahora) == metricas.ALTAS_FRENADAS_SIN_HORA
    assert mod_alta._parece_programa({"desde": str(ahora + 5)}, ahora) == metricas.ALTAS_FRENADAS_SIN_HORA
    assert mod_alta._parece_programa({"desde": str(ahora)}, ahora) == metricas.ALTAS_FRENADAS_RAPIDO
    assert mod_alta._parece_programa({"desde": "0"}, ahora) is None


# ----------------------------------------------------------------------
# EL ALTA DE EDICTOS POR WEB (B186 (1), 03/10/2026).
#
# DETRÁS DE DOS INTERRUPTORES, y los tests los prenden a mano: hoy los dos están
# apagados, así que sin esto los tests probarían la redirección y nada más.
# ----------------------------------------------------------------------

@pytest.fixture
def puerta_abierta(monkeypatch):
    """Los dos interruptores prendidos, que es lo que la ruta exige."""
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)


@pytest.mark.parametrize("alta_web, edictos", [(False, True), (True, False),
                                               (False, False)])
@pytest.mark.usefixtures("llaves_apagadas")
def test_con_cualquiera_de_los_dos_interruptores_apagado_no_hay_alta_de_edictos(
        montar, monkeypatch, alta_web, edictos):
    """HACEN FALTA LOS DOS, y por motivos distintos: `ALTA_WEB_ACTIVA` porque la
    web está parada como puerta de entrada (sección 16), y `EDICTOS_ACTIVO`
    porque sin el seguimiento prendido esto ofrecería algo que el sistema no
    hace (14.5). Con cualquiera apagado el GET lleva a la portada, como `/alta`.
    """
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", alta_web)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", edictos)
    cliente, repo, bot_repo, transp = montar()

    r = cliente.get("/edictos/alta")
    assert r.status_code == 303 and r.headers["Location"] == "/"
    # Y EL POST NO ATIENDE: a diferencia de `/alta`, que lo deja vivo para quien
    # tenga el formulario abierto, acá nunca hubo formulario que pudiera estar
    # abierto, así que no hay nada que conservar.
    assert cliente.post("/edictos/alta", data={}).status_code == 404
    assert transp.enviados == [] and repo.escrito == []


def test_el_formulario_pide_los_apellidos_primero_y_dice_que_es_un_edicto(
        montar, puerta_abierta):
    """LOS APELLIDOS ANTES QUE LOS NOMBRES es decisión de R8: son los que mandan
    en la coincidencia. Y LA PÁGINA DICE DE QUÉ SE TRATA antes del formulario (B186); desde B490 (25/10/2026) lo dice la línea
    «Te avisamos si aparece un edicto con tu nombre. ¿Por dónde querés los avisos?» y el párrafo largo se fue por decisión del responsable.
    Desde B906 (24/11/2026) vuelve a decir qué es un edicto, en una oración, y la línea dice buscar y avisar.
    """
    cliente, _, _, _ = montar()
    cuerpo = cliente.get("/edictos/alta").get_data(as_text=True)
    assert cuerpo.index('name="apellidos"') < cuerpo.index('name="nombres"')
    assert _plano(textos.EDICTO_QUE_ES_Y_POR_QUE) in _plano(cuerpo)
    assert _plano("Buscamos en los edictos del último año y te avisamos si tu nombre aparece en uno nuevo.") in _plano(cuerpo)
    # Y EL ENLACE A LA PREGUNTA, que es donde vive la explicación entera.
    assert 'href="/faqs"' in cuerpo


def test_el_pedido_de_edictos_manda_el_correo_y_NO_ACTIVA_NADA(
        montar, puerta_abierta):
    """Nada en las tablas reales hasta que el correo esté verificado, igual que
    el alta de expedientes y por el mismo motivo: si no, cualquiera activa una
    búsqueda a nombre de la casilla de otro.
    """
    cliente, repo, bot_repo, transp = montar()
    r = cliente.post("/edictos/alta", data={
        "apellidos": "Inventado Ejemplo", "nombres": "Ana",
        "email": "a@b.uy", "desde": "0"})
    assert r.status_code == 200
    assert ("pendiente_edictos", "a@b.uy", "Inventado Ejemplo", "Ana") \
        in repo.escrito
    assert bot_repo.altas == [], "activó el seguimiento antes de verificar"
    assert len(transp.enviados) == 1


def test_el_correo_de_verificacion_de_edictos_no_lleva_el_nombre_buscado(
        montar, puerta_abierta):
    """R8: el correo puede llegar a una dirección que escribió otra persona, y
    el nombre es justo lo que esta regla protege. Va detrás del enlace.
    """
    cliente, _, _, transp = montar()
    cliente.post("/edictos/alta", data={
        "apellidos": "Inventado Ejemplo", "nombres": "Ana",
        "email": "a@b.uy", "desde": "0"})
    cuerpo = transp.enviados[0].as_string()
    for parte in ("Inventado", "Ejemplo", "Ana"):
        assert parte not in cuerpo, f"el correo lleva «{parte}»"


def test_un_nombre_vacio_vuelve_con_el_error_y_no_manda_ningun_correo(
        montar, puerta_abierta):
    """La misma validación que el bot, de la misma función: qué es un nombre que
    se puede buscar lo decide `edictos.palabras` (14.4)."""
    cliente, repo, _, transp = montar()
    r = cliente.post("/edictos/alta", data={
        "apellidos": "   ", "nombres": "Ana", "email": "a@b.uy", "desde": "0"})
    assert r.status_code == 400
    assert _plano(textos.EDICTOS_WEB_SIN_NOMBRE) in _plano(r.get_data(as_text=True))
    assert transp.enviados == []
    assert not any(e[0] == "pendiente_edictos" for e in repo.escrito)


def test_el_enlace_muestra_el_nombre_y_todavia_no_guarda_nada(
        montar, puerta_abierta):
    """EL PASO QUE FRENA EL ERROR DE TIPEO: la búsqueda hacia atrás es una sola
    por cuenta (R8), así que un nombre mal escrito la gasta sin encontrar nada.
    El GET no puede activar: un escáner de correo lo dispararía solo.
    """
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente_edictos()))
    cuerpo = cliente.get("/edictos/alta/verificar/tok").get_data(as_text=True)
    assert "Ana Inventado Ejemplo" in cuerpo, "el nombre no está a la vista"
    assert _plano(textos.EDICTOS_HOMONIMOS) in _plano(cuerpo)
    assert bot_repo.altas == [] and not any(
        e[0] == "usuario" for e in repo.escrito), "el GET guardó algo"


def test_el_si_activa_el_seguimiento_de_edictos_con_su_busqueda_hacia_atras(
        montar, puerta_abierta):
    """CON RASTREO: quien da de alta por web pide las dos cosas, la búsqueda
    hacia atrás y los avisos de lo nuevo. Y el destino queda verificado, porque
    llegar acá es haber abierto el enlace que se mandó a esa dirección.
    """
    repo = RepoFalso(pendiente_edictos())
    cliente, repo, bot_repo, _ = montar(repo=repo)
    r = cliente.post("/edictos/alta/verificar/tok")
    assert r.status_code == 200
    assert bot_repo.altas == [("edictos", 1, "Inventado Ejemplo", "Ana",
                               True, False)]
    assert ("usuario", "a@b.uy") in repo.escrito
    assert ("alta_usada", "tok") in repo.escrito, "el pendiente quedó"


def test_el_si_de_edictos_respeta_el_tope_de_nombres_y_no_crea_el_tercero(
        montar, puerta_abierta):
    """El alta web es otra puerta al mismo `activar_edictos` (etapa 5, decisión
    4). Con la cuenta llena dice el tope con el texto del responsable, no crea
    nada, y NO borra el pedido: si deja de vigilar uno antes de que venza, el
    mismo enlace sirve."""
    repo = RepoFalso(pendiente_edictos())
    cliente, repo, bot_repo, _ = montar(
        repo=repo, bot_repo=BotRepoFalso(nombres_vigilados=politicas.MAX_NOMBRES_VIGILADOS))
    r = cliente.post("/edictos/alta/verificar/tok")
    assert r.status_code == 409
    cuerpo = " ".join(r.get_data(as_text=True).split())
    assert "hasta dos nombres a la vez" in cuerpo
    assert bot_repo.altas == [], "no creó el tercer nombre"
    assert ("borrar_pendiente", "tok") not in repo.escrito, "el pedido se conserva"


def test_un_token_de_alta_de_expediente_no_sirve_en_la_ruta_de_edictos(
        montar, puerta_abierta):
    """SIN ESTO LA PANTALLA SALE VACÍA: un pendiente de expediente no tiene
    nombre, así que la confirmación mostraría «buscaremos este nombre:» y nada,
    y el POST activaría un seguimiento con el nombre en blanco (14.1).
    """
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente()))
    assert cliente.get("/edictos/alta/verificar/tok").status_code == 410
    assert cliente.post("/edictos/alta/verificar/tok").status_code == 410
    assert bot_repo.altas == []


def test_un_enlace_de_alta_de_edictos_vencido_no_activa_nada(montar, puerta_abierta):
    """El plazo es el mismo que el del otro alta, de la misma constante."""
    vencido = pendiente_edictos(vence_at=AHORA - timedelta(minutes=1))
    cliente, _, bot_repo, _ = montar(repo=RepoFalso(vencido))
    assert cliente.post("/edictos/alta/verificar/tok").status_code == 410
    assert bot_repo.altas == []


# --- B607 (2): el enlace de confirmación YA USADO (31/10/2026, decisión del chat, bandeja de las 20:00) ---------------------------------------------------------------

def _usada(vence_en=3600, edictos=False):
    """La fila como queda al confirmar: con `usado_at` y SIN datos personales (la forma respetada, en blanco y no nula)."""
    ahora = datetime.now(politicas.TZ)
    base = {"token": "tok", "email": "", "vence_at": ahora + timedelta(seconds=vence_en), "usado_at": ahora}
    return {**base, "iue": None, "apellidos": "", "nombres": ""} if edictos else {**base, "iue": "", "apellidos": None, "nombres": None}


@pytest.mark.parametrize("metodo,ruta", [("get", "/alta/verificar/tok"), ("post", "/alta/verificar/tok"),
                                         ("post", "/alta/verificar/tok/buscar"), ("post", "/alta/verificar/tok/no-seguro"),
                                         ("post", "/alta/verificar/tok/otro-numero")])
def test_el_enlace_ya_usado_dice_que_ya_quedo_hecho_y_no_que_vencio(montar, metodo, ruta):
    """B607 (2): tocar «Sí» dos veces, abrir dos pestañas o volver atrás muestra el mismo «Listo, ya está» con «ya quedó hecho»: ni «venció hace tiempo» ni
    «puede estar incompleto». No consulta al PJ, no crea nada, no borra la fila y no muestra ningún dato (no se guardan)."""
    repo = RepoFalso(pendiente=_usada())
    cliente, *_ = montar(repo=repo)
    r = getattr(cliente, metodo)(ruta, data={"iue": "999-99999/2099", "desde": "0"})
    cuerpo = r.get_data(as_text=True)
    assert r.status_code == 200, (ruta, r.status_code)
    assert textos.VERIFICADA_TITULO in cuerpo and "Ya quedó hecho" in cuerpo
    assert "venció" not in cuerpo.lower() and "incompleto" not in cuerpo.lower()
    assert repo.escrito == [], "el doble toque no escribe nada: es idempotente"


def test_el_enlace_de_edictos_ya_usado_dice_que_ya_quedo_hecho(montar, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = RepoFalso(pendiente=_usada(edictos=True))
    cliente, *_ = montar(repo=repo)
    for metodo, ruta in (("get", "/edictos/alta/verificar/tok"), ("post", "/edictos/alta/verificar/tok"),
                         ("post", "/edictos/alta/verificar/tok/corregir")):
        r = getattr(cliente, metodo)(ruta)
        assert r.status_code == 200 and "Ya quedó hecho" in r.get_data(as_text=True), (ruta, r.status_code)
    assert repo.escrito == []


def test_marcar_alta_usada_vacia_los_datos_personales_y_respeta_la_forma():
    """El SQL de `marcar_alta_usada`: el correo y lo pedido quedan EN BLANCO (no nulos: la forma de la tabla pide nulos solo en la otra forma) y la marca queda puesta."""
    import inspect
    from web import repositorio
    sql = inspect.getsource(repositorio.marcar_alta_usada)
    assert "usado_at = now()" in sql and "email = ''" in sql and "usado_at is null" in sql
    assert "iue = case when iue is not null then '' end" in sql
    assert "apellidos = case when apellidos is not null then '' end" in sql and "nombres = case when nombres is not null then '' end" in sql


# --- B700: la página del expediente desde el enlace, con su nombre ----------

def test_el_enlace_muestra_lo_ultimo_que_paso_con_la_explicacion_de_la_oficina(montar):
    """Lo que expe sabe hacer, a la vista antes del «sí»: los días del expediente armados como en su página, con el
    recorrido del día en una línea (B975) y cada oficina que tiene explicación enlazada a ella en el glosario plegado,
    como en la página del expediente. Sin el texto de los decretos: serían más consultas al PJ."""
    import re
    import dias
    cliente, repo, *_ = montar(repo=RepoFalso(pendiente=pendiente()))
    html = cliente.get("/alta/verificar/tok").get_data(as_text=True)
    assert dobles.en_html(textos.ALTA_DIAS_TITULO, html)
    lineas = re.findall(r'<p class="recorrido">(.*?)</p>', html, re.S)
    assert lineas and any("Decreto" in linea for linea in lineas), lineas
    enlaces = re.findall(r'<a href="#(oficina-[a-z0-9-]+)">', " ".join(lineas))
    for ancla in enlaces:
        assert f'<dt id="{ancla}">' in html, f"el enlace a {ancla} no tiene adónde ir"
    if enlaces:
        assert '<details class="glosario" id="glosario">' in html
    assert enlaces == [dias.ancla_oficina(t) for t in re.findall(r'<a href="#oficina-[a-z0-9-]+">([^<]+)</a>',
                                                                  " ".join(lineas))]
    assert repo.consultas == [IUE], "una sola consulta: la del expediente, sin decretos"


def test_con_nombre_elegido_el_alta_lo_usa(montar):
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    r = cliente.post("/alta/verificar/tok", data={"alias": "  El de la casa  "})
    assert r.status_code == 200
    assert bot_repo.alias_elegido == "El de la casa"


def test_con_el_campo_vacio_va_el_automatico(montar):
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente()))
    assert cliente.post("/alta/verificar/tok", data={"alias": "   "}).status_code == 200
    assert bot_repo.alias_elegido is None, "sin nombre decide el núcleo, con «Expediente N»"
    assert textos.ALIAS_AUTOMATICO.format(n=1) == "Expediente 1"


@pytest.mark.parametrize("alias, error", [
    ("Casa", "EDICTOS_ALIAS_REPETIDO"),
    ("2", "BOT_ALIAS_PARECE_NUMERO"),
    (IUE, "BOT_ALIAS_PARECE_IUE"),
])
def test_un_nombre_invalido_vuelve_a_la_misma_pagina_sin_suscribir(montar, alias, error):
    """El error en la misma página, con lo escrito y el «sí» para volver a tocar; no se da de alta nada y el pedido sigue
    vivo."""
    bot = BotRepoFalso(activas=[{"id": 4, "iue": "otro-expediente", "alias": "casa"}])
    cliente, repo, bot_repo, _ = montar(repo=RepoFalso(pendiente=pendiente(), usuario=7), bot_repo=bot)
    r = cliente.post("/alta/verificar/tok", data={"alias": alias})
    html = r.get_data(as_text=True)
    assert r.status_code == 409
    assert dobles.en_html(getattr(textos, error), html)
    assert dobles.en_html(textos.ALTA_CONFIRMAR_BOTON, html) and 'aria-invalid="true"' in html
    assert [a for a in bot_repo.altas if a[0] != "token_de_vista"] == []
    assert ("alta_usada", "tok") not in repo.escrito
