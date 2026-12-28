#!/usr/bin/env python3
"""El isotipo de expe como PNG, generado con las constantes de la hoja de estilos para que no se separen. Para Telegram va a
sangre, porque recorta en círculo.
  python3 scripts/logo.py [--invertido] [--forma cuadrado] [--lado 256]
"""

import argparse
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

# Los mismos valores que `web/plantillas/base.html`. Si allá cambian, acá
# también: son la marca, no una decoración de esta imagen.
ORO = "#e8c46a"  # --Acento, tema oscuro
TINTA = "#12120e"  # --Fondo, tema oscuro
ORO_OSCURO = "#7a5500"  # --Acento, tema claro
HUESO = "#f7f5f2"  # --Fondo, tema claro

CHROME = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "chromium", "chromium-browser",
]

# SVG y no una caja CSS, porque centrar la caja del glifo deja la letra corrida. La versión apilada (isotipo arriba, palabra
# abajo) entra en el círculo del perfil de Telegram: el contenido va entre el 16% y el 84% del lado.
PERFIL = """<!doctype html><meta charset="utf-8"><style>
  html, body {{ margin: 0; padding: 0; background: {ambiente}; }}
</style>
<svg xmlns="http://www.w3.org/2000/svg" width="{lado}" height="{lado}"
     viewBox="0 0 100 100">
  <rect width="100" height="100" fill="{ambiente}"/>
  <rect x="33" y="20" width="34" height="34" rx="9" fill="{fondo}"/>
  <text x="50" y="37.5" fill="{letra}"
        text-anchor="middle" dominant-baseline="central"
        font-family="system-ui, -apple-system, 'Segoe UI', sans-serif"
        font-weight="800" font-size="21">E</text>
  <text x="50" y="70" text-anchor="middle" dominant-baseline="central"
        font-family="system-ui, -apple-system, 'Segoe UI', sans-serif"
        font-weight="700" font-size="17" letter-spacing="-0.3">
    <tspan fill="{palabra}">expe</tspan><tspan fill="{fondo}">.UY</tspan>
  </text>
</svg>"""

MARCA = """<!doctype html><meta charset="utf-8"><style>
  html, body {{ margin: 0; padding: 0; background: {ambiente}; }}
</style>
<svg xmlns="http://www.w3.org/2000/svg" width="{ancho}" height="{alto}"
     viewBox="0 0 340 100">
  <rect width="340" height="100" fill="{ambiente}"/>
  <rect x="14" y="22" width="56" height="56" rx="14" fill="{fondo}"/>
  <text x="42" y="50" fill="{letra}"
        text-anchor="middle" dominant-baseline="central"
        font-family="system-ui, -apple-system, 'Segoe UI', sans-serif"
        font-weight="800" font-size="34">E</text>
  <text x="86" y="50" dominant-baseline="central"
        font-family="system-ui, -apple-system, 'Segoe UI', sans-serif"
        font-weight="700" font-size="38" letter-spacing="-0.5">
    <tspan fill="{palabra}">expe</tspan><tspan fill="{fondo}">.UY</tspan>
  </text>
</svg>"""

PAGINA = """<!doctype html><meta charset="utf-8"><style>
  html, body {{ margin: 0; padding: 0; background: transparent; }}
</style>
<svg xmlns="http://www.w3.org/2000/svg" width="{lado}" height="{lado}"
     viewBox="0 0 100 100">
  <rect width="100" height="100" rx="{radio}" fill="{fondo}"/>
  <text x="50" y="50" fill="{letra}"
        text-anchor="middle" dominant-baseline="central"
        font-family="system-ui, -apple-system, 'Segoe UI', sans-serif"
        font-weight="800" font-size="72">E</text>
</svg>"""


def chrome():
    for c in CHROME:
        if pathlib.Path(c).exists() or shutil.which(c):
            return c
    return None


def _paleta(invertido):
    if invertido:
        return HUESO, TINTA, ORO_OSCURO, HUESO  # Ambiente, palabra, iso, letra
    return TINTA, HUESO, ORO, TINTA


def html_perfil(lado, invertido):
    """Cuadrada y con la palabra, para una foto de perfil."""
    ambiente, palabra, fondo, letra = _paleta(invertido)
    return PERFIL.format(lado=lado, ambiente=ambiente, palabra=palabra,
                         fondo=fondo, letra=letra)


def html_marca(ancho, invertido):
    """La marca horizontal (isotipo y palabra) para encabezados o firmas. No sirve de avatar, porque el recorte circular se come la
    palabra.
    """
    if invertido:
        ambiente, palabra = HUESO, TINTA
        fondo, letra = ORO_OSCURO, HUESO
    else:
        ambiente, palabra = TINTA, HUESO
        fondo, letra = ORO, TINTA
    alto = round(ancho * 100 / 340)
    return MARCA.format(ancho=ancho, alto=alto, ambiente=ambiente,
                        fondo=fondo, letra=letra, palabra=palabra), alto


def html(lado, forma, invertido):
    fondo, letra = (ORO, TINTA) if not invertido else (TINTA, ORO)
    if invertido:
        # En claro el oro oscuro sobre hueso es el par que usa la página.
        fondo, letra = TINTA, ORO
    # El radio va en unidades del viewBox (100), no en píxeles: así el mismo
    # SVG sirve para cualquier tamaño.
    radio = 0 if forma == "avatar" else 22
    return PAGINA.format(lado=lado, fondo=fondo, letra=letra, radio=radio)


def render(pagina, salida, ancho, alto=None):
    exe = chrome()
    if exe is None:
        print("No encontré Chrome ni Chromium.", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        fuente = pathlib.Path(tmp) / "iso.html"
        fuente.write_text(pagina, encoding="utf-8")
        salida.parent.mkdir(parents=True, exist_ok=True)
        if salida.exists():
            salida.unlink()
        proc = subprocess.Popen(
            [exe, "--headless", "--disable-gpu", "--hide-scrollbars",
             f"--screenshot={salida}",
             f"--window-size={ancho},{alto or ancho}",
             "--default-background-color=00000000", f"file://{fuente}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Mismo problema que el PDF: Chrome headless escribe el archivo y a
        # veces no termina. Se espera al ARCHIVO y después se lo mata.
        for _ in range(100):
            time.sleep(0.1)
            if salida.exists() and salida.stat().st_size:
                break
        time.sleep(0.3)
        proc.terminate()
    if not salida.exists():
        print("Chrome no escribió el archivo", file=sys.stderr)
        return 1
    print(f"{salida}  ({salida.stat().st_size // 1024} KB, "
          f"{ancho}x{alto or ancho}px)")
    return 0


def main():
    ap = argparse.ArgumentParser(description="El isotipo de expe, en PNG.")
    ap.add_argument("-o", "--salida")
    ap.add_argument("--lado", type=int, default=512,
                    help="Telegram recomienda 512")
    ap.add_argument("--forma",
                    choices=("avatar", "perfil", "cuadrado", "marca"),
                    default="avatar",
                    help="avatar va a sangre; cuadrado lleva las esquinas "
                         "redondeadas de la página; perfil es cuadrada y con "
                         "la palabra; marca es horizontal y NO sirve de "
                         "avatar")
    ap.add_argument("--invertido", action="store_true",
                    help="letra dorada sobre tinta, en vez de tinta sobre oro")
    args = ap.parse_args()

    nombre = f"expeuy-{args.forma}{'-invertido' if args.invertido else ''}.png"
    salida = pathlib.Path(args.salida or f"local/{nombre}")

    if args.forma == "perfil":
        return render(html_perfil(args.lado, args.invertido), salida,
                      args.lado)

    if args.forma == "marca":
        # La marca es horizontal, así que `--lado` es el ANCHO y el alto sale
        # de la proporción. Por defecto sale más grande: la palabra necesita
        # píxeles para leerse.
        ancho = args.lado if args.lado != 512 else 1360
        pagina, alto = html_marca(ancho, args.invertido)
        return render(pagina, salida, ancho, alto)

    return render(html(args.lado, args.forma, args.invertido), salida,
                  args.lado)


if __name__ == "__main__":
    sys.exit(main())
