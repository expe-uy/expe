"""La lista de textos PENDIENTE DE REVISIÓN decide qué se revisa, así que se prueba."""
import subprocess
import sys


def _lista(ruta=None):
    r = subprocess.run([sys.executable, "scripts/textos_pendientes.py"] + ([str(ruta)] if ruta else []),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


# El responsable aprobó los 89 textos y el `textos.py` real quedó sin marcas, así que la
# agrupación se prueba sobre un archivo inventado con la forma que tenían los casos reales.
INVENTADO = """\
# PENDIENTE DE REVISIÓN.
BOT_ALTA_ULTIMOS = "a"

BOT_DESCARTADO = "b"
BOT_NADA_QUE_CONFIRMAR = "c"
BOT_LISTA_VACIA = "d"
BOT_LISTA_TITULO = "e"
# un texto y su botón son el mismo texto. PENDIENTE DE REVISIÓN.
EDICTOS_ENLACE_VENCIDO = "f"
EDICTOS_ENLACE_VENCIDO_BOTON = "g"
"""


def _inventado(tmp_path):
    ruta = tmp_path / "textos_inventado.py"
    ruta.write_text(INVENTADO, encoding="utf-8")
    return ruta


def _constantes(salida):
    return [l.split("`")[1] for l in salida.splitlines() if l.startswith("## ")]


def test_la_marca_no_se_come_las_constantes_que_vienen_abajo(tmp_path):
    """LA MARCA GOBIERNA SU TEXTO, NO LA PÁGINA ENTERA.

    `BOT_ALTA_ULTIMOS` lleva la marca y las cuatro que siguen no: están
    separadas por líneas en blanco y sin ningún comentario en el medio, que es
    exactamente lo que la primera versión usaba para agrupar.
    """
    cs = _constantes(_lista(_inventado(tmp_path)))
    assert "BOT_ALTA_ULTIMOS" in cs
    for ajena in ("BOT_DESCARTADO", "BOT_NADA_QUE_CONFIRMAR", "BOT_LISTA_VACIA",
                  "BOT_LISTA_TITULO"):
        assert ajena not in cs, (
            f"{ajena} no lleva la marca y entró a la lista: el responsable "
            f"revisaría un texto final, y una lista así se descarta entera")


def test_el_mismo_texto_en_dos_constantes_entra_entero(tmp_path):
    """La otra dirección: un texto y su botón son el mismo texto, y la marca los
    cubre a los dos. Si se partieran, el botón se revisaría sin su mensaje."""
    cs = _constantes(_lista(_inventado(tmp_path)))
    assert "EDICTOS_ENLACE_VENCIDO" in cs and "EDICTOS_ENLACE_VENCIDO_BOTON" in cs


def test_sobre_el_repo_la_lista_esta_vacia_desde_b528():
    """El responsable aprobó los 89. Si alguien vuelve a marcar un texto, esto lo dice: una marca nueva es trabajo para
    el responsable, no decoración."""
    salida = _lista()
    assert _constantes(salida) == [], _constantes(salida)
    assert "<!-- 0 constantes en" in salida


def test_cada_uno_dice_donde_se_ve_y_trae_su_texto_literal():
    """Sin el literal no se puede revisar, y sin el dónde no se puede mirar en
    pantalla, que es lo que el responsable pidió."""
    import textos
    salida = _lista()
    for c in _constantes(salida):
        assert getattr(textos, c) in salida, f"{c} está nombrado sin su texto"
    assert "NADIE LO EMITE" not in salida, (
        "una constante marcada que nadie emite es otra cosa —un texto muerto— y "
        "no se mezcla en la lista de lo que hay que revisar")


def test_el_encabezado_no_vuelve_a_decir_que_los_de_edictos_no_los_lee_nadie():
    """El encabezado no vuelve a decir que los textos de edictos no los lee nadie (están prendidos en producción) ni fija su
    cantidad.
    """
    salida = _lista()
    cabeza = salida.split("## ")[0]
    for frase in ("está en False", "no los lee nadie", "no le llega a nadie",
                  "detrás del interruptor"):
        assert frase not in cabeza, (
            f"el encabezado volvió a decir «{frase}»: edictos está prendido en "
            "producción desde el 21/09/2026, y esta lista decide qué se revisa "
            "primero")
