"""
El diff del directorio de defensorías: la clave estable y sus dos casos (B42).

POR QUÉ ESTO LLEVA TESTS aunque no corra en producción: **un error en el producto
rompe una pantalla; uno en el instrumento produce un informe creíble y falso**
(14.3), y este informe es con el que alguien decide qué se publica en la ficha de
una defensoría.

LO QUE CUIDAN: que el diff sea legible, que era el objetivo de la pieza. Un
cambio de correo leído como una baja y un alta convierte el refresco en algo que
nadie mira.

Datos inventados enteros (R5).
"""

import pytest

from scripts.extraer_defensorias import clave_de, comparar, materia_de


def oficina(nombre, lugar="Montevideo", correo=None, **cambios):
    base = {"oficina": nombre, "lugar": lugar, "direccion": "Calle Inventada 123",
            "telefono": "1907 int. 9999", "correos": [correo] if correo else [],
            "personas": []}
    return {**base, **cambios}


# --- la clave -------------------------------------------------------------------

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


# --- el diff --------------------------------------------------------------------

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


# --- B42: el lugar y el nombre de la oficina (02/10/2026) ---------------------

def test_solo_un_encabezado_que_nombra_un_departamento_cambia_el_lugar():
    """EL FILTRO DESCRIBÍA LA FORMA Y NO EL HECHO (14.6, otra vez).

    `ENCABEZADO` reconoce cualquier línea en mayúsculas, y la página de ADEPU
    tiene 26 de ésas pero **solo 20 nombran un departamento**. Una de las otras,
    «DIVISIÓN RECURSOS HUMANOS», viene DESPUÉS del encabezado de Montevideo, así
    que pisaba el lugar: medido sobre la extracción del 27/09, **las diez
    oficinas de la capital quedaban con «División Recursos Humanos» como lugar**,
    y de ahí pasaban al directorio que una persona iba a leer para saber a dónde
    ir.
    """
    from scripts.extraer_defensorias import departamento_de
    assert departamento_de("DEPARTAMENTO DE CANELONES") == "Canelones"
    assert departamento_de("MONTEVIDEO") == "Montevideo"
    # las dos formas que trae la página, y la segunda es la que dejaba
    # «Departamento Treinta Y Tres» como nombre de lugar
    assert departamento_de("DEPARTAMENTO TREINTA Y TRES") == "Treinta Y Tres"
    # y una sección no es un lugar
    assert departamento_de("DIVISIÓN RECURSOS HUMANOS") is None
    assert departamento_de("CONSULTORIOS JURÍDICOS") is None


def test_el_nombre_de_la_oficina_no_se_lleva_el_correo_pegado():
    """Cinco títulos de la página traían el correo adentro —uno dos veces— y así
    entraban al directorio. El nombre termina donde empieza el correo."""
    from scripts.extraer_defensorias import extraer
    lineas = ["DEPARTAMENTO DE CANELONES",
              "Defensoria de Oficio Criminal: defcriminal@poderjudicial.gub.uy",
              "Tel.: 1907 Int. 1234"]
    ofs, _sueltas = extraer(lineas)   # devuelve (oficinas, líneas que no entraron)
    assert len(ofs) == 1
    assert ofs[0]["oficina"] == "Defensoria de Oficio Criminal", ofs[0]["oficina"]
    assert ofs[0]["lugar"] == "Canelones"


def test_la_extraccion_publicada_no_tiene_ningun_lugar_que_no_sea_un_departamento():
    """LA DIRECCIÓN QUE IMPORTA, sobre el archivo de verdad: lo que este test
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
    """UNA DIRECCIÓN ES UNA CALLE, NO UNA PERSONA (B42, 02/10/2026).

    `DIRECCION` acepta cualquier línea que empiece con mayúscula o número, o sea
    que es el cajón donde cae lo que no matcheó nada. **Una línea de persona
    cuyo cargo tiene un punto adentro —«… de Def. Públicas Dr/a. …»— rompía el
    patrón de persona y se publicaba como la dirección de una defensoría**, y así
    llegó al directorio que se publicó el 02/10. Es la 14.6 en el campo donde más
    caro sale: el nombre de alguien impreso como un domicilio.

    LAS DOS DIRECCIONES: la línea de persona entra como persona —el cargo con
    punto ya no la rompe— y no como dirección; y una calle con «Dr.» adentro
    sigue siendo una dirección, que es el caso que la 14.2 tiene catalogado con
    los juzgados de Las Piedras.
    """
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
    # patrón de persona NO reconoce —acá, porque sigue texto después del
    # paréntesis— **tampoco puede caer en la dirección**. Arreglar el patrón de
    # persona cubre el caso que apareció; esto cubre el siguiente, que es la
    # misma falla con otra redacción. Sin dirección de verdad en la lista, para
    # que el campo esté libre y el error pueda ocurrir.
    ofs2, _ = extraer([
        "DEPARTAMENTO DE CANELONES",
        "Defensoría Pública de Ejemplo",
        "Defensor Público Dr/a. INVENTADO SINTETICO, Mario (en comisión) hasta marzo",
    ])
    assert ofs2[0]["direccion"] is None, (
        f"se publicó una persona como dirección: {ofs2[0]['direccion']!r}")
    assert ofs2[0]["personas"] == [], "y tampoco se inventa una persona a medias"
