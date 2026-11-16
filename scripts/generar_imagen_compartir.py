"""Genera `web/static/compartir-1200x630.png`, la imagen del enlace compartido (og:image).

.venv/bin/python scripts/generar_imagen_compartir.py

Sale de la portada real: monta la web con los dobles de los tests, abre `/` en un navegador a 1200×630 y
deja SOLO el isologo de la barra (que en la portada no es el `h1`), agrandado: sin la frase larga de abajo. Así la palabra «expe» tiene EL
MISMO dibujo, fuente y peso que en la portada, y no hay ningún texto nuevo. Herramienta de taller (Playwright,
`requirements-dev.txt`); el PNG resultante se commitea. Datos inventados (R5): no hay ninguno en la portada.
"""

import sys
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

from _pytest.monkeypatch import MonkeyPatch      # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from werkzeug.serving import make_server         # noqa: E402

from scripts import axe_paginas                  # noqa: E402

DESTINO = RAIZ / "web" / "static" / "compartir-1200x630.png"
# Se oculta todo menos el isologo; `zoom` lo agranda sin tocar su estilo.
RECORTE = """
body.portada > :not(header), body.portada header .px-nav { display: none !important; }
body.portada header { border: 0 !important; }
body.portada header .px-barra__fila { min-height: 630px; justify-content: center; }
body.portada header .px-inicio { zoom: 6; }
body.portada { min-height: 630px; height: 630px; overflow: hidden; }
"""


def main():
    mp = MonkeyPatch()
    app, _ = axe_paginas._montar(mp, None)
    servidor = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        nav = p.chromium.launch()
        pag = nav.new_page(viewport={"width": 1200, "height": 630})
        pag.goto(f"http://127.0.0.1:{servidor.server_port}/")
        pag.add_style_tag(content=RECORTE)
        pag.wait_for_timeout(300)
        pag.screenshot(path=str(DESTINO))
        nav.close()
    servidor.shutdown()
    mp.undo()
    print(DESTINO, DESTINO.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
