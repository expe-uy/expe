"""
Bot: parser y sesión.

Lo que más importa acá es lo que el bot NO hace: no interpreta, no adivina, y
cualquier cosa que no sea un comando exacto contesta la ayuda.
"""

import re
from datetime import date, datetime, timedelta

import dobles
import psycopg
import pytest

import fechas
import politicas
import marcado
import textos
from bot import comandos, sesion
from telegram import api as mod_api

AHORA = datetime.now(politicas.TZ)


# --- parser: tolerancia de tipeo, cero tolerancia de significado ------------

@pytest.mark.parametrize("texto, esperado", [
    ("ayuda", comandos.AYUDA), ("AYUDA", comandos.AYUDA), ("  Ayuda  ", comandos.AYUDA),
    ("baja", comandos.BAJA), ("BAJA", comandos.BAJA), ("Baja", comandos.BAJA),
    ("si", comandos.SI), ("SÍ", comandos.SI), ("Sí", comandos.SI),
    ("mis expedientes", comandos.LISTA), ("MIS  EXPEDIENTES", comandos.LISTA),
    ("borrar todo", comandos.BORRAR),
    ("mas", comandos.MAS), ("MENOS", comandos.MENOS),
])
def test_el_tipeo_no_cambia_el_comando(texto, esperado):
    assert comandos.parsear(texto).nombre == esperado


@pytest.mark.parametrize("texto", [
    "quiero darme de baja",
    "me querés dar de baja por favor",
    "baja dos",
    "cuál es mi expediente",
    "qué tengo que hacer ahora",
    "hola",
    "gracias",
    "",
])
def test_el_significado_no_se_interpreta(texto):
    """Si el bot conversa, la gente le pregunta qué hacer con su caso, y ahí
    no hay respuesta buena."""
    assert comandos.parsear(texto).nombre == comandos.DESCONOCIDO


@pytest.mark.parametrize("texto, canonica", [
    ("999-99999/2099", "999-99999/2099"),
    ("999 - 99999 / 2099", "999-99999/2099"),
    ("  02-88888/2088  ", "02-88888/2088"),
])
def test_iue_y_sus_variantes_de_tipeo(texto, canonica):
    c = comandos.parsear(texto)
    assert c.nombre == comandos.IUE and c.argumento == canonica


@pytest.mark.parametrize("texto", ["999-99999/99", "999/2099", "12-34-56", "999-99999"])
def test_iue_mal_formada_se_distingue_de_un_texto_cualquiera(texto):
    """Para mostrar el formato con un ejemplo, no un 'no entendí'."""
    assert comandos.parsear(texto).nombre == comandos.IUE_INVALIDA


# --- Copiado y pegado ------------------------------------------------------

@pytest.mark.parametrize("texto", [
    "IUE: 999-99999/2099",
    "Expediente 999-99999/2099",
    "Expediente Nº 999-99999/2099 - Juzgado Letrado",
    "mi expediente es el 999-99999/2099 gracias",
    "  999 - 99999 / 2099  ",
])
def test_extrae_la_iue_de_un_texto_que_la_contiene(texto):
    """Encontrar una cadena con forma exacta no es interpretar: es lo mismo
    que tolerar espacios. Alguien copia y pega desde la web del PJ."""
    c = comandos.parsear(texto)
    assert c.nombre == comandos.IUE and c.argumento == "999-99999/2099"


def test_dos_iues_distintas_no_se_adivinan():
    """La condición para que extraer sea seguro es que haya una sola."""
    c = comandos.parsear("tengo el 999-99999/2099 y el 02-88888/2088")
    assert c.nombre == comandos.IUE_AMBIGUA


def test_la_misma_iue_repetida_no_es_ambigua():
    c = comandos.parsear("el 999-99999/2099, repito: 999-99999/2099")
    assert c.nombre == comandos.IUE and c.argumento == "999-99999/2099"


@pytest.mark.parametrize("texto", ["12345-6/2020", "999-99999/20999", "x999-99999/2099x"])
def test_no_recorta_pedazos_de_un_numero_mas_largo(texto):
    """Si extrajera pedazos, mandaría a alguien a un expediente que no es el
    suyo."""
    assert comandos.parsear(texto).nombre != comandos.IUE


def test_el_alias_no_puede_llevar_una_iue_ni_en_el_medio():
    assert comandos.contiene_iue("mi divorcio 999-99999/2099")
    assert not comandos.contiene_iue("divorcio")


def test_baja_con_y_sin_numero():
    assert comandos.parsear("BAJA").posicion is None
    assert comandos.parsear("baja 2").posicion == 2


def test_el_alias_conserva_como_lo_escribio_la_persona():
    assert comandos.parsear("alias Mi Divorcio").argumento == "Mi Divorcio"
    assert comandos.parsear("ALIAS  pensión ").argumento == "pensión"


def test_el_alias_se_recorta():
    largo = "x" * 100
    assert len(comandos.parsear(f"ALIAS {largo}").argumento) == comandos.MAX_ALIAS


# --- Sesión ------------------------------------------------------------------

class RepoFalso:
    def __init__(self, activas=(), ultima=None, iue_pendiente=None,
                 confirmacion=None, confirmacion_id=None, confirmacion_at=None,
                 falla_alta=None, ya_activa=False, revivida=False,
                 decretos=(), movs=(), eligiendo=None, eligiendo_arg=None,
                 eligiendo_id=None):
        # El seguimiento de edictos, como lo devuelve el real: la fila o None.
        self.seguimiento = None
        self._activas = list(activas)
        self._ultima = ultima
        self._estado = {"iue_pendiente": iue_pendiente,
                        "confirmacion": confirmacion,
                        "confirmacion_id": confirmacion_id,
                        # El real la sella en `now()` cada vez que guarda una
                        # confirmación: un estado con `confirmacion` y sin
                        # `confirmacion_at` no lo puede producir. Sin este
                        # default, un test que arma una confirmación sin
                        # fecha ejercita la rama de "vencida" creyendo que
                        # ejercita la de "vigente" (sección 14).
                        "confirmacion_at": (
                            confirmacion_at
                            or (AHORA if confirmacion else None)),
                        "eligiendo": eligiendo, "eligiendo_id": eligiendo_id,
                        "eligiendo_arg": eligiendo_arg,
                        # El real lo sella en `now()` en cada escritura, y de
                        # ahí sale el vencimiento de la pregunta abierta. Un
                        # doble que no lo sellara dejaría sin ejercer todo el
                        # camino (sección 14: el doble que inventa conducta).
                        "actualizado_at": datetime.now(politicas.TZ)}
        self._falla_alta = falla_alta
        self._ya_activa = ya_activa
        self._revivida = revivida
        self._decretos = list(decretos)
        self._movs = list(movs)
        self.hecho = []
        self._visto_at = datetime.now(politicas.TZ)

    def seguimiento_edictos(self, conn, usuario_id):
        return self.seguimiento

    # Por defecto la cuenta de prueba tiene correo, como las de los tests de antes; `con_correo = False` es la de solo Telegram.
    con_correo = True

    def tiene_correo(self, conn, usuario_id):
        return self.con_correo

    # LO QUE EL REAL TIENE DESDE LA ETAPA 5, con la firma que tiene. El
    # real no devuelve el nombre en la lista (eso es R8) y el doble tampoco: si
    # lo trajera, un test podría pasar sobre una pantalla que lo muestra (14.3).
    def _filas_edictos(self):
        if getattr(self, "seguimientos", None):
            return list(self.seguimientos)
        return ([{"id": 11, "alias": "nombre 1", "solo_busqueda": False,
                  "rastreo_pedido_at": None, "rastreo_hecho_at": None,
                  **self.seguimiento}] if self.seguimiento else [])

    def nombres_vigilados(self, conn, usuario_id):
        claves = ("id", "alias", "rastreo_pedido_at", "rastreo_hecho_at",
                  "solo_busqueda")
        return [{k: f.get(k) for k in claves} for f in self._filas_edictos()]

    def nombre_vigilado(self, conn, usuario_id, seg_id):
        return next((f for f in self._filas_edictos() if f["id"] == seg_id), None)

    def cuantos_nombres_vigilados(self, conn, usuario_id):
        return len(self._filas_edictos())

    def estado(self, conn, usuario_id):
        return dict(self._estado)

    def sumar_intento(self, conn, usuario_id):
        self._estado["intentos"] = self._estado.get("intentos", 0) + 1
        return self._estado["intentos"]

    def guardar_estado(self, conn, usuario_id, iue_pendiente=None,
                       confirmacion=None, confirmacion_id=None,
                       eligiendo=None, eligiendo_id=None, eligiendo_arg=None):
        self._estado = {"iue_pendiente": iue_pendiente,
                        "confirmacion": confirmacion,
                        "confirmacion_id": confirmacion_id,
                        "confirmacion_at": AHORA if confirmacion else None,
                        "eligiendo": eligiendo, "eligiendo_id": eligiendo_id,
                        "eligiendo_arg": eligiendo_arg,
                        # El real lo sella en `now()` en cada escritura, y de
                        # ahí sale el vencimiento de la pregunta abierta. Un
                        # doble que no lo sellara dejaría sin ejercer todo el
                        # camino (sección 14: el doble que inventa conducta).
                        "actualizado_at": datetime.now(politicas.TZ)}
        # La tupla queda en tres: `eligiendo` se mira en `_estado`, para no
        # tocar las aserciones que ya existen sobre este registro.
        self.hecho.append(("estado", iue_pendiente, confirmacion))

    def desaparecido(self, conn, expediente_id):
        """Si dejó de aparecer. El real lee `estado` de `expedientes`; los dobles, nunca."""
        return (False, None)

    def visto_at(self, conn, expediente_id):
        """Cuándo miramos el expediente. El real lo lee de `expedientes`.

        Devuelve un momento y no None: con None la línea de "lo
        miramos tal día" desaparece, y los tests que verifican que SÍ sale
        pasarían en verde sin ejercerla (sección 14).
        """
        return self._visto_at

    def expediente_para_refrescar(self, conn, expediente_id, desde):
        """Sin gancho al PJ no hay refresco. Con `refrescable`, la lectura sí
        consulta: lo necesitan los tests de los abogados, que vuelven de esa
        consulta y no se guardan en ningún lado (B84)."""
        if not getattr(self, "refrescable", False):
            return None
        return {"id": expediente_id, "iue": "999-99999/2099"}

    def suscripciones(self, conn, usuario_id):
        return list(self._activas)

    def ultima_avisada(self, conn, usuario_id):
        return self._ultima

    def alta(self, conn, usuario_id, iue, iue_original, sede, optin_texto,
             ultimo_mov_at=None, movimientos=(), alias=None):
        if self._falla_alta:
            raise self._falla_alta
        self.hecho.append(("alta", iue, optin_texto, sede, ultimo_mov_at,
                           list(movimientos)))
        # None = ya la sigue activa. El repositorio real lo devuelve así en vez
        # de tirar UniqueViolation, porque una baja se puede revertir.
        if self._ya_activa:
            return None
        nueva = {"id": 1, "alias": "expediente 1", "revivida": self._revivida}
        # El real la deja visible en `suscripciones` inmediatamente, y de ahí
        # sale el "seguís N de 3" del mensaje de alta. Un doble que no la
        # sumara diría "0 de 3" justo después de dar de alta una.
        self._activas = list(self._activas) + [
            dict(nueva, nivel=politicas.NIVEL_INICIAL, iue=iue,
                 expediente_id=7)]
        return nueva

    def decretos(self, conn, expediente_id, limite=None):
        # Como el real: None son todos, y quien pide menos recibe menos.
        filas = list(self._decretos)
        return filas if limite is None else filas[:limite]

    def dias_con_actividad(self, conn, expediente_id, cuantos):
        return list(self._movs)[:cuantos * 3]

    def edictos_del_expediente(self, conn, suscripcion_id):
        """Vacío por defecto, que es el caso de casi todos los
        expedientes; los tests que lo prueban lo sobreescriben."""
        return list(getattr(self, "edictos", ()))

    def token_de_vista(self, conn, suscripcion_id, vence_at, minimo_dias=0):
        return "tok-vista"

    def baja(self, conn, sid): self.hecho.append(("baja", sid))
    def poner_alias(self, conn, sid, alias): self.hecho.append(("alias", sid, alias))
    def cambiar_nivel(self, conn, sid, nivel): self.hecho.append(("nivel", sid, nivel))
    def reactivar(self, conn, sid): self.hecho.append(("reactivar", sid))
    def borrar_todo(self, conn, uid): self.hecho.append(("borrar", uid))
    def alias_de(self, conn, suscripcion_id):
        return next((s["alias"] for s in self._activas
                     if s["id"] == suscripcion_id), "ese expediente")

    def por_alias(self, conn, uid, alias):
        # IMITA AL REAL (`lower(alias) = lower(%s)`): sin distinguir mayúsculas.
        return next((s for s in self._activas if s["alias"].lower() == alias.lower()), None)


def sus(id, alias, **extra):
    base = {"id": id, "alias": alias, "nivel": "CLAVE", "iue": "999-99999/2099",
            "expediente_id": 7,
            # EL INTERRUPTOR DE EDICTOS VIENE SIEMPRE: la
            # columna tiene default en la base, así que una fila real nunca
            # llega sin él. Un doble que lo dejara afuera dejaría a los casos
            # eligiendo si viene (14.3, un doble que no imita al real).
            "edictos_avisar": True,
            "sede": "Jdo.Ldo. Ejemplo 2ºT", "ultimo_mov_at": date(2026, 9, 3)}
    base.update(extra)
    return base


def ws(estado="DATOS DEL EXPEDIENTE"):
    return lambda iue: {"estado": estado, "sede": "Jdo.Ldo. Ejemplo 2ºT",
                        "ultimo_mov_at": date(2026, 9, 3)}


def responder(repo, texto, consultar=None, conn=None, **extra):
    return sesion.responder(conn or dobles.ConexionFalsa(), repo, 1, texto,
                            consultar or ws(), **extra)


def test_lo_que_no_es_comando_contesta_la_ayuda():
    assert responder(RepoFalso(), "quiero darme de baja") == textos.BOT_NO_ENTENDI


def test_ayuda():
    assert responder(RepoFalso(), "ayuda") == sesion.ayuda()


def test_iue_encontrada_propone_y_guarda_el_pendiente():
    repo = RepoFalso()
    r = responder(repo, "999-99999/2099")
    assert "Juzgado Letrado de Ejemplo de 2º Turno" in r and textos.BOT_RECONOCES in r
    assert ("estado", "999-99999/2099", None) in repo.hecho


def test_expediente_con_reserva_no_se_puede_seguir():
    repo = RepoFalso()
    r = responder(repo, "999-99999/2099", ws("EL EXPEDIENTE MANTIENE RESERVA"))
    assert r == textos.BOT_RESERVA
    assert repo.hecho == []   # No queda nada pendiente de confirmar


def test_expediente_inexistente():
    r = responder(RepoFalso(), "999-99999/2099",
                  ws("NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA"))
    # Sin `enlace_pj` sale la variante que nombra el sitio del PJ en texto
    assert r == textos.BOT_NO_ENCONTRADO_SIN_LINK


def test_el_formato_se_muestra_DENTRO_DEL_ALTA_Y_NO_FUERA():
    """Un número suelto es un alta solo donde el bot lo pidió; fuera de ahí no se supone."""
    # Fuera del flujo: lo mismo que cualquier texto que no es un comando.
    assert responder(RepoFalso(), "999-99999/99") == textos.BOT_NO_ENTENDI
    assert responder(RepoFalso(), "123") == textos.BOT_NO_ENTENDI

    # Dentro: el bot acaba de pedir el número.
    repo = RepoFalso()
    assert responder(repo, "alta") == textos.BOT_ALTA_SIN_NUMERO
    assert responder(repo, "999-99999/99") == textos.BOT_IUE_MAL_FORMADA
    # Y con el comando escrito, aunque no venga de la pregunta.
    assert responder(RepoFalso(), "alta hola") == textos.BOT_IUE_MAL_FORMADA


def test_el_cuarto_expediente_no_se_ofrece_pero_la_consulta_se_contesta():
    """La consulta puntual no consume cupo: se responde igual, lo que no se
    ofrece es seguirlo."""
    # LAS TRES SEGUIDAS SON OTRAS, que es lo que dice el nombre del test: un
    # CUARTO expediente. Con la misma IUE en las tres, lo que se ejercía era
    # "ya lo seguís" y no el tope, que tiene su propio test más abajo.
    repo = RepoFalso(activas=[sus(1, "a", iue="999-11111/2099"),
                              sus(2, "b", iue="999-22222/2099"),
                              sus(3, "c", iue="999-33333/2099")])
    r = responder(repo, "999-99999/2099")
    assert "Juzgado Letrado de Ejemplo de 2º Turno" in r
    assert "el máximo" in r
    assert textos.BOT_RECONOCES not in r
    # No queda ninguna elección abierta: no se ofrece cambiar uno por otro.
    assert all(h[0] == "estado" for h in repo.hecho), repo.hecho
    assert repo.estado(None, 1).get("eligiendo") is None
    assert not any(h[0] == "alta" for h in repo.hecho)


def test_un_expediente_que_ya_se_sigue_se_dice_en_la_primera_pantalla():
    """Un expediente que ya se sigue se dice en la primera pantalla: se contesta la consulta y no se ofrece seguirlo."""
    repo = RepoFalso(activas=[sus(1, "Cautelar")])
    r = responder(repo, "999-99999/2099")
    assert "Juzgado Letrado de Ejemplo de 2º Turno" in r, "la consulta se contesta"
    assert 'ya lo estás siguiendo, como «Cautelar»' in r
    assert textos.BOT_RECONOCES not in r, "no se pregunta si lo reconoce, que es ofrecer seguirlo (B527)"
    assert repo.hecho == []


def test_si_da_de_alta_y_guarda_el_optin_literal():
    # CON `donde` VACÍO : este expediente no tiene movimientos, así que no hay un lugar que decir y el mensaje queda
    # como era. Lo que se agrega cuando sí hay lo miran los dos tests de abajo. El «sí» es al reconocimiento, que es
    # la única pregunta; el alta termina con la del nombre.
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    # La confirmación es una oración, y con el seguimiento de edictos prendido, la de los edictos.
    promesa = textos.BOT_ALTA_HECHA + (" " + textos.BOT_ALTA_EDICTOS if politicas.EDICTOS_ACTIVO else "")
    assert responder(repo, "sí") == promesa + "\n\n" + textos.BOT_ALTA_ALIAS_PREGUNTA.format(alias="expediente 1")
    alta = next(h for h in repo.hecho if h[0] == "alta")
    assert alta[1] == "999-99999/2099"
    # El opt-in guarda la pregunta que se hizo y la respuesta, tal cual.
    assert textos.BOT_RECONOCES in alta[2]
    assert "sí" in alta[2]
    assert "{link}" not in alta[2], "guardó la plantilla sin rellenar"


def test_el_alta_guarda_lo_que_acaba_de_consultar():
    """El alta le pega al WS, le muestra a la persona la sede y la fecha del
    último movimiento, y antes tiraba las dos: guardaba `sede = None` y no
    tocaba `ultimo_mov_at`. Entonces MIS EXPEDIENTES, que lee de la base,
    mostraba una fecha más vieja que la que el bot acababa de decir en la
    pantalla anterior."""
    from datetime import date

    repo = RepoFalso(iue_pendiente="999-99999/2099")
    responder(repo, "si")

    _, _, _, sede, fecha, _ = next(h for h in repo.hecho if h[0] == "alta")
    assert sede == "Jdo.Ldo. Ejemplo 2ºT"
    assert fecha == date(2026, 9, 3)


def test_revivir_una_suscripcion_dice_que_conserva_el_nombre():
    """Si no lo dice, la persona la renombra creyendo que arranca de cero."""
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE, revivida=True)
    r = responder(repo, "si")
    assert "volvimos a seguir" in r and '«expediente 1»' in r


def test_si_sin_nada_pendiente():
    assert responder(RepoFalso(), "si") == textos.BOT_NADA_QUE_CONFIRMAR


def test_el_tope_lo_impone_la_base_y_el_bot_lo_traduce():
    repo = RepoFalso(iue_pendiente="999-99999/2099",
                     falla_alta=psycopg.errors.CheckViolation("tope"))
    assert "el máximo" in responder(repo, "si")


def test_alta_repetida_dice_el_alias_de_verdad():
    """Antes había un `or "otro nombre"` de fallback acá, y no era un caso
    imposible: era el camino normal cuando la suscripción existía pero estaba
    dada de baja. La cadena de emergencia salió impresa en pantalla como si
    fuera el nombre que la persona le había puesto."""
    repo = RepoFalso(activas=[sus(1, "divorcio", iue="999-99999/2099")],
                     iue_pendiente="999-99999/2099", ya_activa=True)
    assert 'ya lo estás siguiendo, como «divorcio»' in responder(repo, "si")


def test_lista_vacia():
    assert responder(RepoFalso(), "mis expedientes") == textos.BOT_LISTA_VACIA


def test_lista_numerada():
    repo = RepoFalso(activas=[sus(7, "divorcio"), sus(9, "expediente 2")])
    r = responder(repo, "MIS EXPEDIENTES")
    visible = marcado.sin_marcas(r)
    assert "1. divorcio" in visible and "2. expediente 2" in visible
    assert r.startswith("<u>") and "<b>divorcio</b>" in r


def test_baja_por_posicion_de_la_lista_no_por_id():
    repo = RepoFalso(activas=[sus(7, "divorcio"), sus(9, "otro")])
    assert 'dejamos de seguir «otro»' in responder(repo, "baja 2")
    assert ("baja", 9) in repo.hecho


def test_baja_fuera_de_rango():
    repo = RepoFalso(activas=[sus(7, "divorcio")])
    assert responder(repo, "baja 5") == textos.BOT_BAJA_FUERA_DE_RANGO
    assert repo.hecho == []


def test_baja_con_varias_pregunta_cual_en_vez_de_usar_la_ultima():
    """Con varias, ni siquiera se infiere para preguntar: se muestran los
    expedientes. El botón manda `BAJA:<id>`, que es el camino que no vuelve a
    preguntar, y en el botón se lee el nombre, que es exactamente lo que
    diría la confirmación."""
    repo = RepoFalso(activas=[sus(7, "a"), sus(9, "b")], ultima=sus(9, "b"))
    r = responder(repo, "BAJA")
    assert "¿De cuál" in r
    assert repo._estado["eligiendo"] == comandos.BAJA
    assert not any(h[0] == "baja" for h in repo.hecho)


def test_baja_con_una_sola_confirma_nombrandola():
    """Con una sola no hay cuál elegir, pero la persona tampoco la nombró:
    sigue siendo inferencia, y la confirmación dice de qué expediente habla."""
    repo = RepoFalso(activas=[sus(7, "a")], ultima=sus(7, "a"))
    assert '¿Dejamos de seguir «a»?' in responder(repo, "BAJA")
    assert not any(h[0] == "baja" for h in repo.hecho)


def test_baja_inferida_pide_confirmacion_y_no_da_de_baja(monkeypatch=None):
    """La confirmación es por la INFERENCIA, no por la acción. Una baja
    accidental deja a alguien sin enterarse de su juicio."""
    repo = RepoFalso(activas=[sus(7, "divorcio")])
    r = responder(repo, "baja")
    assert '¿Dejamos de seguir «divorcio»?' in r
    assert ("baja", 7) not in repo.hecho
    assert repo.hecho[-1] == ("estado", None, "baja")


def test_la_baja_inferida_se_confirma_con_si():
    repo = RepoFalso(activas=[sus(7, "divorcio")], confirmacion="baja",
                     confirmacion_id=7, confirmacion_at=AHORA)
    assert 'dejamos de seguir «divorcio»' in responder(repo, "si")
    assert ("baja", 7) in repo.hecho


def test_la_baja_inferida_se_cancela_con_no():
    repo = RepoFalso(activas=[sus(7, "divorcio")], confirmacion="baja",
                     confirmacion_id=7, confirmacion_at=AHORA)
    assert responder(repo, "no") == textos.BOT_BAJA_CANCELADA
    assert ("baja", 7) not in repo.hecho


def test_baja_por_numero_no_pide_confirmacion():
    """La persona ya dijo cuál: la confirmación sería un paso vacío."""
    repo = RepoFalso(activas=[sus(7, "a"), sus(9, "b")])
    assert 'dejamos de seguir «b»' in responder(repo, "baja 2")
    assert ("baja", 9) in repo.hecho


def test_el_boton_de_baja_TAMBIEN_confirma():
    """CORRIGE UNA DECISIÓN ANTERIOR, y el motivo vale más que el cambio.

    Decíamos que la confirmación existe por la INFERENCIA, y que el botón no
    la necesita porque lleva la suscripción explícita. El argumento era
    correcto y estaba incompleto: **el botón está pegado a otros dos y se toca
    sin leer.** La inferencia desapareció y apareció el error de dedo.
    """
    repo = RepoFalso(activas=[sus(7, "viejo")])
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "BAJA", ws(),
                         suscripcion_id=7)
    assert '«viejo»' in r
    assert ("baja", 7) not in repo.hecho, "dio de baja sin preguntar"
    assert repo._estado["confirmacion"] == "baja"
    assert repo._estado["confirmacion_id"] == 7


def test_el_si_de_ese_boton_vuelve_por_el_mismo_camino_y_ejecuta():
    """El "Sí" manda `BAJA:<id>` otra vez, con la misma suscripción."""
    repo = RepoFalso(activas=[sus(7, "viejo")], confirmacion="baja",
                     confirmacion_id=7)
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "BAJA", ws(),
                         suscripcion_id=7)
    assert ("baja", 7) in repo.hecho
    assert "dejamos de seguir" in r


def test_una_confirmacion_de_otro_expediente_no_dispara_esta_baja():
    """Se compara contra `confirmacion_id`, no contra "hay una confirmación".

    Con una confirmación armada para otro expediente, este botón vuelve a
    preguntar en vez de ejecutar: si no, un "Sí" pendiente de un expediente
    daría de baja otro.
    """
    repo = RepoFalso(activas=[sus(7, "viejo"), sus(9, "nuevo")],
                     confirmacion="baja", confirmacion_id=9)
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "BAJA", ws(),
                     suscripcion_id=7)
    assert ("baja", 7) not in repo.hecho
    assert ("baja", 9) not in repo.hecho


def test_la_confirmacion_del_boton_tambien_vence():
    """El mismo plazo que el resto: diez minutos."""
    viejo = AHORA - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1)
    repo = RepoFalso(activas=[sus(7, "viejo")], confirmacion="baja",
                     confirmacion_id=7, confirmacion_at=viejo)
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "BAJA", ws(),
                     suscripcion_id=7)
    assert ("baja", 7) not in repo.hecho, "ejecutó una confirmación vencida"


def test_baja_sin_ninguna_suscripcion_no_ofrece_nada():
    """No hay nada que dar de baja: se lo dice, y no muestra una lista vacía
    ni pide un número que no existe."""
    repo = RepoFalso(activas=[])
    r = responder(repo, "BAJA")
    assert "¿De cuál" not in r
    assert not any(h[0] == "baja" for h in repo.hecho)


@pytest.mark.parametrize("texto, nivel", [("mas", "MAS"), ("MENOS", "MENOS")])
def test_nivel_con_una_sola_no_pregunta(texto, nivel):
    repo = RepoFalso(activas=[sus(9, "b")])
    r = responder(repo, texto)
    assert ("nivel", 9, nivel) in repo.hecho
    assert '«b»' in r, "no dice a cuál le cambió el nivel"


@pytest.mark.parametrize("texto", ["mas", "MENOS"])
def test_nivel_con_varias_pregunta_cual(texto):
    """Cambiarle el nivel al expediente equivocado no se nota: los avisos
    siguientes llegan, solo que del otro."""
    repo = RepoFalso(activas=[sus(7, "a"), sus(9, "b")], ultima=sus(9, "b"))
    assert "¿De cuál" in responder(repo, texto)
    assert not any(h[0] == "nivel" for h in repo.hecho)


@pytest.mark.parametrize("texto, sid", [("mas 1", 7), ("menos 2", 9),
                                        ("MAS b", 9), ("menos a", 7)])
def test_el_nivel_acepta_el_numero_o_el_nombre(texto, sid):
    """Los cuatro comandos que actúan sobre un expediente se comportan igual,
    y esa uniformidad es parte de lo que hace aprendible el bot: quien
    entendió `DECRETOS 2` ya sabe `MENOS 2`."""
    repo = RepoFalso(activas=[sus(7, "a"), sus(9, "b")])
    responder(repo, texto)
    assert any(h[0] == "nivel" and h[1] == sid for h in repo.hecho), repo.hecho


def test_nivel_sin_ningun_expediente():
    r = responder(RepoFalso(activas=[]), "mas")
    assert r == textos.BOT_LISTA_VACIA


def test_alias_no_puede_ser_una_iue():
    """El alias viaja en el cuerpo del aviso y la IUE no viaja nunca."""
    repo = RepoFalso(ultima=sus(9, "b"))
    assert responder(repo, "ALIAS 999-99999/2099") == textos.BOT_ALIAS_PARECE_IUE
    assert repo.hecho == []


def test_alias_con_varias_pregunta_en_vez_de_inferir():
    """Renombrar el expediente equivocado NO SE NOTA: los dos avisos
    siguientes llegan con un nombre plausible. Mismo criterio que DECRETOS."""
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")],
                     ultima=sus(1, "uno"))
    assert "¿De cuál" in responder(repo, "alias divorcio")
    assert repo._estado["eligiendo"] == comandos.ALIAS
    # La palabra espera: el botón solo puede devolver la suscripción.
    assert repo._estado["eligiendo_arg"] == "divorcio"
    assert not any(h[0] == "alias" for h in repo.hecho)


def test_el_boton_aplica_la_palabra_que_habia_quedado_esperando():
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")],
                     eligiendo=comandos.ALIAS, eligiendo_arg="divorcio")
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "ALIAS", ws(),
                         suscripcion_id=2)
    assert ("alias", 2, "divorcio") in repo.hecho
    assert '«divorcio»' in r


def test_si_la_palabra_se_perdio_vuelve_a_pedirla():
    """Si entre medio la persona escribió otro comando, el pendiente se
    limpió. Aplicar un nombre viejo sería peor que volver a preguntar."""
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")])
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "ALIAS", ws(),
                         suscripcion_id=2)
    assert "¿Qué alias le querés poner" in r
    assert not any(h[0] == "alias" for h in repo.hecho)


def _viejo_test_alias_se_pone_al_ultimo_avisado():
    repo = RepoFalso(ultima=sus(9, "expediente 2"))
    assert responder(repo, "alias divorcio") == textos.BOT_ALIAS_PUESTO.format(alias="divorcio")
    assert ("alias", 9, "divorcio") in repo.hecho


def test_alias_con_una_sola_suscripcion_y_sin_aviso_previo():
    repo = RepoFalso(activas=[sus(7, "expediente 1")])
    responder(repo, "alias divorcio")
    assert ("alias", 7, "divorcio") in repo.hecho


def test_borrar_todo_pide_confirmacion():
    """LA CONFIRMACIÓN YA NO SE ESCRIBE, SE TOCA. Hasta hoy había que retipear BORRAR TODO, y el tipeo no
    protegía: cualquier otro texto repetía la pantalla entera, así que se veía
    cuatro veces en diez minutos. Lo que queda es la confirmación armada (de
    ella cuelgan los botones) y que el mensaje no pida escribir nada."""
    repo = RepoFalso()
    r = responder(repo, "borrar todo")
    assert repo.hecho[-1] == ("estado", None, "borrar")
    assert "BORRAR TODO otra vez" not in r
    assert textos.BOT_BORRAR_ITEM_CONTACTO in r


def test_borrar_todo_dos_veces_borra():
    repo = RepoFalso(confirmacion="borrar", confirmacion_at=AHORA)
    assert responder(repo, "BORRAR TODO") == textos.BOT_BORRADO
    assert ("borrar", 1) in repo.hecho


def test_cualquier_otro_comando_cancela_el_borrado_pendiente():
    """La confirmación es inmediata o no es: un BORRAR TODO de hace una semana
    no puede quedar armado."""
    repo = RepoFalso(confirmacion="borrar", confirmacion_at=AHORA)
    responder(repo, "ayuda")
    assert repo.hecho[0] == ("estado", None, None)


def test_iue_ambigua_pide_una_sola():
    """Dos números en el mismo mensaje: no se elige ninguno. Y eso también es del flujo: fuera, contesta como cualquier
    texto que no es un comando."""
    dos = "el 999-99999/2099 y el 02-88888/2088"
    assert responder(RepoFalso(), dos) == textos.BOT_NO_ENTENDI
    repo = RepoFalso()
    responder(repo, "alta")
    assert responder(repo, dos) == textos.BOT_IUE_AMBIGUA


def test_iue_pegada_con_texto_alrededor_da_de_alta_igual():
    repo = RepoFalso()
    r = responder(repo, "IUE: 999-99999/2099")
    assert textos.BOT_RECONOCES in r
    assert ("estado", "999-99999/2099", None) in repo.hecho


def test_alias_con_una_iue_adentro_se_rechaza():
    repo = RepoFalso(ultima=sus(9, "b"))
    assert responder(repo, "ALIAS mi divorcio 999-99999/2099") == \
        textos.BOT_ALIAS_PARECE_IUE
    assert repo.hecho == []


# --- Consulta con abogado (sección 11) --------------------------------------

def test_la_baja_por_comando_se_cuenta_aparte():
    repo = RepoFalso(activas=[sus(7, "a")], confirmacion="baja",
                     confirmacion_id=7, confirmacion_at=AHORA)
    conn = dobles.ConexionFalsa()
    responder(repo, "si", conn=conn)
    assert "bajas_comando" in dobles.contadas(conn)


# --- La suscripción explícita, que es lo que usan los botones ---------------

def test_un_boton_actua_sobre_su_expediente_y_no_sobre_el_ultimo():
    """Sin esto, tocar MENOS en el aviso de hace tres días le cambia el nivel
    a otro expediente sin que la persona se entere."""
    repo = RepoFalso(activas=[sus(7, "viejo"), sus(9, "nuevo")],
                     ultima=sus(9, "nuevo"))
    # El botón pregunta antes, y el «Sí» (el mismo botón con la pregunta armada) cambia el de la suscripción.
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "MENOS", ws(),
                         suscripcion_id=7)
    assert '«viejo»' in r and '«nuevo»' not in r
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "MENOS", ws(),
                     suscripcion_id=7)
    assert ("nivel", 7, "MENOS") in repo.hecho


def test_el_boton_del_aviso_no_pregunta_de_cual():
    """El caso para el que se diseñó la inferencia sigue cubierto sin adivinar: el aviso trae los botones con la
    suscripción en el `callback_data`. pregunta si quiere menos avisos (de ESE expediente), y no de cuál."""
    repo = RepoFalso(activas=[sus(7, "viejo"), sus(9, "nuevo")],
                     ultima=sus(9, "nuevo"))
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "MENOS", ws(),
                         suscripcion_id=9)
    assert "¿De cuál" not in r and '«nuevo»' in r
    sesion.responder(dobles.ConexionFalsa(), repo, 1, "MENOS", ws(),
                     suscripcion_id=9)
    assert ("nivel", 9, "MENOS") in repo.hecho


def test_la_baja_por_boton_nombra_el_expediente_correcto():
    """El de la suscripción del botón, no el último avisado."""
    repo = RepoFalso(activas=[sus(7, "viejo"), sus(9, "nuevo")],
                     ultima=sus(9, "nuevo"))
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "BAJA", ws(),
                         suscripcion_id=7)
    assert '«viejo»' in r and '«nuevo»' not in r
    assert repo._estado["confirmacion_id"] == 7


# --- Una confirmación vieja no es una confirmación --------------------------

def test_un_borrar_todo_vencido_vuelve_a_preguntar():
    """Sin vencimiento, alguien que escribió BORRAR TODO hace un mes y lo
    escribe de nuevo creyendo que recién empieza, borra todo."""
    viejo = AHORA - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1)
    repo = RepoFalso(confirmacion="borrar", confirmacion_at=viejo)
    r = responder(repo, "BORRAR TODO")
    assert ("borrar", 1) not in repo.hecho, "una confirmación vieja no borra"
    assert textos.BOT_BORRAR_TITULO in r, "vuelve a preguntar desde cero"


def test_una_baja_vencida_no_se_ejecuta_con_un_si_tardio():
    viejo = AHORA - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1)
    repo = RepoFalso(activas=[sus(7, "divorcio")], confirmacion="baja",
                     confirmacion_id=7, confirmacion_at=viejo)
    assert responder(repo, "si") == textos.BOT_NADA_QUE_CONFIRMAR
    assert ("baja", 7) not in repo.hecho


def test_dentro_del_plazo_si_vale():
    # LA HORA DE AHORA, no `AHORA` del módulo: `AHORA` se fija al importar y `sesion` lee el reloj real; con una suite de más de
    # `MINUTOS_CONFIRMACION` minutos (llegó a 10:40) una confirmación «de hace 9 minutos» ya estaba vencida cuando el test la usaba. Las de «vencida» no
    # tienen el problema: lo viejo sigue siendo viejo.
    reciente = datetime.now(politicas.TZ) - timedelta(minutes=politicas.MINUTOS_CONFIRMACION - 1)
    repo = RepoFalso(confirmacion="borrar", confirmacion_at=reciente)
    assert responder(repo, "BORRAR TODO") == textos.BOT_BORRADO


# --- DECRETOS y ULTIMOS -----------------------------------------------------
#
# Las dos son lecturas: no consumen cupo, no piden confirmación, y aceptan el
# número de la lista o el nombre. Con más de un expediente NO infieren.

from datetime import date as _date


def _movs(*filas):
    return [{"fecha": f, "tipo": t, "decreto": d} for f, t, d in filas]


def _bloque(mensaje):
    """La lista de resoluciones, tal como se lee: un renglón cada una."""
    return "\n".join(marcado.sin_marcas(l) for l in mensaje.splitlines() if ", resolución " in l)


def test_decretos_lista_del_mas_nuevo_al_mas_viejo():
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     decretos=[{"fecha": _date(2026, 9, 8), "decreto": "3031/2026"},
                               {"fecha": _date(2026, 8, 27), "decreto": "2849/2026"}])
    r = responder(repo, "decretos")
    assert "cautelar" in r
    assert "08/09/2026, resolución 3031/2026" in marcado.sin_marcas(r)
    assert r.index("3031/2026") < r.index("2849/2026")
    # Letra común y no un bloque monoespaciado: con lector de pantalla el relleno para alinear
    # se leía mal. La fecha vuelve a la negrita.
    assert "<b>08/09/2026</b>, resolución 3031/2026" in r
    assert "<pre>" not in r


def test_la_lista_de_resoluciones_no_se_alinea_con_relleno():
    """Un renglón por resolución, sin espacios de relleno aunque los números midan distinto."""
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     decretos=[{"fecha": _date(2026, 9, 8), "decreto": "31031/2026"},
                               {"fecha": _date(2026, 8, 27), "decreto": "581/2026"}])
    lista = _bloque(responder(repo, "decretos"))
    assert lista.splitlines() == ["08/09/2026, resolución 31031/2026", "27/08/2026, resolución 581/2026"]


def test_un_numero_con_punto_final_se_lee_sin_el_punto():
    repo = RepoFalso(activas=[sus(1, "cautelar")], decretos=[{"fecha": _date(2026, 9, 8), "decreto": "59/2026."}])
    assert _bloque(responder(repo, "decretos")) == "08/09/2026, resolución 59/2026"


def test_decretos_sin_ninguno_no_inventa_una_lista_vacia():
    repo = RepoFalso(activas=[sus(1, "cautelar")], decretos=[])
    r = responder(repo, "decretos")
    assert "Todavía no registramos ninguna resolución en" in r
    # Y NO QUEDA UN BLOQUE VACÍO: sin decretos se contesta antes de armar la
    # lista, así que no hay `<pre></pre>` que mostrar.
    assert "<pre>" not in r


def test_decretos_lleva_un_solo_link():
    """Un mensaje con dieciocho tokens son dieciocho credenciales sueltas en
    un chat. La página los lista y trae el texto del que la persona toque."""
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     decretos=[{"fecha": _date(2026, 9, 8), "decreto": "3031/2026"},
                               {"fecha": _date(2026, 8, 27), "decreto": "2849/2026"}])
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "decretos", ws(),
                         enlace_vista=lambda sid: "https://ej.uy/v/tok/decretos")
    assert r.count("https://ej.uy") == 1


def _decretos_de(n):
    """`n` resoluciones inventadas, de la más nueva a la más vieja."""
    return [{"fecha": _date(2026, 9, 28) - timedelta(days=i),
             "decreto": f"{100 - i}/2026"} for i in range(n)]


def _tope_de_decretos(monkeypatch, tope, cuantos, enlace=True):
    """El aviso del tope. El tope se baja a `tope` para no armar cincuenta y
    una filas: lo que se prueba es que el número salga de la constante."""
    monkeypatch.setattr(politicas, "DECRETOS_EN_EL_BOT", tope)
    repo = RepoFalso(activas=[sus(1, "cautelar")], decretos=_decretos_de(cuantos))
    return sesion.responder(
        dobles.ConexionFalsa(), repo, 1, "decretos", ws(),
        enlace_vista=(lambda sid: "https://ej.uy/v/tok/decretos") if enlace else None)


def test_decretos_dice_que_recorta_y_a_donde_ir_por_el_resto(monkeypatch):
    """Recortar sin decirlo es lo que
    hace la app oficial del Poder Judicial. Con 4 y un tope de 3, la lista trae
    las 3 más nuevas y el último renglón es SU frase, escrita acá a mano, con el
    enlace en una palabra."""
    r = _tope_de_decretos(monkeypatch, 3, 4)
    assert _bloque(r).splitlines() == [
        "28/09/2026, resolución 100/2026",
        "27/09/2026, resolución 99/2026",
        "26/09/2026, resolución 98/2026"]
    assert r.splitlines()[-1] == (
        'Mostramos las últimas 3 resoluciones. '
        '<a href="https://ej.uy/v/tok/decretos">Ver todas las resoluciones</a>')
    # El «Para leer el contenido…» no se repite: el enlace es el mismo.
    assert "Para leer el contenido" not in r
    assert r.count("https://ej.uy") == 1


def test_decretos_no_menciona_el_tope_si_entran_todos(monkeypatch):
    """EL BORDE: con exactamente el tope no se recortó nada. Pedir justo el
    tope no distingue «son 3» de «hay 4», y por eso se pide uno de más."""
    r = _tope_de_decretos(monkeypatch, 3, 3)
    assert len(_bloque(r).splitlines()) == 3
    assert "Mostramos" not in r
    assert "Para leer el contenido de las resoluciones" in r


def test_decretos_sin_enlace_dice_solo_lo_que_recorto(monkeypatch):
    """«Para ver todos:» sin un enlace detrás es una frase colgada: sin a dónde
    mandar, queda la primera oración, que es cierta sola."""
    r = _tope_de_decretos(monkeypatch, 3, 4, enlace=False)
    assert r.splitlines()[-1] == "Mostramos las últimas 3 resoluciones."
    assert "Ver todas" not in r


@pytest.mark.parametrize("decretos,esperado", [
    ([{"fecha": _date(2026, 9, 8), "decreto": "3031/2026"}], "BOT_DECRETOS_CTA"),
    ([{"fecha": _date(2026, 9, 8), "decreto": "3031/2026"},
      {"fecha": _date(2026, 8, 27), "decreto": "2849/2026"}], "BOT_DECRETOS_CTA_VARIOS"),
])
def test_el_pie_de_decretos_dice_uno_o_varios(decretos, esperado):
    """«Para leer el contenido del/los decreto/s», del responsable,
    con el número resuelto: la barra le pedía a la persona que eligiera la
    forma que ya sabemos."""
    repo = RepoFalso(activas=[sus(1, "cautelar")], decretos=decretos)
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "decretos", ws(),
                         enlace_vista=lambda sid: "https://ej.uy/v/tok/decretos")
    otro = {"BOT_DECRETOS_CTA": "BOT_DECRETOS_CTA_VARIOS",
            "BOT_DECRETOS_CTA_VARIOS": "BOT_DECRETOS_CTA"}[esperado]
    assert getattr(textos, esperado) in r and getattr(textos, otro) not in r


def test_B624_M7_el_enlace_de_decretos_no_anuncia_otro_destino():
    """«Para leer el contenido de las resoluciones, entrá acá: Ver el expediente
    completo» llevaba a la lista de resoluciones, no al expediente: el rótulo
    anunciaba otro destino. Y M6: el del tope es «Ver todas las resoluciones», no «aquí»."""
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     decretos=[{"fecha": _date(2026, 9, 8), "decreto": "3031/2026"}])
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "decretos", ws(),
                         enlace_vista=lambda sid: "https://ej.uy/v/tok/decretos")
    html = marcado.a_html(r)
    assert f'<a href="https://ej.uy/v/tok/decretos">{textos.BOT_DECRETOS_VER}</a>' in html
    assert textos.BOT_DECRETOS_VER == "Ver las resoluciones"
    assert "Ver el expediente completo" not in html and ">aquí<" not in html


def test_B624_M5_las_listas_del_bot_no_usan_el_punto_medio():
    """El lector de pantalla anuncia «·» en cada renglón («punto medio»)."""
    for nombre in ("LINEA_DIA_BOT", "BOT_LISTA_ITEM", "BOT_DECRETOS_TITULO",
                   "BOT_DECRETOS_ITEM", "BOT_ULTIMOS_CABECERA"):
        assert "·" not in getattr(textos, nombre), nombre


def test_ultimos_agrupa_por_dia_y_no_lista_movimientos(monkeypatch):
    """Tres movimientos del mismo día son UN renglón, no tres: `tipo` registra
    por dónde pasó el expediente, así que un día con varios es un día de
    tránsito y no tres novedades (sección 5).

    ** EL BLOQUE «Días del expediente en cada oficina» NO ESTÁ**: queda en la web, donde hay dónde mirarlo. Lo que
    este test sostiene es la agrupación, que no cambió."""
    monkeypatch.setattr(sesion.sedes, "datos_de", lambda conn, sede: None)
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": date(2026, 9, 8), "tipo": "Alguacil", "decreto": None},
                           {"fecha": date(2026, 9, 8), "tipo": "Alguacil", "decreto": None},
                           {"fecha": date(2026, 9, 9), "tipo": "Alguacil", "decreto": None}])
    repo._visto_at = datetime.now(politicas.TZ)
    visible = marcado.sin_marcas(responder(repo, "ultimos"))
    # SIN VIÑETA : el renglón de la lista empieza con la fecha. Mismo caso, expectativa nueva (14.3).
    renglones = [l for l in visible.splitlines()
                 if re.match(r"\d{2}/\d{2}(?: al \d{2}/\d{2})?: ", l)]
    assert len(renglones) == 2, f"dos días, no tres movimientos: {renglones}"
    assert "09/09" in renglones[0] and "08/09" in renglones[1], renglones



def test_ultimos_sin_movimientos():
    repo = RepoFalso(activas=[sus(1, "cautelar")], movs=[])
    assert "Todavía no registramos ningún movimiento" in responder(repo, "ultimos")


def test_ultimos_muestra_todo_aunque_el_nivel_sea_menos():
    """El nivel gobierna lo que EMPUJAMOS, no lo que la persona puede pedir:
    devolverle menos de lo que hay sería filtrarle su propio expediente."""
    repo = RepoFalso(activas=[sus(1, "cautelar", nivel="MENOS")],
                     movs=_movs((_date(2026, 9, 9), "Mesa De Giro", "")))
    assert "09/09/2026" in responder(repo, "ultimos")


def test_las_lecturas_aceptan_el_numero_de_la_lista():
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")],
                     decretos=[{"fecha": _date(2026, 9, 8), "decreto": "1/2026"}])
    assert "dos" in responder(repo, "decretos 2")


def test_las_lecturas_aceptan_el_nombre():
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "cautelar")],
                     decretos=[{"fecha": _date(2026, 9, 8), "decreto": "1/2026"}])
    assert "cautelar" in responder(repo, "decretos cautelar")


def test_un_nombre_que_no_existe_no_elige_el_parecido():
    """Ni coincidencia parcial ni parecido: o es el nombre o no lo es."""
    repo = RepoFalso(activas=[sus(1, "cautelar")])
    r = responder(repo, "decretos cautela")
    assert "no tenemos ningún expediente" in r.lower()


def test_un_numero_fuera_de_rango_lo_dice():
    repo = RepoFalso(activas=[sus(1, "uno")])
    assert "Tenés 1" in responder(repo, "decretos 5")


def test_con_una_sola_suscripcion_no_pregunta():
    repo = RepoFalso(activas=[sus(1, "cautelar")], decretos=[])
    assert "¿De cuál" not in responder(repo, "decretos")


def test_con_varias_pregunta_en_vez_de_inferir():
    """Contestar con el expediente equivocado no se nota: las dos respuestas
    son listas de movimientos plausibles."""
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")],
                     ultima=sus(1, "uno"))
    assert "¿De cuál" in responder(repo, "decretos")
    # Y queda anotado qué comando está esperando el objetivo
    assert repo._estado["eligiendo"] == comandos.DECRETOS


def test_elegir_por_boton_es_lo_mismo_que_escribir_el_numero():
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")], decretos=[])
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "DECRETOS", ws(),
                         suscripcion_id=2)
    assert "dos" in r and "¿De cuál" not in r


def test_un_alias_de_solo_numeros_se_rechaza():
    """Si "2" pudiera ser un nombre, `DECRETOS 2` tendría dos lecturas."""
    repo = RepoFalso(activas=[sus(1, "uno")], ultima=sus(1, "uno"))
    assert "solo un número" in responder(repo, "alias 2")


def test_la_interrogacion_es_ayuda():
    """Tolerancia de FORMA: una cadena exacta que no admite dos lecturas,
    igual que aceptar "SÍ" y "si". No es deducir que alguien parece perdido."""
    for texto in ["?", "¿?", "¿"]:
        assert comandos.parsear(texto).nombre == comandos.AYUDA
        assert responder(RepoFalso(), texto) == sesion.ayuda()


def test_expedientes_y_mis_expedientes_son_el_mismo_comando():
    """El nombre viejo se sigue aceptando: quien lo aprendió no tiene por qué
    enterarse del cambio. La ayuda nombra uno solo."""
    for texto in ["expedientes", "EXPEDIENTES", "mis expedientes"]:
        assert comandos.parsear(texto).nombre == comandos.LISTA


def test_la_ayuda_nombra_los_comandos_que_existen():
    """Una ayuda que enseña un comando que no existe es peor que no tenerla:
    la persona escribe lo que le dijimos y le contestamos que no entendimos.
    """
    from telegram.adaptador import normalizar_comando

    vistos = 0
    for linea in textos.BOT_COMANDOS.splitlines():
        # FORMATO COMPACTO: `/comando - descripción`. Una línea
        # puede enseñar dos formas (`/ayuda o ?`), y los ejemplos (`Ej: /alta
        # 999-99999/2099`) se prueban también, con su argumento.
        if not linea.startswith("/"):
            continue
        vistos += 1
        cabeza = linea.partition(" - ")[0]
        formas = [f.strip() for f in cabeza.split(" o ")]
        formas += re.findall(r"Ej: (/\S+(?: \S+)?)", linea)
        for forma in formas:
            # CON BARRA, por el mismo camino que un mensaje, y SIN
            # BARRA, porque la ayuda dice "con barra o sin ella".
            for escrita in (forma, forma.lstrip("/")):
                assert comandos.parsear(normalizar_comando(escrita)).nombre != \
                    comandos.DESCONOCIDO, (
                        f"la ayuda enseña {escrita!r} y el parser no lo reconoce")
    assert vistos >= 4, "la ayuda dejó de listar comandos"


# --- La confirmación de BORRAR TODO ----------------------------------------

def test_borrar_lista_cuales_se_pierden_no_cuantos():
    """Borrar todo lista cuáles se pierden, por alias y fecha, nunca la IUE: es la única acción irreversible."""
    tres = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio"),
                              sus(3, "laboral")])
    r = responder(tres, "borrar todo")

    for alias in ("cautelar", "divorcio", "laboral"):
        assert alias in r, f"no dice que pierde {alias}"
    # SIN NUMERAR Y SIN FECHA:
    # cada línea dice «El expediente X», que se lee como lista sola; la fecha
    # del último movimiento salió porque no ayuda a decidir.
    assert "1." not in r and "último movimiento" not in r
    assert "999-99999/2099" not in r, "la IUE no viaja por ningún canal"

    # Sin expedientes no hay lista que mostrar, y el texto no puede quedar
    # colgado prometiendo una.
    ninguno = RepoFalso(activas=[])
    r0 = responder(ninguno, "borrar todo")
    # LA LISTA NO QUEDA VACÍA: el correo, el contacto y los
    # enlaces se borran igual, así que el título sigue teniendo qué listar.
    assert textos.BOT_BORRAR_TITULO in r0
    assert textos.BOT_BORRAR_ITEM_CONTACTO in r0
    assert textos.BOT_BORRAR_ITEM_EXPEDIENTE.split("{")[0] not in r0


def test_borrar_la_negrita_llega_como_marca_y_no_como_texto():
    """Captura del responsable: la confirmación mostraba
    `<b>Cautelar Perimetral</b>` escrito. La lista se armaba con `marcado` y se
    pegaba con un `.format` de texto común, que la volvía texto y el canal la
    escapaba. /expedientes, con la misma lista, se veía bien."""
    tres = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio")])
    r = responder(tres, "borrar todo")
    assert isinstance(r, marcado.Marcado), "sin Marcado el canal escapa las etiquetas"
    html = marcado.a_html(r)
    assert "<b>cautelar</b>" in html
    assert "&lt;b&gt;" not in html


def test_borrar_nombra_los_edictos_solo_si_hay_seguimiento(monkeypatch):
    """BORRAR TODO borra también el nombre de edictos (R8), y la confirmación
    no lo decía. Se nombra solo si hay seguimiento: a quien no lo
    tiene, no le suma nada."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    con = RepoFalso(activas=[sus(1, "cautelar")])
    con.seguimiento = {"apellidos": "x", "nombres": "y"}
    sin = RepoFalso(activas=[sus(1, "cautelar")])
    # Y EL NOMBRE VA ESCRITO, no aludido: es un dato que la persona cargó y tiene que reconocer qué se va.
    linea = textos.BOT_BORRAR_ITEM_EDICTOS.split("{")[0]
    assert linea in marcado.sin_marcas(responder(con, "borrar todo"))
    assert "x" in marcado.sin_marcas(responder(con, "borrar todo"))
    assert linea not in marcado.sin_marcas(responder(sin, "borrar todo"))


@pytest.mark.parametrize("nombres, esperado", [
    (["Mesa De Giro", "Notificaciones"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones y por último a Oficina actuaria"),
    (["Mesa De Giro", "Notificaciones", "Oficina Actuaria", "Despacho Del Juez"],
     "El 03/09/2026 pasó de Mesa de giro a Notificaciones, a Oficina actuaria y por "
     "último a Despacho del juez"),
])
def test_la_linea_del_alta_dice_el_recorrido_con_la_misma_frase_con_dos_tres_y_cuatro_oficinas(
        nombres, esperado):
    """`linea_donde_esta`, la línea que usan `/ultimos` y la confirmación del alta, es uno de los tres lugares donde la
    frase se arma aparte de la visible. El revisor la mutó a mano y los archivos de tests siguieron en verde. El
    último día termina en un decreto, que es cuando no hay una oficina que nombrar y sale el recorrido. **La frase
    está escrita acá** (14.3)."""
    from datetime import date as d, datetime as dt
    dia = d(2026, 9, 3)
    movs = [{"fecha": dia, "tipo": n, "decreto": None} for n in nombres]
    movs.append({"fecha": dia, "tipo": "Decreto", "decreto": "5/2026"})
    # Con zona: sin ella cada máquina la lee en su hora local, y el runner de CI corre en UTC
    r = marcado.sin_marcas(sesion.linea_donde_esta(movs, dt(2026, 9, 4, 10, 0, tzinfo=politicas.TZ)))
    assert r.startswith(esperado + ". La última revisión en el Poder Judicial fue el 04/09/2026 a las 10:00."), r


def test_borrar_todo_nombra_CADA_nombre_que_vigila(monkeypatch):
    """Etapa 5 de B269: con dos nombres, la única acción irreversible tiene que
    decir los dos. `seguimiento_edictos` devuelve None cuando hay varios, y
    leer de ahí mostraba cero: la confirmación afirmaba menos de lo que se
    pierde (14.5)."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = RepoFalso(activas=[sus(1, "cautelar")])
    repo.seguimientos = [
        {"id": 1, "alias": "mamá", "apellidos": "Inventado Uno", "nombres": "Ana"},
        {"id": 2, "alias": "yo", "apellidos": "Inventado Dos", "nombres": "Beto"}]
    r = marcado.sin_marcas(responder(repo, "borrar todo"))
    assert "Ana Inventado Uno" in r and "Beto Inventado Dos" in r


def test_borrar_aclara_que_no_toca_el_expediente_judicial():
    """La línea más importante: para alguien sin abogado, "borrar todo" en una
    aplicación sobre su juicio puede leerse como que borra el juicio. Es la
    misma confusión que "archivo", y acá el miedo paraliza o la esperanza
    engaña."""
    r = responder(RepoFalso(activas=[sus(1, "cautelar")]), "borrar todo")
    # Una sola frase, sin el rótulo «Aclaración importante», porque dos alertas en un mensaje se leen como ninguna.
    # es, «Tu juicio sigue igual: solo dejás de recibir avisos». Lo que no se afloja es que la frase esté.
    assert "Tu juicio sigue igual: solo dejás de recibir avisos." in " ".join(str(r).split())


def test_borrar_ofrece_la_salida_mas_chica():
    """La mayoría de quienes escriben BORRAR TODO quieren dejar de seguir uno.
    Sin la alternativa, la única salida ofrecida es la irreversible."""
    r = responder(RepoFalso(activas=[sus(1, "cautelar")]), "borrar todo")
    assert "/cuenta" in r


def test_borrar_no_anuncia_el_plazo():
    """EL PLAZO DEJA DE ANUNCIARSE. Existe igual (son
    `MINUTOS_CONFIRMACION` y la pregunta vence) y lo que cambió es que la
    pantalla ya no lo dice: con botones, dejar pasar el tiempo se contesta
    solo, porque el botón viejo responde que la pregunta ya no está abierta.

    Y un número en un texto es un valor compartido con el código (14.4): el
    que no está no puede quedar viejo."""
    r = responder(RepoFalso(activas=[sus(1, "cautelar")]), "borrar todo")
    assert f"{politicas.MINUTOS_CONFIRMACION} minutos" not in r


def test_sin_expedientes_no_ofrece_BAJA():
    """BAJA ahí contesta "no estás siguiendo ningún expediente": el texto
    mandaría a una pared."""
    r = responder(RepoFalso(activas=[]), "borrar todo")
    assert "escribí BAJA" not in r and "/baja" not in r
    # La lista no queda vacía: el correo, el contacto y los enlaces se borran
    # igual, y son lo que la persona nota.
    assert textos.BOT_BORRAR_ITEM_CONTACTO in r
    assert textos.BOT_BORRAR_ITEM_ENLACES in r


def test_B597_borrar_todo_a_quien_solo_tiene_telegram_no_le_habla_de_un_correo():
    """P5 del ensayo del 30/10: el contacto fijo decía «Tu correo y tu contacto de Telegram» y los enlaces de «los correos que ya recibiste»
    a quien nunca dio un correo. Lo que dice que se borra se borraba, pero confundía."""
    repo = RepoFalso(activas=[])
    repo.con_correo = False
    r = responder(repo, "borrar todo")
    assert textos.BOT_BORRAR_ITEM_CONTACTO_TELEGRAM in r
    # Lo que se borra no nombra un correo. La única mención es la línea que dice que el correo es otra cuenta
    # y dónde se borra, que vale para todos.
    lista = marcado.sin_marcas(r).replace(" ".join(textos.BOT_BORRAR_ESTA_CUENTA.split()), "")
    lista = lista.replace(textos.BOT_BORRAR_ESTA_CUENTA, "")
    assert "correo" not in lista.lower() and textos.BOT_BORRAR_ITEM_ENLACES not in r
    con = responder(RepoFalso(activas=[]), "borrar todo")
    assert textos.BOT_BORRAR_ITEM_CONTACTO in con and textos.BOT_BORRAR_ITEM_ENLACES in con


def test_nombre_a_secas_con_una_sola_pregunta_la_palabra():
    """Con una sola no hay cuál elegir, así que se pide directamente el
    nombre, y se dice a cuál se lo estamos poniendo."""
    repo = RepoFalso(activas=[sus(1, "cautelar")])
    r = responder(repo, "ALIAS")
    # NOMBRA EL EXPEDIENTE y NO pide escribir el comando: ya hay una
    # pregunta abierta, así que lo que llegue es la respuesta. Un comando
    # enlazado que igual obliga a tipear no es un atajo.
    assert '«cautelar»' in r
    assert "/alias" not in r, "le pedimos escribir el comando que acaba de tocar"
    assert not any(h[0] == "alias" for h in repo.hecho)


def test_nombre_a_secas_con_varias_muestra_la_lista_primero():
    """NOMBRE necesita DOS cosas, cuál y qué nombre, y se piden de a una. Antes
    se pedía siempre la palabra primero, así que escribir NOMBRE a secas no
    mostraba nunca la lista."""
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")])
    r = responder(repo, "ALIAS")
    assert "¿De cuál" in r
    assert repo._estado["eligiendo"] == comandos.ALIAS
    assert repo._estado["eligiendo_arg"] is None


def test_elegir_primero_y_despues_nombrar():
    """El camino completo: NOMBRE, botón, palabra."""
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")])
    responder(repo, "ALIAS")

    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "ALIAS", ws(),
                         suscripcion_id=2)
    assert '«dos»' in r, "no dice a cuál le está poniendo nombre"
    assert repo._estado["eligiendo_id"] == 2

    r = responder(repo, "ALIAS divorcio")
    assert ("alias", 2, "divorcio") in repo.hecho


def test_la_ayuda_describe_lo_que_pasa_al_mandar_un_numero():
    """No promete registrar nada: /alta pide el número y ofrece seguirlo."""
    assert "/alta - seguir un expediente" in textos.BOT_COMANDOS
    assert "Registro el alta" not in textos.BOT_COMANDOS


def test_el_no_entendi_ofrece_el_camino_principal_y_la_ayuda():
    """`?` está en el parser desde hace rato. El mensaje lo nombró hasta B525
    : el literal del informe de diseño prefiere repetir el camino
    principal, mandar el número, y dejar /ayuda como la puerta a todo. `?`
    sigue funcionando, solo que no se enseña acá."""
    assert "/ayuda" in textos.BOT_NO_ENTENDI
    assert textos.EJEMPLO_IUE in textos.BOT_NO_ENTENDI
    for texto in ("?", "AYUDA"):
        assert comandos.parsear(texto).nombre == comandos.AYUDA


def test_un_alias_con_iue_se_rechaza_antes_de_preguntar_cual():
    """La validación del nombre va primero: no tiene sentido hacerla elegir
    expediente para después decirle que el nombre no sirve."""
    repo = RepoFalso(activas=[sus(1, "uno"), sus(2, "dos")])
    assert responder(repo, "alias 999-99999/2099") == textos.BOT_ALIAS_PARECE_IUE
    assert repo._estado["eligiendo"] is None


def test_los_comandos_sobre_un_expediente_se_comportan_igual():
    """La uniformidad es parte de lo que hace aprendible el bot: quien entendió `DECRETOS 2` ya sabe `MENOS 2`."""
    for texto in ("decretos", "ultimos", "mas", "menos"):
        repo = RepoFalso(activas=[sus(7, "a"), sus(9, "b")], ultima=sus(9, "b"))
        assert "¿De cuál" in responder(repo, texto), texto


# --- Lo que se pierde adentro de un día ------------------------------------

def test_ultimos_resume_y_nombra_donde_esta():
    """LA REGLA CAMBIÓ, no el test para que pase. Antes /ultimos listaba cada día con su recorrido, y diez días de
    "estuvo en trámite" no contestaban lo que la persona vino a saber. Ahora es una lista cronológica, y la
    ubicación de hoy va arriba: el despacho del juez no se esconde, es la primera línea."""
    from datetime import date as d
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": d(2026, 9, 8), "tipo": "Mesa De Giro",
                            "decreto": ""},
                           {"fecha": d(2026, 9, 8), "tipo": "Despacho Del Juez",
                            "decreto": ""}])
    r = responder(repo, "ultimos")
    visible = marcado.sin_marcas(r)
    assert "cautelar, Juzgado Letrado de Ejemplo de 2º Turno" in visible
    assert r.startswith("<u><b>cautelar</b></u>")
    # Dos oficinas el mismo día: el orden no consta, se nombran las dos
    # (opción (a), 14/09/2026). Mismo caso, expectativa nueva.
    #
    # Y SIN EL PUNTO FINAL: la marca de cuándo consultamos va pegada en el mismo renglón, y un punto seguido de un
    # guion de continuación son un final y un "sigue" al mismo tiempo. El caso es el mismo y la expectativa es la
    # nueva. Dos oficinas, «pasó de A a B». La dirección del orden está confirmada (decisión del responsable), así que
    # dice dónde está aunque el día tenga varias oficinas. El caso es el mismo y la expectativa es la nueva (14.3).
    assert "Está en Despacho del juez desde el 08/09/2026." in visible
    assert "pasó de" not in visible
    # **B333: LA LISTA DE `/ultimos` UNE LAS OFICINAS DEL DÍA CON UNA
    # FLECHA** (es la única excepción a «de A a B»). Antes acá se exigía que no
    # hubiera ninguna flecha, que era la forma de entonces. El caso es el mismo y la
    # expectativa es la nueva (14.3).
    assert "08/09: de Mesa de giro a Despacho del juez" in visible, visible


def test_con_un_solo_movimiento_no_repite_el_recorrido():
    """El título ya lo dice; repetirlo es ruido."""
    from datetime import date as d
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": d(2026, 9, 1),
                            "tipo": "Casillero De Audiencias", "decreto": ""}])
    r = responder(repo, "ultimos")
    assert "Pasó por:" not in r


def test_ultimos_no_lleva_la_explicacion_de_la_oficina():
    """EL BOT SEÑALA, LA PÁGINA EXPLICA. Con el tipo en dos días, la
    explicación salía dos veces en el mismo mensaje; ahora no sale ninguna, y
    el título sigue estando."""
    from datetime import date as d
    from scripts.movimientos import clasificar
    ficha = clasificar("Alguacil")
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": d(2026, 9, 8), "tipo": "Alguacil", "decreto": ""},
                           {"fecha": d(2026, 9, 9), "tipo": "Alguacil", "decreto": ""}])
    r = responder(repo, "ultimos")
    # EL NOMBRE ES EL DEL PODER JUDICIAL y no el título del diccionario, y es lo único que la fuente afirma (sección
    # 7). ** ese nombre vive en la lista cronológica** y no en el bloque de oficinas por día, que se fue a la web.
    assert "Alguacil" in r, "el nombre crudo del Poder Judicial sigue estando"
    assert ficha["detalle"] not in r, "la explicación es de la página"


def test_el_aviso_de_chat_no_lleva_la_explicacion_de_la_oficina():
    import dias
    from datetime import date as d
    from scripts.movimientos import clasificar
    ficha = clasificar("Alguacil")
    jornadas = dias.agrupar(
        [{"fecha": d(2026, 9, 8), "tipo": "Alguacil", "decreto": ""}], "MAS")
    texto = dias.render_bot(jornadas[0])
    assert ficha["titulo"] in texto
    assert ficha["detalle"] not in texto


def test_el_render_de_chat_no_tiene_sangria_colgante():
    """El mail es de ancho fijo y la sangría alinea; Telegram envuelve solo y
    no la mantiene, así que la segunda línea vuelve al margen y el bloque se
    lee torcido."""
    import dias
    from datetime import date as d

    jornadas = dias.agrupar(
        [{"fecha": d(2026, 9, 1), "tipo": "Casillero De Audiencias",
          "decreto": ""}], "MAS")
    texto = dias.render_bot(jornadas[0])

    assert all(not l.startswith(" ") for l in texto.splitlines()), texto


def test_el_aviso_no_lleva_recorrido():
    """Llega sin que nadie lo pida: va corto. El recorrido es para la lectura
    que la persona busca."""
    import dias
    from datetime import date as d

    jornadas = dias.agrupar(
        [{"fecha": d(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": ""},
         {"fecha": d(2026, 9, 8), "tipo": "Despacho Del Juez", "decreto": ""}],
        "MAS")
    assert "Pasó por:" not in dias.render_bot(jornadas[0])


def test_ultimos_dice_donde_esta_ahora():
    """Es el dato más importante que tenemos y lo estábamos tirando: el
    hallazgo de la sección 5 es que `tipo` dice DÓNDE ESTÁ el expediente, así
    que el movimiento más reciente es su ubicación. El resumen del día elegía
    una línea por prioridad y descartaba el resto, con lo cual un día que
    terminó en Oficina Actuaria se resumía como "estuvo en trámite"."""
    from datetime import date as d
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": d(2026, 9, 9), "tipo": "Mesa De Giro",
                            "decreto": ""},
                           {"fecha": d(2026, 9, 9), "tipo": "Oficina Actuaria",
                            "decreto": ""}])
    r = responder(repo, "ultimos")
    # Opción (a): con dos oficinas el mismo día no se afirma cuál fue la
    # última. El caso de una sola sigue abajo.
    # La dirección del orden está confirmada (decisión del
    # responsable), así que dice dónde está aunque el día tenga varias oficinas.
    # El caso es el mismo y la expectativa es la nueva (14.3).
    assert "Está en <b>Oficina actuaria</b> desde el 09/09/2026." in r
    assert "pasó de" not in r
    assert "09/09/2026" in r


def test_ultimos_con_una_sola_oficina_dice_donde_esta_ahora():
    from datetime import date as d
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": d(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": ""},
                           {"fecha": d(2026, 9, 9), "tipo": "Oficina Actuaria", "decreto": ""}])
    r = responder(repo, "ultimos")
    assert "Está en <b>Oficina actuaria</b> desde el 09/09/2026." in r
    assert "pasó por" not in r


def test_si_lo_ultimo_es_un_decreto_no_dice_ubicacion():
    """Un decreto no es un lugar: ahí no hay ubicación, hay una resolución, y
    la línea del día ya lo dice."""
    from datetime import date as d
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": d(2026, 9, 9), "tipo": "Despacho Del Juez",
                            "decreto": ""},
                           {"fecha": d(2026, 9, 9), "tipo": "Decreto",
                            "decreto": "5/2026"}])
    r = responder(repo, "ultimos")
    assert not re.search(r"Desde el \S+ está en", r)


def test_si_lo_ultimo_es_un_decreto_igual_dice_cuando_consultamos():
    """Sin línea de ubicación la marca iba con ella y se perdía."""
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": date(2026, 9, 9), "tipo": "Decreto",
                            "decreto": "5/2026"}])
    r = responder(repo, "ultimos")
    assert "Está en" not in r and "pasó por" not in r
    assert "<i>Consultado hoy a las" in r


def test_el_casillero_de_audiencias_dice_dos_cosas_y_no_un_parrafo_de_dudas():
    """Es señal alta y llega a todos, y la palabra
    «audiencia» sola asusta o hace creer que hay una fecha. Lleva DOS oraciones sobre lo que el sistema
    registra (lo único verificado), sin el párrafo de «no sabemos qué significa» que se había sacado."""
    from scripts.movimientos import clasificar

    ficha = clasificar("Casillero De Audiencias")
    assert ficha["titulo"] == "Entró al casillero de audiencias"
    assert ficha["detalle"] == ("El sistema registra que pasó por este casillero. No dice si hay una "
                                "audiencia fijada ni cuándo.")
    assert ficha["detalle"].count(".") == 2


def test_la_consulta_no_le_habla_a_la_persona_de_nuestras_metricas():
    """"Nos sirve para saber cuánta gente lo necesita" convierte a alguien que
    vino con un problema en un dato de validación. La métrica se cuenta igual
    (sección 11); eso es asunto nuestro."""
    repo = RepoFalso(activas=[sus(1, "cautelar")])
    r = responder(repo, "consulta")
    for frase in ("cuánta gente", "nos sirve", "saber cuánta"):
        assert frase not in r, frase


def test_la_lista_no_cuenta_lo_que_muestra():
    """LA REGLA CAMBIÓ. La lista cerraba con "Seguís N de 3 expedientes", arriba de esos mismos N. Mismo caso,
    expectativa nueva. El tope lo sigue diciendo el mensaje del alta."""
    repo = RepoFalso(activas=[
        {"id": 1, "alias": "divorcio", "iue": "1-12345/2025", "ultimo_mov_at": date(2026, 9, 8)}])
    r = responder(repo, "EXPEDIENTES")
    assert "Seguís" not in r
    assert "divorcio" in r


# --- Los tres pasos de confirmación (sección 8) -----------------------------

def test_el_primer_paso_pregunta_si_lo_reconoce_y_no_ofrece_seguirlo():
    """No se pregunta "¿lo sigo?" antes de que la persona confirme que
    reconoce el expediente: el daño que esto evita es que siga uno ajeno por
    un error de tipeo y no se entere de nada del suyo."""
    repo = RepoFalso()
    r = responder(repo, "999-99999/2099")
    assert textos.BOT_RECONOCES in r
    assert "¿Lo seguimos?" not in r


def test_el_si_del_reconocimiento_da_de_alta_y_es_la_unica_confirmacion():
    """«¿Es el que estás buscando?» y «¿Lo seguimos?» eran dos confirmaciones seguidas sobre lo mismo; la web las
    fusionó el 15/09 (B66). El botón dice lo que hace y es el opt-in. Lo que sigue protegiendo el paso 1 es que SIN
    el estado `RECONOCE` un «sí» no da de alta nada."""
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "SI", ws(), explicito=True)
    alta = next(h for h in repo.hecho if h[0] == "alta")
    assert alta[2] == f"{textos.BOT_RECONOCES}\n> {textos.BOTON_RECONOZCO}", "el opt-in es la pregunta y el botón"
    assert "¿Lo seguimos?" not in r
    assert not hasattr(textos, "BOT_ENCONTRADO_PREGUNTA")
    # Sin ninguna pregunta abierta, el «sí» no hace nada
    assert responder(RepoFalso(), "si") == textos.BOT_NADA_QUE_CONFIRMAR


@pytest.mark.parametrize("texto", ["Sí.", "si!!", "¡Sí!", " Si . "])
def test_B624_M1_un_si_con_puntuacion_confirma_el_alta_y_no_cancela_la_pregunta(texto):
    """Un «Sí.» dictado caía en «no entendí» y, con una sola oportunidad
    (INTENTOS_PREGUNTA = 1), cancelaba el alta: había que volver a pedir el
    expediente y esperar otra vez al Poder Judicial."""
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, texto, ws(), explicito=True)
    assert [h for h in repo.hecho if h[0] == "alta"], "da de alta"
    assert "dejamos de preguntar" not in r


def test_B624_M1_un_no_con_puntuacion_tambien_es_un_no():
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    assert responder(repo, "No.") == textos.BOT_NO_RECONOCE
    assert not [h for h in repo.hecho if h[0] == "alta"]


def test_si_no_lo_reconoce_no_se_sigue_ni_se_manda_a_otro_sitio():
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "no", ws(), enlace_pj=lambda iue: "https://pj.ej/buscar")
    assert r == textos.BOT_NO_RECONOCE and "pj.ej" not in r and "Poder Judicial" not in r
    assert not [h for h in repo.hecho if h[0] == "alta"]


def test_despues_de_pedir_el_nombre_una_palabra_sola_alcanza():
    """Después de pedir el nombre, una palabra sola alcanza: hay una pregunta abierta guardada."""
    repo = RepoFalso(activas=[sus(7, "expediente 4")],
                     eligiendo=comandos.ALIAS, eligiendo_id=7)
    r = responder(repo, "cautelar")
    assert textos.BOT_NO_ENTENDI not in r
    assert [h for h in repo.hecho if h[0] == "alias" and h[2] == "cautelar"]


def test_una_palabra_suelta_sin_pregunta_abierta_sigue_sin_entenderse():
    """La frontera no se movió: sin una pregunta nuestra esperando respuesta,
    un texto cualquiera sigue siendo un texto cualquiera."""
    assert responder(RepoFalso(), "cautelar") == textos.BOT_NO_ENTENDI


# --- Una pregunta vieja no es una pregunta abierta --------------------------
#
# Visto en Telegram: a las 09:24 el bot preguntó de cuál expediente, a las
# 11:10 la persona escribió "hola", y la respuesta fue "No entendí" CON LOS
# TRES BOTONES de expedientes colgados abajo. Dos fallas encimadas: la
# pregunta no vencía nunca, y el texto decía una cosa mientras los botones
# decían otra.

def _viejo(estado, minutos):
    """El mismo estado, pero armado hace `minutos`."""
    e = dict(estado)
    e["actualizado_at"] = datetime.now(politicas.TZ) - timedelta(minutes=minutos)
    return e


def test_la_pregunta_de_cual_expediente_vence():
    from bot import sesion

    armada = {"eligiendo": "ULTIMOS", "eligiendo_id": None,
              "iue_pendiente": None, "actualizado_at": datetime.now(politicas.TZ)}
    assert sesion.eleccion_vigente(armada) == "ULTIMOS"
    assert sesion.eleccion_vigente(
        _viejo(armada, politicas.MINUTOS_CONFIRMACION + 1)) is None


def test_la_pregunta_del_alta_tambien_vence():
    """`iue_pendiente` tenía el mismo agujero que `eligiendo`.

    Un SI escrito horas después daba de alta un expediente que la persona ya
    no se acuerda de haber consultado, y consume uno de los tres cupos.
    """
    from bot import sesion

    armada = {"eligiendo": None, "iue_pendiente": "999-99999/2099",
              "actualizado_at": datetime.now(politicas.TZ)}
    assert sesion.pregunta_vigente(armada)
    # UNA CONFIRMACIÓN DE ALTA VALE 24 HORAS, no diez minutos. Pasados los
    # diez minutos viejos sigue abierta; vence recién a las 24 horas.
    assert sesion.pregunta_vigente(
        _viejo(armada, politicas.MINUTOS_CONFIRMACION + 1))
    assert sesion.pregunta_vigente(
        _viejo(armada, politicas.MINUTOS_CONFIRMACION_ALTA - 1))
    assert not sesion.pregunta_vigente(
        _viejo(armada, politicas.MINUTOS_CONFIRMACION_ALTA + 1))


@pytest.mark.parametrize("estado, es_alta", [
    ({"eligiendo": sesion.EDICTOS_CONFIRMAR}, True),
    ({"eligiendo": sesion.RECONOCE}, True),
    ({"iue_pendiente": "999-99999/2099"}, True),
    # LO QUE NO ES UN ALTA SIGUE EN DIEZ MINUTOS, y es lo que sostiene el
    # invariante de arriba: una palabra suelta tomada horas después como la
    # respuesta a una pregunta que no se acuerda de haber recibido.
    ({"eligiendo": sesion.EDICTOS_APELLIDOS}, False),
    ({"eligiendo": sesion.EDICTOS_NOMBRES}, False),
    ({"eligiendo": "ULTIMOS"}, False),
])
def test_solo_las_confirmaciones_de_alta_valen_24_horas(estado, es_alta):
    """LA DIRECCIÓN QUE IMPORTA es la segunda: que el plazo largo no se
    contagie a las preguntas en que se ESCRIBE. Se prueba a los diez minutos más
    uno, donde las dos políticas se separan."""
    armada = dict({"eligiendo": None, "iue_pendiente": None,
                   "actualizado_at": datetime.now(politicas.TZ)}, **estado)
    pasada_la_corta = _viejo(armada, politicas.MINUTOS_CONFIRMACION + 1)
    assert sesion.pregunta_vigente(pasada_la_corta) is es_alta
    assert not sesion.pregunta_vigente(
        _viejo(armada, politicas.MINUTOS_CONFIRMACION_ALTA + 1))


def test_el_plazo_largo_no_alcanza_a_las_confirmaciones_que_destruyen():
    """`BORRAR TODO` y la baja siguen en diez minutos: un `BORRAR TODO` de hace un día sigue armado y el segundo
    intento borra sin preguntar."""
    assert politicas.MINUTOS_CONFIRMACION_ALTA > politicas.MINUTOS_CONFIRMACION
    for que in ("borrar", "baja"):
        estado = {"confirmacion": que, "confirmacion_at": datetime.now(politicas.TZ)
                  - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1)}
        assert sesion.confirmacion_vigente(None, None, estado) is None, que


@pytest.mark.parametrize("estado, comando", [
    ({"eligiendo": sesion.EDICTOS_CONFIRMAR, "eligiendo_arg": '{"modo": "activar"}'}, "/buscar"),
    ({"eligiendo": sesion.EDICTOS_CONFIRMAR, "eligiendo_arg": '{"modo": "cambiar"}'}, "/buscar"),
    ({"eligiendo": sesion.EDICTOS_CONFIRMAR, "eligiendo_arg": '{"modo": "buscar"}'}, "/buscar_edictos"),
    ({"eligiendo": sesion.RECONOCE}, "/alta"),
    ({"iue_pendiente": "999-99999/2099"}, "/alta"),
])
def test_un_boton_de_la_ultima_pregunta_vencida_dice_como_repetirla(estado, comando):
    """El comando sale del ESTADO y no viaja en el botón (R1 y R8)."""
    sello = datetime.now(politicas.TZ) - timedelta(
        minutes=politicas.MINUTOS_CONFIRMACION_ALTA + 5)
    armada = dict({"eligiendo": None, "iue_pendiente": None, "actualizado_at": sello}, **estado)
    marca = str(int(sello.timestamp()))
    assert sesion.pregunta_vencida(armada, marca) == comando


@pytest.mark.parametrize("escrito", ["si", "sí", "Sí"])
@pytest.mark.parametrize("estado, comando", [
    ({"eligiendo": sesion.EDICTOS_CONFIRMAR, "eligiendo_arg": '{"modo": "activar"}'}, "/buscar"),
    ({"eligiendo": sesion.EDICTOS_CONFIRMAR, "eligiendo_arg": '{"modo": "buscar"}'}, "/buscar_edictos"),
    ({"eligiendo": sesion.RECONOCE, "iue_pendiente": "999-99999/2099"}, "/alta"),
    ({"iue_pendiente": "999-99999/2099"}, "/alta"),
])
def test_un_si_escrito_pasado_el_plazo_dice_que_vencio(estado, comando, escrito):
    """Lo que faltaba: un «sí» ESCRITO, no el botón, pasadas las 24 horas. Antes contestaba «no tenés nada pendiente
    para confirmar»; ahora dice lo mismo que el botón vencido, con el comando para repetir, y no da de alta."""
    repo = RepoFalso(**{k: v for k, v in estado.items()})
    repo._estado = _viejo(repo._estado, politicas.MINUTOS_CONFIRMACION_ALTA + 5)

    r = responder(repo, escrito)

    assert r == textos.BOT_PREGUNTA_VENCIDA.format(comando=comando)
    assert not repo.hecho, repo.hecho


def test_un_si_escrito_sin_pregunta_de_alta_sigue_diciendo_que_no_hay_nada():
    """LA OTRA DIRECCIÓN: sin pregunta guardada, o con una que no es de alta y
    venció, no se inventa un «venció»."""
    assert responder(RepoFalso(), "si") == textos.BOT_NADA_QUE_CONFIRMAR
    repo = RepoFalso(eligiendo="ULTIMOS")
    repo._estado = _viejo(repo._estado, politicas.MINUTOS_CONFIRMACION_ALTA + 5)
    assert responder(repo, "si") == textos.BOT_NADA_QUE_CONFIRMAR


def test_pregunta_vencida_no_se_confunde_con_una_pregunta_anterior_ni_con_una_abierta():
    """LAS DOS DIRECCIONES QUE IMPORTAN. (1) Si el estado cambió después, la marca
    del botón ya no coincide y es de OTRA pregunta: no se dice «venció», porque no
    es esa. (2) Si la pregunta sigue abierta, no hay nada vencido."""
    sello = datetime.now(politicas.TZ) - timedelta(minutes=politicas.MINUTOS_CONFIRMACION_ALTA + 5)
    vencida = {"eligiendo": sesion.EDICTOS_CONFIRMAR, "iue_pendiente": None,
               "actualizado_at": sello}
    assert sesion.pregunta_vencida(vencida, str(int(sello.timestamp()) - 3600)) is None
    assert sesion.pregunta_vencida(vencida, None) is None
    abierta = dict(vencida, actualizado_at=datetime.now(politicas.TZ))
    assert sesion.pregunta_vencida(abierta, str(int(abierta["actualizado_at"].timestamp()))) is None
    # Y una pregunta que no es de alta no tiene un comando con que repetirse acá
    lectura = {"eligiendo": "ULTIMOS", "iue_pendiente": None, "actualizado_at": sello}
    assert sesion.pregunta_vencida(lectura, str(int(sello.timestamp()))) is None


def test_sin_nada_pendiente_no_hay_pregunta_abierta():
    """La otra dirección del invariante de `guardar_estado`.

    El sello es `actualizado_at`, que se toca en CADA escritura, incluida la
    que limpia. Si la vigencia mirara solo el reloj, limpiar el estado dejaría
    una pregunta "recién armada" que no existe.
    """
    from bot import sesion

    assert not sesion.pregunta_vigente(
        {"eligiendo": None, "iue_pendiente": None,
         "actualizado_at": datetime.now(politicas.TZ)})


def test_con_la_pregunta_abierta_no_se_contesta_que_no_entendi():
    """El bug entero, de punta a punta."""
    repo = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio")])

    assert responder(repo, "ULTIMOS") == textos.BOT_CUAL_EXPEDIENTE

    # Un mensaje que no contesta: NO «no entendí», sino que soltamos la pregunta y cómo volver. LA REGLA CAMBIÓ dos
    # veces: se repetía una vez, y se suelta en el acto.
    r = responder(repo, "hola")
    assert r.startswith("No entendimos eso") and "/ultimos" in r
    assert textos.BOT_NO_ENTENDI not in r
    assert not repo._estado.get("eligiendo")


def test_vencida_la_pregunta_si_se_contesta_que_no_entendi():
    """Y entonces tampoco tienen que salir los botones."""
    repo = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio")])
    responder(repo, "ULTIMOS")
    repo._estado = _viejo(repo._estado, politicas.MINUTOS_CONFIRMACION + 1)

    assert responder(repo, "hola") == textos.BOT_NO_ENTENDI


def test_una_palabra_suelta_vieja_no_se_toma_como_alias():
    """El fallback del nombre se apoyaba en un pendiente que no vencía.

    Es el caso más caro de los tres: cualquier cosa que la persona escribiera
    horas después se convertía en el nombre del expediente.
    """
    repo = RepoFalso(activas=[sus(1, "expediente 1")])
    responder(repo, "ALIAS")
    assert repo._estado["eligiendo"] == "ALIAS"

    repo._estado = _viejo(repo._estado, politicas.MINUTOS_CONFIRMACION + 1)
    assert responder(repo, "hola") == textos.BOT_NO_ENTENDI
    assert not any(h[0] == "alias" for h in repo.hecho), repo.hecho


# --- La lectura consulta al PJ antes de contestar ---------------------------
#
# El bot contestó que el último movimiento era del 08/09 mientras el PJ ya tenía dos del 10/09, uno de ellos un
# decreto que prorrogaba una audiencia. No había bug: la última consulta era de la tarde anterior. Leer de nuestra
# base es leer una foto vieja.

class RepoConRefresco(RepoFalso):
    """El doble que sí tiene algo para refrescar."""

    def __init__(self, *a, chequeado_hace=None, **k):
        super().__init__(*a, **k)
        self.chequeado_hace = chequeado_hace
        self.pedidos = []

    def expediente_para_refrescar(self, conn, expediente_id, desde):
        self.pedidos.append(desde)
        if self.chequeado_hace is None:
            return {"id": expediente_id, "iue": "999-99999/2099"}
        visto = datetime.now(politicas.TZ) - self.chequeado_hace
        return ({"id": expediente_id, "iue": "999-99999/2099"}
                if visto < desde else None)


def test_ultimos_consulta_al_pj_antes_de_contestar():
    repo = RepoConRefresco(activas=[sus(1, "divorcio")],
                           movs=[{"fecha": date(2026, 9, 8),
                                  "tipo": "Mesa De Giro", "decreto": None}])
    llamadas = []
    responder(repo, "ultimos",
              refrescar_pj=lambda conn, exp: llamadas.append(exp["id"]))
    assert llamadas, "la lectura no fue a buscar nada al PJ"


def test_decretos_tambien_consulta():
    """Una resolución nueva es justo lo que la persona viene a ver."""
    repo = RepoConRefresco(activas=[sus(1, "divorcio")], decretos=[])
    llamadas = []
    responder(repo, "decretos",
              refrescar_pj=lambda conn, exp: llamadas.append(exp["id"]))
    assert llamadas


def test_dos_lecturas_seguidas_no_pegan_dos_veces_al_pj():
    """UN BOTÓN QUE SE PUEDE TOCAR VEINTE VECES SÍ ES POLLING.

    El piso vive en el repositorio, que no devuelve el expediente si se
    consultó hace poco. Acá se ejerce desde afuera: con el expediente recién
    chequeado, la lectura contesta igual y no consulta.
    """
    repo = RepoConRefresco(activas=[sus(1, "divorcio")],
                           chequeado_hace=timedelta(seconds=5),
                           movs=[{"fecha": date(2026, 9, 8),
                                  "tipo": "Mesa De Giro", "decreto": None}])
    llamadas = []
    r = responder(repo, "ultimos",
                  refrescar_pj=lambda conn, exp: llamadas.append(exp["id"]))
    assert not llamadas, "consultó al PJ dos veces seguidas"
    assert "Mesa de giro" in r, "y encima dejó de contestar"


def test_el_piso_usa_el_plazo_de_politicas():
    repo = RepoConRefresco(activas=[sus(1, "divorcio")], movs=[])
    responder(repo, "ultimos", refrescar_pj=lambda conn, exp: None)
    desde = repo.pedidos[0]
    esperado = (datetime.now(politicas.TZ)
                - timedelta(minutes=politicas.MINUTOS_ENTRE_LECTURAS))
    assert abs((desde - esperado).total_seconds()) < 5


def test_si_el_pj_no_contesta_la_lectura_igual_responde():
    """NUNCA UN ERROR. La persona no puede hacer nada con un timeout, y el
    dato viejo con la fecha de cuándo lo vimos sí le sirve."""
    repo = RepoConRefresco(activas=[sus(1, "divorcio")],
                           movs=[{"fecha": date(2026, 9, 8),
                                  "tipo": "Mesa De Giro", "decreto": None}])

    def se_cae(conn, exp):
        raise RuntimeError("el PJ no contesta")

    r = responder(repo, "ultimos", refrescar_pj=se_cae)
    assert "Mesa de giro" in r
    assert "error" not in r.lower()


def test_el_alta_dice_donde_esta_hoy_y_cuando_lo_revisamos(monkeypatch):
    """Al confirmar el alta dice la oficina de hoy, con la misma línea que /ultimos y la marca de cuándo consultamos."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE,
                     movs=[{"fecha": date(2026, 9, 8),
                            "tipo": "Mesa De Giro", "decreto": None}])
    r = responder(repo, "sí")
    # LA FORMA DEL RESPONSABLE, ESCRITA ACÁ ENTERA y no leída
    # de `textos` (14.3): comparar el mensaje contra la constante que lo arma no
    # puede fallar. Un hecho por renglón, líneas en blanco entre grupos, la promesa
    # de aviso UNA vez y «seguir» como verbo.
    hora = f"{repo._visto_at.astimezone(politicas.TZ):%H:%M}"
    # La confirmación dice que ya
    # lo seguimos y que le vamos a escribir, dónde está y cuándo lo revisamos; /ultimos, /menos y el cupo salen.
    assert marcado.sin_marcas(r) == (
        "Listo, ya seguís el expediente. Te avisamos por acá cada vez que se mueva.\n\n"
        f"Está en Mesa de giro desde el 08/09/2026. La última revisión en el Poder Judicial fue hoy a las {hora}.\n\n"
        # La última línea dejó de ser un comando opcional y pasó a ser la pregunta del nombre.
        # La pregunta del nombre sin «celular bloqueado».
        "¿Con qué nombre querés verlo en los avisos? Elegí uno que no diga de qué es el juicio.\n\nSi no elegís, aparece como «expediente 1».")
    # Las marcas: la oficina en negrita y la consulta en cursiva, y sin aplanar
    # lo que `armar` escapó.
    linea = [l for l in r.splitlines() if l.startswith("Está en")][0]
    assert "<b>Mesa de giro</b>" in linea and "&lt;" not in linea, linea
    assert f"<i>La última revisión en el Poder Judicial fue hoy a las {hora}.</i>" in linea, linea


def test_la_promesa_de_aviso_del_alta_sale_una_sola_vez_con_y_sin_edictos(monkeypatch):
    """La promesa salía DOS veces con los edictos prendidos («Cuando haya
    un movimiento nuevo te avisamos por acá» y «Te avisamos cuando se mueve y si
    aparece en un edicto») y la primera frase prometía aunque no hubiera edictos.
    Ahora es UNA, y cambia solo lo que dice según el interruptor."""
    repo = RepoFalso(iue_pendiente="999-99999/2099")
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    sin = marcado.sin_marcas(responder(repo, "sí"))
    assert sin.count("avisamos por acá") == 1 and "edicto" not in sin
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    con = marcado.sin_marcas(responder(RepoFalso(iue_pendiente="999-99999/2099"), "sí"))
    # La de los edictos es la segunda oración de la misma promesa: «también».
    assert con.count("Te avisamos por acá") == 1 and "También te avisamos si aparece en un edicto." in con


def test_el_mensaje_del_alta_no_se_pega_con_el_nombre_de_una_oficina_larga():
    """El defecto que vio el responsable. Con una oficina de nombre largo
    el renglón «Está en X desde el D. Consultado hoy HH:MM.» pasa de 60 caracteres,
    y `reflow` (que junta un renglón lleno con el siguiente) le pegaba «Con
    /ultimos…» en mitad de renglón y con «Con» en mayúscula. EL CONTROL ES QUE EL
    RENGLÓN PASE DE 60: sin eso el test no ejerce lo que dice."""
    repo = RepoFalso(iue_pendiente="999-99999/2099",
                     movs=[{"fecha": date(2026, 9, 8),
                            "tipo": "Casillero Esperando Publicaciones",
                            "decreto": None}])
    r = responder(repo, "sí")
    renglon = [l for l in r.splitlines() if l.startswith("Está en")][0]
    assert len(marcado.sin_marcas(renglon)) >= mod_api.LARGO_ENVUELTA, \
        "el control: el renglón largo es el caso que juntaba"
    assert mod_api.reflow(r).splitlines() == r.splitlines()


def test_el_alta_sin_movimientos_no_dice_nada_en_lugar_de_la_ubicacion():
    """LA DIRECCIÓN NEGATIVA. Sin un lugar que decir, no va ni la línea ni la
    mención de /ultimos, y nada en su lugar: un texto que tranquiliza afirma una
    ausencia (14.5), y /ultimos no tendría qué mostrar."""
    repo = RepoFalso(iue_pendiente="999-99999/2099", movs=[])
    r = responder(repo, "sí")
    assert "Está en" not in r and "última revisión" not in r
    assert "\n\n\n" not in r, "el hueco vacío no deja un renglón de más"


def test_ultimos_dice_cuando_lo_miramos():
    """La página tiene la hora en que se armó y el bot no tenía nada.

    Sin esto, "el expediente no se movió" y "hace un día que no miramos" son
    la misma pantalla y significan cosas opuestas.
    """
    repo = RepoFalso(activas=[sus(1, "divorcio")],
                     movs=[{"fecha": date(2026, 9, 8),
                            "tipo": "Mesa De Giro", "decreto": None}])
    # DOS DÍAS ATRÁS Y NO VEINTE HORAS: entre las 20 y las 24,
    # veinte horas atrás todavía es hoy y el texto es el de hoy, así que el test
    # fallaba según la hora a la que se corriera.
    repo._visto_at = datetime.now(politicas.TZ) - timedelta(days=2)
    r = responder(repo, "ultimos")
    # La marca de cuándo consultamos va pegada a la línea que afirma (en su renglón parecería un movimiento); en /ultimos va
    # arriba.
    visible = marcado.sin_marcas(r)
    renglones = visible.splitlines()
    i = next(k for k, l in enumerate(renglones) if l.startswith("Consultado el "))
    assert " a las " in renglones[i] and "hs" not in renglones[i]
    assert renglones[i + 1] == "Está en Mesa de giro desde el 08/09/2026.", renglones
    # Y la forma suelta sigue existiendo para cuando no hay línea que afirmar.
    assert textos.BOT_VISTO_HOY.startswith("Última consulta")


def test_ningun_texto_le_atribuye_al_pj_lo_que_vimos_nosotros():
    """LA PANTALLA AFIRMABA ALGO FALSO CON CONFIANZA.

    "Es lo último que registró el Poder Judicial" convierte nuestro atraso en
    un hecho del expediente. Lo que sabemos es qué vimos y cuándo.
    """
    prohibido = ("registró el Poder Judicial", "registra el Poder Judicial",
                 "tiene ninguna resolución registrada")
    # SOBRE LOS 881 Y NO SOBRE LOS 373: miraba solo las
    # constantes planas, así que las preguntas frecuentes (que son justo donde
    # se explica qué afirma el sistema del Poder Judicial) no se revisaban. Y
    # por `leido`, porque «registró el\nPoder Judicial» partido por el ancho
    # del correo pasaba en verde.
    from test_textos import textos_de_usuario, leido
    for nombre, valor in textos_de_usuario():
        for frase in prohibido:
            assert frase not in leido(valor), f"{nombre}: «{frase}»"


# --- El tope se dice antes de que rebote ------------------------------------

def test_el_alta_dice_el_tope_cuando_queda_un_lugar():
    """ACÁ EL DATO LE SIRVE: está pensando en sumar otro.

    Antes el tope solo aparecía cuando alguien intentaba el cuarto, o sea que la primera noticia del límite llegaba
    en forma de rechazo. (el documento de los 21 textos, n.º 3: «el cupo solo cuando queda uno») sale cuando queda
    un lugar, y no en cada alta. Las dos direcciones."""
    linea = textos.BOT_ALTA_QUEDA_UNO.format(tope=politicas.TOPE_EXPEDIENTES)
    uno = RepoFalso(iue_pendiente="999-99999/2099")
    assert linea not in responder(uno, "sí")
    activas = [sus(i, f"exp {i}") for i in range(1, politicas.TOPE_EXPEDIENTES - 1)]
    penultimo = RepoFalso(iue_pendiente="999-99999/2099", activas=activas)
    r = responder(penultimo, "sí")
    assert len(penultimo.suscripciones(None, 1)) == politicas.TOPE_EXPEDIENTES - 1, "el control: queda un lugar"
    assert linea in r


def test_el_numero_del_tope_sale_de_politicas_y_no_a_mano():
    """Un número dentro de una frase es un valor compartido (sección 14)."""
    assert f"{politicas.TOPE_EXPEDIENTES}" in " ".join(
        p + r for p, r in textos.FAQ)
    assert "{tope}" in textos.BOT_TOPE


def test_el_start_no_carga_con_el_tope():
    """Ese mensaje ya lleva qué hace el bot, que no somos el PJ y el pedido
    del número. Sumarle el cupo lo carga justo cuando la persona quiere
    resolver algo."""
    assert "de 3" not in textos.pedir_iue()
    assert "expedientes a la vez" not in textos.pedir_iue()


def test_ningun_aviso_lleva_el_cupo():
    """Procuración Digital mete el cupo en cada mail de novedades, y a su
    usuario le encaja porque administra una cartera (sección 12).

    Al nuestro le sobra: en un aviso de que se movió su juicio, "seguís 2 de
    3" es información administrativa en un momento en que está pensando en
    otra cosa.
    """
    for nombre, cuerpo in textos.CUERPOS.items():
        assert "{tope}" not in cuerpo, nombre
        assert "Seguís" not in cuerpo, nombre


def test_la_lectura_encola_los_avisos_de_lo_que_encuentra():
    """La lectura en vivo usa el mismo `chequeo.procesar` del worker, encolando: si no, mirar un expediente cancelaría sus avisos."""
    import inspect

    from telegram import adaptador
    from worker import chequeo

    fuente = inspect.getsource(adaptador._refrescar_pj)
    assert "chequeo.procesar" in fuente, (
        "la lectura dejó de usar el chequeo del worker: si guarda sin "
        "encolar, mirar el expediente cancela el aviso")
    assert "penalizar=False" in fuente, (
        "un PJ caído no puede subir `fallos` por haber mirado")

    # Y que `procesar` siga siendo quien encola: si alguien le sacara el
    # encolado, el comentario de arriba seguiría siendo cierto y la garantía
    # se caería igual.
    # El encolado vive en `incorporar`, que `procesar` llama y comparte con el alta.
    assert "incorporar(" in inspect.getsource(chequeo.procesar)
    assert "encolar(" in inspect.getsource(chequeo.incorporar), (
        "`chequeo.procesar` dejó de encolar: la lectura ahora guarda "
        "movimientos que nadie va a avisar")


def test_la_lectura_y_el_worker_no_son_dos_chequeos():
    """Una segunda versión sería una segunda idea de qué es un chequeo.

    Es la misma regla que `dias.py` para qué es una novedad: si la lectura
    tuviera su propio camino, las dos definiciones divergen y la que se queda
    atrás no falla, solo deja de avisar.
    """
    import inspect

    from telegram import adaptador
    from web import app as mod_app

    for modulo, nombre in ((adaptador, "_refrescar_pj"),
                           (mod_app, "crear_app")):
        fuente = inspect.getsource(getattr(modulo, nombre))
        if "procesar" in fuente:
            assert "chequeo.procesar" in fuente, (
                f"{nombre} llama a un `procesar` que no es el del worker")



def test_preguntas_lleva_a_la_pagina_y_no_muestra_las_preguntas():
    """/preguntas no muestra el texto: con veintidós preguntas el mensaje sería enorme, y así hay una sola versión, la
    de la web (sección 7).

    **Y EL ENLACE VA CON TEXTO**: la aserción pedía la URL cruda, que es justo lo que el pedido del responsable
    saca. El rótulo nombra el destino y va adentro de la oración, así que lo que se exige es que la dirección esté
    en el `href` y **no a la vista**."""
    import types
    import marcado
    r = sesion._atender_que_es(types.SimpleNamespace(enlace_preguntas="https://ejemplo.uy/faqs"))
    html = marcado.a_html(r)
    assert 'href="https://ejemplo.uy/faqs"' in html, html
    assert textos.BOT_PREGUNTAS_ROTULO in html, html
    # LA URL NO SALE DEL `href`: lo que aparece dos veces es la dirección, y
    # tiene que estar sola.
    assert html.count("https://ejemplo.uy/faqs") == 1, html
    for pregunta, _ in textos.FAQ:
        assert pregunta not in marcado.sin_marcas(html), pregunta
    assert responder(RepoFalso(), "que es") == textos.BOT_PREGUNTAS_SIN_ENLACE


def test_el_poder_judicial_no_aparece_antes_de_la_pregunta():
    """Lo de expe primero. Después del juzgado, el principio de la carátula y la fecha viene
    directo «¿Es el que estás buscando?», pegada a sus botones, sin el sitio del Poder Judicial antes."""
    r = sesion.responder(dobles.ConexionFalsa(), RepoFalso(), 1, "999-99999/2099", ws(),
                         enlace_pj=lambda iue: "https://pj.ej/buscar")
    assert "https://pj.ej/buscar" not in r and "carátula completa" not in r
    assert r.rstrip().endswith(textos.BOT_RECONOCES)


# --- El número de expediente tiene tope (sección 8) -------------------------

IUE_PRUEBA = "999-99999/2099"


def _contar_consultas():
    llamadas = []

    def consultar(iue):
        llamadas.append(iue)
        return ws()(iue)
    return consultar, llamadas


def test_el_numero_de_expediente_tiene_tope_por_cuenta():
    """EL TOPE DE 3 FRENA ALTAS, NO CONSULTAS.

    Cada número que se le manda al bot es una consulta al PJ que devuelve
    sede, fecha y fragmento. Sin este tope, una sola cuenta podía recorrer
    números sin freno.
    """
    conn = dobles.ConexionFalsa()
    consultar, llamadas = _contar_consultas()
    for _ in range(politicas.MAX_CONSULTAS_IUE_USUARIO_HORA):
        responder(RepoFalso(), IUE_PRUEBA, consultar, conn=conn)
    r = responder(RepoFalso(), IUE_PRUEBA, consultar, conn=conn)
    assert r == textos.BOT_CONSULTAS_TOPE_USUARIO
    assert len(llamadas) == politicas.MAX_CONSULTAS_IUE_USUARIO_HORA


def test_el_tope_cuenta_aunque_ya_siga_tres_expedientes():
    """Era justo el agujero: con el tope de 3 alcanzado el bot seguía
    contestando con los datos del expediente."""
    conn = dobles.ConexionFalsa()
    repo = RepoFalso(activas=[sus(1, "a"), sus(2, "b"), sus(3, "c")])
    consultar, llamadas = _contar_consultas()
    for _ in range(politicas.MAX_CONSULTAS_IUE_USUARIO_HORA):
        responder(repo, IUE_PRUEBA, consultar, conn=conn)
    assert responder(repo, IUE_PRUEBA, consultar, conn=conn) == \
        textos.BOT_CONSULTAS_TOPE_USUARIO
    assert len(llamadas) == politicas.MAX_CONSULTAS_IUE_USUARIO_HORA


def test_con_el_tope_global_alcanzado_el_bot_no_consulta(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_PJ_HORA", 0)
    consultar, llamadas = _contar_consultas()
    assert responder(RepoFalso(), IUE_PRUEBA, consultar) == \
        textos.BOT_CONSULTAS_TOPE_GLOBAL
    assert llamadas == []


def test_una_lectura_con_el_tope_global_alcanzado_contesta_con_lo_guardado(monkeypatch):
    """La lectura nunca devuelve un error: sin consulta, sigue con lo que ya
    teníamos, igual que cuando el PJ no contesta."""
    class Repo:
        def expediente_para_refrescar(self, conn, expediente_id, desde):
            return {"id": expediente_id}

    monkeypatch.setattr(politicas, "MAX_CONSULTAS_PJ_HORA", 0)
    llamadas = []
    assert sesion.refrescar(dobles.ConexionFalsa(), Repo(), 7,
                            lambda conn, exp: llamadas.append(exp)) is None
    assert llamadas == []


# --- El paso 1: primero la información, después la decisión ------------------

def test_el_hallazgo_pone_cada_dato_en_su_linea_y_la_pregunta_al_final():
    """Corrían todos en una oración y se leía apretado. Y la IUE no va: la
    persona la acaba de escribir."""
    consultar = lambda iue: dict(ws()(iue), caratula="INVENTADA, ANA C/ OTRO, LUIS")
    r = responder(RepoFalso(), IUE_PRUEBA, consultar=consultar, enlace_pj=comandos.enlace_pj)
    lineas = r.split("\n")
    assert lineas[0] == textos.BOT_ENCONTRADO_TITULO
    assert "Juzgado Letrado de Ejemplo de 2º Turno" in lineas, "la sede no va en su propia línea"
    caratula = next(l for l in lineas if l.startswith("Nombre del juicio (la carátula):"))
    assert "Último movimiento" not in caratula
    assert r.rstrip().endswith(textos.BOT_RECONOCES)
    assert IUE_PRUEBA not in r


def test_la_sede_va_con_el_nombre_entero_y_no_con_la_abreviatura():
    """B73: "Jdo.Ldo. Ejemplo 2ºT" es la forma del web service, y esta es la
    primera vez que la persona ve el juzgado de su expediente.

    `nombre_legible` devuelve el original cuando la forma no se reconoce:
    preferimos la abreviatura del Poder Judicial a un nombre inventado.
    """
    datos = {"sede": "Jdo.Ldo. Ejemplo 2ºT", "caratula": "APELLIDO, N"}
    bloque = sesion.info_encontrado(datos, "03/09/2026")
    assert bloque.startswith("Juzgado Letrado de Ejemplo de 2º Turno")
    raro = sesion.info_encontrado({"sede": "Sede Rara Inventada",
                                   "caratula": "APELLIDO, N"}, "03/09/2026")
    assert raro.startswith("Sede Rara Inventada"), "sin forma reconocida, tal cual"


def test_la_sede_lleva_su_direccion_si_la_tenemos_y_si_no_solo_el_nombre():
    datos = {"sede": "Jdo.Ldo. Ejemplo 2ºT", "caratula": "APELLIDO, N",
             "ultimo_mov_at": None}
    con = sesion.info_encontrado(datos, "03/09/2026",
                                 direccion="Calle Inventada 123, Ejemplo")
    assert con.startswith("Juzgado Letrado de Ejemplo de 2º Turno\nCalle Inventada 123, Ejemplo\n\n")
    assert sesion.info_encontrado(datos, "03/09/2026").startswith(
        "Juzgado Letrado de Ejemplo de 2º Turno\n\nNombre del juicio")
    assert sesion.info_encontrado({**datos, "sede": None}, "03/09/2026"
                                  ).startswith("Nombre del juicio")


def test_el_bot_y_la_web_preguntan_lo_mismo():
    assert textos.BOT_RECONOCES == "¿Es el que estás buscando?"
    # La pregunta de abajo es la misma en los dos. El título del bot fue «¿Es este tu expediente?» y volvió a
    # afirmar en B932: con dos preguntas en el mismo mensaje no se sabía cuál contestaban los botones.
    assert textos.BOT_ENCONTRADO_TITULO == "Encontramos este expediente:"
    assert textos.TITULO_ALTA_RECONOCER == "Encontramos un expediente"


# --- El PJ sin respuesta y el corte automático (sección 8) -------------------

def test_sin_respuesta_del_pj_no_dice_que_no_lo_encontro():
    """Decía "No encontré ese expediente" y la persona revisaba un número que
    estaba bien (sección 14.5)."""
    r = responder(RepoFalso(), "999-99999/2099",
                  lambda iue: {"estado": "", "sin_respuesta": True})
    assert r == textos.BOT_PJ_SIN_RESPUESTA


def test_con_el_corte_abierto_no_consulta_ni_gasta_topes():
    llamadas = []

    def consultar(iue):
        llamadas.append(iue)
        return {"estado": "DATOS DEL EXPEDIENTE"}
    consultar.cortado = lambda: True
    conn = dobles.ConexionFalsa()
    r = responder(RepoFalso(), "999-99999/2099", consultar, conn=conn)
    assert r == textos.BOT_PJ_SIN_RESPUESTA
    assert llamadas == []
    assert not any("topes_por_hora" in sql for sql, _ in conn.ejecutado)


def test_el_si_sin_respuesta_del_pj_deja_la_pregunta_armada():
    repo = RepoFalso(iue_pendiente="999-99999/2099")
    r = responder(repo, "si", lambda iue: {"estado": "", "sin_respuesta": True})
    assert r == textos.BOT_PJ_SIN_RESPUESTA
    assert not any(h[0] == "alta" for h in repo.hecho)
    assert repo.hecho == []


def test_una_lectura_con_el_corte_abierto_no_refresca():
    def refrescar_pj(conn, exp):
        raise AssertionError("consultó con el corte abierto")
    refrescar_pj.cortado = lambda: True
    assert sesion.refrescar(dobles.ConexionFalsa(), RepoFalso(), 7,
                            refrescar_pj) is None


def test_el_numero_en_el_bot_cuenta_sus_pedidos_al_pj():
    conn = dobles.ConexionFalsa()
    responder(RepoFalso(), "999-99999/2099", conn=conn)
    assert "pedidos_pj" in dobles.contadas(conn)


# --- La dirección de la sede en el paso 1 -------------------------------------

def test_el_paso_uno_lleva_la_direccion_de_la_sede(monkeypatch):
    monkeypatch.setattr(sesion.sedes, "direccion_de", lambda conn, sede: {
        "nombre": sede, "direccion": "Calle Inventada 123",
        "localidad": "Villa Inventada"})
    r = responder(RepoFalso(), "999-99999/2099")
    assert "Juzgado Letrado de Ejemplo de 2º Turno\nCalle Inventada 123, Villa Inventada" in r


def test_si_la_direccion_no_se_puede_leer_el_paso_uno_sale_igual(monkeypatch):
    def rompe(conn, sede):
        raise RuntimeError("sin tabla")
    monkeypatch.setattr(sesion.sedes, "direccion_de", rompe)
    r = responder(RepoFalso(), "999-99999/2099")
    assert "Juzgado Letrado de Ejemplo de 2º Turno" in r and textos.BOT_RECONOCES in r


def test_la_localidad_no_se_repite_si_la_direccion_ya_la_nombra(monkeypatch):
    monkeypatch.setattr(sesion.sedes, "direccion_de", lambda conn, sede: {
        "nombre": sede, "direccion": "Calle Inventada 123, Villa Inventada",
        "localidad": "Villa Inventada"})
    assert sesion.direccion_de_sede(None, "x") == "Calle Inventada 123, Villa Inventada"


# --- /alta ------------------------------------------------------------------

def test_alta_con_el_numero_es_lo_mismo_que_el_numero_solo():
    assert comandos.parsear("alta 999-99999/2099") == comandos.parsear("999-99999/2099")
    assert comandos.parsear("ALTA IUE: 999-99999/2099").nombre == comandos.IUE


def test_alta_sin_numero_pide_el_numero_y_con_otra_cosa_muestra_el_formato():
    repo = RepoFalso()
    assert responder(repo, "alta") == textos.BOT_ALTA_SIN_NUMERO
    assert repo.estado(None, 1)["eligiendo"] == sesion.PIDIENDO_IUE, (
        "sin la marca, el número que venga después no se distingue de uno suelto")
    assert responder(RepoFalso(), "alta hola") == textos.BOT_IUE_MAL_FORMADA


def test_alta_va_primero_en_la_ayuda_y_en_el_menu():
    from telegram.adaptador import comandos_del_menu
    primera = next(l for l in textos.BOT_COMANDOS.splitlines() if l.startswith("/"))
    assert primera.startswith("/alta")
    assert comandos_del_menu()[0]["command"] == "alta"


# --- /juzgado ---------------------------------------------------------------

# --- Sin movimientos: dos causas distintas ----------------------

def _datos_con(movimientos):
    return sesion.datos_del_expediente(
        lambda i: {"estado": "DATOS DEL EXPEDIENTE", "caratula": "",
                   "movimientos": movimientos}, "999-99999/2099")


def test_con_el_listado_vacio_se_dice_que_el_sistema_no_muestra_movimientos():
    datos = _datos_con([])
    texto = sesion.info_encontrado(datos, fechas.corta(datos["ultimo_mov_at"]))
    assert textos.ENCONTRADO_SIN_MOVIMIENTOS in texto
    assert "sin registrar" not in texto and "Último movimiento" not in texto


def test_con_movimientos_de_fecha_ilegible_no_se_afirma_que_no_haya():
    """El listado trae movimientos y ninguna fecha se puede leer: decir que no
    tiene movimientos sería falso. Se omite la línea."""
    datos = _datos_con([{"fecha": "cualquier cosa", "tipo": "Mesa De Giro",
                         "decreto": "", "sede": "Jdo.Ldo. Ejemplo 2ºT"}])
    assert datos["movimientos_ws"] == 1 and datos["ultimo_mov_at"] is None
    texto = sesion.info_encontrado(datos, fechas.corta(datos["ultimo_mov_at"]))
    assert textos.ENCONTRADO_SIN_MOVIMIENTOS not in texto
    assert "Último movimiento" not in texto and "sin registrar" not in texto


def test_la_lista_sin_fecha_no_dice_sin_registrar():
    # Con el número, que es con lo que la persona pregunta en el juzgado.
    assert sesion._item_lista(1, {"alias": "divorcio", "iue": "1-12345/2025", "ultimo_mov_at": None}) == \
        "1. <b>divorcio</b> (1-12345/2025)"
    assert marcado.sin_marcas(sesion._item_lista(2, {"alias": "b", "iue": "1-12345/2025", "ultimo_mov_at": date(2026, 9, 3)})) == \
        "2. b (1-12345/2025), último movimiento 03/09/2026"


def test_una_consulta_con_fechas_ilegibles_se_cuenta():
    import metricas
    conn = dobles.ConexionFalsa()
    sesion.contar_fechas_ilegibles(conn, _datos_con(
        [{"fecha": "x", "tipo": "Oficios", "decreto": "", "sede": ""}]))
    assert metricas.CONSULTAS_CON_FECHAS_ILEGIBLES in dobles.contadas(conn)
    vacia = dobles.ConexionFalsa()
    sesion.contar_fechas_ilegibles(vacia, _datos_con([]))
    assert dobles.contadas(vacia) == []


# --- "2" y el nombre contestan "¿de cuál?" ----------------------

def _eligiendo(comando, **extra):
    return RepoFalso(activas=[sus(1, "divorcio"), sus(2, "situación")],
                     eligiendo=comando, **extra)


def test_el_numero_solo_contesta_de_cual():
    """La respuesta más natural a "¿De cuál?" es el número de la lista, y se
    contestaba con el error de formato de expediente (sección 14.5)."""
    repo = _eligiendo(comandos.BAJA)
    r = responder(repo, "2")
    assert ("baja", 2) in repo.hecho
    assert "situación" in r and "formato" not in r


@pytest.mark.parametrize("escrito", ["situación", "SITUACION", "  Situacion "])
def test_el_nombre_contesta_de_cual_sin_importar_mayusculas_ni_tildes(escrito):
    repo = _eligiendo(comandos.MENOS)
    responder(repo, escrito)
    assert ("nivel", 2, comandos.MENOS) in repo.hecho


def test_un_numero_fuera_de_la_lista_dice_que_no_esta_y_no_el_formato():
    r = responder(_eligiendo(comandos.DECRETOS), "9")
    assert r == textos.BOT_FUERA_DE_RANGO.format(total=2)


def test_nombre_con_la_palabra_ya_escrita_elige_por_numero():
    repo = _eligiendo(comandos.ALIAS, eligiendo_arg="casa")
    responder(repo, "1")
    assert ("alias", 1, "casa") in repo.hecho


def test_sin_pregunta_abierta_el_numero_solo_no_se_asume_que_sea_nada():
    """Antes contestaba el formato de expediente. un número suelto no se asume que sea un alta: puede ser cualquier
    cosa."""
    assert responder(RepoFalso(activas=[sus(1, "divorcio")]), "2") == textos.BOT_NO_ENTENDI


def test_con_la_pregunta_vencida_el_numero_no_elige_nada():
    repo = _eligiendo(comandos.BAJA)
    repo._estado["actualizado_at"] = AHORA - timedelta(minutes=politicas.MINUTOS_CONFIRMACION + 1)
    # Vencida la pregunta, el "2" no elige nada; y tampoco se lee como un número de expediente mal escrito.
    assert responder(repo, "2") == textos.BOT_NO_ENTENDI
    assert not any(h[0] == "baja" for h in repo.hecho)


# --- Una pregunta abierta no deja enganchado a nadie ------------

CASOS_PREGUNTA = [
    pytest.param(dict(activas=[sus(1, "a"), sus(2, "b")], eligiendo=comandos.BAJA),
                 textos.BOT_ELEGI_DE_LA_LISTA, "/baja", id="baja de cuál"),
    pytest.param(dict(activas=[sus(1, "a"), sus(2, "b")], eligiendo=comandos.ULTIMOS),
                 textos.BOT_ELEGI_DE_LA_LISTA, "/ultimos", id="ultimos de cuál"),
    pytest.param(dict(activas=[sus(1, "a"), sus(2, "b")], eligiendo=comandos.ALIAS,
                      eligiendo_arg="casa"),
                 textos.BOT_ELEGI_DE_LA_LISTA, "/alias", id="nombre de cuál"),
    pytest.param(dict(activas=[sus(7, "a")], confirmacion="baja", confirmacion_id=7),
                 textos.BOT_CONTESTA_SI_O_NO, "/baja", id="confirmar baja"),
    # CON BOTONES, LA RESPUESTA INVÁLIDA ES UNA LÍNEA:
    # repetir la pantalla entera daba cuatro iguales en diez minutos.
    pytest.param(dict(activas=[sus(7, "a")], confirmacion="borrar"),
                 textos.BOT_BORRAR_TOCA_UN_BOTON, "/borrar_todo",
                 id="confirmar borrar todo"),
    # EL RECONOCIMIENTO TAMBIÉN CONTESTA UNA LÍNEA: repetía
    # el bloque con el enlace al Poder Judicial ante cualquier texto.
    pytest.param(dict(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE),
                 textos.BOT_RECONOCES_TOCA_UN_BOTON, "/alta", id="alta reconocer"),
    pytest.param(dict(iue_pendiente="999-99999/2099"),
                 textos.BOT_CONTESTA_SI_O_NO, "/alta", id="alta lo sigo"),
]


def _nada_pendiente(repo):
    e = repo.estado(None, 1)
    return not (e.get("eligiendo") or e.get("confirmacion") or e.get("iue_pendiente"))


@pytest.mark.parametrize("estado, error, comando", CASOS_PREGUNTA)
def test_la_primera_respuesta_invalida_deja_de_preguntar(estado, error, comando):
    """Con un texto que no contesta, la pregunta se suelta en el acto y se dice cómo volver. Antes se repetía una vez y
    la persona quedaba enganchada. Mismo caso, expectativa nueva (14.3)."""
    repo = RepoFalso(**estado)
    primera = responder(repo, "hola")
    assert primera.startswith("No entendimos eso") and f"{comando} de nuevo" in primera and "/ayuda" not in primera
    assert _nada_pendiente(repo)
    assert responder(repo, "tampoco") == textos.BOT_NO_ENTENDI


@pytest.mark.parametrize("estado, error, comando", CASOS_PREGUNTA)
def test_un_comando_valido_se_atiende_y_descarta_la_pregunta(estado, error, comando):
    """Quien escribe ayuda con una pregunta abierta quiere ayuda, no elegir."""
    repo = RepoFalso(**estado)
    assert responder(repo, "ayuda") == sesion.ayuda()
    # La pregunta se descarta y queda el menú de la ayuda, que no es una pregunta: lo que se escriba
    # después lo descarta también.
    e = repo.estado(None, 1)
    assert e.get("eligiendo") == sesion.AYUDA_MENU and not (e.get("confirmacion") or e.get("iue_pendiente"))
    assert responder(repo, "hola") == textos.BOT_NO_ENTENDI
    assert _nada_pendiente(repo)


def test_despues_de_soltar_la_pregunta_un_numero_suelto_no_actua():
    """Soltada la pregunta, «2» ya no elige nada: no da de baja un expediente
    por un número que llegó tarde."""
    repo = RepoFalso(activas=[sus(1, "a"), sus(2, "b")], eligiendo=comandos.BAJA)
    responder(repo, "hola")
    responder(repo, "2")
    assert ("baja", 2) not in repo.hecho


def test_despues_de_soltar_el_alta_un_si_no_la_confirma():
    repo = RepoFalso(iue_pendiente="999-99999/2099", eligiendo=sesion.RECONOCE)
    responder(repo, "hola")
    responder(repo, "si")
    assert not [h for h in repo.hecho if h[0] == "alta"], "un «sí» suelto después de soltar el alta no da de alta"


def test_B624_M3_los_textos_del_alias_no_dan_la_materia_del_juicio_de_ejemplo():
    """El alias va en todos los avisos y se ve con el celular bloqueado: un ejemplo como «divorcio» le enseña a poner
    justo eso. Los cuatro textos que pedían el nombre usaban el consejo; solo la pregunta. La del alta tiene el
    texto del documento de los 21, que da el mismo consejo con sus palabras."""
    for texto in (textos.BOT_ALTA_ALIAS_PREGUNTA, textos.BOT_NOMBRE_SIN_ARGUMENTO,
                  textos.BOT_ALIAS_PARECE_NUMERO, textos.BOT_ALIAS_PARECE_IUE):
        assert "divorcio" not in texto.lower() and "ej:" not in texto.lower() and "por ejemplo" not in texto.lower()
    assert textos.EDICTOS_ALIAS_CONSEJO in textos.BOT_NOMBRE_SIN_ARGUMENTO
    # La del alta dice para qué sirve el nombre sin asustar («celular bloqueado» asustó a la usuaria externa).
    assert "no diga de qué es el juicio" in textos.BOT_ALTA_ALIAS_PREGUNTA
    assert "bloqueado" not in textos.BOT_ALTA_ALIAS_PREGUNTA


def test_con_nombre_esperando_la_palabra_lo_que_no_es_un_comando_es_el_nombre():
    """«gracias», «ok», «el de la casa» siguen siendo el nombre."""
    for texto in ("gracias", "ok", "el de la casa"):
        repo = RepoFalso(activas=[sus(7, "a")], eligiendo=comandos.ALIAS, eligiendo_id=7)
        responder(repo, texto)
        assert ("alias", 7, texto) in repo.hecho, texto


@pytest.mark.parametrize("repo_y_texto", [
    (lambda: RepoFalso(activas=[sus(7, "a")], eligiendo=comandos.ALIAS, eligiendo_id=7), "gracias"),
    (lambda: _eligiendo(comandos.BAJA), "2"),
], ids=["el nombre escrito", "el número de la lista"])
def test_B674_la_respuesta_por_el_camino_recursivo_conserva_los_dos_enlaces(repo_y_texto, monkeypatch):
    """Las dos respuestas que se rearman llamando de nuevo a `responder` (el nombre escrito sin barra y la elección
    escrita) pasan `enlace_preguntas` y `enlace_privacidad`: sin eso, lo que se conteste por ese camino sale sin enlaces."""
    hacer_repo, texto = repo_y_texto
    original, llamadas = sesion.responder, []

    def espia(*a, **k):
        llamadas.append(k)
        return original(*a, **k)
    monkeypatch.setattr(sesion, "responder", espia)
    espia(dobles.ConexionFalsa(), hacer_repo(), 1, texto, ws(),
          enlace_preguntas="https://ej.uy/que-es", enlace_privacidad="https://ej.uy/privacidad")
    assert len(llamadas) == 2, "tiene que haber pasado por la llamada recursiva"
    assert llamadas[1]["enlace_preguntas"] == "https://ej.uy/que-es"
    assert llamadas[1]["enlace_privacidad"] == "https://ej.uy/privacidad"


def test_B624_M2_con_nombre_esperando_un_comando_sin_barra_no_es_el_nombre():
    """«menos» sin barra es justo lo que enseñan las preguntas frecuentes y
    quedaba como alias («Listo, ahora se llama "menos"»). Un comando sin barra
    es el comando; con barra o desde un botón también."""
    for texto in ("menos", "mas", "ayuda", "baja"):
        repo = RepoFalso(activas=[sus(7, "a")], eligiendo=comandos.ALIAS, eligiendo_id=7)
        r = responder(repo, texto)
        assert not any(h[0] == "alias" for h in repo.hecho), texto
        assert 'aparecerá como' not in r, texto

    repo = RepoFalso(activas=[sus(7, "a")], eligiendo=comandos.ALIAS, eligiendo_id=7)
    assert responder(repo, "ayuda", explicito=True) == sesion.ayuda()
    assert not any(h[0] == "alias" for h in repo.hecho)


def test_B624_M2_el_boton_dejarlo_como_cierra_la_pregunta_sin_cambiar_el_alias():
    """El botón manda NO con la marca; un «no» escrito hace lo mismo. Antes no
    había forma de quedarse con el nombre automático sin escribir algo."""
    for explicito in (True, False):
        repo = RepoFalso(activas=[sus(7, "expediente 1")], eligiendo=comandos.ALIAS, eligiendo_id=7)
        r = responder(repo, "NO" if explicito else "no", explicito=explicito)
        assert r == "Listo, lo dejamos como «expediente 1». Te escribimos por acá cuando haya novedades."
        assert not any(h[0] == "alias" for h in repo.hecho)
        assert repo.hecho[-1][0] == "estado", "la pregunta quedó cerrada"


def test_los_textos_de_cancelacion_usan_los_nombres_acordados():
    """Se arman en sesion.py y no en textos.py, así que el test de frases
    confusas de test_textos no las veía: "dar de baja" pasó por eso."""
    for accion, _ in sesion._PARA_VOLVER.values():
        texto = textos.BOT_PREGUNTA_CANCELADA.format(accion=accion, comando="x").lower()
        for frase in ("dejar de avisarme", "dejamos de avisarte", "dar de baja"):
            assert frase not in texto, texto


def test_los_nombres_viejos_de_las_preguntas_frecuentes_siguen_funcionando():
    """/que_es pasó a /preguntas. Quien aprendió el viejo no tiene por qué recibir "no entendí"."""
    from telegram.adaptador import normalizar_comando
    for escrito in ("/preguntas_frecuentes", "preguntas_frecuentes", "/preguntas", "preguntas",
                    "/que_es", "que_es", "que es", "qué es"):
        assert comandos.parsear(normalizar_comando(escrito)).nombre == comandos.QUE_ES, escrito


def test_la_bienvenida_se_presenta():
    """(n.º 17) la ayuda es «¿Qué querés hacer?» con botones, y la presentación queda en la bienvenida."""
    # La misma frase que dice qué es expe en la ayuda y en Telegram antes de «Iniciar».
    linea = textos.LINEA_EXPE if politicas.EDICTOS_ACTIVO else textos.LINEA_EXPE_SIN_EDICTOS   # Los edictos, solo si están prendidos
    assert textos.pedir_iue().startswith(f"{textos.SALUDO} {linea}")
    assert "te mostramos la resolución" not in textos.pedir_iue()


# --- Las marcas ------------------------------------------------

def test_la_ayuda_es_la_pregunta_del_documento_y_debajo_los_comandos():
    """«¿Qué querés hacer?» y debajo la lista de `BOT_COMANDOS`, la misma del menú de Telegram."""
    assert textos.BOT_AYUDA == "¿Qué querés hacer?"
    # Antes, una línea de qué es expe.
    assert marcado.sin_marcas(sesion.ayuda()) == f"{textos.BOT_AYUDA_QUE_ES}\n\n{textos.BOT_AYUDA}\n\n{textos.BOT_AYUDA_COMANDOS}"
    assert "/" not in textos.BOT_AYUDA


def test_ultimos_escapa_el_alias_y_marca_titulo_oficina_y_consulta():
    """El alias lo escribe la persona: un `<` sin escapar hace que Telegram
    rechace el mensaje entero."""
    repo = RepoFalso(activas=[sus(1, "a<b&c")],
                     movs=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": None}])
    r = responder(repo, "ultimos")
    assert r.startswith("<u><b>a&lt;b&amp;c</b></u>")
    assert "<b>Mesa de giro</b>" in r
    # PEGADA A LA LÍNEA.
    assert "<i>Consultado hoy a las" in r
    assert "hábil" not in r


def test_ultimos_sin_hora_de_consulta_no_inventa_una_marca():
    """LA REGLA CAMBIÓ: sin "es lo último que vimos". Sin consulta registrada no hay marca, y no se escribe otra frase
    en su lugar (el caso está pendiente de decisión: el alta sí consultó)."""
    repo = RepoFalso(activas=[sus(1, "divorcio")],
                     movs=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": None}])
    repo._visto_at = None
    visible = marcado.sin_marcas(responder(repo, "ultimos"))
    assert "Está en Mesa de giro desde el 08/09/2026." in visible
    assert "vimos" not in visible and "Consultado" not in visible


# --- LOS ABOGADOS EN LAS LECTURAS (B84) -------------------------------------
#
# Nombres inventados enteros (R5): del campo real se copió la forma (el
# prefijo, la coma separadora y la coma final) y nunca el contenido.

_ABOGADOS = {"abogado_actor": "Dr/Dra. Ramona QUINTANILLA,",
             "abogado_demandante": "Dr/Dra. NIEVES ARAMBURU, Dr/Dra. Anselmo Peñarol,"}


def _repo_refrescable(**kw):
    repo = RepoFalso(**kw)
    repo.refrescable = True
    return repo


def _refrescar_con_abogados(conn, exp):
    """El gancho del adaptador devuelve lo que trajo la consulta. Los abogados
    vienen en la misma respuesta que la carátula y no se guardan en ningún
    lado: si no vuelven por acá, se pierden."""
    import abogados
    return {"ok": 1, "abogados": abogados.de(_ABOGADOS)}


def test_ultimos_muestra_los_abogados_que_figuran_sin_decir_de_que_lado():
    """El mapeo de cuál campo es de cada parte no está
    confirmado por una fuente y el responsable vio los roles invertidos, así que
    van los nombres que figuran, SIN rótulo de parte."""
    repo = _repo_refrescable(activas=[sus(1, "cautelar")],
                             movs=_movs((_date(2026, 9, 9), "Mesa De Giro", "")))
    r = responder(repo, "ultimos", refrescar_pj=_refrescar_con_abogados)
    assert ("Abogados que figuran en el expediente: Ramona Quintanilla, "
            "Nieves Aramburu, Anselmo Peñarol") in r
    assert "del actor" not in r and "del demandado" not in r


def test_decretos_tambien_los_muestra():
    repo = _repo_refrescable(activas=[sus(1, "cautelar")],
                             decretos=[{"fecha": _date(2026, 9, 9), "decreto": "1707"}],
                             movs=_movs((_date(2026, 9, 9), "Decreto", "1707")))
    r = responder(repo, "decretos", refrescar_pj=_refrescar_con_abogados)
    assert "Ramona Quintanilla" in r


def test_sin_consultar_no_hay_linea_y_no_se_afirma_nada():
    """No se guardan, así que una lectura que no volvió a consultar no tiene
    nada que mostrar. La ausencia de la línea no dice que no haya abogado,
    igual que el teléfono del juzgado que no tenemos."""
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=_movs((_date(2026, 9, 9), "Mesa De Giro", "")))
    r = responder(repo, "ultimos")
    assert "Abogado" not in r and "abogado" not in r


def test_un_solo_abogado_va_en_singular_y_sin_lado():
    repo = _repo_refrescable(activas=[sus(1, "cautelar")],
                             movs=_movs((_date(2026, 9, 9), "Mesa De Giro", "")))
    r = responder(repo, "ultimos",
                  refrescar_pj=lambda conn, exp: {
                      "abogados": (("Ramona Quintanilla",), ())})
    assert "Abogado que figura en el expediente: Ramona Quintanilla" in r
    assert "demandado" not in r and "actor" not in r


def test_un_abogado_repetido_en_los_dos_campos_se_muestra_una_vez():
    repo = _repo_refrescable(activas=[sus(1, "cautelar")],
                             movs=_movs((_date(2026, 9, 9), "Mesa De Giro", "")))
    r = responder(repo, "ultimos",
                  refrescar_pj=lambda conn, exp: {
                      "abogados": (("Ramona Quintanilla",), ("Ramona Quintanilla",))})
    assert r.count("Ramona Quintanilla") == 1


# -------------------------------------------------------------------------- Ningún mensaje sale con una etiqueta
# a la vista

def test_la_pregunta_repetida_no_pierde_las_marcas(monkeypatch):
    """La pregunta repetida conserva el tipo `Marcado`: pegada con una f-string sería `str` y el canal la escaparía, perdiendo la
    negrita.
    """
    # EL CAMINO DE REPETIR LA PREGUNTA, con la política de antes: se suelta en el primer intento, y esto sigue
    # cubriendo el código.
    monkeypatch.setattr(politicas, "INTENTOS_PREGUNTA", 2)
    repo = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio")],
                     confirmacion="baja", confirmacion_id=1)
    r = responder(repo, "dfs")
    assert isinstance(r, marcado.Marcado), "una f-string la volvería texto común"
    assert "&lt;" not in marcado.a_html(r)


def test_ningun_mensaje_del_bot_sale_con_una_etiqueta_a_la_vista():
    """Barrido por los caminos que juntan pedazos: una etiqueta escapada (`&lt;b&gt;`) siempre es un error. Cada camino nuevo va
    acá.
    """
    tres = [sus(1, "cautelar"), sus(2, "divorcio")]
    caminos = {
        "borrar todo": (RepoFalso(activas=tres), "borrar todo"),
        "borrar, respuesta inválida": (
            RepoFalso(activas=tres, confirmacion="borrar"), "dfs"),
        "expedientes": (RepoFalso(activas=tres), "expedientes"),
        "ayuda": (RepoFalso(activas=tres), "ayuda"),
        "baja sin número": (RepoFalso(activas=tres), "baja"),
        "baja, respuesta inválida": (
            RepoFalso(activas=tres, eligiendo="baja"), "dfs"),
        "alias sin argumento": (RepoFalso(activas=tres), "alias"),
        "decretos": (RepoFalso(activas=tres), "decretos"),
        "ultimos": (RepoFalso(activas=tres), "ultimos"),
        "no entendí": (RepoFalso(activas=tres), "cualquier cosa"),
    }
    malos = []
    for nombre, (repo, texto) in caminos.items():
        html = marcado.a_html(responder(repo, texto))
        if "&lt;" in html:
            malos.append(nombre)
    assert not malos, f"salen con etiquetas a la vista: {malos}"


def test_el_boton_de_borrar_borra_y_el_de_cancelar_cierra():
    """El «Sí, borrar todo» ejecuta, y «Cancelar» contesta y cierra.

    Hasta el SI no borraba (no había rama) y la única forma era retipear el comando. El texto del botón es la
    confirmación, así que el SI que llega de él es la decisión, no una inferencia."""
    repo = RepoFalso(activas=[sus(1, "cautelar")], confirmacion="borrar")
    assert responder(repo, "si", explicito=True) == textos.BOT_BORRADO
    assert ("borrar", 1) in repo.hecho

    otro = RepoFalso(activas=[sus(1, "cautelar")], confirmacion="borrar")
    assert responder(otro, "no", explicito=True) == textos.BOT_BORRAR_CANCELADO
    assert ("borrar", 1) not in otro.hecho
    assert not otro.estado(None, 1)["confirmacion"], "cancelar cierra la pregunta"


def test_el_reconocimiento_no_repite_el_bloque_entero(monkeypatch):
    """Ante cualquier texto, la pregunta del reconocimiento
    repetía el bloque con el enlace al Poder Judicial (cuatro líneas y 233
    caracteres) igual que hacía `/borrar_todo`.

    El enlace va la primera vez, que es cuando la persona todavía duda; después
    alcanza con señalar los botones, que es lo que contesta la pregunta.
    """
    # EL CAMINO DE REPETIR LA PREGUNTA, con la política de antes: se suelta en el primer intento, y esto sigue
    # cubriendo el código.
    monkeypatch.setattr(politicas, "INTENTOS_PREGUNTA", 2)
    repo = RepoFalso(activas=[], iue_pendiente="999-99999/2099",
                     eligiendo=sesion.RECONOCE)
    r = responder(repo, "dfs")
    assert r == textos.BOT_RECONOCES_TOCA_UN_BOTON
    assert "poderjudicial" not in r.lower(), "el enlace ya se ofreció"
    assert len(r.splitlines()) == 1


def test_con_nombre_esperando_la_palabra_cualquier_texto_ES_la_palabra():
    """Con `/alias` esperando la palabra, un texto suelto es la respuesta (el contexto de una pregunta abierta es un dato)."""
    repo = RepoFalso(activas=[sus(1, "cautelar")], eligiendo=comandos.ALIAS,
                     eligiendo_id=1)
    assert responder(repo, "divorcio") != textos.BOT_NO_ENTENDI
    assert ("alias", 1, "divorcio") in repo.hecho


def test_la_lista_de_borrar_va_con_vinetas_y_el_plural_los_junta():
    """Con varios expedientes la primera viñeta va en plural y los lista en una línea; los enlaces van debajo y sin viñeta."""
    tres = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio"),
                              sus(3, "laboral")])
    r = marcado.sin_marcas(responder(tres, "borrar todo"))
    assert "- Los expedientes cautelar, divorcio y laboral" in r
    assert "- Tu correo y tu contacto de Telegram" in r
    assert f"\n\n{textos.BOT_BORRAR_ITEM_ENLACES}" in r, "sin viñeta y separado"

    uno = RepoFalso(activas=[sus(1, "cautelar")])
    assert "- El expediente cautelar" in marcado.sin_marcas(responder(uno, "borrar todo"))


@pytest.mark.parametrize("alias, linea", [
    ([textos.ALIAS_AUTOMATICO.format(n=1)], "- Expediente 1"),
    # Un alias en minúscula, como el de la fila.
    (["expediente 1"], "- Expediente 1"),
    (["cautelar"], "- El expediente cautelar"),
    (["expediente de mamá"], "- Expediente de mamá"),
    # Otra palabra que empieza igual no es la palabra repetida.
    (["expedienteo"], "- El expediente expedienteo"),
    (["Expediente 1", "Expediente 2"], "- Expediente 1 y Expediente 2"),
    (["Expediente 1", "cautelar", "divorcio"], "- Expediente 1, el expediente cautelar y el expediente divorcio"),
    (["cautelar", "Expediente 2"], "- El expediente cautelar y Expediente 2"),
])
def test_la_lista_de_borrar_no_repite_la_palabra_expediente(alias, linea):
    """El alias automático ya dice «Expediente», y salía «El expediente expediente 1»."""
    repo = RepoFalso(activas=[sus(i, a) for i, a in enumerate(alias, 1)])
    r = responder(repo, "borrar todo")
    visible = marcado.sin_marcas(r)
    assert linea in visible.splitlines()
    assert not re.search(r"expedientes? expedientes?\b", visible, re.IGNORECASE)
    assert "&lt;b&gt;" not in marcado.a_html(r)


def test_la_lista_de_borrar_no_pierde_las_marcas_al_juntar_los_alias():
    """Juntar «a, b y c» con `+` vuelve el `Marcado` texto común y el canal lo escapa: la persona leería
    `<b>cautelar</b>`. Es el bug de B175, y volvió acá mismo armando esta lista."""
    tres = RepoFalso(activas=[sus(1, "cautelar"), sus(2, "divorcio"),
                              sus(3, "laboral")])
    html = marcado.a_html(responder(tres, "borrar todo"))
    assert "<b>cautelar</b>, <b>divorcio</b> y <b>laboral</b>" in html
    assert "&lt;b&gt;" not in html


# --- EL TEXTO DEFINITIVO DE /ultimos -----------------------

def test_ultimos_va_en_el_orden_del_texto_aprobado(monkeypatch):
    """Cabecera, «Consultado» pegado arriba de «Está en», y **una sola lista
    cronológica**. Con datos inventados enteros (R5).

    **LA FORMA CAMBIÓ**: se fueron el subtítulo con el rango y el bloque «Días del expediente en cada oficina» (que
    queda en la web), y los movimientos, las resoluciones y los edictos pasaron a una lista por fecha."""
    monkeypatch.setattr(sesion.sedes, "datos_de", lambda conn, sede: None)
    repo = RepoFalso(activas=[sus(1, "cautelar")],
                     movs=[{"fecha": date(2026, 9, 3), "tipo": "Decreto", "decreto": "5/2026"},
                           {"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro", "decreto": None}])
    repo._visto_at = datetime.now(politicas.TZ)
    visible = marcado.sin_marcas(responder(repo, "ultimos"))
    orden = ["cautelar, Juzgado Letrado de Ejemplo de 2º Turno",
             "Consultado hoy a las ", "Está en Mesa de giro desde el 08/09/2026.",
             "Últimos movimientos del expediente:", "08/09: Mesa de giro",
             "03/09: Resolución"]
    posiciones = [visible.index(t) for t in orden]
    assert posiciones == sorted(posiciones), visible
    # **LA FORMA**: sin viñeta y sin «Pasó por…».
    assert not [l for l in visible.splitlines() if l.startswith("- ")], visible
    assert "Pasó" not in visible and "Lo último" not in visible
    renglones = visible.splitlines()
    i = next(k for k, l in enumerate(renglones) if l.startswith("Consultado hoy a las "))
    assert renglones[i + 1].startswith("Está en "), "pegado arriba, sin renglón en blanco"


# --- LA FORMA DE /ultimos QUE PIDIÓ EL RESPONSABLE ---------

def _movs_del_pedido():
    """Datos INVENTADOS enteros (R5) con la forma del pedido: un día con dos oficinas, uno con tres, uno de resolución
    y los de una sola."""
    S = "Jdo.Ldo. Ejemplo 2ºT"

    def m(f, tipo, decreto=None, pos=0):
        return {"fecha": f, "tipo": tipo, "decreto": decreto, "sede": S,
                "posicion": pos}
    return [m(date(2026, 9, 23), "Casillero De Audiencias", pos=0),
            m(date(2026, 9, 23), "Mesa De Giro", pos=1),
            m(date(2026, 9, 17), "Oficios"),
            m(date(2026, 9, 14), "Casillero Término"),
            m(date(2026, 9, 11), "Mesa De Giro", pos=0),
            m(date(2026, 9, 11), "Oficina Actuaria", pos=1),
            m(date(2026, 9, 11), "Notificaciones", pos=2),
            m(date(2026, 9, 10), "Decreto", "5/2026"),
            m(date(2026, 9, 8), "Despacho Del Juez", pos=0),
            m(date(2026, 9, 8), "Mesa De Giro", pos=1),
            m(date(2026, 9, 1), "Casillero De Audiencias")]


_B = "https://expe.com.uy"


def _enlace_vista_de_prueba(llamadas=None):
    """Como el del adaptador: `(suscripcion, sección)` y la MISMA credencial."""
    def armar(sid, cola=None):
        if llamadas is not None:
            llamadas.append((sid, cola))
        return f"{_B}/v/tok" + (f"/{cola}" if cola else "")
    return armar


def test_ultimos_tiene_la_forma_que_pidio_el_responsable(monkeypatch):
    """La forma de `/ultimos`, con el texto esperado escrito acá: sin viñetas, sin flechas ni «ver» a secas (el lector de pantalla
    los repite). No cubre la hora ni el juzgado.
    """
    monkeypatch.setattr(sesion.sedes, "datos_de", lambda conn, sede: None)
    repo = RepoFalso(activas=[sus(1, "Divorcio")], movs=_movs_del_pedido())
    repo._visto_at = datetime.now(politicas.TZ)
    repo.edictos = [{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                     "publicaciones": 10, "token": "tok", "huella": "abc"}]
    html = marcado.a_html(responder(
        repo, "ultimos", explicito=True,
        enlace_vista=_enlace_vista_de_prueba(),
        enlace_edicto=lambda tok, ancla=None: f"{_B}/e/{tok}"))
    lista = html.split("<u>Últimos movimientos del expediente:</u>\n")[1] \
        .split("\n\n")[0].splitlines()
    assert lista == [
        f'30/09: Edicto, <a href="{_B}/e/tok">ver el edicto</a>',
        "23/09: de Casillero de audiencias a Mesa de giro",
        "17/09: Oficios",
        "14/09: Casillero término",
        "11/09: de Mesa de giro a Oficina actuaria y por último a Notificaciones",
        f'10/09: Resolución, <a href="{_B}/v/tok/decreto/5/2026">ver la resolución</a>',
        "08/09: de Despacho del juez a Mesa de giro",
        "01/09: Casillero de audiencias"], lista
    # EL CIERRE: un solo enlace que dice a dónde va, no «aquí».
    assert html.endswith(
        f'\n\n<a href="{_B}/v/tok">Ver el expediente completo, con más detalle</a>'), html[-200:]
    for vieja in ("Pasó", "en ese orden", "la oficina", "Lo último", "→", "aquí", ">ver<"):
        assert vieja not in html, vieja


def test_ultimos_lleva_cada_resolucion_a_su_pagina_y_un_dia_con_varias_a_la_lista(
        monkeypatch):
    """Una resolución abre su página y un día con varias, la lista. Una sola credencial: el armador recibe `(suscripción,
    sección)`.
    """
    monkeypatch.setattr(sesion.sedes, "datos_de", lambda conn, sede: None)
    movs = [{"fecha": date(2026, 9, 9), "tipo": "Decreto", "decreto": "6/2026"},
            {"fecha": date(2026, 9, 9), "tipo": "Decreto", "decreto": "7/2026"},
            {"fecha": date(2026, 9, 8), "tipo": "Decreto", "decreto": "12 bis/2026"}]
    repo = RepoFalso(activas=[sus(1, "cautelar")], movs=movs)
    repo._visto_at = datetime.now(politicas.TZ)
    llamadas = []
    html = marcado.a_html(responder(
        repo, "ultimos", explicito=True,
        enlace_vista=_enlace_vista_de_prueba(llamadas)))
    assert (f'09/09: Resoluciones, <a href="{_B}/v/tok/decretos">ver la resolución</a>'
            in html), html
    assert (f'08/09: Resolución, <a href="{_B}/v/tok/decreto/12%20bis/2026">ver la resolución</a>'
            in html), html
    assert sorted(llamadas, key=str) == sorted(
        [(1, ""), (1, "decretos"), (1, "decreto/12%20bis/2026")], key=str), llamadas


def test_ultimos_sin_armador_de_enlaces_no_inventa_ninguno(monkeypatch):
    """Sin canal que arme el enlace, el renglón sale igual y sin «→ ver» ni
    cierre: no se promete lo que no existe (14.5)."""
    monkeypatch.setattr(sesion.sedes, "datos_de", lambda conn, sede: None)
    repo = RepoFalso(activas=[sus(1, "cautelar")], movs=[
        {"fecha": date(2026, 9, 9), "tipo": "Decreto", "decreto": "6/2026"}])
    repo._visto_at = datetime.now(politicas.TZ)
    visible = marcado.sin_marcas(responder(repo, "ultimos", explicito=True))
    assert "09/09: Resolución" in visible
    assert "→" not in visible and "aquí" not in visible and "ver" not in visible.split(
        "Últimos movimientos del expediente:")[1]


def test_ultimos_nombra_el_juzgado_con_el_nombre_de_la_tabla(monkeypatch):
    """El nombre completo, si la tabla de sedes lo tiene; si no, el del Poder
    Judicial, escrito entero."""
    monkeypatch.setattr(sesion.sedes, "datos_de",
                        lambda conn, sede: {"nombre": "Jdo.Paz Dptal. Cap. 97 T"})
    assert (sesion.nombre_del_juzgado(None, "Juzgado Paz Dptal.Cap. 97o To")
            == "Juzgado de Paz Departamental de la Capital de 97º Turno")
    monkeypatch.setattr(sesion.sedes, "datos_de", lambda conn, sede: None)
    assert (sesion.nombre_del_juzgado(None, "Jdo.Ldo. Ejemplo 2ºT")
            == "Juzgado Letrado de Ejemplo de 2º Turno")


def _con_edicto(activas, movs):
    """Un repositorio con un día de edicto, para el barrido de URL."""
    repo = RepoFalso(activas=activas, movs=movs)
    repo.edictos = [{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                     "publicaciones": 10, "token": "tok", "huella": "abc"}]
    return repo


def _caminos_del_bot():
    """Los caminos del bot con enlaces, una sola lista para los dos barridos. Cada valor es `(repo, texto)` o `(repo, texto,
    extra)`.
    """
    import marcado  # noqa: F401 (los dos barridos lo usan al volver)
    B = "https://expe.com.uy"
    uno = [sus(1, "cautelar")]
    tres = uno + [sus(2, "divorcio")]
    movs = [{"fecha": date(2026, 9, 8), "tipo": "Decreto", "decreto": "5/2026",
             "sede": "Jdo.Ldo. Ejemplo 2ºT", "posicion": 0},
            {"fecha": date(2026, 9, 3), "tipo": "Mesa De Giro", "decreto": None,
             "sede": "Jdo.Ldo. Ejemplo 2ºT", "posicion": 0}]
    enlaces = dict(
        enlace_vista=lambda sid, cola=None: f"{B}/v/tok",
        enlace_edicto=lambda tok, ancla=None: f"{B}/e/{tok}",
        enlace_pj=lambda iue: textos.PJ_BUSCADOR,
        enlace_preguntas=f"{B}/faqs")
    caminos = {
        "bienvenida": (RepoFalso(activas=[]), "/start"),
        "preguntas": (RepoFalso(activas=tres), "preguntas"),
        "expedientes": (RepoFalso(activas=tres), "expedientes"),
        "ayuda": (RepoFalso(activas=tres), "ayuda"),
        "ultimos con datos": (RepoFalso(activas=uno, movs=movs), "ultimos"),
        "juzgado": (RepoFalso(activas=uno, movs=movs), "juzgado"),
        "ultimos con edicto": (_con_edicto(uno, movs), "ultimos"),
        "no entendí": (RepoFalso(activas=tres), "cualquier cosa"),
        "iue mal formada": (RepoFalso(activas=[]), "/alta 123"),
        "consulta": (RepoFalso(activas=tres), "consulta"),
        "borrar todo": (RepoFalso(activas=tres), "borrar todo"),
        "no reconoce": (RepoFalso(activas=[], iue_pendiente="999-99999/2099",
                                  eligiendo=sesion.RECONOCE), "no"),
        # LOS DOS CAMINOS DEL PASO 1 QUE LLEVAN EL ENLACE AL PODER JUDICIAL.
        # El tercer camino con ese enlace es «no reconoce», arriba.
        "iue encontrada": (RepoFalso(activas=[]), "999-99999/2099",
                           {"explicito": False}),
        "iue no encontrada": (RepoFalso(activas=[]), "999-99999/2099",
                              {"explicito": False, "consultar": ws(
                                  "NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")}),
    }
    return caminos, enlaces


def test_ningun_mensaje_del_bot_lleva_una_url_A_LA_VISTA():
    """Ningún mensaje del bot muestra una URL cruda: ocupa un renglón, no dice a dónde va y parece un enlace que no hay que abrir.
    Se arma el mensaje y se mira el HTML, porque las URL se interpolan al correr. Cada camino nuevo con enlace va acá.
    """
    import re
    import marcado

    URL = re.compile(r"https?://[^\s<>)\]\"]+")
    caminos, enlaces = _caminos_del_bot()
    malos = []
    for nombre, (repo, texto, *resto) in caminos.items():
        extra = resto[0] if resto else {}
        html = marcado.a_html(responder(
            repo, texto, **{"explicito": True, **enlaces, **extra}))
        for m in URL.finditer(html):
            # DENTRO DE UN `href="` ESTÁ BIEN: ahí la dirección es el destino,
            # no el texto que la persona lee.
            if 'href="' not in html[max(0, m.start() - 12):m.start()]:
                malos.append((nombre, m.group(0)))
    assert not malos, f"URL a la vista en el bot: {malos}"


def test_ningun_enlace_del_bot_lleva_flecha():
    """Ningún enlace del bot lleva flecha, incluido el del Poder Judicial. Quedan fuera el separador de oficinas y el `›` de la
    lista, que no son enlaces. Exige haber leído enlaces.
    """
    import re
    import marcado

    ENLACE = re.compile(r"<a\b[^>]*>(.*?)</a>", re.S)
    FLECHAS = "\u2197\u2198\u2196\u2199\u2192\u2190\u2191\u2193\u279c\u2794\u203a\u00bb\u25b8\u25be\u25b6"
    caminos, enlaces = _caminos_del_bot()
    leidos, malos = [], []
    for nombre, (repo, texto, *resto) in caminos.items():
        extra = resto[0] if resto else {}
        html = marcado.a_html(responder(
            repo, texto, **{"explicito": True, **enlaces, **extra}))
        for m in ENLACE.finditer(html):
            leidos.append((nombre, m.group(1)))
            if any(c in m.group(1) for c in FLECHAS):
                malos.append((nombre, m.group(1)))
    assert not malos, f"enlaces del bot con flecha: {malos}"
    assert len(leidos) >= 4, f"se leyeron pocos enlaces: {leidos}"
    assert any(t == textos.PJ_VERIFICAR for _, t in leidos), leidos


def test_B624_M19_el_alias_de_un_expediente_no_puede_repetir_el_de_otro():
    """La base tiene `unique (usuario_id, alias)`: repetirlo era una excepción donde hacía falta una pregunta, y «¿De cuál?» mostraría dos botones iguales
    que el lector de pantalla no distingue. Sin distinguir mayúsculas; poner el MISMO alias que ya tiene el expediente sigue valiendo."""
    repo = RepoFalso(activas=[sus(1, "mamá"), sus(2, "expediente 2")])
    r = responder(repo, "alias Mamá", suscripcion_id=2)
    assert r == textos.EDICTOS_ALIAS_REPETIDO
    assert not any(h[0] == "alias" for h in repo.hecho)
    repo = RepoFalso(activas=[sus(1, "mamá"), sus(2, "expediente 2")])
    assert "aparecerá como «papá»" in responder(repo, "alias papá", suscripcion_id=2)
    assert ("alias", 2, "papá") in repo.hecho
    repo = RepoFalso(activas=[sus(1, "mamá")])
    assert "aparecerá como" in responder(repo, "alias mamá", suscripcion_id=1), "el mismo alias que ya tiene no es repetir otro"


def test_B624_M11_caratula_y_edicto_se_explican_donde_aparecen_primero():
    assert textos.ENCONTRADO_CARATULA.startswith("Nombre del juicio (la carátula):")
    assert textos.EDICTOS_CUAL.startswith(textos.EDICTO_QUE_ES) and "notificado" not in textos.EDICTOS_CUAL
