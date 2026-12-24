"""Guardar, listar, borrar y exportar las audiencias que un decreto convoca.

Se guarda el DATO —fecha y hora— y nunca el texto del decreto (R2). El `uid` es aleatorio: es lo que viaja al
calendario de la persona y no puede llevar la IUE ni un nombre (R1).
"""
import secrets
from urllib.parse import urlencode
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
        if not a_tiempo(*f, c, ahora):
            continue
        cuando_envio = instante(*f) - ANTES[c]
        conn.execute(
            """insert into recordatorios_audiencia (audiencia_id, suscripcion_id, antes, enviar_at)
               values (%s, %s, %s, %s) on conflict (audiencia_id, suscripcion_id, antes) do nothing""",
            (audiencia_id, suscripcion_id, c, cuando_envio))
        n += 1
    return n


def quitar(conn, audiencia_id, suscripcion_id, cuales):
    """Borra los avisos `cuales` que esta suscripción había pedido para esta audiencia y todavía no salieron, así el sender no
    los manda. No toca los demás ni los de otra audiencia. Devuelve cuántos borró."""
    return conn.execute(
        """delete from recordatorios_audiencia
            where audiencia_id = %s and suscripcion_id = %s and antes = any(%s) and enviado_at is null""",
        (audiencia_id, suscripcion_id, [c for c in cuales if c in ANTES])).rowcount


def a_tiempo(fecha, hora, c, ahora):
    """Si el aviso `c` de una audiencia en `fecha` y `hora` todavía se puede mandar: la misma cuenta que usa `recordar`."""
    return instante(fecha, hora) - ANTES[c] > ahora


def avisos_pedidos(conn, audiencia_id, suscripcion_id):
    """Los avisos (`ANTES`) que esta suscripción pidió para esta audiencia y todavía no salieron, en el orden de `ANTES`.
    Es lo que la caja de la audiencia dice que quedó; el envío no lo lee."""
    filas = conn.execute(
        """select antes from recordatorios_audiencia where audiencia_id = %s and suscripcion_id = %s and enviado_at is null""",
        (audiencia_id, suscripcion_id)).fetchall()
    hay = {f[0] for f in filas}
    return [c for c in ANTES if c in hay]


def de_la_suscripcion(conn, suscripcion_id, hoy):
    """Las audiencias que vienen del expediente seguido, de la más próxima a la más lejana."""
    filas = conn.execute(
        """select a.id, a.uid, a.fecha, a.hora, a.anio_inferido, a.decreto_fecha, a.fecha_anterior, a.hora_anterior
             from audiencias a join suscripciones s on s.expediente_id = a.expediente_id
            where s.id = %s and a.fecha >= %s order by a.fecha, a.hora nulls last""", (suscripcion_id, hoy)).fetchall()
    return [_fila(f) for f in filas]


def de_las_resoluciones(conn, expediente_id, fechas_decreto, hoy):
    """Para el aviso de movimiento: las audiencias que vienen, citadas por una resolución de esos días. Sin IUE ni texto."""
    if not fechas_decreto:
        return []
    filas = conn.execute(
        _SELECT + " where expediente_id = %s and decreto_fecha = any(%s) and fecha >= %s order by fecha, hora nulls last",
        (expediente_id, list(fechas_decreto), hoy)).fetchall()
    return [_fila(f) for f in filas]


def del_usuario(conn, usuario_id, hoy):
    """Para `/audiencias` y la página de la cuenta: alias, número, fecha, hora y resolución; sin carátula."""
    filas = conn.execute(
        """select s.alias, x.iue, a.fecha, a.hora, a.anio_inferido, a.decreto_fecha
             from audiencias a join suscripciones s on s.expediente_id = a.expediente_id
             join expedientes x on x.id = a.expediente_id
            where s.usuario_id = %s and s.activa and a.fecha >= %s order by a.fecha, a.hora nulls last""", (usuario_id, hoy)).fetchall()
    return [dict(zip(("alias", "iue", "fecha", "hora", "anio_inferido", "decreto_fecha"), f)) for f in filas]


def borrar_pasadas(conn, hoy):
    """Una audiencia cuya fecha ya pasó se borra con sus recordatorios (cascada). Devuelve cuántas."""
    return conn.execute("delete from audiencias where fecha < %s", (hoy,)).rowcount


def ics(aud, alias, iue=None, juzgado=None, direccion=None, enlace=None):
    """El `.ics` de una audiencia, con el identificador aleatorio como UID.

    Lo mismo que Google y Outlook: título «Audiencia · <número>», `LOCATION` el juzgado y su
    dirección, y la descripción de `descripcion` con el enlace a la resolución. Ni la carátula (no la guardamos) ni el
    alias (lo escribe la persona y puede ser un nombre). Sin número, el título lleva el juzgado o el alias, como antes,
    y sin juzgado no hay `LOCATION`. Con hora, el comienzo y el fin van en UTC (`_en_utc`)."""
    f = aud["fecha"]
    if aud["hora"] is not None:
        ini, hasta = _en_utc(f, aud["hora"])
        inicio, fin = "DTSTART:" + ini, "DTEND:" + hasta
    else:
        inicio = "DTSTART;VALUE=DATE:" + f.strftime("%Y%m%d")
        fin = "DTEND;VALUE=DATE:" + (f + timedelta(days=1)).strftime("%Y%m%d")
    desc = descripcion(aud, enlace)
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Expe//audiencias//ES", "BEGIN:VEVENT",
              f"UID:{aud['uid']}@expe", f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", inicio, fin,
              "SUMMARY:" + _esc(titulo(iue) if iue else f"Audiencia · {juzgado or alias}")]
    if juzgado:
        lineas.append("LOCATION:" + _esc(f"{juzgado}, {direccion}" if direccion else juzgado))
    lineas += ["DESCRIPTION:" + _esc(desc), "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lineas) + "\r\n"


def _en_utc(fecha, hora):
    """El comienzo y el fin (una hora después) de una audiencia, en UTC con `Z`, para el `.ics` y Google.

    La hora de la base es la de Montevideo. Escrita como hora local más el nombre de la zona, la interpreta cada
    calendario con sus propias reglas: con las viejas de Uruguay (horario de verano) el evento queda una hora antes."""
    ini = datetime.combine(fecha, hora, tzinfo=politicas.TZ).astimezone(timezone.utc)
    return tuple(f"{t:%Y%m%dT%H%M%SZ}" for t in (ini, ini + timedelta(hours=1)))


def titulo(iue):
    """El título del evento en los tres calendarios: «Audiencia · <número>». El número es de la persona y va a su
    propio calendario; la carátula y los nombres, nunca."""
    return f"Audiencia · {_limpio(iue)}" if iue else "Audiencia"


def descripcion(aud, enlace=None):
    """La descripción del evento en los tres calendarios: la fecha de la resolución, a dónde mirar y el enlace a
    esa resolución en Expe."""
    desc = (f"Resolución del {fechas.corta(aud['decreto_fecha'])}.\n"
            "Para mayor información, verificá la resolución en Expe.")
    return f"{desc}\n{enlace}" if enlace else desc


def enlaces_externos(aud, juzgado=None, direccion=None, iue=None, enlace=None):
    """Los enlaces «Agregar a Google Calendar» y «Agregar a Outlook» de una audiencia con hora, o None sin hora.

    La URL sale del navegador de la persona hacia su propia cuenta, y queda en el historial y en los registros de Google
    y de Microsoft. Lleva lo mismo que el `.ics`, porque el calendario es de la persona: el
    título con el número de expediente, la fecha y la hora, el juzgado y su dirección en el lugar, y en la descripción
    el `enlace` a esa resolución, con el token de esa vista y ningún otro. NO lleva el alias ni la carátula (R1)."""
    if aud.get("hora") is None:
        return None
    ini = datetime.combine(aud["fecha"], aud["hora"], tzinfo=politicas.TZ)
    fin = ini + timedelta(hours=1)
    asunto = titulo(iue)
    lugar = _limpio(f"{juzgado}, {direccion}" if juzgado and direccion else (juzgado or ""))
    desc = descripcion(aud, enlace)
    g = {"action": "TEMPLATE", "text": asunto,
         "dates": "/".join(_en_utc(aud["fecha"], aud["hora"])), "details": desc}
    o = {"path": "/calendar/action/compose", "rru": "addevent", "subject": asunto,
         "startdt": ini.isoformat(), "enddt": fin.isoformat(), "body": desc}
    if lugar:
        g["location"] = lugar
        o["location"] = lugar
    return {"google": "https://calendar.google.com/calendar/render?" + urlencode(g),
            "outlook": "https://outlook.live.com/calendar/0/deeplink/compose?" + urlencode(o)}


def _limpio(t):
    return " ".join("".join(c if ord(c) >= 32 and ord(c) != 127 else " " for c in t).split())


def _esc(t):
    # El retorno de carro y los demás controles C0 se sacan, no se escapan: un CR crudo en el SUMMARY puede leerse como un salto de línea y abrir una
    # propiedad nueva (`X-EVIL:`) en el calendario de la persona.
    t = "".join(c for c in t if c in "\n" or ord(c) >= 32 and ord(c) != 127)
    return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
