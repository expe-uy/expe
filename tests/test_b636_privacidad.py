"""B636: la página /privacidad. Cada plazo que afirma sale de su constante y se compara con SU ORIGEN (14.4, 14.5); y no lleva el nombre ni el domicilio del responsable."""
import pathlib
import re

import politicas
import textos
from tests.test_web import fila, montar  # noqa: F401  (fixture)


def _nombres_del_responsable():
    """El nombre y el apellido que la web no puede servir, en minúsculas. Salen de `local/nombres_del_responsable.txt` (uno por línea), que no se
    versiona ni se publica; sin ese archivo, que es lo que pasa en un clon, el test usa marcas de lugar y sigue fijando que la web no sirve nada parecido."""
    archivo = RAIZ / "local" / "nombres_del_responsable.txt"
    if archivo.exists():
        nombres = [l.strip().lower() for l in archivo.read_text(encoding="utf-8").splitlines() if l.strip()]
        if nombres:
            return nombres
    return ["apellido-del-responsable", "nombre-del-responsable"]


RAIZ = pathlib.Path(__file__).resolve().parents[1]


def _plano(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&#39;", "'")


def _pagina(montar):
    cliente, *_ = montar()
    r = cliente.get("/privacidad")
    return r, _plano(r.get_data(as_text=True))


def test_responde_200_es_indexable_y_esta_enlazada_desde_el_pie_de_todas_las_paginas(montar):
    cliente, *_ = montar()
    r = cliente.get("/privacidad")
    assert r.status_code == 200 and r.headers["X-Robots-Tag"] == "index, follow"
    assert textos.PAGINA_PRIVACIDAD_TITULO in r.get_data(as_text=True)
    for ruta in ("/", "/faqs", "/privacidad"):
        assert 'href="/privacidad"' in cliente.get(ruta).get_data(as_text=True), ruta
    assert "/privacidad" in cliente.get("/sitemap.xml").get_data(as_text=True)


def test_cada_plazo_que_la_pagina_dice_sale_de_su_constante(montar):
    _, h = _pagina(montar)
    assert f"{politicas.HORAS_RETENCION_TOPES} horas" in h
    assert f"{politicas.HORAS_REGISTRO_BUSQUEDAS} horas" in h
    assert f"{politicas.ATAQUES_DIAS_DE_VIDA} días" in h
    assert f"{politicas.MESES_INACTIVIDAD} meses" in h and f"{politicas.DIAS_HASTA_BAJA} días" in h
    assert f"durante {textos.meses_en_palabras(politicas.MESES_ARCHIVO_EDICTOS)}. " in h
    assert "te mostramos la carátula, sin guardarla." in h  # B901 (23:00): la carátula entera, ya no 15 caracteres
    assert f"{politicas.DIAS_COPIAS_SEGURIDAD} días" in h and f"{politicas.DIAS_REGISTROS_SERVIDOR} días" in h


def test_ninguna_unidad_sale_dos_veces_seguidas(montar):
    """`meses_en_palabras` ya trae la unidad («doce meses»): pegarle otra deja
    «doce meses meses» en la página."""
    _, h = _pagina(montar)
    repetidas = re.findall(r"\b(meses|días|horas|mes|día|hora)\s+\1\b", h)
    assert not repetidas, repetidas


def test_las_copias_de_seguridad_dicen_lo_que_hace_podar_respaldos():
    """La página afirma 15 días; el origen es el valor por omisión de `podar_respaldos.sh`."""
    sh = (RAIZ / "despliegue" / "podar_respaldos.sh").read_text()
    assert re.search(r"^DIAS=\$\{2:-(\d+)\}", sh, re.M).group(1) == str(politicas.DIAS_COPIAS_SEGURIDAD)


def test_los_registros_del_servidor_dicen_lo_que_retiene_journald():
    """La página afirma 30 días; el origen es `MaxRetentionSec` de la configuración de journald."""
    conf = (RAIZ / "despliegue" / "journald" / "expe.conf").read_text()
    assert re.search(r"^MaxRetentionSec=(\d+)day", conf, re.M).group(1) == str(politicas.DIAS_REGISTROS_SERVIDOR)


def test_el_plazo_de_respuesta_es_el_de_la_ley_y_lleva_las_fuentes(montar):
    """Ley 18.331, arts. 14 y 15: «cinco días hábiles», leído en IMPO el 03/11/2026. El texto lo dice con las dos fuentes."""
    assert politicas.DIAS_HABILES_RESPUESTA_DATOS == 5
    r, h = _pagina(montar)
    assert "cinco días hábiles" in h
    html = r.get_data(as_text=True)
    for _, url in textos.PAGINA_PRIVACIDAD_FUENTES:
        assert url.startswith("https://www.impo.com.uy/bases/leyes/18331-2008/") and url in html


def test_ninguna_pagina_ni_texto_que_se_sirve_lleva_el_nombre_ni_el_domicilio_del_responsable(montar):
    """El responsable, 02/11: su nombre y su domicilio NO se publican; se entregan a pedido de la justicia. El apellido SÍ está en el repo (la firma del mail
    institucional `mail-division-tecnologia.md` y el backlog), así que lo que se fija es lo que la web SIRVE: la página renderizada y las fuentes
    de sus textos y plantillas."""
    _, h = _pagina(montar)
    assert "si la justicia los pide" in h
    nombres = _nombres_del_responsable()
    for prohibido in (*nombres, "domicilio en", "con domicilio"):
        assert prohibido not in h.lower(), prohibido
    servido = [RAIZ / "textos.py", *sorted((RAIZ / "web").rglob("*.py")), *sorted((RAIZ / "web" / "plantillas").glob("*.html"))]
    for f in servido:
        texto = f.read_text(encoding="utf-8").lower()
        assert not any(n in texto for n in nombres), f"{f.name} lleva el nombre del responsable"


def test_la_pagina_dice_a_quien_escribir_con_la_direccion_publicable_o_sin_ella(montar):
    _, h = _pagina(montar)
    if textos._HAY_HOLA:
        assert "hola@expe.com.uy" in h
    else:
        assert "formulario de Contacto" in h


def test_el_comando_privacidad_del_bot_lleva_a_la_pagina_con_texto_y_sin_enlace_dice_donde_esta():
    """`/privacidad`: el bot señala y la página explica (como `/preguntas`). Sin URL base no hay enlace, y se dice dónde está."""
    import types
    from bot import comandos, sesion
    from telegram import adaptador
    assert comandos.parsear("privacidad").nombre == comandos.PRIVACIDAD
    con = sesion._atender_privacidad(types.SimpleNamespace(enlace_privacidad="https://ejemplo.uy/privacidad"))
    assert "https://ejemplo.uy/privacidad" in con and textos.BOT_PRIVACIDAD_ROTULO in con
    assert sesion._atender_privacidad(types.SimpleNamespace(enlace_privacidad=None)) == textos.BOT_PRIVACIDAD_SIN_ENLACE
    assert adaptador.enlace_privacidad("https://ejemplo.uy/") == "https://ejemplo.uy/privacidad"
    assert adaptador.enlace_privacidad("") is None


def test_privacidad_esta_en_la_ayuda_y_en_el_menu_de_telegram():
    """El menú nativo de Telegram sale de la ayuda: un comando que no está en ella no se ve."""
    from telegram import adaptador
    assert "/privacidad - " in textos.BOT_COMANDOS
    assert "privacidad" in [c["command"] for c in adaptador.comandos_del_menu()]


def test_el_pedido_recibe_el_enlace_de_privacidad_en_su_lugar_y_no_cruzado_con_explicito():
    """`Pedido` se arma por posición: poner un campo antes de `explicito` sin cambiar la llamada los cruza, y el «sí» del alta guardaba mal su opt-in."""
    import dataclasses
    from bot import sesion
    nombres = [f.name for f in dataclasses.fields(sesion.Pedido)]
    assert nombres.index("enlace_preguntas") + 1 == nombres.index("enlace_privacidad") < nombres.index("explicito")
    fuente = (RAIZ / "bot" / "sesion.py").read_text(encoding="utf-8")
    # B697: `enlace_terminos` va después de `explicito` y se pasa por nombre, así no cruza a ninguno.
    assert nombres.index("explicito") < nombres.index("enlace_terminos")
    assert ("enlace_pj, refrescar_pj, enlace_preguntas, enlace_privacidad, explicito,\n"
            "               enlace_terminos=enlace_terminos)") in fuente


def test_el_comando_privacidad_esta_en_el_despacho_del_bot():
    """Un comando que el parser reconoce y el despacho no atiende cae en «no entendí»."""
    from bot import comandos, sesion
    assert sesion._ATENCION[comandos.PRIVACIDAD] is sesion._atender_privacidad


def test_la_pregunta_frecuente_de_los_datos_lleva_a_la_privacidad_y_dice_las_48_horas_de_la_constante(montar):
    """El responsable, 03/11/2026: la respuesta de «¿Hay personas leyendo mi expediente o guardando mis datos?» termina llevando a /privacidad, y la IP se guarda
    `HORAS_REGISTRO_BUSQUEDAS` horas, no «unas horas» (14.5)."""
    respuesta = [r for p, r in textos._CON_EDICTOS_PLANA if p.startswith("¿Hay personas leyendo")][0]
    assert "[página de privacidad](https://expe.com.uy/privacidad)" in respuesta
    assert f"durante {politicas.HORAS_REGISTRO_BUSQUEDAS} horas" in respuesta and "unas horas" not in respuesta
    cliente, *_ = montar()
    assert 'href="https://expe.com.uy/privacidad"' in cliente.get("/faqs?todas=1").get_data(as_text=True)
