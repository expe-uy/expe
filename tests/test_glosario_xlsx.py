"""La planilla del glosario para el abogado: los publicados salen del código y
los candidatos del documento de consulta, sin copias a mano (sección 14.4)."""

import zipfile

from scripts import glosario_a_xlsx
from web.glosario import TERMINOS
from tests.taller_marca import solo_en_el_taller


@solo_en_el_taller
def test_la_planilla_trae_los_publicados_con_su_definicion_y_los_candidatos(tmp_path):
    datos = glosario_a_xlsx.filas(glosario_a_xlsx.CONSULTA.read_text())
    publicados = [f for f in datos if f[1] == "publicado"]
    assert [f[0] for f in publicados] == [t.frase for t in TERMINOS]
    assert all(f[2] == t.definicion for f, t in zip(publicados, TERMINOS))
    candidatos = {f[0] for f in datos if f[1] == "candidato"}
    assert {"acuerdo reparatorio", "asúmese competencia"} <= candidatos
    assert "traslado" not in candidatos, "B633: «traslado» ya está publicado"
    # Lo que ya está publicado no vuelve como candidato.
    assert "téngase presente" not in candidatos
    assert not any(c.startswith("fs.") for c in candidatos)

    salida = tmp_path / "glosario.xlsx"
    glosario_a_xlsx.escribir(salida, datos, glosario_a_xlsx.COLUMNAS, "Glosario")
    with zipfile.ZipFile(salida) as z:
        hoja = z.read("xl/worksheets/sheet1.xml").decode()
        assert "acuerdo reparatorio" in hoja and 'name="Glosario"' in z.read("xl/workbook.xml").decode()
