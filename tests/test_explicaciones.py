"""Los tipos que todavía no clasificamos: una sola tabla, y sin nivel avisan
en los tres (14/09/2026).

Explicar no es clasificar. Un tipo con explicación y sin nivel sigue avisando
en los tres niveles hasta que conteste el abogado (sección 5). La explicación
solo aparece en la página, al tocar la oficina.
"""

import re

import pytest

import dias
from scripts import movimientos
from scripts.movimientos import MOVIMIENTOS, SIN_NIVEL, clasificar
from worker import reglas

# LA LISTA SALE DE LA TABLA Y NO DE ACÁ (16/09/2026). Estaba escrita a mano con
# los 16 de la muestra y los 2 de edictos, y al clasificar tres el test los
# seguía exigiendo sin clasificar: una lista hecha a mano no tiene verificación,
# y esta vivía adentro del instrumento (14.5). Derivada, clasificar un tipo lo
# saca solo.
SIN_CLASIFICAR = tuple(k for k, f in MOVIMIENTOS.items() if f["nivel"] is SIN_NIVEL)

# LOS QUE SE CLASIFICARON CON FUENTE, con el nivel que les tocó. Esta sí es una
# lista a mano, y es la contracara: sin ella, borrar un nivel no pondría nada en
# rojo, porque la lista de arriba se adaptaría sola al cambio.
CLASIFICADOS_CON_FUENTE = {
    # Manual para Actuarios del SECAP: es una ubicación de guarda en la sede, y
    # no hay nada que la persona pueda hacer con eso. El único que bajó.
    "Casillero Letra": movimientos.NULA,
    # Ejecuta fuera del juzgado un embargo, un desalojo o una intimación. B634 (el responsable, 02/11/2026): bajó de ALTA a MEDIA.
    "Alguacil": movimientos.MEDIA,
    # Un cedulón sin entregar es una comunicación esperando. B634: bajó de ALTA a MEDIA.
    "Casillero Cedulón para Retirar": movimientos.MEDIA,
}
# Ni lectura tentativa: se le inventaría un significado. En Confianza estaba
# acá y salió el 14/09/2026, con el Manual para Actuarios y el CGP art. 107.
# Casillero Tributos Impagos salió el 28/11/2026 (B957), con la Tabla Única de Giros y el texto aprobado.
SIN_EXPLICACION = set()


def _sin_nivel():
    return {k: f for k, f in MOVIMIENTOS.items() if f["nivel"] is SIN_NIVEL}


def test_una_sola_tabla_y_cada_fila_dice_su_nivel():
    """No hay un segundo diccionario para los sin clasificar. Clasificar un
    tipo es completar su fila, no moverlo de una estructura a otra: dos
    estructuras para el mismo hecho divergen solas (sección 14.4)."""
    assert not [n for n in dir(movimientos) if n.startswith("EXPLICACIONES")]
    for clave, ficha in MOVIMIENTOS.items():
        assert "nivel" in ficha, clave
    for tipo in SIN_CLASIFICAR:
        ficha = MOVIMIENTOS[tipo]
        assert ficha["nivel"] is SIN_NIVEL, tipo
        assert "titulo" not in ficha, tipo


@pytest.mark.parametrize("tipo, nivel", sorted(CLASIFICADOS_CON_FUENTE.items()))
def test_los_clasificados_con_fuente_tienen_su_nivel_y_su_titulo(tipo, nivel):
    """Clasificar un tipo es completar su fila con nivel Y título (sección 5).
    Sin esto, la lista derivada de arriba se adaptaría a cualquier cambio y
    volver uno a SIN_NIVEL no pondría nada en rojo."""
    ficha = clasificar(tipo)
    assert ficha["nivel"] == nivel, tipo
    assert ficha["nivel_asignado"] == nivel, tipo
    assert ficha["conocido"] is True, tipo
    assert ficha["titulo"] != "Novedad en el expediente", tipo
    # Derivado desde B45, salvo el que la entrada declara sin presente.
    import scripts.movimientos as movimientos_mod
    assert (movimientos_mod.titulo_ahora(ficha)
            or ficha.get("sin_presente")), tipo
    # La asimetría: solo el que BAJA cambia a quién le llega.
    assert reglas.avisa(tipo, "MENOS") is (nivel == movimientos.ALTA), tipo


def test_sin_nivel_asignado_avisa_en_los_tres(monkeypatch):
    """La regla está escrita en `reglas.avisa`, no solo en el comportamiento."""
    assert SIN_NIVEL is None
    monkeypatch.setitem(MOVIMIENTOS, "oficina inventada", {
        "nivel": SIN_NIVEL, "detalle": "Una explicación inventada.",
        "procedencia": movimientos.DEDUCCION})
    for nivel in ("MAS", "CLAVE", "MENOS"):
        assert reglas.avisa("Oficina Inventada", nivel), nivel
    # La contracara: con nivel asignado, manda el nivel.
    monkeypatch.setitem(MOVIMIENTOS, "oficina inventada", {
        "nivel": movimientos.NULA, "titulo": "Pasó por una oficina inventada",
        "detalle": "Una explicación inventada.", "procedencia": movimientos.DEDUCCION})
    assert not reglas.avisa("Oficina Inventada", "MENOS")


@pytest.mark.parametrize("tipo", SIN_CLASIFICAR)
def test_explicar_no_es_clasificar(tipo):
    ficha = clasificar(tipo)
    assert ficha["conocido"] is False
    # B523 (mejora 2): el título dice por dónde pasó, no «Novedad».
    assert ficha["titulo"] == f"Pasó por «{tipo}»"
    for nivel in ("MAS", "CLAVE", "MENOS"):
        assert reglas.avisa(tipo, nivel), (tipo, nivel)


def test_cada_uno_tiene_explicacion_salvo_los_dos_sin_lectura():
    for tipo in SIN_CLASIFICAR:
        assert (dias.explicacion_oficina(tipo) is None) == (tipo in SIN_EXPLICACION), tipo
    # Como lo escribe el PJ, con otra caja o sin tildes.
    assert dias.explicacion_oficina("MESA DE RESENA")
    assert dias.explicacion_oficina("Casillero Inventado") is None


def test_la_deduccion_va_marcada_como_probable():
    """Regla 2 del diccionario: la inferencia va marcada como probable."""
    for clave, ficha in _sin_nivel().items():
        if ficha.get("detalle") and movimientos.DEDUCCION in ficha["procedencia"]:
            texto = ficha["detalle"].lower()
            assert "probablemente" in texto or "puede querer decir" in texto, clave


def test_la_marca_de_pais_decide_si_es_respaldo_uruguayo():
    """Cedulón está marcado "Ur." en el diccionario de la RAE. Alguacil no lo
    estaba, y el 14/09/2026 la RAE se reemplazó por una fuente uruguaya."""
    cedulon = MOVIMIENTOS["casillero cedulon para retirar"]["procedencia"]
    alguacil = MOVIMIENTOS["alguacil"]["procedencia"]
    assert movimientos.DPEJ_UR in cedulon
    assert movimientos.DPEJ_UR not in alguacil
    assert movimientos.DPEJ_GENERAL not in alguacil
    assert movimientos.MANUAL_ACTUARIOS in alguacil


def test_lo_que_tiene_fuente_uruguaya_la_nombra():
    """El Manual para Actuarios movió estos tipos de deducción a fuente."""
    for clave in ("mesa de giro", "oficina actuaria", "oficios", "casillero",
                  "casillero letra", "en confianza", "alguacil"):
        assert movimientos.MANUAL_ACTUARIOS in MOVIMIENTOS[clave]["procedencia"], clave
    for clave in ("mesa de giro", "oficina actuaria", "casillero", "casillero letra"):
        assert movimientos.DEDUCCION not in MOVIMIENTOS[clave]["procedencia"], clave
    # La deducción vieja era probablemente falsa, y no vuelve.
    assert "apellido" not in MOVIMIENTOS["casillero letra"]["detalle"]
    assert "ordenan ahí por letra" not in MOVIMIENTOS["casillero letra"]["detalle"]


def test_alguacil_dice_lo_que_hace_con_la_fuente_del_concurso():
    """Si el alguacil actúa, alguien va a ir a un domicilio (14/09/2026).

    LA POLICÍA SALIÓ DE LA LISTA el 01/10/2026 (decisión del responsable): la
    frase está en el material del concurso y es cierta, pero **alarma y no le
    da a la persona nada que hacer**. Lo que la reemplaza en el texto es la
    salvedad de que no sabemos cuál de las tres cosas pasó, que es lo que la
    regla de redacción del diccionario pide.
    """
    ficha = MOVIMIENTOS["alguacil"]
    assert movimientos.CONCURSO_ALGUACIL in ficha["procedencia"]
    for palabra in ("juez", "domicilio"):
        assert palabra in ficha["detalle"], palabra
    assert "policía" not in ficha["detalle"]


def test_el_cedulon_no_se_presenta_como_notificacion_personal_siempre():
    """El cedulón genérico de un desalojo "no es personal, sino una simple
    noticia" (concurso de Alguacil, p. 13)."""
    detalle = MOVIMIENTOS["casillero cedulon para retirar"]["detalle"]
    assert "con el que se notifica a alguien" not in detalle
    # El texto aprobado el 19/09/2026 (B139) no dice para quién es.
    assert "El sistema no dice para quién es" in detalle


def test_ningun_texto_dice_notificar_ni_trae_un_plazo_ni_una_oracion_larga():
    for clave, ficha in _sin_nivel().items():
        texto = ficha.get("detalle") or ""
        assert "notificar" not in texto.lower(), clave
        assert not re.search(r"\d+\s*d[ií]as", texto), clave
        for oracion in re.split(r"(?<=\.)\s+", texto):
            assert len(oracion.split()) <= 30, (clave, oracion)


# LAS FÓRMULAS QUE NO EXPLICAN NADA (20/09/2026, B93). La lista es de lo que se
# prohíbe y no de lo que pasa, que es la forma más débil (14.3), y acá se puede:
# medido sobre la tabla entera, las seis formas dan UNA sola coincidencia, así
# que no hay ruido que desactive la regla. "Trámite interno" ya se había sacado
# de todos los textos el 14/09/2026 por el mismo motivo.
FORMULAS_VACIAS = ("movimiento administrativo", "trámite interno", "tramite interno",
                   "trámite administrativo", "paso administrativo", "movimiento interno")


def test_ninguna_explicacion_de_senal_alta_es_una_formula_vacia():
    """Explicar que no sabemos no es explicar (sección 7), y en un tipo de señal
    alta cuesta el doble: `dias._armar_dia` le da línea propia CON detalle en el
    correo, así que una fórmula vacía ocupa dos renglones del aviso para decir
    menos que el título que tiene encima.

    EL CASO: `casillero solicitudes etec` decía "Movimiento administrativo
    asociado al equipo técnico", y cae el mismo día que `etec`, así que el aviso
    traía esa nada justo arriba de la explicación de verdad.

    LO QUE ESTE TEST NO CUBRE: que la explicación sea correcta, ni que diga algo
    que la anterior no dijera. Solo agarra las fórmulas de relleno ya vistas.
    """
    for clave, ficha in MOVIMIENTOS.items():
        # B634: la línea propia con detalle ya no sale del nivel sino de `destacar`; este test mira a los que la llevan.
        if ficha["nivel"] is not dias.ALTA and not ficha.get("destacar"):
            continue
        detalle = (ficha.get("detalle") or "").lower()
        for formula in FORMULAS_VACIAS:
            assert formula not in detalle, (
                f"{clave!r} explica con una fórmula vacía: {ficha['detalle']!r}")
