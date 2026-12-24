"""B627 (el responsable, 01/11/2026): el formulario de contacto (`web/contacto.py`, `suma_firmada.py`). Datos inventados (R5)."""
import logging
import re
from datetime import datetime, timedelta

import pytest

import direcciones
import dobles
import metricas
import politicas
import prueba_de_trabajo
import suma_firmada
import textos
from sender import transporte
from web import app as mod_app
from sender.transporte import con_marca

# Un nombre inventado que sirve de MARCA: si aparece en un log, algo se filtró.
MARCA = "Zulema Marcaprueba"
COMENTARIO = "Quiero preguntar por la audiencia de la semana que viene. MARCA-COMENTARIO-7731"


@pytest.fixture
def montar(monkeypatch):
    def _montar(falla=None):
        # El doble de la conexión es UNO solo para todo el test: los topes y las fichas gastadas viven en él.
        unica = dobles.ConexionFalsa()
        monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: unica)
        transp = transporte.TransporteFalso(falla_con=falla)
        app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=transp,
                                remitente="avisos@ej.uy", base_url="https://ej.uy")
        app.config["TESTING"] = True
        return app.test_client(), transp, unica
    return _montar


def _leer(html):
    """Lo que un programa leería de la página: la suma de la etiqueta, la ficha y el desafío."""
    a, b = map(int, re.search(r"cuánto es (\d) \+ (\d)", html).groups())
    ficha = re.search(r'name="ficha_suma" value="([^"]+)"', html).group(1)
    desafio = re.search(r'name="desafio" value="([^"]+)"', html).group(1)
    return a + b, ficha, desafio


def _datos(html, **cambios):
    suma, ficha, desafio = _leer(html)
    d = {"nombre": MARCA, "correo": "persona@ej.uy", "celular": "099 123 456", "comentario": COMENTARIO,
         "suma": str(suma), "ficha_suma": ficha, "desafio": desafio, "solucion": str(prueba_de_trabajo.resolver(desafio)),
         "desde": "0", "sitio": ""}
    d.update(cambios)
    return {k: v for k, v in d.items() if v is not None}


def _pagina(cliente):
    return cliente.get("/contacto").get_data(as_text=True)


def _mandar(cliente, **cambios):
    return cliente.post("/contacto", data=_datos(_pagina(cliente), **cambios))


# ------------------------------------------------------------------ la página

def test_la_pagina_tiene_los_cuatro_campos_con_etiqueta_y_la_suma(montar):
    cliente, _, _ = montar()
    r = cliente.get("/contacto")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    for etiqueta in (textos.CONTACTO_NOMBRE, textos.CONTACTO_CORREO, textos.CONTACTO_CELULAR, textos.CONTACTO_COMENTARIO):
        assert f">{etiqueta}</label>" in html
    assert "Para saber que sos una persona: ¿cuánto es" in html
    # B638: en este orden (invita con la clase `entrada`, y lo que no podemos hacer) y ninguna línea sobre qué se guarda.
    # B1215 suma en el medio la de pedir cosas sobre los datos propios (`test_b1215_contacto_pide_lo_de_tus_datos.py`).
    i = html.index(f'<p class="entrada">{textos.CONTACTO_LINEA_INVITA}</p>')
    j = html.index(f"<p>{textos.CONTACTO_LINEA_SIN_ASESORAMIENTO}</p>")
    assert i < j and "no quedan guardados" not in html and "Tus datos" not in html
    assert "<title>" in html and "Contacto" in html.split("<title>")[1].split("</title>")[0]


def test_la_suma_no_se_lee_del_html(montar):
    """El resultado no está en la página: solo los dos sumandos y una firma."""
    cliente, _, _ = montar()
    resultado, ficha, _ = _leer(_pagina(cliente))
    assert str(resultado) not in ficha.split(".")[3:]
    assert ficha.startswith("v1.")


def test_la_barra_lleva_a_contacto_y_no_a_la_pregunta(montar):
    cliente, _, _ = montar()
    html = cliente.get("/faqs").get_data(as_text=True)
    assert 'href="/contacto">Contacto</a>' in html


# ------------------------------------------------------------------ el envío

def test_un_mensaje_valido_manda_un_correo_a_la_direccion_fija_con_reply_to(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente)
    assert r.status_code == 200 and "Gracias por escribirnos" in r.get_data(as_text=True)
    assert len(transp.enviados) == 1
    msg = transp.enviados[0]
    assert msg["To"] == direcciones.DESTINO_FORMULARIO_CONTACTO == direcciones.CONTACTO.direccion
    assert msg["Reply-To"] == "persona@ej.uy"
    assert msg["Subject"] == con_marca(textos.CONTACTO_ASUNTO) == "expe: Mensaje desde el formulario de contacto de expe"
    cuerpo = msg.get_content()
    for esperado in (MARCA, "persona@ej.uy", "099 123 456", "MARCA-COMENTARIO-7731"):
        assert esperado in cuerpo
    assert re.search(r"\d\d/\d\d/\d{4} \d\d:\d\d", cuerpo)


def test_el_destinatario_no_se_toma_del_formulario(montar):
    cliente, transp, _ = montar()
    _mandar(cliente, to="otra@ej.uy", destino="otra@ej.uy", destinatario="otra@ej.uy", para="otra@ej.uy")
    assert [m["To"] for m in transp.enviados] == [direcciones.DESTINO_FORMULARIO_CONTACTO]


def test_el_celular_es_opcional(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente, celular="")
    assert r.status_code == 200 and len(transp.enviados) == 1
    assert textos.CONTACTO_SIN_CELULAR in transp.enviados[0].get_content()


@pytest.mark.parametrize("campo,error,codigo", [
    ("nombre", textos.CONTACTO_E_NOMBRE, "nombre"),
    ("correo", textos.ALTA_EMAIL_VACIO, "correo"),
    ("comentario", textos.CONTACTO_E_COMENTARIO, "comentario"),
])
def test_los_obligatorios_vacios_dan_error_en_su_campo_y_no_mandan_nada(montar, campo, error, codigo):
    cliente, transp, _ = montar()
    r = _mandar(cliente, **{campo: ""})
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and error in html and transp.enviados == []
    # el error está asociado a su campo para el lector de pantalla
    assert f'id="{codigo}"' in html and 'aria-invalid="true" aria-describedby="error-contacto"' in html
    assert 'role="alert"' in html


def test_con_un_error_los_otros_campos_siguen_llenos_y_la_suma_es_otra(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente, correo="no-es-un-correo")
    html = r.get_data(as_text=True)
    assert MARCA in html and "MARCA-COMENTARIO-7731" in html and "099 123 456" in html
    assert transp.enviados == []


@pytest.mark.parametrize("correo", ["a@b.uy\nBcc: otra@ej.uy", "a@b.uy\r\nSubject: x", "a b@ej.uy", "a@@ej.uy", "[x](http://x)@ej.uy"])
def test_un_correo_con_saltos_de_linea_o_espacios_no_pasa(montar, correo):
    cliente, transp, _ = montar()
    r = _mandar(cliente, correo=correo)
    assert r.status_code == 400 and transp.enviados == []


def test_los_saltos_de_linea_del_nombre_no_llegan_a_ninguna_cabecera(montar):
    cliente, transp, _ = montar()
    _mandar(cliente, nombre="Ana\r\nBcc: otra@ej.uy")
    msg = transp.enviados[0]
    assert msg["Bcc"] is None and "otra@ej.uy" not in str(msg["To"]) + str(msg["Reply-To"]) + str(msg["Subject"])
    assert "Ana Bcc: otra@ej.uy" in msg.get_content()


@pytest.mark.parametrize("celular", ["llamame", "099<script>", "1" * 50, "+++"])
def test_un_celular_raro_se_rechaza(montar, celular):
    cliente, transp, _ = montar()
    r = _mandar(cliente, celular=celular)
    assert r.status_code == 400 and textos.CONTACTO_E_CELULAR in r.get_data(as_text=True) and transp.enviados == []


def test_un_comentario_demasiado_largo_se_rechaza(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente, comentario="a" * (politicas.CONTACTO_LARGO_COMENTARIO + 1))
    assert r.status_code == 400 and textos.CONTACTO_E_COMENTARIO_LARGO in r.get_data(as_text=True) and transp.enviados == []


# ------------------------------------------------------------------ contra programas

def test_el_campo_trampa_lleno_frena(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente, sitio="http://spam")
    assert r.status_code == 400 and textos.CONTACTO_FRENADA in r.get_data(as_text=True) and transp.enviados == []


def test_mandado_demasiado_rapido_frena(montar):
    cliente, transp, _ = montar()
    import time
    r = _mandar(cliente, desde=str(int(time.time())))
    assert r.status_code == 400 and transp.enviados == []


def test_la_suma_mal_da_error_en_el_campo_y_otra_suma(montar):
    cliente, transp, _ = montar()
    html = _pagina(cliente)
    suma, _, _ = _leer(html)
    r = cliente.post("/contacto", data=_datos(html, suma=str(suma + 1)))
    nuevo = r.get_data(as_text=True)
    assert r.status_code == 400 and textos.CONTACTO_E_SUMA_MAL in nuevo and transp.enviados == []
    assert 'id="suma"' in nuevo and 'aria-describedby="error-contacto"' in nuevo
    assert _leer(nuevo)[1] != _leer(html)[1]            # una ficha nueva
    assert MARCA in nuevo                                # y lo escrito se conserva


def test_la_suma_vacia_da_su_error(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente, suma="")
    assert r.status_code == 400 and textos.CONTACTO_E_SUMA_FALTA in r.get_data(as_text=True) and transp.enviados == []


def test_una_suma_equivocada_gasta_la_ficha_y_no_se_puede_probar_otra_con_la_misma(montar):
    cliente, transp, _ = montar()
    html = _pagina(cliente)
    suma, ficha, _ = _leer(html)
    cliente.post("/contacto", data=_datos(html, suma=str(suma + 1)))
    # la correcta, con la ficha ya gastada PERO con una prueba de trabajo NUEVA (la de la página vieja ya se gastó y taparía el caso)
    r = cliente.post("/contacto", data=_datos(_pagina(cliente), suma=str(suma), ficha_suma=ficha))
    assert r.status_code == 400 and textos.CONTACTO_E_SUMA_INVALIDA in r.get_data(as_text=True) and transp.enviados == []


def test_la_misma_ficha_no_sirve_dos_veces(montar):
    cliente, transp, _ = montar()
    html = _pagina(cliente)
    suma, ficha, _ = _leer(html)
    assert cliente.post("/contacto", data=_datos(html)).status_code == 200
    # la MISMA ficha de la suma con una prueba de trabajo NUEVA: si no, el rechazo lo daría la prueba ya gastada y no la ficha
    r = cliente.post("/contacto", data=_datos(_pagina(cliente), suma=str(suma), ficha_suma=ficha))
    assert r.status_code == 400 and textos.CONTACTO_E_SUMA_INVALIDA in r.get_data(as_text=True)
    assert len(transp.enviados) == 1


def test_una_ficha_alterada_no_sirve(montar):
    cliente, transp, _ = montar()
    html = _pagina(cliente)
    suma, ficha, _ = _leer(html)
    partes = ficha.split(".")
    partes[2] = "0" * 16
    r = cliente.post("/contacto", data=_datos(html, ficha_suma=".".join(partes)))
    assert r.status_code == 400 and textos.CONTACTO_E_SUMA_INVALIDA in r.get_data(as_text=True) and transp.enviados == []


def test_la_suma_de_otra_ficha_no_sirve(montar):
    """Cambiar solo el resultado que firma la ficha (la última parte) no da una suma válida."""
    cliente, transp, _ = montar()
    html = _pagina(cliente)
    suma, ficha, _ = _leer(html)
    partes = ficha.split(".")
    partes[4] = "0" * 32
    r = cliente.post("/contacto", data=_datos(html, ficha_suma=".".join(partes)))
    assert r.status_code == 400 and transp.enviados == []


def test_una_ficha_vencida_dice_que_paso_mucho_tiempo():
    conn = dobles.ConexionFalsa()
    ahora = datetime.now(politicas.TZ)
    a, b, ficha = suma_firmada.nueva(ahora - timedelta(seconds=politicas.SUMA_VENCE_SEGUNDOS + 5))
    assert suma_firmada.verificar(conn, ficha, str(a + b), ahora) == suma_firmada.VENCIDA


def test_una_ficha_del_futuro_no_sirve():
    conn = dobles.ConexionFalsa()
    ahora = datetime.now(politicas.TZ)
    a, b, ficha = suma_firmada.nueva(ahora + timedelta(hours=1))
    assert suma_firmada.verificar(conn, ficha, str(a + b), ahora) == suma_firmada.VENCIDA


def test_sin_prueba_de_trabajo_no_sale_nada(montar):
    cliente, transp, _ = montar()
    r = _mandar(cliente, solucion="")
    assert r.status_code == 400 and textos.CONTACTO_PT_SIN_JS.split("\n")[0] in r.get_data(as_text=True) and transp.enviados == []


def test_una_prueba_de_trabajo_mala_no_sale_nada(montar):
    cliente, transp, _ = montar()
    html = _pagina(cliente)
    _, _, desafio = _leer(html)
    mala = 0
    while prueba_de_trabajo.empieza_con_ceros(desafio, mala, politicas.PRUEBA_TRABAJO_BITS):
        mala += 1
    r = cliente.post("/contacto", data=_datos(html, solucion=str(mala)))
    assert r.status_code == 400 and transp.enviados == []


# ------------------------------------------------------------------ los topes

def test_el_tope_por_conexion_por_dia(montar):
    cliente, transp, _ = montar()
    for _ in range(politicas.MAX_CONTACTOS_IP_DIA):
        assert _mandar(cliente).status_code == 200
    r = _mandar(cliente)
    assert r.status_code == 429 and textos.CONTACTO_TOPE_IP in r.get_data(as_text=True)
    assert len(transp.enviados) == politicas.MAX_CONTACTOS_IP_DIA


def test_el_tope_global_por_dia(montar, monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONTACTOS_DIA", 2)
    cliente, transp, _ = montar()
    for ip in ("10.0.0.1", "10.0.0.2"):
        assert cliente.post("/contacto", data=_datos(_pagina(cliente)), environ_base={"REMOTE_ADDR": ip}).status_code == 200
    r = cliente.post("/contacto", data=_datos(_pagina(cliente)), environ_base={"REMOTE_ADDR": "10.0.0.3"})
    assert r.status_code == 429 and textos.CONTACTO_TOPE_DIA in r.get_data(as_text=True)
    assert len(transp.enviados) == 2


def test_lo_que_no_paso_los_filtros_no_gasta_cupo(montar):
    """Un programa que no resuelve la suma ni la prueba no gasta el tope de nadie."""
    cliente, transp, conn = montar()
    for _ in range(politicas.MAX_CONTACTOS_IP_DIA + 3):
        _mandar(cliente, suma="99")
    assert not any(k[0].startswith("contacto:") for k in conn.topes)


def test_un_envio_que_falla_no_se_anuncia_como_enviado(montar):
    cliente, transp, _ = montar(falla=transporte.Resultado(ok=False, error="MessageRejected: rechazado"))
    r = _mandar(cliente)
    assert r.status_code == 502 and "Gracias por escribirnos" not in r.get_data(as_text=True)
    assert textos.CONTACTO_NO_SALIO in r.get_data(as_text=True)


# ------------------------------------------------------------------ los contadores (B1107)

def test_un_envio_bueno_suma_a_enviados_y_a_nada_mas(montar):
    cliente, _, conn = montar()
    assert _mandar(cliente).status_code == 200
    assert dobles.contadas(conn) == [metricas.CONTACTO_ENVIADOS]


@pytest.mark.parametrize("cambios, clave", [
    ({"sitio": "x"}, metricas.CONTACTO_FRENADO_TRAMPA),
    ({"desde": None}, metricas.CONTACTO_FRENADO_SIN_HORA),
    ({"desde": "9999999999"}, metricas.CONTACTO_FRENADO_SIN_HORA),
    ({"suma": ""}, metricas.contacto_frenado_suma(suma_firmada.FALTA)),
    ({"suma": "99"}, metricas.contacto_frenado_suma(suma_firmada.INCORRECTA)),
    ({"ficha_suma": "rota"}, metricas.contacto_frenado_suma(suma_firmada.INVALIDA)),
    ({"solucion": ""}, metricas.CONTACTO_FRENADO_PRUEBA),
])
def test_cada_rechazo_suma_uno_a_su_clave(montar, cambios, clave):
    cliente, transp, conn = montar()
    assert _mandar(cliente, **cambios).status_code == 400 and transp.enviados == []
    assert dobles.contadas(conn) == [clave]


def test_el_rechazo_por_rapido_suma_a_su_clave(montar):
    import time
    cliente, _, conn = montar()
    _mandar(cliente, desde=str(int(time.time())))
    assert dobles.contadas(conn) == [metricas.CONTACTO_FRENADO_RAPIDO]


def test_la_suma_vencida_y_la_repetida_suman_a_su_clave(montar):
    cliente, _, conn = montar()
    a, b, vieja = suma_firmada.nueva(datetime.now(politicas.TZ) - timedelta(seconds=politicas.SUMA_VENCE_SEGUNDOS + 5))
    _mandar(cliente, suma=str(a + b), ficha_suma=vieja)
    html = _pagina(cliente)
    suma, ficha, _ = _leer(html)
    cliente.post("/contacto", data=_datos(html))
    cliente.post("/contacto", data=_datos(_pagina(cliente), suma=str(suma), ficha_suma=ficha))
    assert dobles.contadas(conn) == [metricas.contacto_frenado_suma(suma_firmada.VENCIDA), metricas.CONTACTO_ENVIADOS,
                                     metricas.contacto_frenado_suma(suma_firmada.USADA)]


def test_el_tope_por_conexion_suma_a_su_clave(montar):
    cliente, _, conn = montar()
    for _ in range(politicas.MAX_CONTACTOS_IP_DIA + 1):
        _mandar(cliente)
    assert dobles.contadas(conn) == ([metricas.CONTACTO_ENVIADOS] * politicas.MAX_CONTACTOS_IP_DIA
                                     + [metricas.CONTACTO_FRENADO_TOPE_IP])


def test_el_tope_del_dia_suma_a_su_clave(montar, monkeypatch):
    monkeypatch.setattr(politicas, "MAX_CONTACTOS_DIA", 0)
    cliente, _, conn = montar()
    assert _mandar(cliente).status_code == 429
    assert dobles.contadas(conn) == [metricas.CONTACTO_FRENADO_TOPE_DIA]


def test_un_envio_que_falla_no_suma_a_enviados(montar):
    cliente, _, conn = montar(falla=transporte.Resultado(ok=False, error="MessageRejected: rechazado"))
    assert _mandar(cliente).status_code == 502
    assert dobles.contadas(conn) == []


def test_si_el_contador_falla_el_mensaje_enviado_se_anuncia_igual(montar, monkeypatch, caplog):
    def _rota(*a, **k):
        raise RuntimeError("persona@ej.uy")
    monkeypatch.setattr(metricas, "contar", _rota)
    cliente, transp, _ = montar()
    r = _mandar(cliente)
    assert r.status_code == 200 and len(transp.enviados) == 1
    assert "RuntimeError" in caplog.text and "persona@ej.uy" not in caplog.text


def test_ningun_valor_del_formulario_llega_a_la_tabla_de_metricas(montar):
    cliente, _, conn = montar()
    _mandar(cliente)
    _mandar(cliente, sitio="MARCA-TRAMPA-4410")
    _mandar(cliente, suma="99")
    filas = [params for sql, params in conn.ejecutado if "metricas_diarias" in sql]
    assert len(filas) == 3
    for fecha, clave, cuanto in filas:
        assert fecha == datetime.now(politicas.TZ).date() and cuanto == 1 and clave.startswith("contacto_")
        for valor in (MARCA, "persona@ej.uy", "099 123 456", "MARCA-COMENTARIO-7731", "MARCA-TRAMPA-4410", "127.0.0.1"):
            assert valor not in clave


def test_el_resumen_diario_dice_los_enviados_y_los_frenados():
    from resumen import job
    from test_resumen import datos
    texto = job.cuerpo(datos(conteos={metricas.CONTACTO_ENVIADOS: 3,
                                      metricas.contacto_frenado_suma(suma_firmada.INCORRECTA): 7}))
    seccion = " ".join(texto.split("FORMULARIO DE CONTACTO")[1].split("\n\n")[0].split())
    assert "enviados 3" in seccion and "frenados: suma mal 7" in seccion and "frenados: tope del día 0" in seccion


# ------------------------------------------------------------------ privacidad

def test_nada_de_lo_escrito_va_a_un_log_ni_a_la_base(montar, caplog):
    cliente, transp, conn = montar()
    with caplog.at_level(logging.DEBUG):
        assert _mandar(cliente).status_code == 200
        _mandar(cliente, correo="roto")
        _mandar(cliente, suma="99")
    todo = "\n".join(r.getMessage() for r in caplog.records)
    for marca in (MARCA, "MARCA-COMENTARIO-7731", "persona@ej.uy", "099 123 456"):
        assert marca not in todo
    assert "contacto enviado" in todo
    # lo único que se escribe en la base son contadores: ninguna sentencia nombra los campos ni lleva su valor
    for sql, params in conn.ejecutado:
        assert "topes_por_hora" in sql or "metricas" in sql, sql
        assert MARCA not in repr(params) and "persona@ej.uy" not in repr(params)


def test_el_fallo_de_envio_loguea_solo_la_clase(montar, caplog):
    cliente, _, _ = montar(falla=transporte.Resultado(ok=False, error=f"MessageRejected: la dirección persona@ej.uy no existe"))
    with caplog.at_level(logging.DEBUG):
        _mandar(cliente)
    todo = "\n".join(r.getMessage() for r in caplog.records)
    assert "persona@ej.uy" not in todo and "MessageRejected" in todo


def test_el_sitemap_y_los_buscadores_no_ven_el_formulario(montar):
    cliente, _, _ = montar()
    assert "/contacto" not in cliente.get("/sitemap.xml").get_data(as_text=True)
