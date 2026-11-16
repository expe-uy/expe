"""La clave con que se firman las fichas del antiabuso (la prueba de trabajo y la suma del formulario de contacto).

Una ficha firmada viaja por el navegador, así que quien la fabrique sin la clave no pasa la verificación. Por eso la clave tiene que ser
secreta de verdad: con el código público, cualquier clave derivada de algo que se pueda adivinar (una dirección de base de datos sin
contraseña, por ejemplo) se adivina.

DE DÓNDE SALE. De la variable de entorno `EXPE_CLAVE_FIRMAS`: al menos 64 caracteres al azar (`openssl rand -hex 32`), puesta en el
archivo de entorno del servidor. Cada uso firma con una subclave propia (el nombre del uso entra en el HMAC), así que una ficha de un uso
no sirve en el otro.

SI FALTA. En producción —una base de datos que no es de pruebas— el proceso no arranca: un servidor sin clave aceptaría fichas
fabricadas, y eso no se nota hasta que alguien lo aprovecha. Fuera de producción (los tests y el banco) se usa una clave al azar de
cada proceso: las fichas dejan de valer al reiniciar, que es inofensivo.

Cambiar la clave invalida las fichas en vuelo: la persona vuelve a enviar el formulario.
"""

import hashlib
import hmac
import os
import secrets

import bases

VARIABLE = "EXPE_CLAVE_FIRMAS"
LARGO_MINIMO = 64

FALTA = "falta"
INVALIDA = "invalida"
VENCIDA = "vencida"
USADA = "usada"


def _en_produccion(entorno):
    dsn = entorno.get("DATABASE_URL", "")
    return bool(dsn) and not bases.es_base_de_prueba(dsn)


def leer_clave(entorno=os.environ):
    """La clave del entorno como bytes, o None si no está y no hace falta (fuera de producción). Un error dicho si falta en producción o es corta."""
    valor = entorno.get(VARIABLE, "").strip()
    if valor:
        if len(valor) < LARGO_MINIMO:
            raise RuntimeError(f"{VARIABLE} es demasiado corta: tiene {len(valor)} caracteres y se piden al menos {LARGO_MINIMO} (`openssl rand -hex 32`)")
        return valor.encode()
    if _en_produccion(entorno):
        raise RuntimeError(f"falta {VARIABLE}: sin ella las fichas firmadas del formulario se podrían fabricar (`openssl rand -hex 32`)")
    return None


# Se lee al importar, así que un servidor de producción sin la clave no llega a atender ni un pedido.
_CLAVE = leer_clave() or secrets.token_bytes(32)


def firmar(uso, texto):
    """El HMAC-SHA256 de `texto` con la subclave de `uso`, recortado a 32 caracteres hexadecimales."""
    subclave = hmac.new(_CLAVE, f"expe-firmas|{uso}".encode(), hashlib.sha256).digest()
    return hmac.new(subclave, texto.encode(), hashlib.sha256).hexdigest()[:32]


def iguales(a, b):
    """Comparación de firmas en tiempo constante."""
    return hmac.compare_digest(a, b)
