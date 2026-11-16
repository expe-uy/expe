"""B604 (quinta pasada de seguridad sobre las audiencias, 31/10/2026): H1 a H4. Datos inventados (R5)."""
from datetime import date, datetime, time

import pytest

import audiencia_decreto as ad
import audiencias_db as adb
import politicas
from bot import repositorio as bot_repo
from bot import sesion
from tests.test_integracion import IUE, base  # noqa: F401

HOY = date(2099, 1, 2)


# --- H1: una fecha numérica citada no es la fecha de la audiencia -------------------------------------------------

@pytest.mark.parametrize("texto", [
    "Convocase a las partes a audiencia conforme resolucion del 11/12/99, a las 9 horas.",
    "Convocase a audiencia, expediente 11/12/99, a las 9 horas.",
    "Convócase a audiencia, de fecha 11/12/99, a las 9 horas.",
    "Convocase a audiencia por sentencia N° 11/12/99, a las 9 horas.",
])
def test_H1_una_fecha_numerica_citada_de_otra_actuacion_no_arma_una_audiencia(texto):
    assert ad.extraer(texto, HOY) is None


@pytest.mark.parametrize("texto,fecha,hora", [
    ("Convocase a audiencia para el 11/12/2099 a las 9 horas.", date(2099, 12, 11), time(9, 0)),
    ("Señálase audiencia en autos, para el 11/12/99, a las 9:30 horas.", date(2099, 12, 11), time(9, 30)),
])
def test_H1_los_casos_buenos_con_fecha_numerica_siguen_armando_la_audiencia(texto, fecha, hora):
    a = ad.extraer(texto, HOY)
    assert a is not None and a.fecha == fecha and a.hora == hora


# --- H2: un retorno de carro no abre una propiedad nueva en el .ics -------------------------------------------------

def test_H2_el_ics_no_deja_pasar_un_retorno_de_carro_del_alias():
    aud = {"uid": "UIDALEAT", "fecha": date(2099, 7, 1), "hora": time(15, 30), "decreto_fecha": date(2099, 6, 1)}
    texto = adb.ics(aud, "Casa\rX-EVIL:3\r\nY-EVIL:4\x00")
    lineas = texto.replace("\r\n", "\n").split("\n")
    assert not [l for l in lineas if l.startswith(("X-EVIL", "Y-EVIL"))]
    assert "\r" not in texto.replace("\r\n", "") and "\x00" not in texto


class _Nombres:
    def nombres_vigilados(self, conn, usuario_id):
        return []


def test_H2_el_alias_valido_no_conserva_caracteres_de_control():
    alias, error = sesion.alias_valido(None, _Nombres(), 1, "Casa\rX\n\tY")
    assert error is None and alias == "CasaXY"


# --- H3 y H4, contra Postgres real -----------------------------------------------------------------------------------

def _sus(base):
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    s = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    exp = base.execute("select expediente_id from suscripciones where id = %s", (s["id"],)).fetchone()[0]
    return s["id"], exp


def test_H3_recordar_no_ata_un_recordatorio_a_la_audiencia_de_otro_expediente(base):
    sus_a, _ = _sus(base)
    # OTRA cuenta que sigue OTRO expediente: la audiencia ajena sí tiene una suscripción (la de ella), así que un join sin filtrar la nuestra la encontraría.
    otra = base.execute("insert into usuarios default values returning id").fetchone()[0]
    s2 = bot_repo.alta(base, otra, "2-345/2099", "2-345/2099", None, "si")
    exp2 = base.execute("select expediente_id from suscripciones where id = %s", (s2["id"],)).fetchone()[0]
    ajena = adb.guardar(base, exp2, ad.Audiencia(date(2099, 11, 3), time(10, 0), False), None, date(2099, 10, 1), date(2099, 10, 15))
    ahora = datetime(2099, 10, 15, 12, 0, tzinfo=politicas.TZ)
    assert adb.recordar(base, ajena["id"], sus_a, ["semana", "dia", "hora"], ahora) == 0
    assert base.execute("select count(*) from recordatorios_audiencia").fetchone()[0] == 0
    assert adb.recordar(base, ajena["id"], s2["id"], ["dia"], ahora) == 1, "la dueña sí puede"


def test_H4_la_columna_decreto_nunca_guarda_lo_que_llega_por_el_parametro(base):
    _, exp = _sus(base)
    a = adb.guardar(base, exp, ad.Audiencia(date(2099, 11, 3), time(10, 0), False), "TEXTO DE UNA RESOLUCION", date(2099, 10, 1), date(2099, 10, 15))
    assert a is not None
    assert base.execute("select count(*) from audiencias where decreto is not null").fetchone()[0] == 0
