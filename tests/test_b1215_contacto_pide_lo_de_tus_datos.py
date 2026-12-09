"""B1215: /contacto dice, debajo de la primera línea, que ahí también se pide lo de los datos propios."""
import pytest

import politicas
import textos
from tests.test_b627_contacto import montar  # noqa: F401  (fixture)

# El texto del chat (08/12/2026 06:05) más el plazo que aprobó el responsable (B1216, punto 7), escrito acá aparte para que un
# cambio de una palabra dé rojo.
RENGLON = ("También podés pedirnos acá lo que quieras sobre tus datos, por ejemplo que los borremos. "
           "Si es sobre tus datos, te contestamos dentro de cinco días hábiles.")


def test_el_plazo_escrito_es_el_de_la_politica():
    assert politicas.DIAS_HABILES_RESPUESTA_DATOS == 5 and "cinco días hábiles" in textos.CONTACTO_LINEA_TUS_DATOS


@pytest.mark.parametrize("datos", [None, {"nombre": "", "correo": "", "comentario": ""}], ids=["al abrir", "con un error"])
def test_el_renglon_va_justo_debajo_de_la_primera_linea(montar, datos):  # noqa: F811
    cliente, _, _ = montar()
    r = cliente.get("/contacto") if datos is None else cliente.post("/contacto", data=datos)
    esperado = f'<p class="entrada">{textos.CONTACTO_LINEA_INVITA}</p>\n  <p>{RENGLON}</p>\n'
    assert esperado in r.get_data(as_text=True)


def test_axe_a_412_en_los_dos_temas():
    pytest.importorskip("playwright", reason="playwright solo está en la Mac (requirements-dev.txt)")
    pytest.importorskip("axe_playwright_python", reason="axe solo está en la Mac (requirements-dev.txt)")
    from tests.test_axe_paginas import _MOTIVO
    if _MOTIVO:
        pytest.skip(_MOTIVO)
    from scripts import axe_paginas

    lista = [p for p in axe_paginas.escenarios() if p[0] == "contacto (B627)"]
    por_pagina, sin_auditar = axe_paginas.revisar(lista, None, anchos=(412,), temas=("light", "dark"))
    assert not sin_auditar, sin_auditar
    assert len(por_pagina) == 1 and not por_pagina[0][3], por_pagina
