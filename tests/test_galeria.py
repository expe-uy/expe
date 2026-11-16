"""B641 (el responsable, 02/11/2026): la galería de lo que pasa fuera de Telegram (`scripts/galeria.py`) cuenta los correos DESDE EL CÓDIGO.

Un correo nuevo —una llamada nueva a `armar_mensaje(` o `armar_mensaje_simple(` en un archivo de producción— tiene que ponerse acá a propósito, y con él
decidirse cómo lo dibuja la galería o por qué no. Sin este test, el correo que nadie sumó saldría a la gente sin que nadie lo hubiera visto (14.2)."""
import sys

sys.path.insert(0, "scripts")

import galeria  # noqa: E402

# Los archivos de producción que arman correos, y cómo los cubre la galería (el índice dice lo mismo, con los números de línea que salen del código).
DIBUJADOS = {"sender/envio.py", "sender/edictos.py", "sender/recordatorios.py", "web/alta.py"}
INTERNOS_NO_DIBUJADOS = {"alertas.py", "resumen/job.py", "resumen/calendario_vencido.py", "web/contacto.py"}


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
