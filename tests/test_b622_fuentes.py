"""B622 (01/11/2026, el responsable, texto literal): la frase de las dos fuentes en la página del edicto. El texto se escribe ACÁ, literal (14.3).

B639 (el responsable, 02/11/2026): la frase pasa a ser más corta: «También podés verlo en el Poder Judicial: en Edictos, buscando el número {iue}, o en Expedientes.»"""
import re

import textos
from tests import test_web
from tests.test_web import IUE_EDICTO, _con_iues, montar  # noqa: F401  (fixture)


def _frase(html):
    p = re.search(r'<p class="fuentes">(.*?)</p>', html, re.S).group(1)
    return p, " ".join(re.sub(r"<[^>]+>", "", p).split())


def test_con_el_enlace_al_expediente_la_frase_es_la_de_responsable_y_solo_edictos_y_expedientes_son_enlaces(montar, monkeypatch):
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=[])
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    crudo, plano = _frase(html)
    assert plano == f"También podés verlo en el Poder Judicial: en Edictos, buscando el número {IUE_EDICTO}, o en Expedientes."
    enlaces = re.findall(r"<a [^>]*>(.*?)</a>", crudo, re.S)
    assert [" ".join(e.split()) for e in enlaces] == ["Edictos", "Expedientes"]
    assert "Poder Judicial" not in " ".join(enlaces)


def test_sin_el_enlace_al_expediente_la_frase_termina_en_el_numero_con_su_punto():
    """«, o en Expedientes» va DENTRO del `if enlace`: sin enlace al expediente no queda un «, o en» colgado."""
    import pathlib
    plantilla = (pathlib.Path(__file__).resolve().parent.parent / "web" / "plantillas" / "_edicto_cuerpo.html").read_text(encoding="utf-8")
    m = re.search(r"\{%- if enlace_pj %\}(.*?)\{% endif %\}\.</p>", plantilla, re.S)
    assert m and "EDICTOS_VER_FUENTES_O" in m.group(1) and "EDICTOS_VER_FUENTES_PJ" in m.group(1) and "EDICTOS_VER_FUENTES_DESPUES" in m.group(1)
    assert plantilla.count("EDICTOS_VER_FUENTES_DESPUES") == 1
    assert textos.EDICTOS_VER_FUENTES_IUE == ", buscando el número {iue}" and textos.EDICTOS_VER_FUENTES_O == ", o en " and textos.EDICTOS_VER_FUENTES_DESPUES == ""
