"""B618 (5): un `<h2>` por edicto en la página del edicto (para navegar por encabezados con un lector de pantalla)."""
import pathlib

import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_cada_bloque_de_edicto_abre_con_su_h2_solo_para_lector():
    h = (RAIZ / "web" / "plantillas" / "_edicto_cuerpo.html").read_text(encoding="utf-8")
    assert '<h2 class="solo-lector">{{ textos.EDICTOS_PAGINA_EDICTO_N.format(n=loop.index)' in h
    assert h.index('<div class="dia" id="e-{{ d.grupo.ancla }}">') < h.index('<h2 class="solo-lector">') < h.index("{% if not diferido %}{{ pj.arriba(d) }}")


def test_los_textos_del_encabezado():
    assert textos.EDICTOS_PAGINA_EDICTO_N.format(n=2) == "Edicto 2" and textos.EDICTOS_PAGINA_EDICTO_UNO == "El edicto"
