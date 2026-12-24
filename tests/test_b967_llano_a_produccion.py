"""B967 (el responsable 28/11/2026 22:54): el resumen en lenguaje llano puede salir a producción. La llave es de `politicas`
(`EXPE_LLANO_IA=1`, apagada por defecto) y ya no pide el Poder Judicial inventado; la clave de la API sale del entorno
(en producción, `/etc/expe/env`) y sin ella la web no arranca; /privacidad y /faqs dicen a dónde va el texto, solo con
la llave prendida; cada pedido se cuenta por día y por cómo terminó, sin texto. Sin red."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import llano_ia
import metricas
import politicas
from tests import dobles
from tests.test_b959_llano_ia import CORTA, RESUMEN, Modelo
from tests.test_web import DECRETOS, fila, montar  # noqa: F401  (fixture)
import web.app as mod_app

RAIZ = Path(__file__).resolve().parent.parent


# --- la llave ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entorno, prendida", [
    ({}, False),
    ({"EXPE_LLANO_IA": ""}, False),
    ({"EXPE_LLANO_IA": "1"}, True),
    # La base de producción: ni el Poder Judicial inventado ni una base de prueba hacen falta.
    ({"EXPE_LLANO_IA": "1", "DATABASE_URL": "postgresql:///expe"}, True),
])
def test_la_llave_se_prende_con_1_y_esta_apagada_por_defecto(entorno, prendida):
    assert politicas._llano_ia_activo(entorno) is prendida


@pytest.mark.parametrize("valor", ["0", "si", "true", " 1"])
def test_la_llave_con_otro_valor_no_arranca(valor):
    with pytest.raises(RuntimeError, match="EXPE_LLANO_IA solo acepta 1"):
        politicas._llano_ia_activo({"EXPE_LLANO_IA": valor})


def test_la_llave_que_lee_llano_ia_es_la_de_politicas(monkeypatch):
    """Una sola definición (14.4): si `politicas` dice que no, `habilitado` dice que no aunque la variable esté."""
    monkeypatch.setattr(politicas, "_llano_ia_activo", lambda entorno: False)
    assert llano_ia.habilitado({"EXPE_LLANO_IA": "1"}) is False


# --- la clave ------------------------------------------------------------------------------------------------------

def test_la_clave_sale_del_entorno_y_va_en_la_cabecera(monkeypatch):
    monkeypatch.setenv("EXPE_LLANO_IA", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-de-mentira-b967")
    monkeypatch.delenv("EXPE_PJ_INVENTADO", raising=False)
    c = llano_ia.cliente_del_entorno()
    assert isinstance(c, llano_ia.ClienteAnthropic) and c.clave == "sk-ant-de-mentira-b967"


def test_con_la_llave_apagada_no_hay_cliente_aunque_haya_clave(monkeypatch):
    monkeypatch.delenv("EXPE_LLANO_IA", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-de-mentira-b967")
    assert llano_ia.cliente_del_entorno() is None


def test_prendida_y_sin_clave_la_web_no_arranca_y_no_dice_la_clave():
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY") as e:
        llano_ia.exigir_clave({"EXPE_LLANO_IA": "1"})
    assert "/etc/expe/env" in str(e.value)
    llano_ia.exigir_clave({"EXPE_LLANO_IA": "1", "ANTHROPIC_API_KEY": "sk-ant-de-mentira-b967"})
    llano_ia.exigir_clave({})


def test_crear_app_exige_la_clave(monkeypatch):
    monkeypatch.setenv("EXPE_LLANO_IA", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object())


def _importar_con(entorno_extra, codigo):
    entorno = {k: v for k, v in os.environ.items() if k not in ("EXPE_LLANO_IA", "ANTHROPIC_API_KEY")}
    entorno.update(entorno_extra)
    r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True, env=entorno,
                       timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    return r.stdout


def test_sin_clave_el_worker_y_el_sender_arrancan_igual():
    """La clave la exige la web y nadie más: una clave que falta no puede frenar un aviso (B726, 1)."""
    salida = _importar_con({"EXPE_LLANO_IA": "1"},
                           "import politicas, worker.chequeo, sender.envio; print(politicas.LLANO_IA_ACTIVO)")
    assert salida.split() == ["True"]


# --- las dos oraciones ---------------------------------------------------------------------------------------------

_LEER = ("import json, textos; print(json.dumps({"
         "'faq': 'apretá «' + textos.EXPLICACION_BOTON_IA in ' '.join(' '.join(r for _, r in textos.FAQ).split()), "
         "'priv': any(textos.LLANO_IA_PRIVACIDAD in str(s) for s in textos.PAGINA_PRIVACIDAD_SECCIONES), "
         "'fecha': textos.PRIVACIDAD_ACTUALIZADA}))")


def test_con_la_llave_prendida_faqs_y_privacidad_dicen_a_donde_va_el_texto():
    assert json.loads(_importar_con({"EXPE_LLANO_IA": "1"}, _LEER)) == {
        "faq": True, "priv": True, "fecha": "Última actualización: 14 de diciembre de 2026."}


def test_con_la_llave_apagada_no_hablan_de_un_boton_que_no_esta():
    assert json.loads(_importar_con({}, _LEER)) == {
        "faq": False, "priv": False, "fecha": "Última actualización: 14 de diciembre de 2026."}


def test_la_oracion_del_proveedor_dice_lo_que_pidio_el_responsable():
    import textos
    for frase in (textos.LLANO_IA_PRIVACIDAD,):  # B1355: /faqs ya no nombra al proveedor
        assert f"«{textos.EXPLICACION_BOTON_IA}»" in frase
    # La privacidad nombra al proveedor, bajo «Qué proveedores usamos».
    assert "Anthropic" in textos.LLANO_IA_PRIVACIDAD
    # Del proveedor se afirma solo lo de sus condiciones (bandeja 13/12/2026 19:40), no qué guarda.
    assert "Anthropic, que según sus condiciones no lo usa para entrenar" in textos.LLANO_IA_PRIVACIDAD
    assert "Anthropic no guarda" not in textos.LLANO_IA_PRIVACIDAD


def test_las_paginas_muestran_las_oraciones_con_la_llave_prendida():
    codigo = ("import web.app as a; app = a.crear_app(dsn='postgresql://falso', sesion_pj=object());"
              "c = app.test_client(); import textos, json;"
              "plano = lambda r: ' '.join(r.get_data(as_text=True).split());"
              "print(json.dumps(['apretá «' + textos.EXPLICACION_BOTON_IA in plano(c.get('/faqs?todas=1')),"
              " textos.LLANO_IA_PRIVACIDAD in plano(c.get('/privacidad'))]))")
    salida = _importar_con({"EXPE_LLANO_IA": "1", "ANTHROPIC_API_KEY": "sk-ant-de-mentira-b967"}, codigo)
    assert json.loads(salida.strip().splitlines()[-1]) == [True, True]


# --- la cuenta por día ---------------------------------------------------------------------------------------------

@pytest.fixture
def con_modelo(monkeypatch):
    def _poner(modelo):
        monkeypatch.setattr(llano_ia, "habilitado", lambda entorno=None: True)
        monkeypatch.setattr(llano_ia, "cliente_del_entorno", lambda: modelo)
        return modelo
    return _poner


def _contar_pedido(montar, monkeypatch, modelo):
    cliente, _ = montar(fila(), decretos=DECRETOS, decreto_texto=CORTA)
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: conn)
    cliente.post("/v/tok/explicacion", data={"numero": "3031/2026"})
    return conn


@pytest.mark.parametrize("respuesta, estado", [
    (RESUMEN, llano_ia.OK),
    ("El juzgado le da 10 días a la otra parte.", llano_ia.DESCARTADO),
    (llano_ia.NO_SE_ENTIENDE, llano_ia.NO_ENTENDIBLE),
])
def test_cada_pedido_se_cuenta_por_como_termino(montar, monkeypatch, con_modelo, respuesta, estado):
    con_modelo(Modelo(respuesta))
    conn = _contar_pedido(montar, monkeypatch, None)
    contadas = dobles.contadas(conn)
    assert contadas.count(metricas.llano_ia_resultado(estado)) == 1
    assert [k for k in contadas if k.startswith(metricas.PREFIJO_LLANO_IA)] == [metricas.llano_ia_resultado(estado)]


def test_la_cuenta_no_lleva_texto(montar, monkeypatch, con_modelo):
    con_modelo(Modelo("El juzgado le da 10 días a la otra parte."))
    conn = _contar_pedido(montar, monkeypatch, None)
    escrito = " ".join(str(p) for sql, p in conn.ejecutado if "metricas_diarias" in sql)
    assert "10 días" not in escrito and "Téngase" not in escrito and "3031" not in escrito
    assert "numero que el texto no dice" not in escrito, "el motivo del descarte tampoco va"


def test_con_la_llave_apagada_no_se_cuenta_nada_del_resumen(montar, monkeypatch):
    monkeypatch.delenv("EXPE_LLANO_IA", raising=False)
    conn = _contar_pedido(montar, monkeypatch, None)
    assert not [k for k in dobles.contadas(conn) if k.startswith(metricas.PREFIJO_LLANO_IA)]


def test_un_estado_fuera_de_la_lista_no_se_vuelve_clave():
    with pytest.raises(ValueError):
        metricas.llano_ia_resultado("El juzgado intima")
    assert {metricas.llano_ia_resultado(e) for e in (llano_ia.OK, llano_ia.NO_ENTENDIBLE, llano_ia.SIN_PEDIDO,
                                                       llano_ia.DESCARTADO, llano_ia.FALLO)}


def test_el_resumen_diario_dice_los_pedidos_aunque_esten_en_cero():
    from resumen import job
    from tests.test_resumen import datos
    assert "en lenguaje llano" in job.cuerpo(datos())
    cuerpo = job.cuerpo(datos(conteos={metricas.llano_ia_resultado(llano_ia.OK): 2,
                                       metricas.llano_ia_resultado(llano_ia.DESCARTADO): 1}))
    assert "3 (descartado: 1, ok: 2)" in cuerpo
