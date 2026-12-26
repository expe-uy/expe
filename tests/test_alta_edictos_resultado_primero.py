"""«RESULTADO PRIMERO» EN EL ALTA DE EDICTOS (B494/B497, 25/10/2026, R8 con el texto del responsable).

Los cinco frenos, cada uno con su test:
  1. si la persona no deja su correo, NO SE GUARDA NADA de lo buscado (base, log, métricas);
  2. las búsquedas sin cuenta tienen un cupo propio y un tope por IP guardado en la base;
  3. el resultado sale de un formulario: sin el nombre en la dirección y con `noindex`;
  4. el aviso de homónimos va SIEMPRE arriba del resultado;
  5. no hay un índice de nombres: cada búsqueda lee las publicaciones en el momento.
Y que del edicto salgan solo número, tipo y fecha: ni el texto ni la IUE (R8).
LOS TEXTOS SE ESCRIBEN ACÁ y no se leen de `textos` (14.3). Datos inventados enteros (R5).
"""
import logging
import re
from datetime import timedelta

import pytest

import archivo_edictos as archivo
import edictos
import edictos_sin_cuenta
import fechas
from bot import sesion
import politicas
import textos
import topes
from tests.test_alta import montar, RepoFalso  # noqa: F401  (fixture)
from tests.test_alta_resultado_primero import _con_base_compartida, _parametros

APELLIDOS, NOMBRES = "Inventado Ejemplo", "Ana"
BUSCAR = {"apellidos": APELLIDOS, "nombres": NOMBRES, "desde": "0"}


def _buscar():
    """El formulario de la búsqueda con una prueba de trabajo VÁLIDA y nueva (B577): cada POST necesita la suya, que se gasta."""
    import prueba_de_trabajo
    desafio = prueba_de_trabajo.nuevo_desafio()
    return {**BUSCAR, "desafio": desafio, "solucion": str(prueba_de_trabajo.resolver(desafio))}
ENTRADA = """EDICTO
INVENTADO EJEMPLO, ANA
Expediente IUE 999-99999/2099
Montevideo, 5 de enero de 2099.
Esc. Nadie Nada, Actuaria
Edicto Nro. 10 - Aviso Nro. 20
"""
OTRA = """EDICTO
OTRO DISTINTO, BETO
Expediente 02-88888/2088
Edicto Nro. 12 - Aviso Nro. 22
"""


@pytest.fixture
def puerta(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


@pytest.fixture
def archivo_con(tmp_path, monkeypatch):
    """Un archivo de una publicación leída hace tres días, con el texto que se le pase, y la ventana completa o no."""
    from datetime import datetime

    def _armar(texto, completa=True):
        hoy = datetime.now(politicas.TZ).date()
        fecha = hoy - timedelta(days=3)
        entradas = list(edictos.entradas_de_paginas([(0, texto)]))
        archivo.ruta_precomputado(tmp_path, fecha).write_text(
            edictos.guardar_precomputado(entradas), encoding="utf-8")
        monkeypatch.setenv("EDICTOS_ARCHIVO", str(tmp_path))
        monkeypatch.setattr(archivo, "dias", lambda conn, desde: {
            fecha: {"estado": archivo.LEIDA, "numero": 101, "intentos": 1}})
        monkeypatch.setattr(archivo, "ventana_cubierta", lambda *a, **k: completa)
        return fecha
    return _armar


@pytest.fixture
def llave_expedientes(monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "ALTA_RESULTADO_PRIMERO", True)


def _plano(t):
    return " ".join(t.split()).lower()


def test_sin_la_llave_no_hay_ruta_y_el_formulario_es_el_de_hoy(montar, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    cliente, *_ = montar()
    assert cliente.post("/edictos/alta/buscar", data=_buscar()).status_code == 404
    cuerpo = cliente.get("/edictos/alta").get_data(as_text=True)
    assert 'name="email"' in cuerpo and "/edictos/alta/buscar" not in cuerpo


def test_con_la_llave_el_formulario_pide_solo_el_nombre_y_va_por_post(montar, puerta):
    cliente, *_ = montar()
    cuerpo = cliente.get("/edictos/alta").get_data(as_text=True)
    # B653: sin el título «¿Qué nombre buscamos?»: las etiquetas de los campos alcanzan
    assert 'action="/edictos/alta/buscar"' in cuerpo and "¿Qué nombre buscamos?" not in cuerpo
    assert cuerpo.index('name="apellidos"') < cuerpo.index('name="nombres"')
    assert 'name="email"' not in cuerpo and 'name="sitio"' in cuerpo


def test_el_resultado_dice_solo_hay_o_no_hay_y_NO_el_detalle_ni_el_texto_ni_la_iue(montar, puerta, archivo_con):
    """Y el AVISO DE HOMÓNIMOS VA ARRIBA del resultado (freno 4)."""
    fecha = archivo_con(ENTRADA + OTRA)
    cliente, repo, *_ = montar()
    r = cliente.post("/edictos/alta/buscar", data=_buscar())
    assert r.status_code == 200
    cuerpo = r.get_data(as_text=True)
    plano = _plano(cuerpo.split("</head>", 1)[1])      # B590: el título de la pestaña ahora también dice «Hay al menos un edicto…»; el orden es el del cuerpo
    assert "encontramos al menos un edicto con este nombre en el último año" in plano
    # B577: SIN CUENTA SOLO «HAY» O «NO HAY»: ni fecha, ni tipo, ni número del edicto, ni cantidad
    assert "publicado el" not in plano and not re.search(r"edicto \d+", plano) and not re.search(r"aparece en \d+ edicto", plano)
    assert fechas.corta(fecha) not in cuerpo and "sucesión" not in plano
    assert "buscamos «ana inventado ejemplo»." in plano, "el nombre, en texto común y no en el chip"
    assert plano.index("encontramos al menos un edicto") < plano.index("¿te enviamos el edicto que encontramos?")
    # el aviso, antes de cualquier resultado
    # B653: en UNA línea, arriba del resultado
    assert plano.index("puede ser otra persona con el mismo nombre: buscamos por nombre, no por cédula.") < plano.index("encontramos al menos un edicto")
    for no_sale in ("999-99999", "Nadie Nada", "OTRO DISTINTO", "Montevideo, 5 de enero"):
        assert no_sale not in cuerpo
    # el paso siguiente es el correo, hacia el alta de siempre, con el nombre oculto
    assert 'action="/edictos/alta"' in cuerpo and f'name="apellidos" value="{APELLIDOS}"' in cuerpo
    # B1123 («primero el detalle»): con un edicto encontrado se ofrece mandarlo, no buscar
    assert ">Enviarme el edicto<" in cuerpo and "¿Te enviamos el edicto que encontramos?" in cuerpo and 'name="hay" value="1"' in cuerpo


def test_si_no_deja_el_correo_NO_SE_GUARDA_NADA_de_lo_buscado(montar, puerta, archivo_con, caplog):
    """FRENO 1: ni el nombre, ni el resultado, ni un registro, ni una métrica que lleve un nombre."""
    caplog.set_level(logging.DEBUG)
    archivo_con(ENTRADA)
    cliente, repo, bot_repo, transp = montar()
    cliente.post("/edictos/alta/buscar", data=_buscar())
    assert repo.escrito == [] and bot_repo.altas == [] and transp.enviados == []
    base = _parametros(repo).lower()
    for dato in ("inventado", "ejemplo", "ana", "999-99999"):
        assert dato not in base
        assert dato not in caplog.text.lower()
    for c in repo.conexiones:
        for sql, _ in c.ejecutado:
            assert (sql.lstrip().lower().startswith("select")
                    or "topes_por_hora" in sql or "metricas_diarias" in sql), sql


def test_el_resultado_sale_de_un_formulario_sin_el_nombre_en_la_direccion_y_sin_indexar(
        montar, puerta, archivo_con):
    """FRENO 3."""
    archivo_con(ENTRADA)
    cliente, *_ = montar()
    r = cliente.post("/edictos/alta/buscar", data=_buscar())
    assert r.headers["X-Robots-Tag"] == "noindex, nofollow"
    from web import app as mod_app
    assert "alta.edictos_buscar_primero" not in mod_app.INDEXABLES
    assert cliente.get("/edictos/alta/buscar").status_code == 405
    assert cliente.get("/edictos/alta/buscar?apellidos=Inventado&nombres=Ana").status_code == 405
    assert "Inventado" not in r.request.full_path


def test_el_cupo_propio_y_el_tope_por_ip_estan_en_la_base_y_no_gastan_el_de_las_cuentas(
        montar, puerta, archivo_con, monkeypatch):
    """FRENO 2."""
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 2)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert [cliente.post("/edictos/alta/buscar", data=_buscar()).status_code for _ in range(3)] == [200, 200, 429]
    claves = {p[0] for c in repo.conexiones for sql, p in c.ejecutado if "topes_por_hora" in sql}
    assert topes.GLOBAL not in claves and topes.SIN_CUENTA_EDICTOS in claves
    assert not any("127.0.0.1" in k for k in claves)


def test_cada_busqueda_lee_las_publicaciones_en_el_momento_y_no_deja_indice(montar, puerta, archivo_con, tmp_path):
    """FRENO 5: se lee el archivo cada vez (lo que se agrega después aparece) y no queda nada escrito."""
    fecha = archivo_con(ENTRADA)
    antes = sorted(p.name for p in tmp_path.iterdir())
    cliente, *_ = montar()
    assert "encontramos al menos un edicto" in _plano(cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True))
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        edictos.guardar_precomputado(list(edictos.entradas_de_paginas([(0, OTRA)]))), encoding="utf-8")
    despues = _plano(cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True))
    assert "encontramos al menos un edicto" not in despues and "no encontramos ese nombre" in despues
    assert sorted(p.name for p in tmp_path.iterdir()) == antes, "no se escribió ningún archivo"


def test_B516_sin_coincidencias_el_formulario_conserva_su_titulo_de_hoy(montar, puerta, archivo_con):
    archivo_con(OTRA, completa=True)
    cliente, *_ = montar()
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    assert "¿Te avisamos si aparece más adelante?" in cuerpo and "¿Te enviamos el detalle" not in cuerpo   # B653


def test_sin_resultado_con_la_ventana_completa_dice_que_no_aparece(montar, puerta, archivo_con):
    archivo_con(OTRA, completa=True)
    cliente, *_ = montar()
    plano = _plano(cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True))
    # B653 (el responsable, 10/11/2026 23:04): el resultado, en texto de cuerpo, con el nombre COMO LO ESCRIBIÓ la persona; la ayuda, aparte
    assert "buscamos «ana inventado ejemplo» en los edictos del último año" in plano and "y no apareció." in plano
    assert "puede figurar escrito de otra forma o con otro apellido, por ejemplo el de casada. podés buscar también con ese." in plano
    assert "incompleto" not in plano
    # y el aviso de «otra persona» NO sale: no se encontró a nadie que pueda ser otra persona
    assert "otra persona con el mismo nombre" not in plano


def test_con_la_ventana_incompleta_NO_afirma_que_no_aparece(montar, puerta, archivo_con):
    """14.5: «no apareció» sobre una ventana a medio leer es una afirmación negativa que no podemos sostener."""
    archivo_con(OTRA, completa=False)
    cliente, *_ = montar()
    plano = _plano(cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True))
    assert "y no apareció" not in plano
    assert "puede estar incompleto" in plano


def test_un_derivado_ilegible_dice_que_no_pudo_buscar_y_no_que_no_encontro(montar, puerta, archivo_con, tmp_path):
    fecha = archivo_con(ENTRADA)
    archivo.ruta_precomputado(tmp_path, fecha).write_bytes(b"\xff\xfe esto no es un precomputado")
    cliente, repo, *_ = montar()
    r = cliente.post("/edictos/alta/buscar", data=_buscar())
    assert r.status_code == 503
    plano = _plano(r.get_data(as_text=True))
    assert "no pudimos buscar" in plano and "no se guardó nada" in plano and "no encontramos" not in plano


def test_las_palabras_cercanas_no_cuentan_como_una_persona(montar, puerta, archivo_con):
    """B366: solo la coincidencia fuerte. Apellido y nombre en renglones de personas distintas no es un edicto."""
    relleno = " ".join(f"palabra{n}" for n in range(14))
    archivo_con(f"""EDICTO
en autos caratulados: INVENTADO EJEMPLO c/ {relleno} ANA IUE 999-99999/2099
Edicto Nro. 14 - Aviso Nro. 24
""")
    cliente, *_ = montar()
    plano = _plano(cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True))
    assert "encontramos al menos un edicto" not in plano


def test_el_campo_trampa_el_nombre_vacio_y_la_ruta_sin_correo_abierto(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    assert cliente.post("/edictos/alta/buscar", data={**_buscar(), "sitio": "x"}).status_code == 400
    assert cliente.post("/edictos/alta/buscar", data={**_buscar(), "nombres": ""}).status_code == 400
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    assert cliente.post("/edictos/alta/buscar", data=_buscar()).status_code == 404


def test_el_segundo_paso_es_el_alta_de_edictos_de_siempre(montar, puerta):
    cliente, repo, _, transp = montar()
    r = cliente.post("/edictos/alta", data={**_buscar(), "email": "a@ej.uy"})
    assert r.status_code == 200 and len(transp.enviados) == 1
    # el correo de verificación NO lleva el nombre buscado (puede llegar a una dirección ajena)
    assert "Inventado" not in str(transp.enviados[0]) and "Ana" not in str(transp.enviados[0])


def test_B501_el_paso_1_de_edictos_ofrece_telegram_como_el_de_expediente(montar, puerta, monkeypatch):
    """El responsable, 25/10/2026: «Sí, igual que expediente». Mismas condiciones que `/alta`: el bloque «¿Preferís Telegram?» sale cuando la
    página NO pregunta por el medio (solo correo); con los dos medios el selector ya ofrece Telegram, con el mismo `start`."""
    cliente, *_ = montar()
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    cuerpo = cliente.get("/edictos/alta").get_data(as_text=True)
    plano = _plano(cuerpo)
    assert "¿preferís telegram?" in plano
    assert "expe hace lo mismo" not in plano   # B1100: el título y el botón lo dicen
    assert "abrir expe en telegram" in plano and "?start=edictos" in cuerpo
    # con el selector de dos medios no se repite el bloque, y el enlace sigue llevando `start=edictos`
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    ambos = cliente.get("/edictos/alta").get_data(as_text=True)
    assert "¿preferís telegram?" not in _plano(ambos) and "?start=edictos" in ambos


def test_B501_sin_la_llave_el_formulario_de_edictos_no_gana_el_bloque(montar, monkeypatch):
    monkeypatch.setattr(politicas, "ALTA_WEB_ACTIVA", True)
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", False)
    cliente, *_ = montar()
    assert "¿preferís telegram?" not in _plano(cliente.get("/edictos/alta").get_data(as_text=True))


def test_B503_el_aviso_de_homonimos_se_anuncia_como_una_nota(montar, puerta, archivo_con):
    """Accesibilidad (B503): el aviso va arriba del resultado Y con rol de nota, para que un lector de pantalla lo anuncie como tal."""
    archivo_con(ENTRADA)
    cliente, *_ = montar()
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True).split("</head>", 1)[1]
    assert 'role="note"' in cuerpo
    assert cuerpo.index('role="note"') < cuerpo.index("Encontramos al menos un edicto")


def test_B509_la_busqueda_de_edictos_tampoco_cuenta_en_el_tope_del_alta(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_IP_DIA", 1000)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert [cliente.post("/edictos/alta/buscar", data=_buscar()).status_code for _ in range(12)] == [200] * 12


def test_B521_el_tope_global_por_dia_corta_aunque_cambie_la_IP_y_el_cupo_de_la_hora_alcance(montar, puerta, archivo_con, monkeypatch):
    """EL INVARIANTE DEL RASTREO: un tope global por día que no depende de la cuenta ni de la IP. Cada pedido llega de una IP distinta (cabecera de
    proxy de la máquina local) y el cupo de la hora y el de la IP quedan altos: el que corta es el del día."""
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA", 3)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA", 3)
    # EL AVISO DEL TECHO SALDRÍA DE VERDAD (verificador B381, 29/10/2026): este test baja el número a 3 y el entorno de esta máquina puede traer
    # el canal de avisos. Un test no manda mensajes reales.
    import alertas
    monkeypatch.setattr(alertas, "avisar", lambda *a, **k: alertas.Aviso(False))
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    codigos = [cliente.post("/edictos/alta/buscar", data=_buscar(),
                            headers={"X-Real-IP": f"203.0.113.{n}"}).status_code for n in range(1, 7)]
    assert codigos == [200, 200, 200, 429, 429, 429]
    claves = {p[0] for c in repo.conexiones for sql, p in c.ejecutado if "topes_por_hora" in sql}
    assert topes.BUSQUEDA_NOMBRE_DIA in claves and topes.GLOBAL not in claves


def test_B521_el_tope_del_dia_es_del_dia_y_no_de_la_hora():
    import dobles
    from datetime import datetime, timedelta
    ahora = datetime(2026, 10, 26, 9, 0, tzinfo=politicas.TZ)
    conn = dobles.ConexionFalsa()
    politicas_max = politicas.MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA
    assert all(topes.permitir_busqueda_nombre_dia(conn, ahora + timedelta(hours=h % 12), avisar=lambda v: None) for h in range(politicas_max))
    assert not topes.permitir_busqueda_nombre_dia(conn, ahora + timedelta(hours=11)), "la hora no lo reinicia"
    assert topes.permitir_busqueda_nombre_dia(conn, ahora + timedelta(days=1)), "el día siguiente arranca de cero"
    assert "tope_busqueda_nombre_dia" in dobles.contadas(conn)


def test_B521_el_tope_del_dia_corta_solo_la_busqueda_por_nombre_y_no_la_de_expedientes(montar, llave_expedientes, monkeypatch):
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_DIA", 0)
    monkeypatch.setattr(politicas, "MAX_BUSQUEDAS_NOMBRE_SIN_CUENTA_FUSIBLE_DIA", 0)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    assert cliente.post("/alta/buscar", data={"iue": "1-12345/2025", "desde": "0"}).status_code == 200


def test_B577_la_cuarta_busqueda_del_dia_desde_la_misma_conexion_da_429_y_no_gasta_el_cupo(montar, puerta, archivo_con, monkeypatch):
    """El tope diario por conexión: 3 nombres por día. La cuarta se corta ANTES de gastar el cupo de edictos de todos."""
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA", 1000)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    codigos = [cliente.post("/edictos/alta/buscar", data=_buscar()).status_code for _ in range(5)]
    assert codigos == [200, 200, 200, 429, 429]
    valores = [p[0] for c in repo.conexiones for sql, p in c.ejecutado if "insert into topes_por_hora" in sql]
    assert valores.count(topes.SIN_CUENTA_EDICTOS) == 3, "las dos cortadas por la conexión no gastaron el cupo"


def test_B577_dos_conexiones_del_mismo_bloque_ipv6_comparten_el_dia(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_EDICTOS_HORA", 1000)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    codigos = [cliente.post("/edictos/alta/buscar", data=_buscar(),
                            headers={"X-Real-IP": f"2001:db8:7:7::{n:x}"}).status_code for n in range(1, 6)]
    assert codigos == [200, 200, 200, 429, 429]


# --- B577: LA PRUEBA DE TRABAJO EN LA RUTA --------------------------------------------------------------------

def _gastos(repo):
    return [p[0] for c in repo.conexiones for sql, p in c.ejecutado if "insert into topes_por_hora" in sql]


def test_B577_sin_prueba_de_trabajo_no_se_busca_ni_se_gasta_ningun_cupo(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    r = cliente.post("/edictos/alta/buscar", data=BUSCAR)
    assert r.status_code == 400
    plano = _plano(r.get_data(as_text=True))
    assert "javascript" in plano and "guardamos tu dirección ip y lo que escribiste" in plano and "no se guardó nada" not in plano
    gastos = _gastos(repo)
    assert not [k for k in gastos if not k.startswith("pow:")], f"no debería gastar ningún tope: {gastos}"
    assert "encontramos al menos un edicto" not in plano


def test_B577_con_una_solucion_mala_tampoco_se_busca(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    datos = _buscar()
    datos["solucion"] = "1"
    assert cliente.post("/edictos/alta/buscar", data=datos).status_code == 400
    assert not [k for k in _gastos(repo) if not k.startswith("pow:")]


def test_B577_la_misma_prueba_no_sirve_dos_veces(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "MAX_CONSULTAS_SIN_CUENTA_IP_HORA", 1000)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    datos = _buscar()
    assert cliente.post("/edictos/alta/buscar", data=datos).status_code == 200
    r = cliente.post("/edictos/alta/buscar", data=datos)
    assert r.status_code == 400 and "encontramos al menos un edicto" not in _plano(r.get_data(as_text=True))


def test_B577_una_prueba_vencida_se_dice_y_el_formulario_trae_una_nueva(montar, puerta, archivo_con, monkeypatch):
    import prueba_de_trabajo
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    from datetime import datetime, timedelta
    viejo = prueba_de_trabajo.nuevo_desafio(datetime.now(politicas.TZ) - timedelta(seconds=politicas.PRUEBA_TRABAJO_VENCE_SEGUNDOS + 60))
    datos = {**BUSCAR, "desafio": viejo, "solucion": str(prueba_de_trabajo.resolver(viejo))}
    r = cliente.post("/edictos/alta/buscar", data=datos)
    cuerpo = r.get_data(as_text=True)
    assert r.status_code == 400 and "Pasó mucho tiempo" in cuerpo
    nuevo = cuerpo.split('name="desafio" value="')[1].split('"')[0]
    assert nuevo and nuevo != viejo


def test_B577_el_formulario_trae_el_desafio_y_el_estado_de_espera_sin_aviso_por_adelantado(montar, puerta, monkeypatch):
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    a = cliente.get("/edictos/alta").get_data(as_text=True)
    b = cliente.get("/edictos/alta").get_data(as_text=True)
    assert "data-prueba-de-trabajo" in a and 'name="solucion"' in a and "/static/prueba_de_trabajo.js" in a
    assert 'role="status"' in a and 'id="estado-busqueda"' in a and "<noscript>" not in a
    d1 = a.split('name="desafio" value="')[1].split('"')[0]
    d2 = b.split('name="desafio" value="')[1].split('"')[0]
    assert d1.startswith("v1.") and d1 != d2


def test_B577_el_script_se_sirve_y_hace_el_mismo_trabajo_que_el_servidor(montar):
    cliente, *_ = montar()
    r = cliente.get("/static/prueba_de_trabajo.js")
    assert r.status_code == 200
    js = r.get_data(as_text=True)
    assert 'subtle.digest("SHA-256"' in js and 'desafio + ":" + (base + i)' in js
    assert "form.submit()" in js and "preventDefault" in js


# --- B577 (5): SIN CUENTA, EDICTOS POR NOMBRE DICE SOLO «HAY» O «NO HAY» ------------------------------------------

DOS = ENTRADA + """EDICTO
INVENTADO EJEMPLO, ANA
Expediente IUE 999-99998/2099
Montevideo, 6 de enero de 2099.
Edicto Nro. 11 - Aviso Nro. 21
"""


def test_B577_con_dos_coincidencias_dice_hay_y_no_cuantas_ni_cuales(montar, puerta, archivo_con, monkeypatch):
    fecha = archivo_con(DOS)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    # SOLO LO QUE VE LA PERSONA (`<main>`): la hoja de estilos de la base trae comentarios con estas mismas palabras.
    plano = _plano(re.search(r"<main.*?</main>", cuerpo, re.S).group(0))
    assert "encontramos al menos un edicto con este nombre" in plano
    for no_sale in ("dos edictos", "2 edictos", "edicto 10", "edicto 11", "999-9999", "aviso 20", "aviso 21", "pdf", "juzgado",
                    fechas.corta(fecha), "hay más edictos"):
        assert no_sale not in plano, no_sale
    assert not re.search(r"aparece en \d+ edicto", plano)


def test_B577_el_paso_siguiente_lleva_al_bot_sin_el_nombre_en_ninguna_direccion(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True)
    enlaces = re.findall(r'(?:href|action|src)="([^"]*)"', cuerpo)
    bot = [e for e in enlaces if "t.me" in e or "telegram" in e.lower()]
    assert bot and all("start=edictos" in e for e in bot), enlaces
    for e in enlaces:
        for dato in (APELLIDOS.split()[0].lower(), "ana", "999-99999"):
            assert dato not in e.lower(), f"{dato!r} en la dirección {e}"
    plano = _plano(cuerpo)
    assert "se abre telegram. tocá iniciar (abajo de todo, o start si tu telegram está en inglés) y seguimos ahí." not in plano   # con los dos medios, «Por Telegram» abre Telegram directo, sin texto debajo


def test_B577_sin_coincidencias_el_paso_siguiente_es_el_de_siempre(montar, puerta, archivo_con, monkeypatch):
    archivo_con(OTRA)
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    plano = _plano(cliente.post("/edictos/alta/buscar", data=_buscar()).get_data(as_text=True))
    assert "y no apareció." in plano and "encontramos al menos un edicto" not in plano
    assert "se abre telegram. tocá iniciar (abajo de todo, o start si tu telegram está en inglés) y seguimos ahí." not in plano   # con los dos medios, «Por Telegram» abre Telegram directo, sin texto debajo


def test_B577_el_script_se_recupera_al_volver_atras_y_distingue_el_navegador_sin_soporte(montar, puerta, monkeypatch):
    """Verificador B381 (29/10/2026): (a) desde la caché de «atrás» el botón no puede quedar deshabilitado; (b) un navegador sin `crypto.subtle` no es un
    navegador sin JavaScript, y el texto de «permití JavaScript» no lo ayuda."""
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    js = cliente.get("/static/prueba_de_trabajo.js").get_data(as_text=True)
    assert 'addEventListener("pageshow"' in js and "evento.persisted" in js and 'boton.removeAttribute("aria-disabled")' in js
    assert "boton.disabled" not in js, "B590: aria-disabled y no disabled: un botón que se deshabilita con el foco puesto lo pierde"
    assert 'getAttribute("data-sin-soporte")' in js
    assert js.index("data-sin-soporte") < js.index("function ceros"), "el chequeo del soporte va ANTES de cualquier trabajo"
    cuerpo = cliente.get("/edictos/alta").get_data(as_text=True)
    assert f'data-sin-soporte="{textos.EDICTOS_PT_SIN_SOPORTE}"' in cuerpo
    assert "JavaScript" not in textos.EDICTOS_PT_SIN_SOPORTE, "no es un problema de JavaScript y no se le dice eso"
