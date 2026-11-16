"""
El extractor de sedes del listado de autoridades del PJ.

TODAS LAS LÍNEAS DE ACÁ SON INVENTADAS (R5). Reproducen la ESTRUCTURA del
PDF real, no su contenido: lugares que no existen y turnos que ningún juzgado
tiene. El PDF real no entra al repo ni a los tests: trae nombres de personas.
"""

from tests.taller_marca import solo_en_el_taller
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import sedes_pj


def _lineas(*textos, pagina=1):
    return [(pagina, t) for t in textos]


def _fila(filas, sede):
    encontradas = [f for f in filas if f["sede"] == sede]
    assert len(encontradas) == 1, f"esperaba una fila para {sede!r}, hay {len(encontradas)}"
    return encontradas[0]


# --- estructura ---------------------------------------------------------------

def test_el_edificio_pegado_a_un_titulo_es_la_direccion_de_ese_grupo():
    """EL CASO QUE MUESTRA QUE EL PDF NO ES UNIFORME.

    En la mayoría de los grupos la dirección es una línea propia debajo del
    título. En algunos, debajo del título viene OTRA línea con forma de
    título: "Centro de Justicia de X (sito en <dirección>)". Es el edificio. El
    primer extractor la tomó como un grupo nuevo: los mails de los juzgados
    quedaron colgados del edificio, sin dirección, y el título de los juzgados
    quedó con la dirección y sin mails. Varias sedes reales sin dirección
    usable, teniendo la dirección en el documento.
    """
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 94º y 95º Tº",
        "Centro de Justicia de Villa Inventada (sito en Calle Uno y Calle Dos)",
        "Tel: 1907 Int. 9994",
        "Jdo.Ldo. Villa Inventada 94 T: jinventada94@poderjudicial.gub.uy",
        "Jdo.Ldo. Villa Inventada 95 T: jinventada95@poderjudicial.gub.uy",
    ))
    assert len(filas) == 2, "el edificio no puede abrir un grupo propio"
    for sede in ("Jdo.Ldo. Villa Inventada 94 T", "Jdo.Ldo. Villa Inventada 95 T"):
        f = _fila(filas, sede)
        assert f["direccion"] == "Calle Uno y Calle Dos"
        assert f["origen_direccion"] == "edificio"
        assert f["grupo"] == "Jdo.Ldo.Villa Inventada 94º y 95º Tº"
        assert f["usable_direccion"] == "sí"


def test_el_edificio_sin_titulo_antes_abre_su_propio_grupo():
    """La contracara: si antes no hay un título esperando dirección, la línea
    del edificio es el grupo, con la dirección tomada del paréntesis."""
    grupos = sedes_pj.extraer(_lineas(
        "Villa Inventada",
        "Centro de Justicia de Villa Inventada (sito en Calle Tres 999)",
        "Tel: 1907 Int. 9993",
        "Oficina Inventada: oinventada@poderjudicial.gub.uy",
    ))
    assert len(grupos) == 1
    assert grupos[0]["direccion"] == "Calle Tres 999"
    assert grupos[0]["origen_direccion"] == "título"


def test_la_direccion_de_linea_propia_se_aplica_a_todo_el_grupo():
    filas = sedes_pj.tabla(_lineas(
        "Pueblo Ficticio",
        "Jdo.Ldo.Pueblo Ficticio 96º, 97º y 98º Tº",
        "Calle Ficticia Nº 999",
        "Tel: 1907 Int. 9996",
        "Jdo.Ldo. Pueblo Ficticio 96 T: jficticio96@poderjudicial.gub.uy",
        "Jdo.Ldo. Pueblo Ficticio 97 T: jficticio97@poderjudicial.gub.uy",
        "Jdo.Ldo. Pueblo Ficticio 98 T: jficticio98@poderjudicial.gub.uy",
    ))
    assert {f["direccion"] for f in filas} == {"Calle Ficticia Nº 999"}
    assert len({f["mail"] for f in filas}) == 3, "el mail es de cada sede, no del grupo"


def test_el_indice_final_corta_el_ultimo_grupo():
    """El PDF termina con un índice: títulos seguidos del número de página.

    Que esas líneas no abran grupos lo garantiza otra regla (un título con
    número al final no es título). Lo que ESTA regla hace es otra cosa: cuando
    empieza el índice, el último grupo se cierra, y nada de lo que venga
    después se le pega. La primera versión del test verificaba solo lo
    primero, y la mutación que sacaba esta regla lo dejaba en verde.
    """
    grupos = sedes_pj.extraer(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 94º Tº",
        "Calle Inventada 123",
        "Tel: 1907 Int. 9994",
        "Jdo.Ldo. Villa Inventada 94 T: jinventada94@poderjudicial.gub.uy",
        "Jdo.Paz 91a.Sec.Pueblo Ficticio 99",
        "Juzgados de Villa Inventada 97",
        "Tel: 1907 Int. 0000",
    ))
    assert len(grupos) == 1, "el índice no puede abrir grupos"
    assert grupos[0]["telefonos"] == ["1907 Int. 9994"], "lo que viene después del índice no es del último grupo"


# --- personas -------------------------------------------------------------------

def test_ninguna_linea_de_personas_llega_a_la_tabla():
    """LISTA DE LO QUE PASA, NUNCA DE LO QUE SE TAPA (sección 14.6).

    Las líneas de personas no se reconocen para taparlas: no tienen ninguna de
    las formas permitidas y por eso quedan afuera. Por eso incluye un título
    que ningún filtro de cargos tendría previsto ("Mtra."), que es cómo el
    primer filtro dejó pasar a alguien con "Psic.".
    """
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 94º Tº",
        "Calle Inventada 123",
        "Tel: 1907 Int. 9994",
        "Jdo.Ldo. Villa Inventada 94 T: jinventada94@poderjudicial.gub.uy",
        "Juez Ldo. Dr/a. APELLIDOINVENTADO, Nombreinventado",
        "Psic. OTROAPELLIDO, Otronombre",
        "Mtra. TERCERAPELLIDO, Tercernombre",
        "Actuario Adjunto Esc. CUARTOAPELLIDO, Cuartonombre",
    ))
    volcado = " ".join(str(v) for f in filas for v in f.values()).upper()
    for rastro in ("APELLIDOINVENTADO", "OTROAPELLIDO", "TERCERAPELLIDO", "CUARTOAPELLIDO", "NOMBRE"):
        assert rastro not in volcado, f"se coló una línea de personas: {rastro}"


# --- estado y usabilidad ---------------------------------------------------------

def test_una_seccion_suprimida_queda_sin_direccion_ni_telefono():
    """LO QUE NO SE PUEDE USAR NO ESTÁ. No es "marcada como no usable": es
    vacía. Una suprimida que se muestre manda a alguien a un juzgado que no
    existe."""
    filas = sedes_pj.tabla(_lineas(
        "Paraje Inventado",
        "Jdo.Paz 93a.Sec.Pueblo Ficticio",
        "Suprimida (Conforma una comunidad geográfica)",
        "Tel: 1907 Int. 9993",
    ))
    f = _fila(filas, "Jdo.Paz 93a.Sec.Pueblo Ficticio")
    assert f["estado"] == "suprimida"
    assert f["direccion"] == "" and f["telefono"] == ""
    assert f["usable_direccion"] == "no"


def test_una_sede_con_nota_asumio_no_queda_usable():
    filas = sedes_pj.tabla(_lineas(
        "Paraje Inventado",
        "Jdo.Paz 92a.Sec.Pueblo Ficticio",
        "Calle Inventada 456",
        "Tel: 1907 Int. 9992",
        "Jdo.Paz 92 Secc. Pueblo Ficticio: jpaz92@poderjudicial.gub.uy",
        "Asumió: La 90ª Sec. de Pueblo Ficticio",
    ))
    f = _fila(filas, "Jdo.Paz 92 Secc. Pueblo Ficticio")
    assert f["estado"] == "revisar"
    assert f["usable_direccion"] == "no"


def test_un_mail_que_figura_para_dos_sedes_queda_marcado_y_no_se_resuelve():
    """Puede ser un error de tipeo del PJ o una casilla compartida. Desde el
    documento no se sabe, así que se marca y no se elige."""
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 94º y 95º Tº",
        "Calle Inventada 123",
        "Tel: 1907 Int. 9994",
        "Jdo.Ldo. Villa Inventada 94 T: jinventada94@poderjudicial.gub.uy",
        "Jdo.Ldo. Villa Inventada 95 T: jinventada94@poderjudicial.gub.uy",
    ))
    assert {f["mail_dudoso"] for f in filas} == {"sí"}
    assert {f["usable_direccion"] for f in filas} == {"sí"}, "el mail dudoso no invalida la dirección"


# --- clasificación --------------------------------------------------------------

@pytest.mark.parametrize("nombre, esperado", [
    ("Jdo.Paz 97a.Sec.Flores", ("paz de sección", "FLORES", 97)),
    ("Jdo.Paz 97 Secc. Flores", ("paz de sección", "FLORES", 97)),
    ("Jdo.Ldo. Flores 98ºT", ("letrado", "FLORES", 98)),
    ("JUZGADO LDO. DE FLORES DE 99° TURNO", ("letrado", "FLORES", 99)),
    ("Jdo.Ldo. Flores 96to T", ("letrado", "FLORES", 96)),
    ("Juzgado Ldo.Civil 95º Tº", ("letrado", "CIVIL", 95)),
    ("Trib.Apel. Civil 94 T", ("tribunal", "CIVIL", 94)),
    ("Jdo.Paz Dptal. Flores 93 T", ("paz departamental", "FLORES", 93)),
    ("Jdo.Paz Dptal. Cap. 97 T", ("paz departamental", "MONTEVIDEO", 97)),
    ("Juzgado Conciliacion 97 To", ("letrado", "CONCILIACION", 97)),
])
def test_el_clasificador_lee_tipo_lugar_y_numero(nombre, esperado):
    assert sedes_pj.clasificar(nombre) == esperado


def test_tribunal_es_solo_lo_que_empieza_como_tribunal():
    """Buscar `TRIB` en cualquier parte del nombre atrapa "tributario": un
    nombre que no era tribunal terminó clasificado como uno."""
    assert sedes_pj.clasificar("Juzgado Ldo. Tributario de Villa Inventada 91 T")[0] != "tribunal"
    assert sedes_pj.clasificar("Jdo.Ldo. Flores 92 T (Apelaciones)")[0] != "tribunal"


# --- tipo de juzgado ------------------------------------------------------------

def _titulos_del_borrador():
    md = (Path(__file__).resolve().parent.parent / "consulta-3-juzgados.md").read_text(encoding="utf-8")
    seccion = md.split("## Los borradores", 1)[1].split("## Las preguntas", 1)[0]
    return [l[4:].strip() for l in seccion.splitlines() if l.startswith("### ")]


@solo_en_el_taller
def test_los_tipos_del_codigo_son_los_titulos_del_borrador():
    """Dos listas de tipos, una en el código y otra en el documento que corrige
    el abogado, divergen solas (sección 14.4). Cuando vuelva la consulta, la
    descripción se carga por título: si un título cambió en el documento y no
    acá, esto se pone rojo antes de que un tipo quede sin texto en silencio."""
    assert list(sedes_pj.TIPOS_JUZGADO) == _titulos_del_borrador()


@pytest.mark.parametrize("nombre, esperado", [
    ("Juzgado Ldo.Civil 95º Tº", "Juzgado Letrado de Primera Instancia en lo Civil"),
    ("Jdo.Ldo. Trabajo 90 T", "Juzgado Letrado del Trabajo"),
    ("Jdo.Ldo. Familia Especializado 94° T", "Juzgado Letrado de Familia Especializado"),
    ("Jdo.Ldo. Flores 98 T", "Juzgado Letrado de Primera Instancia del Interior"),
    ("Jdo.Ldo. Ciudad la Costa 97 T", "Juzgado Letrado de Primera Instancia del Interior"),
    ("Jdo.Ldo. Paso los Toros 96 T", "Juzgado Letrado de Primera Instancia del Interior"),
    ("Jdo.Ldo. Flores 97 T (Civil, Cont. Administrativo y Concursal)", "Juzgado Letrado de Primera Instancia del Interior"),
    ("Jdo.Ldo. Flores 96 T (Fam Esp)", "Juzgado Letrado de Familia Especializado"),
    ("Juzgado Paz Dptal.Cap. 93 o T o", "Juzgado de Paz Departamental de la Capital"),
    ("Jdo.Paz Dptal. Flores 92 T", "Juzgado de Paz Departamental del Interior"),
    ("Trib.Apel. Civil 91 T", "Tribunal de Apelaciones"),
    ("Jdo.Ldo. Flores 89 T Esp en VBG, VD y Sexual", "Juzgado Letrado Especializado en Violencia de Género, Doméstica y Sexual"),
    ("Jdo.Ldo.Esp.Violencia Gén, Domés y Sexual de Flores 88º T", "Juzgado Letrado Especializado en Violencia de Género, Doméstica y Sexual"),
    ("Jdo.Ldo. Ejec y Vig Flores 87 T", "Juzgado Letrado de Ejecución y Vigilancia"),
    ("Juzgado de Conciliacion 86° Turno", "Juzgado de Conciliación"),
])
def test_el_tipo_de_juzgado_sale_del_nombre(nombre, esperado):
    assert sedes_pj.tipo_juzgado(nombre) == esperado


@pytest.mark.parametrize("nombre", [
    "Jdo.Paz 97a.Sec.Flores",                      # ciudad o rural: el nombre no lo dice
    "Juzgado Ldo. Penal Crimen Organizado 85 T",     # sin borrador
    "Oficina Inventada",
])
def test_ante_la_duda_el_tipo_queda_vacio(nombre):
    """Preferimos no describir un juzgado a describirlo mal: vacío es una
    respuesta, no un error."""
    assert sedes_pj.tipo_juzgado(nombre) == ""


def test_cada_fila_de_la_tabla_lleva_su_tipo():
    filas = sedes_pj.tabla(_lineas(
        "Flores",
        "Jdo.Ldo.Flores 98º Tº",
        "Calle Inventada 123",
        "Tel: 1907 Int. 9998",
        "Jdo.Ldo. Flores 98 T: jflores98@poderjudicial.gub.uy",
    ))
    assert _fila(filas, "Jdo.Ldo. Flores 98 T")["tipo_juzgado"] == "Juzgado Letrado de Primera Instancia del Interior"


# --- registros de prueba ------------------------------------------------------------

def test_la_sede_de_prueba_conocida_hace_fallar_la_carga():
    """Sección 14.5. Es un nombre REAL de un sistema del PJ en producción, y se
    escribe acá a propósito: el test existe para que no pueda entrar nunca. No
    se filtra en silencio: la carga falla."""
    with pytest.raises(sedes_pj.RegistroDePrueba):
        sedes_pj.tabla(_lineas(
            "Villa Inventada",
            "Juzgado Testeo Tecnología",
            "Calle Inventada 123",
            "Tel: 1907 Int. 9990",
            "Juzgado Testeo Tecnología: jtesteo@poderjudicial.gub.uy",
        ))


def test_un_nombre_con_forma_de_prueba_tambien_hace_fallar_la_carga():
    with pytest.raises(sedes_pj.RegistroDePrueba):
        sedes_pj.verificar_sin_prueba([{"sede": "Jdo.Ldo. Demo 90 T", "grupo": "Jdo.Ldo. Demo 90º Tº"}])


def test_una_sede_comun_no_se_confunde_con_una_de_prueba():
    """La otra dirección: el patrón no puede comerse sedes reales, porque la
    carga fallaría por nada y la regla se desactivaría."""
    for nombre in ("Jdo.Ldo. Flores 98 T", "Juzgado Ldo.Civil 95º Tº", "Jdo.Paz 97a.Sec.Flores",
                   "Jdo.Ldo. Ejec y Vig Flores 91 T"):
        assert not sedes_pj.es_de_prueba(nombre), nombre


# --- limpieza de lo que se le muestra a la persona ----------------------------

def test_el_telefono_sale_sin_fax_sin_vacios_y_sin_repetidos():
    assert sedes_pj.limpiar_telefonos(["1907 Int. 9901", "-"]) == "1907 Int. 9901"
    assert sedes_pj.limpiar_telefonos(["1907 Int. 9902", "(Fax) 49990000"]) == "1907 Int. 9902"
    assert (sedes_pj.limpiar_telefonos(["4999 0001", "4999 0002", "4999 0001"])
            == "4999 0001 | 4999 0002")


def test_la_direccion_sale_sin_guion_final_y_con_el_edificio_al_final():
    assert (sedes_pj.limpiar_direccion("(Palacio Inventado) Pasaje Inventado 9999.-")
            == "Pasaje Inventado 9999 (Palacio Inventado)")
    assert sedes_pj.limpiar_direccion("Calle Inventada 123.") == "Calle Inventada 123"
    assert sedes_pj.limpiar_direccion("Calle Inventada s/n") == "Calle Inventada s/n"


def test_una_calle_con_nombre_de_doctor_es_una_direccion():
    """Las Piedras: la dirección empieza como avenida y trae "Dr.", y la marca
    de persona la descartaba. Tres juzgados letrados quedaban sin dirección."""
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 91º Tº",
        "Av. Dr. Inventado esq. Calle Falsa.-",
        "Tel: 4999 0091",
        "Jdo.Ldo. Villa Inventada 91 T: jinventada91@poderjudicial.gub.uy",
    ))
    assert _fila(filas, "Jdo.Ldo. Villa Inventada 91 T")["direccion"] == "Av. Dr. Inventado esq. Calle Falsa"


def test_una_persona_en_posicion_de_direccion_sigue_afuera():
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 92º Tº",
        "Dra. Inventada Persona y Otra 12",
        "Tel: 4999 0092",
        "Jdo.Ldo. Villa Inventada 92 T: jinventada92@poderjudicial.gub.uy",
    ))
    f = _fila(filas, "Jdo.Ldo. Villa Inventada 92 T")
    assert f["direccion"] == "" and "Persona" not in repr(f)


@pytest.mark.parametrize("renglon, direccion", [
    ("Dr.Inventado esq.Calle Falsa", "Dr.Inventado esq.Calle Falsa"),
    ("Ing. Inventado 1234", "Ing. Inventado 1234"),
])
def test_una_calle_que_empieza_con_un_titulo_es_una_direccion(renglon, direccion):
    """El filtro de personas se adelantaba a la lista de lo que pasa: una calle
    con el título adelante quedaba afuera sin que nada fallara."""
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 93º Tº",
        renglon,
        "Tel: 4999 0093",
        "Jdo.Ldo. Villa Inventada 93 T: jinventada93@poderjudicial.gub.uy",
    ))
    assert _fila(filas, "Jdo.Ldo. Villa Inventada 93 T")["direccion"] == direccion


def test_una_persona_con_el_turno_no_pasa_por_calle():
    filas = sedes_pj.tabla(_lineas(
        "Villa Inventada",
        "Jdo.Ldo.Villa Inventada 94º Tº",
        "Dra. Inventada Persona 2º Tº",
        "Tel: 4999 0094",
        "Jdo.Ldo. Villa Inventada 94 T: jinventada94@poderjudicial.gub.uy",
    ))
    assert _fila(filas, "Jdo.Ldo. Villa Inventada 94 T")["direccion"] == ""


# --- B132: las variantes que cambian de juzgado ---------------------------------
#
# «Familia 1» y «Familia Especializado 1» son dos juzgados con dos direcciones, y
# tenían la misma estructura: la tabla no guardaba ninguna y la ficha no
# encontraba ninguna. Números de turno inventados, como el resto del archivo.

import sedes as mod_sedes

PARES = [
    ("Jdo.Ldo. Familia 94 T", "Jdo.Ldo. Familia Esp 94 T"),
    ("Jdo.Ldo. Canelones 95 T", "Jdo.Ldo. Ejec y Vig Canelones 95 T"),
    ("Jdo.Ldo. Salto 96 T", "Jdo.Ldo. Salto 96 T Esp en VBG, VD y Sexual"),
]


@pytest.mark.parametrize("comun,variante", PARES)
def test_la_variante_separa_dos_juzgados_con_el_mismo_lugar_y_numero(comun, variante):
    assert mod_sedes.clave_estructura(comun) != mod_sedes.clave_estructura(variante)


@pytest.mark.parametrize("corta,larga", [
    ("Jdo.Ldo. Familia Esp 94 T", "Juzgado Letrado de Familia Especializado de 94º Turno"),
    ("Jdo.Ldo. Familia Especializado 94 T", "Jdo.Ldo. Familia Esp. 94 T"),
    ("Jdo.Ldo. Ejec y Vig Canelones 95 T",
     "Juzgado Letrado de Ejecución y Vigilancia de Canelones de 95º Turno"),
])
def test_las_formas_de_escribir_la_misma_variante_dan_la_misma_clave(corta, larga):
    """El listado abrevia y la Ventanilla escribe entero: tienen que encontrarse."""
    assert mod_sedes.clave_estructura(corta) == mod_sedes.clave_estructura(larga)


def test_sin_variante_la_clave_es_la_de_antes():
    """Lo que ya se encontraba se sigue encontrando: la clave de un juzgado sin
    variante no cambia."""
    assert mod_sedes.clave_estructura("Jdo.Ldo. Familia 94 T") == "letrado|FAMILIA|94"


def test_tipo_juzgado_y_la_estructura_usan_la_misma_variante():
    """Una sola definición: si una de las dos cambia la expresión, la otra
    también."""
    for comun, variante in PARES:
        assert not sedes_pj.variante(comun) and sedes_pj.variante(variante)
        assert sedes_pj.tipo_juzgado(comun) != sedes_pj.tipo_juzgado(variante)


# --- B94: la instancia, verificada con nombres vistos ----------------------------

@pytest.mark.parametrize("nombre,esperada", [
    ("Suprema Corte de Justicia", "corte"),            # 31 movimientos reales
    ("Trib.Apel. Civil 94 T", "tribunal"),             # la forma del listado
    ("Tribunal de Apelaciones en lo Civil de 94º Turno", "tribunal"),
    ("Jdo.Ldo. Rocha 94ºT", "primera"),
    ("Jdo.Paz 94a.Sec.Rocha", "primera"),
    ("Oficina inventada de ejemplo", None),
])
def test_la_instancia_sale_del_nombre_y_ante_la_duda_no_se_afirma(nombre, esperada):
    assert sedes_pj.instancia(nombre) == esperada


@pytest.mark.parametrize("web_service, listado", [
    ("Juzgado Paz Dptal.Cap. 97o To", "Jdo.Paz Dptal. Cap. 97 T"),
    ("Juzgado de Conciliación de 97º Turno", "Juzgado Conciliacion 97 To"),
])
def test_la_capital_y_la_conciliacion_emparejan_con_el_listado(web_service, listado):
    """B230: el web service escribe «Juzgado Paz Dptal.Cap. 3o To» y el listado
    «Jdo.Paz Dptal. Cap. 3 T». El nombre normalizado no coincide, y sin lugar no
    había estructura: la ficha salía sin datos aunque la tabla los tuviera."""
    assert mod_sedes.clave(web_service) != mod_sedes.clave(listado)
    assert mod_sedes.clave_estructura(web_service) == mod_sedes.clave_estructura(listado) is not None


def test_cap_no_le_pone_montevideo_a_un_juzgado_que_ya_tiene_lugar():
    assert sedes_pj.clasificar("Jdo.Paz Dptal. Flores 93 T")[1] == "FLORES"
