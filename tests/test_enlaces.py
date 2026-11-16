"""Ningún mensaje real puede llevar una dirección local (18/09/2026).

El bot de prueba mandó un enlace a `localhost:5001`, que ahí está bien. Lo que
no estaba bien es que NADA impedía que ese valor saliera en un aviso de
producción: el despacho exigía que `BASE_URL` existiera y no miraba qué decía,
y el bot aceptaba cualquier cosa. El texto estaba bien; el VALOR podía estar mal
y nadie lo habría visto hasta que alguien tocara el enlace.

Por eso no es un test de texto: es un test de ARRANQUE. Contra una base que no
es de prueba, el proceso que manda mensajes no arranca con una dirección local,
con puerto, sin https o vacía.
"""
import os
import re
import subprocess
import sys

import pytest

import enlaces

PRODUCCION = "postgresql:///expe"
PRUEBA = "postgresql:///expe_prueba"

MALAS = ["", "http://expe.com.uy", "https://localhost", "http://localhost:5001",
         "https://127.0.0.1", "https://expe.com.uy:8443", "https://192.168.1.13",
         "https://10.0.0.5", "https://[::1]", "https://mac.local", "expe.com.uy"]


@pytest.mark.parametrize("valor", MALAS)
def test_en_produccion_no_se_acepta_una_direccion_que_no_sea_publica(valor):
    assert enlaces.revisar_base_url({"DATABASE_URL": PRODUCCION, "BASE_URL": valor})


def test_en_produccion_se_acepta_la_publica():
    assert enlaces.revisar_base_url(
        {"DATABASE_URL": PRODUCCION, "BASE_URL": "https://expe.com.uy"}) is None


def test_contra_una_base_de_prueba_localhost_vale():
    """El bot de prueba usa localhost a propósito: la página se abre en la Mac."""
    assert enlaces.revisar_base_url(
        {"DATABASE_URL": PRUEBA, "BASE_URL": "http://localhost:5001"}) is None


def test_en_el_banco_una_ip_que_no_es_de_esta_maquina_no_pasa(monkeypatch):
    """B267 (25/09/2026), y el caso es real: el `BASE_URL` del banco apuntaba a
    una IP de la red de casa que ya no era la de la Mac, así que **todos los
    enlaces que mandaba el bot de prueba apuntaban a otra máquina y no abrían**.
    No falló nada: lo encontró el responsable tocando el enlace de `/ultimos`.

    Una IP privada ajena no es un gusto, es un enlace muerto (14.1)."""
    monkeypatch.setattr(enlaces, "direcciones_de_esta_maquina",
                        lambda: {"192.168.1.13", "127.0.0.1"})
    motivo = enlaces.revisar_base_url(
        {"DATABASE_URL": PRUEBA, "BASE_URL": "http://192.168.1.61:5001"})
    assert motivo and "192.168.1.61" in motivo
    assert enlaces.revisar_base_url(
        {"DATABASE_URL": PRUEBA, "BASE_URL": "http://192.168.1.13:5001"}) is None


@pytest.mark.parametrize("valor", [
    "http://localhost:5001",            # la máquina sola
    "http://127.0.0.1:5001",            # lo mismo, escrito con números
    "http://mi-mac.local:5001",  # el nombre sigue a la máquina
    "https://expe.com.uy",              # un dominio es decisión de quien lo puso
])
def test_en_el_banco_lo_que_no_es_una_ip_de_la_red_sigue_valiendo(valor, monkeypatch):
    """La regla nueva es angosta a propósito: mira SOLO una IP privada. Un
    chequeo que además opinara sobre nombres frenaría al banco por gusto, y un
    chequeo que frena por gusto se desactiva (14.3)."""
    monkeypatch.setattr(enlaces, "direcciones_de_esta_maquina",
                        lambda: {"192.168.1.13"})
    assert enlaces.revisar_base_url(
        {"DATABASE_URL": PRUEBA, "BASE_URL": valor}) is None


def test_si_no_se_pueden_leer_las_direcciones_de_la_maquina_no_acusa(monkeypatch):
    """Un chequeo que no puede mirar no puede acusar: sin poder resolver el
    nombre de la máquina, dejar de arrancar el banco sería frenarlo por no
    saber."""
    monkeypatch.setattr(enlaces, "direcciones_de_esta_maquina", set)
    assert enlaces.revisar_base_url(
        {"DATABASE_URL": PRUEBA, "BASE_URL": "http://192.168.1.61:5001"}) is None


def _arranca(modulo, extra, tmp_path):
    """Corre el proceso en otro intérprete con un entorno de producción y una
    dirección local. `DATABASE_URL` apunta a una base que no existe: si el
    proceso llegara a conectarse, el error sería otro."""
    entorno = {k: v for k, v in os.environ.items()
               if k not in ("BASE_URL", "DATABASE_URL")}
    entorno.update({"DATABASE_URL": "postgresql:///expe_no_existe_nunca", "EXPE_CLAVE_FIRMAS": "ab" * 32,
                    "BASE_URL": "http://localhost:5001", **extra})
    return subprocess.run([sys.executable, "-c", modulo], env=entorno,
                          capture_output=True, text=True, cwd=os.getcwd(), timeout=60)


def _murio_por_el_base_url(r):
    """Que haya muerto POR LA DIRECCIÓN, y no por cualquier otra cosa.

    LOS TRES TESTS DE ABAJO BUSCABAN `"BASE_URL" in r.stderr`, Y ESO NO
    DISTINGUÍA NADA: **`DATABASE_URL` contiene `BASE_URL`**, así que cualquier
    traceback que nombrara la base hacía pasar el test. Lo destapó el harness de
    mutación el 01/10/2026 —el candado de B291 agregó un `connect` al arranque,
    y con la mutación puesta el proceso reventaba ahí y el test seguía verde— y
    es la sexta vez de la forma de 14.4: buscar una grafía en vez del hecho, con
    la subcadena siendo nuestra.

    Ahora se exige la frase del guardia, que es inequívoca, y `BASE_URL` anclado
    en bordes de palabra, que no matchea adentro de `DATABASE_URL`.
    """
    return (re.search(r"\bBASE_URL\b", r.stderr)
            and "no sirve para mandar enlaces a personas" in r.stderr)


def test_el_despacho_no_arranca_con_una_direccion_local(tmp_path):
    r = _arranca("import sys; from sender import envio; sys.argv=['x']; "
                 "sys.exit(envio.main())", {"REMITENTE": "a@b.uy"}, tmp_path)
    assert r.returncode != 0
    assert _murio_por_el_base_url(r), r.stderr


def test_el_bot_no_arranca_con_una_direccion_local(tmp_path):
    r = _arranca("import sys; from telegram import adaptador; sys.argv=['x']; "
                 "sys.exit(adaptador.main())", {"TELEGRAM_TOKEN": "123456:<token>"}, tmp_path)
    assert r.returncode != 0
    assert _murio_por_el_base_url(r), r.stderr


def test_la_web_no_arranca_con_una_direccion_local(tmp_path):
    r = _arranca("import web.app", {}, tmp_path)
    assert r.returncode != 0
    assert _murio_por_el_base_url(r), r.stderr
