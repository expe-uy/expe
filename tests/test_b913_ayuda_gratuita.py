"""B913: /ayuda-gratuita, armada desde `datos/recursos_legales.json` con la fuente al lado de cada recurso.

Lo que pidió la bandeja (24/11/2026 23:00, B755 la 2: (B)): la página dice de dónde sale cada dato y la fecha de la fuente,
no presenta ninguno como verificado (los 84 tienen `verificado_en` en null), no muestra la dirección de la agenda del
consultorio que no parece real, y se enlaza desde las líneas que dicen «la Defensoría Pública y los consultorios jurídicos
gratuitos atienden sin costo». Ningún teléfono entra a un aviso. Desde B940 (la (A)) el enlace va también en tres correos.
"""

import json
import pathlib
import re

import recursos
import textos
from tests.test_web import fila, mov, montar  # noqa: F401  (fixture)

RAIZ = pathlib.Path(__file__).resolve().parent.parent
PUBLICADO = json.loads((RAIZ / "datos" / "recursos_legales.json").read_text(encoding="utf-8"))["recursos"]


def _plano(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# --- qué va y qué no -----------------------------------------------------------------------------------------------------

def test_cada_campo_del_directorio_va_a_la_pagina_o_tiene_su_motivo():
    """Un índice incompleto no falla: omite (14.3). Un campo nuevo del directorio pone esto en rojo."""
    van = {c for c, _ in recursos.CAMPOS_PAGINA} | set(recursos.CAMPOS_CON_SEDES)
    no_van = set(recursos.CAMPOS_QUE_NO_VAN)
    assert not van & no_van
    sueltos = {k for r in PUBLICADO for k in r} - van - no_van
    assert not sueltos, f"campos sin decidir: {sorted(sueltos)}"
    sede_van = set(recursos.CAMPOS_SEDE_NOMBRE) | {c for c, _ in recursos.CAMPOS_SEDE}
    sede_sueltos = {k for r in PUBLICADO for c in recursos.CAMPOS_CON_SEDES for s in (r.get(c) or ()) for k in s}
    sede_sueltos -= sede_van | set(recursos.CAMPOS_SEDE_QUE_NO_VAN)
    assert not sede_sueltos, f"campos de sede sin decidir: {sorted(sede_sueltos)}"


def test_lo_que_se_saca_existe_en_el_directorio():
    """Una exclusión que apunta a un id o a un dato que ya no está no excluye nada y se lee como si lo hiciera."""
    por_id = {r["id"]: r for r in PUBLICADO}
    for ident in recursos.RECURSOS_QUE_NO_VAN:
        assert ident in por_id, ident
    for ident, campo in recursos.DATOS_QUE_NO_VAN:
        assert por_id[ident].get(campo), (ident, campo)


def test_la_agenda_que_no_parece_real_no_sale():
    grupos = recursos.para_la_pagina(PUBLICADO)
    todo = json.dumps(grupos, ensure_ascii=False)
    assert "wold.fder.edu.uy" not in todo
    assert "RESERVADO" not in todo
    # y el resto del consultorio sí sale: se saca el dato, no el recurso
    central = [r for _, rs in grupos for r in rs if r["id"] == "fder-udelar-consultorio-central"]
    assert central and ("Teléfono", "0800 3337 / 2408 3311 int. 105") in central[0]["datos"]


def test_los_nombres_de_los_funcionarios_no_salen():
    grupos = recursos.para_la_pagina([{"id": "defensoria-publica-de-prueba", "nombre": "Defensoría de Prueba",
                                       "telefono": "1907 interno 1", "fuente_url": "https://ej.uy/guia",
                                       "personas": [{"cargo": "Defensor", "nombre": "PÉREZ INVENTADO, Juan"}]}])
    assert "INVENTADO" not in json.dumps(grupos, ensure_ascii=False)
    assert grupos[0][1][0]["datos"] == [("Teléfono", "1907 interno 1")]


def test_un_recurso_sin_forma_de_llegar_no_entra():
    solo_nombre = {"id": "defensoria-de-oficio-x", "nombre": "Sin contacto", "cobertura": "Montevideo",
                   "servicio": "asesoramiento", "fuente_url": "https://ej.uy"}
    con_sede = {"id": "fder-x", "nombre": "Con sede", "fuente_url": "https://ej.uy",
                "sedes": [{"barrio": "Centro", "direccion": "Calle Inventada 123"}]}
    grupos = dict(recursos.para_la_pagina([solo_nombre, con_sede]))
    assert "defensoria" not in grupos
    assert grupos["consultorios"][0]["sedes"] == [{"nombre": "Centro", "datos": [("Dirección", "Calle Inventada 123")]}]


def test_la_vigencia_por_bloque_se_aplica_antes():
    """Con el contacto vencido no queda forma de llegar, y el recurso no entra: nunca un teléfono vencido como vigente."""
    vencido = {"id": "defensoria-publica-y", "nombre": "Vencida", "telefono": "1907 interno 2",
               "fuente_url": "https://ej.uy", "verificado_en": {"contacto": "2000-01-01", "personas": None}}
    assert recursos.para_la_pagina([vencido]) == []


def test_ningun_recurso_queda_sin_grupo_y_cada_grupo_tiene_titulo():
    assert {clave for clave, _ in recursos.GRUPOS} == set(textos.AYUDA_GRATUITA_GRUPOS)
    grupos = recursos.para_la_pagina(PUBLICADO)
    mostrados = sum(len(rs) for _, rs in grupos)
    assert mostrados >= 70, mostrados  # 75 de 84 al 25/11/2026: los demás no tienen contacto o tienen su motivo
    ids = [r["id"] for _, rs in grupos for r in rs]
    assert len(ids) == len(set(ids))


def test_cada_recurso_lleva_su_fuente():
    for _, rs in recursos.para_la_pagina(PUBLICADO):
        for r in rs:
            assert r["fuentes"], r["id"]
            assert all(url.startswith("https://") and sitio for sitio, url in r["fuentes"]), r["id"]


def test_la_fecha_de_la_copia_sale_del_archivo(tmp_path):
    assert recursos.copiado_el() is not None
    sin = tmp_path / "r.json"
    sin.write_text(json.dumps({"_meta": {}, "recursos": []}), encoding="utf-8")
    assert recursos.copiado_el(sin) is None
    rota = tmp_path / "rota.json"
    rota.write_text(json.dumps({"_meta": {"copiado_el": "ayer"}}), encoding="utf-8")
    assert recursos.copiado_el(rota) is None


def test_publicar_recursos_escribe_la_fecha_de_la_copia():
    import importlib.util
    from datetime import date
    spec = importlib.util.spec_from_file_location("publicar_recursos", RAIZ / "scripts" / "publicar_recursos.py")
    pr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pr)
    datos, _, _ = pr.convertir({"recursos": [{"id": "a", "nombre": "A"}]}, copiado_el=date(2026, 11, 25))
    assert datos["_meta"]["copiado_el"] == "2026-11-25"
    sin, _, _ = pr.convertir({"recursos": [{"id": "a", "nombre": "A"}]})
    assert "copiado_el" not in sin["_meta"]


# --- la página -----------------------------------------------------------------------------------------------------------

def test_la_pagina_dice_de_donde_salen_los_datos_y_no_los_da_por_verificados(montar):
    cliente, _ = montar()
    r = cliente.get("/ayuda-gratuita")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    plano = _plano(html)
    assert "Información actualizada al 2/10/2026." in plano
    assert not re.search(r"\bverificad[oa]s?\b", plano, re.I), "ninguno se presenta como verificado"
    assert "Defensoría Pública de Artigas" not in plano, "sin elegir se muestra Montevideo"
    artigas = cliente.get("/ayuda-gratuita?departamento=Artigas").get_data(as_text=True)
    assert "Defensoría Pública de Artigas" in _plano(artigas)
    assert '<a href="mailto:defartigas@poderjudicial.gub.uy">' in artigas and '<a href="tel:1907">1907</a> interno 8821' in artigas
    assert 'aria-label="Mapa: ' in artigas or "google.com/maps" in artigas
    assert 'href="https://www.poderjudicial.gub.uy/guia-de-oficinas"' in html
    assert "wold.fder.edu.uy" not in html
    # un solo h1 y los grupos como h2; desde B976 cada grupo plegado, con el h2 como título, y sin índice aparte
    assert html.count("<h1") == 1
    for clave, titulo in textos.AYUDA_GRATUITA_GRUPOS.items():
        assert f'<summary><h2 id="{clave}">{titulo}</h2></summary>' in html
    assert html.count('<details class="grupo-ayuda">') == len(textos.AYUDA_GRATUITA_GRUPOS)
    assert "<details open" not in html and "grupo-ayuda\" open" not in html, "los grupos arrancan plegados"
    assert "<nav aria-labelledby=\"ayuda-indice\"" not in html


def test_b976_los_rotulos_van_sin_negrita(montar):
    """B976 (A2 de B973): «Dirección:», «Teléfono:» y los demás rótulos de cada dato ya no van en negrita (eran 390)."""
    cliente, _ = montar()
    html = cliente.get("/ayuda-gratuita").get_data(as_text=True)
    assert '<span class="rotulo">' in html
    assert not re.search(r"<p><strong>[^<]*:</strong>", html)


def test_sin_directorio_la_pagina_lo_dice_y_manda_a_la_guia(montar, monkeypatch):
    cliente, _ = montar()
    monkeypatch.setattr(recursos, "cargar", lambda *a, **k: None)
    html = cliente.get("/ayuda-gratuita").get_data(as_text=True)
    assert textos.AYUDA_GRATUITA_SIN_DATOS in html
    assert f'href="{textos.AYUDA_GRATUITA_SIN_DATOS_ENLACE[1]}"' in html
    assert "Información actualizada" not in html


def test_sin_fecha_no_inventa_una(montar, monkeypatch):
    cliente, _ = montar()
    monkeypatch.setattr(recursos, "copiado_el", lambda *a, **k: None)
    plano = _plano(cliente.get("/ayuda-gratuita").get_data(as_text=True))
    assert "Información actualizada" not in plano


def test_la_pagina_no_lleva_token_ni_se_indexa(montar):
    """Lista blanca de indexables: una página de datos que nadie nuestro comprobó no se ofrece a los buscadores todavía."""
    cliente, _ = montar()
    html = cliente.get("/ayuda-gratuita").get_data(as_text=True)
    assert "/v/" not in html
    assert "noindex" in html


# --- el enlace desde las páginas -----------------------------------------------------------------------------------------

def test_el_pie_de_la_pagina_del_expediente_enlaza_a_la_ayuda(montar):
    cliente, _ = montar(fila(), [mov("Decreto", "5/2026")])
    html = cliente.get("/v/tok").get_data(as_text=True)
    # B1333: es una pregunta que lleva a la página, sin `noreferrer`, para que pueda volver.
    assert f'<a href="/ayuda-gratuita">{textos.PREGUNTA_SIN_ABOGADO}</a>' in html


def test_las_paginas_con_el_pie_llevan_el_enlace():
    # B1333: la del expediente ya no lleva el párrafo: pregunta y enlaza (test_b1333).
    for nombre in ("edicto",):
        texto = (RAIZ / "web" / "plantillas" / f"{nombre}.html").read_text(encoding="utf-8")
        assert "textos.PIE_PAGINA|parrafos }}\n    {{ textos.PIE_AYUDA_GRATUITA|parrafos }}" in texto, nombre


def test_el_enlace_va_solo_en_los_correos_que_mandan_al_juzgado_y_ningun_telefono_del_directorio():
    """B940 (el responsable, 26/11/2026 22:01, B913 contestada: (A)): el enlace va en los correos de la desaparición y de la reserva
    (y en el del edicto de un expediente seguido, `test_b940_como_llegar`); en ningún otro cuerpo ni asunto, en ningún
    texto de Telegram, y ningún teléfono del directorio entra a un aviso."""
    con_enlace = {textos.DESAPARICION, textos.RESERVA}
    for motivo, valor in textos.CUERPOS_CORREO.items():
        assert ("https://expe.com.uy/ayuda-gratuita" in valor) == (motivo in con_enlace), motivo
    todos = (list(textos.ASUNTOS.items()) + list(textos.CUERPOS.items()) + list(textos.CUERPOS_TELEGRAM.items())
             + [(f"correo {m}", v) for m, v in textos.CUERPOS_CORREO.items()])
    for nombre, valor in todos:
        if not nombre.startswith("correo "):
            assert "ayuda-gratuita" not in valor, nombre
        assert "1907" not in valor and "0800 3337" not in valor, nombre
    # Lo que comparten los dos canales sigue sin el enlace: Telegram no cambia.
    for nombre in ("DEFENSORIA", "RESERVA_QUE_HACER", "INACTIVIDAD_QUE_HACER", "BORRAR_EL_JUICIO_SIGUE", "PIE_PAGINA"):
        assert "ayuda-gratuita" not in getattr(textos, nombre), nombre
