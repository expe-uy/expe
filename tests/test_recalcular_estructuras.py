"""scripts/recalcular_estructuras.py: el puente hasta la próxima carga (B230)."""

from scripts import recalcular_estructuras as R


def test_llena_la_vacia_que_hoy_es_de_una_sola_sede():
    filas = [("A", "Jdo.Paz Dptal. Cap. 97 T", None)]
    assert R.cambios(filas) == [("A", "paz departamental|MONTEVIDEO|97")]


def test_no_toca_la_que_ya_tenia_estructura():
    filas = [("A", "Jdo.Paz Dptal. Cap. 97 T", "otra|cosa|1")]
    assert R.cambios(filas) == []


def test_ante_la_duda_nada_si_dos_sedes_dan_la_misma():
    filas = [("A", "Jdo.Paz Dptal. Cap. 97 T", None),
             ("B", "Juzgado Paz Dptal.Cap. 97o To", None)]
    assert R.cambios(filas) == []


def test_no_llena_una_estructura_que_ya_usa_otra_sede():
    filas = [("A", "Jdo.Paz Dptal. Cap. 97 T", None),
             ("B", "otra forma", "paz departamental|MONTEVIDEO|97")]
    assert R.cambios(filas) == []


def test_no_llena_una_paz_de_seccion_aunque_en_la_tabla_parezca_unica():
    """En el PDF la comparte una fila que no se cargó: la tabla sola no lo ve."""
    filas = [("A", "Jdo.Paz 97 Secc. Flores", None)]
    assert R.cambios(filas) == []
