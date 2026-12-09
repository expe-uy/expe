"""B743 (el responsable, bandeja 23/11/2026 23:24): la página que abre «Ver lo último que registramos» del correo de desaparición
cumple lo que promete. Antes mostraba solo la cabecera: el enlace está atado al envío de la desaparición, que no trae
movimientos, y decía «Consultado hoy» como si la consulta hubiera traído el expediente.

Datos inventados enteros (R5)."""
from datetime import date, datetime

import marcado
import politicas
import textos
from bot import sesion
from tests.test_web import fila, mod_app, montar, mov  # noqa: F401  (fixtures)
from worker import reglas

AVISADO = datetime(2099, 11, 20, 9, 30, tzinfo=politicas.TZ)
GUARDADOS = [mov("Mesa De Giro", fecha=date(2099, 10, 1)), mov("Decreto", "11/2099", fecha=date(2099, 10, 5))]


def _pagina(montar, estado, **extra):
    f = fila(estado=estado, estado_avisado_at=AVISADO, ultimo_chequeo_at=datetime.now(politicas.TZ), **extra)
    cliente, _ = montar(f, movimientos=[], ultimos=GUARDADOS)
    return cliente.get("/v/tok").get_data(as_text=True)


def test_la_pagina_dice_que_dejo_de_aparecer_con_la_fecha_y_que_hacer(montar):
    html = _pagina(montar, reglas.ESTADO_NO_ESTA)
    assert textos.DESAPARECIDO_TITULO in html
    assert "Dejó de aparecer en la consulta pública del Poder Judicial el 20/11/2099." in html
    assert "consultá en el juzgado" in html and "No lo damos de baja" in html


def test_muestra_los_movimientos_guardados_aunque_el_envio_no_traiga_ninguno(montar):
    html = _pagina(montar, reglas.ESTADO_NO_ESTA)
    assert "01/10/2099" in html and "05/10/2099" in html, "lo último que registramos, con su fecha"


def test_no_dice_consultado_hoy(montar):
    html = _pagina(montar, reglas.ESTADO_NO_ESTA)
    # Por el comienzo de las dos constantes y no por una frase escrita acá: si el texto cambia, el test no queda
    # pasando sin mirar nada (B909 cambió «Consultado hoy» por «La última revisión…»).
    assert textos.FICHA_CONSULTADO_HOY.split("{")[0] not in html and textos.FICHA_CONSULTADO.split("{")[0] not in html
    assert textos.CONSULTADO_AL_PIE.split("{")[0] not in html


def test_la_pagina_normal_no_cambia(montar):
    html = _pagina(montar, "DATOS DEL EXPEDIENTE", lote=None)
    assert textos.DESAPARECIDO_TITULO not in html
    assert textos.CONSULTADO_AL_PIE.split("{")[0] in html


def test_el_estado_se_normaliza_como_en_el_worker():
    assert reglas.dejo_de_aparecer("No se encuentra el expediente en el sistema")
    assert not reglas.dejo_de_aparecer(reglas.ESTADO_OK) and not reglas.dejo_de_aparecer(None)
    assert not reglas.dejo_de_aparecer(reglas.ESTADO_RESERVA)


def test_el_bot_en_ultimos_dice_que_dejo_de_aparecer_y_no_consultado_hoy():
    movs = [mov("Mesa De Giro", fecha=date(2099, 10, 1))]
    texto = marcado.sin_marcas(sesion.bloque_ultimos_donde_esta(movs, datetime.now(politicas.TZ), "", (True, AVISADO)))
    assert "Dejó de aparecer en la consulta pública del Poder Judicial el 20/11/2099." in texto
    assert "Consultado" not in texto and "Está en" not in texto


def test_el_bot_normal_no_cambia():
    movs = [mov("Mesa De Giro", fecha=date(2099, 10, 1))]
    texto = marcado.sin_marcas(sesion.bloque_ultimos_donde_esta(movs, datetime.now(politicas.TZ), ""))
    assert "Consultado hoy" in texto and "Dejó de aparecer" not in texto
