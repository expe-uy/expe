"""/contacto quedó con la línea que invita y el formulario; el plazo de los pedidos sobre datos está en /privacidad."""
import pytest

import politicas
import textos
from tests.test_contacto import montar  # noqa: F401 (fixture)

def test_el_plazo_de_los_pedidos_sobre_datos_sigue_en_privacidad():
    assert politicas.DIAS_HABILES_RESPUESTA_DATOS == 5 and "Contestamos en cinco días hábiles." in str(textos.PAGINA_PRIVACIDAD_SECCIONES)


@pytest.mark.parametrize("datos", [None, {"nombre": "", "correo": "", "comentario": ""}], ids=["al abrir", "con un error"])
def test_contacto_no_suma_parrafos_sobre_los_datos_ni_el_asesoramiento(montar, datos):  # noqa: F811
    cliente, _, _ = montar()
    r = cliente.get("/contacto") if datos is None else cliente.post("/contacto", data=datos)
    html = r.get_data(as_text=True)
    assert "cinco días hábiles" not in html and "aconsejarte sobre tu juicio" not in html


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
