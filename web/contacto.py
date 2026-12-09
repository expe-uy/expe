"""El formulario de contacto.

Lo que hace. `GET /contacto` muestra el formulario; `POST /contacto` lo valida y manda UN CORREO a la dirección fija de `direcciones.DESTINO_FORMULARIO_CONTACTO` (una constante, nunca una que venga del formulario), con `Reply-To` en el correo de la
persona, asunto fijo y los campos y la fecha en el cuerpo. El celular es opcional; los demás campos son obligatorios.

Privacidad. El mensaje no se guarda en la base y ningún log lleva su contenido: el log dice «contacto enviado» o la clase del error, nunca un campo. El comentario puede traer un número de expediente, un nombre o el relato de un caso: se
trata como R2 (el texto de lo que escribe una persona no se persiste) y como R8 (nada de nombres en un log). Lo único que toca la base son contadores (cuántos mensajes y cuántos rechazos de cada filtro), nunca qué decían.

Contra el abuso, en este orden y lo barato primero: el límite por conexión por hora (propio, `CONTACTOS_POR_IP_HORA`: no comparte cupo con el alta), los campos (sin gastar nada), el campo trampa y el tiempo mínimo (`web.alta._parece_programa`), la SUMA firmada (`suma_firmada.py`), la prueba
de trabajo (`prueba_de_trabajo.py`) y, recién antes de mandar, el tope por conexión por día y el global por día (`topes.py`). Sin CAPTCHA de terceros. Los dos filtros que gastan una ficha (la suma y la prueba) corren antes de los topes:
un programa que no las resuelve no gasta cupo de nadie.

CABECERAS. Lo único de la persona que va a una cabecera es el correo (`Reply-To`), y pasa por la misma validación del alta, que no admite espacios ni saltos de línea. El nombre, el celular y el comentario van SOLO al cuerpo.
"""

import logging
import re
from datetime import datetime

from flask import Blueprint, render_template, request

import direcciones
import fechas
import metricas
import politicas
import prueba_de_trabajo
import suma_firmada
import textos
import topes
from sender import transporte as mod_transporte
from web.alta import RE_EMAIL, _clase_del_error, _parece_programa, error_del_correo

log = logging.getLogger("web.contacto")

# Solo números, espacios, guiones, paréntesis y un + (el prefijo del país).
RE_CELULAR = re.compile(r"^\+?[0-9][0-9 ()\-]{4,38}[0-9]$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_FICHA_SUMA = {
    suma_firmada.FALTA: textos.CONTACTO_E_SUMA_FALTA,
    suma_firmada.INCORRECTA: textos.CONTACTO_E_SUMA_MAL,
    suma_firmada.VENCIDA: textos.CONTACTO_E_SUMA_VENCIDA,
}
# `_parece_programa` es el del alta y devuelve las claves del alta: acá se traducen a las del contacto.
_METRICA_PROGRAMA = {
    metricas.ALTAS_FRENADAS_TRAMPA: metricas.CONTACTO_FRENADO_TRAMPA,
    metricas.ALTAS_FRENADAS_SIN_HORA: metricas.CONTACTO_FRENADO_SIN_HORA,
    metricas.ALTAS_FRENADAS_RAPIDO: metricas.CONTACTO_FRENADO_RAPIDO,
}
_PRUEBA = {
    prueba_de_trabajo.FALTA: textos.CONTACTO_PT_SIN_JS,
    prueba_de_trabajo.VENCIDA: textos.CONTACTO_PT_VENCIDA,
}


def _limpio(texto, una_linea):
    """Sin caracteres de control; los campos de una línea, sin saltos."""
    texto = _CONTROL.sub("", texto or "").replace("\r\n", "\n").replace("\r", "\n")
    if una_linea:
        texto = " ".join(texto.split())
    return texto.strip()


def crear_blueprint(conectar, transporte, remitente, limitar_ip, mensaje):
    bp = Blueprint("contacto", __name__)

    def _contar(clave):
        """Un contador con su propia conexión. Si la base falla no cambia lo que ve la persona: un mensaje que ya salió se anuncia como enviado."""
        try:
            with conectar() as conn:
                metricas.contar(conn, datetime.now(politicas.TZ).date(), clave)
        except Exception as e:
            log.warning("contacto sin contar: %s", type(e).__name__)

    def _formulario(campos, error=None, campo_error=None, codigo=200):
        a, b, ficha = suma_firmada.nueva()
        return render_template("contacto.html", textos=textos, campos=campos, error=error, campo_error=campo_error,
                               suma=textos.CONTACTO_SUMA.format(a=a, b=b), ficha_suma=ficha,
                               largos=politicas), codigo

    @bp.get("/contacto")
    def formulario():
        return _formulario({"nombre": "", "correo": "", "celular": "", "comentario": ""})

    @bp.post("/contacto")
    def enviar():
        limitar_ip()
        campos = {
            "nombre": _limpio(request.form.get("nombre"), True),
            "correo": _limpio(request.form.get("correo"), True).lower(),
            "celular": _limpio(request.form.get("celular"), True),
            "comentario": _limpio(request.form.get("comentario"), False),
        }

        def _volver(error, campo=None, codigo=400):
            return _formulario(campos, error, campo, codigo)

        # Los campos primero: no gastan nada y el mensaje de error es el más útil para quien se equivocó.
        if not campos["nombre"]:
            return _volver(textos.CONTACTO_E_NOMBRE, "nombre")
        if len(campos["nombre"]) > politicas.CONTACTO_LARGO_NOMBRE:
            return _volver(textos.CONTACTO_E_NOMBRE_LARGO, "nombre")
        if len(campos["correo"]) > politicas.CONTACTO_LARGO_CORREO:
            return _volver(textos.CONTACTO_E_CORREO_LARGO, "correo")
        if not RE_EMAIL.match(campos["correo"]):
            return _volver(error_del_correo(campos["correo"]), "correo")
        if campos["celular"] and (len(campos["celular"]) > politicas.CONTACTO_LARGO_CELULAR
                                  or not RE_CELULAR.match(campos["celular"])):
            return _volver(textos.CONTACTO_E_CELULAR, "celular")
        if not campos["comentario"]:
            return _volver(textos.CONTACTO_E_COMENTARIO, "comentario")
        if len(campos["comentario"]) > politicas.CONTACTO_LARGO_COMENTARIO:
            return _volver(textos.CONTACTO_E_COMENTARIO_LARGO, "comentario")

        # Campo trampa y tiempo mínimo: no se descarta en silencio, la persona se entera de que no salió.
        frenada = _parece_programa(request.form)
        if frenada:
            _contar(_METRICA_PROGRAMA[frenada])
            return _volver(textos.CONTACTO_FRENADA)

        ahora = datetime.now(politicas.TZ)
        with conectar() as conn:
            motivo_suma = suma_firmada.verificar(conn, request.form.get("ficha_suma"), request.form.get("suma"), ahora)
            if motivo_suma:
                metricas.contar(conn, ahora.date(), metricas.contacto_frenado_suma(motivo_suma))
                return _volver(_FICHA_SUMA.get(motivo_suma, textos.CONTACTO_E_SUMA_INVALIDA), "suma")
            motivo = prueba_de_trabajo.verificar(conn, request.form.get("desafio"), request.form.get("solucion"), ahora)
            if motivo:
                metricas.contar(conn, ahora.date(), metricas.CONTACTO_FRENADO_PRUEBA)
                return _volver(_PRUEBA.get(motivo, textos.CONTACTO_PT_INVALIDA))
            # Los topes, recién ahora: lo que no pasó los filtros de arriba no gasta el cupo de nadie.
            huella = topes.huella_ip(request.remote_addr or "?", ahora)
            if not topes.permitir_contacto_ip_dia(conn, huella, ahora):
                metricas.contar(conn, ahora.date(), metricas.CONTACTO_FRENADO_TOPE_IP)
                return mensaje(textos.CONTACTO_TOPE_TITULO, textos.CONTACTO_TOPE_IP, 429)
            if not topes.permitir_contacto_dia(conn, ahora):
                metricas.contar(conn, ahora.date(), metricas.CONTACTO_FRENADO_TOPE_DIA)
                return mensaje(textos.CONTACTO_TOPE_TITULO, textos.CONTACTO_TOPE_DIA, 429)

        cuerpo = textos.CONTACTO_CUERPO.format(
            nombre=campos["nombre"], correo=campos["correo"], fecha=fechas.con_hora(ahora),
            celular=campos["celular"] or textos.CONTACTO_SIN_CELULAR, comentario=campos["comentario"])
        msg = mod_transporte.armar_mensaje_simple(
            remitente, direcciones.DESTINO_FORMULARIO_CONTACTO, textos.CONTACTO_ASUNTO, cuerpo)
        msg["Reply-To"] = campos["correo"]
        r = transporte.enviar(msg)
        if not r.ok:
            # Solo la clase del error: lo que escribió la persona no va al log.
            log.warning("contacto no enviado: %s", _clase_del_error(r.error))
            return mensaje(textos.CONTACTO_NO_SALIO_TITULO, textos.CONTACTO_NO_SALIO, 502)
        log.info("contacto enviado")
        _contar(metricas.CONTACTO_ENVIADOS)
        return mensaje(textos.CONTACTO_GRACIAS_TITULO, textos.CONTACTO_GRACIAS)

    return bp
