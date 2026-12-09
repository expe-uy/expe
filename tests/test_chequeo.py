"""
Orquestación del worker, con repositorio y WS falsos.

Lo que se prueba acá no es SQL: es que el worker no le pase al repositorio
nada que R1 y R2 prohíben persistir, y que el filtrado por nivel llegue
efectivamente hasta la cola de envío.
"""

from worker import reglas
from datetime import date, datetime

import dobles
import metricas
import politicas
import pytest

from worker import chequeo
from worker.reglas import CLAVE, MAS, MENOS

# Carátula y texto de decreto tomados del ejemplo del manual (págs. 4 y 5).
# Son los dos datos que nunca pueden terminar en la base.
CARATULA = "PEREZ, JUAN C/ RODRIGUEZ INTIMACION"
TEXTO_DECRETO = "Montevideo, 4 de Febrero de 2010. Como pide, cumplase.-"

HOY = date(2026, 9, 8)


def respuesta(movimientos, estado=reglas.ESTADO_OK):
    """Respuesta del WS con la forma que devuelve `parsear_iue`."""
    return {
        "estado": estado,
        "origen": "Recepcion y Distrib.de Asuntos MONTEVIDEO",
        "expediente": "999 - 99999 / 2099 (EXPEDIENTE PRINCIPAL)",
        "caratula": CARATULA,
        "abogado_actor": "",
        "abogado_demandante": "",
        "iue_consultada": "999-99999/2099",
        "movimientos": movimientos,
    }


def mov(fecha, tipo, decreto="", sede="Jdo.Ldo. Ejemplo 2ºT", **extra):
    m = {"fecha": fecha, "tipo": tipo, "decreto": decreto,
         "vencimiento": "", "sede": sede}
    m.update(extra)
    return m


class RepoFalso:
    """Repositorio de mentira que anota TODO lo que le pasan.

    `recibido` es la lista de argumentos de cada llamada, y es sobre eso que
    se verifica que la carátula y el texto del decreto no salieron del worker.
    """

    MOTIVO_MOVIMIENTO = "movimiento"
    MOTIVO_DESAPARICION = "desaparicion"
    MOTIVO_RESERVA = "reserva"
    MOTIVO_INACTIVIDAD = "inactividad"

    def __init__(self, destinos=(), contadores=None):
        self.destinos = list(destinos)
        self.contadores = dict(contadores or {})
        self.recibido = []
        self.guardados = []
        self.encolados = []
        self.fallos = []
        self.actualizados = []
        self.desconocidos = []
        self.estado_avisado = []

    def _anotar(self, nombre, args, kwargs):
        self.recibido.append((nombre, args, kwargs))

    def guardar_movimientos(self, conn, expediente_id, filas, historico=False):
        self._anotar("guardar_movimientos", (expediente_id, filas), {})
        self.historico = historico
        self.guardados.extend(filas)
        # Devuelve como nuevas todas las filas: el dedup real lo hace el
        # unique (expediente_id, hash), que acá no existe.
        return [{"id": i, "fecha": f[0], "tipo": f[1]}
                for i, f in enumerate(filas)]

    def actualizar_expediente(self, conn, expediente_id, estado, sede,
                              ultimo_mov_at, iue_original=None, visible=True,
                              totales=None, origen=None, historial_cargado=False):
        self.historial_cargado = historial_cargado
        self._anotar("actualizar_expediente",
                     (expediente_id, estado, sede, ultimo_mov_at, iue_original),
                     {"visible": visible, "totales": totales, "origen": origen})
        self.totales = totales
        self.origen = origen
        self.actualizados.append(estado)
        self.visible = visible

    def marcar_estado_avisado(self, conn, expediente_id):
        self._anotar("marcar_estado_avisado", (expediente_id,), {})
        self.estado_avisado.append(expediente_id)

    def registrar_fallo(self, conn, expediente_id):
        self._anotar("registrar_fallo", (expediente_id,), {})
        self.fallos.append(expediente_id)

    def registrar_tipo_desconocido(self, conn, tipo):
        self._anotar("registrar_tipo_desconocido", (tipo,), {})
        self.desconocidos.append(tipo)
        return self.contadores.get(tipo, (1, 1))

    def destinos_a_avisar(self, conn, expediente_id):
        self._anotar("destinos_a_avisar", (expediente_id,), {})
        return self.destinos

    def encolar_envio(self, conn, suscripcion_id, destino_id, fecha_lote,
                      motivo=MOTIVO_MOVIMIENTO):
        self._anotar("encolar_envio",
                     (suscripcion_id, destino_id, fecha_lote, motivo), {})
        self.encolados.append((suscripcion_id, destino_id, fecha_lote, motivo))
        return True


@pytest.fixture
def entorno(monkeypatch):
    """Devuelve (conn, repo, poner_respuesta)."""
    conn = dobles.ConexionFalsa()
    repo = RepoFalso()
    monkeypatch.setattr(chequeo, "repo", repo)

    def poner_respuesta(valor):
        def falso_consultar(session, url, iue, timeout=None):
            if isinstance(valor, Exception):
                raise valor
            return valor
        monkeypatch.setattr(chequeo.pj, "consultar_iue", falso_consultar)

    return conn, repo, poner_respuesta


# `historial_cargado_at` con valor: es un expediente que YA se chequeó antes,
# que es el caso normal. La primera corrida se prueba aparte.
EXP = {"id": 7, "iue": "999-99999/2099", "iue_original": "999-99999/2099",
       "estado": reglas.ESTADO_OK, "fallos": 0, "estado_avisado_at": None,
       "ultimo_chequeo_at": datetime(2026, 9, 7, 8, 0),
       "historial_cargado_at": datetime(2026, 9, 7, 8, 0)}


def _args(repo, nombre):
    """Argumentos de la única llamada a `nombre`."""
    llamadas = [args for n, args, _ in repo.recibido if n == nombre]
    assert len(llamadas) == 1, f"{nombre}: {len(llamadas)} llamadas"
    return llamadas[0]


# --- R1 y R2: el candado -----------------------------------------------------

def test_la_caratula_no_llega_al_repositorio(entorno):
    """R1. El WS la devuelve en cada respuesta; el worker la descarta."""
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Decreto", decreto="5/2026")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.recibido, "el worker no llamó al repositorio"
    assert CARATULA not in repr(repo.recibido)
    assert "PEREZ" not in repr(repo.recibido)


def test_el_texto_del_decreto_no_llega_al_repositorio(entorno):
    """R2. Se persiste el número de decreto, nunca el texto."""
    conn, repo, poner = entorno
    poner(respuesta([
        mov("03/09/2026", "Decreto", decreto="5/2026", texto_decreto=TEXTO_DECRETO),
    ]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert TEXTO_DECRETO not in repr(repo.recibido)
    assert "cumplase" not in repr(repo.recibido)
    # pero el número sí se guarda
    assert repo.guardados[0][2] == "5/2026"


# --- filtrado por nivel hasta la cola ---------------------------------------

def _con_destino(repo, nivel):
    repo.destinos = [{"suscripcion_id": 1, "nivel": nivel, "destino_id": 10}]


def test_menos_no_encola_por_tramite_interno(entorno):
    conn, repo, poner = entorno
    _con_destino(repo, MENOS)
    poner(respuesta([mov("03/09/2026", "Mesa De Giro")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.encolados == []


def test_menos_si_encola_por_decreto(entorno):
    conn, repo, poner = entorno
    _con_destino(repo, MENOS)
    poner(respuesta([mov("03/09/2026", "Decreto", decreto="5/2026")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.encolados == [(1, 10, HOY, "movimiento")]


def test_el_worker_solo_encola_motivo_movimiento(entorno):
    """Los otros dos motivos (`desaparicion`, `inactividad`) los produce el
    sender. El worker no tiene por qué emitirlos y no debe."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([mov("03/09/2026", "Decreto", decreto="5/2026")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert [e[3] for e in repo.encolados] == ["movimiento"]


def test_un_solo_envio_aunque_haya_siete_movimientos_el_mismo_dia(entorno):
    """Sección 5: hubo días con 7 movimientos, y sin agrupar son 7 mensajes
    en un minuto.

    Esto cubre la mitad que le toca al código: `encolar` itera destinos, no
    movimientos, así que emite una orden por suscripción sin importar cuántos
    movimientos entraron. La otra mitad es el unique
    (suscripcion_id, destino_id, fecha_lote), que necesita Postgres y no se
    ejercita acá.
    """
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([mov("03/09/2026", "Mesa De Giro") for _ in range(7)]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert len(repo.encolados) == 1


def test_sin_movimientos_nuevos_no_encola(entorno):
    """Idempotencia: la segunda corrida del día no encola nada."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    repo.guardar_movimientos = lambda conn, exp_id, filas, historico=False: []
    poner(respuesta([mov("03/09/2026", "Decreto", decreto="5/2026")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.encolados == []


# --- estados que no son DATOS DEL EXPEDIENTE --------------------------------

@pytest.mark.parametrize("estado", [reglas.ESTADO_RESERVA, reglas.ESTADO_NO_ESTA])
def test_estado_sin_datos_registra_y_no_guarda_movimientos(entorno, estado):
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=estado))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado["sin_datos"] == 1
    assert repo.actualizados == [estado]
    assert repo.guardados == []


# --- el aviso de desaparición ----------------------------------------------
#
# Sección 8: se avisa UNA vez y no se da de baja. Existía el texto, existía el
# motivo en el check de `envios` y existía la constante, y nadie insertaba
# nunca esa fila: la funcionalidad no existía y los tests parametrizados por
# motivo la hacían parecer cubierta (sección 14).

def test_el_expediente_que_desaparece_encola_el_aviso(entorno):
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado["dejo_de_verse"] == 1
    assert repo.encolados == [(1, 10, HOY, repo.MOTIVO_DESAPARICION)]


def test_el_expediente_que_desaparece_no_se_da_de_baja(entorno):
    """Lo más probable es que haya migrado a un sistema que no consultamos.
    Darlo de baja convertiría una limitación nuestra en una pérdida suya."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))

    chequeo.procesar(conn, None, EXP, HOY)

    assert not any(n.startswith("baja") or "desactivar" in n
                   for n, _, _ in repo.recibido)


def test_la_desaparicion_avisa_una_sola_vez(entorno):
    """Sin el candado saldría en cada corrida: dos veces por día hábil."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))
    ya_avisado = dict(EXP, estado_avisado_at=datetime(2026, 9, 8, 8, 0))

    resultado = chequeo.procesar(conn, None, ya_avisado, HOY)

    assert resultado["dejo_de_verse"] == 0
    assert repo.encolados == []


def test_avisar_marca_el_candado_en_la_misma_transaccion(entorno):
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.estado_avisado == [7]


def test_sin_destinos_entregables_igual_marca_el_candado(entorno):
    """Si no hay a quién avisarle hoy tampoco lo va a haber mañana: sin la
    marca, el worker mira la misma lista vacía dos veces por día para
    siempre."""
    conn, repo, poner = entorno
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.encolados == []
    assert repo.estado_avisado == [7]


def test_la_reserva_avisa_con_su_propio_motivo(entorno):
    """El expediente está y dejó de ser público, que no es lo mismo que haber
    dejado de aparecer. Mismo mecanismo, texto distinto: usar el de
    desaparición sería afirmar algo falso."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=reglas.ESTADO_RESERVA))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado["dejo_de_verse"] == 1
    assert repo.encolados == [(1, 10, HOY, repo.MOTIVO_RESERVA)]
    assert repo.estado_avisado == [7]


def test_la_reserva_tambien_avisa_una_sola_vez(entorno):
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=reglas.ESTADO_RESERVA))
    ya_avisado = dict(EXP, estado_avisado_at=datetime(2026, 9, 8, 8, 0))

    assert chequeo.procesar(conn, None, ya_avisado, HOY)["dejo_de_verse"] == 0
    assert repo.encolados == []


def test_los_dos_estados_no_comparten_texto(entorno):
    """La garantía que separa los dos motivos: cada estado tiene el suyo."""
    assert (chequeo.MOTIVO_POR_ESTADO[reglas.ESTADO_NO_ESTA]
            != chequeo.MOTIVO_POR_ESTADO[reglas.ESTADO_RESERVA])
    assert set(chequeo.MOTIVO_POR_ESTADO) == {reglas.ESTADO_NO_ESTA,
                                              reglas.ESTADO_RESERVA}


def test_un_estado_no_visible_no_limpia_el_candado(entorno):
    """El candado se limpia cuando el expediente vuelve a ser visible, no
    cuando cambia de un estado ilegible a otro."""
    conn, repo, poner = entorno
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.visible is False


def test_cuando_vuelve_a_aparecer_se_limpia_el_candado(entorno):
    """"Avisar una vez" es una vez por episodio. Si vuelve y se va de nuevo
    dentro de un año, eso es una desaparición nueva y se avisa."""
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Decreto", "123/2026")]))

    chequeo.procesar(conn, None, dict(EXP, estado=reglas.ESTADO_NO_ESTA), HOY)

    assert repo.visible is True


def test_error_de_consulta_cuenta_fallo_y_no_toca_nada_mas(entorno):
    conn, repo, poner = entorno
    poner(TimeoutError("el PJ no contestó"))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado == {"fallos": 1}
    assert repo.fallos == [7]
    assert repo.guardados == []
    assert repo.encolados == []


# --- tipos desconocidos ------------------------------------------------------

def test_tipo_desconocido_se_registra_y_avisa_en_menos(entorno):
    conn, repo, poner = entorno
    _con_destino(repo, MENOS)
    poner(respuesta([mov("03/09/2026", "Zaraza Nunca Vista")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.desconocidos == ["Zaraza Nunca Vista"]
    assert repo.encolados == [(1, 10, HOY, "movimiento")]


def test_tipo_conocido_no_se_registra_como_desconocido(entorno):
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Mesa De Giro")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.desconocidos == []


def test_solo_cuenta_los_movimientos_nuevos(entorno):
    """El WS devuelve el expediente entero en cada consulta.

    Si el conteo se hiciera sobre la respuesta y no sobre lo que se insertó,
    `veces` subiría en cada corrida por movimientos viejos y la alerta se
    dispararía por el paso del tiempo en vez de por vocabulario nuevo.
    """
    conn, repo, poner = entorno
    repo.guardar_movimientos = lambda conn, exp_id, filas, historico=False: []   # nada nuevo
    poner(respuesta([mov("03/09/2026", "Zaraza Nunca Vista")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.desconocidos == []


def test_alerta_al_pasar_el_umbral(entorno, caplog):
    """Sección 5: más de 5 apariciones o más de 3 expedientes distintos."""
    conn, repo, poner = entorno
    repo.contadores = {"Zaraza": (6, 1)}
    poner(respuesta([mov("03/09/2026", "Zaraza")]))

    with caplog.at_level("WARNING"):
        chequeo.procesar(conn, None, EXP, HOY)

    assert "Clasificar y agregar al diccionario" in caplog.text


def test_bajo_el_umbral_no_alerta(entorno, caplog):
    conn, repo, poner = entorno
    repo.contadores = {"Zaraza": (2, 1)}
    poner(respuesta([mov("03/09/2026", "Zaraza")]))

    with caplog.at_level("WARNING"):
        chequeo.procesar(conn, None, EXP, HOY)

    assert "Clasificar" not in caplog.text


# --- datos que sí se guardan -------------------------------------------------

def test_guarda_sede_del_movimiento_mas_reciente_y_fecha_maxima(entorno):
    conn, repo, poner = entorno
    poner(respuesta([
        mov("01/02/2025", "Mesa De Giro", sede="Jdo.Ldo. Ejemplo 1ºT"),
        mov("03/09/2026", "Decreto", decreto="5/2026", sede="Jdo.Ldo. Ejemplo 2ºT"),
    ]))

    chequeo.procesar(conn, None, EXP, HOY)

    _, estado, sede, ultimo_mov, iue_original = _args(repo, "actualizar_expediente")
    assert estado == reglas.ESTADO_OK
    assert sede == "Jdo.Ldo. Ejemplo 2ºT"
    assert ultimo_mov == date(2026, 9, 3)
    assert iue_original == "999-99999/2099"


def test_movimiento_con_fecha_ilegible_no_tumba_la_corrida(entorno):
    conn, repo, poner = entorno
    poner(respuesta([
        mov("no es una fecha", "Decreto", decreto="9/2026"),
        mov("03/09/2026", "Mesa De Giro"),
    ]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert len(repo.guardados) == 1
    assert repo.guardados[0][1] == "Mesa De Giro"


# --- la primera corrida no avisa --------------------------------------------

# LA PRIMERA CORRIDA SE DECIDE POR SU CAMPO (14/09/2026), no por
# `ultimo_chequeo_at`: el alta ahora sella la consulta.
PRIMERA = dict(EXP, historial_cargado_at=None)


def test_la_primera_corrida_la_decide_su_campo_y_no_la_consulta(entorno):
    """Con la consulta sellada por el alta y el historial sin cargar, sigue
    siendo primera corrida. Y con el historial cargado y la consulta nula (un
    alta que consultó y nada más), NO lo es."""
    conn, repo, poner = entorno
    poner(respuesta([mov("01/02/2026", "Mesa De Giro")]))
    chequeo.procesar(conn, None, dict(PRIMERA, ultimo_chequeo_at=datetime(2026, 9, 7)), HOY)
    assert repo.historico is True
    chequeo.procesar(conn, None, dict(EXP, ultimo_chequeo_at=None), HOY)
    assert repo.historico is False


def test_la_consulta_que_trae_el_expediente_marca_el_historial(entorno):
    conn, repo, poner = entorno
    poner(respuesta([mov("01/02/2026", "Mesa De Giro")]))
    chequeo.procesar(conn, None, PRIMERA, HOY)
    assert repo.historial_cargado is True


def test_la_primera_corrida_marca_los_movimientos_como_historicos(entorno):
    """No alcanza con no avisar hoy: el lote se define por `visto_at`, y la
    primera corrida lo sella todo con la fecha de hoy. Sin la marca, el primer
    aviso REAL del mismo día arrastra el historial entero."""
    conn, repo, poner = entorno
    poner(respuesta([mov("01/02/2026", "Mesa De Giro")]))
    chequeo.procesar(conn, None, PRIMERA, HOY)
    assert repo.historico is True


def test_la_segunda_corrida_no_los_marca(entorno):
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Decreto", decreto="5/2026")]))
    chequeo.procesar(conn, None, EXP, HOY)
    assert repo.historico is False


def test_la_primera_corrida_registra_los_movimientos(entorno):
    """El historial se escribe: hace falta para comparar de acá en adelante."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([mov("01/02/2026", "Mesa De Giro"),
                     mov("03/09/2026", "Decreto", decreto="5/2026")]))

    chequeo.procesar(conn, None, PRIMERA, HOY)

    assert len(repo.guardados) == 2


def test_la_primera_corrida_no_encola_nada(entorno):
    """Quien se da de alta hoy no necesita el historial, necesita saber qué
    pasa de ahora en adelante. Un primer mail con treinta líneas de trámite es
    la peor introducción a un producto cuya premisa es filtrar ruido."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([mov(f"0{n}/02/2026", "Decreto", decreto=f"{n}/2026")
                     for n in range(1, 8)]))

    resultado = chequeo.procesar(conn, None, PRIMERA, HOY)

    assert repo.encolados == []
    assert resultado["movimientos_nuevos"] == 7


def test_la_segunda_corrida_ya_avisa(entorno):
    """El corte es por expediente y no por suscripción: alguien que se suma a
    un expediente ya seguido tampoco recibe el historial."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([mov("03/09/2026", "Decreto", decreto="5/2026")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.encolados == [(1, 10, HOY, "movimiento")]


# --- la comparación de estados, y el fin del silencio -----------------------
#
# Antes era igualdad exacta contra el literal. Si el PJ escribiera "Datos del
# Expediente", el worker no reconocía ninguno de los tres estados, no guardaba
# movimientos, no encolaba avisos y tampoco mandaba el de desaparición: el
# sistema se apagaba entero, para todos, sin dejar rastro.

@pytest.mark.parametrize("crudo", [
    "DATOS DEL EXPEDIENTE",
    "Datos del Expediente",
    "  datos   del  expediente  ",
    "DATOS DEL EXPEDIÉNTE",
])
def test_el_estado_ok_se_reconoce_escrito_de_cualquier_forma(entorno, crudo):
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([mov("03/09/2026", "Decreto", "5/2026")], estado=crudo))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado.get("ok") == 1, f"{crudo!r} no se reconoció"
    assert repo.guardados, "no guardó los movimientos"


@pytest.mark.parametrize("crudo", ["No se encuentra el expediente en el sistema",
                                   "El Expediente Mantiene Reserva"])
def test_los_otros_dos_estados_tambien(entorno, crudo):
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado=crudo))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado["sin_datos"] == 1
    assert resultado["dejo_de_verse"] == 1, "no avisó pese a reconocer el estado"


def test_toda_consulta_sin_datos_se_cuenta(entorno):
    """La métrica que faltaba. La normalización cubre lo que previmos; el
    conteo cubre lo que no."""
    conn, repo, poner = entorno
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))

    chequeo.procesar(conn, None, EXP, HOY)

    assert (metricas.SIN_DATOS, HOY) in conn.contados


def test_un_estado_que_no_conocemos_se_cuenta_aparte_y_se_loggea(entorno, caplog):
    """Es LA señal de que el PJ cambió algo. Va aparte de la reserva y la
    desaparición, que son estados esperados."""
    conn, repo, poner = entorno
    poner(respuesta([], estado="EL EXPEDIENTE ESTA EN OTRA COSA"))

    with caplog.at_level("WARNING"):
        resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado["sin_datos"] == 1
    assert (metricas.ESTADOS_DESCONOCIDOS, HOY) in conn.contados
    assert "estado que no conozco" in caplog.text
    assert "EL EXPEDIENTE ESTA EN OTRA COSA" in caplog.text


def test_un_estado_desconocido_no_avisa_desaparicion(entorno):
    """No sabemos qué pasó, así que no se le dice a la persona que su
    expediente dejó de aparecer: sería afirmar algo que no nos consta."""
    conn, repo, poner = entorno
    _con_destino(repo, MAS)
    poner(respuesta([], estado="ALGO NUEVO"))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert resultado["dejo_de_verse"] == 0
    assert repo.encolados == []


# --- lo que la consulta ya trajo se guarda ---------------------------------

def test_el_worker_guarda_el_total_que_devolvio_el_ws(entorno):
    """No es `count(*)` de movimientos: ahí se colapsan los que comparten
    hash. Este es el número que la persona puede verificar contra la web del
    PJ."""
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Mesa De Giro"),
                     mov("03/09/2026", "Decreto", "5/2026")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.totales == 2


def test_el_worker_guarda_la_sede_de_origen(entorno):
    """Viene en la misma respuesta y es distinta de la sede actual: dice dónde
    empezó el juicio. Se descartaba."""
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Mesa De Giro")]))

    chequeo.procesar(conn, None, EXP, HOY)

    assert repo.origen == "Recepcion y Distrib.de Asuntos MONTEVIDEO"


def test_la_brecha_entre_lo_devuelto_y_lo_guardado_se_mide(entorno):
    """Dos movimientos idénticos el mismo día YA NO COLAPSAN (B138): entran los
    dos, con su ocurrencia, y lo que se cuenta es cuántas veces pasa. Hasta el
    19/09/2026 la segunda se perdía contra el unique y este test medía eso."""
    conn, repo, poner = entorno
    igual = mov("03/09/2026", "Mesa De Giro")
    poner(respuesta([igual, dict(igual), mov("04/09/2026", "Oficios")]))

    resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert repo.totales == 3
    # LA REGLA CAMBIÓ DOS VECES. El 14/09/2026: se devuelve, y la corrida
    # guarda el máximo del día en vez de sumarlo en cada consulta. Y el
    # 19/09/2026 (B138): **las dos pasadas por la misma oficina se guardan**,
    # así que ya no se pierde ninguna y lo que se cuenta es cuántas veces pasa.
    assert resultado["repetidos"] == 1 and resultado["sin_fecha"] == 0
    # Y LAS DOS ENTRAN: antes eran dos filas con el mismo hash y quedaba una.
    guardadas = [f for f in repo.guardados if f[0].isoformat() == "2026-09-03"]
    assert len(guardadas) == 2
    assert len({f[4] for f in guardadas}) == 2, "dos hashes distintos"
    # Las filas van en el orden del web service, que lista de lo más nuevo a lo
    # más viejo; la posición y la ocurrencia cuentan al revés, desde la más
    # vieja, que es el orden en que se lee.
    assert sorted((f[5], f[6]) for f in guardadas) == [(1, 1), (2, 2)]


def test_si_llega_un_vencimiento_se_avisa(entorno, caplog):
    """Vino vacío en los 130 medidos, y de eso sale que "el sistema no dice de
    quién es un plazo". Si empieza a llegar, cambia el producto, y hoy el
    campo se leía, se descartaba y nadie lo miraba."""
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Casillero Término",
                         vencimiento="10/09/2026")]))

    with caplog.at_level("WARNING"):
        resultado = chequeo.procesar(conn, None, EXP, HOY)

    assert "vencimiento" in caplog.text
    assert resultado["con_vencimiento"] == 1


def test_sin_vencimiento_no_alerta(entorno):
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Casillero Término")]))
    assert chequeo.procesar(conn, None, EXP, HOY)["con_vencimiento"] == 0


def test_la_corrida_se_cuenta_aunque_no_haya_expedientes(monkeypatch):
    """Es lo que separa "corrió y no había nada" de "no corrió".

    Se cuenta al empezar, no al terminar: una corrida que arranca y se cae
    igual arrancó, y taparlo haría que un worker que revienta se vea como un
    worker que no estaba programado.
    """
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: [])
    chequeo.correr(conn, None, 10, 0)
    assert metricas.CORRIDAS_WORKER in dobles.contadas(conn)


def test_la_corrida_registra_cuanto_tardo_si_hubo_expedientes(monkeypatch):
    """Es lo que dice cuántos segundos cuesta cada expediente, y de ahí cuántos
    caben en una hora (sección 13, "Capacidad")."""
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(chequeo, "procesar",
                        lambda conn, session, exp, fecha: {"ok": 1})
    chequeo.correr(conn, None, 10, 0)
    assert metricas.WORKER_MS in dobles.contadas(conn)

    vacia = dobles.ConexionFalsa()
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: [])
    chequeo.correr(vacia, None, 10, 0)
    assert metricas.WORKER_MS not in dobles.contadas(vacia)


def test_si_el_tope_no_alcanza_se_procesan_los_que_entran_y_se_cuenta(monkeypatch):
    """UN TOPE QUE CORTA SIN QUE NADIE LO VEA ES LA SECCIÓN 14.1. Los que no
    entran esperan a la corrida siguiente, y que haya pasado va al resumen."""
    conn = dobles.ConexionFalsa()
    pedidos, procesados = [], []
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: pedidos.append(limite) or
                        [{"id": i} for i in range(min(limite, 3))])
    monkeypatch.setattr(chequeo, "procesar",
                        lambda conn, session, exp, fecha: procesados.append(exp["id"]) or {})
    chequeo.correr(conn, None, 2, 0)
    assert pedidos == [3], "pide uno de más para saber si quedan afuera"
    assert procesados == [0, 1]
    assert metricas.WORKER_CORRIDAS_INCOMPLETAS in dobles.contadas(conn)

    justo = dobles.ConexionFalsa()
    chequeo.correr(justo, None, 5, 0)
    assert metricas.WORKER_CORRIDAS_INCOMPLETAS not in dobles.contadas(justo)


# --- cadencia según volumen y pedidos al PJ -----------------------------------

def test_el_worker_pide_dos_horas_sin_importar_el_volumen(monkeypatch):
    """LA REGLA CAMBIÓ el 14/09/2026: cada dos horas siempre, y bajar a una es
    una decisión, no un umbral automático (sección 13)."""
    conn = dobles.ConexionFalsa()
    pedidas = []
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: pedidas.append(horas) or [])
    chequeo.correr(conn, None, 10, 0)
    assert pedidas == [politicas.HORAS_ENTRE_CHEQUEOS] == [2]


def test_cada_pedido_al_pj_se_cuenta_con_sus_variantes(entorno):
    conn, repo, poner = entorno
    r = respuesta([mov("03/09/2026", "Casillero Término")])
    r["pedidos"] = 2
    poner(r)
    chequeo.procesar(conn, None, EXP, HOY)
    assert any(p and p[1] == metricas.PEDIDOS_PJ and p[2] == 2
               for sql, p in conn.ejecutado if "metricas_diarias" in sql)


def test_un_pedido_que_falla_tambien_se_cuenta(entorno):
    conn, repo, poner = entorno
    error = TimeoutError("el PJ no contestó")
    error.pedidos = 1
    poner(error)
    chequeo.procesar(conn, None, EXP, HOY)
    assert (metricas.PEDIDOS_PJ, HOY) in conn.contados


def test_consultar_iue_cuenta_cada_variante(monkeypatch):
    from scripts import consulta_expedientes as pj
    assert len(list(pj.variantes_iue("0024-000012/2014"))) == 2
    estados = iter(["NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA", "DATOS DEL EXPEDIENTE"])
    monkeypatch.setattr(pj, "post_soap", lambda *a, **k: None)
    monkeypatch.setattr(pj, "parsear_iue", lambda root: {"estado": next(estados)})
    monkeypatch.setattr(pj, "PAUSA", 0)
    assert pj.consultar_iue(None, "u", "0024-000012/2014")["pedidos"] == 2


# --- worker y lecturas, por separado; la brecha por corrida (14/09/2026) -----

def test_una_lectura_no_cuenta_como_chequeo_del_worker(entorno):
    """Sumadas, los segundos por expediente del resumen salían más bajos que
    los reales: el tiempo medido es solo del worker (sección 14.5)."""
    conn, repo, poner = entorno
    poner(respuesta([], estado=reglas.ESTADO_NO_ESTA))
    chequeo.procesar(conn, None, EXP, HOY, penalizar=False)
    claves = [k for k, _ in conn.contados]
    assert metricas.LECTURAS_PJ in claves
    assert metricas.EXPEDIENTES_CHEQUEADOS not in claves
    assert metricas.SIN_DATOS not in claves


def test_los_movimientos_de_fecha_ilegible_se_separan_de_los_repetidos(entorno, caplog):
    conn, repo, poner = entorno
    poner(respuesta([mov("03/09/2026", "Mesa De Giro"), mov("", "Oficios"),
                     mov("cualquier cosa", "Oficios")]))
    with caplog.at_level("WARNING"):
        r = chequeo.procesar(conn, None, EXP, HOY)
    assert r["sin_fecha"] == 2 and r["repetidos"] == 0
    assert "fecha ilegible" in caplog.text


def test_la_corrida_guarda_el_maximo_del_dia_y_no_suma_por_consulta(monkeypatch):
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(chequeo, "procesar",
                        lambda conn, session, exp, fecha: {"ok": 1, "repetidos": 2,
                                                           "sin_fecha": 1})
    chequeo.correr(conn, None, 10, 0)
    maximos = {p[1]: p[2] for sql, p in conn.ejecutado if "greatest" in sql}
    assert maximos[metricas.MOVIMIENTOS_REPETIDOS_MAX] == 4
    assert maximos[metricas.MOVIMIENTOS_SIN_FECHA_MAX] == 2
    assert metricas.CON_VENCIMIENTO_MAX not in maximos



def test_la_corrida_no_revienta_ni_loggea_los_abogados_que_devuelve_procesar(monkeypatch, caplog):
    """EL WORKER DE PRODUCCIÓN CAYÓ EN CADA CORRIDA DESDE EL 18/09/2026.

    `procesar` devuelve los abogados —una tupla de nombres— para las lecturas
    que pide una persona (B84), y `correr` sumaba todos los valores: entero más
    tupla. Los otros tests de `correr` reemplazan `procesar` por un doble que
    devuelve `{"ok": 1}`, sin abogados, así que pasaban sobre un resultado que el
    real no devuelve (14.3). ESTE usa la forma del real.

    Y LAS DOS DIRECCIONES, porque el arreglo no es solo que no reviente: si la
    suma no hubiera reventado, los nombres iban al `log.info` del final, y son
    nombres de terceros que no pueden quedar en ningún log (B84).
    """
    import logging
    monkeypatch.setattr(chequeo.repo, "expedientes_a_chequear",
                        lambda conn, limite, horas=None: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(chequeo, "procesar", lambda conn, session, exp, fecha: {
        "ok": 1, "movimientos_nuevos": 2, "encolados": 1, "colapsados": 0,
        "sin_fecha": 0, "con_vencimiento": 0,
        "abogados": ("Dra. Inventada Pérez", "Dr. Ficticio Gómez")})
    monkeypatch.setattr(chequeo.metricas, "contar", lambda *a, **k: None)
    monkeypatch.setattr(chequeo.metricas, "maximo", lambda *a, **k: None)
    with caplog.at_level(logging.DEBUG):
        total = chequeo.correr(None, None, 10, 0)
    assert total["ok"] == 2 and total["movimientos_nuevos"] == 4
    assert "abogados" not in total
    assert "Inventada" not in caplog.text and "Ficticio" not in caplog.text
