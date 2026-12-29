"""Los topes que decidió el responsable y los textos que no prometen un día que no se puede cumplir."""
import re

import politicas
import tanda_edictos
import textos


def test_los_topes_de_capacidad_del_lanzamiento():
    # El responsable, 31/10/2026 08:53 («ok»), y el chat para el worker: 400 expedientes por corrida cubrían 800 distintos a una consulta por segundo.
    # Con tres corridas por día cada una revisa todos, así que el tope pasa a 800 para cubrir los mismos.
    assert politicas.MAX_EXPEDIENTES_POR_CORRIDA == 800
    assert politicas.MAX_CONSULTAS_PJ_HORA == 300
    assert politicas.MAX_MAILS_VERIFICACION_HORA == 150
    assert politicas.MAX_CONSULTAS_SIN_CUENTA_EXPEDIENTE_HORA == 200


def test_el_cupo_por_hora_no_marca_conexiones():
    assert politicas.ATAQUES_MARCA_POR_CUPO_HORA is False


def test_el_aviso_de_una_busqueda_en_espera_no_promete_manana():
    """La 41.ª búsqueda en cola con 20 por día no se hace mañana: se hace el tercer día. El texto dice «en los próximos días», que siempre es cierto."""
    plano = " ".join(textos.EDICTOS_AVISO_TOPE.split())
    assert "mañana" not in plano.lower() and "en los próximos días" in plano


def test_la_alerta_de_la_tanda_tampoco_promete_manana():
    fuente = open(tanda_edictos.__file__, encoding="utf-8").read()
    alerta = re.search(r"Las que queden se hacen [^\"]+", fuente).group(0)
    assert "mañana" not in alerta
