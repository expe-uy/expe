"""B523 (bandeja 26/10/2026 11:25, mejoras 2, 3 y 8): el diccionario de movimientos en las palabras de la
persona. Cada entrada cambiada, con su literal; las palabras del juzgado que se sacaron, sin volver."""
import pytest

import textos
from scripts.movimientos import MOVIMIENTOS, clasificar

LITERALES = {
    "decreto": ("detalle", "El juzgado escribió una resolución. Es el único movimiento que trae un texto, y lo podés leer."),
    "archivo": ("detalle", "Es una oficina por la que pasa el expediente, no el estado de tu juicio. Una causa se archiva cuando el juez lo ordena antes en un decreto, y después el expediente pasa por Archivo. Si pasó por acá sin ese decreto, no quiere decir que el juicio terminó. Para saberlo, fijate si hubo ese decreto o preguntá en el juzgado."),
    "otro juzgado (remite)": ("detalle", "El expediente pasó a otro juzgado. Los movimientos que sigan van a aparecer con el nombre del juzgado nuevo."),
    "casillero solicitudes etec": ("titulo", "Estuvo en el casillero de pedidos al equipo técnico"),
    "mesa de prueba": ("detalle", "Es la oficina que maneja las pruebas del juicio: testigos, informes de peritos, documentos. Suele indicar que algo se movió en esa etapa, pero el sistema no dice qué."),
    "mesa parte policial / of. aut. administrativa": ("detalle", "Es la oficina por donde entran los informes de la policía y los documentos de oficinas del Estado. Suele indicar que llegó un documento de ese tipo."),
    "mesa de giro": ("detalle", "Es por donde pasa el expediente cuando va de una oficina a otra dentro del juzgado."),
    "oficina actuaria": ("detalle", "Es la oficina administrativa del juzgado. Ahí se preparan los documentos, se comunican las resoluciones del juez y se guardan los expedientes."),
    "oficios": ("detalle", "Un oficio es una comunicación del juzgado a otra institución (la policía, un banco, un registro). El sistema no dice si se mandó o se recibió uno."),
    "casillero": ("detalle", "Es un lugar del juzgado donde se guarda el expediente."),
    "casillero letra": ("detalle", "Es un casillero del juzgado donde se guarda el expediente."),
}


@pytest.mark.parametrize("clave", sorted(LITERALES))
def test_la_entrada_dice_lo_que_el_informe_propone(clave):
    campo, literal = LITERALES[clave]
    assert MOVIMIENTOS[clave][campo] == literal


def test_el_despacho_del_juez_dice_resolucion_y_el_casillero_letra_cambio_de_titulo():
    assert "una resolución en los días siguientes" in MOVIMIENTOS["despacho del juez"]["detalle"]
    assert "decreto" not in MOVIMIENTOS["despacho del juez"]["detalle"]
    assert MOVIMIENTOS["casillero letra"]["titulo"] == "Estuvo en un casillero del juzgado"


@pytest.mark.parametrize("clave", ["casillero de edictos", "casillero esperando publicaciones"])
def test_los_dos_casilleros_de_edictos_empiezan_por_lo_que_es_un_edicto(clave):
    detalle = MOVIMIENTOS[clave]["detalle"]
    assert detalle.startswith(textos.EDICTO_QUE_ES)
    assert "aunque nadie" in detalle, "la frase de CGP 89 quedó confirmada por el responsable el 02/11/2026 (B635) y no se toca"


APROBADAS = {
    "notificaciones": "Es la oficina del juzgado que se encarga de las notificaciones. El sistema registra que el expediente pasó por ahí, pero no qué se notificó ni a quién.",
    "casillero termino": "Es el casillero donde quedan los expedientes a la espera de que venza un plazo. El sistema no indica a quién corresponde ese plazo: puede ser para vos, para la otra parte o para un organismo. Si tenés abogado, consultale.",
    "etec": "ETEC es el equipo técnico del Poder Judicial. Que el expediente esté ahí suele significar que se pidió o se está haciendo un informe, pero el sistema no dice cuál ni para qué.",
    "casillero cedulon para retirar": "Es el casillero donde quedan los cedulones para retirar. Un cedulón es el documento que se deja en un domicilio para comunicar algo que pasó en el expediente. El sistema no dice para quién es.",
    "alguacil": "El alguacil es el funcionario que actúa fuera del juzgado: hace un embargo o un desalojo que ordenó el juez, o va a un domicilio a intimar un pago a pedido de una de las partes. El sistema no dice cuál de esas cosas pasó en este expediente.",
    "en confianza": "Probablemente el expediente salió de la oficina en préstamo, para que lo estudie un abogado o una persona autorizada por él. Si es para estudiarlo, la ley le da hasta tres días hábiles para devolverlo."
}


@pytest.mark.parametrize("clave", sorted(APROBADAS))
def test_lo_aprobado_queda_sin_cambio(clave):
    """Las que el informe marca «Aprobado» (textos del responsable) no se tocan: se fijan tal cual estaban."""
    assert MOVIMIENTOS[clave]["detalle"] == APROBADAS[clave]


def test_ninguna_explicacion_vuelve_a_las_palabras_del_juzgado_que_se_sacaron():
    prohibidas = ("legajo", "actuario", "cedulones y oficios", "constancias", "partes policiales", "emite",
                  "remitió", "figurar", "causa se archivó", "en la sede")
    for clave in ("archivo", "otro juzgado (remite)", "mesa parte policial / of. aut. administrativa",
                  "mesa de giro", "oficina actuaria", "oficios", "casillero", "casillero letra"):
        d = MOVIMIENTOS[clave]["detalle"].lower()
        assert not [w for w in prohibidas if w in d], (clave, d)


def test_el_tipo_desconocido_dice_por_donde_paso_y_que_todavia_no_tenemos_la_explicacion():
    f = clasificar("Mesa Inventada Por Nadie")
    assert f["titulo"] == "Pasó por «Mesa Inventada Por Nadie»"
    assert f["detalle"] == textos.OFICINA_SIN_EXPLICACION
    assert f["conocido"] is False and f["nivel"] == "MEDIA"


def test_un_tipo_sin_nivel_pero_con_explicacion_no_dice_que_falta_la_explicacion():
    """14.5: la explicación existe y la usa la página; el aviso no puede afirmar que no la tenemos."""
    f = clasificar("Mesa Circula")
    assert f["titulo"] == "Pasó por «Mesa Circula»"
    assert f["detalle"] == "" and f["explicacion"]


def test_sin_tipo_el_titulo_no_queda_con_comillas_vacias():
    assert clasificar("")["titulo"] == "Novedad en el expediente"
    assert clasificar(None)["titulo"] == "Novedad en el expediente"


def test_el_hash_del_movimiento_no_depende_de_nuestro_texto():
    """10.x: el hash sale del texto del PJ. Si dependiera del título o del detalle, cambiar el diccionario
    reabriría todos los movimientos ya vistos (y avisaría de nuevo lo que ya se avisó)."""
    import inspect
    from worker import reglas
    fuente = inspect.getsource(reglas.hash_movimiento)
    assert "clasificar" not in fuente and "titulo" not in fuente and "detalle" not in fuente
