"""Guardar, listar, borrar y exportar las audiencias que un decreto convoca.

Se guarda el DATO —fecha y hora— y nunca el texto del decreto (R2). El `uid` es aleatorio: es lo que viaja al
calendario de la persona y no puede llevar la IUE ni un nombre (R1).
"""
import secrets
from datetime import datetime, timedelta, timezone

import fechas
import politicas

ANTES = {"semana": timedelta(days=7), "dia": timedelta(days=1), "hora": timedelta(hours=1)}
# Sin hora leída no hay a qué restarle: el recordatorio se arma sobre las 09:00 del día de la audiencia
HORA_SIN_LEER = (9, 0)


_COLS = ("id", "uid", "fecha", "hora", "anio_inferido", "decreto_fecha", "fecha_anterior", "hora_anterior")
_SELECT = "select " + ", ".join(_COLS) + " from audiencias"
_MISMA = " where expediente_id = %s and fecha = %s and coalesce(hora, '00:00'::time) = coalesce(%s::time, '00:00'::time)"


def _fila(f):
    return dict(zip(_COLS, f))


def guardar(conn, expediente_id, aud, decreto, decreto_fecha, hoy):
    """Guarda `aud` (de `audiencia_decreto.extraer`) si no pasó. Devuelve su fila (con `nueva`: si esta llamada la creó o la cambió, y no la encontró ya guardada) o None.

    TRES REGLAS:
      1. **un decreto más viejo que otro ya registrado del mismo expediente no se ofrece.** Sin esto, volver a abrir el decreto viejo después de una prórroga
         resucitaría la fecha que la prórroga reemplazó.
      2. **una prórroga reemplaza** (`aud.reemplaza`) a la ÚNICA audiencia vigente de un decreto anterior: la misma fila y el mismo `uid` —el calendario de la
         persona la actualiza en vez de duplicarla—, con la fecha vieja en `fecha_anterior` para decirlo, y se cancelan los recordatorios que todavía no salieron.
      3. **nunca se cancela algo que un decreto no dice:** con dos o más vigentes no se sabe cuál se prorrogó, así que se mantienen todas y la nueva se suma aparte.
    """
    if aud is None or aud.fecha < hoy:
        return None
    # (R2) la columna `decreto` NUNCA guarda lo que llegue por este parámetro. Los llamadores pasan None; acá queda dicho
    # y sostenido por un test, para que un `insert` distraído no meta texto de una resolución en una tabla que no lo tiene que tener.
    decreto = None
    ya = conn.execute(_SELECT + _MISMA, (expediente_id, aud.fecha, aud.hora)).fetchone()
    if ya:
        return {**_fila(ya), "nueva": False}
    if conn.execute("select 1 from audiencias where expediente_id = %s and decreto_fecha > %s limit 1",
                    (expediente_id, decreto_fecha)).fetchone():
        return None
    if getattr(aud, "reemplaza", False):
        vigentes = conn.execute(_SELECT + " where expediente_id = %s and fecha >= %s and decreto_fecha < %s",
                                (expediente_id, hoy, decreto_fecha)).fetchall()
        if len(vigentes) == 1:
            v = _fila(vigentes[0])
            conn.execute(
                """update audiencias set fecha = %s, hora = %s, anio_inferido = %s, decreto = %s, decreto_fecha = %s,
                          fecha_anterior = %s, hora_anterior = %s where id = %s""",
                (aud.fecha, aud.hora, aud.anio_inferido, decreto, decreto_fecha, v["fecha"], v["hora"], v["id"]))
            conn.execute("delete from recordatorios_audiencia where audiencia_id = %s and enviado_at is null", (v["id"],))
            return {**_fila(conn.execute(_SELECT + " where id = %s", (v["id"],)).fetchone()), "nueva": True}
    puesta = conn.execute(
        """insert into audiencias (expediente_id, fecha, hora, anio_inferido, decreto, decreto_fecha, uid)
           values (%s, %s, %s, %s, %s, %s, %s)
           on conflict (expediente_id, fecha, coalesce(hora, '00:00')) do nothing""",
        (expediente_id, aud.fecha, aud.hora, aud.anio_inferido, decreto, decreto_fecha, secrets.token_urlsafe(32)))
    return {**_fila(conn.execute(_SELECT + _MISMA, (expediente_id, aud.fecha, aud.hora)).fetchone()), "nueva": puesta.rowcount == 1}


def instante(fecha, hora):
    h = hora or datetime.min.replace(hour=HORA_SIN_LEER[0], minute=HORA_SIN_LEER[1]).time()
    return datetime.combine(fecha, h, tzinfo=politicas.TZ)


def recordar(conn, audiencia_id, suscripcion_id, cuando, ahora):
    """Pide recordatorios (`cuando` ⊂ ANTES). Los que ya pasaron no se crean. Devuelve cuántos quedaron."""
    # La audiencia tiene que ser del expediente que esa suscripción sigue. Sin esto un segundo llamador que olvide el filtro de la ruta ataría el
    # recordatorio de un expediente ajeno a la suscripción propia, y el recordatorio filtraría la fecha y la hora de la audiencia ajena.
    f = conn.execute(
        """select a.fecha, a.hora from audiencias a join suscripciones s on s.expediente_id = a.expediente_id
            where a.id = %s and s.id = %s""", (audiencia_id, suscripcion_id)).fetchone()
    if f is None:
        return 0
    n = 0
    for c in cuando:
        if c not in ANTES:
            continue
        cuando_envio = instante(*f) - ANTES[c]
        if cuando_envio <= ahora:
            continue
        conn.execute(
            """insert into recordatorios_audiencia (audiencia_id, suscripcion_id, antes, enviar_at)
               values (%s, %s, %s, %s) on conflict (audiencia_id, suscripcion_id, antes) do nothing""",
            (audiencia_id, suscripcion_id, c, cuando_envio))
        n += 1
    return n


def de_la_suscripcion(conn, suscripcion_id, hoy):
    """Las audiencias que vienen del expediente seguido, de la más próxima a la más lejana."""
    filas = conn.execute(
        """select a.id, a.uid, a.fecha, a.hora, a.anio_inferido, a.decreto_fecha, a.fecha_anterior, a.hora_anterior
             from audiencias a join suscripciones s on s.expediente_id = a.expediente_id
            where s.id = %s and a.fecha >= %s order by a.fecha, a.hora nulls last""", (suscripcion_id, hoy)).fetchall()
    return [_fila(f) for f in filas]


def del_usuario(conn, usuario_id, hoy):
    """Para `/audiencias`: [(alias, audiencia)], sin IUE ni carátula."""
    filas = conn.execute(
        """select s.alias, a.fecha, a.hora, a.anio_inferido, a.decreto_fecha
             from audiencias a join suscripciones s on s.expediente_id = a.expediente_id
            where s.usuario_id = %s and s.activa and a.fecha >= %s order by a.fecha, a.hora nulls last""", (usuario_id, hoy)).fetchall()
    return [dict(zip(("alias", "fecha", "hora", "anio_inferido", "decreto_fecha"), f)) for f in filas]


def borrar_pasadas(conn, hoy):
    """Una audiencia cuya fecha ya pasó se borra con sus recordatorios (cascada). Devuelve cuántas."""
    return conn.execute("delete from audiencias where fecha < %s", (hoy,)).rowcount


def ics(aud, alias):
    """El `.ics` de una audiencia: título con el alias, el identificador aleatorio y la fecha del decreto. Sin IUE ni nombres."""
    f = aud["fecha"]
    if aud["hora"] is not None:
        ini = datetime.combine(f, aud["hora"])
        inicio = "DTSTART;TZID=America/Montevideo:" + ini.strftime("%Y%m%dT%H%M%S")
        fin = "DTEND;TZID=America/Montevideo:" + (ini + timedelta(hours=1)).strftime("%Y%m%dT%H%M%S")
    else:
        inicio = "DTSTART;VALUE=DATE:" + f.strftime("%Y%m%d")
        fin = "DTEND;VALUE=DATE:" + (f + timedelta(days=1)).strftime("%Y%m%d")
    desc = f"Según la resolución del {fechas.corta(aud['decreto_fecha'])}. Verificá la fecha en la resolución."
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Expe//audiencias//ES", "BEGIN:VEVENT",
              f"UID:{aud['uid']}@expe", f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", inicio, fin,
              "SUMMARY:" + _esc(f"Audiencia · {alias}"), "DESCRIPTION:" + _esc(desc), "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lineas) + "\r\n"


def _esc(t):
    # El retorno de carro y los demás controles C0 se sacan, no se escapan: un CR crudo en el SUMMARY puede leerse como un salto de línea y abrir una
    # propiedad nueva (`X-EVIL:`) en el calendario de la persona.
    t = "".join(c for c in t if c in "\n" or ord(c) >= 32 and ord(c) != 127)
    return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
