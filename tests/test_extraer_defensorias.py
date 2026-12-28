"""El diff del directorio de defensorías con su clave estable: un cambio de correo no puede leerse como baja y alta. Datos
inventados (R5).
"""

import pytest

from scripts.extraer_defensorias import clave_de, comparar, materia_de


def oficina(nombre, lugar="Montevideo", correo=None, **cambios):
    base = {"oficina": nombre, "lugar": lugar, "direccion": "Calle Inventada 123",
            "telefono": "1907 int. 9999", "correos": [correo] if correo else [],
            "personas": []}
    return {**base, **cambios}


# --- La clave -------------------------------------------------------------------

def test_la_clave_es_el_correo_cuando_lo_hay():
    """ES ÚNICO Y NO CAMBIA CON LA REDACCIÓN, que es lo que el nombre no
    garantiza: el cruce por nombre entre las dos fuentes dio 22 de 39."""
    clave, por_correo = clave_de(oficina("Defensoría Pública Inventada",
                                         correo="definventada@poderjudicial.gub.uy"))
    assert por_correo and clave == "definventada@poderjudicial.gub.uy"


def test_sin_correo_la_clave_es_lugar_mas_materia():
    clave, por_correo = clave_de(oficina("Defensoría Pública de Inventada", "Salto"))
    assert not por_correo and clave == "salto|inventada"


def test_el_mismo_nombre_escrito_distinto_da_la_misma_materia():
    """«Defensoría Púb. Inventada» y «Defensoría Pública de Inventada» son la
    misma oficina: es la abreviatura que rompía el cruce por nombre."""
    assert materia_de("Defensoría Pública de Inventada") == materia_de(
        "Defensoría Púb. Inventada")


def test_la_clave_no_distingue_por_mayusculas_del_correo():
    a, _ = clave_de(oficina("X", correo="DefInventada@PoderJudicial.gub.uy"))
    b, _ = clave_de(oficina("X", correo="definventada@poderjudicial.gub.uy"))
    assert a == b


# --- El diff --------------------------------------------------------------------

def test_sin_cambios_no_dice_nada():
    uno = [oficina("Defensoría Inventada", correo="a@poderjudicial.gub.uy")]
    d = comparar(uno, [dict(uno[0])])
    assert not any(d[k] for k in d)


def test_un_alta_y_una_baja_de_verdad_se_dicen_como_tales():
    """No todo alta con una baja es un cambio de correo: si el lugar y la materia
    son otros, son dos movimientos y así se dicen."""
    antes = [oficina("Defensoría de Inventada", "Salto", "a@poderjudicial.gub.uy")]
    ahora = [oficina("Defensoría de Otra", "Rocha", "b@poderjudicial.gub.uy")]
    d = comparar(antes, ahora)
    assert len(d["altas"]) == 1 and len(d["bajas"]) == 1
    assert not d["posible_cambio_de_correo"]


def test_un_cambio_de_correo_es_un_movimiento_y_no_dos():
    """EL CASO QUE LA PROPIA CLAVE CREA, resuelto por decisión del responsable:
    la clave por correo lo leería como una que desaparece y una nueva."""
    antes = [oficina("Defensoría de Inventada", "Salto", "viejo@poderjudicial.gub.uy")]
    ahora = [oficina("Defensoría de Inventada", "Salto", "nuevo@poderjudicial.gub.uy")]
    d = comparar(antes, ahora)
    assert not d["altas"] and not d["bajas"], "no son dos movimientos"
    assert len(d["posible_cambio_de_correo"]) == 1
    viejo, nuevo = d["posible_cambio_de_correo"][0]
    assert viejo["correos"] == ["viejo@poderjudicial.gub.uy"]
    assert nuevo["correos"] == ["nuevo@poderjudicial.gub.uy"]


def test_dos_cambios_a_la_vez_en_el_mismo_lugar_se_declaran_ambiguos():
    """EL CASO QUE ESO DEJA, y no se resuelve solo: con dos bajas y dos altas del
    mismo lugar y materia, aparear sería elegir al azar. Se dice y lo mira una
    persona, como la coincidencia por estructura de `cargar_sedes.py`."""
    antes = [oficina("Defensoría de Inventada", "Salto", "v1@poderjudicial.gub.uy"),
             oficina("Defensoría de Inventada", "Salto", "v2@poderjudicial.gub.uy")]
    ahora = [oficina("Defensoría de Inventada", "Salto", "n1@poderjudicial.gub.uy"),
             oficina("Defensoría de Inventada", "Salto", "n2@poderjudicial.gub.uy")]
    d = comparar(antes, ahora)
    assert not d["posible_cambio_de_correo"], "no se aparea al azar"
    assert d["apareo_ambiguo"] == [("salto|inventada", 2, 2)]
    assert len(d["altas"]) == 2 and len(d["bajas"]) == 2, "se dicen igual, sin aparear"


@pytest.mark.parametrize("campo, valor", [
    ("direccion", "Otra Calle 456"), ("telefono", "1907 int. 1111"),
    ("lugar", "Rocha"), ("oficina", "Defensoría Pública de Inventada")])
def test_un_cambio_de_dato_sale_con_el_antes_y_el_despues(campo, valor):
    """Lo que hace legible un cambio es ver los dos valores: «cambió la
    dirección» obliga a ir a buscar contra qué comparar."""
    antes = [oficina("Defensoría de Inventada", correo="a@poderjudicial.gub.uy")]
    ahora = [{**antes[0], campo: valor}]
    d = comparar(antes, ahora)
    assert not d["altas"] and not d["bajas"]
    clave, distinto = d["cambios"][0]
    assert distinto[campo][1] == valor and distinto[campo][0] == antes[0][campo]


# --- B42: el lugar y el nombre de la oficina ---------------------

def test_solo_un_encabezado_que_nombra_un_departamento_cambia_el_lugar():
    """Solo un encabezado que nombra un departamento cambia el lugar («DIVISIÓN RECURSOS HUMANOS» lo pisaba)."""
    from scripts.extraer_defensorias import departamento_de
    assert departamento_de("DEPARTAMENTO DE CANELONES") == "Canelones"
    assert departamento_de("MONTEVIDEO") == "Montevideo"
    # Las dos formas que trae la página, y la segunda es la que dejaba «Departamento Treinta Y Tres» como nombre de
    # lugar
    assert departamento_de("DEPARTAMENTO TREINTA Y TRES") == "Treinta Y Tres"
    # Y una sección no es un lugar
    assert departamento_de("DIVISIÓN RECURSOS HUMANOS") is None
    assert departamento_de("CONSULTORIOS JURÍDICOS") is None


def test_el_nombre_de_la_oficina_no_se_lleva_el_correo_pegado():
    """Cinco títulos de la página traían el correo adentro (uno dos veces) y así
    entraban al directorio. El nombre termina donde empieza el correo."""
    from scripts.extraer_defensorias import extraer
    lineas = ["DEPARTAMENTO DE CANELONES",
              "Defensoria de Oficio Criminal: defcriminal@poderjudicial.gub.uy",
              "Tel.: 1907 Int. 1234"]
    ofs, _sueltas = extraer(lineas)   # Devuelve (oficinas, líneas que no entraron)
    assert len(ofs) == 1
    assert ofs[0]["oficina"] == "Defensoria de Oficio Criminal", ofs[0]["oficina"]
    assert ofs[0]["lugar"] == "Canelones"


def test_la_extraccion_publicada_no_tiene_ningun_lugar_que_no_sea_un_departamento():
    """LA DIRECCIÓN QUE IMPORTA, sobre el archivo: lo que este test
    sostiene no es el patrón sino **lo que quedó en disco**, que es lo que va a
    alimentar el directorio. Se saltea si la extracción no está, porque vive
    fuera del repo.
    """
    import json
    import pathlib
    import unicodedata
    ruta = pathlib.Path(__file__).resolve().parent.parent / "local" / "defensorias" / "defensorias.json"
    if not ruta.exists():
        pytest.skip("la extracción vive en local/ y no está en esta máquina")
    DEPTOS = {"artigas", "canelones", "cerro largo", "colonia", "durazno", "flores",
              "florida", "lavalleja", "maldonado", "montevideo", "paysandu",
              "rio negro", "rivera", "rocha", "salto", "san jose", "soriano",
              "tacuarembo", "treinta y tres"}

    def sin_tildes(s):
        return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower())
                       if unicodedata.category(c) != "Mn").strip()

    ofs = json.loads(ruta.read_text(encoding="utf-8"))["oficinas"]
    malos = [o["oficina"] for o in ofs if sin_tildes(o["lugar"]) not in DEPTOS]
    assert not malos, f"{len(malos)} oficinas con un lugar que no es un departamento"
    assert not [o for o in ofs if "@" in o["oficina"]], "un correo pegado al nombre"


def test_una_linea_de_persona_no_se_publica_como_la_direccion():
    """Una línea de persona no se publica como dirección, y una calle con «Dr.» sigue siendo dirección."""
    from scripts.extraer_defensorias import extraer
    ofs, _ = extraer([
        "DEPARTAMENTO DE CANELONES",
        "Defensoría Pública de Ejemplo",
        "Av. Dr. Luis Alberto de Herrera 322",
        "Secretario II Abogado de Def. Públicas Dr/a. INVENTADO SINTETICO, Mario",
    ])
    assert len(ofs) == 1
    assert ofs[0]["direccion"] == "Av. Dr. Luis Alberto de Herrera 322", (
        "una calle con «Dr.» adentro tiene que seguir siendo una dirección")
    assert [p["nombre"] for p in ofs[0]["personas"]] == ["INVENTADO SINTETICO, Mario"]

    # Y LA GUARDA DE ATRÁS, QUE ES LA QUE IMPORTA: una línea de persona que el
    # patrón de persona NO reconoce (acá, porque sigue texto después del
    # paréntesis) **tampoco puede caer en la dirección**. Arreglar el patrón de
    # persona cubre el caso que apareció; esto cubre el siguiente, que es la
    # misma falla con otra redacción. Sin dirección en la lista, para
    # que el campo esté libre y el error pueda ocurrir.
    ofs2, _ = extraer([
        "DEPARTAMENTO DE CANELONES",
        "Defensoría Pública de Ejemplo",
        "Defensor Público Dr/a. INVENTADO SINTETICO, Mario (en comisión) hasta marzo",
    ])
    assert ofs2[0]["direccion"] is None, (
        f"se publicó una persona como dirección: {ofs2[0]['direccion']!r}")
    assert ofs2[0]["personas"] == [], "y tampoco se inventa una persona a medias"
