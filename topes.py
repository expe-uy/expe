"""
Topes por hora contra la automatización.

Cuentan las consultas al Poder Judicial que inicia una persona: el alta web ya
verificada, un número de expediente en el bot y las lecturas en vivo. El worker
va aparte, porque tiene su propia cadencia y no lo dispara nadie.

Las claves:

- `consultas_pj`, para todo el sistema. Es lo único que hace visible un
  programa repartido en muchas cuentas, y solo lo hace visible: no lo impide.
- `consultas_pj:usuario:<id>`, para el número de expediente en el bot. Es lo
  único que frena a una sola cuenta recorriendo números: el tope de 3
  frena altas, no consultas.
- `mails_verificacion` y `mails_renovacion`, los mails que dispara la web sin
  cuenta de por medio. Son los que sirven para bombardear casillas ajenas.
- Más: los topes por conexión (ip) y los de la búsqueda sin cuenta, los de la búsqueda por
  nombre por día (por cuenta y globales) y los de cada edicto (`edicto:*`). Cada uno vive
  con su función `permitir_*` o `consumir_*` más abajo.

Los números son para enterarse, no para proteger. Viven en `politicas.py`, y el
resumen diario dice el pico de cada día aunque no se alcancen: si nadie llega
ni cerca, se bajan.

Cuentan cuántas veces, nunca qué se buscó. Ninguna función de acá recibe la
IUE, a propósito: un registro de qué números pidió cada cuenta sería la lista
que este módulo existe para no dejar armar a otros. Las filas
se borran pasadas `politicas.HORAS_RETENCION_TOPES`.
"""

import hashlib
import ipaddress
import logging
from datetime import datetime, timedelta

import metricas
import politicas

log = logging.getLogger("topes")

GLOBAL = "consultas_pj"
_POR_USUARIO = "consultas_pj:usuario:"

BLOQUEO_USUARIO = "usuario"
BLOQUEO_GLOBAL = "global"

# Dos cupos separados: una búsqueda de edictos por nombre no puede dejar sin búsqueda de expediente a quien busca el suyo.
EXPEDIENTE = "expediente"
EDICTOS = "edictos"
SIN_CUENTA_EXPEDIENTE = "consultas_pj:sin_cuenta:expediente"
SIN_CUENTA_EDICTOS = "consultas_pj:sin_cuenta:edictos"
BUSQUEDA_NOMBRE_DIA = "busqueda_nombre:dia"
_BUSQUEDA_NOMBRE_IP = "busqueda_nombre:ip:"
_POR_IP = "consultas_pj:ip:"
BLOQUEO_IP = "ip"
BLOQUEO_SIN_CUENTA = "sin_cuenta"

MAILS_VERIFICACION = "mails_verificacion"
MAILS_RENOVACION = "mails_renovacion"


def _hora(ahora):
    return ahora.astimezone(politicas.TZ).replace(minute=0, second=0,
                                                  microsecond=0)


def consumir(conn, clave, maximo, ahora=None):
    """Suma uno a la hora en curso y dice si todavía está dentro del máximo.

    Suma aunque ya se haya pasado: lo que queda afuera también es un intento,
    y el pico del resumen tiene que mostrarlo.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    fila = conn.execute(
        """
        insert into topes_por_hora (clave, hora, valor) values (%s, %s, 1)
        on conflict (clave, hora) do update
           set valor = topes_por_hora.valor + 1
        returning valor
        """,
        (clave, _hora(ahora)),
    ).fetchone()
    return fila[0] <= maximo


def permitir_consulta(conn, usuario_id=None, ahora=None):
    """None si se puede consultar al PJ; si no, qué tope se alcanzó.

    Con `usuario_id` se mira primero el tope de esa cuenta, y si lo pasó NO se
    gasta el global: una sola cuenta insistiendo no puede dejar sin consultas
    a todas las demás.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    if usuario_id is not None and not consumir(
            conn, f"{_POR_USUARIO}{usuario_id}",
            politicas.MAX_CONSULTAS_IUE_USUARIO_HORA, ahora):
        metricas.contar(conn, ahora.date(), metricas.TOPE_CONSULTAS_USUARIO)
        return BLOQUEO_USUARIO
    if not consumir(conn, GLOBAL, politicas.MAX_CONSULTAS_PJ_HORA, ahora):
        metricas.contar(conn, ahora.date(), metricas.TOPE_CONSULTAS_GLOBAL)
        return BLOQUEO_GLOBAL
    metricas.contar(conn, ahora.date(), metricas.CONSULTAS_DE_PERSONAS)
    return None


def _cupo(tipo):
    """(clave, máximo por hora) del cupo sin cuenta de ese tipo. Un tipo desconocido es un error de quien llama, no un cupo nuevo."""
    if tipo == EXPEDIENTE:
        return SIN_CUENTA_EXPEDIENTE, politicas.MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA
    if tipo == EDICTOS:
        return SIN_CUENTA_EDICTOS, politicas.MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA
    raise ValueError(f"tipo de cupo desconocido: {tipo!r}")


def _red_de_la_conexion(ip):
    """La IP tal como cuenta para el tope: IPv4 tal cual; IPv6, su bloque /64.

    Una conexión doméstica o un servidor recibe un /64 entero, así que contar la dirección completa dejaría el tope por IP sin efecto con IPv6: quien
    tiene un /64 tiene 2^64 direcciones. Una dirección IPv4 metida en IPv6 (`::ffff:192.0.2.4`) cuenta como la IPv4. Lo que no es una dirección
    (`?`, vacío) queda como vino: sigue siendo una sola clave, y es la peor para quien la usa.
    """
    try:
        d = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if d.version == 6:
        if d.ipv4_mapped:
            return str(d.ipv4_mapped)
        return str(ipaddress.ip_network(f"{d}/64", strict=False))
    return str(d)


def huella_ip(ip, ahora=None):
    """Una huella de la IP para el tope por IP: el día va adentro, así no se puede seguir a la misma IP de un día al otro.

    IPv6 va por bloque /64: ver `_red_de_la_conexion`.

    No es anonimato: el espacio de IPv4 es chico y alguien con la base puede recorrerlo. Lo que sí hace es que no
    quede la IP en claro, que la fila se vaya con los demás contadores y que no se pueda unir un día con otro.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    return hashlib.sha256(f"{_dia(ahora).toordinal()}|{_red_de_la_conexion(ip)}".encode()).hexdigest()[:20]


def permitir_consulta_sin_cuenta(conn, huella, tipo, ahora=None):
    """None si una persona SIN CUENTA puede consultar al PJ; si no, qué tope se alcanzó.

    `tipo` (EXPEDIENTE o EDICTOS) elige el cupo: son dos, y NO se prestan nada.

    Primero el tope de la IP, y si lo pasó NO se gasta el cupo de todos: una IP insistiendo no puede dejar sin búsqueda a
    los demás anónimos. Y no toca `GLOBAL`: el cupo es propio, para que el bot y la gente con cuenta no se queden sin
    consulta por lo que hacen los que todavía no dejaron un correo. Cuenta cuántas veces, nunca qué se buscó.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    clave, maximo = _cupo(tipo)
    if not consumir(conn, f"{_POR_IP}{huella}",
                    politicas.MAX_CONSULTAS_SIN_CUENTA_IP_HORA, ahora):
        metricas.contar(conn, ahora.date(), metricas.TOPE_SIN_CUENTA_IP)
        return BLOQUEO_IP
    if not consumir(conn, clave, maximo, ahora):
        metricas.contar(conn, ahora.date(), metricas.TOPE_SIN_CUENTA)
        return BLOQUEO_SIN_CUENTA
    metricas.contar(conn, ahora.date(), metricas.CONSULTAS_SIN_CUENTA)
    return None


def _valor_de_la_hora(conn, clave, ahora):
    consulta = "select valor from topes_por_hora where clave = %s and hora = %s"
    fila = conn.execute(consulta, (clave, _hora(ahora))).fetchone()
    return fila[0] if fila else 0


def mirar_consulta_sin_cuenta(conn, huella, tipo, ahora=None):
    """Como `permitir_consulta_sin_cuenta` pero SIN GASTAR: None si todavía puede consultar, o qué tope se alcanzó.

    Es el patrón mirar/gastar: con el Poder Judicial caído, la persona no pierde un lugar de la hora ni sube la métrica de
    consultas. Quien gasta es `gastar_consulta_sin_cuenta`, y lo llama la ruta DESPUÉS de que el PJ contestó. Entre mirar y gastar hay una
    ventana (dos búsquedas a la vez pueden pasar las dos): el tope se pasa por una o dos, y lo que acota el tráfico real sigue siendo el
    cupo, que se gasta en cada respuesta.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    clave, maximo = _cupo(tipo)
    if _valor_de_la_hora(conn, f"{_POR_IP}{huella}", ahora) >= politicas.MAX_CONSULTAS_SIN_CUENTA_IP_HORA:
        metricas.contar(conn, ahora.date(), metricas.TOPE_SIN_CUENTA_IP)
        return BLOQUEO_IP
    if _valor_de_la_hora(conn, clave, ahora) >= maximo:
        metricas.contar(conn, ahora.date(), metricas.TOPE_SIN_CUENTA)
        return BLOQUEO_SIN_CUENTA
    return None


def gastar_consulta_sin_cuenta(conn, huella, tipo, ahora=None):
    """Anota una consulta sin cuenta consumida: los dos topes y la métrica. La ruta la llama cuando el PJ contestó."""
    ahora = ahora or datetime.now(politicas.TZ)
    clave, maximo = _cupo(tipo)
    consumir(conn, f"{_POR_IP}{huella}", politicas.MAX_CONSULTAS_SIN_CUENTA_IP_HORA, ahora)
    consumir(conn, clave, maximo, ahora)
    metricas.contar(conn, ahora.date(), metricas.CONSULTAS_SIN_CUENTA)


def _sumar_del_dia(conn, clave, ahora):
    """Suma uno al día y devuelve el valor: lo que `consumir` no deja ver, y hace falta para saber CUÁNDO se cruzó el número de aviso."""
    return conn.execute(
        """
        insert into topes_por_hora (clave, hora, valor) values (%s, %s, 1)
        on conflict (clave, hora) do update
           set valor = topes_por_hora.valor + 1
        returning valor
        """,
        (clave, _dia(ahora)),
    ).fetchone()[0]


def permitir_busqueda_nombre_ip_dia(conn, huella, ahora=None):
    """True si esta CONEXIÓN (IP o bloque /64) todavía puede buscar un nombre hoy: 3 por día.

    El tope por hora de la IP deja pasar tres por hora, y un día tiene veinticuatro: una conexión podría revisar 72 nombres. Este es el que
    cierra esa cuenta para el nombre, que es lo que R8 cuida. La huella ya lleva el día adentro. Cuenta cuántas veces, nunca qué se buscó.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    if consumir(conn, f"{_BUSQUEDA_NOMBRE_IP}{huella}",
                politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_IP_DIA, _dia(ahora)):
        return True
    metricas.contar(conn, ahora.date(), metricas.TOPE_BUSQUEDA_NOMBRE_IP_DIA)
    return False


_CONTACTO_IP = "contacto:ip:"
CONTACTO_DIA = "contacto:dia"


def permitir_contacto_ip_dia(conn, huella, ahora=None):
    """True si esta CONEXIÓN todavía puede mandar un mensaje por el formulario de contacto hoy. Cuenta cuántos, nunca qué decían."""
    ahora = ahora or datetime.now(politicas.TZ)
    return consumir(conn, f"{_CONTACTO_IP}{huella}", politicas.MAX_CONTACTOS_IP_DIA, _dia(ahora))


def permitir_contacto_dia(conn, ahora=None):
    """True si el formulario de contacto todavía puede recibir otro mensaje hoy, de todas las conexiones juntas."""
    ahora = ahora or datetime.now(politicas.TZ)
    return consumir(conn, CONTACTO_DIA, politicas.MAX_CONTACTOS_DIA, _dia(ahora))


def devolver_busqueda_nombre_ip_dia(conn, huella, ahora=None):
    """Le devuelve a esta conexión el nombre del día que acaba de gastar. Sólo para el choque contra el cupo de la hora de todo el sistema: ahí la persona
    recibe «Ahora no podemos buscar» y NO se buscó nada, así que el contador no puede decir que sí. Nunca baja de cero."""
    ahora = ahora or datetime.now(politicas.TZ)
    conn.execute("update topes_por_hora set valor = greatest(valor - 1, 0) where clave = %s and hora = %s",
                 (f"{_BUSQUEDA_NOMBRE_IP}{huella}", _dia(ahora)))


def _avisar_techo(valor):
    """El aviso crítico del día. Nunca rompe la búsqueda: sin canal o con el canal caído, queda el log y la métrica."""
    import alertas
    try:
        alertas.avisar(
            f"Búsquedas por nombre sin cuenta: hoy se llegó a {valor}, el número de aviso. Se siguen atendiendo hasta "
            f"{politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA}; después se cortan. Puede ser uso real o alguien recorriendo nombres.")
    except Exception as e:
        log.warning("topes: no se pudo mandar el aviso del techo: %s", type(e).__name__)


def permitir_busqueda_nombre_dia(conn, ahora=None, avisar=None):
    """True si todavía se puede buscar un NOMBRE sin cuenta hoy: un tope GLOBAL por día, que no mira la cuenta ni la IP.

    Es el invariante del rastreo: los topes por IP y el cupo por hora se evaden con más conexiones; este acota la cosecha de nombres del día
    entero para todo el sistema. Cuenta cuántas veces, nunca qué se buscó. Va DESPUÉS de los otros dos, así una búsqueda que ya cortaron no lo gasta.

    Dos números: `MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA` AVISA (un aviso crítico, UNA vez por día: el que cruza justo el número) y
    `MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA` CORTA. Sin el aviso, una cosecha que llegue al tope dejaría sin búsqueda a todos sin que
    nadie se entere. `avisar` se inyecta para probarlo.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    valor = _sumar_del_dia(conn, BUSQUEDA_NOMBRE_DIA, ahora)
    if valor > politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA:
        metricas.contar(conn, ahora.date(), metricas.TOPE_BUSQUEDA_NOMBRE_DIA)
        return False
    # Al pasar el umbral del día, o llegar al techo, salta una ALERTA: las filas de las últimas 48 horas del registro corto pasan a conservarse 90 días.
    # El techo ya tiene su propio aviso crítico (abajo): la alerta no manda un segundo.
    if valor == politicas.MODO_REGISTRO_BUSQUEDAS_DIA:
        import registro_busquedas
        registro_busquedas.alertar(conn, ahora, registro_busquedas.ALERTA_UMBRAL_DIA, avisar)
    if valor == politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA:
        import registro_busquedas
        registro_busquedas.alertar(conn, ahora, registro_busquedas.ALERTA_TECHO, lambda mensaje: None)
        metricas.contar(conn, ahora.date(), metricas.BUSQUEDA_NOMBRE_TECHO_AVISADO)
        (avisar or _avisar_techo)(valor)
    return True


def permitir_mail(conn, clave, maximo, metrica, ahora=None):
    """True si todavía se puede mandar ese mail esta hora; si no, lo cuenta."""
    ahora = ahora or datetime.now(politicas.TZ)
    if consumir(conn, clave, maximo, ahora):
        return True
    metricas.contar(conn, ahora.date(), metrica)
    return False


def _claves_de_reenvio(email, ahora):
    """La dirección nunca queda en claro, y el día va adentro de la huella, como en `huella_ip`."""
    huella = hashlib.sha256(f"{_dia(ahora).toordinal()}|{email.strip().lower()}".encode()).hexdigest()[:20]
    return f"reenvio:dia:{huella}", f"reenvio:ultimo:{huella}"


PRONTO = "pronto"
DEL_DIA = "dia"


def permitir_reenvio(conn, email, ahora=None):
    """None si se puede volver a mandar el correo de confirmación (y lo anota); si no, `PRONTO` o `DEL_DIA`."""
    ahora = ahora or datetime.now(politicas.TZ)
    del_dia, ultimo = _claves_de_reenvio(email, ahora)
    if conn.execute("select 1 from topes_por_hora where clave = %s and hora > %s limit 1",
                    (ultimo, ahora - timedelta(minutes=politicas.MINUTOS_ENTRE_REENVIOS))).fetchone():
        return PRONTO
    if not consumir(conn, del_dia, politicas.MAX_REENVIOS_VERIFICACION_DIA, _dia(ahora)):
        return DEL_DIA
    conn.execute("insert into topes_por_hora (clave, hora, valor) values (%s, %s, 1) on conflict (clave, hora) do nothing",
                 (ultimo, ahora))
    return None


def devolver_reenvio(conn, email, ahora):
    """El correo no salió: ese intento no cuenta."""
    del_dia, ultimo = _claves_de_reenvio(email, ahora)
    conn.execute("delete from topes_por_hora where clave = %s and hora = %s", (ultimo, ahora))
    conn.execute("update topes_por_hora set valor = valor - 1 where valor > 0 and clave = %s and hora = %s",
                 (del_dia, _hora(_dia(ahora))))


# Los límites de la página del resultado de edictos (R8, extensión). Se cuentan
# POR AVISO y no por token: hay un token por aviso, y copiar el token a otra tabla
# sería guardar la credencial en un segundo lugar. Solo cuántas veces, sin qué se
# consultó ni qué número de expediente.
EDICTO_PREGUNTAS = "edicto:preguntas:"
EDICTO_PDF = "edicto:pdf:"
EDICTO_CONTINUACIONES = "edicto:continuaciones:"


def _dia(ahora):
    return ahora.astimezone(politicas.TZ).replace(hour=0, minute=0, second=0,
                                                  microsecond=0)


def permitir_pregunta_edicto(conn, aviso_id, ahora=None):
    """True si la página todavía puede consultar al Poder Judicial esta hora.

    Una pregunta es un botón apretado: el juzgado, o dónde
    más se publicó. Se cuentan preguntas y no aperturas de la página, porque
    lo que la persona hace es preguntar, una cosa por vez.

    Mirar no gasta: si gastara al mirar, con el Poder Judicial lento le
    cobraría una de las preguntas de la hora a alguien que terminó viendo
    «no pudimos consultar». Quien gasta es
    `gastar_pregunta_edicto`, y lo llama la página **después** de que la
    consulta volvió con algo.

    Lo que esa separación abre, y va escrito: entre mirar y gastar hay una
    ventana, así que dos preguntas a la vez pueden pasar las dos. Con doce por
    hora y una persona, no cambia nada; y lo que de verdad acota los pedidos al
    Poder Judicial es el tope global, que sigue gastando al mirar.
    """
    ahora = ahora or datetime.now(politicas.TZ)
    fila = conn.execute(
        "select valor from topes_por_hora where clave = %s and hora = %s",
        (f"{EDICTO_PREGUNTAS}{aviso_id}", _hora(ahora))).fetchone()
    return (fila[0] if fila else 0) < politicas.MAX_PREGUNTAS_EDICTO_HORA


def permitir_continuacion_edicto(conn, aviso_id, ahora=None):
    """Las continuaciones (`sigue=1`) de un aviso no son ilimitadas. Una pregunta recorre todos los edictos del aviso con un pedido por edicto y no gasta una pregunta por cada uno;
    pero el cliente decide mandar `sigue=1`, así que tiene un techo por aviso y por hora (`MAX_CONSULTAS_PJ_HORA`, el mismo que acota lo que pide una persona). Suma aunque pase: lo que queda
    afuera también es un intento. Cuenta cuántas veces, nunca qué se preguntó."""
    ahora = ahora or datetime.now(politicas.TZ)
    return consumir(conn, f"{EDICTO_CONTINUACIONES}{aviso_id}", politicas.MAX_CONSULTAS_PJ_HORA, ahora)


def gastar_pregunta_edicto(conn, aviso_id, ahora=None):
    """Anota una pregunta consumida. La página la llama cuando el Poder Judicial
    contestó, que es lo que la persona efectivamente vio."""
    ahora = ahora or datetime.now(politicas.TZ)
    return consumir(conn, f"{EDICTO_PREGUNTAS}{aviso_id}",
                    politicas.MAX_PREGUNTAS_EDICTO_HORA, ahora)


def permitir_pdf_edicto(conn, aviso_id, ahora=None):
    """True si todavía se puede bajar el PDF del edicto hoy. La fila lleva el
    comienzo del día en la columna de la hora: el mismo upsert, otro corte."""
    ahora = ahora or datetime.now(politicas.TZ)
    return consumir(conn, f"{EDICTO_PDF}{aviso_id}", politicas.MAX_PDF_EDICTO_DIA,
                    _dia(ahora))


def proxima_hora(ahora):
    """Desde qué hora se vuelve a consultar: el límite es por hora fija."""
    return _hora(ahora) + timedelta(hours=1)


def picos_del_dia(conn, dia):
    """La hora con más consultas del día, para todo el sistema y para la cuenta
    que más pidió. Sin decir cuál cuenta: es un número, no una persona."""
    desde = datetime(dia.year, dia.month, dia.day, tzinfo=politicas.TZ)
    fila = conn.execute(
        """
        select coalesce(max(valor) filter (where clave = %s), 0),
               coalesce(max(valor) filter (where starts_with(clave, %s)), 0),
               coalesce(max(valor) filter (where clave = %s), 0),
               coalesce(max(valor) filter (where clave = %s), 0)
          from topes_por_hora
         where hora >= %s and hora < %s
        """,
        (GLOBAL, _POR_USUARIO, MAILS_VERIFICACION, MAILS_RENOVACION, desde,
         desde + timedelta(days=1)),
    ).fetchone()
    return {"global": fila[0], "por_usuario": fila[1],
            "mails_verificacion": fila[2], "mails_renovacion": fila[3]}


def barrer(conn, ahora=None):
    ahora = ahora or datetime.now(politicas.TZ)
    corte = ahora - timedelta(hours=politicas.HORAS_RETENCION_TOPES)
    return conn.execute("delete from topes_por_hora where hora < %s",
                        (corte,)).rowcount
