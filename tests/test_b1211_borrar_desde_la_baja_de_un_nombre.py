"""B1211: la página que confirma la baja de un nombre dice cómo pedir que se borre todo, con el enlace a /contacto."""
import html
import re

import pytest

from tests.test_edictos_apagar_web import cliente  # noqa: F401  (fixture)
from tests.test_vigilar_nombre_web import web  # noqa: F401  (fixture)

# El texto que decidió el chat (08/12/2026 03:05), escrito acá aparte para que un cambio de una palabra dé rojo.
RENGLON = "Si además querés que borremos todos tus datos, escribinos desde expe.com.uy/contacto."
ENLACE = '<a href="https://expe.com.uy/contacto" rel="noreferrer">expe.com.uy/contacto</a>'


def _lleva_el_renglon(pagina):
    assert ENLACE in pagina
    assert RENGLON in " ".join(html.unescape(re.sub(r"<[^>]+>", "", pagina)).split())


def test_la_baja_desde_el_correo_lo_dice(cliente):  # noqa: F811
    http, repo = cliente()
    _lleva_el_renglon(http.post("/e/tok/apagar").get_data(as_text=True))
    assert repo.apagados == [(7, 11)]


def test_la_baja_desde_la_lista_de_nombres_lo_dice(web):  # noqa: F811
    cliente_de, estado = web
    estado["buscados"] = [{"id": 12, "alias": "yo", "rastreo_pedido_at": None, "rastreo_hecho_at": None,
                            "solo_busqueda": False}]
    _lleva_el_renglon(cliente_de(True).post("/v/tok/buscar-nombre/apagar", data={"id": "12"}).get_data(as_text=True))
    assert estado["apagados"] == [(7, 12)]


def test_antes_de_confirmar_no_va(cliente):  # noqa: F811
    http, _ = cliente()
    assert "borremos todos tus datos" not in http.get("/e/tok/apagar").get_data(as_text=True)


def test_axe_a_412_en_los_dos_temas():
    pytest.importorskip("playwright", reason="playwright solo está en la Mac (requirements-dev.txt)")
    pytest.importorskip("axe_playwright_python", reason="axe solo está en la Mac (requirements-dev.txt)")
    from tests.test_axe_paginas import _MOTIVO
    if _MOTIVO:
        pytest.skip(_MOTIVO)
    import dobles
    from scripts import axe_paginas
    from tests.test_edictos_apagar_web import FILA, Repo
    from web import app as mod_app

    def preparar(mp):
        mp.setattr(mod_app, "repo", Repo(FILA))
        mp.setattr(mod_app.psycopg, "connect", lambda *a, **k: dobles.ConexionFalsa())
        return mod_app.crear_app(dsn="postgresql://inventada/expe_test")

    lista = [("baja de un nombre, hecha", ("post", "/e/tok/apagar", {}), preparar)]
    por_pagina, sin_auditar = axe_paginas.revisar(lista, None, anchos=(412,), temas=("light", "dark"))
    assert not sin_auditar, sin_auditar
    assert len(por_pagina) == 1 and not por_pagina[0][3], por_pagina
