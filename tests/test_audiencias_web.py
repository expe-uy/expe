"""B580: lo que se le ofrece a la persona debajo de la resolución que convoca una audiencia (página, `.ics` y recordatorios) y el comando `/audiencias`.

Con un `audiencias_db` FALSO (la base de verdad está en `tests/test_audiencias_db.py`) y el extractor, las frases y el `.ics` REALES. Decretos y datos
inventados enteros (R5): ni la IUE de nadie ni un texto de decreto de verdad."""
import re
import types
from datetime import date, time

import pytest

import audiencias_db
import metricas
import textos
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

CON_HORA = ("Montevideo, 3 de setiembre de 2026. Señálase audiencia para el día 3 de noviembre de 2099 a la hora 10.30, notifíquese. "
            "Firmado: RODRIGUEZ VISTA, JUAN, JUEZ LETRADO.")
SIN_HORA = ("Montevideo, 3 de setiembre de 2026. Señálase audiencia para el día 3 de noviembre de 2099, notifíquese. "
            "Firmado: RODRIGUEZ VISTA, JUAN, JUEZ LETRADO.")
SIN_AUDIENCIA = "Montevideo, 3 de setiembre de 2026. Téngase presente. Firmado: RODRIGUEZ VISTA, JUAN, JUEZ LETRADO."
IUE = "999-99999/2099"
UID = "uid-aleatorio-123"


class AudienciasFalsas:
    ANTES = audiencias_db.ANTES
    ics = staticmethod(audiencias_db.ics)

    def __init__(self):
        self.guardadas, self.pedidos, self.devuelve = [], [], None

    def guardar(self, conn, expediente_id, aud, decreto, decreto_fecha, hoy):
        if aud is None or aud.fecha < hoy:
            return None
        nueva = not any(e == expediente_id and g["fecha"] == aud.fecha and g["hora"] == aud.hora for e, g in self.guardadas)
        f = {"nueva": nueva, "id": 5, "uid": UID, "fecha": aud.fecha, "hora": aud.hora, "anio_inferido": aud.anio_inferido,
             "decreto_fecha": decreto_fecha, "fecha_anterior": None, "hora_anterior": None}
        self.guardadas.append((expediente_id, f))
        return f

    def de_la_suscripcion(self, conn, suscripcion_id, hoy):
        return [f for _, f in self.guardadas]

    def recordar(self, conn, audiencia_id, suscripcion_id, cuando, ahora):
        self.pedidos.append((audiencia_id, suscripcion_id, tuple(cuando)))
        return len(cuando) if self.devuelve is None else self.devuelve


@pytest.fixture
def falsas(monkeypatch):
    f = AudienciasFalsas()
    monkeypatch.setattr(mod_app, "audiencias_db", f)
    return f


def _pagina(montar, texto):
    cliente, repo = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=texto)
    return cliente, cliente.get("/v/tok/decreto/3031/2026").get_data(as_text=True)


def _plano(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_un_decreto_que_convoca_con_hora_ofrece_la_frase_el_calendario_y_los_recordatorios(montar, falsas):
    _, html = _pagina(montar, CON_HORA)
    plano = _plano(html)
    assert "Esta resolución convoca a una audiencia el 3 de noviembre a las 10:30" in plano
    assert "no reemplaza la citación del juzgado" in plano
    assert f'href="/v/tok/audiencia/{UID}.ics"' in html and textos.AUDIENCIA_CALENDARIO in plano
    assert f'action="/v/tok/audiencia/{UID}/recordar"' in html
    assert {m for m in re.findall(r'name="antes" value="(\w+)"', html)} == {"semana", "dia", "hora"}


def test_un_decreto_que_no_convoca_no_ofrece_nada_ni_guarda_nada(montar, falsas):
    _, html = _pagina(montar, SIN_AUDIENCIA)
    assert "convoca a una audiencia" not in _plano(html) and "/audiencia/" not in html
    assert falsas.guardadas == []


def test_sin_hora_se_avisa_igual_sin_calendario_ni_recordatorio_y_cuenta_como_alarma(montar, falsas, monkeypatch):
    """Suma del responsable (29/10/2026): un juez no cita sin hora, es un error de tipeo del Poder Judicial: se avisa la fecha, se dice que no se pudo leer la hora, no se
    ofrece lo que necesita la hora, y se cuenta."""
    contadas = []
    monkeypatch.setattr(mod_app.metricas, "contar", lambda conn, dia, clave, n=1: contadas.append(clave))
    _, html = _pagina(montar, SIN_HORA)
    plano = _plano(html)
    assert "Esta resolución convoca a una audiencia el 3 de noviembre." in plano and "No pudimos leer la hora" in plano
    assert "/audiencia/" not in html and textos.AUDIENCIA_CALENDARIO not in plano and "Recordármela" not in plano
    assert metricas.AUDIENCIA_SIN_HORA in contadas


def test_la_oferta_no_lleva_la_iue_ni_nombres_de_las_partes(montar, falsas):
    _, html = _pagina(montar, CON_HORA)
    oferta = html[html.index('class="limite audiencia"'):]
    oferta = oferta[:oferta.index("</div>")]
    assert IUE not in oferta and "RODRIGUEZ" not in oferta and "divorcio" not in oferta.lower()


def test_el_ics_lleva_el_uid_aleatorio_y_un_titulo_sin_iue_ni_nombres(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    r = cliente.get(f"/v/tok/audiencia/{UID}.ics")
    assert r.status_code == 200 and r.mimetype == "text/calendar"
    cuerpo = r.get_data(as_text=True)
    assert f"UID:{UID}@expe" in cuerpo and "SUMMARY:Audiencia · divorcio" in cuerpo
    assert "DTSTART;TZID=America/Montevideo:20991103T103000" in cuerpo
    assert IUE not in cuerpo and "RODRIGUEZ" not in cuerpo and "Jdo.Ldo" not in cuerpo
    assert "Según la resolución del 08/09/2026" in cuerpo, "la fecha es la corta de la persona (`fechas.corta`) y la palabra es «resolución»"


def test_el_ics_de_un_uid_que_no_es_de_este_expediente_da_404(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    assert cliente.get("/v/tok/audiencia/otro-uid-que-no-existe.ics").status_code == 404


def test_pedir_recordatorios_los_registra_y_ignora_lo_que_no_es_semana_dia_u_hora(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["semana", "hora", "mes"]})
    assert r.status_code == 200 and textos.AUDIENCIA_RECORDATORIOS_LISTOS in _plano(r.get_data(as_text=True))
    assert falsas.pedidos == [(5, 1, ("semana", "hora"))]


def test_pedir_recordatorios_sin_marcar_ninguno_lo_dice(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={})
    assert r.status_code == 400 and textos.AUDIENCIA_RECORDATORIOS_NINGUNO in _plano(r.get_data(as_text=True))


def test_pedir_recordatorios_de_un_uid_ajeno_da_404_y_no_registra_nada(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    assert cliente.post("/v/tok/audiencia/ajeno/recordar", data={"antes": ["dia"]}).status_code == 404
    assert falsas.pedidos == []


def test_las_rutas_de_la_audiencia_son_del_token_de_vista(montar, falsas):
    """Un token de baja no abre ni el `.ics` ni el pedido de recordatorios (el tipo se filtra en la consulta)."""
    cliente, _ = montar(fila(tipo="baja"))
    assert cliente.get(f"/v/tok/audiencia/{UID}.ics").status_code == 404
    assert cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["dia"]}).status_code == 404


def test_si_guardar_revienta_la_pagina_sigue_sin_la_oferta(montar, falsas, monkeypatch):
    def romper(*a, **k):
        raise RuntimeError("la base no contesta")
    monkeypatch.setattr(falsas, "guardar", romper)
    cliente, html = _pagina(montar, CON_HORA)
    assert "convoca a una audiencia" not in _plano(html) and "Téngase" not in html
    assert cliente.get("/v/tok/decreto/3031/2026").status_code == 200


# --- el comando /audiencias --------------------------------------------------------------------------------

def test_el_comando_audiencias_lista_alias_fecha_hora_y_el_decreto_sin_iue(monkeypatch):
    lista = textos.audiencias_lista([
        {"alias": "divorcio", "fecha": date(2099, 11, 3), "hora": time(10, 30), "anio_inferido": False, "decreto_fecha": date(2099, 10, 1)},
        {"alias": "laboral", "fecha": date(2099, 12, 1), "hora": None, "anio_inferido": True, "decreto_fecha": date(2099, 10, 5)}])
    assert "divorcio: 3 de noviembre a las 10:30 (según la resolución del 01/10/2099)" in lista
    assert "laboral: 1 de diciembre (hora sin leer) (según la resolución del 05/10/2099), año inferido" in lista
    assert "no reemplaza la citación del juzgado" in lista and IUE not in lista


def test_el_comando_audiencias_sin_ninguna_lo_dice_en_una_linea():
    assert textos.audiencias_lista([]) == textos.AUDIENCIAS_VACIO and "\n" not in textos.AUDIENCIAS_VACIO


def test_el_comando_audiencias_se_reconoce_y_esta_en_la_ayuda():
    from bot import comandos
    # H8 (B594): el test de antes se evaluaba a `assert True` (`Comando` tiene `nombre`, no `comando`) y `parsear("/audiencias")` da DESCONOCIDO porque la barra la saca el adaptador.
    assert comandos.parsear("audiencias").nombre == comandos.AUDIENCIAS
    assert "/audiencias" in textos.BOT_AYUDA


def test_la_alarma_de_sin_hora_cuenta_una_vez_por_audiencia_y_no_por_apertura(montar, falsas, monkeypatch):
    """B580, verificador B381: `guardar` devuelve la fila ya guardada al reabrir la página; contar ahí hacía que el N del resumen midiera aperturas."""
    contadas = []
    monkeypatch.setattr(mod_app.metricas, "contar", lambda conn, dia, clave, n=1: contadas.append(clave))
    cliente, _ = _pagina(montar, SIN_HORA)
    cliente.get("/v/tok/decreto/3031/2026")
    cliente.get("/v/tok/decreto/3031/2026")
    assert contadas.count(metricas.AUDIENCIA_SIN_HORA) == 1


def test_un_pedido_directo_de_recordatorio_para_una_audiencia_sin_hora_no_crea_nada(montar, falsas):
    """El botón no se ofrece sin hora, pero un POST con el uid no puede crear recordatorios sobre una hora inventada."""
    cliente, _ = _pagina(montar, SIN_HORA)
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["dia"]})
    assert r.status_code == 400 and falsas.pedidos == []


def test_si_todos_los_avisos_elegidos_ya_vencieron_no_se_dice_que_no_marco_ninguno(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    falsas.devuelve = 0
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["hora"]})
    plano = _plano(r.get_data(as_text=True))
    assert r.status_code == 400 and textos.AUDIENCIA_RECORDATORIOS_VENCIDOS in plano and textos.AUDIENCIA_RECORDATORIOS_NINGUNO not in plano
