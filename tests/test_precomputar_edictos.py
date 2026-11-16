"""
La corrida única que escribe los derivados de las publicaciones.

LO QUE SE VERIFICA ACÁ ES LA REGLA DE LA SECCIÓN 16: lo que se regenera se
guarda antes, con fecha y fuera de la carpeta que lee el sistema. El resto del
script —que los derivados salgan bien— lo cubre `escribir_derivados`, que es el
único escritor (B297).
"""

import datetime
import pathlib

import pytest

import edictos
from scripts import precomputar_edictos as mod

UNA = "UNA INVENTADA, ANA (IUE 2-12345/2099)\nEdicto Nro. 101 - Aviso Nro. 9001"


def _carpeta(tmp_path, texto=UNA):
    carpeta = tmp_path / "edictos"
    carpeta.mkdir()
    (carpeta / "2099-01-05.txt").write_text(texto, encoding="utf-8")
    return carpeta


def test_forzar_guarda_lo_que_va_a_pisar_con_fecha_y_afuera(tmp_path, monkeypatch):
    """La regla de la sección 16, y salió de un caso: la regeneración del
    02/10/2026 pisó los 248 `.pre` de producción sin guardar nada."""
    carpeta = _carpeta(tmp_path)
    viejo = "lo que tenía antes\n"
    (carpeta / "2099-01-05.pre").write_text(viejo, encoding="utf-8")
    monkeypatch.setenv("EDICTOS_ARCHIVO", str(carpeta))
    assert mod.main(["--forzar"]) == 0
    copias = [p for p in tmp_path.iterdir() if p.name.startswith("edictos-antes-")]
    assert len(copias) == 1, "una copia con fecha, y FUERA de la carpeta del archivo"
    assert (copias[0] / "2099-01-05.pre").read_text(encoding="utf-8") == viejo
    assert (carpeta / "2099-01-05.pre").read_text(encoding="utf-8") != viejo, (
        "y lo nuevo se escribió igual")


def test_si_no_se_puede_guardar_NO_SE_PISA_NADA(tmp_path, monkeypatch):
    """La parte de la regla que protege: una operación que no puede conservar el
    estado anterior no es una regeneración, es un reemplazo a ciegas."""
    carpeta = _carpeta(tmp_path)
    viejo = "lo que tenía antes\n"
    (carpeta / "2099-01-05.pre").write_text(viejo, encoding="utf-8")
    monkeypatch.setenv("EDICTOS_ARCHIVO", str(carpeta))
    def revienta(*a, **k):
        raise OSError("sin espacio en disco")

    monkeypatch.setattr(mod, "respaldar", revienta)
    with pytest.raises(OSError):
        mod.main(["--forzar"])
    assert (carpeta / "2099-01-05.pre").read_text(encoding="utf-8") == viejo


def test_la_copia_lleva_los_DOS_derivados(tmp_path, monkeypatch):
    """El `.iue` también: si quedara solo el `.pre`, el respaldo no alcanzaría
    para volver al estado anterior, que es para lo que existe."""
    carpeta = _carpeta(tmp_path)
    (carpeta / "2099-01-05.pre").write_text("a", encoding="utf-8")
    (carpeta / "2099-01-05.iue").write_text("b", encoding="utf-8")
    destino, cuantos, pesan = mod.respaldar(
        carpeta, ["2099-01-05"], datetime.datetime(2099, 1, 6, 10, 30))
    assert cuantos == 2 and pesan == 2
    assert sorted(p.name for p in destino.iterdir()) == ["2099-01-05.iue",
                                                         "2099-01-05.pre"]
    assert destino.name == "edictos-antes-2099-01-06T10-30-00"


def test_sin_derivados_que_pisar_la_copia_queda_vacia_y_no_falla(tmp_path):
    """La regla no distingue por tamaño: una copia vacía cuesta nada y es lo que
    hace que no haya una excepción que juzgar en el momento."""
    carpeta = _carpeta(tmp_path)
    destino, cuantos, _ = mod.respaldar(carpeta, ["2099-01-05"],
                                        datetime.datetime(2099, 1, 6))
    assert cuantos == 0 and destino.exists() and list(destino.iterdir()) == []


def test_regenerar_avisa_que_las_lineas_de_los_avisos_QUEDARON_VIEJAS(tmp_path, capsys,
                                                                      monkeypatch):
    """B307: del otro lado NADA FALLA —la página descarta la línea por la huella
    y lee por página, más lento— así que si esto no lo dice, el único rastro es
    un contador del resumen que alguien tiene que mirar (14.1).

    VA DONDE ESTÁ QUIEN REGENERÓ, que es acá, y nombra el script que lo arregla.
    """
    carpeta = _carpeta(tmp_path)
    monkeypatch.setenv("EDICTOS_ARCHIVO", str(carpeta))
    assert mod.main([]) == 0
    salida = capsys.readouterr().out
    assert "rellenar_lineas_edictos.py" in salida
    assert "VIEJAS" in salida
