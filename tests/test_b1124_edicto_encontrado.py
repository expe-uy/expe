"""Lo que salió mal en el correo y la página del edicto encontrado.

Datos inventados (R5)."""

import re
from pathlib import Path

import pytest

import edictos
import politicas
import tanda_edictos
import textos
from bot import repositorio as bot_repo
from sender import edictos as envio_edictos
from tests.test_b1123_primero_el_detalle import _enlace, _pedir, _plano, web  # noqa: F401 (la fixture)
from tests.test_integracion import base  # noqa: F401 (la fixture que usa `web`)
from tests.test_web import IUE_EDICTO, IUE_OTRA, NUMERO_EDICTO, _con_iues, montar  # noqa: F401

RAIZ = Path(__file__).resolve().parent.parent
MARCADOR = re.compile(r"nombre \d|\{[^}\n]*\}")


# (a) -------------------------------------------------------------------------------------------------------------

def test_el_alias_que_pone_la_base_se_reconoce_como_automatico(web):
    """La función y el `insert` que arma «nombre N» tienen que hablar de lo mismo."""
    conn = web[2]
    usuario = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    seg = bot_repo._insertar_seguimiento(conn, usuario, "PRUEBA INVENTADA", "ANA", False, False, None)
    alias = conn.execute("select alias from edictos_seguimientos where id = %s", (seg,)).fetchone()[0]
    assert bot_repo.es_alias_automatico(alias), alias
    for propio in ("Mamá", "nombre de mamá", "Mi nombre 1", None, ""):
        assert not bot_repo.es_alias_automatico(propio), propio


def test_el_correo_del_edicto_ya_vigilado_no_lleva_el_alias_automatico(web, monkeypatch):
    """El caso de la captura: la búsqueda creada por la web, sin alias elegido, y su correo de detalle."""
    cliente, falso, conn, _ = web
    # Cuando la búsqueda no se puede hacer en el momento, el resultado sale por correo.
    monkeypatch.setattr(tanda_edictos, "buscar_en_el_momento", lambda conn, seg_id: False)
    cliente.post(_pedir(cliente, falso, hay=False)[1])
    assert conn.execute("select alias, solo_busqueda from edictos_seguimientos").fetchone() == ("nombre 1", False)
    correo = falso.enviados[-1]
    cuerpo = _plano(correo)
    _enlace(cuerpo, r"/e/[\w-]+")
    assert "Podría ser de otra persona con un nombre similar." in cuerpo
    for parte in (correo["Subject"], cuerpo, correo.get_body(("html",)).get_content()):
        assert "nombre 1" not in parte
    assert not MARCADOR.search(correo["Subject"] + cuerpo)


@pytest.mark.parametrize("motivo", [envio_edictos.NUEVO, envio_edictos.RASTREO])
def test_sin_alias_el_correo_por_nombre_no_repite_el_asunto(motivo):
    aviso = {"motivo": motivo, "suscripcion_id": None, "publicaciones": [5]}
    corto = envio_edictos._cuerpo_corto(aviso, None, False, "https://ejemplo.invalid")
    assert corto.startswith("Podría ser de otra persona con un nombre similar.")


# (b) -------------------------------------------------------------------------------------------------------------

def test_la_espera_de_cada_pregunta_nace_oculta(montar, monkeypatch):
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO])
    html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
    plantilla = (RAIZ / "web/plantillas/_edicto_cuerpo.html").read_text()
    assert '<p class="tenue pj-espera cargando" hidden>' in plantilla
    for espera in re.findall(r"<p [^>]*pj-espera[^>]*>", html):
        assert re.search(r"\shidden>", espera), espera


def test_ninguna_regla_de_la_hoja_le_gana_al_hidden_de_la_espera():
    """La causa: `.cargando:not([hidden])` pone `display: flex` y le ganaba a la regla que la escondía."""
    hoja = (RAIZ / "web/static/base.css").read_text()
    assert not re.search(r"\.pj-espera[^{}]*\{[^}]*display", hoja)
    assert ".cargando:not([hidden]) { display: flex" in hoja


def test_el_script_saca_el_hidden_al_pedir_y_lo_repone_al_dibujar():
    js = (RAIZ / "web/static/edicto.js").read_text()
    abrir = js[js.index("function abrir("):js.index("function cerrar(")]
    cerrar = js[js.index("function cerrar("):js.index("function completar(")]
    assert "espera_de(zona, true)" in abrir and "espera_de(zona, false)" in cerrar


# (c) -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("canales,correo", [({"telegram"}, False), ({"email"}, True)])
def test_seguir_desde_el_edicto_habla_del_canal_de_la_cuenta(montar, monkeypatch, canales, correo):
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO, IUE_OTRA])
    monkeypatch.setattr(repo, "tipos_de_destino", lambda conn, usuario_id: canales, raising=False)
    listo = " ".join(cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/1").get_data(as_text=True).split())
    assert IUE_OTRA in listo
    assert ("por correo" in listo) == correo
    assert "/m/" not in listo, "la credencial de la cuenta sigue saliendo solo por correo"


@pytest.mark.parametrize("canales,correo", [({"telegram"}, False), ({"email"}, True)])
def test_con_el_tope_el_correo_no_nombra_el_comando_de_baja(montar, monkeypatch, canales, correo):
    llenas = [f"99{i}-99999/2099" for i in range(politicas.TOPE_EXPEDIENTES)]
    cliente, repo, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO], seguidas=llenas)
    monkeypatch.setattr(repo, "tipos_de_destino", lambda conn, usuario_id: canales, raising=False)
    for respuesta in (cliente.get("/e/tok?completo=1"), cliente.post(f"/e/tok/seguir/5/{NUMERO_EDICTO}/0")):
        pagina = " ".join(respuesta.get_data(as_text=True).split())
        assert textos.EDICTOS_SEGUIR_TOPE in pagina
        assert f"«{textos.CORREO_ENLACE_BAJA}»" not in pagina


# (d) -------------------------------------------------------------------------------------------------------------

def test_el_texto_mostrado_no_lleva_el_numero_de_pagina_ni_la_seccion():
    texto = ("EMPLAZAMIENTOS\r\nPor disposición del juzgado inventado se cita\r\npágina 72 de 199\r\n"
             "EMPLAZAMIENTOS\r\na quienes se consideren con derechos.\r\n72página de199\r\n"
             "Figura en la página 3 de 5 del libro inventado.")
    assert edictos.sin_restos_de_pdf(texto) == (
        "Por disposición del juzgado inventado se cita\na quienes se consideren con derechos.\n"
        "Figura en la página 3 de 5 del libro inventado.")


def test_una_linea_con_nombre_de_seccion_lejos_de_un_corte_de_pagina_se_queda():
    texto = "Se hace saber lo siguiente:\nDIVORCIOS\ny nada más."
    assert edictos.sin_restos_de_pdf(texto) == texto
    assert edictos.sin_restos_de_pdf(None) is None


def test_la_ficha_que_se_dibuja_pasa_por_la_limpieza():
    codigo = (RAIZ / "resultado_edictos.py").read_text()
    assert "edictos.reflujo(edictos.sin_restos_de_pdf(edictos.cuerpo_sin_firma(e)))" in codigo


# (e) -------------------------------------------------------------------------------------------------------------

def test_hasta_cuando_estuvo_publicado_se_entiende_solo():
    assert textos.EDICTOS_PAGINA_HASTA_SITIO.format(hasta="10/06/2099") == (
        "Estuvo publicado en el sitio del Poder Judicial hasta el 10/06/2099.")
