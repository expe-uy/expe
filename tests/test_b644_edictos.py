"""B644 (chat de decisiones, 03/11/2026): lo que encontró el chat en las pantallas de la galería. Los puntos 1, 2 y 3 se fijan acá; el 4 (las dos horas) y el 5 (las dos «última»)
se verificaron y se anotan en la fila y en `informes/PREGUNTA-B644-*`."""
import pathlib
import re

import textos
from tests.test_web import IUE_EDICTO, IUE_OTRA, _con_iues, estados_url_edictos, montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _plano(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).replace("&#39;", "'").split())


def test_con_varios_expedientes_cada_uno_lleva_la_linea_de_fuentes_de_uno_solo(montar, monkeypatch):
    """Punto 1: con UN expediente la línea es «También podés verlo en el Poder Judicial: en Edictos, buscando el número…, o en Expedientes.»; con varios, cada expediente de la lista
    llevaba el enlace viejo «Podés verlo directamente en el Poder Judicial». Ahora las tres pantallas dicen lo mismo, con el número de cada uno."""
    for iues in ([IUE_EDICTO], [IUE_EDICTO, IUE_OTRA]):
        cliente, _, _ = _con_iues(montar, monkeypatch, iues)
        html = cliente.get("/e/tok?completo=1").get_data(as_text=True)
        plano = _plano(html)
        assert "Podés verlo directamente en el Poder Judicial" not in plano
        assert plano.count(textos.EDICTOS_VER_FUENTES_ANTES.strip()) == len(iues), iues
        for iue in iues:
            assert f"buscando el número {iue}" in plano, iue
        assert html.count('class="fuentes"') == len(iues)


def test_la_frase_de_seguir_dice_primero_cuando_avisamos_y_despues_por_donde():
    """Punto 2: «Si lo seguís, te avisamos cada vez que se mueva, por el mismo medio que este aviso.» (y es la misma constante que guarda el opt-in, 14.4)."""
    assert textos.EDICTO_SEGUIR_EXPLICA == "Si lo seguís, te avisamos cada vez que se mueva, por el mismo medio que este aviso."
    assert textos.EDICTO_SEGUIR_EXPLICA in textos.EDICTO_SEGUIR_CONSTANCIA


def test_las_dos_remisiones_a_las_preguntas_frecuentes_van_a_la_pagina_de_privacidad(montar):
    """Punto 3: la página de edictos («El límite que nos pusimos») y «Sobre expe» («¿Qué no guardamos?») mandaban a las preguntas frecuentes; ahora a /privacidad, con el enlace."""
    cliente, *_ = montar()
    for ruta, antes in (("/edictos", "Está explicado en la"), ("/sobre-expe", "Lo que guardamos y lo que no está explicado en la")):
        html = cliente.get(ruta).get_data(as_text=True)
        plano = _plano(html)
        assert f"{antes} página de privacidad" in plano, ruta
        assert 'href="https://expe.com.uy/privacidad"' in html, ruta
        assert "explicado en las preguntas frecuentes" not in plano, ruta


def test_las_dos_horas_de_la_pagina_del_expediente_salen_del_reloj_de_uruguay():
    """Punto 4 (VERIFICAR): arriba «Consultado hoy 06:20» (cuándo CONSULTAMOS) y al pie «Página actualizada el 03/11/2026 08:20» (cuándo se ARMÓ la página) son dos hechos distintos
    y pueden diferir en horas; lo que sería un error es que salieran de relojes distintos. Las dos pasan por `politicas.TZ`: una hora guardada en UTC se lee en Uruguay."""
    from datetime import datetime, timezone

    import fechas
    import politicas

    consultado_utc = datetime(2026, 11, 3, 9, 20, tzinfo=timezone.utc)      # 06:20 en Montevideo
    ahora = datetime(2026, 11, 3, 8, 20, tzinfo=politicas.TZ)
    assert textos.visto(consultado_utc, ahora=ahora, ficha=True) == textos.FICHA_CONSULTADO_HOY.format(hora="06:20")
    assert fechas.con_hora(ahora) == "03/11/2026 08:20"
    otro_dia = datetime(2026, 11, 4, 8, 20, tzinfo=politicas.TZ)
    assert textos.visto(consultado_utc, ahora=otro_dia, ficha=True) == textos.FICHA_CONSULTADO.format(fecha=fechas.corta(consultado_utc.astimezone(politicas.TZ)), hora="06:20")


def test_punto_5_la_fecha_de_nuestro_archivo_y_la_de_los_diarios_dicen_de_que_fuente_son(montar, monkeypatch):
    """Camino 2 (chat de decisiones, 03/11/2026 20:50): «Lo encontramos en una publicación DEL SITIO DE EDICTOS DEL PODER JUDICIAL, la del 05/01/2099» y, por diario, «Primera salida … · última salida …»: las dos
    fechas ya no compiten como «última». Las frases del plazo NO cambian (desde cuál corre el plazo es una pregunta para el abogado)."""
    assert textos.EDICTOS_PAGINA_ENCONTRADO_UNA == "Lo encontramos en una publicación del sitio de edictos del Poder Judicial, la del {desde}."
    assert textos.EDICTOS_PAGINA_ENCONTRADO == "Lo encontramos en {veces} del sitio de edictos del Poder Judicial, del {desde} al {hasta}."
    assert (textos.EDICTOS_PAGINA_PRIMERA, textos.EDICTOS_PAGINA_HASTA_DIARIO) == ("Primera salida", "En el diario, hasta el")
    assert textos.EDICTOS_PAGINA_HASTA_SITIO == "Estuvo publicado en el sitio del Poder Judicial hasta el {hasta}."
    assert "última" not in textos.EDICTOS_PAGINA_HASTA_SITIO + textos.EDICTOS_PAGINA_HASTA_DIARIO
    cliente, _, _ = _con_iues(montar, monkeypatch, [IUE_EDICTO])
    plano = _plano(cliente.get("/e/tok?completo=1").get_data(as_text=True))
    assert "Lo encontramos en una publicación del sitio de edictos del Poder Judicial, la del" in plano
