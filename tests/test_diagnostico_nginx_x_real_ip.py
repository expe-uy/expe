"""B564 (28/10/2026): el diagnóstico del servidor compara el sitio de nginx instalado con el del repo y cuenta `X-Real-IP`.

Detrás de nginx `REMOTE_ADDR` es siempre 127.0.0.1 y la app toma `X-Real-IP`: si el instalado no la pisa, cualquiera
la manda inventada y se saltea el tope por IP. Se corre el bloque real del script con un `git` falso que devuelve
`despliegue/nginx/expe.conf`, contra un instalado con la línea (IGUAL) y otro sin ella (DISTINTO).
LO QUE NO CUBRE: el servidor real; eso lo corre el responsable en el cuarto despliegue. Certbot agrega líneas de TLS al instalado;
por eso se comparan solo las `proxy_set_header`.
"""
import os
import pathlib
import re
import subprocess

RAIZ = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "despliegue" / "diagnostico_servidor.sh"
REPO_CONF = RAIZ / "despliegue" / "nginx" / "expe.conf"


def _bloque():
    texto = SCRIPT.read_text(encoding="utf-8")
    ini = texto.index('echo "-- ¿el sitio de nginx instalado pisa X-Real-IP')
    fin = texto.index('echo "-- ¿quién escucha el puerto')
    return texto[ini:fin]


def _correr(tmp_path, instalado):
    git = tmp_path / "git"
    git.write_text(f"#!/bin/sh\ncat '{REPO_CONF}'\n")
    git.chmod(0o755)
    sitio = tmp_path / "expe.conf"
    sitio.write_text(instalado)
    entorno = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", SITIO_NGINX=str(sitio))
    return subprocess.run(["sh", "-c", _bloque()], env=entorno, capture_output=True, text=True).stdout


def test_igual_con_el_archivo_del_repo_y_con_el_tls_de_certbot_agregado(tmp_path):
    instalado = REPO_CONF.read_text() + "\nserver { listen 443 ssl; ssl_certificate /x; }\n"
    salida = _correr(tmp_path, instalado)
    assert "IGUAL" in salida and "DISTINTO" not in salida
    assert salida.strip().splitlines()[-1] == "1"


def test_distinto_y_cero_si_al_instalado_le_falta_la_linea(tmp_path):
    instalado = re.sub(r"^.*proxy_set_header\s+X-Real-IP.*\n", "", REPO_CONF.read_text(), flags=re.M)
    salida = _correr(tmp_path, instalado)
    assert "DISTINTO" in salida
    assert salida.strip().splitlines()[-1] == "0"


def test_el_conf_del_repo_exige_la_linea_que_pisa_x_real_ip():
    assert re.search(r"^\s*proxy_set_header\s+X-Real-IP\s+\$remote_addr;", REPO_CONF.read_text(), re.M)
