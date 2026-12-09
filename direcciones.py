"""
Las direcciones de contacto del proyecto, y cuándo se probó que llegan.

Son tres y no se mezclan:

- `contacto@`, institucional: el Poder Judicial, División Tecnología, los
  consultorios. Va en el User-Agent y en el mail a División Tecnología.
- `hola@`, para usuarios. Va en `/faqs`.
- `privacidad@`, para los pedidos de una persona sobre sus datos personales.

Las tres son alias de reenvío, no casillas que el sistema lea. El reenvío lo
hace ImprovMX: ANTEL solo publica los MX. A dónde
reenvían se describe y no se escribe: la casilla personal de quien opera expe no
va en el repo.

La fecha no dice hasta cuándo anda, dice cuándo se probó. Un reenvío se puede
caer mañana. `politicas.DIAS_VALIDEZ_VERIFICACION_DIRECCION` es cada cuánto se
vuelve a probar, no una garantía, y es el corolario de R5: se declara cubierto
solo lo que alguien verificó.

Una dirección publicada que rebota es peor que no tener ninguna. Por eso
`hola@` se publica solo con la verificación al día, y el resumen diario avisa
antes de que venza y todos los días mientras una esté sin verificar.

Para verificar una: mandarle un mail de prueba desde afuera y, si llega, poner
la fecha en `verificada_el`.
"""

from dataclasses import dataclass
from datetime import date, timedelta

import fechas
import politicas

SIN_VERIFICAR, VENCIDA, POR_VENCER, VIGENTE = (
    "sin_verificar", "vencida", "por_vencer", "vigente")


@dataclass(frozen=True)
class Direccion:
    direccion: str
    para: str
    donde: str
    reenvia_a: str
    # Si una página la ofrece a usuarios. Solo esas se dejan de mostrar cuando
    # la verificación no está al día.
    se_publica: bool
    verificada_el: date | None


# Cada una se prueba así: los MX de ImprovMX publicados en ANTEL, y un mail de
# prueba mandado desde afuera que llega. La prueba es manual: el sistema no manda
# ningún mail.
CONTACTO = Direccion(
    direccion="contacto@expe.com.uy",
    para="instituciones",
    donde="el User-Agent hacia el Poder Judicial y el mail a División Tecnología",
    reenvia_a="la casilla personal de quien opera expe, que no va en el repo",
    se_publica=False,
    verificada_el=date(2026, 12, 8),
)

HOLA = Direccion(
    direccion="hola@expe.com.uy",
    para="usuarios",
    donde="/faqs, en «¿Cómo los contacto?»",
    reenvia_a="la casilla personal de quien opera expe, que no va en el repo",
    se_publica=True,
    # Se publica: tiene los MX de ImprovMX y el mail de prueba llega.
    verificada_el=date(2026, 12, 8),
)

# Para los pedidos sobre datos personales: un pedido sobre los datos de alguien no puede caer mezclado con
# sugerencias en `hola@`. Sin verificación no se publicaría, y el resumen lo
# diría todos los días.
PRIVACIDAD = Direccion(
    direccion="privacidad@expe.com.uy",
    para="usuarios, para pedidos sobre sus datos personales",
    donde="«¿Cómo cuidan mis datos?», en el párrafo de la ley",
    reenvia_a="la casilla personal de quien opera expe, que no va en el repo; la lee solo esa persona",
    se_publica=True,
    # Un alias de ImprovMX; la fecha es la de su prueba a mano.
    verificada_el=date(2026, 9, 21),
)

# A dónde llega el formulario de contacto: una sola constante, y nunca una dirección que venga del formulario. Es `contacto@`, el alias que reenvía a la casilla de quien opera expe.
DESTINO_FORMULARIO_CONTACTO = CONTACTO.direccion

TODAS = (CONTACTO, HOLA, PRIVACIDAD)


def estado(d, hoy=None):
    """(estado, días que faltan para volver a probarla o None)."""
    hoy = hoy or fechas.hoy()
    if d.verificada_el is None:
        return SIN_VERIFICAR, None
    vence = d.verificada_el + timedelta(
        days=politicas.DIAS_VALIDEZ_VERIFICACION_DIRECCION)
    faltan = (vence - hoy).days
    if faltan < 0:
        return VENCIDA, faltan
    if faltan <= politicas.DIAS_AVISO_VERIFICACION_DIRECCION:
        return POR_VENCER, faltan
    return VIGENTE, faltan


def publicable(d, hoy=None):
    return estado(d, hoy)[0] in (VIGENTE, POR_VENCER)
