"""
El juzgado: datos de contacto, teléfonos enlazables, horario con vigencia, y
las descripciones de cada tipo, que tienen que ser las del documento.

Datos inventados (R5): calles, correos y números que no existen.
"""

from tests.taller_marca import solo_en_el_taller
import pytest
import re
from datetime import date, timedelta
from pathlib import Path

import juzgados
import politicas
import textos
from scripts import sedes_pj

HOY = date(2026, 9, 14)
FILA = {"nombre": "Jdo.Ldo. Inventado 91 T", "direccion": "Calle Inventada 123",
        "localidad": "Villa Inventada", "telefono": "1907 Int. 9901",
        "mail": "jinventado91@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia"}


@solo_en_el_taller
def test_las_descripciones_son_las_del_documento_y_los_tipos_los_del_extractor():
    """Dos copias del mismo texto divergen solas (sección 14.4)."""
    md = (Path(juzgados.__file__).parent / "consulta-3-juzgados.md").read_text()
    del_documento = {}
    for bloque in re.split(r"^### ", md, flags=re.M)[1:]:
        titulo, _, cuerpo = bloque.partition("\n")
        citas = [l[1:].strip() for l in cuerpo.splitlines() if l.startswith(">")]
        if not citas:
            continue
        parrafos = " ".join(c if c else "\n\n" for c in citas)
        del_documento[titulo.strip()] = " ".join(parrafos.split(" ")).replace(" \n\n ", "\n\n")
    assert set(juzgados.DESCRIPCIONES) == set(sedes_pj.TIPOS_JUZGADO)
    for tipo, (texto, procedencia) in juzgados.DESCRIPCIONES.items():
        if texto is None:
            # UN TIPO PUEDE NO TENER DESCRIPCIÓN, DECLARÁNDOLO (B142), y
            # entonces LAS DOS COPIAS TIENEN QUE COINCIDIR TAMBIÉN EN LA
            # AUSENCIA: si el documento siguiera trayendo su cita, el abogado
            # validaría un texto que la persona no lee. Esto no afloja el
            # test: le agrega la dirección que antes no miraba.
            assert procedencia == juzgados.SIN_DESCRIPCION, tipo
            assert tipo not in del_documento, tipo
            continue
        assert " ".join(texto.split()) == " ".join(del_documento[tipo].split()), tipo
        assert procedencia.startswith("borrador propio")


def test_el_telefono_simple_se_enlaza_con_la_central_y_el_interno_al_lado():
    t = juzgados.telefonos("1907 Int. 9901 | 4999 0001")
    assert t[0]["tel"] == "1907" and t[0]["interno"] == "9901"
    assert t[1]["tel"] == "49990001" and t[1]["interno"] is None


def test_un_telefono_con_texto_adentro_va_sin_enlace_y_con_el_turno_escrito():
    """Sin turno de la sede no se filtra nada: va completo, sin enlace, y con
    "Tº" escrito "Turno" (14/09/2026: antes iba tal cual, abreviado)."""
    t = juzgados.telefonos("2º Tº 1907 Int. 9902 - 3º Tº 1907 Int. 9903")
    assert len(t) == 1 and t[0]["tel"] is None
    assert t[0]["texto"] == "2º Turno 1907 Int. 9902 - 3º Turno 1907 Int. 9903"


def test_con_el_turno_de_la_sede_quedan_sus_tramos_y_los_que_no_nombran_turno():
    """Rocha 5º recibía también el interno del 3º. LA REGLA CAMBIÓ el
    14/09/2026: con el filtro aplicado, la etiqueta del turno propio sobra y el
    tramo se enlaza. Mismo caso, expectativa nueva."""
    t = juzgados.telefonos("3º Tº 1907 Int. 9970 - 4º y 5º Tº 1907 Int. 9971 | 4999 6238",
                           turno=5)
    assert [(x["texto"], x["tel"], x["interno"]) for x in t] == [
        ("1907 Int. 9971", "1907", "9971"), ("4999 6238", "49996238", None)]


def test_sin_filtro_la_etiqueta_de_turno_no_se_saca():
    """Sin el filtro no se sabe si ese turno es el de la sede."""
    t = juzgados.telefonos("4º Tº 1907 Int. 9971")
    assert t[0]["tel"] is None


def test_dos_telefonos_con_guion_se_parten_si_los_dos_tienen_forma():
    t = juzgados.telefonos("4999 0002 - 1907 Int. 9904")
    assert [(x["tel"], x["interno"]) for x in t] == [("49990002", None), ("1907", "9904")]


def test_si_un_lado_no_tiene_forma_de_telefono_va_entero_sin_enlace():
    t = juzgados.telefonos("4999 0004 - Fax 4999 0005")
    assert len(t) == 1 and t[0]["tel"] is None
    assert t[0]["texto"] == "4999 0004 - Fax 4999 0005"


def test_el_guion_dentro_del_numero_se_enlaza():
    t = juzgados.telefonos("4999-0003")
    assert (t[0]["tel"], t[0]["central"]) == ("49990003", "4999-0003")


def test_varios_internos_se_enlazan_con_la_central():
    t = juzgados.telefonos("1907 Int. 9905 y 9906")
    assert (t[0]["tel"], t[0]["interno"]) == ("1907", "9905 y 9906")


def test_si_el_texto_no_nombra_el_turno_de_la_sede_va_completo():
    t = juzgados.telefonos("1907 Int. (2°) 9912 - (6°) 9916", turno=4)
    assert [x["texto"] for x in t] == ["1907 Int. (2º Turno) 9912 - (6º Turno) 9916"]


def test_el_horario_no_se_muestra_pasada_su_vigencia():
    """Vencido NO se muestra el viejo: puede mandar a alguien a una puerta
    cerrada. LA REGLA CAMBIÓ el 14/09/2026: de 30 días desde la verificación a
    una vigencia fija, estimada."""
    vence = politicas.HORARIO_VIGENTE_HASTA
    assert juzgados.horario(vence) == politicas.HORARIO_ATENCION_PUBLICO
    assert juzgados.horario(vence + timedelta(days=1)) is None


def test_el_horario_es_una_linea_sola_y_sin_texto_nuestro():
    """B61 (17/09/2026), decidido por el responsable EN DOS PASOS: primero salió
    la salvedad de la mañana y después el rótulo. La tarjeta se lee de un
    vistazo en un teléfono y la línea es el horario y nada más.

    EL COSTO ESTÁ ESCRITO EN 14.5 y se asumió: las oficinas trabajan de 12:00 a
    18:15 y atienden al público de 13:00 a 18:00, así que sin el rótulo la
    línea se puede leer como el horario del juzgado; y sin la salvedad, quien
    podía ir de mañana no se entera. Las dos cuestan una oportunidad, no una
    puerta cerrada, y el teléfono está en la misma tarjeta.

    Lo que sí se verifica es que no vuelva a entrar texto nuestro: la línea es
    el valor de la constante, sin envolver. **La única excepción es la de los
    juzgados que se atienden en la OFGECEN** (B230, 11/10/2026): ahí la línea lleva
    el rótulo «Horario de la oficina:», y lo sostienen los tests de más abajo.

    No cubre que el horario sea el vigente: eso lo decide `HORARIO_VIGENTE_HASTA`
    y el test de más arriba."""
    assert not hasattr(textos, "JUZGADO_HORARIO"), "la línea va sin texto nuestro"
    linea = politicas.HORARIO_ATENCION_PUBLICO
    assert "." not in linea and "\n" not in linea, "una sola línea, sin segunda oración"
    assert linea == linea.strip() and linea


def test_los_dos_horarios_se_escriben_con_la_misma_forma():
    """B336 (12/10/2026, decisión del responsable): la coma reemplaza al guion y
    «hs» se va, EN TODAS las tarjetas: el general y el de la OFGECEN.

    Compara las dos constantes ENTRE SÍ y contra la forma, no contra un literal
    copiado de ellas: un test que compara una constante consigo misma no puede
    fallar (14.3). Lo que se pone rojo es que alguien escriba una de las dos a
    mano con otro separador, que es lo que hoy las tenía distintas de lo pedido.

    No cubre que la hora sea la de la circular: eso lo dice la fuente anotada
    arriba de cada constante."""
    for linea in (politicas.HORARIO_ATENCION_PUBLICO, politicas.OFGECEN_HORARIO):
        assert linea.startswith("L a V, "), linea
        assert " - " not in linea and "hs" not in linea, linea
        assert linea.split(", ")[1].count(" a ") == 1, linea


def test_el_aviso_del_horario_arranca_quince_dias_antes():
    hasta = politicas.HORARIO_VIGENTE_HASTA
    assert juzgados.horario_por_vencer(hasta - timedelta(days=politicas.DIAS_AVISO_HORARIO + 1)) is None
    assert juzgados.horario_por_vencer(hasta - timedelta(days=politicas.DIAS_AVISO_HORARIO)) == politicas.DIAS_AVISO_HORARIO
    assert juzgados.horario_por_vencer(hasta + timedelta(days=2)) == -2


def test_con_datos_el_mensaje_dice_todo_sin_negar_lo_que_acaba_de_ofrecer(monkeypatch):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: dict(FILA))
    j = juzgados.ficha(None, politicas.HORARIO_VERIFICADO_EL, sede="Jdo.Ldo. Inventado 91ºT")
    texto = juzgados.texto_bot("divorcio", j, textos)
    for parte in ("Calle Inventada 123, Villa Inventada", "Tel: 1907 Interno 9901",
                  "Correo: jinventado91@poderjudicial.gub.uy",
                  juzgados.descripcion("Juzgado Letrado de Familia")):
        assert parte in texto
    assert ('<a href="https://www.google.com/maps/search/?api=1&amp;query='
            'Calle+Inventada+123%2C+Villa+Inventada%2C+Uruguay">'
            f'{textos.JUZGADO_MAPA}</a>') in texto
    assert "escribiles" not in texto.lower()
    # Después del correo y el teléfono no va una negación: se sacó el 14/09/2026.
    assert "servicio de consultas" not in texto


def test_sin_datos_dice_el_nombre_y_nada_mas(monkeypatch):
    """LA EXCEPCIÓN DE LA 14.5 (19/09/2026, decisión del responsable): un dato
    de contacto de un juzgado que no tenemos no se muestra, ni se anuncia que
    falta. La ficha queda con el nombre."""
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: None)
    j = juzgados.ficha(None, HOY, sede="Jdo.Ldo. Inventado 91ºT")
    texto = juzgados.texto_bot("divorcio", j, textos)
    assert "Juzgado Letrado de Inventado de 91º Turno" in texto
    assert "@" not in texto and "Tel" not in texto
    assert "no tenemos" not in texto.lower() and "contacto" not in texto.lower()
    assert not hasattr(textos, "JUZGADO_SIN_DATOS")


def test_si_la_tabla_no_se_puede_leer_no_rompe(monkeypatch):
    def rompe(conn, sede):
        raise RuntimeError("sin tabla")
    monkeypatch.setattr(juzgados.sedes, "datos_de", rompe)
    assert juzgados.ficha(None, HOY, sede="Jdo.Ldo. Inventado 91ºT")["tiene_datos"] is False


def test_sin_sede_lo_dice_con_nuestro_sujeto():
    assert juzgados.texto_bot("divorcio", None, textos) == \
        textos.BOT_JUZGADO_SIN_SEDE.format(alias="divorcio")


def test_las_descripciones_dicen_que_hace_y_no_donde_esta():
    """"El juzgado del interior donde empiezan..." lo definía por la ubicación,
    y hay muchos en el interior. La dirección ya dice dónde está."""
    for tipo, (texto, _) in juzgados.DESCRIPCIONES.items():
        if texto is None:      # declarado sin descripción (B142)
            continue
        plano = texto.lower()
        for ubicacion in ("del interior", "de su zona", "de su localidad", "zona rural",
                          "cometidas en montevideo"):
            assert ubicacion not in plano, (tipo, ubicacion)


@pytest.mark.parametrize("abreviado, entero", [
    ("Jdo.Ldo. Ejemplo 2 T", "Juzgado Letrado de Ejemplo de 2º Turno"),
    ("Jdo.Ldo. Ejemplo 2ºT", "Juzgado Letrado de Ejemplo de 2º Turno"),
    ("Jdo.Ldo. Villa Ejemplo 9 T", "Juzgado Letrado de Villa Ejemplo de 9º Turno"),
    ("Jdo.Ldo. Familia 99 T", "Juzgado Letrado de Familia de 99º Turno"),
    ("Jdo.Ldo. Familia Esp 98 T", "Juzgado Letrado de Familia Especializado de 98º Turno"),
    ("Jdo.Ldo. Civil 97 T", "Juzgado Letrado en lo Civil de 97º Turno"),
    ("Jdo.Ldo. Ejec. y Vig. 96 T", "Juzgado Letrado de Ejecución y Vigilancia de 96º Turno"),
    ("Jdo.Ldo. Ejemplo 9 T (Civil, Cont. Administrativo)",
     "Juzgado Letrado de Ejemplo de 9º Turno (Civil, Contencioso Administrativo)"),
    ("Jdo.Paz 9 Secc. Ejemplo", "Juzgado de Paz de la 9ª Sección de Ejemplo"),
    ("Jdo.Paz 9a.Sec.Ejemplo", "Juzgado de Paz de la 9ª Sección de Ejemplo"),
    ("Jdo.Paz Dptal. Ejemplo", "Juzgado de Paz Departamental de Ejemplo"),
    ("Jdo.Paz Dptal. Cap. 99 T", "Juzgado de Paz Departamental de la Capital de 99º Turno"),
    ("Trib.Apel. Familia 9 T", "Tribunal de Apelaciones de Familia de 9º Turno"),
    ("Trib.Apel. Civil 9 T", "Tribunal de Apelaciones en lo Civil de 9º Turno"),
    ("Jdo.Ldo. Contencioso Adm. 9 T", "Juzgado Letrado de lo Contencioso Administrativo de 9º Turno"),
    ("Jdo.Ldo. Ejec. y Vig. Ejemplo", "Juzgado Letrado de Ejecución y Vigilancia de Ejemplo"),
    ("Jdo.Ldo. Ejemplo 9 T - (Penal, Adolescentes y Aduana)",
     "Juzgado Letrado de Ejemplo de 9º Turno (Penal, Adolescentes y Aduana)"),
    ("Jdo.Ldo. Ejemplo 9 T Esp en VBG, VD y Sexual",
     "Juzgado Letrado de Ejemplo de 9º Turno Especializado en Violencia de Género, Doméstica y Sexual"),
    ("Juzgado Conciliación 9 Tº", "Juzgado de Conciliación de 9º Turno"),
])
def test_el_nombre_de_la_sede_se_escribe_entero(abreviado, entero):
    assert juzgados.nombre_legible(abreviado) == entero


@pytest.mark.parametrize("nombre", [
    "Juzgado Letrado de Ejemplo", "Sede rara 3", "Jdo.Ldo. 7 T", "", None])
def test_lo_que_no_tiene_forma_conocida_queda_tal_cual(nombre):
    """Preferimos la abreviatura del PJ a un nombre inventado."""
    assert juzgados.nombre_legible(nombre) == (" ".join(nombre.split()) if nombre else nombre)


def test_el_mensaje_del_juzgado_marca_titulo_nombre_y_descripcion(monkeypatch):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: dict(FILA))
    j = juzgados.ficha(None, politicas.HORARIO_VERIFICADO_EL, sede="Jdo.Ldo. Inventado 91ºT")
    texto = juzgados.texto_bot("a<b", j, textos)
    assert texto.startswith("<u><b>a&lt;b</b></u>")
    assert "<b>Juzgado Letrado de Inventado de 91º Turno</b>" in texto
    assert f"<i>{juzgados.descripcion('Juzgado Letrado de Familia')}</i>" in texto


# LO QUE NO SE ENLAZA (14/09/2026). Una forma por cada una de las 58 que
# quedaron sin enlace en las 384 sedes cargadas, con los dígitos cambiados por
# N: así una regla futura que las agarre por accidente se pone roja acá. Con
# dígitos, varias tienen la figura de una IUE y el escaneo de R5 las frena.
NO_SE_ENLAZAN = [
    "NNNN Int. NNNN - NNNN", "NNNN Int. NNNN al NNNN", "NNNN NNNN / NNNN Int. NNNN",
    "NNNN NNNN- NNNN Int. NNNN", "(Nº Turno) NNNN", "NNNN NN NN", "N Piso) NNNNNNNN",
    "NNNNNNNN-NNNNNNNN", "Tel:NNNN Int. NNNN",
    "(Civil,Laboral,Familia)Tel: NNNN NNNN/NNNN NNNN/NNNN NNNN", "NNNN-Int. NNNN",
    "NNNN NNNN/NNNN NNNN", "NNNN NNNN/NNNN", "NNNN Int. NNNN-NNNN",
    "NNNN-NNNN - NNNN Int. NNNN - NNNN - NNNN y NNNN",
    "NNNN Int. NNNN (Nº Turno) - NNNN (Fam.Esp) - NNNN (Of.Act)",
    "NNNN NNNN - NNNN Int. NNNN - NNNN", "NNNN NNNN/ NNNN-NNNN / NNNN-NNNN N° Turno",
    "NNNN Int. NNNN-NNNN-NNNN-NNNN-NNNN-NNNN",
    "NNNN NNNN - NNNN Int. NNNN (Nº Turno) NNNN (Nº Turno) NNNN (Nº Turno)",
    "NNNN Int. NNNN-Ejec-Penal NNNN / NNNN-Sum-Penal NNNN",
    "NNNN NNNN - NNNN Int. NNNN-Ejec.NNNN / NNNN-Presum", "NNNN interno NNNN",
    "N° NNNN Int. NNNN", "Nº) NNNN Int. NNNN - Nº) NNNN Int. NNNN",
    "NNNNNNNN / ° Piso NNNN NNNN", "NNNN Int. NNNN-NNNN-NNNN", "NNNN NNNN // NNNN Int. NNNN",
    "NNNN NNNN NNNN Int. NNNN", "NNNNNNNN - NNNN Int. NNNN-NNNN-NNNN",
    "NNNNNNNN- Nº Turno NNNN Int. NNNN", "NNNN int. NNNN Nº Turno y int. NNNN NNº Turno",
    "N° Turno int. NNNN N° Turno int. NNNN", "NNNN Int. NNNN - NNNN y NNNN",
    "NNNN NNNN - NNNN Int. NNNN - NNNN NNNN Clínica Forense", "NNNN Int.NNNN / Int. NNNN",
    "NNNN Int. NNNN (Baranda) - NNNN (Notificaciones) - NNNN (Violencia Doméstica)",
    "Nº y Nº Turno (Aduana,Adol.,Penal,Penal NNNN)", "Nº y Nº Turno",
    "NNNN NNNN-NNNN Int. NNNN", "NNNNNNNN- NNNN Int. NNNN",
    "NN NNNNNN-NNNNNN / NNNN Int. NNNN(Penal)- Int. NNNN (Fam)",
    "NNNN NNNN - NNNN Int. NNNN (Nº Turno) NNNN (Nº Turno)",
    "NNNN Int. NNNN - NNNN / NNNNNNNN", "NNNN - NNNN", "NNNN NNNN/NNNN NNNN/NNNN NNNN",
    "NNNN Int. NNNN (Nº y Nº Turno)", "NNNN NNNN - NNNN Int. (Penal)NNNN (Civil)NNNN",
    "NNNN Int. NNNN- NNNN - NNNN", "NNNN Int. NNNN (Civil) - NNNN Int. NNNN (Penal)",
    "NNNN NNNN/ NNNN Int. NNNN", "NNNN Int. NNNN (Nº Turno)",
    "NNNN Int.NNNN ( Nº Turno) Nº Turno", "NNNN Int.(Nº Turno) NNNN", "NNNN NNNN/ NNNN NNNN",
    "Nº Turno NNNN Int. NNNN - Nº Turno NNNN Int. NNNN - N° NNNN Int. NNNN",
    "NNNN NNNN (Nº Turno) NNNN NNNN", "(Nº Turno) Int. NNNN",
]


def test_si_el_texto_ya_dice_tel_no_se_repite_en_el_bot():
    juzgado = {"nombre": "Jdo.Ldo. Ejemplo 2ºT", "tiene_datos": True, "descripcion": None,
               "direccion": None, "mail": None, "horario": None,
               "telefonos": juzgados.telefonos("Tel:1907 Int. 9972 - 9973")}
    texto = str(juzgados.texto_bot("divorcio", juzgado, textos))
    assert "Tel:1907 Int. 9972 - 9973" in texto
    assert "Tel: Tel:" not in texto


def test_son_las_58_formas_medidas():
    assert len(NO_SE_ENLAZAN) == len(set(NO_SE_ENLAZAN)) == 58


@pytest.mark.parametrize("forma", NO_SE_ENLAZAN)
def test_lo_que_no_tiene_forma_de_telefono_va_tal_cual_y_sin_enlace(forma):
    texto = forma.replace("N", "9")
    t = juzgados.telefonos(texto)
    assert all(x["tel"] is None for x in t), (forma, t)


# --- UNA SOLA FICHA, con la precedencia escrita campo por campo (18/09/2026) --

from ventanilla import Ubicacion  # noqa: E402

FILA_TABLA = {"nombre": "Jdo.Paz Dptal. Ejemplo", "direccion": "Calle Inventada 123",
        "localidad": "Ejemplo", "telefono": "1907 Int. 9999 | 2999 9999",
        "mail": "ejemplo@poderjudicial.gub.uy", "tipo_juzgado": None}
UBIC_VENTANILLA = Ubicacion(estado="OK", sede="Juzgado de Paz Departamental de Ejemplo",
                 direccion="Calle Inventada 123", ciudad="Ejemplo", telefono="1907 Interno 9999")
HOY_FICHA = date(2026, 9, 18)


def _con_tabla(monkeypatch, fila):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, nombre: fila)


def test_el_juzgado_es_el_de_la_ventanilla_cuando_la_hay(monkeypatch):
    """Qué juzgado: la Ventanilla da la sede ACTUAL; la del web service es la
    del último movimiento, que falla el día de una remisión (B90)."""
    _con_tabla(monkeypatch, FILA_TABLA)
    f = juzgados.ficha(None, HOY_FICHA, sede="Jdo.Ldo. Otro 1 T", ventanilla=UBIC_VENTANILLA)
    assert f["nombre"] == UBIC_VENTANILLA.sede and f["fuentes"]["nombre"] == "ventanilla"


def test_la_direccion_sale_de_la_tabla_y_sin_fila_de_la_ventanilla(monkeypatch):
    _con_tabla(monkeypatch, FILA_TABLA)
    con = juzgados.ficha(None, HOY_FICHA, ventanilla=UBIC_VENTANILLA)
    assert con["fuentes"]["direccion"] == "tabla" and "Ejemplo" in con["direccion"]
    _con_tabla(monkeypatch, None)
    sin = juzgados.ficha(None, HOY_FICHA, ventanilla=UBIC_VENTANILLA)
    assert sin["fuentes"]["direccion"] == "ventanilla"
    assert sin["direccion"] == "Calle Inventada 123, Ejemplo"


def test_el_telefono_sale_de_la_ventanilla_primero_como_dice_R8(monkeypatch):
    """R8, extensión: «primero la Ventanilla; si la sede no aparece ahí, la
    tabla». Aunque la tabla traiga una línea de más."""
    _con_tabla(monkeypatch, FILA_TABLA)
    assert juzgados.ficha(None, HOY_FICHA, ventanilla=UBIC_VENTANILLA)["fuentes"]["telefonos"] == "ventanilla"
    assert juzgados.ficha(None, HOY_FICHA, sede="Jdo.Paz Dptal. Ejemplo")["fuentes"]["telefonos"] == "tabla"


def test_el_correo_sale_solo_de_la_tabla(monkeypatch):
    _con_tabla(monkeypatch, FILA_TABLA)
    assert juzgados.ficha(None, HOY_FICHA, ventanilla=UBIC_VENTANILLA)["mail"] == FILA_TABLA["mail"]
    _con_tabla(monkeypatch, None)
    assert juzgados.ficha(None, HOY_FICHA, ventanilla=UBIC_VENTANILLA)["mail"] is None


def test_sin_ventanilla_la_ficha_de_un_expediente_es_la_de_siempre(monkeypatch):
    """Expedientes no cambia: sin fila, «no tenemos sus datos»."""
    _con_tabla(monkeypatch, None)
    f = juzgados.ficha(None, HOY_FICHA, sede="Jdo.Paz Dptal. Ejemplo")
    assert f["tiene_datos"] is False and f["direccion"] is None and f["horario"] is None
    assert juzgados.ficha(None, HOY_FICHA, sede="Jdo.Paz Dptal. Ejemplo") == f


@solo_en_el_taller
def test_no_hay_una_segunda_forma_de_armar_la_ficha():
    """Dos fuentes del mismo hecho con dos caminos serían dos listas sin que
    ninguna mande (14.4). La ficha se arma en `juzgados.ficha` y en ningún otro
    lado: ninguna plantilla lee los campos de la Ventanilla por su cuenta, y la
    forma del diccionario se escribe una sola vez."""
    import pathlib, subprocess
    plantillas = [p for p in pathlib.Path("web/plantillas").glob("*.html")
                  if re.search(r"\.sede\.(direccion|telefono|ciudad)", p.read_text())]
    assert plantillas == [], plantillas
    r = subprocess.run(["git", "grep", "-l", '"tiene_datos":', "--", "*.py", ":!tests"],
                       capture_output=True, text=True)
    assert r.stdout.split() == ["juzgados.py"], r.stdout


# --------------------------------------------------------------------------
# La sede que la guía da por suprimida (B174)

def test_la_marca_de_suprimida_va_antes_de_los_datos():
    """Se lee antes de decidir ir, que es para lo que existe."""
    juzgado = {"nombre": "Jdo.Paz 5 Secc. Salto", "tiene_datos": True,
               "descripcion": "", "direccion": "Vivienda MEVIR 2503",
               "telefonos": [], "mail": None, "horario": None,
               "suprimida": True, "vecinas": []}
    texto = juzgados.texto_bot("mi juicio", juzgado, textos)
    assert textos.JUZGADO_SUPRIMIDA in texto
    assert texto.index(textos.JUZGADO_SUPRIMIDA) < texto.index("Vivienda MEVIR")


def test_una_sede_que_no_figura_suprimida_no_dice_nada_de_eso():
    juzgado = {"nombre": "Jdo.Ldo. Rocha 2ºT", "tiene_datos": True,
               "descripcion": "", "direccion": "Una calle 100", "telefonos": [],
               "mail": None, "horario": None, "suprimida": False, "vecinas": []}
    assert "suprimida" not in juzgados.texto_bot("x", juzgado, textos)


def test_la_linea_de_las_vecinas_distingue_una_de_varias():
    """16 de las 19 tienen una sola vecina y 3 tienen dos: «figuran también X»
    con una sola se lee escrito por una máquina."""
    una = juzgados.linea_vecinas(["Juzgado de Paz de la 11ª Sección de Soriano"], textos)
    dos = juzgados.linea_vecinas(["Juzgado de Paz de la 4ª Sección de Salto",
                                  "Juzgado de Paz de la 7ª Sección de Salto"], textos)
    assert una == ("En la misma dirección figura también el Juzgado de Paz de "
                   "la 11ª Sección de Soriano.")
    assert dos == ("En la misma dirección figuran también el Juzgado de Paz de "
                   "la 4ª Sección de Salto y el Juzgado de Paz de la 7ª Sección "
                   "de Salto.")


def test_sin_vecinas_no_hay_linea():
    """Sin otra sede en el domicilio no se dice nada: la línea es un dato, y
    sin dato no hay frase."""
    assert juzgados.linea_vecinas([], textos) is None


def test_la_linea_no_dice_que_ninguna_la_absorbio():
    """Lo verificado el 19/09/2026: ni la guía ni el listado de autoridades
    dicen quién atiende los expedientes de una sede suprimida, ni desde cuándo
    lo está. El texto no puede afirmar ninguna de las dos cosas."""
    linea = juzgados.linea_vecinas(["Juzgado de Paz de la 11ª Sección de Soriano"], textos)
    junto = linea + textos.JUZGADO_SUPRIMIDA
    for palabra in ("absor", "asumi", "reemplaz", "desde el", "pasó a"):
        assert palabra not in junto.lower(), palabra


# --------------------------------------------------------------------------
# Los juzgados que se atienden en la OFGECEN (B230, 10/10/2026)

OFICINA = "Oficina de Gestión Centralizada (OFGECEN)"
PAZ = "Juzgado de Paz Departamental de la Capital"
CONCILIACION = "Juzgado de Conciliación"


def _ficha_de(monkeypatch, nombre, tipo, hoy=HOY, telefono="1907 Int. 9900"):
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, n: {
        "nombre": nombre, "direccion": "Calle Inventada 500", "localidad": "Ejemplo",
        "telefono": telefono, "mail": "jinventado3@poderjudicial.gub.uy",
        "tipo_juzgado": tipo})
    return juzgados.ficha(None, hoy, sede=nombre)


@pytest.mark.parametrize("nombre,tipo", [
    ("Jdo.Paz Dptal. Cap. 3 T", PAZ),
    ("Juzgado Paz Dptal.Cap. 38o To", PAZ),          # como lo escribe el web service
    ("Jdo.Paz Dptal. Cap. 2 T", PAZ),
    ("Juzgado Conciliación 1 Tº", CONCILIACION),
    ("Juzgado Conciliación 4 Tº", CONCILIACION),
])
def test_los_juzgados_de_la_ofgecen_dicen_donde_se_atienden_y_con_su_horario(
        monkeypatch, nombre, tipo):
    """B230 (decisión del responsable): «Los trámites de este juzgado se atienden
    en: {OFGECEN, dirección, teléfono}», con el horario de la OFICINA y no el
    general de 13 a 18. Los textos van escritos acá, no leídos del código."""
    j = _ficha_de(monkeypatch, nombre, tipo)
    assert j["atendido_en"] == OFICINA
    assert j["horario"] == "L a V, 9 a 18"
    assert j["horario_por_telefono"] is False
    texto = juzgados.texto_bot("mi juicio", j, textos)
    frase = "Los trámites de este juzgado se atienden en:"
    assert texto.index(frase) < texto.index(OFICINA) < texto.index("Calle Inventada 500")
    assert "Tel: 1907 Interno 9900" in texto
    # B230 (11/10/2026): el horario lleva el rótulo de a quién pertenece.
    assert "Horario de la oficina: L a V, 9 a 18" in texto
    assert "13 a 18" not in texto, "el general no se mezcla con el de la oficina"
    assert "Consultá el horario" not in texto


@pytest.mark.parametrize("nombre", ["Jdo.Paz Dptal. Cap. 22 T", "Jdo.Paz Dptal. Cap. 23 T"])
def test_el_22_y_el_23_se_atienden_ahi_pero_mandan_a_consultar_el_horario(
        monkeypatch, nombre):
    """La ficha de la OFGECEN no los lista en ninguno de sus dos horarios, y SÍ
    les da correo. Se dice dónde se atienden y del horario, que la fuente no les
    da, se manda al teléfono —que está en la misma tarjeta— en vez de afirmar
    una hora."""
    j = _ficha_de(monkeypatch, nombre, PAZ)
    assert j["atendido_en"] == OFICINA
    assert j["horario"] is None and j["horario_por_telefono"] is True
    texto = juzgados.texto_bot("mi juicio", j, textos)
    assert OFICINA in texto and "Tel: 1907 Interno 9900" in texto
    assert "Consultá el horario por teléfono" in texto
    assert "9 a 18" not in texto and "L a V" not in texto
    assert "Horario de la oficina" not in texto, "sin hora no hay a quién atribuírsela"


def test_sin_telefono_no_se_manda_a_consultar_por_telefono(monkeypatch):
    """«Consultá por teléfono» sin un teléfono a la vista manda a ninguna parte."""
    j = _ficha_de(monkeypatch, "Jdo.Paz Dptal. Cap. 22 T", PAZ, telefono=None)
    assert j["telefonos"] == []
    assert "Consultá el horario" not in juzgados.texto_bot("mi juicio", j, textos)


def test_un_juzgado_de_paz_de_otro_lugar_tiene_su_oficina_y_su_horario_de_siempre(
        monkeypatch):
    """La capital y Montevideo son los únicos que pasan por la OFGECEN: «Cap.»
    es Montevideo (B230) y el resto de los de paz departamental no."""
    j = _ficha_de(monkeypatch, "Jdo.Paz Dptal. Canelones 1 T",
                  sedes_pj.tipo_juzgado("Jdo.Paz Dptal. Canelones 1 T"))
    assert j["atendido_en"] is None and j["horario_por_telefono"] is False
    assert j["horario"] == politicas.HORARIO_ATENCION_PUBLICO
    texto = juzgados.texto_bot("x", j, textos)
    assert "Los trámites de este juzgado" not in texto
    # El rótulo es solo de la oficina: el horario de siempre va tal cual.
    assert "L a V, 13 a 18" in texto and "Horario de la oficina" not in texto


def test_vencido_el_horario_la_oficina_tampoco_lo_muestra(monkeypatch):
    """Vence con el general: el cambio al horario de verano los mueve juntos. Los
    que la ficha no lista siguen mandando al teléfono, porque ahí no hay hora
    que se haya vencido."""
    despues = politicas.HORARIO_VIGENTE_HASTA + timedelta(days=1)
    listado = _ficha_de(monkeypatch, "Jdo.Paz Dptal. Cap. 3 T", PAZ, hoy=despues)
    assert listado["horario"] is None and listado["horario_por_telefono"] is False
    assert listado["atendido_en"] == OFICINA
    sin = _ficha_de(monkeypatch, "Jdo.Paz Dptal. Cap. 23 T", PAZ, hoy=despues)
    assert sin["horario"] is None and sin["horario_por_telefono"] is True


def test_los_turnos_que_la_ficha_lista_son_los_de_la_ficha():
    """Leídos de la ficha de la OFGECEN el 10/10/2026 y escritos acá a mano:
    matutino 9 a 14 y vespertino 13 a 18. El 22 y el 23 NO están, que es lo que
    los manda a consultar."""
    matutino = {2, 4, 6, 8, 9, 12, 17, 21, 25, 33, 36}
    vespertino = {3, 7, 11, 14, 18, 20, 24, 27, 31, 38}
    assert set(politicas.OFGECEN_TURNOS_PAZ) == matutino | vespertino
    assert {22, 23}.isdisjoint(politicas.OFGECEN_TURNOS_PAZ)
    assert set(politicas.OFGECEN_TURNOS_CONCILIACION) == {1, 2, 3, 4}


def test_los_tipos_de_la_ofgecen_son_dos_de_los_tipos_del_extractor():
    """Un título que no esté en `TIPOS_JUZGADO` no se va a encontrar nunca."""
    assert juzgados.TIPO_PAZ_DE_LA_CAPITAL in sedes_pj.TIPOS_JUZGADO
    assert juzgados.TIPO_CONCILIACION in sedes_pj.TIPOS_JUZGADO
