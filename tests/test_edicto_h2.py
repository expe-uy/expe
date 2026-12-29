"""Un `<h2>` por edicto en la página del edicto (para navegar por encabezados con un lector de pantalla)."""
import pathlib

import textos

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_cada_bloque_de_edicto_abre_con_su_h2_y_con_varios_se_ve():
    h = (RAIZ / "web" / "plantillas" / "_edicto_cuerpo.html").read_text(encoding="utf-8")
    # El título es el rubro y el juzgado; sin ninguno de los dos queda «Edicto N de M».
    assert "<h2>{% if d.grupo.tipo %}{{ d.grupo.tipo | capitalize }}" in h and "{%- elif detalles | length > 1 %}{{ textos.EDICTOS_PAGINA_EDICTO_N" in h
    assert h.index('id="e-{{ d.grupo.ancla }}">') < h.index("<h2>") < h.index('<div class="dia">') < h.index("{% if not diferido %}{{ pj.arriba(d, con_numero=False) }}")


def test_los_textos_del_encabezado():
    assert textos.EDICTOS_PAGINA_EDICTO_N.format(n=2, total=3) == "Edicto 2 de 3" and textos.EDICTOS_PAGINA_EDICTO_UNO == "El edicto"
