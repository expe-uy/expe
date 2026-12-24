#!/usr/bin/env python3
"""
El vigía: avisa en minutos, por el bot de prueba, cuando algo del servidor se
cae.

Por qué existe: el resumen diario sale a las 08:00 y cuenta lo de ayer, así que entre un despliegue
malo de las 09:00 y la primera señal pasarían 23 horas.

DOS PIEZAS, y cubren dos fallas distintas:

1. **`python -m vigia`**, cada cinco minutos: consulta `/salud`. Cubre «el
   proceso está vivo y roto» —el código quedó viejo, o la web no contesta—, que
   es lo que systemd no ve. **Avisa al SEGUNDO fallo seguido**
   (`politicas.FALLOS_SALUD_PARA_ALERTAR`): uno solo puede ser un reinicio.
   Avisa una vez por episodio, y avisa cuando vuelve.
2. **`python -m vigia --caido <unit>`**, desde `OnFailure=` de cada unit:
   systemd ya sabe cuándo un servicio terminó con error, y esto se lo cuenta a
   alguien. Una unit que falla en cada corrida no manda un mensaje por corrida:
   uno cada `politicas.HORAS_ENTRE_AVISOS_CAIDA`.

El canal es el bot de prueba: el de
producción es de usuarios, y un mensaje de sistema no se mezcla con lo que
recibe la gente. `ALERTAS_TELEGRAM_TOKEN` y `ALERTAS_CHAT_ID` en el entorno; sin
ellos el proceso muere al arrancar, porque un vigía que no puede avisar
se ve igual que uno que no tiene nada que decir.

Lo que lleva un mensaje: el nombre de la unit, el código HTTP o la clase del
error, y la hora. **Nada de nadie**: ni una IUE, ni un chat, ni una dirección.

Uso:
    ALERTAS_TELEGRAM_TOKEN=... ALERTAS_CHAT_ID=... python3 -m vigia
    ALERTAS_TELEGRAM_TOKEN=... ALERTAS_CHAT_ID=... python3 -m vigia --caido expe-worker.service
"""

import argparse
import json
import logging
import os

import alertas
import fuentes_pj
import pathlib
import sys
from datetime import datetime, timedelta

import requests

import politicas

log = logging.getLogger("vigia")

RAIZ = pathlib.Path(__file__).resolve().parent
URL_SALUD = "http://127.0.0.1:5000/salud"

TEXTO_CAIDA = ("Expe: la web no está sana ({detalle}), {fallos} consultas "
               "seguidas a /salud, la última a las {hora}.")
TEXTO_VUELTA = "Expe: la web volvió a contestar bien a /salud ({hora})."
# El Poder Judicial. Nada de nadie: una fuente, un tipo y unas horas.
TEXTO_PJ_CAIDA = "Expe: el Poder Judicial no funciona: {fuente} {que} desde las {hora}."
TEXTO_PJ_RECORDATORIO = ("Expe: el Poder Judicial sigue caído desde hace más de un día: {fuente} "
                         "{que} (empezó a las {desde}).")
TEXTO_PJ_VUELTA = ("Expe: el Poder Judicial volvió: {fuente} funciona de nuevo a las {hora} "
                   "(estuvo caído {duracion}).")
TEXTO_UNIT = "Expe: {unit} terminó con error a las {hora}. Mirá el journal."
# El bot vivo y mudo: el proceso puede estar activo, sin errores, y no estar recibiendo.
TEXTO_BOT_MUDO = ("Expe: el bot no recibe de Telegram desde las {hora} (más de {minutos} minutos). "
                  "Mirá systemctl status expe-telegram y su journal.")
TEXTO_BOT_VUELTA = "Expe: el bot volvió a recibir de Telegram ({hora})."
# La API de Anthropic que rechaza por la cuenta. Solo el hecho: ni resoluciones ni IUE.
TEXTO_LLANO_CAIDA = "Expe: la API de Anthropic rechaza las explicaciones en llano: {que} (desde las {hora})."
TEXTO_LLANO_VUELTA = "Expe: la API de Anthropic volvió a contestar las explicaciones en llano ({hora})."
QUE_LLANO = {"credito": "el crédito de la cuenta está agotado",
             "clave": "la clave no vale (HTTP 401, repetido)",
             "limite": "se pasó el límite de pedidos (HTTP 429, repetido)"}


def consultar(url, sesion=requests):
    """(sana, detalle). Nunca lanza: una web que no contesta ES el caso."""
    try:
        r = sesion.get(url, timeout=politicas.SEGUNDOS_ESPERA_VIGIA)
    except requests.RequestException as e:
        return False, f"no contesta: {type(e).__name__}"
    if r.status_code == 200:
        return True, "200"
    return False, f"contesta {r.status_code}"


def paso_salud(estado, sana, detalle, ahora):
    """El estado siguiente y el mensaje que corresponde, o None.

    Pura: sin red ni disco, así se prueba cada transición sin levantar nada.
    Una vez por episodio: con el aviso ya dado, los fallos siguientes callan
    hasta que vuelva, y ahí se avisa que volvió.
    """
    estado = dict(estado)
    avisado = estado.get("salud_avisado", False)
    if sana:
        estado["salud_fallos"] = 0
        if avisado:
            estado["salud_avisado"] = False
            return estado, TEXTO_VUELTA.format(hora=f"{ahora:%H:%M}")
        return estado, None
    fallos = estado.get("salud_fallos", 0) + 1
    estado["salud_fallos"] = fallos
    if fallos >= politicas.FALLOS_SALUD_PARA_ALERTAR and not avisado:
        estado["salud_avisado"] = True
        return estado, TEXTO_CAIDA.format(detalle=detalle, fallos=fallos,
                                          hora=f"{ahora:%H:%M}")
    return estado, None


def paso_caido(estado, unit, ahora):
    """El estado siguiente y el mensaje por una unit caída, o None si ya se
    avisó de esa unit hace menos de `HORAS_ENTRE_AVISOS_CAIDA`."""
    estado = dict(estado)
    avisos = dict(estado.get("caidas", {}))
    ultimo = avisos.get(unit)
    ventana = timedelta(hours=politicas.HORAS_ENTRE_AVISOS_CAIDA)
    if ultimo and ahora - datetime.fromisoformat(ultimo) < ventana:
        # El silencio del tope deja rastro. Sin esta línea,
        # una corrida silenciada por el tope y una que no tenía nada que avisar
        # salen las dos sin loggear nada y con código 0: desde el journal no se
        # distinguen, y la pregunta «¿el aviso salió?» no se puede contestar.
        log.info("vigía: %s ya se avisó hace menos de %sh, no se repite",
                 unit, politicas.HORAS_ENTRE_AVISOS_CAIDA)
        return estado, None
    avisos[unit] = ahora.isoformat()
    estado["caidas"] = avisos
    return estado, TEXTO_UNIT.format(unit=unit, hora=f"{ahora:%H:%M}")


def _duracion(minutos):
    minutos = max(int(minutos), 0)
    if minutos < 60:
        return f"{minutos} minutos"
    horas, resto = divmod(minutos, 60)
    return f"{horas} h {resto} min" if resto else f"{horas} h"


def _lo_pendiente(pendientes):
    """«Pendiente: …» con lo que quedó sin hacer por la caída, o nada si no quedó nada."""
    exp, dias = pendientes or (0, 0)
    partes = []
    if exp:
        partes.append(f"{exp} expediente{'s' if exp != 1 else ''} sin consultar")
    if dias:
        partes.append(f"{dias} día{'s' if dias != 1 else ''} de edictos sin leer")
    return (" Pendiente: " + " y ".join(partes) + ".") if partes else ""


def textos_pj(cual, fuente, tipo, inicio, fin, pendientes=None):
    """El mensaje de un episodio del Poder Judicial. Puro: sin red ni disco."""
    hora = lambda t: f"{t.astimezone(politicas.TZ):%H:%M}"       # noqa: E731
    if cual == "caida":
        return TEXTO_PJ_CAIDA.format(fuente=fuentes_pj.NOMBRE[fuente],
                                     que=fuentes_pj.QUE_PASA[tipo],
                                     hora=hora(inicio)) + _lo_pendiente(pendientes)
    if cual == "recordatorio":
        return TEXTO_PJ_RECORDATORIO.format(fuente=fuentes_pj.NOMBRE[fuente],
                                            que=fuentes_pj.QUE_PASA[tipo],
                                            desde=f"{inicio.astimezone(politicas.TZ):%H:%M}"
                                            ) + _lo_pendiente(pendientes)
    return TEXTO_PJ_VUELTA.format(
        fuente=fuentes_pj.NOMBRE[fuente], hora=hora(fin),
        duracion=_duracion((fin - inicio).total_seconds() / 60)
    ) + (_lo_pendiente(pendientes).replace("Pendiente:", "Falta recuperar:")
         if pendientes else "")


def pasada_pj(conn, api, ahora):
    """Avisa los episodios del Poder Judicial que faltan y los marca. Devuelve cuántos avisos
    NO salieron. **Se marca solo lo que salió**: el que falla se reintenta en la corrida siguiente."""
    fuentes_pj.cerrar_sin_aviso(conn, ahora)
    fuentes_pj.podar(conn, ahora)
    fallidos = 0
    lista = fuentes_pj.por_avisar(conn) + fuentes_pj.recordatorios(conn, ahora)
    pendientes = fuentes_pj.pendientes(conn) if lista else None
    for episodio_id, cual, fuente, tipo, inicio, fin in lista:
        texto = textos_pj(cual, fuente, tipo, inicio, fin, pendientes)
        if not alertas.avisar(texto, api=api):
            fallidos += 1
            continue
        fuentes_pj.marcar_avisado(conn, episodio_id, cual, ahora)
    return fallidos


def leer_estado(ruta):
    try:
        return json.loads(pathlib.Path(ruta).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def escribir_estado(ruta, estado):
    ruta = pathlib.Path(ruta)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado), encoding="utf-8")
    tmp.replace(ruta)


def main(argv=None, api=None, sesion=requests, ahora=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--caido", metavar="UNIT",
                    help="lo llama OnFailure= con el nombre de la unit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    token = os.environ.get("ALERTAS_TELEGRAM_TOKEN")
    chat = os.environ.get("ALERTAS_CHAT_ID")
    if not token or not chat:
        print("Faltan ALERTAS_TELEGRAM_TOKEN y ALERTAS_CHAT_ID: sin ellos el "
              "vigía no puede avisar.", file=sys.stderr)
        return 2
    if api is None:
        from telegram.api import API
        api = API(token=token)
    ruta = os.environ.get("VIGIA_ESTADO", str(RAIZ / "local" / "vigia.json"))
    ahora = ahora or datetime.now(politicas.TZ)

    estado = leer_estado(ruta)
    if args.caido:
        nuevo, mensaje = paso_caido(estado, args.caido, ahora)
    else:
        sana, detalle = consultar(os.environ.get("VIGIA_URL", URL_SALUD), sesion)
        nuevo, mensaje = paso_salud(estado, sana, detalle, ahora)
    if mensaje:
        # El envío es el compartido: lo usa también
        # la tanda de edictos, y dos copias serían dos ideas de a quién se le
        # avisa. Lo que el vigía conserva es qué hace con el fallo: **no guarda
        # el estado nuevo**, así el aviso que no salió se vuelve a intentar en
        # la corrida siguiente en vez de darse por dado.
        aviso = alertas.avisar(mensaje, api=api)
        if not aviso:
            return 1
        # El ID queda al lado de la marca. Sin él, lo único
        # que dice que un aviso salió es la ausencia del error, y con eso no se
        # puede cotejar contra el chat.
        # Una entrada por motivo, así no crece: la unit que se cayó, o "salud".
        # Nada de nadie (R8): un `message_id`
        # es un entero del chat de alertas y el motivo es un nombre de proceso.
        avisados = dict(nuevo.get("avisados", {}))
        avisados[args.caido or "salud"] = {
            "message_id": aviso.message_id, "hora": ahora.isoformat()}
        nuevo["avisados"] = avisados
    escribir_estado(ruta, nuevo)
    if args.caido:
        return 0
    return _pj_de_la_base(api, ahora, ruta)


def pasada_cuadre(conn, api, ahora, ruta):
    """El cuadre de avisos (`cuadre_avisos`): detectados contra encolados y enviados. Devuelve 1 si el aviso no salió, y
    en ese caso no guarda el estado, así se reintenta en la corrida siguiente."""
    import cuadre_avisos
    estado = leer_estado(ruta)
    nuevo, texto = cuadre_avisos.paso(estado, cuadre_avisos.cuadre(conn, ahora))
    if texto and not alertas.avisar(texto, api=api):
        return 1
    if nuevo != estado:
        escribir_estado(ruta, {**leer_estado(ruta), "cuadre_avisadas": nuevo["cuadre_avisadas"]})
    return 0


def paso_bot(estado, ultimo, ahora):
    """El estado siguiente y el mensaje, o None. `ultimo` es la hora (segundos) del último `getUpdates` contestado, 0 si
    nunca hubo: ahí se cuenta desde la primera vez que el vigía no encontró la marca. Una vez por episodio, y la vuelta."""
    estado = dict(estado)
    if ultimo:
        estado.pop("bot_sin_marca_desde", None)
        desde = ultimo
    else:
        desde = estado.setdefault("bot_sin_marca_desde", int(ahora.timestamp()))
    mudo = ahora.timestamp() - desde >= politicas.MINUTOS_SIN_GETUPDATES * 60
    avisado = estado.get("bot_avisado", False)
    if mudo and not avisado:
        estado["bot_avisado"] = True
        hora = f"{datetime.fromtimestamp(desde, politicas.TZ):%H:%M}"
        return estado, TEXTO_BOT_MUDO.format(hora=hora, minutos=politicas.MINUTOS_SIN_GETUPDATES)
    if avisado and ultimo and not mudo:
        estado["bot_avisado"] = False
        return estado, TEXTO_BOT_VUELTA.format(hora=f"{ahora:%H:%M}")
    return estado, None


def pasada_bot(conn, api, ahora, ruta):
    """El bot que dejó de recibir. Devuelve 1 si el aviso no salió, y en ese caso no guarda el estado, así se reintenta."""
    import metricas
    estado = leer_estado(ruta)
    nuevo, texto = paso_bot(estado, metricas.ultimo(conn, metricas.BOT_ULTIMO_GETUPDATES), ahora)
    if texto and not alertas.avisar(texto, api=api):
        return 1
    if nuevo != estado:
        escribir_estado(ruta, nuevo)
    return 0


def paso_llano(estado, ultimo_ok, fallas, ahora):
    """El estado siguiente y el mensaje, o None. `ultimo_ok` es la hora (segundos) de la última respuesta buena de la API;
    `fallas`, la de la última falla de cuenta por tipo (`llano_ia.CREDITO`, `CLAVE`, `LIMITE`), 0 si nunca. El crédito
    avisa a la primera; la clave y el límite, cuando el vigía ve una falla nueva después de otra, sin una respuesta buena
    en el medio. Una vez por episodio, la vuelta cuando la API contesta bien, y otra vez si vuelve a caer. Pura."""
    estado = dict(estado)
    activas = {t: h for t, h in fallas.items() if h and h > ultimo_ok}
    if not activas:
        estado.pop("llano_vista", None)
        if estado.pop("llano_avisado", False):
            return estado, TEXTO_LLANO_VUELTA.format(hora=f"{ahora:%H:%M}")
        return estado, None
    if estado.get("llano_avisado"):
        return estado, None
    import llano_ia
    tipo, hora = max(activas.items(), key=lambda par: par[1])
    vista = estado.get("llano_vista", 0)
    if llano_ia.CREDITO in activas or (vista and vista > ultimo_ok and hora > vista):
        tipo = llano_ia.CREDITO if llano_ia.CREDITO in activas else tipo
        estado.pop("llano_vista", None)
        estado["llano_avisado"] = True
        desde = activas[tipo] if tipo == llano_ia.CREDITO else vista
        return estado, TEXTO_LLANO_CAIDA.format(que=QUE_LLANO[tipo],
                                                hora=f"{datetime.fromtimestamp(desde, politicas.TZ):%H:%M}")
    estado["llano_vista"] = hora
    return estado, None


def pasada_llano(conn, api, ahora, ruta):
    """La API de Anthropic que rechaza por la cuenta. Devuelve 1 si el aviso no salió, y en ese caso no guarda el estado."""
    import llano_ia
    import metricas
    estado = leer_estado(ruta)
    fallas = {t: metricas.ultimo(conn, metricas.llano_api_falla(t))
              for t in (llano_ia.CREDITO, llano_ia.CLAVE, llano_ia.LIMITE)}
    nuevo, texto = paso_llano(estado, metricas.ultimo(conn, metricas.LLANO_API_ULTIMO_OK), fallas, ahora)
    if texto and not alertas.avisar(texto, api=api):
        return 1
    if nuevo != estado:
        escribir_estado(ruta, nuevo)
    return 0


def _pj_de_la_base(api, ahora, ruta=None):
    """La pasada del Poder Judicial, el cuadre de avisos, el bot mudo y la API de Anthropic. Sin `DATABASE_URL` se dice y se sigue; si la base no
    contesta, sale con 1 para que `OnFailure=` avise: un vigía que no puede mirar no calla."""
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        log.warning("vigía: sin DATABASE_URL, no se mira el estado del Poder Judicial")
        return 0
    try:
        import psycopg
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
            fallo_pj = pasada_pj(conn, api, ahora)
            fallo_cuadre = pasada_cuadre(conn, api, ahora, ruta) if ruta else 0
            fallo_bot = pasada_bot(conn, api, ahora, ruta) if ruta else 0
            fallo_llano = pasada_llano(conn, api, ahora, ruta) if ruta else 0
            return 1 if fallo_pj or fallo_cuadre or fallo_bot or fallo_llano else 0
    except Exception as e:                    # noqa: BLE001
        log.error("vigía: no se pudo leer la base (Poder Judicial, cuadre de avisos, bot o API): %s", type(e).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
