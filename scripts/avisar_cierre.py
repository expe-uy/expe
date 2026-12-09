#!/usr/bin/env python3
"""
Avisa a todas las cuentas activas: que expe cierra, o que cambian los términos.

Por qué existe. La FAQ promete que, si expe se apaga, la gente se entera por el
mismo canal donde recibía los avisos, y este es el script que la cumple.

Se corre a mano, nunca desde un timer, y el texto lo aprueba quien opera expe al
usarlo: se pasa con `--texto-archivo`, no está escrito acá, porque lo que se le
dice a todos los usuarios de una vez es lo último que se decide de antemano.

QUIÉN RECIBE: cada destino verificado y no bloqueado, de Telegram o de correo,
cuya cuenta tenga al menos una suscripción activa, o un seguimiento de edictos
que no sea una búsqueda suelta. Una cuenta dada de baja —sin nada activo— no
recibe nada: avisarle a quien ya se fue es escribirle sin que lo haya pedido.

POR CORREO sale el texto de `--texto-archivo`, con el asunto de `--asunto` (lo
aprueba la misma persona) y la firma de siempre, que la pone el guion.

EL CAMBIO DE TÉRMINOS (`--cambio-de-terminos`) lleva el texto de `textos.TERMINOS_AVISO_CAMBIO`, con la fecha de hoy más
`politicas.DIAS_DE_AVISO_DE_TERMINOS`. Al enviarlo anota el día en `metricas_diarias`, y la web muestra los términos
nuevos recién desde esa fecha: sin aviso no rigen. Sale una sola vez: con el día anotado no vuelve a mandar.
Va por Telegram y por correo (el correo, con `textos.TERMINOS_CORREO_*`); el día se anota solo si en cada canal con destinatarios salió al menos uno.

`--solo-a <dirección>` prueba el correo contra una sola dirección: no abre la
base, no lee ni toca ninguna cuenta y no usa Telegram. También pide `--enviar`.

`--en-seco` cuenta los destinatarios y no manda ni una línea. Es el modo
por defecto: hay que pedir `--enviar` a propósito.

Lo que queda en el registro son conteos: cuántos salieron, cuántos fallaron
y cuántos destinos se bloquearon. Nunca un chat, una dirección, un texto ni un
nombre.

Uso:
    DATABASE_URL=... python3 scripts/avisar_cierre.py \\
        --texto-archivo aviso.txt --asunto "..."
    DATABASE_URL=... TELEGRAM_TOKEN=... REMITENTE=... python3 scripts/avisar_cierre.py \\
        --texto-archivo aviso.txt --asunto "..." --enviar
    REMITENTE=... python3 scripts/avisar_cierre.py \\
        --texto-archivo prueba.txt --asunto "..." --solo-a success@simulator.amazonses.com --enviar
    DATABASE_URL=... TELEGRAM_TOKEN=... REMITENTE=... python3 scripts/avisar_cierre.py \\
        --cambio-de-terminos --enviar
"""
import argparse
import logging
import os
import re
import sys
import time
from datetime import timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import direcciones  # noqa: E402
import fechas  # noqa: E402
import marcado  # noqa: E402
import metricas  # noqa: E402
import politicas  # noqa: E402
import textos  # noqa: E402
from sender import transporte as mod_transporte  # noqa: E402

log = logging.getLogger("avisar_cierre")

_DESTINATARIOS = """
select d.id, d.valor
  from destinos d
 where d.tipo = %s
   and d.verificado_at is not null
   and d.bloqueado_at is null
   and (exists (select 1 from suscripciones s
                 where s.usuario_id = d.usuario_id and s.activa)
        or exists (select 1 from edictos_seguimientos e
                    where e.usuario_id = d.usuario_id and not e.solo_busqueda))
 order by d.id
"""


def destinatarios(conn, tipo="telegram"):
    """[(destino_id, chat o dirección)] de las cuentas activas de ese canal, en orden estable."""
    return [(r[0], r[1]) for r in conn.execute(_DESTINATARIOS, (tipo,)).fetchall()]


def avisar(conn, transporte, texto, en_seco=True, dormir=time.sleep,
           pausa=None, asunto=None, correo=None, remitente=None, texto_correo=None):
    """Manda `texto` a cada destinatario y devuelve los conteos.

    Con `asunto` sale también por correo, por el transporte `correo`; sin él, solo por Telegram. `texto_correo` es el
    cuerpo del correo cuando no puede ser el mismo (Telegram lleva el enlace en HTML).

    `pausa` son los segundos entre mensajes: por defecto, el mínimo del canal
    (`politicas.SEGUNDOS_ENTRE_MENSAJES`), que es el tope por segundo de
    Telegram. En seco no manda ni duerme.
    """
    if pausa is None:
        pausa = politicas.SEGUNDOS_ENTRE_MENSAJES.get("telegram", 1.0)
    quienes = [("telegram", *d) for d in destinatarios(conn)]
    por_correo = [("email", *d) for d in destinatarios(conn, "email")] if asunto else []
    quienes += por_correo
    conteo = {"destinatarios": len(quienes), "enviados": 0, "fallidos": 0,
              "bloqueados": 0, "en_seco": en_seco}
    if asunto:
        conteo.update(por_correo=len(por_correo), enviados_por_correo=0)
    if en_seco:
        return conteo
    # Antes del primer mensaje: un aviso a medias deja a las cuentas de correo sin enterarse.
    if por_correo and not (correo and remitente):
        raise ValueError("hay cuentas de correo y falta el transporte o el remitente")
    for i, (canal, destino_id, valor) in enumerate(quienes):
        if i:
            dormir(pausa)
        if canal == "email":
            r = correo.enviar(_mensaje(remitente, valor, asunto, texto_correo or texto))
        else:
            r = transporte.enviar((valor, texto, None))
        if r.ok:
            conteo["enviados"] += 1
            if canal == "email":
                conteo["enviados_por_correo"] += 1
            continue
        conteo["fallidos"] += 1
        if getattr(r, "bloquea", False):
            conn.execute("update destinos set bloqueado_at = now() where id = %s",
                         (destino_id,))
            conteo["bloqueados"] += 1
    conn.commit()
    return conteo


def _mensaje(remitente, destino, asunto, texto):
    """El correo a una cuenta: el texto, cómo dejar de recibir correos (no trae enlace propio de baja) y la firma."""
    cuerpo = f"{texto}\n\n{textos.CORREO_DEJAR_DE_RECIBIR}\n\n{textos.FIRMA_CORREO}"
    return mod_transporte.armar_mensaje_simple(remitente, destino, asunto, cuerpo)


def probar_una(direccion, texto, asunto, remitente, enviar):
    """El correo del aviso a UNA dirección. No recibe conexión: por este camino no hay cómo llegar a las cuentas."""
    # Una coma o un espacio en `To` son dos destinatarios.
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+", direccion):
        print("--solo-a lleva una sola dirección", file=sys.stderr)
        return 1
    if not enviar:
        print({"destinatarios": 1, "enviados": 0, "fallidos": 0, "en_seco": True})
        return 0
    if not remitente:
        print("Falta REMITENTE para enviar por correo", file=sys.stderr)
        return 1
    r = mod_transporte.TransporteSES().enviar(_mensaje(remitente, direccion, asunto, texto))
    print({"destinatarios": 1, "enviados": int(r.ok), "fallidos": int(not r.ok), "en_seco": False})
    if not r.ok:
        print(f"motivo: {r.error}")
    return 0 if r.ok else 1


def _fecha_en_que_rige(hoy):
    rige = hoy + timedelta(days=politicas.DIAS_DE_AVISO_DE_TERMINOS)
    return f"{fechas.dia_de_mes(rige)} de {rige.year}"


def texto_del_cambio(hoy):
    """El aviso del cambio de términos que sale hoy, con el día desde el que rige."""
    return marcado.armar(textos.TERMINOS_AVISO_CAMBIO, fecha=_fecha_en_que_rige(hoy),
                         enlace=marcado.enlace(textos.TERMINOS_AVISO_CAMBIO_ROTULO, textos.TERMINOS_CAMBIOS_URL))


def texto_del_cambio_por_correo(hoy):
    """El cuerpo del correo, en texto plano. La dirección para dudas va solo con su verificación al día ese día."""
    parrafos = [textos.TERMINOS_CORREO_NO_ES_DEL_EXPEDIENTE,
                textos.TERMINOS_CORREO_CAMBIO.format(fecha=_fecha_en_que_rige(hoy)),
                textos.TERMINOS_CORREO_LEGAL,
                f"{textos.TERMINOS_CORREO_DONDE_VERLO}\n{textos.TERMINOS_CAMBIOS_URL}",
                textos.TERMINOS_CORREO_NO_PEDIMOS]
    if direcciones.publicable(direcciones.HOLA, hoy):
        parrafos.append(textos.TERMINOS_CORREO_DUDAS.format(direccion=direcciones.HOLA.direccion))
    return "\n\n".join(parrafos)


def avisar_cambio_de_terminos(conn, transporte, hoy, en_seco=True, dormir=time.sleep, correo=None, remitente=None):
    """Manda el aviso por Telegram y por correo, y anota el día. Con el día ya anotado no manda.

    No lo anota si en algún canal con destinatarios no salió ninguno: anotado, los términos rigen y no se puede
    volver a mandar, y todo ese canal quedaría sin enterarse.
    """
    if metricas.terminos_rigen_desde(conn):
        return {"ya_avisado": True, "en_seco": en_seco}
    conteo = avisar(conn, transporte, texto_del_cambio(hoy), en_seco=en_seco, dormir=dormir,
                    asunto=textos.TERMINOS_CORREO_ASUNTO, correo=correo, remitente=remitente,
                    texto_correo=texto_del_cambio_por_correo(hoy))
    if conteo["enviados"] and not _canal_sin_ninguno(conteo):
        metricas.contar(conn, hoy, metricas.TERMINOS_AVISADOS, conteo["enviados"])
        conn.commit()
    return conteo


def _canal_sin_ninguno(conteo):
    """¿Algún canal tenía a quién y no le llegó a nadie?"""
    por_telegram = conteo["destinatarios"] - conteo["por_correo"]
    return bool((conteo["por_correo"] and not conteo["enviados_por_correo"])
                or (por_telegram and conteo["enviados"] == conteo["enviados_por_correo"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Avisa a todas las cuentas activas.")
    que = ap.add_mutually_exclusive_group(required=True)
    que.add_argument("--texto-archivo", help="el texto del aviso, aprobado por el responsable")
    que.add_argument("--cambio-de-terminos", action="store_true",
                     help="el aviso del cambio de términos; anota el día desde el que se cuenta la vigencia")
    ap.add_argument("--asunto", help="el asunto del correo, aprobado junto con el texto")
    ap.add_argument("--enviar", action="store_true",
                    help="manda de verdad; sin esto cuenta y no manda")
    ap.add_argument("--solo-a", metavar="DIRECCION",
                    help="prueba: un correo a esa dirección, sin leer ninguna cuenta")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # `is not None`: un `--solo-a ""` es un error, nunca «entonces a todos».
    solo = args.solo_a is not None
    if solo and args.cambio_de_terminos:
        print("--solo-a no va con --cambio-de-terminos", file=sys.stderr)
        return 1
    if not solo and not os.environ.get("DATABASE_URL"):
        print("Falta DATABASE_URL", file=sys.stderr)
        return 1
    texto = None if args.cambio_de_terminos else Path(args.texto_archivo).read_text(encoding="utf-8").strip()
    if texto == "":
        print("El texto del aviso está vacío", file=sys.stderr)
        return 1
    asunto = None if args.cambio_de_terminos else (args.asunto or "").strip()
    if asunto == "":
        print("Falta --asunto: el aviso también sale por correo", file=sys.stderr)
        return 1
    if solo:
        return probar_una(args.solo_a, texto, asunto, os.environ.get("REMITENTE"), args.enviar)
    if args.enviar and not os.environ.get("TELEGRAM_TOKEN"):
        print("Falta TELEGRAM_TOKEN para enviar", file=sys.stderr)
        return 1
    remitente = os.environ.get("REMITENTE")
    if args.enviar and not remitente:
        print("Falta REMITENTE para enviar por correo", file=sys.stderr)
        return 1

    import psycopg
    transporte = correo = None
    if args.enviar:
        transporte = mod_transporte.TransporteTelegram(token=os.environ["TELEGRAM_TOKEN"])
        correo = mod_transporte.TransporteSES()  # Sin credenciales frena acá, sin haber mandado nada
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        if args.cambio_de_terminos:
            conteo = avisar_cambio_de_terminos(conn, transporte, fechas.hoy(), en_seco=not args.enviar, correo=correo,
                                               remitente=remitente)
        else:
            conteo = avisar(conn, transporte, texto, en_seco=not args.enviar, asunto=asunto, correo=correo,
                            remitente=remitente)
    log.info("avisar_cierre: %s", conteo)
    print(conteo)
    # Un aviso que no llegó no puede salir como si hubiera salido: con un solo fallo, salida 1.
    return 1 if args.enviar and conteo.get("fallidos") else 0


if __name__ == "__main__":
    sys.exit(main())
