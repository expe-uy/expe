"""B917 (el responsable, 25/11/2026 16:55): «Agregar a mi calendario» solo descargaba el `.ics`, y Google Calendar web no lo toma.
La caja de la audiencia ofrece tres caminos: Google Calendar, Outlook y el `.ics` para Apple y los demás.

B923 (el responsable, 26/11/2026 11:26 y 11:29, «su google es privado»): lo que va en la URL hacia Google o Microsoft es lo mismo que
el `.ics`: el título «Audiencia · <número>», el juzgado y su dirección, la fecha y la hora, y en la descripción el enlace a
ESA resolución con el token de esta vista y ningún otro. Nunca el alias, la carátula ni un nombre de la resolución (R1).
Datos inventados enteros (R5)."""
import re
from datetime import date, time
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest

import audiencias_db
import textos
from tests.test_audiencias_web import CON_HORA, IUE, SIN_HORA, UID, falsas  # noqa: F401  (fixture)
from tests.test_web import DECRETOS, fila, mod_app, montar, mov  # noqa: F401  (fixtures)

TOKEN = "tokSecreto917xyz"
AUD = {"uid": UID, "fecha": date(2099, 11, 3), "hora": time(10, 30), "decreto_fecha": date(2026, 9, 8)}


def _caja(montar, ruta):
    cliente, _ = montar(fila(nivel="MAS", token=TOKEN), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=CON_HORA)
    html = cliente.get(ruta).get_data(as_text=True)
    caja = html[html.index('class="limite audiencia"'):]
    return caja[:caja.index("</div>")]


def _externos(caja):
    """Los enlaces de la caja que salen del sitio, con su `rel` y su `target`."""
    return [(unescape(href), resto) for href, resto in re.findall(r'<a [^>]*?href="(https?://[^"]+)"([^>]*)>', caja)]


def _calendarios(html):
    """Solo los dos de «Agregar a…»: la caja también tiene el mapa del juzgado y la página, el enlace al Poder Judicial."""
    return [(u, r) for u, r in _externos(html) if urlsplit(u).hostname in ("calendar.google.com", "outlook.live.com")]


@pytest.mark.parametrize("ruta", [f"/v/{TOKEN}/decreto/3031/2026", f"/v/{TOKEN}"])
def test_la_caja_ofrece_google_outlook_y_el_ics(montar, falsas, ruta):
    caja = _caja(montar, ruta)
    plano = " ".join(re.sub(r"<[^>]+>", " ", caja).split())
    for rotulo in (textos.AUDIENCIA_CALENDARIO, textos.AUDIENCIA_CALENDARIO_GOOGLE, textos.AUDIENCIA_CALENDARIO_OUTLOOK,
                   textos.AUDIENCIA_CALENDARIO_ICS):
        assert rotulo in plano
    assert f'href="/v/{TOKEN}/audiencia/{UID}.ics"' in caja
    hosts = sorted(urlsplit(u).hostname for u, _ in _externos(caja))
    assert hosts == ["calendar.google.com", "outlook.live.com"]


ENLACE = f"https://ej.uy/v/{TOKEN}/decreto/3031/2026"
DESCRIPCION = f"Resolución del 08/09/2026.\nPara mayor información, verificá la resolución en Expe.\n{ENLACE}"


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


@pytest.mark.parametrize("ruta", [f"/v/{TOKEN}/decreto/3031/2026", f"/v/{TOKEN}"])
def test_las_urls_hacia_google_y_outlook_llevan_el_numero_y_solo_el_enlace_a_esa_resolucion(montar, falsas, ruta):
    """El control fuerte que pide la fila: el único enlace nuestro es el de esa resolución con el token de esta vista;
    ni el alias, ni el firmante, ni el `.ics`."""
    externos = _externos(_caja(montar, ruta))
    assert len(externos) == 2
    for url, atributos in externos:
        q = _query(url)
        assert q.get("text", q.get("subject")) == f"Audiencia · {IUE}"
        url = " ".join(q.values())  # Lo que Google o Microsoft leen, ya decodificado
        for prohibido in ("divorcio", "RODRIGUEZ", ".ics"):
            assert prohibido not in url, (prohibido, urlsplit(url).hostname)
        # Sacado el enlace de la resolución, no queda ningún otro camino nuestro ni el token en otro lado.
        resto = url.replace(ENLACE, "")
        assert ENLACE in url and url.count(TOKEN) == 1 and "/v/" not in resto and "ej.uy" not in resto
        # Esta página lleva el token en la dirección: sin `noreferrer` viajaría a Google o a Microsoft como Referer.
        assert 'rel="noreferrer noopener"' in atributos and 'target="_blank"' in atributos


def test_la_url_de_google_lleva_titulo_fechas_en_utc_lugar_y_descripcion(montar, falsas):
    url = next(u for u, _ in _externos(_caja(montar, f"/v/{TOKEN}/decreto/3031/2026"))
               if "google" in urlsplit(u).hostname)
    p, q = urlsplit(url), _query(url)
    assert p.path == "/calendar/render" and q["action"] == "TEMPLATE"
    assert q["text"] == f"Audiencia · {IUE}"
    assert q["dates"] == "20991103T133000Z/20991103T143000Z" and "ctz" not in q
    assert q["location"].startswith("Juzgado ")
    assert q["details"] == DESCRIPCION


def test_la_url_de_outlook_lleva_titulo_inicio_y_fin_con_su_desfase(montar, falsas):
    url = next(u for u, _ in _externos(_caja(montar, f"/v/{TOKEN}/decreto/3031/2026"))
               if "outlook" in urlsplit(u).hostname)
    p, q = urlsplit(url), _query(url)
    assert p.path == "/calendar/0/deeplink/compose" and q["rru"] == "addevent"
    assert q["subject"] == f"Audiencia · {IUE}"
    assert q["startdt"] == "2099-11-03T10:30:00-03:00" and q["enddt"] == "2099-11-03T11:30:00-03:00"
    assert q["location"].startswith("Juzgado ") and q["body"] == DESCRIPCION


@pytest.mark.parametrize("ruta", [f"/v/{TOKEN}/decreto/3031/2026", f"/v/{TOKEN}"])
def test_con_una_sede_con_direccion_el_lugar_lleva_juzgado_y_direccion(montar, falsas, monkeypatch, ruta):
    """B923: en el banco el juzgado inventado no tenía dirección y salió solo el nombre; con la ficha de una sede que la
    tiene, el lugar de Google, de Outlook y del `.ics` es «<juzgado>, <dirección>»."""
    import juzgados
    monkeypatch.setattr(juzgados.sedes, "datos_de", lambda conn, sede: {
        "nombre": sede, "direccion": "Calle Inventada 923", "localidad": "Villa Inventada",
        "telefono": "1907 Int. 9923", "mail": "jinventado@poderjudicial.gub.uy",
        "tipo_juzgado": "Juzgado Letrado de Familia"})
    cliente, _ = montar(fila(nivel="MAS", token=TOKEN), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=CON_HORA)
    html = cliente.get(ruta).get_data(as_text=True)
    caja = html[html.index('class="limite audiencia"'):]
    externos = _calendarios(caja[:caja.index("</div>")])
    assert len(externos) == 2
    for url, _ in externos:
        lugar = _query(url)["location"]
        assert lugar.startswith("Juzgado ") and ", Calle Inventada 923" in lugar, lugar
    ics = cliente.get(f"/v/{TOKEN}/audiencia/{UID}.ics").get_data(as_text=True)
    assert "LOCATION:Juzgado " in ics and "\\, Calle Inventada 923" in ics


def test_sin_hora_no_hay_ningun_camino_al_calendario(montar, falsas):
    cliente, _ = montar(fila(nivel="MAS", token=TOKEN), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=SIN_HORA)
    html = cliente.get(f"/v/{TOKEN}/decreto/3031/2026").get_data(as_text=True)
    assert "calendar.google.com" not in html and "outlook.live.com" not in html and ".ics" not in html
    assert audiencias_db.enlaces_externos({**AUD, "hora": None}) is None


def test_enlaces_externos_sin_juzgado_no_lleva_lugar_y_saca_los_controles():
    e = audiencias_db.enlaces_externos(AUD, enlace=ENLACE)
    for url in e.values():
        assert "location" not in parse_qs(urlsplit(url).query)
    e = audiencias_db.enlaces_externos(AUD, "Juzgado\r\nX-EVIL: 1", "Calle\tInventada 123", iue="1-12345/2025\r\nX: 1")
    for url in e.values():
        q = _query(url)
        assert q["location"] == "Juzgado X-EVIL: 1, Calle Inventada 123"
        assert q.get("text", q.get("subject")) == "Audiencia · 1-12345/2025 X: 1"


def test_sin_numero_el_titulo_es_audiencia_y_sin_enlace_la_descripcion_no_lleva_ninguno():
    e = audiencias_db.enlaces_externos(AUD)
    for url in e.values():
        q = _query(url)
        assert q.get("text", q.get("subject")) == "Audiencia"
        assert q.get("details", q.get("body")) == "Resolución del 08/09/2026.\nPara mayor información, verificá la resolución en Expe."


def test_el_enlace_va_al_sitio_aunque_base_url_traiga_un_camino(montar, falsas):
    """Si BASE_URL trajera un camino (con otro token adentro), el enlace del evento lleva solo esquema y host más el camino
    de esta resolución: ningún otro token."""
    cliente, _ = montar(fila(nivel="MAS", token=TOKEN), [mov("Decreto", "3031/2026")], decretos=DECRETOS,
                        decreto_texto=CON_HORA)
    cliente.application.config["BASE_URL"] = "https://ej.uy/v/otroToken923"
    html = cliente.get(f"/v/{TOKEN}/decreto/3031/2026").get_data(as_text=True)
    externos = _calendarios(html)
    assert len(externos) == 2
    for url, _ in externos:
        assert "otroToken923" not in url and _query(url).get("details", _query(url).get("body")).endswith("\n" + ENLACE)


def test_el_ics_con_dos_resoluciones_ese_dia_enlaza_la_lista_y_no_adivina(montar, falsas):
    """B923: la base no guarda el número de la resolución (R2); el `.ics` lo busca por la fecha y, si ese día hay dos, no
    elige una: enlaza la lista de resoluciones del mismo expediente, con el mismo token."""
    dos = DECRETOS + [{"fecha": date(2026, 9, 8), "decreto": "3032/2026"}]
    cliente, _ = montar(fila(nivel="MAS", token=TOKEN), [mov("Decreto", "3031/2026")], decretos=dos,
                        decreto_texto=CON_HORA)
    cliente.get(f"/v/{TOKEN}/decreto/3031/2026")
    ics = cliente.get(f"/v/{TOKEN}/audiencia/{UID}.ics").get_data(as_text=True)
    assert f"\\nhttps://ej.uy/v/{TOKEN}/decretos\r\n" in ics and "/decreto/" not in ics
