"""El tope de tiempo de `verificar.correr`, y que un cuelgue NO sea un rojo.

EL CASO (15/10/2026, B360 parte 2, error propio): la mutación «el guion sigue
desde la copia» dejó al guion de juguete haciendo `exec sh "$0"`, que vuelve a
entrar en el mismo `case` y se re-ejecuta para siempre. **El test no falló: se
colgó**, y `cerrar.py` quedó SEIS HORAS con 0,26 s de CPU. Lo que se veía desde
afuera era «la corrida tarda».

Y LA MITAD QUE IMPORTA: al matar el pytest a mano, el harness leyó el código de
salida distinto de cero como ROJO y contó la mutación como **SOSTENIDA**. O sea
que el catálogo iba a afirmar que esa regla está verificada **porque su test no
terminó**. De ahí que un cuelgue sea una excepción y no un `verde=False`.
"""
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import verificar  # noqa: E402


def _repo_de_juguete(tmp_path, cuerpo):
    (tmp_path / "test_juguete.py").write_text(cuerpo, encoding="utf-8")
    return tmp_path


def test_un_pytest_que_pasa_el_tope_levanta_colgado(tmp_path):
    cwd = _repo_de_juguete(tmp_path, "import time\n\n\ndef test_lento():\n    time.sleep(30)\n")
    with pytest.raises(verificar.Colgado) as e:
        verificar.correr(["test_juguete.py"], cwd=cwd, tope=3)
    assert "3 s" in str(e.value), str(e.value)


def test_debajo_del_tope_contesta_normal(tmp_path):
    """La otra dirección: un tope que corta lo que tenía que pasar es una
    verificación que grita por nada, y esas se dejan de escuchar (14.3)."""
    cwd = _repo_de_juguete(tmp_path, "def test_rapido():\n    assert True\n")
    verde, _ = verificar.correr(["test_juguete.py"], cwd=cwd, tope=120)
    assert verde


def test_el_tope_por_defecto_deja_entrar_la_mutacion_mas_lenta_medida():
    """Nueve minutos es la mutación más lenta que este proyecto midió, y la
    suite entera tarda unos 220 s: el tope tiene que dejar las dos adentro."""
    assert verificar.TOPE_SEGUNDOS >= 9 * 60 + 220, verificar.TOPE_SEGUNDOS


def test_una_mutacion_que_cuelga_al_test_NO_se_cuenta_como_sostenida(tmp_path):
    """EL CASO EXACTO, en chico: la mutación hace que el test no termine.

    `mutar` tiene que contestar «colgó» y nunca «sostenida»: lo primero manda a
    mirar el instrumento, lo segundo afirma que la regla está verificada.
    """
    codigo = tmp_path / "modulo.py"
    codigo.write_text("ESPERA = 0\n", encoding="utf-8")
    (tmp_path / "test_juguete.py").write_text(
        "import time\nimport modulo\n\n\n"
        "def test_no_espera():\n"
        "    time.sleep(modulo.ESPERA)\n"
        "    assert modulo.ESPERA == 0\n", encoding="utf-8")
    r = verificar.mutar("modulo.py", "ESPERA = 0", "ESPERA = 30",
                        ["test_juguete.py"], cwd=tmp_path, tope=3)
    assert r == "colgó", f"contestó {r!r}, y con eso el catálogo miente"
    assert codigo.read_text() == "ESPERA = 0\n", "y restaura igual"
