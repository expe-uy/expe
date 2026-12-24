"""
La pregunta anual de los nombres vigilados en los edictos.

Corre adentro del sender. A los `MESES_CONFIRMAR_NOMBRE` pregunta; sin respuesta vuelve a preguntar a los `DIAS_HASTA_BAJA`; sin respuesta a las
dos, avisa que se dejó de vigilar y borra el nombre. Nada se borra sin que el último aviso haya salido, salvo que la cuenta no tenga por dónde
recibirlo (todos sus destinos bloqueados o sin verificar): ahí nadie puede contestar. El nombre buscado no se lee: el mensaje lleva el apodo (R8).
"""

import logging
import secrets
from datetime import datetime, timedelta

from psycopg.rows import dict_row

import errores
import fechas
import politicas
import textos
from sender import transporte as transporte_mod

log = logging.getLogger("sender")

# Cada nombre se intenta como mucho una vez por día, aunque el sender pase cada minuto.
_PENDIENTES = """
    select id, usuario_id, alias, preguntas, confirmar_token
      from edictos_seguimientos
     where not solo_busqueda
       and (intento_at is null or intento_at <= %(ayer)s)
       and ((preguntas = 0 and coalesce(confirmado_at, activado_at) <= %(hace_un_anio)s)
            or (preguntas > 0 and preguntado_at <= %(plazo)s))
     order by id
     limit %(limite)s
"""


def _destinos(conn, usuario_id):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("select id, tipo, valor as chat_id from destinos"
                    " where usuario_id = %s and verificado_at is not null and bloqueado_at is null order by id", (usuario_id,))
        return cur.fetchall()


def _mensaje(preguntas, alias, enlace, ahora):
    """(asunto, texto) según cuántas preguntas salieron ya."""
    if preguntas == 0:
        return textos.CONFIRMAR_NOMBRE_ASUNTO, textos.CONFIRMAR_NOMBRE_PRIMERA.format(alias=alias, link=enlace)
    if preguntas == 1:
        fecha = (ahora + timedelta(days=politicas.DIAS_HASTA_BAJA)).astimezone(politicas.TZ)
        fecha = fechas.corta(fecha)
        return (textos.CONFIRMAR_NOMBRE_ASUNTO_ULTIMO.format(fecha=fecha),
                textos.CONFIRMAR_NOMBRE_SEGUNDA.format(alias=alias, fecha=fecha, link=enlace))
    return textos.CONFIRMAR_NOMBRE_ASUNTO_FIN, textos.CONFIRMAR_NOMBRE_FIN.format(alias=alias)


def _mandar(destino, asunto, texto, enlace, transportes, remitente):
    transporte = transportes.get(destino["tipo"])
    if transporte is None or (destino["tipo"] == "email" and not remitente):
        return None
    if destino["tipo"] == "email":
        cuerpo = "\n\n".join((texto, textos.FIRMA_CORREO, textos.PIE))
        return transporte.enviar(transporte_mod.armar_mensaje_simple(remitente, destino["chat_id"], asunto, cuerpo))
    botones = [[{"text": textos.CONFIRMAR_NOMBRE_BOTON, "url": enlace}]] if enlace else []
    if enlace:
        texto = texto.replace(f"\n\nSeguir buscando:\n{enlace}", "")
    return transporte.enviar((destino["chat_id"], texto, botones))


def _borrar(conn, seg_id, usuario_id):
    """La fila del nombre, y con ella sus avisos (cascada). No anota un cambio de nombre: la persona no cambió nada."""
    conn.execute("delete from edictos_seguimientos where id = %s", (seg_id,))
    conn.execute("delete from edictos_avisos a where a.usuario_id = %s and a.suscripcion_id is null and a.seguimiento_id is null"
                 " and not exists (select 1 from edictos_seguimientos s where s.usuario_id = a.usuario_id)", (usuario_id,))


def correr(conn, transportes, base_url, remitente, ahora=None, limite=100):
    """Lo que toca hoy. Un nombre que falla no frena a los demás."""
    ahora = ahora or datetime.now(politicas.TZ)
    if ahora.astimezone(politicas.TZ).hour not in politicas.HORAS_DE_PREGUNTAR:
        return {}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(_PENDIENTES, {"ayer": ahora - timedelta(hours=23), "limite": limite,
                                  "hace_un_anio": ahora - timedelta(days=round(politicas.MESES_CONFIRMAR_NOMBRE * 365 / 12)),
                                  "plazo": ahora - timedelta(days=politicas.DIAS_HASTA_BAJA)})
        filas = cur.fetchall()
    total = {}
    for fila in filas:
        try:
            r = _una(conn, fila, transportes, base_url, remitente, ahora)
        except Exception as e:
            errores.loguear(log, "la pregunta anual %s falló", e, fila["id"])
            r = "error"
        total[r] = total.get(r, 0) + 1
    return total


def _una(conn, fila, transportes, base_url, remitente, ahora):
    # El mismo código en las dos preguntas: el enlace de la primera sigue sirviendo después de la segunda.
    token = fila["confirmar_token"] or secrets.token_urlsafe(32)
    enlace = f"{base_url.rstrip('/')}/ev/{token}" if fila["preguntas"] < politicas.AVISOS_ANTES_DE_LA_BAJA else ""
    # El código se guarda antes de mandar: un enlace que ya salió tiene que funcionar. El intento se anota siempre.
    conn.execute("update edictos_seguimientos set intento_at = %s, confirmar_token = coalesce(confirmar_token, %s) where id = %s",
                 (ahora, token if enlace else None, fila["id"]))
    asunto, texto = _mensaje(fila["preguntas"], fila["alias"], enlace, ahora)
    destinos = _destinos(conn, fila["usuario_id"])
    salio = False
    for destino in destinos:
        resultado = _mandar(destino, asunto, texto, enlace, transportes, remitente)
        salio = salio or bool(resultado and resultado.ok)
    if destinos and not salio:
        return "reintentar"
    if fila["preguntas"] >= politicas.AVISOS_ANTES_DE_LA_BAJA:
        _borrar(conn, fila["id"], fila["usuario_id"])
        return "borrado"
    conn.execute("update edictos_seguimientos set preguntas = preguntas + 1, preguntado_at = %s where id = %s", (ahora, fila["id"]))
    return "preguntado"
