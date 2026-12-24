"""B641 (el responsable, 02/11/2026): la galería de lo que pasa fuera de Telegram (`scripts/galeria.py`) cuenta los correos DESDE EL CÓDIGO.

Un correo nuevo —una llamada nueva a `armar_mensaje(` o `armar_mensaje_simple(` en un archivo de producción— tiene que ponerse acá a propósito, y con él
decidirse cómo lo dibuja la galería o por qué no. Sin este test, el correo que nadie sumó saldría a la gente sin que nadie lo hubiera visto (14.2)."""
import sys

sys.path.insert(0, "scripts")

import galeria  # noqa: E402

# Los archivos de producción que arman correos, y cómo los cubre la galería (el índice dice lo mismo, con los números de línea que salen del código).
DIBUJADOS = {"sender/envio.py", "sender/edictos.py", "sender/recordatorios.py", "sender/confirmar_nombres.py", "web/alta.py"}
INTERNOS_NO_DIBUJADOS = {"alertas.py", "resumen/job.py", "resumen/calendario_vencido.py", "web/contacto.py",
                        "web/app.py"}   # el enlace para entrar de quien solo vigila nombres: texto plano de un párrafo, sin dibujo


def test_cada_archivo_que_arma_correos_esta_declarado_en_la_galeria():
    archivos = {ruta for ruta, _ in galeria._llamadas_en_produccion()}
    assert archivos == DIBUJADOS | INTERNOS_NO_DIBUJADOS, (
        f"hay correos que la galería no declara: {sorted(archivos - DIBUJADOS - INTERNOS_NO_DIBUJADOS)}; "
        f"o declara archivos que ya no arman correos: {sorted((DIBUJADOS | INTERNOS_NO_DIBUJADOS) - archivos)}")


def test_los_motivos_de_aviso_que_dibuja_la_galeria_salen_de_textos_asuntos():
    import textos

    # la galería recorre `textos.ASUNTOS`; si un motivo nuevo no se arma, aparece como «sin dibujar» en el índice y no se pierde
    assert len(textos.ASUNTOS) >= 9
    assert textos.INACTIVIDAD_ARCHIVO in textos.ASUNTOS


def test_ningun_correo_de_la_galeria_lleva_la_advertencia_de_la_citacion():
    """Ningún correo que el sistema arma (los de la galería) repite que una citación está en el texto de la resolución: eso
    se lee al abrirla."""
    armados = [(nombre, estado, m) for nombre, estado, m, _ in galeria.correos() if m is not None]
    assert len(armados) >= 15, len(armados)
    for nombre, estado, m in armados:
        cuerpo = " ".join((m.get_body(preferencelist=("plain",)).get_content() if m.get_body(preferencelist=("plain",)) is not None else "").split())
        html = " ".join((galeria._html_de(m) or "").split())
        assert "te cita a una audiencia" not in cuerpo and "te cita a una audiencia" not in html, (nombre, estado)


def _armados():
    return [(nombre, estado, m) for nombre, estado, m, _ in galeria.correos() if m is not None]


def test_la_galeria_arma_los_correos_con_el_dominio_de_produccion_y_el_logo_existe():
    """B941: con el `https://ej.uy` de los dobles, la galería mostraba enlaces a `ej.uy` bajo una firma `expe.com.uy` y el logo roto.
    En producción el logo y los enlaces salen del mismo `BASE_URL`; la galería tiene que mostrar eso."""
    import re
    from pathlib import Path

    armados = _armados()
    assert len(armados) >= 15, len(armados)
    for nombre, estado, m in armados:
        html = galeria._html_de(m) or ""
        assert "ej.uy" not in html, (nombre, estado)
        if "http" not in m.get_body(preferencelist=("plain",)).get_content():
            continue   # un correo sin ningún enlace no lleva la imagen (B651)
        logos = re.findall(r'<img src="([^"]+)"', html)
        assert logos, (nombre, estado)
        for src in logos:
            assert src.startswith(galeria.BASE_PRODUCCION + "/static/"), (nombre, estado, src)
            assert (Path(galeria.ESTATICOS) / src.rsplit("/static/", 1)[1]).is_file(), src


def test_los_dos_avisos_de_inactividad_de_la_galeria_dicen_la_misma_fecha():
    """B941: la galería armaba el segundo aviso en el lote del primero y mostraba una fecha de baja anterior (08/10 contra 07/11);
    el cálculo real (`fecha_de_baja`, test_envio) da la misma. Cada par primero/segundo de la galería anuncia una sola fecha."""
    import re
    import textos

    armados = _armados()
    for asunto in {textos.ASUNTOS[textos.INACTIVIDAD], textos.ASUNTOS[textos.INACTIVIDAD_ARCHIVO]}:
        fechas = {}
        for nombre, estado, m in armados:
            if nombre == f"Aviso: {asunto}":
                plano = m.get_body(preferencelist=("plain",)).get_content()
                fechas.setdefault(estado, []).extend(re.findall(r"el (\d{2}/\d{2}/\d{4}) dejamos de seguirlo", plano))
        assert {"primer aviso", "segundo aviso"} <= set(fechas), fechas
        assert fechas["primer aviso"] and set(fechas["primer aviso"]) == set(fechas["segundo aviso"]), fechas


def test_B445_los_correos_se_vuelcan_a_cada_ancho_pedido_en_claro_y_oscuro(tmp_path):
    """B445 pide cada correo a 375 y 600 px, claro y oscuro: el viewport y el nombre del archivo salen del ancho pedido, no de `ANCHO_CORREO`."""
    from email.message import EmailMessage

    pedidos = []

    class Pagina:
        def set_content(self, html):
            pass

        def evaluate(self, js):
            return True

        def screenshot(self, path, **k):
            pedidos[-1]["archivo"] = path

    class Contexto:
        def route(self, *a):
            pass

        def new_page(self):
            return Pagina()

        def close(self):
            pass

    class Navegador:
        def new_context(self, viewport, color_scheme):
            pedidos.append({"ancho": viewport["width"], "tema": color_scheme})
            return Contexto()

    m = EmailMessage()
    m["Subject"] = "Asunto inventado"
    m.set_content("texto")
    m.add_alternative("<html><body>texto</body></html>", subtype="html")
    hechos = galeria._imagenes_correos(Navegador(), tmp_path, [("Un correo", "un estado", m, None)], (375, 600))
    assert [(p["ancho"], p["tema"]) for p in pedidos] == [(375, "light"), (375, "dark"), (600, "light"), (600, "dark")]
    assert [a.rsplit("-", 2)[-2:] for a in hechos[0][2]] == [["375", "claro.jpg"], ["375", "oscuro.jpg"], ["600", "claro.jpg"], ["600", "oscuro.jpg"]]
