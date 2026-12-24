#!/usr/bin/env python3
"""
El cuadre de avisos: lo que el worker detectó contra lo que salió.

Es la primera de las cosas graves: que un aviso no llegue. Se calcula de nuevo desde la base, sin usar el camino que
encola, así una falla del worker o del sender no puede esconderse detrás de su propio conteo.

**Detectado** es un movimiento nuevo (no histórico) de un expediente, para cada suscripción activa anterior al
movimiento cuyo nivel lo avisa, y cada destino suyo verificado antes del movimiento y no bloqueado. Para cada uno tiene que
haber un envío de ese día (la agrupación diaria hace que muchos movimientos den un solo envío).

Dos problemas, y el vigía avisa los dos al Telegram de alertas:
- Sin encolar: un detectado sin envío de ese día.
- Sin salir: un envío `fallido`, o `pendiente`/`reintentar`/`enviando` de un día anterior al de hoy. Y lo mismo para los
  avisos de edictos (`edictos_avisos`, por el día de `creado_at`), menos el fin sin coincidencias de un expediente
  seguido, que se cierra como `fallido` a propósito y no se manda.

Nada de nadie en lo que se avisa: solo cuántos y de qué día. Para mirar cuáles: `python -m cuadre_avisos`, que lista los
números internos de suscripción y de envío.
"""

import argparse
import os
import sys
from datetime import datetime, timedelta

import fechas
import politicas
from sender.edictos import NO_SE_MANDA_SIN_COINCIDENCIAS_IUE
from worker import reglas

# Un movimiento recién visto todavía puede estar en la transacción que lo encola.
GRACIA = timedelta(minutes=10)
# Cuánto hacia atrás mira el vigía: el día de hoy y el de ayer enteros.
VENTANA_DIAS = 1

TEXTO_ALARMA = "Expe: {que}. Mirá `python -m cuadre_avisos` en el servidor."


def _detectados(conn, desde, hasta):
    """[(suscripcion_id, destino_id, dia, tiene_envio, estado_del_envio)] de los movimientos vistos en [desde, hasta)."""
    filas = conn.execute(
        """
        select s.id, d.id, (m.visto_at at time zone %s)::date as dia, m.tipo, s.nivel
          from movimientos m
          join suscripciones s on s.expediente_id = m.expediente_id
          join destinos d on d.usuario_id = s.usuario_id
         where not m.historico
           and m.visto_at >= %s and m.visto_at < %s
           and s.activa
           and s.optin_at < m.visto_at
           and d.verificado_at is not null and d.verificado_at < m.visto_at
           and (d.bloqueado_at is null or d.bloqueado_at > m.visto_at)
        """, (str(politicas.TZ), desde, hasta)).fetchall()
    esperados = {(sus, dest, dia) for sus, dest, dia, tipo, nivel in filas if reglas.avisa(tipo, nivel)}
    salida = []
    for sus, dest, dia in sorted(esperados):
        envio = conn.execute(
            "select estado from envios where suscripcion_id = %s and destino_id = %s and fecha_lote = %s"
            " and motivo not in " + politicas.MOTIVOS_EXENTOS_SQL + " order by id limit 1", (sus, dest, dia)).fetchone()
        salida.append((sus, dest, dia, envio is not None, envio[0] if envio else None))
    return salida


def _trabados(conn, desde_dia, hoy):
    """[(envio_id, dia, estado)] de los envíos que no salieron: fallidos, o sin salir desde antes de hoy."""
    return conn.execute(
        """
        select id, fecha_lote, estado from envios
         where fecha_lote >= %s
           and (estado = 'fallido' or (estado in ('pendiente', 'reintentar', 'enviando') and fecha_lote < %s))
         order by id
        """, (desde_dia, hoy)).fetchall()


def _edictos_trabados(conn, desde_dia, hoy):
    """[(aviso_id, dia, estado)] de los avisos de edictos que no salieron, con el mismo criterio que `_trabados`."""
    return conn.execute(
        """
        select id, dia, estado from (
            select id, (creado_at at time zone %s)::date as dia, estado, error from edictos_avisos) a
         where dia >= %s
           and ((estado = 'fallido' and error is distinct from %s)
                or (estado in ('pendiente', 'reintentar', 'enviando') and dia < %s))
         order by id
        """, (str(politicas.TZ), desde_dia, NO_SE_MANDA_SIN_COINCIDENCIAS_IUE, hoy)).fetchall()


def cuadre(conn, ahora, dias=VENTANA_DIAS):
    """Lo que el vigía necesita: {"sin_encolar": [...], "trabados": [...], "edictos_trabados": [...]} de hoy y los
    `dias` anteriores."""
    hoy = ahora.astimezone(politicas.TZ).date()
    desde_dia = hoy - timedelta(days=dias)
    desde = datetime.combine(desde_dia, datetime.min.time(), politicas.TZ)
    detectados = _detectados(conn, desde, ahora - GRACIA)
    return {"sin_encolar": [(s, d, dia) for s, d, dia, hay, _ in detectados if not hay],
            "trabados": _trabados(conn, desde_dia, hoy),
            "edictos_trabados": _edictos_trabados(conn, desde_dia, hoy)}


def del_dia(conn, dia):
    """(detectados, enviados) de un día entero: lo que suma el resumen de las 8."""
    desde = datetime.combine(dia, datetime.min.time(), politicas.TZ)
    detectados = _detectados(conn, desde, desde + timedelta(days=1))
    return len(detectados), sum(1 for *_, estado in detectados if estado == "enviado")


def _claves(resultado):
    return ({f"f:{s}:{d}:{dia}" for s, d, dia in resultado["sin_encolar"]}
            | {f"e:{envio}" for envio, *_ in resultado["trabados"]}
            | {f"a:{aviso}" for aviso, *_ in resultado.get("edictos_trabados", [])})


def mensaje(resultado):
    """El texto de la alarma, o None. Puro."""
    partes = []
    n = len(resultado["sin_encolar"])
    if n:
        dias = [fechas.dia_y_mes(dia) for dia in sorted({dia for *_, dia in resultado["sin_encolar"]})]
        partes.append(f"{n} aviso{'s' if n != 1 else ''} detectado{'s' if n != 1 else ''} sin encolar ({', '.join(dias)})")
    m = len(resultado["trabados"])
    if m:
        partes.append(f"{m} envío{'s' if m != 1 else ''} sin salir (fallido{'s' if m != 1 else ''} o trabado{'s' if m != 1 else ''} desde un día anterior)")
    k = len(resultado.get("edictos_trabados", []))
    if k:
        partes.append(f"{k} aviso{'s' if k != 1 else ''} de edictos sin salir (fallido{'s' if k != 1 else ''} o trabado{'s' if k != 1 else ''} desde un día anterior)")
    return TEXTO_ALARMA.format(que=" y ".join(partes)) if partes else None


def paso(estado, resultado):
    """(estado nuevo, mensaje o None). Avisa una vez por problema: solo si aparece uno que no se avisó."""
    estado = dict(estado)
    claves = _claves(resultado)
    avisadas = set(estado.get("cuadre_avisadas", []))
    estado["cuadre_avisadas"] = sorted(claves & avisadas)
    if not claves - avisadas:
        return estado, None
    estado["cuadre_avisadas"] = sorted(claves)
    return estado, mensaje(resultado)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dias", type=int, default=VENTANA_DIAS, help="cuántos días antes de hoy mirar")
    args = ap.parse_args(argv)
    import psycopg
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        r = cuadre(conn, datetime.now(politicas.TZ), args.dias)
    print(f"sin encolar: {len(r['sin_encolar'])}")
    for s, d, dia in r["sin_encolar"]:
        print(f"  suscripción {s}, destino {d}, día {dia}")
    print(f"sin salir: {len(r['trabados'])}")
    for envio, dia, estado in r["trabados"]:
        print(f"  envío {envio}, día {dia}, {estado}")
    print(f"avisos de edictos sin salir: {len(r['edictos_trabados'])}")
    for aviso, dia, estado in r["edictos_trabados"]:
        print(f"  aviso de edicto {aviso}, día {dia}, {estado}")
    return 1 if r["sin_encolar"] or r["trabados"] or r["edictos_trabados"] else 0


if __name__ == "__main__":
    sys.exit(main())
