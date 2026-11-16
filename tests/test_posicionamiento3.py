"""B475 (23/10/2026), puntos 1 y 2: la verificación de propiedad en los buscadores y IndexNow.

El tercer punto (el glosario como páginas) NO está acá: ninguna de sus cuatro definiciones tiene aprobación
registrada (ver `informes/PREGUNTA-glosario-20261023-1900.md`)."""

import json
import pathlib
import re
import subprocess
import sys
import textwrap

import pytest

import politicas
from tests.test_web import fila, montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import indexnow  # noqa: E402

CODIGO_G = "abcDEF123_-xyz0123456789"
CODIGO_B = "BING0123456789ABCDEF0123456789AB"


# --- las etiquetas de verificación ----------------------------------------------------------

def test_sin_las_variables_no_sale_ninguna_etiqueta(montar, monkeypatch):
    monkeypatch.delenv("VERIFICACION_GOOGLE", raising=False)
    monkeypatch.delenv("VERIFICACION_BING", raising=False)
    cliente, _ = montar(fila())
    html = cliente.get("/").get_data(as_text=True)
    assert "google-site-verification" not in html and "msvalidate.01" not in html


def test_con_las_variables_salen_las_dos_etiquetas_en_la_portada_y_solo_ahi(montar, monkeypatch):
    monkeypatch.setenv("VERIFICACION_GOOGLE", CODIGO_G)
    monkeypatch.setenv("VERIFICACION_BING", CODIGO_B)
    cliente, _ = montar(fila())
    portada = cliente.get("/").get_data(as_text=True)
    assert f'<meta name="google-site-verification" content="{CODIGO_G}">' in portada
    assert f'<meta name="msvalidate.01" content="{CODIGO_B}">' in portada
    assert "google-site-verification" not in cliente.get("/faqs").get_data(as_text=True)


def test_cada_variable_va_por_separado(montar, monkeypatch):
    monkeypatch.setenv("VERIFICACION_GOOGLE", CODIGO_G)
    monkeypatch.delenv("VERIFICACION_BING", raising=False)
    portada = montar(fila())[0].get("/").get_data(as_text=True)
    assert "google-site-verification" in portada and "msvalidate.01" not in portada


@pytest.mark.parametrize("malo", ['"><script>x</script>', "con espacios y cosas", "corto", "a" * 200])
def test_un_valor_que_no_es_un_codigo_se_descarta(montar, monkeypatch, malo):
    monkeypatch.setenv("VERIFICACION_GOOGLE", malo)
    portada = montar(fila())[0].get("/").get_data(as_text=True)
    assert "google-site-verification" not in portada and "<script>x" not in portada


# --- IndexNow --------------------------------------------------------------------------------

def test_la_clave_se_sirve_en_su_propio_archivo_en_texto_plano(montar):
    cliente, _ = montar(fila())
    r = cliente.get(f"/{politicas.INDEXNOW_CLAVE}.txt")
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("text/plain")
    assert r.get_data(as_text=True) == politicas.INDEXNOW_CLAVE
    assert re.fullmatch(r"[0-9a-f]{32}", politicas.INDEXNOW_CLAVE)


SITEMAP = ('<urlset><url><loc>https://ej.uy/</loc></url><url><loc>https://ej.uy/faqs</loc></url></urlset>')


class R:
    def __init__(self, codigo=200, texto=""):
        self.status_code, self.text = codigo, texto

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(str(self.status_code))


class Sesion:
    def __init__(self, sitemap=None, respuesta=202):
        self.sitemap, self.respuesta, self.posts = sitemap or R(200, SITEMAP), respuesta, []

    def get(self, url, **kw):
        assert url == "https://ej.uy/sitemap.xml"
        return self.sitemap

    def post(self, url, data=None, **kw):
        self.posts.append((url, json.loads(data)))
        return R(self.respuesta)


def test_avisa_una_vez_las_paginas_del_sitemap_con_la_clave():
    s = Sesion()
    assert indexnow.main(["--base", "https://ej.uy/"], sesion=s) == 0
    assert len(s.posts) == 1
    url, cuerpo = s.posts[0]
    assert url == indexnow.ENDPOINT
    assert cuerpo == {"host": "ej.uy", "key": politicas.INDEXNOW_CLAVE,
                      "keyLocation": f"https://ej.uy/{politicas.INDEXNOW_CLAVE}.txt",
                      "urlList": ["https://ej.uy/", "https://ej.uy/faqs"]}


@pytest.mark.parametrize("codigo,sale", [(200, 0), (202, 0), (400, 1), (403, 1), (429, 1), (500, 1)])
def test_solo_200_y_202_son_aceptados(codigo, sale):
    assert indexnow.main(["--base", "https://ej.uy"], sesion=Sesion(respuesta=codigo)) == sale


def test_sin_sitemap_no_se_avisa_nada():
    s = Sesion(sitemap=R(500))
    assert indexnow.main(["--base", "https://ej.uy"], sesion=s) == 1 and s.posts == []
    s = Sesion(sitemap=R(200, "<urlset></urlset>"))
    assert indexnow.main(["--base", "https://ej.uy"], sesion=s) == 1 and s.posts == []


def test_las_direcciones_que_salen_son_las_del_sitemap_de_verdad(montar):
    """El sitemap real (que sale de `INDEXABLES`) es lo que se avisa: no hay una segunda lista."""
    cliente, _ = montar(fila())
    xml = cliente.get("/sitemap.xml").get_data(as_text=True)

    class Real(Sesion):
        def get(self, url, **kw):
            return R(200, xml)
    s = Real()
    # la base del montaje es la de los tests, que el sitemap ya trae adentro
    base = re.search(r"<loc>(https?://[^/<]+)", xml).group(1)
    s.get = lambda url, **kw: R(200, xml)
    assert indexnow.main(["--base", base], sesion=s) == 0
    assert s.posts[0][1]["urlList"] == re.findall(r"<loc>([^<]+)</loc>", xml)
    assert not any("token" in u or "/v/" in u for u in s.posts[0][1]["urlList"])


# --- desplegar.sh: avisa una vez, después de lo sano, y nunca frena ---------------------------

GUION = (RAIZ / "despliegue" / "desplegar.sh").read_text()
FUNCION = GUION[GUION.index("# INDEXNOW-INICIO"):GUION.index("# INDEXNOW-FIN")]


def _correr(tmp_path, env_texto, python_sale):
    """Corre `avisar_indexnow` con `sudo` transparente, un `/etc/expe/env` falso y un python que sale con `python_sale`."""
    repo = tmp_path / "repo"
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "indexnow.py").write_text("")
    py = repo / ".venv" / "bin" / "python"
    py.write_text(f'#!/bin/sh\necho "LLAMADO $@" >> "{tmp_path}/llamadas"\nexit {python_sale}\n')
    py.chmod(0o755)
    envf = tmp_path / "env"
    envf.write_text(env_texto)
    guion = tmp_path / "p.sh"
    guion.write_text(textwrap.dedent(f'''\
        REPO={repo}
        ENV_EXPE={envf}
        sudo() {{ if [ "$1" = -u ]; then shift 2; fi; if [ "$1" = grep ]; then shift; grep "$@" | sed 's#/etc/expe/env#X#' ; return; fi; "$@"; }}
        ''') + FUNCION + "\navisar_indexnow\necho \"salida=$?\"\n")
    r = subprocess.run(["sh", str(guion)], capture_output=True, text=True)
    llamadas = (tmp_path / "llamadas").read_text() if (tmp_path / "llamadas").exists() else ""
    return r, llamadas


def test_con_base_url_llama_una_vez_al_script_con_la_base(tmp_path):
    r, llamadas = _correr(tmp_path, 'BASE_URL="https://expe.com.uy"\n', 0)
    assert llamadas.count("LLAMADO") == 1 and "--base https://expe.com.uy" in llamadas
    assert "salida=0" in r.stdout and "AVISO" not in r.stderr


def test_si_el_script_falla_el_despliegue_solo_imprime_un_aviso_y_sigue(tmp_path):
    r, _ = _correr(tmp_path, "BASE_URL=https://expe.com.uy\n", 1)
    assert "AVISO: IndexNow no aceptó" in r.stderr and "salida=0" in r.stdout


def test_sin_base_url_no_avisa_y_lo_dice(tmp_path):
    r, llamadas = _correr(tmp_path, "OTRA=1\n", 0)
    assert llamadas == "" and "sin BASE_URL" in r.stderr and "salida=0" in r.stdout


def test_el_aviso_va_despues_de_la_puerta_de_salud_y_nunca_la_condiciona():
    assert GUION.index("puerta_salud.py") < GUION.index("avisar_indexnow || true")
    assert GUION.index("avisar_indexnow || true") < GUION.index('echo "desplegado:')
