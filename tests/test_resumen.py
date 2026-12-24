"""
Resumen diario.

Dos cosas importan más que el formato: que salga todos los días aunque no haya
nada, y que no lleve nada individual. Un resumen que solo llega cuando pasó
algo hace que el silencio sea ambiguo, que es la sección 14.
"""

from datetime import date, datetime, timedelta

import circulares
import dobles
import metricas
import politicas
from resumen import job
from sender import transporte

DIA = date(2026, 9, 8)

VACIO = {"dia": DIA, "conteos": {}, "envios": [],
         "totales": {"suscripciones_activas": 0, "usuarios_activos": 0,
                     "expedientes_seguidos": 0},
         "tipos_nuevos": [], "tipos_urgentes": [],
         "archivo_edictos": {"publicaciones": 0, "bytes": 0, "mas_vieja": None}}


def datos(**cambios):
    d = dict(VACIO)
    d.update(cambios)
    return d


def correr(monkeypatch, d, dia=None):
    monkeypatch.setattr(job, "juntar", lambda conn, dia: d)
    transp = transporte.TransporteFalso()
    total = job.correr(dobles.ConexionFalsa(), transp, "avisos@ej.uy",
                       "admin@ej.uy", dia or DIA)
    return transp, total


# --- sale siempre -----------------------------------------------------------

def test_sale_aunque_no_haya_nada_que_reportar(monkeypatch):
    """Un mail que no llega tiene que significar que algo se rompió, no que
    no pasó nada."""
    transp, total = correr(monkeypatch, datos())
    assert total["enviado"] is True
    # El resumen, no "el único mail": el aviso de mantenimiento del calendario
    # sale aparte y puede acompañarlo.
    resumen = [m for m in transp.enviados if m["Subject"].startswith("expe: Resumen")]
    assert len(resumen) == 1
    assert "ninguno" in resumen[0].get_content()


def test_va_a_la_direccion_de_administracion(monkeypatch):
    transp, _ = correr(monkeypatch, datos())
    assert transp.enviados[0]["To"] == "admin@ej.uy"


def test_no_lleva_cabeceras_de_baja(monkeypatch):
    """No es un aviso a un usuario: no hay de qué darse de baja."""
    transp, _ = correr(monkeypatch, datos())
    assert transp.enviados[0]["List-Unsubscribe"] is None


# --- el asunto --------------------------------------------------------------

def test_el_asunto_trae_la_fecha_y_los_dos_numeros():
    d = datos(envios=[{"motivo": "movimiento", "estado": "enviado", "n": 41},
                      {"motivo": "movimiento", "estado": "fallido", "n": 2}])
    assert job.asunto(d) == "Resumen 08/09/2026 · 41 avisos · 2 fallidos"


def test_los_reintentos_cuentan_como_fallidos_en_el_asunto():
    """Un aviso que todavía no salió es, desde el lado del usuario, un aviso
    que no llegó."""
    d = datos(envios=[{"motivo": "movimiento", "estado": "reintentar", "n": 3}])
    assert "3 fallidos" in job.asunto(d)


# --- contenido --------------------------------------------------------------

def test_los_tipos_sobre_el_umbral_van_destacados():
    """Resuelve la alerta que la sección 5 dejó pendiente."""
    d = datos(tipos_urgentes=[{"tipo": "Zaraza", "veces": 7,
                               "expedientes_distintos": 4}])
    cuerpo = job.cuerpo(d)
    assert "PARA CLASIFICAR YA" in cuerpo
    assert "Zaraza: 7 apariciones en 4 expedientes" in cuerpo
    assert "degradan" in cuerpo


def test_las_tres_clases_de_baja_van_separadas():
    d = datos(conteos={"bajas_comando": 1, "bajas_link": 3, "bajas_inactividad": 5})
    cuerpo = job.cuerpo(d)
    assert "por comando" in cuerpo and "por link" in cuerpo
    assert "por inactividad" in cuerpo


def test_promedio_de_expedientes_por_persona():
    d = datos(totales={"suscripciones_activas": 140, "usuarios_activos": 77,
                       "expedientes_seguidos": 118})
    assert "1,8" in job.cuerpo(d)


def test_consultas_por_cada_cien_avisos():
    d = datos(conteos={"consultas_pedidas": 6},
              envios=[{"motivo": "movimiento", "estado": "enviado", "n": 50}])
    assert "12,0" in job.cuerpo(d)


def test_sin_avisos_ni_usuarios_no_divide_por_cero():
    cuerpo = job.cuerpo(datos(conteos={"consultas_pedidas": 3}))
    assert "-" in cuerpo


def test_el_resumen_no_lleva_nada_individual():
    """Agregados y nada más: ni direcciones, ni IUEs, ni expedientes."""
    import re
    d = datos(conteos={"altas_pedidas": 3},
              envios=[{"motivo": "movimiento", "estado": "enviado", "n": 9}],
              tipos_nuevos=[{"tipo": "Mesa De Algo", "veces": 2,
                             "expedientes_distintos": 1}])
    cuerpo = job.cuerpo(d)
    assert not re.search(r"\d{1,4} *- *\d{1,6} */ *\d{4}", cuerpo)
    assert "@" not in cuerpo


def test_un_envio_que_no_sale_se_reporta_como_no_enviado(monkeypatch):
    monkeypatch.setattr(job, "juntar", lambda conn, dia: datos())
    roto = transporte.TransporteFalso(
        falla_con=transporte.Resultado(ok=False, error="SES caído"))
    total = job.correr(dobles.ConexionFalsa(), roto, "a@ej.uy", "admin@ej.uy", DIA)
    assert total["enviado"] is False


# --- la alerta de que el WS del PJ cambió ----------------------------------
#
# Es lo que hace que el modo degradado deje de parecerse al normal: sin esto,
# que el PJ cambie una cadena apaga los avisos de todo el mundo y lo único que
# pasa es que el resumen dice números más chicos.

def test_un_solo_estado_desconocido_ya_alerta():
    """No hay volumen mínimo que justifique ignorarlo: es la señal directa de
    que el PJ cambió algo."""
    lineas = job.alerta_sin_datos({metricas.ESTADOS_DESCONOCIDOS: 1,
                                   metricas.SIN_DATOS: 1,
                                   metricas.EXPEDIENTES_CHEQUEADOS: 500})
    texto = "\n".join(lineas)
    assert "REVISAR" in texto
    assert "estado que" in texto
    assert "log del worker" in texto


def test_demasiadas_sin_datos_alertan_aunque_los_estados_se_reconozcan():
    """Cubre lo que la normalización no previó: si el WS empieza a contestar
    algo que sí reconocemos pero que no corresponde, cada respuesta parece
    válida y el conteo salta igual."""
    lineas = job.alerta_sin_datos({metricas.SIN_DATOS: 40,
                                   metricas.EXPEDIENTES_CHEQUEADOS: 100})
    assert "REVISAR" in "\n".join(lineas)


def test_unos_pocos_sin_datos_no_alertan():
    """Un expediente en reserva o desaparecido es normal y aislado."""
    assert job.alerta_sin_datos({metricas.SIN_DATOS: 2,
                                 metricas.EXPEDIENTES_CHEQUEADOS: 100}) == []


def test_sin_chequeos_no_divide_por_cero():
    assert job.alerta_sin_datos({}) == []


def test_la_alerta_viaja_en_el_resumen(monkeypatch):
    """No en un canal aparte: el resumen ya sale todos los días y ya se lee."""
    cuerpo = job.cuerpo({
        "dia": date(2026, 9, 10), "envios": [], "tipos_nuevos": [],
        "tipos_urgentes": [],
        "conteos": {metricas.ESTADOS_DESCONOCIDOS: 3,
                    metricas.EXPEDIENTES_CHEQUEADOS: 10,
                    metricas.SIN_DATOS: 3},
        "totales": {"suscripciones_activas": 1, "usuarios_activos": 1,
                    "expedientes_seguidos": 1},
    })
    assert "REVISAR: EL WS DEL PJ PUEDE HABER CAMBIADO" in cuerpo
    assert "consultas sin datos" in cuerpo


# --- un cero no es lo mismo que una ausencia --------------------------------

def test_el_dia_sin_corrida_lo_dice_en_vez_de_mostrar_ceros():
    """El worker corre de lunes a viernes, así que el resumen del domingo
    reporta un sábado sin chequeo. Mostrar ceros ahí afirma que se consultó y
    no había nada, que no es lo que pasó."""
    domingo = date(2026, 9, 13)
    assert domingo.weekday() not in politicas.DIAS_CON_CORRIDA_WORKER
    cuerpo = job.cuerpo(datos(dia=domingo))
    assert "el worker no corre los domingos" in cuerpo
    assert "TENÍA QUE HABER UNA" not in cuerpo


def test_la_corrida_que_faltó_un_día_hábil_es_una_alerta():
    """El caso que importa: la máquina apagada, el timer deshabilitado, el proceso
    muerto al arrancar. Sin esto se ve igual que un día tranquilo, que es la
    falla silenciosa de la sección 14 aplicada a nosotros mismos."""
    miercoles = date(2026, 9, 16)
    assert miercoles.weekday() in politicas.DIAS_WORKER
    cuerpo = job.cuerpo(datos(dia=miercoles))
    assert "SIN CORRIDA DEL WORKER" in cuerpo
    assert "systemctl list-timers" in cuerpo and "launchctl" not in cuerpo


def test_B606_el_sabado_tiene_una_corrida_y_si_falta_es_una_alerta():
    """El responsable (31/10/2026): una corrida el sábado a las 09:00. Si falta, el resumen del sábado grita; el del domingo sigue diciendo que no corre."""
    sabado = date(2026, 9, 12)
    assert sabado.weekday() == politicas.SABADO and sabado.weekday() not in politicas.DIAS_WORKER
    assert sabado.weekday() in politicas.DIAS_CON_CORRIDA_WORKER
    cuerpo = job.cuerpo(datos(dia=sabado))
    assert "SIN CORRIDA DEL WORKER" in cuerpo and "TENÍA QUE HABER UNA" in cuerpo
    domingo = job.cuerpo(datos(dia=date(2026, 9, 13)))
    assert "SIN CORRIDA DEL WORKER" not in domingo


def test_con_corridas_no_dice_nada_de_eso():
    cuerpo = job.cuerpo(datos(dia=date(2026, 9, 16),
                              conteos={metricas.CORRIDAS_WORKER: 8,
                                       metricas.EXPEDIENTES_CHEQUEADOS: 32}))
    assert "SIN CORRIDA" not in cuerpo
    assert "no corre sábados" not in cuerpo
    assert "corridas del worker" in cuerpo


def test_consultas_al_pj_son_los_pedidos_y_no_los_expedientes_chequeados():
    """La línea "consultas al PJ" mostraba los expedientes chequeados, que dejan
    afuera las variantes, el bot, el alta y los decretos. Ahora cada número
    va con su nombre."""
    cuerpo = job.cuerpo(datos(conteos={metricas.EXPEDIENTES_CHEQUEADOS: 32,
                                       metricas.PEDIDOS_PJ: 47}))
    lineas = {l.split()[0] + " " + l.split()[1]: l for l in cuerpo.splitlines()
              if len(l.split()) > 2}
    assert "47" in next(l for l in cuerpo.splitlines() if "consultas al PJ" in l)
    assert "32" in next(l for l in cuerpo.splitlines() if "expedientes chequeados" in l)


# --- el mail del calendario, aparte del resumen ----------------------------

def test_el_aviso_del_calendario_no_sale_cuando_falta_mucho():
    from resumen import calendario_vencido as cv
    import calendario as cal
    lejos = cal.VIGENTE_HASTA - timedelta(days=cal.DIAS_DE_AVISO + 5)
    assert cv.armar("a@ej.uy", "admin@ej.uy", lejos) is None


def test_antes_de_vencer_el_asunto_dice_cuantos_dias_quedan():
    """Sale TODOS los días desde el umbral, no una vez: un aviso único se
    pierde con no leer el mail de un martes."""
    from resumen import calendario_vencido as cv
    import calendario as cal
    for faltan in (cal.DIAS_DE_AVISO, 7, 1):
        m = cv.armar("a@ej.uy", "admin@ej.uy",
                     cal.VIGENTE_HASTA - timedelta(days=faltan))
        assert m is not None, faltan
        assert f"vence en {faltan} días" in m["Subject"]


def test_al_vencer_cambia_el_tono():
    """Son dos situaciones distintas: antes es una tarea pendiente y el
    sistema anda; después la función está APAGADA y eso no se ve del lado del
    usuario."""
    from resumen import calendario_vencido as cv
    import calendario as cal
    m = cv.armar("a@ej.uy", "admin@ej.uy",
                 cal.VIGENTE_HASTA + timedelta(days=1))
    assert "VENCIDO" in m["Subject"] and "apagada" in m["Subject"]
    assert "NO están mostrando" in m.get_content()


def test_el_cuerpo_lleva_el_procedimiento_entero():
    """Quien lo recibe lo recibe una vez por año, con once meses de olvido
    encima. Buscar dónde estaba escrito es la parte que hace que se
    postergue."""
    from resumen import calendario_vencido as cv
    import calendario as cal
    cuerpo = cv.armar("a@ej.uy", "admin@ej.uy", cal.VIGENTE_HASTA).get_content()
    for pieza in ("poderjudicial.gub.uy", "calendario.py", "FERIAS",
                  "VIGENTE_HASTA", "desplegar.sh", "anomalia.py"):
        assert pieza in cuerpo, pieza


def test_el_procedimiento_es_el_que_de_verdad_hay_que_hacer():
    """Un texto que solo se lee un año y medio después de escribirse
    (sección 14).

    Este cuerpo describió durante meses un trámite FALSO: buscar la circular
    de la Suprema Corte y leer las fechas de las ferias de un PDF escaneado.
    Las fechas las fija el artículo 86 de la Ley 15.750. Cuando eso se
    descubrió se arregló `calendario.py` y este texto quedó intacto, porque
    entre que se escribe y se dispara pasa un año y medio y no hay nadie
    leyéndolo que pueda notar la contradicción.

    El test pide las dos direcciones: que nombre la norma que de verdad manda,
    y que no vuelva a mandar a nadie a buscar una circular para eso. La
    mención de `poderjudicial.gub.uy` sigue siendo válida, pero solo para las
    ferias EXTRAORDINARIAS, que es otra cosa.
    """
    from resumen import calendario_vencido as cv
    import calendario as cal
    cuerpo = cv.armar("a@ej.uy", "admin@ej.uy", cal.VIGENTE_HASTA).get_content()

    assert "artículo 86" in cuerpo and "15.750" in cuerpo, (
        "el procedimiento tiene que nombrar la norma que fija las ferias")
    assert "IMPO" in cuerpo, "y dónde se verifica"

    hacer = cuerpo.split("QUÉ HAY QUE HACER")[1].split("LO QUE NO HAY QUE HACER")[0]
    # Buscar la circular DE LAS FERIAS era el trámite falso. Las circulares de
    # días inhábiles sí están en los pasos desde el 14/09/2026: esos días no los
    # fija ninguna ley.
    import re
    for oracion in re.split(r"(?<=[.:])\s", hacer.lower()):
        assert not ("circular" in oracion and "feria" in oracion), (
            "buscar la circular de las ferias era el trámite falso: no puede volver a los pasos")
    assert "días inhábiles" in hacer and "poderjudicial.gub.uy/circulares" in hacer, (
        "la revisión de los días inhábiles tiene que estar en los pasos")
    assert "EXTRAORDINARIAS" in cuerpo, (
        "y la circular que sí importa, la de las extraordinarias, tiene que "
        "quedar distinguida de las ordinarias")


def test_el_aviso_sale_ademas_de_la_linea_del_resumen(monkeypatch):
    """Los dos, no uno u otro. El mail para que la tarea se vea; la línea para
    que el resumen no diga que todo está bien cuando no lo está."""
    import calendario as cal
    transp, _ = correr(monkeypatch, datos(dia=cal.VIGENTE_HASTA),
                       dia=cal.VIGENTE_HASTA)
    asuntos = [m["Subject"] for m in transp.enviados]
    assert len(asuntos) == 2, asuntos
    assert any("calendario judicial" in a.lower() for a in asuntos)
    assert any(a.startswith("expe: Resumen") for a in asuntos)
    cuerpo = next(m for m in transp.enviados
                  if m["Subject"].startswith("expe: Resumen")).get_content()
    assert "CALENDARIO JUDICIAL" in cuerpo


# --- retardo de publicación del PJ ------------------------------------------

def test_el_retardo_se_reporta_con_sus_tres_numeros():
    """Estaba en los datos y nadie lo miraba: `visto_at` menos `fecha`."""
    datos = {"retardo": {"n": 12, "mediana": 1.0, "minimo": 0, "maximo": 3}}
    texto = "\n".join(job.retardo_del_pj(datos))
    assert "RETARDO DE PUBLICACIÓN DEL PJ" in texto
    assert "12" in texto and "1.0" in texto and "0 / 3" in texto


def test_sin_movimientos_medidos_lo_dice_en_vez_de_mostrar_cero():
    """Cero y "todavía no hay nada" son cosas distintas.

    Mientras esta línea diga esto, el camino del aviso no corrió nunca contra
    datos reales, y eso es información.
    """
    texto = "\n".join(job.retardo_del_pj({"retardo": None}))
    assert "sin datos todavía" in texto


# --- expedientes sin consultar ----------------------------------------------

def test_sin_expedientes_atrasados_no_sale_la_alerta():
    """El resumen sale todos los días; las alertas solo cuando hay algo."""
    assert job.alerta_sin_consultar({"sin_consultar": []}) == []


def test_la_alerta_cuenta_los_atrasados_y_el_peor():
    filas = [{"iue": "999-99999/2099", "ultimo_chequeo_at": "algo",
              "horas": 80.0, "fallos": 0},
             {"iue": "02-88888/2088", "ultimo_chequeo_at": None,
              "horas": None, "fallos": 3}]
    texto = "\n".join(job.alerta_sin_consultar({"sin_consultar": filas}))
    assert "EXPEDIENTES SIN CONSULTAR" in texto
    assert "2 con suscripción activa" in texto
    assert "80" in texto
    assert "nunca consultados" in texto


def test_la_alerta_no_lleva_ninguna_iue():
    """EL PIE DE ESTE MAIL PROMETE QUE NO LLEVA EXPEDIENTES CONCRETOS.

    La primera versión listaba las IUEs, que es lo cómodo para diagnosticar y
    lo que el resumen dice no hacer (sección 10). El detalle va al log del
    worker, donde la IUE sí puede estar.
    """
    filas = [{"iue": "999-99999/2099", "ultimo_chequeo_at": "algo",
              "horas": 80.0, "fallos": 0}]
    texto = "\n".join(job.alerta_sin_consultar({"sin_consultar": filas}))
    assert "999-99999/2099" not in texto


def test_el_cuerpo_entero_sigue_sin_iues_con_las_secciones_nuevas():
    """La garantía del pie, ejercida sobre el mail completo."""
    d = datos(
        retardo={"n": 3, "mediana": 1.0, "minimo": 1, "maximo": 1},
        sin_consultar=[{"iue": "999-99999/2099", "ultimo_chequeo_at": "x",
                        "horas": 99.0, "fallos": 1}])
    texto = job.cuerpo(d)
    assert "999-99999/2099" not in texto
    assert "RETARDO DE PUBLICACIÓN DEL PJ" in texto
    assert "EXPEDIENTES SIN CONSULTAR" in texto


# --- sedes seguidas sin datos de contacto (B171) -----------------------------

def test_sin_sedes_sin_datos_no_sale_la_alerta():
    assert job.alerta_sedes_sin_datos({"sedes_sin_datos": []}) == []


def test_la_alerta_cuenta_las_sedes_sin_datos_y_NO_las_nombra():
    """El pie de este mail promete agregados: los nombres van al log, donde
    los busca quien va a correr el cruce. Mismo criterio que las IUEs de los
    expedientes sin consultar."""
    texto = "\n".join(job.alerta_sedes_sin_datos(
        {"sedes_sin_datos": ["Jdo.Ldo. Inventado 9º", "Jdo.Paz Inventada 3a.Sec."]}))
    assert "SEDES SIN DATOS DE CONTACTO" in texto
    assert "2 sede(s)" in texto
    assert "Inventado" not in texto and "Inventada" not in texto
    assert "cruce_guia.py" in texto, "tiene que decir qué hacer"


def test_sin_datos_lo_decide_la_misma_funcion_que_la_pagina(monkeypatch):
    """«Sin datos» es lo que dice `juzgados.ficha`, con la que la página decide
    si muestra la ficha. Una cuenta aparte sería una segunda idea (14.4)."""
    monkeypatch.setattr(job.repo, "sedes_seguidas",
                        lambda conn: ["Con Datos", "Sin Datos", "Otra Sin"])
    preguntadas = []

    def ficha(conn, dia, sede=None):
        preguntadas.append(sede)
        return {"tiene_datos": sede == "Con Datos"}

    monkeypatch.setattr(job.juzgados, "ficha", ficha)
    assert job.sedes_sin_datos(None, None) == ["Sin Datos", "Otra Sin"]
    assert preguntadas == ["Con Datos", "Sin Datos", "Otra Sin"], \
        "cada sede seguida se le pregunta a juzgados.ficha"


# --- las consultas de personas y sus topes (sección 8) ----------------------

def test_las_consultas_de_personas_salen_con_su_pico_y_alertan_al_tope():
    """Los topes son para enterarse: sale el pico aunque no se alcance, y la
    alerta cuando se alcanza."""
    d = datos(conteos={metricas.CONSULTAS_DE_PERSONAS: 12,
                       metricas.TOPE_CONSULTAS_GLOBAL: 3},
              picos={"global": politicas.MAX_CONSULTAS_PJ_HORA,
                     "por_usuario": 4})
    texto = job.cuerpo(d)
    assert "CONSULTAS AL PJ QUE PIDIÓ UNA PERSONA" in texto
    assert f"{politicas.MAX_CONSULTAS_PJ_HORA}/{politicas.MAX_CONSULTAS_PJ_HORA}" in texto
    assert f"4/{politicas.MAX_CONSULTAS_IUE_USUARIO_HORA}" in texto
    assert "tope global" in " ".join(texto.split())


def test_sin_topes_alcanzados_la_seccion_no_alerta():
    texto = job.cuerpo(datos())
    seccion = texto.split("CONSULTAS AL PJ QUE PIDIÓ UNA PERSONA")[1].split("\n\n")[0]
    assert "ALERTA" not in seccion


def test_los_mails_de_la_web_salen_con_su_pico_y_alertan_al_tope():
    d = datos(conteos={metricas.TOPE_MAILS_VERIFICACION: 2,
                       metricas.ALTAS_FRENADAS_RAPIDO: 5},
              picos={"mails_verificacion": politicas.MAX_MAILS_VERIFICACION_HORA})
    texto = job.cuerpo(d)
    seccion = texto.split("MAILS QUE SE PIDEN DESDE LA WEB")[1].split("\n\n")[0]
    assert f"{politicas.MAX_MAILS_VERIFICACION_HORA}/{politicas.MAX_MAILS_VERIFICACION_HORA}" in seccion
    assert "ALERTA" in seccion


# --- capacidad (sección 13) --------------------------------------------------

import pytest

SANOS = dict(
    conteos={metricas.EXPEDIENTES_CHEQUEADOS: 10, metricas.WORKER_MS: 14000},
    totales={"suscripciones_activas": 1, "usuarios_activos": 1,
             "expedientes_seguidos": 3},
    servidor={"ram_disponible_mb": 200, "disco_libre": 0.75, "base_mb": 8.4},
    ses={"produccion": True, "max_24h": 50000, "enviados_24h": 10},
    sns={"suscripciones": 1, "confirmadas": 1})


def _capacidad(**cambios):
    texto = job.cuerpo(datos(**{**SANOS, **cambios}))
    return " ".join(texto.split("CAPACIDAD")[1].split("\n\n")[0].split())


def test_la_capacidad_sana_no_alerta_y_dice_los_segundos_por_expediente():
    s = _capacidad()
    assert "ALERTA" not in s and "REVISAR" not in s
    assert "1,4" in s


def test_el_techo_sale_de_la_separacion_del_timer_y_no_de_la_cadencia():
    """LA SEGUNDA VEZ QUE ESE NÚMERO SALÍA DE LA FUENTE EQUIVOCADA (14/09/2026).
    La ventana de una corrida es la separación entre disparos del timer. Con
    la cadencia de dos horas usada como ventana, a 1,4 s por expediente habría
    dicho 4928 por corrida; son 2357, y 4714 distintos cada dos horas."""
    s = _capacidad()
    seg = 14000 / 1000 / 10
    caben = int((60 * politicas.HORAS_ENTRE_DISPAROS_WORKER
                 - politicas.MINUTOS_MARGEN_CHEQUEO) * 60 / seg)
    techo = int(caben * politicas.HORAS_ENTRE_CHEQUEOS
                / politicas.HORAS_ENTRE_DISPAROS_WORKER)
    assert (caben, techo) == (2357, 4714)
    assert str(caben) in s and str(techo) in s
    assert "4928" not in s


@pytest.mark.parametrize("cambios, esperado", [
    (dict(totales={"suscripciones_activas": 1, "usuarios_activos": 1,
                   "expedientes_seguidos": 300}), "por corrida, y pasado"),
    # 100 s por expediente: 33 por corrida y 66 distintos cada dos horas
    # (14/09/2026, el techo sale de la separación del timer). Con 30 ya no
    # alertaba, porque el techo es el doble.
    (dict(conteos={metricas.EXPEDIENTES_CHEQUEADOS: 10,
                   metricas.WORKER_MS: 1_000_000},
          totales={"suscripciones_activas": 1, "usuarios_activos": 1,
                   "expedientes_seguidos": 60}), "no se mueve con plata"),
    (dict(conteos={metricas.SENDER_CORRIDAS_CON_COLA: 2}), "envíos esperando"),
    (dict(conteos={metricas.WORKER_CORRIDAS_INCOMPLETAS: 3}), "no entraron en el tope"),
    (dict(conteos={metricas.BOT_MENSAJE_MS_MAXIMO: 9000}), "de a un mensaje"),
    (dict(conteos={metricas.BOT_ESPERA_MS_MAXIMO: 9000}), "atender mensajes en paralelo"),
    (dict(conteos={metricas.BOT_CORTES_PJ: politicas.CORTES_PJ_ALERTA_DIA}), "cortó"),
    (dict(servidor={"ram_disponible_mb": 40, "disco_libre": 0.75, "base_mb": 1}), "poca RAM"),
    (dict(servidor={"ram_disponible_mb": 200, "disco_libre": 0.1, "base_mb": 1}), "poco disco"),
    (dict(ses={"error": "AccessDeniedException"}), "no se pudo leer la cuenta de SES"),
    (dict(ses={"produccion": False, "max_24h": 200, "enviados_24h": 0}), "sigue en sandbox"),
    (dict(ses={"produccion": True, "max_24h": 100, "enviados_24h": 90}), "correos permitidos"),
    (dict(sns={"error": "AuthorizationError"}), "no se pudo leer la suscripción de SNS"),
    (dict(sns={"suscripciones": 1, "confirmadas": 0}), "no está confirmada"),
])
def test_cada_techo_avisa_antes_de_tocarse(cambios, esperado):
    assert esperado in _capacidad(**cambios)



def _linea_de_los_envios_pedidos(**cambios):
    """La línea de la sección CAPACIDAD, tal como sale en el correo."""
    texto = job.cuerpo(datos(**{**SANOS, **cambios}))
    seccion = texto.split("CAPACIDAD")[1].split("\n\n")[0]
    return next(l for l in seccion.splitlines() if "envíos pedidos" in l)


def test_el_resumen_dice_cuantos_envios_pedidos_salieron_en_el_acto_y_cuantos_a_la_cola():
    """B257: sin esta línea, un despacho en el acto que dejó de funcionar y un día
    tranquilo se leen igual (14.1). Sin alerta a propósito: «a la cola» es
    legítimo para un destino de Telegram y un umbral sería inventado.

    SE MIDE LA LÍNEA Y NO EL TEXTO COLAPSADO de `_capacidad`: la primera versión
    de este test buscaba el fin de la línea en un texto de una sola línea, no
    podía pasar nunca, y su mutación se ponía roja por ese motivo y no por el
    que decía (14.3)."""
    linea = _linea_de_los_envios_pedidos(conteos={
        metricas.ENVIOS_EN_EL_ACTO: 3, metricas.ENVIOS_EN_EL_ACTO_A_LA_COLA: 1})
    assert "en el acto / a la cola" in linea and linea.rstrip().endswith("3/1")
    assert "ALERTA" not in linea
    # Sin nada registrado, ceros y no una línea ausente.
    assert _linea_de_los_envios_pedidos().rstrip().endswith("0/0")


def _seccion_glosario(**cambios):
    texto = job.cuerpo(datos(**{**SANOS, **cambios}))
    return texto.split("GLOSARIO")[1].split("\n\n")[0]


def test_el_resumen_dice_la_cobertura_del_glosario():
    """B53: cuántos decretos se abrieron con su texto, en cuántos el glosario
    resaltó algo y cuántos términos resaltó. Los números salen escritos a mano:
    8 de 10 es 80,0 %."""
    seccion = _seccion_glosario(conteos={
        metricas.GLOSARIO_DECRETOS_ABIERTOS: 10,
        metricas.GLOSARIO_DECRETOS_CON_TERMINOS: 8,
        metricas.GLOSARIO_TERMINOS: 21})
    lineas = {l.strip().rsplit(None, 1)[0]: l.strip().rsplit(None, 1)[1]
              for l in seccion.splitlines()[1:]}
    assert lineas == {"decretos abiertos con su texto": "10",
                      "con algún término resaltado": "8",
                      "cobertura (%)": "80,0",
                      "términos resaltados": "21"}
    assert "ALERTA" not in seccion, "no hay un umbral decidido"


def test_sin_decretos_abiertos_la_cobertura_no_es_un_porcentaje_de_cero_sobre_cero():
    """14.1: la línea sale igual, con ceros y un guion, y no una división por cero
    ni una línea ausente que se lea como un día tranquilo."""
    seccion = _seccion_glosario()
    assert "decretos abiertos con su texto" in seccion
    assert seccion.splitlines()[1].rstrip().endswith(" 0")
    assert next(l for l in seccion.splitlines() if "cobertura" in l).rstrip().endswith(" -")


# --- las circulares nuevas (B49) ---------------------------------------------

LISTADO_CIRCULARES = """\
2026	102/2026 - Modificación del Reglamento de viáticos
2026	101/2026 - Ascensos de funcionarios a cargos vacantes
2026	100/2026 - Horario de oficinas del Poder Judicial
2026	099/2026 - Declaración de inhábil el día 3 de octubre en la sede de Ejemplo
"""

LUNES = date(2026, 9, 14)


class _Sesion:
    def __init__(self, texto=LISTADO_CIRCULARES, status=200):
        self.texto, self.status, self.pedidos = texto, status, 0

    def get(self, url, headers=None, timeout=None):
        self.pedidos += 1
        return type("R", (), {"status_code": self.status, "text": self.texto})()


def test_las_circulares_se_miran_un_dia_por_semana():
    """Un pedido por semana, no uno por día: es el listado público de la
    Suprema Corte y no cambia tanto."""
    conn = dobles.ConexionFalsa()
    sesion = _Sesion()
    assert job.revisar_circulares(conn, LUNES + timedelta(days=1), sesion) is None
    assert sesion.pedidos == 0


def test_el_pedido_de_circulares_se_cuenta_como_pedido_al_pj():
    """Todo lo que le pedimos al Poder Judicial se cuenta donde se pide
    (sección 13): una métrica que deja rutas afuera mide otra cosa."""
    conn = dobles.ConexionFalsa()
    job.revisar_circulares(conn, LUNES, _Sesion())
    assert any(metricas.PEDIDOS_PJ in str(p) for _, p in conn.ejecutado)


def test_solo_se_imprimen_los_titulos_de_los_temas_declarados():
    """LA LISTA ES DE LO QUE PASA (14.6): los títulos nombran personas, así
    que del resto va el número y nada más."""
    datos = {"circulares": {"error": False, "previa": circulares.clave(98, 2026),
                            "nuestras": circulares.nuevas(
                                LISTADO_CIRCULARES, circulares.clave(98, 2026))[0],
                            "total": 4, "marca": circulares.clave(102, 2026)}}
    texto = "\n".join(job.seccion_circulares(datos))
    assert "Horario de oficinas" in texto and "inhábil" in texto
    assert "Ascensos" not in texto and "viáticos" not in texto
    assert "4" in texto, "el total va siempre, aunque no sea de un tema nuestro"


def test_si_no_se_pudo_leer_el_listado_la_marca_no_se_mueve():
    """Mover la marca sin haber leído perdería las circulares de esa semana
    para siempre, y nadie lo vería.

    LAS DOS DIRECCIONES EN EL MISMO CASO: la mitad negativa sola pasaría igual
    si la marca no se guardara nunca. Y se mira el EFECTO y no el SQL: la clave
    aparece también en la lectura, así que una aserción sobre lo ejecutado no
    distingue leer de escribir (14.3)."""
    conn = dobles.ConexionFalsa()
    r = job.revisar_circulares(conn, LUNES, _Sesion(status=500))
    assert r["error"] is True
    assert metricas.CIRCULARES_MARCA not in conn.maximos
    assert "no pudimos leer" in "\n".join(job.seccion_circulares({"circulares": r}))

    ok = dobles.ConexionFalsa()
    job.revisar_circulares(ok, LUNES, _Sesion())
    assert ok.maximos[metricas.CIRCULARES_MARCA] == circulares.clave(102, 2026)



def test_los_dos_huecos_que_no_se_cierran_solos_van_aparte(monkeypatch):
    """B109 (17/09/2026), pedido del responsable sobre la verificación.

    "Publicaciones sin leer" es casi siempre algo que TODAVÍA no pasó: la
    corrida siguiente reintenta. Estos dos no se cierran solos y por eso van en
    su propia línea: un día que agotó los reintentos es el único agujero
    definitivo de la ventana, y un archivo atrasado más de la mitad del plazo
    de puesta al día está a mitad de camino de serlo.

    LAS DOS DIRECCIONES: sin agotados ni atraso, ninguna de las dos alertas
    aparece. Si no, pasarían igual con el texto puesto siempre.

    No cubre por qué fallaron esos días: eso está en el log de la bajada.
    """
    def cuerpo(**kw):
        return " ".join(job.cuerpo(datos(**kw)).split())

    # La LÍNEA con el número va siempre, así que lo que se mira es la frase que
    # solo existe en la alerta.
    limpio = cuerpo(edictos_sin_reintentos=0, edictos_atraso=1)
    assert "agujero" not in limpio and "sin registrar un día nuevo" not in limpio
    assert "días que agotaron los reintentos" in limpio, "la línea sí va siempre"

    agotado = cuerpo(edictos_sin_reintentos=2, edictos_atraso=1)
    assert "2 día(s) agotaron" in agotado
    assert "único agujero definitivo" in agotado

    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    tarde = cuerpo(edictos_sin_reintentos=0,
                   edictos_atraso=politicas.DIAS_ATRASO_ARCHIVO_ALERTA + 1)
    assert "sin registrar un día nuevo" in tarde
    assert f"Quedan {politicas.DIAS_PONERSE_AL_DIA_EDICTOS - politicas.DIAS_ATRASO_ARCHIVO_ALERTA - 1} días" in tarde
    a_tiempo = cuerpo(edictos_sin_reintentos=0,
                      edictos_atraso=politicas.DIAS_ATRASO_ARCHIVO_ALERTA)
    assert "sin registrar un día nuevo" not in a_tiempo


def test_el_aviso_del_atraso_sigue_al_plazo_y_no_lo_copia():
    """Si `DIAS_PONERSE_AL_DIA_EDICTOS` cambia, el aviso a mitad de camino lo
    sigue: son el mismo hecho y no se escriben dos veces (14.4)."""
    assert (politicas.DIAS_ATRASO_ARCHIVO_ALERTA
            == politicas.DIAS_PONERSE_AL_DIA_EDICTOS // 2)
    assert 0 < politicas.DIAS_ATRASO_ARCHIVO_ALERTA < politicas.DIAS_PONERSE_AL_DIA_EDICTOS


def test_leer_sns_distingue_pendiente_de_confirmada(monkeypatch):
    """Una suscripción pendiente trae "PendingConfirmation" en vez del ARN, y
    sin esta lectura no lo vería nadie (sección 14.3)."""
    import sys
    import types

    class Cliente:
        def __init__(self, subs):
            self.subs = subs

        def list_subscriptions_by_topic(self, TopicArn):
            return {"Subscriptions": self.subs}

    tema = "arn:aws:sns:sa-east-1:111111111111:eventos-inventados"
    for subs, esperado in (([{"SubscriptionArn": "PendingConfirmation"}], 0),
                           ([{"SubscriptionArn": tema + ":suscripcion-inventada"}], 1)):
        falso = types.SimpleNamespace(
            client=lambda servicio, region_name=None, s=subs: Cliente(s))
        monkeypatch.setitem(sys.modules, "boto3", falso)
        assert job.leer_sns(tema)["confirmadas"] == esperado
    assert "error" in job.leer_sns(None)


def test_los_cortes_al_pj_se_ven_siempre_y_uno_solo_no_alerta():
    """Uno es un episodio; la alerta es para cuando se repite. El número va
    igual, todos los días."""
    s = _capacidad(conteos={metricas.BOT_CORTES_PJ: 1})
    assert "bot: cortes al PJ" in s
    assert "cortó" not in s


def test_el_salto_de_la_metrica_se_explica_solo_unos_dias():
    """El número sube el día que empieza a medir lo que decía medir. Si no se
    dice, se lee como una falla; si se dice para siempre, es ruido."""
    from datetime import timedelta
    desde = politicas.PEDIDOS_PJ_DESDE
    assert "no es una falla" in job.cuerpo(datos(dia=desde))
    fin = desde + timedelta(days=politicas.DIAS_AVISO_CAMBIO_METRICA)
    assert "no es una falla" not in job.cuerpo(datos(dia=fin))
    assert "no es una falla" not in job.cuerpo(datos(dia=desde - timedelta(days=1)))


# --- métricas que sumaban hechos distintos (14/09/2026) ---------------------

def test_los_movimientos_con_fecha_ilegible_alertan():
    assert job.alerta_sin_fecha({}) == []
    texto = " ".join(" ".join(job.alerta_sin_fecha(
        {metricas.MOVIMIENTOS_SIN_FECHA_MAX: 3})).split())
    assert "FECHA ILEGIBLE" in texto and "No se guardan ni se avisan" in texto


def test_el_resumen_dice_que_las_metricas_cambiaron_de_definicion():
    texto = " ".join(job.cuerpo(datos(dia=politicas.METRICAS_POR_CORRIDA_DESDE)).split())
    assert "solo del worker" in texto
    despues = politicas.METRICAS_POR_CORRIDA_DESDE + timedelta(
        days=politicas.DIAS_AVISO_CAMBIO_METRICA)
    assert "solo del worker" not in " ".join(job.cuerpo(datos(dia=despues)).split())


def test_el_horario_de_los_juzgados_avisa_antes_de_vencer_y_al_vencer():
    """Mismo mecanismo que el calendario judicial (14/09/2026)."""
    hasta = politicas.HORARIO_VIGENTE_HASTA
    assert job.alerta_horario(datos(dia=hasta - timedelta(days=politicas.DIAS_AVISO_HORARIO + 1))) == []
    cerca = " ".join(" ".join(job.alerta_horario(datos(dia=hasta - timedelta(days=3)))).split())
    assert "vence en 3 días" in cerca and "HORARIO_VIGENTE_HASTA" in cerca
    assert "poderjudicial.gub.uy/circulares" in cerca
    assert "VENCIÓ" in " ".join(job.alerta_horario(datos(dia=hasta + timedelta(days=1))))


def test_leer_respaldo_toma_la_instantanea_mas_nueva_y_dice_si_no_pudo(monkeypatch):
    """Un respaldo que deja de hacerse no falla: el día que hace falta, no está
    (sección 13). Sin permiso, dice que no pudo leer."""
    import sys
    import types
    from datetime import datetime, timedelta, timezone
    ahora = datetime(2026, 9, 15, 11, 0, tzinfo=timezone.utc)

    class Cliente:
        def get_instances(self):
            return {"instances": [{"name": "instancia-inventada"}]}

        def get_instance(self, instanceName):
            return {"instance": {"addOns": [{"name": "AutoSnapshot", "status": "Enabled"}]}}

        def get_auto_snapshots(self, resourceName):
            return {"autoSnapshots": [
                {"status": "Success", "createdAt": ahora - timedelta(hours=3)},
                {"status": "Failed", "createdAt": ahora - timedelta(hours=1)}]}

        def get_instance_snapshots(self):
            return {"instanceSnapshots": [
                {"state": "available", "createdAt": ahora - timedelta(days=2)}]}

    monkeypatch.setitem(sys.modules, "boto3",
                        types.SimpleNamespace(client=lambda s, region_name=None: Cliente()))
    r = job.leer_respaldo(ahora=ahora)
    assert r["con_automaticas"] == ["instancia-inventada"] and r["sin_automaticas"] == []
    assert round(r["horas"]) == 3

    class SinPermiso(Exception):
        response = {"Error": {"Code": "AccessDeniedException"}}

    class Negado:
        def get_instances(self):
            raise SinPermiso()

    monkeypatch.setitem(sys.modules, "boto3",
                        types.SimpleNamespace(client=lambda s, region_name=None: Negado()))
    assert job.leer_respaldo(ahora=ahora) == {"error": "AccessDeniedException"}


def test_el_resumen_avisa_si_no_hay_respaldo_reciente():
    limite = politicas.HORAS_SIN_RESPALDO_ALERTA

    # Las alertas se envuelven en varias líneas: se compara el texto corrido.
    def cuerpo(d):
        return " ".join(job.cuerpo(d).split())
    una = {"instancias": 1, "con_automaticas": ["prod"], "sin_automaticas": []}
    bien = cuerpo(datos(respaldo=dict(una, horas=3)))
    assert "último respaldo" in bien and "instantánea" not in bien
    viejo = cuerpo(datos(respaldo=dict(una, horas=limite + 3)))
    assert "la última instantánea tiene" in viejo
    ninguno = cuerpo(datos(respaldo=dict(una, horas=None)))
    assert "ninguna instantánea" in ninguno
    apagadas = cuerpo(datos(respaldo={"instancias": 1, "con_automaticas": [],
                                      "sin_automaticas": ["prod"], "horas": 3}))
    assert "no están activadas en NINGUNA" in apagadas
    sin_leer = cuerpo(datos(respaldo={"error": "AccessDeniedException"}))
    assert "no se pudo leer si hay respaldo" in sin_leer


def test_una_copia_sin_automaticas_no_dice_que_no_hay_respaldo():
    """B104, 17/09/2026, y lo encontró cruzar la lectura contra la consola.

    Era UNA bandera para dos hechos distintos: `all()` sobre todas las
    instancias hacía que una copia temporal sin automáticas dijera que no hay
    respaldo periódico de la base. Es falso —producción sí lo tiene— y es la
    alerta que después se deja de leer (14.3 y 14.5).

    LAS DOS DIRECCIONES: con ninguna prendida sigue siendo la alerta grave.
    """
    def cuerpo(d):
        return " ".join(job.cuerpo(d).split())
    copia = cuerpo(datos(respaldo={"instancias": 2, "con_automaticas": ["Debian-1"],
                                   "sin_automaticas": ["Debian-2"], "horas": 3}))
    assert "no hay respaldo" not in copia, "producción sí tiene respaldo"
    assert "Debian-2" in copia, "sin el nombre, la alerta no se puede entender"
    assert "Debian-1" not in copia

    ninguna = cuerpo(datos(respaldo={"instancias": 2, "con_automaticas": [],
                                     "sin_automaticas": ["Debian-1", "Debian-2"],
                                     "horas": 3}))
    assert "no hay respaldo" in ninguna and "NINGUNA" in ninguna


def test_los_mensajes_que_salieron_sin_formato_se_ven():
    s = " ".join(_capacidad(conteos={metricas.TELEGRAM_SIN_FORMATO: 2}).split())
    assert "Telegram: mensajes sin formato 2" in s
    assert "rechazó el formato de 2 mensajes" in s
    assert "rechazó el formato" not in " ".join(_capacidad(conteos={}).split())


def test_el_archivo_de_edictos_dice_cuantas_publicaciones_y_cuanto_ocupan():
    from datetime import date as _date
    import metricas as _m
    d = dict(VACIO, archivo_edictos={"publicaciones": 21, "bytes": 47_000_000,
                                     "mas_vieja": _date(2099, 1, 5)},
             conteos={_m.EDICTOS_LEIDAS: 1})
    cuerpo = job.cuerpo(d)
    assert "publicaciones guardadas" in cuerpo and "21" in cuerpo
    assert "47,0" in cuerpo and "05/01/2099" in cuerpo
    assert "HAY PUBLICACIONES SIN LEER" not in cuerpo


def test_un_dia_sin_leer_o_una_publicacion_perdida_alertan():
    import metricas as _m
    # LAS DOS SIGUEN ALERTANDO, y una cambió de fuente (B15): las perdidas son
    # un ESTADO del archivo y no un contador del día, porque acumulándolas la
    # misma pérdida salía dos veces. El caso se conserva con la expectativa
    # nueva, que es lo que pide 14.3.
    sin_leer = job.cuerpo(dict(VACIO, conteos={_m.EDICTOS_NO_LEIDAS: 1}))
    assert "HAY PUBLICACIONES SIN LEER" in sin_leer
    perdida = job.cuerpo(dict(VACIO, conteos={}, edictos_perdidas=1))
    assert "HAY PUBLICACIONES SIN LEER" in perdida


def test_el_resumen_separa_la_tanda_que_no_corrio_de_la_que_no_encontro_nada(monkeypatch):
    """Los dos días dan cero avisos. Solo el que no corrió alerta, y solo con el
    seguimiento prendido: apagado, la tanda no corre nunca."""
    import metricas as _m
    import politicas as _p
    no_corrio = "LA TANDA NO CORRIÓ"
    monkeypatch.setattr(_p, "EDICTOS_ACTIVO", False)
    assert no_corrio not in job.cuerpo(dict(VACIO, conteos={}))
    monkeypatch.setattr(_p, "EDICTOS_ACTIVO", True)
    assert no_corrio in job.cuerpo(dict(VACIO, conteos={}))
    corrio = job.cuerpo(dict(VACIO, conteos={_m.EDICTOS_TANDAS_CORRIDAS: 1}))
    assert no_corrio not in corrio and "tandas corridas" in corrio
    assert "LA BAJADA DE LA NOCHE FALLÓ" in job.cuerpo(
        dict(VACIO, conteos={_m.EDICTOS_TANDAS_CORRIDAS: 1, _m.EDICTOS_BAJADAS_FALLIDAS: 1}))


def test_si_no_se_puede_leer_el_archivo_lo_dice():
    assert "sin leer (PermissionError)" in job.cuerpo(
        dict(VACIO, archivo_edictos={"error": "PermissionError"}))


# --- edictos: prendido o apagado, dicho todos los días ------------------------

def test_el_resumen_dice_si_edictos_esta_prendido_y_desde_cuando(monkeypatch):
    """Pedido del responsable el 17/09/2026 al decidir el guardia condicional:
    quien lee el resumen tiene que saber, sin abrir el servidor, si el
    seguimiento corre y desde qué día. Apagado también se dice: una línea que
    solo aparece prendido no distingue apagado de "la línea se rompió"."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "EDICTOS_PRENDIDO_EL", date(2026, 9, 18))
    prendido = "\n".join(job.seccion_edictos(datos()))
    assert "prendido desde el 18/09/2026" in prendido

    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    monkeypatch.setattr(politicas, "EDICTOS_PRENDIDO_EL", None)
    assert "apagado" in "\n".join(job.seccion_edictos(datos()))


def test_el_resumen_alerta_si_una_fila_dice_leida_y_el_pdf_no_esta(monkeypatch):
    """B181, 20/09/2026. La contabilidad del archivo y el archivo se leían por
    separado: "cuántas publicaciones hay" sale del disco y las tres cuentas del
    día salen de las filas, y nadie las cruzaba. En la base de prueba había 21
    días «leída» con su número y su tamaño y `local/edictos/` no existía.

    DEGRADA BIEN Y MIENTE IGUAL: la tanda pide la publicación, no está, y el día
    va a `dias_por_releer`, así que no se pierde ningún edicto; lo que pasa es
    que el rastreo tarda sin que nadie sepa por qué, y el resumen cuenta como
    archivo lo que no está.

    LAS DOS DIRECCIONES: con la lista vacía la línea va igual y la alerta no,
    porque si el texto estuviera siempre no diría nada.
    """
    def cuerpo(**kw):
        return " ".join(job.cuerpo(datos(**kw)).split())

    limpio = cuerpo(edictos_leidas_sin_archivo=[])
    assert "días «leída» sin su PDF en disco 0" in limpio, "la línea va siempre"
    assert "no está en el archivo" not in limpio

    faltan = cuerpo(edictos_leidas_sin_archivo=[date(2026, 3, 30), date(2026, 4, 1)])
    assert "días «leída» sin su PDF en disco 2" in faltan
    assert "2 día(s) figuran leídos y su publicación no está en el archivo" in faltan
    assert "30/03/2026" in faltan, "dice cuál es la más vieja"
    assert "cubre menos de lo que dice" in faltan


def test_el_resumen_alerta_los_rastreos_trabados(monkeypatch):
    """B180, 20/09/2026. Hasta hoy lo único que existía era la línea «rastreos
    esperando el archivo», SIN ALERTA, y una línea no se lee: el tope de
    rastreos sí alertaba y esto no.

    QUÉ SE PIERDE MIENTRAS TANTO: la persona activó el seguimiento, el texto le
    dijo que le íbamos a escribir, y no recibe nada. Es la 14.1 en la pantalla
    donde más duele (sección 5: en edictos el silencio pesa más).

    EL UMBRAL SALE DE LA CADENCIA Y NO DE UN NÚMERO REDONDO: la tanda corre una
    vez por día, así que a las 48 horas ya hubo dos corridas.

    LAS DOS DIRECCIONES: sin trabados la línea va igual y la alerta no.
    """
    def cuerpo(**kw):
        return " ".join(job.cuerpo(datos(**kw)).split())

    limpio = cuerpo(edictos_trabados=[])
    assert f"rastreos trabados (+{politicas.HORAS_RASTREO_TRABADO} h) 0" in limpio
    assert "NO ESTÁN RECIBIENDO NADA" not in limpio

    pedido = datetime(2099, 1, 1, 9, 0, tzinfo=politicas.TZ)
    hay = cuerpo(edictos_trabados=[(7, pedido), (9, pedido)])
    assert f"rastreos trabados (+{politicas.HORAS_RASTREO_TRABADO} h) 2" in hay
    assert f"2 rastreo(s) llevan más de {politicas.HORAS_RASTREO_TRABADO} horas" in hay
    assert "01/01/2099" in hay, "dice cuándo se pidió el más viejo"
    assert "NO ESTÁN RECIBIENDO NADA" in hay


def test_el_resumen_alerta_las_busquedas_al_pedirlas_que_fallaron():
    """B208: corre cada minuto, y una falla que se repite no la ve nadie si no
    se cuenta. Las tres direcciones: sin fallas la línea va y la alerta no; con
    alguna, alerta y dice que se reintenta; con el tope, dice que dejó de
    intentar y que queda para la noche."""
    def cuerpo(n):
        return " ".join(job.cuerpo(datos(conteos={
            metricas.EDICTOS_RASTREOS_FALLIDOS: n} if n else {})).split())

    limpio = cuerpo(0)
    assert "búsquedas al pedirlas que fallaron 0" in limpio
    assert "la búsqueda al pedirla falló" not in limpio
    una = cuerpo(1)
    assert "falló 1 vez/veces" in una and "Se reintenta" in una
    tope = cuerpo(politicas.MAX_FALLAS_RASTREOS_DIA)
    assert "dejó de intentar por hoy" in tope and "tanda de la noche" in tope


def test_un_titulo_de_tipo_desconocido_alerta():
    """B237 (4): esos edictos salen sin tipo hasta sumar la huella."""
    import metricas as _m
    assert "HAY UN TIPO DE EDICTO QUE NO CONOCEMOS" in job.cuerpo(
        dict(VACIO, conteos={_m.EDICTOS_TITULOS_DESCONOCIDOS: 1}))
    assert "HAY UN TIPO DE EDICTO QUE NO CONOCEMOS" not in job.cuerpo(dict(VACIO, conteos={}))


def test_el_resumen_alerta_si_cambia_la_forma_de_las_firmas():
    """B8: una entrada sin corte de firma no muestra su texto en la página, y al
    buscarla se mira también la firma (B250). La línea sale siempre; la alerta,
    pasado `politicas.POR_CIENTO_SIN_CORTE_FIRMA_ALERTA`."""
    import metricas as _m

    def cuerpo(conteos):
        return " ".join(job.cuerpo(dict(VACIO, conteos=conteos)).split())

    sano = cuerpo({_m.EDICTOS_ENTRADAS: 1000, _m.EDICTOS_SIN_CORTE_FIRMA: 1})
    assert "entradas sin corte de firma" in sano and "1 de 1000 (0.1%)" in sano
    assert "cambió la forma de las firmas" not in sano

    roto = cuerpo({_m.EDICTOS_ENTRADAS: 1000, _m.EDICTOS_SIN_CORTE_FIRMA: 50})
    assert "cambió la forma de las firmas" in roto

    sin_nada = cuerpo({})
    assert "entradas sin corte de firma" in sin_nada and "sin publicaciones" in sin_nada


# --- B289: los reintentos de Telegram, que si no se cuentan no existen -------

def test_la_linea_de_reintentos_transitorios_sale_aunque_este_en_cero():
    """UN BUCLE QUE AGUANTA NO DEJA RASTRO. Con los reintentos, las 17 muertes
    al mes de producción por un 502 o un 429 dejan de existir, y eso vuelve
    invisible algo que antes al menos avisaba por systemd. La línea en cero es
    la que permite distinguir «no pasó nada» de «esto no se está midiendo»."""
    cuerpo = job.cuerpo(datos())
    assert "Telegram: reintentos por respuesta suya" in cuerpo


def test_los_reintentos_transitorios_se_muestran_por_codigo():
    """«Hubo 30 reintentos» no distingue una tarde mala de Telegram de algo
    nuestro pidiendo de más, y son dos cosas que se arreglan en lados
    distintos (14.5)."""
    cuerpo = job.cuerpo(datos(conteos={
        metricas.telegram_reintento_transitorio(502): 4,
        metricas.telegram_reintento_transitorio(503): 1}))
    assert "502: 4" in cuerpo and "503: 1" in cuerpo
    assert "5 (502: 4, 503: 1)" in cuerpo, "el total y el detalle"


def test_un_4xx_de_telegram_se_alerta_desde_el_primero():
    """Un 429 no es una tarde mala suya: es que estamos pidiendo de más, y el
    reintento lo tapa sin arreglarlo."""
    cuerpo = job.cuerpo(datos(conteos={
        metricas.telegram_reintento_transitorio(429): 1}))
    assert "REVISAR" in cuerpo and "4xx" in cuerpo


def test_un_dia_degradado_de_telegram_alerta(monkeypatch):
    """El umbral sale de medir: 11 × 502 en 30 días son unos 0,4 por día."""
    n = politicas.REINTENTOS_TRANSITORIOS_ALERTA_DIA
    cuerpo = job.cuerpo(datos(conteos={
        metricas.telegram_reintento_transitorio(502): n}))
    assert "degradado" in cuerpo
    menos = job.cuerpo(datos(conteos={
        metricas.telegram_reintento_transitorio(502): n - 1}))
    assert "degradado" not in menos, "un día normal no alerta"


def test_la_linea_de_explicacion_pedida_sale_aunque_este_en_cero():
    """VA A DAR CERO POR SEMANAS, y está escrito para que no se lea como una
    falla: con el producto sin lanzar no hay quién lo apriete, y su valor
    empieza el día del lanzamiento público (B288). La línea en cero es lo que
    distingue «nadie lo pidió» de «esto no se está midiendo»."""
    assert "explicación pedida" in job.cuerpo(datos())


def test_la_explicacion_pedida_se_muestra_por_pantalla():
    cuerpo = job.cuerpo(datos(conteos={
        metricas.explicacion_pedida("decreto"): 3}))
    assert "3 (decreto: 3)" in cuerpo


def test_la_ultima_automatica_no_es_la_ultima_de_cualquier_clase(monkeypatch):
    """B344 (13/10/2026). EL CASO ASIMÉTRICO: una manual MÁS NUEVA que la última
    automática. Con la manual al medio, «la última instantánea» y «la última
    automática» son dos fechas distintas, y un test donde coinciden no puede
    distinguir la que se pidió de la que no.

    Importa porque una manual reciente esconde que las automáticas dejaron de
    correr: «hace 3 horas» se leería bien con el add-on apagado desde hace una
    semana."""
    import sys
    import types
    from datetime import datetime, timedelta, timezone
    ahora = datetime(2026, 10, 13, 11, 0, tzinfo=timezone.utc)

    class Cliente:
        def get_instances(self):
            return {"instances": [{"name": "prod"}]}

        def get_instance(self, instanceName):
            return {"instance": {"addOns": [{"name": "AutoSnapshot", "status": "Enabled"}]}}

        def get_auto_snapshots(self, resourceName):
            return {"autoSnapshots": [
                {"status": "Success", "createdAt": ahora - timedelta(days=2)},
                # una FALLIDA más nueva: no cuenta como respaldo
                {"status": "Failed", "createdAt": ahora - timedelta(hours=1)}]}

        def get_instance_snapshots(self):
            return {"instanceSnapshots": [
                {"state": "available", "createdAt": ahora - timedelta(hours=3)}]}

    monkeypatch.setitem(sys.modules, "boto3",
                        types.SimpleNamespace(client=lambda s, region_name=None: Cliente()))
    r = job.leer_respaldo(ahora=ahora)
    assert round(r["horas"]) == 3, "la última de cualquier clase es la manual"
    assert r["ultima_automatica"] == ahora - timedelta(days=2), (
        "la última AUTOMÁTICA es la de hace dos días: ni la manual ni la fallida")


def test_el_resumen_dice_la_fecha_y_el_addon_tambien_cuando_esta_bien():
    """B344. Una pieza que habla solo al romperse se lee igual que una que nadie
    miró (14.1): con todo bien, estas dos líneas TIENEN QUE SALIR."""
    from datetime import datetime, timezone

    def cuerpo(d):
        return " ".join(job.cuerpo(d).split())
    ultima = datetime(2026, 10, 12, 8, 16, tzinfo=timezone.utc)   # 05:16 en Montevideo
    bien = cuerpo(datos(respaldo={"instancias": 1, "con_automaticas": ["prod"],
                                  "sin_automaticas": [], "horas": 3,
                                  "ultima_automatica": ultima}))
    assert "último respaldo automático 12/10/2026 05:16" in bien, bien
    assert "respaldos automáticos (add-on) activado" in bien
    assert "APAGADO" not in bien

    parcial = cuerpo(datos(respaldo={"instancias": 2, "con_automaticas": ["prod"],
                                     "sin_automaticas": ["copia"], "horas": 3,
                                     "ultima_automatica": ultima}))
    assert "activado, salvo copia" in parcial

    ninguna = cuerpo(datos(respaldo={"instancias": 1, "con_automaticas": [],
                                     "sin_automaticas": ["prod"], "horas": 3,
                                     "ultima_automatica": None}))
    assert "respaldos automáticos (add-on) APAGADO" in ninguna
    assert "último respaldo automático ninguno" in ninguna


def test_b591_la_falla_del_alta_es_una_alerta():
    assert job.alerta_alta_novedades({}) == []
    texto = " ".join(" ".join(job.alerta_alta_novedades({metricas.ALTA_NOVEDADES_FALLIDAS: 2})).split())
    assert texto.startswith("REVISAR:") and "2 vez/veces" in texto
    cuerpo = " ".join(job.cuerpo(datos(conteos={metricas.ALTA_NOVEDADES_FALLIDAS: 2})).split())
    assert "EL ALTA NO PUDO GUARDAR LO NUEVO" in cuerpo
