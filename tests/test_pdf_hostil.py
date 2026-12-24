"""B519 (26/10/2026, hallazgo 2.a de B360 parte 3): el lector de PDF tiene techo de bytes, de páginas y de memoria.

LOS PDF SE FABRICAN ACÁ, sin binarios en el repo (R5). Qué se afirma:
  - la descarga corta al pasar el tope de bytes, mirando `Content-Length` y por pedazos, sin cargar el cuerpo entero;
  - un PDF que pasa el tope se trata como una publicación NO LEÍDA (no como «sin publicación», no como LEÍDA);
  - una publicación con más páginas que el tope no se extrae, y `se_puede_abrir` dice que no;
  - en Linux la extracción corre en un hijo con `RLIMIT_AS` y una bomba de descompresión se vuelve «no leída»;
  - lo que se loguea es la CLASE de la excepción, nunca su mensaje (R8, R2).
LOS NÚMEROS SALEN DE `politicas`, que los trae con su medición; acá se bajan para no fabricar archivos enormes.
"""
import io
import logging
import pathlib
import sys
import zlib
from datetime import date

import pytest

import archivo_edictos as ae
import consulta_edictos
import edictos
import pdf_acotado
import politicas
import resultado_edictos
from tests.test_archivo_edictos import CON_PDF, Resp, Sesion, cliente, pdf_valido


def pdf_de_paginas(n):
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(n):
        w.add_blank_page(width=100, height=100)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def pdf_bomba(megas):
    """Un PDF chico en disco cuya página, al descomprimirse, ocupa `megas` MB de ceros (FlateDecode)."""
    inflado = zlib.compress(b"\x00" * (megas * 1024 * 1024))
    objetos = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Contents 4 0 R >>",
               b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(inflado) + inflado + b"\nendstream"]
    salida, posiciones = b"%PDF-1.4\n", []
    for i, o in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    inicio = len(salida)
    salida += b"xref\n0 5\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % p for p in posiciones)
    return salida + b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % inicio


class CuerpoEnPedazos:
    """Una respuesta con `iter_content`: cuenta cuántos pedazos se pidieron, para probar que se corta SIN leer todo."""

    def __init__(self, pedazos, headers=None):
        self.headers = headers or {}
        self.pedidos = 0
        self._pedazos, self.cerrada = pedazos, False

    def iter_content(self, chunk_size=1):
        for p in self._pedazos:
            self.pedidos += 1
            yield p

    def close(self):
        self.cerrada = True


# --- 1. el tope de bytes ----------------------------------------------------

def test_el_encabezado_que_declara_mas_del_tope_corta_sin_leer_nada(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BYTES_PDF_EDICTO", 1000)
    r = CuerpoEnPedazos([b"x" * 10] * 5, headers={"Content-Length": "5000"})
    with pytest.raises(pdf_acotado.PdfDemasiadoGrande):
        pdf_acotado.contenido_acotado(r)
    assert r.pedidos == 0 and r.cerrada


def test_el_cuerpo_que_pasa_el_tope_se_corta_antes_de_leerlo_entero(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BYTES_PDF_EDICTO", 1000)
    r = CuerpoEnPedazos([b"x" * 400] * 100)
    with pytest.raises(pdf_acotado.PdfDemasiadoGrande):
        pdf_acotado.contenido_acotado(r)
    assert r.pedidos == 3, "paró en el pedazo que pasó el tope, no leyó los 100"
    assert r.cerrada


def test_un_cuerpo_dentro_del_tope_se_devuelve_entero(monkeypatch):
    assert pdf_acotado.contenido_acotado(CuerpoEnPedazos([b"%PDF", b"-1.4"])) == b"%PDF-1.4"
    assert pdf_acotado.contenido_acotado(Resp(content=b"%PDF-1.4")) == b"%PDF-1.4"


def test_un_cuerpo_gigante_sin_iter_content_tambien_corta(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BYTES_PDF_EDICTO", 10)
    with pytest.raises(pdf_acotado.PdfDemasiadoGrande):
        pdf_acotado.contenido_acotado(Resp(content=b"%PDF" + b"x" * 100))


def test_un_pdf_que_pasa_el_tope_es_una_publicacion_NO_LEIDA_y_no_se_loguea_el_contenido(monkeypatch, caplog):
    monkeypatch.setattr(politicas, "MAX_BYTES_PDF_EDICTO", 50)
    caplog.set_level(logging.DEBUG)
    class Anotando(Sesion):
        def get(self, url, **kw):
            self.kw_pdf = kw if url.startswith(ae.URL_PDF) else getattr(self, "kw_pdf", None)
            return super().get(url, **kw)
    s = Anotando(CON_PDF, Resp(content=b"%PDF-1.4 " + b"CONTENIDO-SECRETO" * 20))
    estado, numero, datos = cliente(s).publicacion(date(2099, 1, 5))
    assert s.kw_pdf.get("stream") is True, "el PDF se baja en stream para poder cortar"
    assert estado != ae.LEIDA and estado != ae.SIN_PUBLICACION and datos is None
    assert "CONTENIDO-SECRETO" not in caplog.text and "PdfDemasiadoGrande" in caplog.text


def test_bajar_pdf_con_un_cuerpo_gigante_devuelve_None(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BYTES_PDF_EDICTO", 50)
    consulta = consulta_edictos.Consulta(estado=consulta_edictos.OK, direccion_pdf="https://x/y.pdf") \
        if hasattr(consulta_edictos, "Consulta") else None
    if consulta is None:
        pytest.skip("la forma de `Consulta` cambió: este caso lo cubre `contenido_acotado`")
    pedidos = []

    class S:
        def get(self, url, **kw):
            pedidos.append(kw)
            return Resp(content=b"%PDF" + b"x" * 500)
    assert consulta_edictos.bajar_pdf(S(), consulta, pausa=0, dormir=lambda s: None) is None
    assert pedidos and pedidos[0].get("stream") is True, "se baja en stream para poder cortar"


# --- 2. el tope de páginas --------------------------------------------------

def test_una_publicacion_con_mas_paginas_que_el_tope_no_se_extrae(monkeypatch):
    monkeypatch.setenv("EXPE_PDF_SIN_HIJO", "1")
    monkeypatch.setattr(politicas, "MAX_PAGINAS_PDF_EDICTO", 100)
    datos = pdf_de_paginas(150)
    assert ae.se_puede_abrir(datos) is False
    with pytest.raises(pdf_acotado.PdfDemasiadoGrande):
        edictos.paginas_de_pdf(datos)
    # y quien lee en vivo ya la trata como no leída: ni una ficha ni una excepción
    assert resultado_edictos.fichas(datos, date(2099, 1, 5), 1, edictos.PorNombre("Inventado", "Ana")) is None  # B596 (H16): None y no ([], 0)


def test_una_publicacion_dentro_del_tope_se_extrae_igual(monkeypatch):
    monkeypatch.setenv("EXPE_PDF_SIN_HIJO", "1")
    datos = pdf_valido()
    assert ae.se_puede_abrir(datos) is True
    assert [i for i, _ in edictos.paginas_de_pdf(datos)] == [0]


# --- 3. el techo de memoria, en Linux ---------------------------------------

linux = pytest.mark.skipif(not sys.platform.startswith("linux"),
                           reason="RLIMIT_AS no se aplica en macOS: este techo se ejerce en Linux (CI y servidor)")


@linux
def test_en_linux_la_extraccion_corre_en_un_hijo_y_da_lo_mismo_que_en_este_proceso(monkeypatch):
    datos = pdf_de_paginas(3)
    monkeypatch.setenv("EXPE_PDF_SIN_HIJO", "1")
    en_proceso = edictos.paginas_de_pdf(datos)
    monkeypatch.delenv("EXPE_PDF_SIN_HIJO")
    assert edictos._extraer_en_hijo() is True
    assert edictos.paginas_de_pdf(datos) == en_proceso


@linux
def test_en_linux_una_bomba_de_descompresion_es_una_publicacion_no_leida_y_no_mata_al_proceso(monkeypatch):
    monkeypatch.delenv("EXPE_PDF_SIN_HIJO", raising=False)
    monkeypatch.setattr(politicas, "MAX_MEMORIA_EXTRACCION_PDF", 700 * 1024 * 1024)
    datos = pdf_bomba(900)
    assert len(datos) < 5 * 1024 * 1024, "la bomba pesa unos KB en disco"
    with pytest.raises(pdf_acotado.PdfDemasiadoGrande):
        edictos.paginas_de_pdf(datos)


def test_el_protocolo_del_hijo_anda_en_cualquier_sistema_sin_limite(monkeypatch):
    """El camino hijo (lanzar, pasar el pedido, leer la respuesta) se ejerce acá con el límite en 0 («sin límite», que es lo único que
    macOS admite); lo que `RLIMIT_AS` hace de verdad lo ejercen los tests de Linux."""
    monkeypatch.setattr(politicas, "MAX_MEMORIA_EXTRACCION_PDF", 0)
    datos = pdf_de_paginas(2)
    assert edictos._paginas_en_hijo(datos, None) == edictos._paginas_de_pdf(datos, None)
    assert edictos._paginas_en_hijo(datos, (1, 1)) == edictos._paginas_de_pdf(datos, (1, 1))


def test_el_hijo_que_falla_devuelve_la_clase_del_error_y_nunca_su_mensaje(monkeypatch):
    monkeypatch.setattr(politicas, "MAX_MEMORIA_EXTRACCION_PDF", 0)
    with pytest.raises(pdf_acotado.PdfDemasiadoGrande) as e:
        edictos._paginas_en_hijo(b"esto no es un pdf SECRETO-DEL-CUERPO", None)
    assert "SECRETO-DEL-CUERPO" not in str(e.value)
    assert "Pdf" in str(e.value) or "Error" in str(e.value)


def test_fuera_de_linux_o_con_la_variable_la_extraccion_no_lanza_un_hijo(monkeypatch):
    monkeypatch.setenv("EXPE_PDF_SIN_HIJO", "1")
    assert edictos._extraer_en_hijo() is False


# --- 4. el log del decreto --------------------------------------------------

def test_el_log_de_un_decreto_que_no_se_pudo_traer_lleva_solo_la_clase(monkeypatch, caplog):
    from web import decreto
    caplog.set_level(logging.DEBUG)

    class Rota:
        pass

    def consultar(session, ep, iue, nro):
        raise ValueError("TEXTO-DEL-DECRETO-QUE-VIAJA-EN-EL-MENSAJE")
    monkeypatch.setattr(decreto.pj, "consultar_decreto", consultar)
    assert decreto.traer(Rota(), "1-12345/2025", "1/2026").estado == decreto.CAIDO
    assert "TEXTO-DEL-DECRETO" not in caplog.text and "ValueError" in caplog.text


def test_el_padre_y_el_hijo_no_se_pasan_pickle():
    """Lo que sale del hijo viene de leer un PDF ajeno: se transporta como JSON, nunca con pickle."""
    for modulo in ("edictos.py", "pdf_hijo.py"):
        fuente = (pathlib.Path(__file__).resolve().parents[1] / modulo).read_text(encoding="utf-8")
        assert "import pickle" not in fuente and "pickle.loads" not in fuente, modulo
