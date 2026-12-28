"""El correo de mantenimiento del calendario judicial: es una tarea para hacer y en el resumen se pasaría por alto (igual va la
línea ahí). Sale todos los días desde `DIAS_DE_AVISO` antes de vencer y sube de tono al vencer, porque entonces los días hábiles
dejan de mostrarse sin que se note. No pasa por `envios`.
"""

import fechas
import logging

import calendario
import textos
from sender import transporte as mod_transporte

log = logging.getLogger("resumen.calendario")

# El nombre sale de `textos.NOMBRE` y no se escribe acá: es el mismo
# nombre que dice el pie de los avisos, y dos copias son dos nombres en
# cuanto alguien toque una.
ASUNTO_ANTES = textos.NOMBRE + " · el calendario judicial vence en {n} días"
ASUNTO_VENCIDO = textos.NOMBRE + " · CALENDARIO JUDICIAL VENCIDO: función apagada"

# El procedimiento va ENTERO en el cuerpo, no un link a la documentación.
# Quien recibe esto lo recibe una vez por año, con once meses de olvido
# encima, y buscar dónde estaba escrito es la parte que hace que se postergue.
# Y por eso mismo es un texto que se pudre sin que nadie lo vea: entre que se
# escribe y se lee pasa un año. Cada vez que cambie el procedimiento que
# describe (`calendario.py`), hay que abrirlo.
CUERPO = """\
{encabezado}

El calendario de ferias judiciales vale hasta el {hasta}.

QUÉ HAY QUE HACER

1. Abrir el artículo 86 de la Ley 15.750 en IMPO y verificar que siga con la
   redacción que le dio el artículo 4º de la Ley 19.830: dos recesos, del 25
   de diciembre al 31 de enero y del 1 al 15 de julio.

   Es una consulta de un minuto. Una ley no cambia sin que quede registrado
   ahí, y por eso esta verificación es barata de sostener.

2. Si la redacción sigue igual, NO hay nada que cargar. Si cambió, corregir
   FERIA_MAYOR_DESDE y FERIA_MENOR en `calendario.py`, con la norma nueva
   como fuente.

3. Revisar los días inhábiles del último año en
   poderjudicial.gub.uy/circulares, con el filtro por título "inhabil". Los que
   se declaran para todas las sedes del país se cargan en DIAS_INHABILES de
   `calendario.py`, con el número de la circular. El dato suele estar en el
   texto de la página, bajo "Bajada"; si solo está en el PDF, la resolución va
   escaneada y la lee una persona. Los de una sede sola no se cargan: el
   calendario es nacional.

4. Mover `calendario.VIGENTE_HASTA` hasta donde llegue la verificación. La
   constante quiere decir "hasta cuándo me consta que el artículo 86 sigue
   con la misma redacción", así que se puede extender un año entero sin
   mentir.

5. Correr los tests y desplegar (`despliegue/desplegar.sh`).

LO QUE NO HAY QUE HACER

No hay que buscar la circular de las ferias ordinarias: la resolución anual
designa qué ministros actúan durante el receso, no cuándo empieza. Las fechas
las fija la ley.

La tupla FERIAS de `calendario.py` sigue existiendo y sigue vacía. Es para las
ferias EXTRAORDINARIAS -en 2020 la Corte declaró una feria sanitaria de un día
para el otro-, que sí se comunican por circular en poderjudicial.gub.uy y que
por definición no están en ninguna norma previa. Esas no son este aviso: una
feria extraordinaria no se anuncia con quince días de anticipación, y quien la
detecta es `anomalia.py`.

MIENTRAS TANTO

{consecuencia}

LA SALIDA DEFINITIVA

Lo que este aviso NO puede cubrir es la feria extraordinaria, que no está en
ninguna norma previa y por lo tanto no se verifica en IMPO. Eso lo cubre
`anomalia.py`: detecta los días hábiles en los que no se movió ningún
expediente, que es la única forma de enterarse el día que ocurre. Hoy el
detector está callado porque con pocos expedientes el silencio de un día no
significa nada.
"""

ENCABEZADO_ANTES = (
    "El calendario judicial vence en {n} días. Hay que verificar el artículo "
    "86 de la Ley 15.750, revisar los días inhábiles del año y extender la "
    "vigencia.")
ENCABEZADO_VENCIDO = (
    "El calendario judicial VENCIÓ. La función de días hábiles está apagada.")

CONSECUENCIA_ANTES = """\
Todo sigue funcionando. Cuando venza, la página y el bot dejan de mostrar
hace cuántos días hábiles que el expediente está donde está."""

CONSECUENCIA_VENCIDO = """\
La página y el bot NO están mostrando hace cuántos días hábiles que el
expediente está donde está. La fecha del último movimiento se sigue viendo;
la cuenta de días, no.

Del lado del usuario esto no se ve como un error: se ve como una línea que
dice menos. Nadie lo va a reportar."""


def armar(remitente, admin, hoy):
    """El mensaje, o None si no corresponde avisar."""
    faltan = calendario.por_caducar(hoy)  # días que faltan, o None si no hay nada que decir
    if faltan is None:
        return None

    vencido = faltan < 0
    asunto = (ASUNTO_VENCIDO if vencido
              else ASUNTO_ANTES.format(n=faltan))
    cuerpo = CUERPO.format(
        encabezado=(ENCABEZADO_VENCIDO if vencido
                    else ENCABEZADO_ANTES.format(n=faltan)),
        hasta=fechas.corta_completa(calendario.VIGENTE_HASTA),
        consecuencia=CONSECUENCIA_VENCIDO if vencido else CONSECUENCIA_ANTES)
    return mod_transporte.armar_mensaje_simple(remitente, admin, asunto, cuerpo)


def enviar(transporte, remitente, admin, hoy):
    """Manda el aviso si corresponde. Devuelve si salió, o None si no tocaba."""
    mensaje = armar(remitente, admin, hoy)
    if mensaje is None:
        return None
    r = transporte.enviar(mensaje)
    if not r.ok:
        log.error("el aviso del calendario no salió: %s", r.error)
    return r.ok
