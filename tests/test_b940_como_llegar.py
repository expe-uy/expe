"""B940 (auditoría de los correos con una usuaria externa, bandeja 26/11/2026 15:10; el responsable, 26/11 22:01: «sí a 1, 3 y 4;
el 2 no se saca»): cuando el correo manda al juzgado, da cómo llegar. Los números son los de la galería.

- 4 (dejó de aparecer): debajo de «Para saber qué pasó, consultá en el juzgado.», la ficha del juzgado con el rótulo
  «El último juzgado que registramos:», y la Defensoría con el enlace a /ayuda-gratuita.
- 5 (reserva) y 17 (edicto de un expediente seguido): el enlace a /ayuda-gratuita debajo de la Defensoría.
- 1, 2 y 3 (movimiento): una sola línea final, con resolución o sin ella; nunca «es un trámite interno».
- 11 (bienvenida): «salvo para preguntarte, si pasan meses sin movimiento, si querés seguir».
- 22 (una hora antes): «Hoy, en una hora», «Es hoy, …» y «Si no podés ir, llamá ya al juzgado.» debajo de la ficha.
- Telegram no cambia, salvo la bienvenida (la misma frase en los dos canales).

Datos inventados (R5). Lo esperado va letra por letra, no armado con la constante (14.3).
"""
from datetime import date

import textos
from bot import repositorio as bot_repo
from sender import envio as sender_envio
from sender import repositorio as sender_repo
from tests.test_b747_juzgado_en_los_avisos import (BASE_URL, FICHA_CORREO, NUMERO, _con_sede_en_el_expediente,  # noqa: F401
                                                   con_sede, sin_sede)
from tests.test_b939_correos_de_edictos import _cuerpo as _cuerpo_edicto
from tests.test_envio import correr, mov
from tests.test_integracion import IUE, base  # noqa: F401

ENLACE = "Dónde atienden y cómo contactarlos: https://expe.com.uy/ayuda-gratuita"
DEFENSORIA = ("Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin costo.\n"
              + ENLACE)
QUE_HACER = "Si no sabés si tenés que hacer algo, preguntá en el juzgado o a la Defensoría."


def _armar(base, motivo, canal):  # noqa: F811
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    tipo = "telegram" if canal == "telegram" else "email"
    destino = base.execute("insert into destinos (usuario_id, tipo, valor, verificado_at) values (%s, %s, %s, now()) returning id",
                           (uid, tipo, "12345" if tipo == "telegram" else "ana@ejemplo.invalid")).fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    base.execute("update suscripciones set alias = 'mi juicio' where id = %s", (sus["id"],))
    _con_sede_en_el_expediente(base, sus["id"])
    envio = base.execute("insert into envios (suscripcion_id, destino_id, fecha_lote, motivo) values (%s, %s, %s, %s) returning id",
                         (sus["id"], destino, date(2099, 11, 2), motivo)).fetchone()[0]
    return str(sender_envio.armar(base, sender_repo.datos(base, envio), BASE_URL, canal=canal).cuerpo)


# ---------------------------------------------------------------- 4: dejó de aparecer

def test_el_4_trae_la_ultima_sede_con_su_rotulo_y_la_defensoria_con_el_enlace(base, con_sede):  # noqa: F811
    cuerpo = _armar(base, textos.DESAPARICION, "email")
    assert cuerpo.startswith(
        "El expediente «mi juicio» dejó de aparecer en la consulta pública del Poder Judicial el 02/11/2099.\n\n"
        # Con la ficha, el número solo: el juzgado ya está en la ficha.
        f"{NUMERO}\n\n"
        "Puede haber pasado a otro sistema que todavía no podemos consultar, haber pasado a ser reservado, o ser una "
        "falla técnica. Que no aparezca no quiere decir que el juicio haya terminado. No lo damos de baja: si vuelve a "
        "aparecer, seguimos avisándote.\n\n"
        "Para saber qué pasó, consultá en el juzgado.\n\n"
        f"El último juzgado que registramos:\n{FICHA_CORREO}\n\n"
        f"{DEFENSORIA}\n\n"
        "Mientras no lo podamos ver, no podemos avisarte de una audiencia ni de una resolución.\n\nVer lo último que registramos:\n")
    assert "Juzgado: " not in cuerpo


def test_el_4_sin_datos_de_la_sede_no_lleva_rotulo_y_si_el_juzgado_en_su_renglon(base, sin_sede):  # noqa: F811
    cuerpo = _armar(base, textos.DESAPARICION, "email")
    assert f"{NUMERO}\nJuzgado: Juzgado Letrado de Ejemplo de 2º Turno\n\n" in cuerpo
    assert "El último juzgado que registramos" not in cuerpo
    assert f"Para saber qué pasó, consultá en el juzgado.\n\n{DEFENSORIA}\n\nMientras no lo podamos ver" in cuerpo


def test_el_4_por_telegram_no_cambia(base, con_sede):  # noqa: F811
    texto = _armar(base, textos.DESAPARICION, "telegram")
    assert "ayuda-gratuita" not in texto and "El último juzgado que registramos" not in texto
    assert "Calle Inventada" not in texto
    # Sin ficha, el renglón del juzgado sigue: es lo único que dice dónde preguntar.
    assert "Juzgado: Juzgado Letrado de Ejemplo de 2º Turno" in texto


# ---------------------------------------------------------------- 5: reserva (el 2 de la pregunta NO: la frase queda)

def test_el_5_lleva_el_enlace_debajo_de_la_defensoria_y_conserva_la_frase_de_familia(base, con_sede):  # noqa: F811
    cuerpo = _armar(base, textos.RESERVA, "email")
    assert ("Si no tenés abogado, la Defensoría Pública y los consultorios jurídicos gratuitos atienden sin costo.\n"
            f"{ENLACE}\n\n{FICHA_CORREO}") in cuerpo
    assert "Pasa seguido en los casos de familia, niñez o violencia doméstica." in cuerpo


def test_el_5_por_telegram_no_lleva_el_enlace(base, con_sede):  # noqa: F811
    texto = _armar(base, textos.RESERVA, "telegram")
    assert "ayuda-gratuita" not in texto
    assert "Pasa seguido en los casos de familia, niñez o violencia doméstica." in texto


# ---------------------------------------------------------------- 17: edicto de un expediente seguido

def test_el_17_lleva_la_defensoria_y_el_enlace_despues_de_la_ficha(monkeypatch):
    cuerpo, _ = _cuerpo_edicto(monkeypatch, suscripcion_id=5, motivo="nuevo", publicaciones=[1])
    assert f"Calle Inventada 123, Villa Inventada\nTel: 1907\n\n{DEFENSORIA}\n\n{textos.EDICTOS_CORREO_ENLACE}" in cuerpo


def test_el_17_sin_ficha_tambien_lleva_el_enlace(monkeypatch):
    cuerpo, _ = _cuerpo_edicto(monkeypatch, ficha=("", None), suscripcion_id=5, motivo="nuevo", publicaciones=[1])
    assert cuerpo.count(ENLACE) == 1


def test_los_de_un_nombre_y_los_que_no_traen_edicto_no_llevan_el_enlace(monkeypatch):
    for kw in (dict(seguimiento_id=9, motivo="nuevo", publicaciones=[1]),          # 14
               dict(seguimiento_id=9, motivo="rastreo", publicaciones=[1133]),     # 15
               dict(seguimiento_id=9, motivo="rastreo", publicaciones=[]),         # 16
               dict(suscripcion_id=5, motivo="tope", publicaciones=[])):
        cuerpo, _ = _cuerpo_edicto(monkeypatch, **kw)
        assert "ayuda-gratuita" not in cuerpo, kw


# ---------------------------------------------------------------- 1, 2 y 3: la línea final del movimiento

def _movimiento(mp, movs, canal="email"):
    datos = {"motivo": textos.MOVIMIENTO, "nivel": "MAS"}  # en MÁS, para que salga el día sin resolución
    if canal == "telegram":
        datos.update(destino_tipo="telegram", destino_valor="123")
    _, tr, res = correr(mp, datos, movs)
    assert res == "enviado"
    return str(tr.enviados[0][1]) if canal == "telegram" else tr.enviados[0].get_content()


def test_con_y_sin_resolucion_el_enlace_cierra_el_aviso_sin_la_linea_de_que_hacer(monkeypatch):
    hoy = date(2026, 9, 3)
    for movs, cta in (([mov(hoy, "Decreto", "5/2026")], "Leer la resolución:"),
                      ([mov(hoy, "Mesa De Giro"), mov(hoy, "Oficina Actuaria")], "Ver el detalle:")):
        cuerpo = _movimiento(monkeypatch, movs)
        antes, despues = cuerpo.split(cta, 1)
        enlace, resto = despues.split("\n\n", 1)
        assert enlace.startswith("\nhttps://"), cta
        # B1055 (el responsable, 02/12/2026 12:47, «se borran los textos actuales y no se suma nada nuevo»): la línea ya no está.
        assert resto.startswith(textos.FIRMA_CORREO), cta
        assert QUE_HACER not in cuerpo and "trámite interno" not in cuerpo, cta


def test_el_movimiento_por_telegram_no_lleva_la_linea(monkeypatch):
    texto = _movimiento(monkeypatch, [mov(date(2026, 9, 3), "Decreto", "5/2026")], canal="telegram")
    assert QUE_HACER not in texto


# ---------------------------------------------------------------- 11: la bienvenida

def test_la_bienvenida_dice_que_escribimos_si_pasan_meses_sin_movimiento():
    frase = ("Si no hay novedades, no te escribimos, salvo para preguntarte, si pasan meses sin movimiento, si querés "
             "seguir.")
    for canal in ("email", "telegram"):
        _, cuerpo = textos.armar(textos.BIENVENIDA, None, canal, alias="mi juicio", expediente="", link="https://ej.uy/v/t")
        assert frase in " ".join(str(cuerpo).split()), canal


# ---------------------------------------------------------------- 22: una hora antes

# B1068 (el responsable, 02/12/2026): el aviso de audiencia se rehízo con la forma del responsable; «Si no podés ir, llamá ya al juzgado.» salió con las
# demás frases de antes. El aviso entero está en `test_b1068_aviso_audiencia`.
