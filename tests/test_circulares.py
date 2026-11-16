"""La alerta de circulares nuevas (B49).

LO QUE NO CUBRE: que el listado del Poder Judicial siga teniendo esta forma.
Eso solo lo dice pedirlo, y acá se trabaja sobre texto fijo. Lo que sí cubre
es que si la forma cambia, el patrón deje de reconocer y el total quede en
cero, que es la señal que el resumen imprime al lado.
"""

import datetime

import circulares
import politicas

# Texto real del listado, del 17/09/2026, recortado. Los títulos son públicos
# e institucionales; los que nombran personas entran a propósito, porque lo
# que se verifica es justamente que NO se impriman.
LISTADO = """\
Circulares
Mostrando 1 - 20 de 4226
2026	102/2026 - Acordada 8278 - Modificación de las Acordadas referente a registro de profesionales
2026	101/2026 - Modificación del Reglamento de viáticos
2026	100/2026 - Actuación en comisiones receptoras de votos en uso de licencia médica
2026	099/2026 - Ascensos de funcionarios a cargos vacantes
2026	098/2026 - Horario de oficinas del Poder Judicial
2026	097/2026 - Declaración de inhábil el día 3 de octubre en la sede de Ejemplo
2026	096/2026 - Feria judicial mayor: designación de magistrados
2026	095/2026 - Curso de formación integral
"""


def test_el_numero_y_el_ano_salen_del_listado():
    filas = circulares.parsear(LISTADO)
    assert [f[1] for f in filas] == [102, 101, 100, 99, 98, 97, 96, 95]
    assert {f[2] for f in filas} == {2026}


def test_la_clave_ordena_entre_anios():
    """La numeración se reinicia cada año, así que 001/2027 es posterior a
    190/2026 y un número suelto no alcanza para comparar."""
    assert circulares.clave(1, 2027) > circulares.clave(190, 2026)


def test_solo_se_reconocen_los_temas_declarados():
    assert circulares.tema("Horario de oficinas del Poder Judicial") == "horario"
    assert circulares.tema("Declaración de inhábil el día 3") == "inhabilidad"
    assert circulares.tema("Feria judicial mayor") == "feria"
    assert circulares.tema("Ascensos de funcionarios a cargos vacantes") is None
    assert circulares.tema("Modificación del Reglamento de viáticos") is None


def test_lo_que_no_es_de_un_tema_nuestro_se_cuenta_y_no_se_imprime():
    """LA LISTA ES DE LO QUE PASA (14.6). Los títulos nombran personas
    —ascensos, ceses, designaciones— así que del resto va el número y nada
    más. Un filtro al revés dejaría pasar el primero que nadie previó."""
    nuestras, total = circulares.nuevas(LISTADO, desde=circulares.clave(95, 2026))
    assert total == 7, "las siete posteriores a la 095"
    titulos = [t for _, _, _, t, _ in nuestras]
    assert [n for _, n, _, _, _ in nuestras] == [98, 97, 96]
    assert all(circulares.tema(t) for t in titulos)
    assert not any("Ascensos" in t or "viáticos" in t for t in titulos)


def test_la_primera_corrida_no_reporta_nada():
    """El bug de la primera corrida (14.2) en otra pantalla: sin marca previa,
    reportar las veinte de la página sería anunciar como nuevas circulares de
    hace meses. Lo que devuelve es la marca para la próxima."""
    nuestras, total = circulares.nuevas(LISTADO, desde=0)
    assert nuestras == [] and total == 0
    assert circulares.marca(LISTADO) == circulares.clave(102, 2026)


def test_la_marca_nunca_baja():
    """Si el listado viniera cortado o vacío, quedarse con lo que había evita
    reportar de vuelta lo ya reportado."""
    previa = circulares.clave(200, 2026)
    assert circulares.marca(LISTADO, previa) == previa
    assert circulares.marca("", previa) == previa


def test_se_mira_un_dia_por_semana():
    lunes = datetime.date(2026, 9, 14)
    assert lunes.weekday() == politicas.DIA_CIRCULARES
    assert circulares.toca_mirar(lunes)
    assert not circulares.toca_mirar(lunes + datetime.timedelta(days=1))


def test_si_el_poder_judicial_no_contesta_no_lanza():
    """Cuelga del resumen, y el resumen sale todos los días aunque el Poder
    Judicial no conteste (sección 10)."""
    class Rota:
        def get(self, *a, **k):
            raise OSError("sin red")

    class Error:
        def get(self, *a, **k):
            return type("R", (), {"status_code": 500, "text": "nada"})()

    assert circulares.leer(Rota(), {}) is None
    assert circulares.leer(Error(), {}) is None


def test_el_pedido_lleva_nuestro_user_agent():
    pedidos = []

    class Falsa:
        def get(self, url, headers=None, timeout=None):
            pedidos.append((url, headers, timeout))
            return type("R", (), {"status_code": 200, "text": LISTADO})()

    assert circulares.leer(Falsa(), {"User-Agent": "ExpeUY/0.1"}) == LISTADO
    url, headers, timeout = pedidos[0]
    assert url == circulares.URL
    assert headers["User-Agent"].startswith("ExpeUY")
    assert timeout == politicas.SEGUNDOS_ESPERA_CIRCULARES
