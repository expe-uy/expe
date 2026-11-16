"""Genera `web/static/icono-48.png` (el favicon de 48×48 que pide Google) a partir de `icono-192.png`, el mismo dibujo.

.venv/bin/python scripts/generar_icono_48.py

Herramienta de taller (Playwright): achica con el navegador, sin agregar una dependencia. El PNG resultante se commitea."""
from pathlib import Path

from playwright.sync_api import sync_playwright

ESTATICOS = Path(__file__).resolve().parent.parent / "web" / "static"

with sync_playwright() as p:
    nav = p.chromium.launch()
    pag = nav.new_page(viewport={"width": 48, "height": 48})
    pag.set_content(f'<style>html,body{{margin:0;background:transparent}}img{{width:48px;height:48px;display:block}}</style>'
                    f'<img src="{(ESTATICOS / "icono-192.png").as_uri()}">')
    pag.wait_for_load_state("load")
    pag.screenshot(path=str(ESTATICOS / "icono-48.png"), omit_background=True)
    nav.close()
print(ESTATICOS / "icono-48.png")
