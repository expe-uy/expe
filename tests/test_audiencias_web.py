"""Lo que se le ofrece a la persona debajo de la resolución que convoca una audiencia (página, `.ics` y recordatorios) y el comando `/audiencias`.

Con un `audiencias_db` FALSO (la base está en `tests/test_audiencias_db.py`) y el extractor, las frases y el `.ics` REALES. Decretos y datos
inventados enteros (R5): ni la IUE de nadie ni un texto de decreto."""
import re
import types
from datetime import date, time

import pytest

import audiencias_db
import metricas
import textos
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401 (fixtures)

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
    enlaces_externos = staticmethod(audiencias_db.enlaces_externos)  # B917
    a_tiempo = staticmethod(audiencias_db.a_tiempo)  # La cuenta real, la del reloj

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

    def avisos_pedidos(self, conn, audiencia_id, suscripcion_id):
        """Lo que quedó pedido, en el orden de `ANTES`, como el real; con `devuelve = 0` no quedó nada."""
        if self.devuelve == 0:
            return []
        hay = {c for a, s, cuando in self.pedidos if (a, s) == (audiencia_id, suscripcion_id) for c in cuando}
        return [c for c in self.ANTES if c in hay]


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
    assert "martes 3 de noviembre de 2099 10:30 horas" in plano
    assert textos.AUDIENCIA_MAS_INFO not in plano and "citación" not in plano
    assert f'href="/v/tok/audiencia/{UID}.ics"' in html and textos.AUDIENCIA_CALENDARIO in plano
    assert f'action="/v/tok/audiencia/{UID}/recordar"' in html
    assert {m for m in re.findall(r'name="antes" value="(\w+)"', html)} == {"semana", "dia", "hora"}


def test_un_decreto_que_no_convoca_no_ofrece_nada_ni_guarda_nada(montar, falsas):
    _, html = _pagina(montar, SIN_AUDIENCIA)
    assert textos.AUDIENCIA_AVISOS_PEDIR not in _plano(html) and "/audiencia/" not in html
    assert falsas.guardadas == []


def test_sin_hora_se_avisa_igual_sin_calendario_ni_recordatorio_y_cuenta_como_alarma(montar, falsas, monkeypatch):
    """Suma del responsable: un juez no cita sin hora, es un error de tipeo del Poder Judicial: se avisa la fecha, se dice que no se pudo leer la hora, no se
    ofrece lo que necesita la hora, y se cuenta."""
    contadas = []
    monkeypatch.setattr(mod_app.metricas, "contar", lambda conn, dia, clave, n=1: contadas.append(clave))
    _, html = _pagina(montar, SIN_HORA)
    plano = _plano(html)
    assert "martes 3 de noviembre de 2099 No pudimos leer la hora" in plano
    assert "/audiencia/" not in html and textos.AUDIENCIA_CALENDARIO not in plano and textos.AUDIENCIA_AVISOS_TITULO not in plano
    assert metricas.AUDIENCIA_SIN_HORA in contadas


def test_la_oferta_no_lleva_la_iue_ni_nombres_de_las_partes(montar, falsas):
    _, html = _pagina(montar, CON_HORA)
    oferta = html[html.index('class="limite audiencia"'):]
    oferta = oferta[:oferta.index("</div>")]
    # Lo que se lee en la caja. Los enlaces a Google y Outlook sí llevan el número : se miran en
    # `test_calendario_externo.py`, y acá se sacan para que el `%2F` no haga pasar el test por casualidad.
    visible = re.sub(r'href="https?://[^"]+"', "", oferta)
    assert IUE not in visible and "RODRIGUEZ" not in oferta and "divorcio" not in oferta.lower()


def test_el_ics_lleva_el_uid_aleatorio_el_juzgado_y_el_numero_y_ningun_nombre(montar, falsas):
    """Título «Audiencia · <número>», el juzgado en LOCATION, y en la descripción la fecha de la resolución y
    el enlace a ESA resolución; ni la carátula, ni el alias, ni un nombre de la resolución."""
    cliente, _ = _pagina(montar, CON_HORA)
    r = cliente.get(f"/v/tok/audiencia/{UID}.ics")
    assert r.status_code == 200 and r.mimetype == "text/calendar"
    cuerpo = r.get_data(as_text=True)
    assert f"UID:{UID}@expe" in cuerpo and f"SUMMARY:Audiencia · {IUE}\r\n" in cuerpo and "LOCATION:Juzgado " in cuerpo
    assert "DTSTART:20991103T133000Z" in cuerpo
    assert ("DESCRIPTION:Resolución del 08/09/2026.\\nPara mayor información\\, verificá la resolución en Expe."
            "\\nhttps://ej.uy/v/tok/decreto/3031/2026\r\n") in cuerpo
    assert "RODRIGUEZ" not in cuerpo and "Jdo.Ldo" not in cuerpo, "ningún nombre, y el juzgado con su nombre entero"
    assert "divorcio" not in cuerpo, "el alias lo escribe la persona y puede ser un nombre"


def test_el_ics_de_un_uid_que_no_es_de_este_expediente_da_404(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    assert cliente.get("/v/tok/audiencia/otro-uid-que-no-existe.ics").status_code == 404


def test_pedir_recordatorios_los_registra_y_ignora_lo_que_no_es_semana_dia_u_hora(montar, falsas):
    cliente, _ = _pagina(montar, CON_HORA)
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["semana", "hora", "mes"]})
    plano = _plano(r.get_data(as_text=True))
    # «Listo», los que quedaron y el botón de volver; ni el párrafo de antes ni otra cosa.
    assert r.status_code == 200 and "Te vamos a recordar la audiencia una semana antes y una hora antes." in plano
    assert "Listo" in plano and textos.VOLVER in plano and "ya no llega" not in plano
    assert textos.VOLVER_AL_EXPEDIENTE not in plano, "B928: el enlace puede ser una resolución, no el expediente"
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
    assert textos.AUDIENCIA_AVISOS_PEDIR not in _plano(html) and "Téngase" not in html
    assert cliente.get("/v/tok/decreto/3031/2026").status_code == 200


# --- El comando /audiencias --------------------------------------------------------------------------------

def test_el_comando_audiencias_lista_alias_numero_fecha_hora_y_el_decreto(monkeypatch):
    lista = textos.audiencias_lista([
        {"alias": "divorcio", "iue": IUE, "fecha": date(2099, 11, 3), "hora": time(10, 30), "anio_inferido": False, "decreto_fecha": date(2099, 10, 1)},
        {"alias": "laboral", "iue": "1-12345/2025", "fecha": date(2099, 12, 1), "hora": None, "anio_inferido": True, "decreto_fecha": date(2099, 10, 5)}])
    assert f"divorcio ({IUE}): martes 3 de noviembre de 2099 a las 10:30 (según la resolución del 01/10/2099)" in lista
    assert "laboral (1-12345/2025): martes 1 de diciembre de 2099 (hora sin leer) (según la resolución del 05/10/2099), año inferido" in lista
    assert textos.AUDIENCIA_MAS_INFO in lista and "citación" not in lista


def test_el_comando_audiencias_sin_ninguna_lo_dice_en_una_linea():
    assert textos.audiencias_lista([]) == textos.AUDIENCIAS_VACIO and "\n" not in textos.AUDIENCIAS_VACIO


def test_el_comando_audiencias_se_reconoce():
    from bot import comandos
    # H8: el test de antes se evaluaba a `assert True` (`Comando` tiene `nombre`, no `comando`) y `parsear("/audiencias")` da DESCONOCIDO porque la barra la saca el adaptador.
    assert comandos.parsear("audiencias").nombre == comandos.AUDIENCIAS


def test_la_alarma_de_sin_hora_cuenta_una_vez_por_audiencia_y_no_por_apertura(montar, falsas, monkeypatch):
    """Verificador B381: `guardar` devuelve la fila ya guardada al reabrir la página; contar ahí hacía que el N del
    resumen midiera aperturas."""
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


def test_en_la_pagina_del_expediente_los_enlaces_de_la_audiencia_llevan_el_token(montar, falsas):
    """El recorrido: el enlace «Leer la resolución» del aviso abre `/v/<token>`, que muestra la resolución dentro del
    día (`_dias.html`), y ahí la plantilla de la audiencia no tenía `token`: salía `/v//audiencia/…`, y el `.ics` y
    «Recordármela» daban 404. En la página de la resolución sola andaba, y era la única que tenía test."""
    cliente, _ = montar(fila(nivel="MAS"), [mov("Decreto", "3031/2026")], decretos=DECRETOS, decreto_texto=CON_HORA)
    html = cliente.get("/v/tok").get_data(as_text=True)
    assert "/v//" not in html
    assert f'href="/v/tok/audiencia/{UID}.ics"' in html
    assert f'action="/v/tok/audiencia/{UID}/recordar"' in html


def test_el_primer_pedido_con_javascript_se_contesta_en_la_caja(montar, falsas):
    """Agendar los recordatorios no salta a otra página."""
    cliente, _ = _pagina(montar, CON_HORA)
    r = cliente.post(f"/v/tok/audiencia/{UID}/recordar", data={"antes": ["semana", "hora"]}, headers={"X-En-El-Lugar": "1"})
    assert r.status_code == 200 and r.json["ok"] and r.json["pedidos"] == ["semana", "hora"]
    assert r.json["texto"] == textos.audiencia_avisos_puestos(["semana", "hora"])
