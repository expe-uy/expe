"""La actividad de las personas, y el parte de la noche que la cuenta.

De cada cuenta se guarda un solo dato: el último día en que hizo algo por su cuenta (un mensaje o un botón en el bot, o abrir
una página con su enlace). Sin hora y sin historia: se pisa. El parte suma por día y manda solo números al chat de alertas.

Uso (lo corre el timer `expe-actividad` a las 23:50):
    DATABASE_URL=postgresql:///expe python -m actividad
"""
import argparse
import logging
import os
import sys
from datetime import date, datetime, timedelta

import alertas
import errores
import fechas
import maquina
import metricas
import politicas

log = logging.getLogger(__name__)

NUEVOS = "actividad_nuevos"
NUEVOS_TELEGRAM = "actividad_nuevos_telegram"
NUEVOS_WEB = "actividad_nuevos_web"
ACTIVOS = "actividad_activos"
VOLVIERON = "actividad_volvieron"
ACTIVOS_7_DIAS = "actividad_activos_7_dias"
CON_SUSCRIPCION = "actividad_con_suscripcion"
FALLOS = "actividad_fallos_al_anotar"


def hoy():
    return datetime.now(politicas.TZ).date()


def anotar(conn, usuario_id, dia=None):
    """Pone el día de hoy como el último con actividad de esa cuenta. Nunca frena a quien la llama: un fallo se cuenta y
    se loguea sin datos de nadie, y la respuesta sale igual. Solo escribe si el día cambió."""
    if usuario_id is None:
        return
    dia = dia or hoy()
    try:
        with conn.transaction():
            conn.execute("update usuarios set ultima_actividad_dia = %s "
                         "where id = %s and ultima_actividad_dia is distinct from %s", (dia, usuario_id, dia))
    except Exception as e:
        errores.loguear(log, "actividad: no se pudo anotar el día", e)
        try:
            with conn.transaction():
                metricas.contar(conn, dia, FALLOS)
        except Exception:
            pass


def contar(conn, dia):
    """Los números del parte, para un día. Nada que no sea un conteo."""
    zona = str(politicas.TZ)
    fila = conn.execute(
        """
        select
          count(*) filter (where (u.creado_at at time zone %(zona)s)::date = %(dia)s),
          count(*) filter (where (u.creado_at at time zone %(zona)s)::date = %(dia)s
                             and exists (select from destinos d where d.usuario_id = u.id and d.tipo = 'telegram')),
          count(*) filter (where u.ultima_actividad_dia = %(dia)s),
          count(*) filter (where u.ultima_actividad_dia = %(dia)s and (u.creado_at at time zone %(zona)s)::date < %(dia)s),
          count(*) filter (where u.ultima_actividad_dia between %(desde)s and %(dia)s),
          count(*) filter (where exists (select from suscripciones s where s.usuario_id = u.id and s.activa))
        from usuarios u
        """,
        {"zona": zona, "dia": dia, "desde": dia - timedelta(days=6)}).fetchone()
    nuevos, nuevos_tg, activos, volvieron, activos_7, con_sus = fila
    return {NUEVOS: nuevos, NUEVOS_TELEGRAM: nuevos_tg, NUEVOS_WEB: nuevos - nuevos_tg, ACTIVOS: activos,
            VOLVIERON: volvieron, ACTIVOS_7_DIAS: activos_7, CON_SUSCRIPCION: con_sus}


def texto(datos, dia, primera=False):
    """El mensaje: etiquetas fijas y números."""
    lineas = [f"Actividad del {fechas.corta(dia)}",
              f"Nuevos hoy: {datos[NUEVOS]} ({datos[NUEVOS_TELEGRAM]} por Telegram, {datos[NUEVOS_WEB]} por la web)",
              f"Activos hoy: {datos[ACTIVOS]}",
              f"Volvieron hoy: {datos[VOLVIERON]}",
              f"Activos en los últimos 7 días: {datos[ACTIVOS_7_DIAS]}",
              f"Con al menos un expediente seguido: {datos[CON_SUSCRIPCION]}"]
    if primera:
        lineas.append("Primera noche: la actividad se cuenta desde el despliegue de hoy, así que «volvieron» da bajo.")
    return "\n".join(lineas)


def dia_del_parte(ahora=None):
    """El día que cuenta el parte: hoy, o ayer si corre antes del mediodía (la corrida perdida que el timer recupera al arrancar)."""
    ahora = ahora or datetime.now(politicas.TZ)
    return ahora.date() if ahora.hour >= 12 else ahora.date() - timedelta(days=1)


def correr(conn, dia=None, avisar=alertas.avisar):
    dia = dia or dia_del_parte()
    primera = not conn.execute("select exists (select from metricas_diarias where clave = %s and fecha < %s)",
                               (ACTIVOS, dia)).fetchone()[0]
    datos = contar(conn, dia)
    for clave, valor in datos.items():
        metricas.maximo(conn, dia, clave, valor)
    aviso = avisar(texto(datos, dia, primera))
    return {"salio": bool(getattr(aviso, "salio", aviso)), **datos}


def main():
    ap = argparse.ArgumentParser(description="El parte de la noche: usuarios nuevos y activos del día.")
    ap.add_argument("--dia", help="AAAA-MM-DD; por defecto, hoy (o ayer, antes del mediodía)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    codigo = maquina.exigir_instancia()
    if codigo:
        return codigo
    if not os.environ.get("DATABASE_URL"):
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    import psycopg
    dia = date.fromisoformat(args.dia) if args.dia else None
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        total = correr(conn, dia)
    log.info("listo: %s", total)
    return 0 if total["salio"] else 1


if __name__ == "__main__":
    sys.exit(main())
