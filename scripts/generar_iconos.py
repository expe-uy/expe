"""Genera los íconos de la web instalable sin dependencias.

Dibuja los tres hexágonos del isologo (`web/plantillas/_isologo.html`, sin la
palabra) en el dorado de la portada en modo oscuro (`--acento` de
`base.html`, #e8c46a) sobre su negro, y escribe tres PNG en
`web/static/`. Se corre una vez y los PNG se commitean: no corre en producción.
Las coordenadas son las del SVG (viewBox 100x100); si cambian allá, se vuelve a
correr esto.
"""
import struct
import sys
import zlib
from pathlib import Path

HEX = [
    [(71.65, 41.75), (50.00, 54.25), (28.35, 41.75), (28.35, 16.75), (50.00, 4.25), (71.65, 16.75)],
    [(46.63, 83.25), (24.98, 95.75), (3.33, 83.25), (3.33, 58.25), (24.98, 45.75), (46.63, 58.25)],
    [(96.67, 83.25), (75.02, 95.75), (53.37, 83.25), (53.37, 58.25), (75.02, 45.75), (96.67, 58.25)],
]
# El dorado de los hexágonos de la portada, y NO el blanco de la palabra «expe»: el
# ícono salió blanco con el docstring diciendo «el color de la portada».
FONDO, TINTA = (0, 0, 0), (0xe8, 0xc4, 0x6a)


def _dentro(x, y, poly):
    d = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            d = not d
    return d


def _cobertura(px, py, escala, margen):
    n = 3  # Supermuestreo 3x3 para los bordes
    c = 0
    for i in range(n):
        for j in range(n):
            x = (px + (i + .5) / n) / escala
            y = (py + (j + .5) / n) / escala
            # El dibujo ocupa el centro; `margen` es la fracción libre por lado
            x = (x - margen) / (1 - 2 * margen) * 100
            y = (y - margen) / (1 - 2 * margen) * 100
            if any(_dentro(x, y, p) for p in HEX):
                c += 1
    return c / (n * n)


def png(lado, margen):
    filas = []
    for py in range(lado):
        fila = bytearray([0])
        for px in range(lado):
            a = _cobertura(px, py, lado, margen)
            fila += bytes(round(f + (t - f) * a) for f, t in zip(FONDO, TINTA))
        filas.append(bytes(fila))

    def trozo(tipo, datos):
        return (struct.pack(">I", len(datos)) + tipo + datos
                + struct.pack(">I", zlib.crc32(tipo + datos)))
    return (b"\x89PNG\r\n\x1a\n"
            + trozo(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(b"".join(filas), 9))
            + trozo(b"IEND", b""))


if __name__ == "__main__":
    destino = Path(__file__).resolve().parent.parent / "web" / "static"
    # `maskable` pide el dibujo dentro del 80 % central: margen 0,15 por lado.
    for nombre, lado in (("icono-192.png", 192), ("icono-512.png", 512),
                         ("apple-touch-icon.png", 180)):
        (destino / nombre).write_bytes(png(lado, 0.15))
        print(nombre, file=sys.stderr)
