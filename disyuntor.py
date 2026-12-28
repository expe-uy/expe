"""El corte automático de las consultas interactivas al PJ. El bot atiende de a un mensaje: con el PJ caído, cada consulta
esperaría el plazo entero y haría cola. Con el corte abierto se contesta con lo guardado.
No se abre con una falla aislada (umbral en `politicas.py`). Vive en memoria del proceso del bot y al reiniciar arranca cerrado.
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
