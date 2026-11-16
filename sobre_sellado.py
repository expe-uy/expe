"""Un sobre sellado: el servidor cifra con una clave PÚBLICA y no puede volver a abrirlo.

X25519 efímera + HKDF-SHA256 + AES-256-GCM, con `cryptography` (ya es dependencia). Formato: 1 byte de versión, 32 de clave efímera, 12 de nonce, el resto
es el texto cifrado con su etiqueta. La clave privada vive solo en la máquina de quien lee (`scripts/leer_ataques.py`): ni en el repo ni en el servidor.
"""
import base64
import os

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VERSION = 1
_INFO = b"expe-ataques-v1"
_RAW = dict(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)


def generar_par():
    """(privada, publica) en base64 de 32 bytes cada una."""
    priv = X25519PrivateKey.generate()
    privada = priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    return base64.b64encode(privada).decode(), base64.b64encode(priv.public_key().public_bytes(**_RAW)).decode()


def _clave(compartida, efimera_pub, destinatario_pub):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=efimera_pub + destinatario_pub, info=_INFO).derive(compartida)


def sellar(publica_b64, datos):
    """Cifra `datos` (bytes) para quien tiene la privada de `publica_b64`."""
    dest = base64.b64decode(publica_b64)
    efimera = X25519PrivateKey.generate()
    efimera_pub = efimera.public_key().public_bytes(**_RAW)
    clave = _clave(efimera.exchange(X25519PublicKey.from_public_bytes(dest)), efimera_pub, dest)
    nonce = os.urandom(12)
    return bytes([VERSION]) + efimera_pub + nonce + AESGCM(clave).encrypt(nonce, datos, None)


def abrir(privada_b64, sobre):
    """Lo contrario de `sellar`. Levanta `ValueError` si el sobre no es de esta clave o está alterado."""
    sobre = bytes(sobre)
    if len(sobre) < 1 + 32 + 12 + 16 or sobre[0] != VERSION:
        raise ValueError("sobre ilegible")
    efimera_pub, nonce, cifrado = sobre[1:33], sobre[33:45], sobre[45:]
    priv = X25519PrivateKey.from_private_bytes(base64.b64decode(privada_b64))
    dest = priv.public_key().public_bytes(**_RAW)
    clave = _clave(priv.exchange(X25519PublicKey.from_public_bytes(efimera_pub)), efimera_pub, dest)
    try:
        return AESGCM(clave).decrypt(nonce, cifrado, None)
    except Exception:
        raise ValueError("sobre ilegible") from None
