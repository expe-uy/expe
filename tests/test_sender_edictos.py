"""El despacho de avisos de edictos, con repositorio y transporte falsos."""

import re
from datetime import date as date_

import pytest

import politicas
import textos
from sender import edictos
from sender import transporte


class RepoFalso:
    def __init__(self, avisos, alias="divorcio inventado", alias_nombre="mamá",
                 solo_busqueda=False):
        self._avisos = avisos
        self._solo_busqueda = solo_busqueda
        self.hecho = []
        self._alias = alias
        self._alias_nombre = alias_nombre

    def alias_de(self, conn, suscripcion_id):
        self.hecho.append(("alias", suscripcion_id))
        return self._alias

    # EL DEL NOMBRE VIGILADO (etapa 5 de B269), con la firma del real.
    def alias_del_nombre(self, conn, seguimiento_id):
        self.hecho.append(("alias_nombre", seguimiento_id))
        return self._alias_nombre

    def nombre_es_solo_busqueda(self, conn, seguimiento_id):
        self.hecho.append(("solo_busqueda", seguimiento_id))
        return self._solo_busqueda

    def reclamar(self, conn, limite=50):
        return list(self._avisos)

    def crear_token(self, conn, usuario_id, aviso_id):
        self.hecho.append(("token", usuario_id, aviso_id))
        return "tok-edicto"

    def marcar_enviado(self, conn, aviso_id, proveedor_id):
        self.hecho.append(("enviado", aviso_id))

    def marcar_reintento(self, conn, aviso_id, error, espera):
        self.hecho.append(("reintentar", aviso_id))

    def marcar_fallido(self, conn, aviso_id, error):
        self.hecho.append(("fallido", aviso_id))

    def bloquear_destino(self, conn, destino_id):
        self.hecho.append(("bloqueado", destino_id))


def aviso(**cambios):
    base = dict(id=9, usuario_id=5, destino_id=10, motivo="rastreo", intentos=0,
                chat_id="123", destino_tipo="telegram", bloqueado_at=None,
                publicaciones=[1133], fecha_desde=None, fecha_hasta=None, dias_sin_leer=[],
                publicaciones_leidas=None,
                # La columna tiene default en la base, así que una fila real
                # SIEMPRE la trae: el doble la completa en vez de dejar que cada
                # caso elija si viene (14.3, un doble que no imita al real).
                reenvios=0,
                # DE QUÉ EXPEDIENTE ES (etapa 3 de B269). El select real la
                # trae siempre; nula es el camino por nombre.
                suscripcion_id=None,
                # Y DE QUÉ NOMBRE VIGILADO (etapa 5): nula es el camino por IUE,
                # y un aviso por nombre de antes de la migración 027 tampoco la
                # trae. El select real la trae siempre.
                seguimiento_id=None)
    base.update(cambios)
    return base


class Anota:
    def __init__(self, resultado=None):
        self.enviados = []
        self.resultado = resultado or transporte.Resultado(ok=True, proveedor_id="m1")

    def enviar(self, mensaje):
        self.enviados.append(mensaje)
        return self.resultado


def _plano(texto):
    import marcado
    return marcado.sin_marcas(marcado.a_html(texto))


def test_el_aviso_nuevo_es_neutro_y_lleva_el_boton_a_la_pagina():
    repo, t = RepoFalso([]), Anota()
    assert edictos.procesar(None, t, aviso(motivo="nuevo"), "https://ej.uy/", repo) == "enviado"
    chat, cuerpo, botones = t.enviados[0]
    assert chat == "123" and cuerpo == textos.EDICTOS_AVISO_NUEVO
    assert botones == [[{"text": textos.EDICTOS_BOTON_VER, "url": "https://ej.uy/e/tok-edicto"}]]
    assert repo.hecho == [("token", 5, 9), ("enviado", 9)]


# B238 (22/09/2026): con una publicación o con varias, el aviso no cuenta.
@pytest.mark.parametrize("publicaciones", [[1133], [1131, 1133]])
def test_el_fin_con_coincidencias_dice_que_termino_y_no_cuenta(publicaciones):
    """B254: LA PRIMERA LÍNEA ES LA RESPUESTA, en negrita, y dice que
    encontramos; la ventana y la salvedad van abajo, y el botón lleva al
    resultado.

    LA PALABRA «EDICTO» AHORA VA (decisión del responsable, 22/09/2026, que
    cambia B218 con su motivo): sin ella el mensaje sin coincidencias llega
    solo, sin enlace y sin nada que lo ubique. LO QUE SIGUE AFUERA es lo que
    identifica: el nombre, el juzgado y el número de expediente, que viven
    detrás del token. Y el botón sigue sin salir en la notificación."""
    repo, t = RepoFalso([]), Anota()
    edictos.procesar(None, t, aviso(publicaciones=publicaciones), "https://ej.uy/", repo)
    _, cuerpo, botones = t.enviados[0]
    assert str(cuerpo).startswith("<b>🔎 Encontramos el nombre que buscabas en un edicto.</b>\n\n")
    plano = " ".join(_plano(cuerpo).split())
    assert f"de los últimos {textos.meses_en_palabras(politicas.MESES_NOMBRE_EDICTOS)}" in plano
    assert " una" not in plano and "algunas" not in plano
    assert "otra persona que se llama igual" in plano
    assert not re.search(r"\d", plano), "ni el nombre ni números: pantalla bloqueada"
    assert botones == [[{"text": textos.EDICTOS_BOTON_VER, "url": "https://ej.uy/e/tok-edicto"}]]


def test_un_motivo_sin_texto_decidido_no_sale():
    with pytest.raises(KeyError):
        edictos.armar_aviso(aviso(motivo="otro"), "https://ej.uy/e/x")


def test_un_rechazo_permanente_bloquea_el_destino():
    repo = RepoFalso([])
    t = Anota(transporte.Resultado(ok=False, error="bot was blocked", permanente=True,
                                          bloquea=True))
    assert edictos.procesar(None, t, aviso(), "https://ej.uy", repo) == "fallido"
    assert ("bloqueado", 10) in repo.hecho


def test_un_error_blando_reintenta_y_agotado_falla():
    repo = RepoFalso([])
    blando = Anota(transporte.Resultado(ok=False, error="timeout"))
    assert edictos.procesar(None, blando, aviso(), "https://ej.uy", repo) == "reintentar"
    ultimo = aviso(intentos=politicas.MAX_INTENTOS - 1)
    assert edictos.procesar(None, blando, ultimo, "https://ej.uy", repo) == "fallido"


def test_solo_por_telegram_y_no_a_un_destino_bloqueado():
    repo, t = RepoFalso([]), Anota()
    assert edictos.procesar(None, t, aviso(destino_tipo="email"), "https://ej.uy", repo) == "fallido"
    assert edictos.procesar(None, t, aviso(bloqueado_at="ya"), "https://ej.uy", repo) == "fallido"
    assert t.enviados == []


def test_un_aviso_que_revienta_no_frena_a_los_demas():
    class Rompe(RepoFalso):
        def crear_token(self, conn, usuario_id, aviso_id):
            if aviso_id == 1:
                raise RuntimeError("roto")
            return super().crear_token(conn, usuario_id, aviso_id)
    repo = Rompe([aviso(id=1), aviso(id=2)])
    total = edictos.correr(None, Anota(), "https://ej.uy", repo=repo)
    assert total == {"error": 1, "enviado": 1}


def test_el_fin_de_un_rastreo_sin_coincidencias_sale_sin_enlace():
    """Sin este mensaje el silencio se lee como "no hay nada" (R8, decisión 2).
    B218: «no lo encontramos», con nuestro sujeto, nunca «no aparece» ni «no
    hay» (sección 5); sin «edicto» ni dígitos por la pantalla bloqueada."""
    from datetime import date
    repo, t = RepoFalso([]), Anota()
    a = aviso(publicaciones=[], fecha_desde=date(2099, 1, 5), fecha_hasta=date(2099, 2, 4))
    assert edictos.procesar(None, t, a, "https://ej.uy/", repo) == "enviado"
    _, cuerpo, botones = t.enviados[0]
    assert botones is None and ("token", 5, 9) not in repo.hecho
    assert str(cuerpo).startswith(
        "<b>🔎 No encontramos el nombre que buscabas en ningún edicto.</b>")
    plano = " ".join(_plano(cuerpo).split()).lower()
    assert "no encontramos" in plano and "puede estar escrito de otra forma" in plano
    assert not re.search(r"\d", plano), "ni el nombre ni números: pantalla bloqueada"
    assert "no aparece" not in plano and "no hay" not in plano
    assert _plano(textos.EDICTOS_AVISO_DIAS_SIN_LEER).strip() not in _plano(cuerpo)


@pytest.mark.parametrize("publicaciones", [[], [1133]])
def test_con_dias_sin_leer_lo_dice_y_sin_ellos_no(publicaciones):
    """B218: la línea de los días sin leer, SOLO cuando corresponde, con y sin
    coincidencias."""
    from datetime import date
    linea = " ".join(textos.EDICTOS_AVISO_DIAS_SIN_LEER.split())
    for dias, sale in (([date(2099, 1, 9)], True), ([], False)):
        t = Anota()
        a = aviso(publicaciones=publicaciones, fecha_desde=date(2099, 1, 5),
                  fecha_hasta=date(2099, 2, 4), dias_sin_leer=dias)
        edictos.procesar(None, t, a, "https://ej.uy/", RepoFalso([]))
        plano = " ".join(_plano(t.enviados[0][1]).split())
        assert (linea in plano) is sale
        assert "09/01/2099" not in plano, "dice que hubo, no cuáles"


def test_un_aviso_nuevo_nunca_sale_sin_enlace():
    """El "nuevo" existe solo si hubo coincidencia; la base lo exige."""
    t = Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo"), "https://ej.uy/", RepoFalso([]))
    assert t.enviados[0][2] is not None


# --- B9, pieza 2: el correo como canal ---------------------------------------

class TransporteCorreo:
    def __init__(self):
        self.mandados = []

    def enviar(self, mensaje):
        self.mandados.append(mensaje)
        return transporte.Resultado(ok=True, proveedor_id="x")


def _aviso_correo(**kw):
    base = dict(AVISO) if "AVISO" in globals() else {}
    base.update(id=1, usuario_id=7, destino_id=3, motivo="nuevo",
                publicaciones=[1], fechas=[], bloqueado_at=None,
                destino_tipo="email", chat_id="alguien@ejemplo.uy", intentos=0,
                fecha_desde=date_(2099, 9, 1), fecha_hasta=date_(2099, 9, 14),
                dias_sin_leer=[], publicaciones_leidas=10)
    base.update(kw)
    return base


class RepoCorreo:
    tokens = 0

    @classmethod
    def crear_token(cls, conn, usuario_id, aviso_id):
        cls.tokens += 1
        return "tok%d" % cls.tokens

    @staticmethod
    def marcar_enviado(conn, aviso_id, proveedor_id): pass
    @staticmethod
    def marcar_fallido(conn, aviso_id, error): RepoCorreo.fallos.append(error)
    @staticmethod
    def marcar_reintento(conn, aviso_id, error, espera): pass
    @staticmethod
    def bloquear_destino(conn, destino_id): pass
    fallos = []


def test_el_aviso_por_correo_sale_con_su_MIME():
    RepoCorreo.tokens, RepoCorreo.fallos = 0, []
    tr = TransporteCorreo()
    r = edictos.procesar(None, None, _aviso_correo(), "https://expe.com.uy",
                                repo=RepoCorreo, transporte_correo=tr,
                                remitente="avisos@expe.com.uy")
    assert r == "enviado" and len(tr.mandados) == 1
    msg = tr.mandados[0]
    assert msg["To"] == "alguien@ejemplo.uy"


def test_B676_el_correo_de_edictos_no_crea_un_token_de_cuenta():
    """Un token de cuenta es una credencial viva en la base: el correo de edictos no lo usa, así que no lo crea."""
    RepoCorreo.tokens, RepoCorreo.fallos = 0, []
    tr = TransporteCorreo()
    r = edictos.procesar(None, None, _aviso_correo(), "https://expe.com.uy",
                         repo=RepoCorreo, transporte_correo=tr, remitente="avisos@expe.com.uy")
    assert r == "enviado", "el doble no tiene `token_de_cuenta`: si se llamara, el envío fallaría"
    assert "/m/" not in tr.mandados[0].get_body(("plain",)).get_content()


def test_el_asunto_no_dice_de_que_se_trata():
    """R1. El asunto se ve en la pantalla bloqueada igual que un mensaje de
    chat, y ahí no puede decir de qué se trata ni nombrar a nadie. Y NO LLEVA LA
    PALABRA "EDICTO", que es lo que el mensaje del bot tampoco dice."""
    RepoCorreo.tokens, RepoCorreo.fallos = 0, []
    tr = TransporteCorreo()
    edictos.procesar(None, None, _aviso_correo(), "https://expe.com.uy",
                            repo=RepoCorreo, transporte_correo=tr,
                            remitente="avisos@expe.com.uy")
    asunto = tr.mandados[0]["Subject"]
    for prohibido in ("edicto", "Edicto", "juzgado", "expediente"):
        assert prohibido not in asunto, asunto
    assert not any(c.isdigit() for c in asunto), asunto


def test_por_correo_el_fin_de_busqueda_dice_busqueda_terminada_y_sin_etiquetas():
    """B218, también en el correo: todo fin de búsqueda —con o sin
    coincidencias— lleva «Búsqueda terminada» de asunto, y el cuerpo no trae
    la negrita de Telegram escrita como etiquetas."""
    for publicaciones in ([1133], []):
        RepoCorreo.tokens, RepoCorreo.fallos = 0, []
        tr = TransporteCorreo()
        edictos.procesar(None, None, _aviso_correo(motivo="rastreo", publicaciones=publicaciones),
                         "https://expe.com.uy", repo=RepoCorreo, transporte_correo=tr,
                         remitente="avisos@expe.com.uy")
        msg = tr.mandados[0]
        assert msg["Subject"] == textos.EDICTOS_ASUNTO_FIN == "Búsqueda terminada"
        cuerpo = msg.get_content()
        # B254: el cuerpo abre con la respuesta, y el ASUNTO sigue siendo
        # neutro —es lo que se ve en la pantalla bloqueada de un correo—.
        assert "🔎" not in cuerpo and "<b>" not in cuerpo   # B651: ningún correo lleva emoji (la lupa se queda en Telegram)
        assert ("Encontramos" if publicaciones else "no apareció") in cuerpo


def test_TODO_correo_lleva_la_salida_incluido_el_fin_sin_coincidencias():
    """La falla que B33 arregló para el alta: un aviso sin salida es peor
    cuanto más tarda el siguiente. El fin de un rastreo no lleva enlace de ver,
    así que el token de apagar es OTRO y no depende de aquel."""
    for aviso in (_aviso_correo(), _aviso_correo(motivo="rastreo", publicaciones=[])):
        RepoCorreo.tokens, RepoCorreo.fallos = 0, []
        tr = TransporteCorreo()
        edictos.procesar(None, None, aviso, "https://expe.com.uy",
                                repo=RepoCorreo, transporte_correo=tr,
                                remitente="avisos@expe.com.uy")
        msg = tr.mandados[0]
        assert "/apagar" in msg.get_content(), aviso["motivo"]
        assert "/apagar" in msg["List-Unsubscribe"], aviso["motivo"]
        assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_sin_transporte_de_correo_el_aviso_no_se_pierde_en_silencio():
    """Falla con su motivo en vez de mandarlo por el canal equivocado."""
    RepoCorreo.tokens, RepoCorreo.fallos = 0, []
    r = edictos.procesar(None, None, _aviso_correo(), "https://expe.com.uy",
                                repo=RepoCorreo)
    assert r == "fallido" and RepoCorreo.fallos == ["sin transporte de correo"]


def test_un_destino_de_otro_tipo_sigue_fallando():
    RepoCorreo.tokens, RepoCorreo.fallos = 0, []
    r = edictos.procesar(None, None, _aviso_correo(destino_tipo="paloma"),
                                "https://expe.com.uy", repo=RepoCorreo)
    assert r == "fallido"


def test_un_error_permanente_nuestro_no_bloquea_el_destino():
    """B126: lo que pasó en la prueba de B56. Un botón mal armado dio 400 y el
    despacho bloqueó el chat de la persona para siempre."""
    t = Anota(transporte.Resultado(ok=False, error="400 Bad Request", permanente=True))
    repo = RepoFalso([])
    assert edictos.procesar(None, t, aviso(), "https://ej.uy", repo) == "fallido"
    assert ("bloqueado", 10) not in repo.hecho


def test_el_aviso_de_demora_sale_sin_enlace_y_sin_token():
    """B180 (b), 20/09/2026. No hay ninguna página que mostrar: la búsqueda
    todavía no se hizo. Un token creado para nada es una credencial viva de más
    en un chat, y el botón llevaría a una página vacía (sección 6).
    """
    repo = RepoFalso([aviso(motivo="demora", publicaciones=[])])
    t = Anota()
    assert edictos.correr(None, t, "https://expe.com.uy", repo=repo) == {"enviado": 1}
    chat, texto, botones = t.enviados[0]
    assert texto == textos.EDICTOS_AVISO_DEMORA
    assert botones == []
    assert not any(h[0] == "token" for h in repo.hecho), "no se crea ninguna credencial"
    assert "/e/" not in texto


# LOS INTENTOS SE FUERON (B284, 27/09/2026), Y CON ELLOS LA PREGUNTA Y LOS DOS
# BOTONES DEL AVISO. El cupo de la tabla B reemplazó al contador, así que
# «¿Alguno de estos es el que buscabas?» no tiene a qué contestar. ESTE TEST
# MIRA LA DIRECCIÓN QUE IMPORTA: que el aviso del fin de una búsqueda no sume
# nada al enlace, que es por donde volverían.
def test_el_aviso_del_rastreo_no_pregunta_nada_ni_suma_botones():
    for publicaciones in ([1133], []):
        repo = RepoFalso([aviso(publicaciones=publicaciones)])
        t = Anota()
        edictos.correr(None, t, "https://expe.com.uy", repo=repo)
        _, texto, botones = t.enviados[0]
        assert "¿" not in texto, "ninguna pregunta"
        filas = botones or []
        assert len(filas) <= 1, "solo la fila del enlace, si la hay"
        assert not [b for fila in filas for b in fila if "callback_data" in b]


def test_un_reenvio_pedido_no_anuncia_una_busqueda_que_termino(monkeypatch):
    """B266 (24/09/2026): el mismo aviso, mandado de nuevo porque la persona lo
    pidió, no puede decir que la búsqueda terminó —eso pasó hace una semana
    (14.5)—. Dice que va de nuevo el enlace, y el enlace es NUEVO: el despacho
    crea otro token, que es el mecanismo que se reusa."""
    repo, t = RepoFalso([]), Anota()
    assert edictos.procesar(None, t, aviso(reenvios=1), "https://ej.uy/", repo) == "enviado"
    _, cuerpo, botones = t.enviados[0]
    assert cuerpo == textos.EDICTOS_AVISO_REENVIO
    assert textos.EDICTOS_FIN_ENCONTRADO not in _plano(cuerpo)
    assert botones == [[{"text": textos.EDICTOS_BOTON_VER,
                         "url": "https://ej.uy/e/tok-edicto"}]]
    assert ("token", 5, 9) in repo.hecho, "el enlace es nuevo, no el viejo"


def test_el_aviso_de_tope_dice_que_manana_y_no_culpa_al_poder_judicial():
    """B274 (25/09/2026): el tope es NUESTRO —cuántas búsquedas resolvemos por
    día— y se hacen sobre el archivo que ya está en disco, sin pedirle nada a
    nadie. Decir «se llegó al tope de consultas al Poder Judicial» le
    atribuiría a la fuente un límite que no puso (14.5).

    Y dice CUÁNDO, que es lo que lo separa de la demora: ahí falta material y no
    se puede decir; acá faltó lugar en el día y es mañana."""
    repo, t = RepoFalso([]), Anota()
    assert edictos.procesar(None, t, aviso(motivo="tope", publicaciones=[]),
                            "https://ej.uy/", repo) == "enviado"
    _, cuerpo, botones = t.enviados[0]
    plano = _plano(cuerpo)
    # B605 (2): ya no promete «mañana» (con más pedidos que el tope diario puede ser el tercer día): dice «en los próximos días»
    assert "mañana" not in plano and "en los próximos días" in plano
    assert "Poder Judicial" not in plano, "el tope no es de ellos"
    assert botones == [] and not any(h[0] == "token" for h in repo.hecho), \
        "sin página que mostrar, no se crea un token"

# --- EL AVISO DEL EDICTO ENCONTRADO POR IUE (ETAPA 3 DE B269) -----------------

def test_el_aviso_por_IUE_abre_con_la_respuesta_y_dice_edicto():
    """La forma de B254, y la primera línea es DISTINTA de la del nombre: quien
    la recibe en medio de otra conversación tiene que saber de qué le hablamos,
    y «el nombre que buscabas» por este camino sería falso."""
    repo, t = RepoFalso([]), Anota()
    assert edictos.procesar(None, t, aviso(motivo="nuevo", suscripcion_id=7),
                            "https://ej.uy/", repo) == "enviado"
    _chat, cuerpo, botones = t.enviados[0]
    primera = _plano(cuerpo).splitlines()[0]
    assert primera == textos.EDICTOS_FIN_ENCONTRADO_IUE
    assert primera != textos.EDICTOS_FIN_ENCONTRADO
    assert botones == [[{"text": textos.EDICTOS_BOTON_VER,
                         "url": "https://ej.uy/e/tok-edicto"}]]


def test_el_aviso_por_IUE_lleva_EL_ALIAS_Y_NUNCA_LA_IUE():
    """R1: el número de expediente no viaja por ningún canal, y el aviso se lee
    en una pantalla bloqueada. El alias lo puso la persona."""
    repo, t = RepoFalso([]), Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo", suscripcion_id=7),
                     "https://ej.uy/", repo)
    plano = _plano(t.enviados[0][1])
    assert '«divorcio inventado»' in plano
    assert not re.search(r"\d{1,4}\s*-\s*\d{1,6}\s*/\s*\d{4}", plano)


def test_sin_alias_el_aviso_por_IUE_dice_menos_en_vez_de_comillas_vacias():
    """La columna es `not null`, así que no debería pasar; si pasa, el mensaje
    no sale con un par de comillas vacías adentro."""
    repo, t = RepoFalso([], alias=None), Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo", suscripcion_id=7),
                     "https://ej.uy/", repo)
    plano = _plano(t.enviados[0][1])
    assert '""' not in plano and textos.EDICTOS_AVISO_NUEVO in plano


def test_un_aviso_por_nombre_sigue_sin_preguntarle_el_alias_a_la_base():
    """Un viaje por aviso que no es de ningún expediente sería uno de más, y
    `suscripcion_id` nulo es el dato correcto ahí (14.6)."""
    repo, t = RepoFalso([]), Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo"), "https://ej.uy/", repo)
    assert ("alias", 7) not in repo.hecho


def test_sin_coincidencias_por_IUE_no_habla_de_ningun_nombre_ni_de_seis_meses():
    """B269 etapa 4: el mensaje que más veces va a salir.

    La mayoría de los expedientes no tiene ningún edicto, así que este es el
    primero que recibe quien acaba de dar de alta. EL DEL NOMBRE NO SIRVE: dice
    «el nombre que buscabas» —falso por este camino— e invita a probar otra
    variante, que no se le puede pedir a un número; y su ventana es la de seis
    meses, cuando por IUE se miran los doce del archivo.

    Y DICE QUÉ NO MIRAMOS, que es lo que el responsable contestó en (g): un
    edicto también sale en el Diario Oficial y en un diario de la zona.
    """
    texto, botones = edictos.armar_fin_sin_coincidencias(
        aviso(motivo="rastreo", publicaciones=[], suscripcion_id=4), "divorcio")
    import marcado
    plano = marcado.sin_marcas(texto)
    assert plano.startswith(textos.EDICTOS_FIN_SIN_COINCIDENCIAS_IUE)
    assert "divorcio" in plano
    assert "doce meses" in plano, "la ventana es la del archivo, no la del nombre"
    assert "seis meses" not in plano
    assert "nombre" not in plano, "por este camino no hay ningún nombre"
    assert "Diario Oficial" in plano
    assert botones is None, "sin coincidencias no hay nada que mostrar: sin enlace"


def test_sin_coincidencias_por_nombre_sigue_igual():
    """La otra mitad: el reparto por IUE no puede cambiarle el texto al camino
    por nombre, que es el que ya estaba aprobado."""
    texto, _ = edictos.armar_fin_sin_coincidencias(
        aviso(motivo="rastreo", publicaciones=[]))
    import marcado
    plano = marcado.sin_marcas(texto)
    assert plano.startswith(textos.EDICTOS_FIN_SIN_COINCIDENCIAS)
    assert textos.meses_en_palabras(politicas.MESES_NOMBRE_EDICTOS) in plano


def test_con_varios_edictos_el_aviso_DICE_CUANTOS(monkeypatch):
    """B308: «un edicto» cuando son tres dice algo falso en la línea que B254
    dejó como la respuesta, y es la primera —y a veces la única— que se lee en
    una pantalla bloqueada.

    CUENTA EDICTOS Y NO APARICIONES, que es la distinción entera: un edicto se
    publica diez días hábiles (artículo 89), así que las cinco posiciones de
    acá son DOS edictos, no cinco. Los distinguen las huellas de B307, que es la
    misma unidad con la que la página los agrupa.
    """
    repo, t = RepoFalso([]), Anota()
    a = aviso(motivo="nuevo", suscripcion_id=7,
              publicaciones=[500, 501, 502, 503, 504],
              huellas=["aaa", "aaa", "aaa", "bbb", "bbb"])
    assert edictos.procesar(None, t, a, "https://ej.uy/", repo) == "enviado"
    primera = _plano(t.enviados[0][1]).splitlines()[0]
    assert primera == textos.EDICTOS_FIN_ENCONTRADOS_IUE.format(n=2), primera
    assert "500" not in primera and "5 " not in primera


def test_sin_huellas_el_aviso_NO_AFIRMA_NINGUN_NUMERO():
    """Un aviso escrito antes de la migración 024 no las tiene, así que el número
    no se conoce. Decir «un edicto» sería afirmar un número que no podemos
    contar (14.5): sale el texto que ya estaba, que no afirma ninguno."""
    repo, t = RepoFalso([]), Anota()
    a = aviso(motivo="nuevo", suscripcion_id=7, publicaciones=[500, 501], huellas=None)
    assert edictos.procesar(None, t, a, "https://ej.uy/", repo) == "enviado"
    assert _plano(t.enviados[0][1]).splitlines()[0] == textos.EDICTOS_FIN_ENCONTRADO_IUE
    assert edictos.cuantos_edictos(a) is None


def test_un_edicto_en_diez_publicaciones_sigue_siendo_UNO():
    """EL CASO NORMAL, y es el que un conteo por publicaciones habría arruinado:
    el mismo edicto diez días seguidos son diez posiciones y una sola huella."""
    a = aviso(motivo="rastreo", suscripcion_id=7,
              publicaciones=list(range(500, 510)), huellas=["aaa"] * 10)
    assert edictos.cuantos_edictos(a) == 1
    repo, t = RepoFalso([]), Anota()
    edictos.procesar(None, t, a, "https://ej.uy/", repo)
    assert _plano(t.enviados[0][1]).splitlines()[0] == textos.EDICTOS_FIN_ENCONTRADO_IUE


# --- EL ALIAS DEL NOMBRE EN EL AVISO (B269 etapa 5, decisión 5) ---------------

def test_el_aviso_nuevo_por_nombre_dice_el_alias_y_nunca_el_nombre():
    repo, t = RepoFalso([], alias_nombre="mamá"), Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo", seguimiento_id=11),
                     "https://ej.uy/", repo)
    chat, cuerpo, botones = t.enviados[0]
    assert cuerpo == textos.EDICTOS_AVISO_NUEVO_NOMBRE.format(alias="mamá")
    assert "vigilás como «mamá»" in cuerpo
    assert ("alias_nombre", 11) in repo.hecho
    assert ("alias", 7) not in repo.hecho, "el alias de un expediente no se pide"


def test_el_fin_de_la_busqueda_por_nombre_suma_la_linea_del_alias():
    repo, t = RepoFalso([], alias_nombre="yo"), Anota()
    edictos.procesar(None, t, aviso(motivo="rastreo", seguimiento_id=12),
                     "https://ej.uy/", repo)
    cuerpo = _plano(t.enviados[0][1])
    assert textos.EDICTOS_NOMBRE_ALIAS.format(alias="yo") in cuerpo
    sin = Anota()
    edictos.procesar(None, sin, aviso(motivo="rastreo", publicaciones=[],
                                      seguimiento_id=12), "https://ej.uy/", repo)
    assert textos.EDICTOS_NOMBRE_ALIAS.format(alias="yo") in _plano(sin.enviados[0][1]), (
        "también el que no encontró nada: con dos nombres, sin esto no se sabe de cuál es")


def test_el_aviso_de_una_busqueda_suelta_no_dice_que_vigilas_ese_nombre():
    """B624 A2: una búsqueda de una sola vez es una fila de
    `edictos_seguimientos` con alias automático. Decirle «Es el nombre que
    vigilás como «…»» afirma una vigilancia que no pidió y refuerza la
    creencia falsa de A1. Con coincidencias y sin ellas."""
    repo = RepoFalso([], alias_nombre="nombre 1", solo_busqueda=True)
    for kw in ({}, {"publicaciones": []}):
        t = Anota()
        edictos.procesar(None, t, aviso(motivo="rastreo", seguimiento_id=12, **kw),
                         "https://ej.uy/", repo)
        cuerpo = _plano(t.enviados[0][1])
        assert textos.EDICTOS_NOMBRE_BUSQUEDA == "Es la búsqueda que pediste."
        assert "Es la búsqueda que pediste." in cuerpo
        assert "vigilás" not in cuerpo and "«nombre 1»" not in cuerpo


def test_un_aviso_por_nombre_sin_fila_dice_lo_de_antes_y_no_comillas_vacias():
    """Un aviso de antes de la migración 027 que no se pudo rellenar. Dice menos
    en vez de decir algo raro (14.6)."""
    repo, t = RepoFalso([]), Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo", seguimiento_id=None),
                     "https://ej.uy/", repo)
    assert t.enviados[0][1] == textos.EDICTOS_AVISO_NUEVO
    assert not any(h[0] == "alias_nombre" for h in repo.hecho)


def test_el_aviso_por_iue_sigue_usando_el_alias_de_la_suscripcion():
    repo, t = RepoFalso([], alias="divorcio inventado"), Anota()
    edictos.procesar(None, t, aviso(motivo="nuevo", suscripcion_id=7),
                     "https://ej.uy/", repo)
    assert "divorcio inventado" in _plano(t.enviados[0][1])
    assert not any(h[0] == "alias_nombre" for h in repo.hecho)


def test_B624_M14_el_fin_sin_coincidencias_dice_como_probar_otro_nombre_y_si_seguimos_mirando():
    """«Probá también con ese» no decía cómo. Con un nombre vigilado se suma que seguimos mirando las publicaciones nuevas; con una búsqueda de una
    sola vez NO (no mira nada después: decirlo sería afirmar una vigilancia que no hay, 14.5)."""
    for solo, sigue in ((False, True), (True, False)):
        repo, t = RepoFalso([], alias_nombre="mamá", solo_busqueda=solo), Anota()
        edictos.procesar(None, t, aviso(motivo="rastreo", publicaciones=[], seguimiento_id=12),
                         "https://ej.uy/", repo)
        cuerpo = " ".join(_plano(t.enviados[0][1]).split())
        assert textos.EDICTOS_PROBAR_OTRO_NOMBRE in cuerpo and "/buscar_edictos" in cuerpo
        assert (textos.EDICTOS_SIGUE_MIRANDO in cuerpo) is sigue, cuerpo
