"""La verificación decide por el código de salida, no por lo que se imprime
(sección 14.3: pasó dos veces)."""

from scripts import verificar


def test_rojo_aunque_la_salida_termine_con_otra_cosa(tmp_path):
    (tmp_path / "conftest.py").write_text(
        "import pytest\n"
        "@pytest.hookimpl(trylast=True)\n"
        "def pytest_terminal_summary(terminalreporter):\n"
        "    terminalreporter.write_line('todo bien')\n")
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert False\n")
    verde, salida = verificar.correr([], cwd=tmp_path)
    assert "todo bien" in salida
    assert verde is False


def test_verde_cuando_pasa(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_a():\n    assert True\n")
    assert verificar.correr([], cwd=tmp_path)[0] is True


def test_r5_frena_una_iue_que_no_es_inventada_y_no_el_pedazo_de_un_numero(tmp_path):
    """La IUE de prueba se arma en tiempo de ejecución: escrita entera, este
    mismo archivo sería un hallazgo del escaneo."""
    archivo = tmp_path / "a.py"
    archivo.write_text('x = "999-99999/2099"\ny = "12345-6/2020"\nz = "02 - 12345 / 2020"\n')
    assert verificar.escanear_r5([archivo]) == []
    rara = "777-55555" + "/2030"
    archivo.write_text(f'x = "{rara}"\n')
    assert verificar.escanear_r5([archivo]) == [f"{archivo}: IUE {rara}"]
    datos = tmp_path / "volcado.json"
    datos.write_text("{}")
    assert verificar.escanear_r5([datos]) == [f"{datos}: archivo de datos"]


def test_la_mutacion_distingue_y_deja_el_archivo_como_estaba(tmp_path):
    (tmp_path / "modulo.py").write_text("def f():\n    return 1\n")
    (tmp_path / "test_si.py").write_text("import modulo\ndef test_si():\n    assert modulo.f() == 1\n")
    (tmp_path / "test_no.py").write_text("def test_no():\n    assert True\n")
    assert verificar.mutar("modulo.py", "return 1", "return 2", ["test_si.py"], cwd=tmp_path) == "sostenida"
    assert verificar.mutar("modulo.py", "return 1", "return 2", ["test_no.py"], cwd=tmp_path) == "no la ejerce"
    assert (tmp_path / "modulo.py").read_text() == "def f():\n    return 1\n"


def test_la_iue_inventada_es_una_sola_definicion_para_el_escaneo_y_los_tests(tmp_path):
    """Eran dos y no coincidían: el escaneo frenó IUEs de 2099 que la regla
    de test_garantias aceptaba (14/09/2026)."""
    from scripts import verificar
    import tests.test_garantias as g
    assert g.inventada is verificar.inventada
    archivo = tmp_path / "x.py"
    archivo.write_text('A = "999-99994/2099"\nB = "2 - 174 / 2010"\n')
    assert verificar.escanear_r5([archivo]) == []
    # Armada en ejecución: escrita entera, este archivo no pasaría R5.
    ajena = "3-456/" + "2021"
    archivo.write_text(f'C = "{ajena}"\n')
    assert verificar.escanear_r5([archivo]) == [f"{archivo}: IUE {ajena}"]


def test_el_ejemplo_de_los_textos_es_inventado_entero_y_nada_mas():
    """R5 (18/10/2026, B397-b): el ejemplo de los textos es el IUE ENTERO, con su
    año (sede 1, número 12345, 2025). Lo sostiene que el responsable verificó
    que no existe y que 2025 es un año cerrado. La excepción es exacta: el mismo
    par con otro año, u otra sede o número, siguen siendo una IUE posible, y el
    escaneo los tiene que frenar."""
    for iue in ("1-12345/2025", "1 - 12345 / 2025"):
        assert verificar.inventada(iue), iue
    # LOS QUE NO, ARMADOS POR PARTES: escritos enteros serían IUE posibles en el
    # repo, y el escaneo de R5 los frena con razón (lo hizo, la primera vez).
    # Entre ellos el ejemplo VIEJO (999-99999), que ya no tiene excepción.
    for sede, numero, anio in (("1", "12345", "2026"), ("1", "12346", "2025"),
                               ("2", "12345", "2025"), ("01", "12345", "2025"),
                               ("999", "99999", "2026"), ("1", "123456", "2025")):
        iue = sede + "-" + numero + "/" + anio
        assert not verificar.inventada(iue), iue


def test_la_excepcion_de_configuracion_es_por_ruta_y_no_por_directorio(tmp_path):
    """B200, 20/09/2026. `.claude/settings.json` entra al repo porque Claude
    Code exige la configuración del hook en JSON y no hay forma de expresarla
    que no viole la lista de archivos de datos (14.3: se amplía la lista cuando
    no hay alternativa, y acotada).

    LO QUE ESTE TEST FIJA ES LA ACOTACIÓN: la excepción va por RUTA EXACTA. Un
    `.json` de datos colgado de `.claude/` sigue frenando el commit. Sin esto,
    `.claude/` sería una puerta abierta para cualquier archivo de datos, que es
    el precedente que la próxima persona usa (14.3).
    """
    from scripts import verificar

    (tmp_path / ".claude").mkdir()
    ajustes = tmp_path / ".claude" / "settings.json"
    ajustes.write_text('{"hooks": {}}')
    datos = tmp_path / ".claude" / "expedientes.json"
    datos.write_text("[]")

    assert verificar.escanear_r5([str(ajustes)]) == []
    assert verificar.escanear_r5([str(datos)]), "un .json de datos en .claude pasa"
