"""
El corte automático de las consultas interactivas al PJ.

El mismo principio que el backoff del worker, aplicado a lo interactivo. El
worker, cuando el PJ falla, espera más antes de volver a consultar ese
expediente. El bot no puede esperar: tiene a alguien mirando el teléfono, y
atiende de a un mensaje. Con el PJ caído cada consulta espera el plazo entero
antes de rendirse, y todos los que escribieron después esperan detrás.

Con el corte abierto el bot no consulta: las lecturas contestan con lo
guardado y la consulta por número dice que el PJ no responde. Con el PJ caído
cada mensaje cuesta cero en vez de `politicas.SEGUNDOS_ESPERA_LECTURA`.

No se abre con una falla aislada. Una consulta lenta suelta no quiere decir
que el PJ esté caído, y un corte por esa sola consulta dejaría sin servicio a
quien llegue justo después. El umbral y su motivo están en `politicas.py`.

Vive en memoria y por proceso, a propósito: lo usa un solo proceso, el bot, y
lo que protege es su fila. Si el proceso se reinicia, el corte arranca
cerrado, que es el lado seguro: a lo sumo se paga una espera más.
"""

import time

import politicas


class Disyuntor:
    def __init__(self, fallas=None, ventana=None, segundos=None,
                 reloj=time.monotonic):
        self.fallas = politicas.FALLAS_PJ_PARA_CORTAR if fallas is None else fallas
        self.ventana = (politicas.SEGUNDOS_VENTANA_FALLAS_PJ
                        if ventana is None else ventana)
        self.segundos = politicas.SEGUNDOS_CORTE_PJ if segundos is None else segundos
        self.reloj = reloj
        self._seguidas = 0
        self._ultima_falla = None
        self._hasta = None
        self._aperturas = 0

    def cortado(self):
        """True mientras el corte está abierto. Pasado el plazo se vuelve a
        probar: la consulta siguiente va al PJ, y si falla otra vez con la
        anterior dentro de la ventana, se vuelve a cortar."""
        return self._hasta is not None and self.reloj() < self._hasta

    def exito(self):
        """El PJ contestó: las fallas anteriores dejan de contar."""
        self._seguidas = 0
        self._ultima_falla = None

    def falla(self):
        """El PJ no dio una respuesta usable. Devuelve True si abrió el corte."""
        ahora = self.reloj()
        # Seguidas y cerca en el tiempo. Dos fallas separadas por horas, sin
        # ninguna consulta en el medio, no dicen que el PJ esté caído ahora.
        if (self._ultima_falla is not None
                and ahora - self._ultima_falla > self.ventana):
            self._seguidas = 0
        self._seguidas += 1
        self._ultima_falla = ahora
        if self._seguidas >= self.fallas and not self.cortado():
            self._hasta = ahora + self.segundos
            self._seguidas = 0
            self._ultima_falla = None
            self._aperturas += 1
            return True
        return False

    def tomar_aperturas(self):
        """Cuántas veces se abrió desde la última vez que se preguntó.

        Se cuentan acá y se escriben afuera porque la consulta al PJ no tiene
        conexión a la base: el bucle del bot las pasa a `metricas_diarias`
        después de cada mensaje.
        """
        n, self._aperturas = self._aperturas, 0
        return n
