"""
El archivo de publicaciones de edictos (R8, decisión 2): lo que no toca la base.

Lo que decide sobre `edictos_dias` (qué se baja, los reintentos, la rotación de
filas, el número correlativo, el llenado anotado) corre contra Postgres en
`tests/test_integracion.py`: es SQL, y los dobles no alcanzan (sección 14.3).
No sale nada a la red: la sesión es falsa.
"""

import io
import json
from datetime import date, datetime, timedelta

import pytest

import archivo_edictos as ae
import metricas
import politicas
from tests import dobles


def pdf_valido():
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=100, height=100)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


class Resp:
    def __init__(self, status=200, text="", content=b"", headers=None):
        self.status_code, self.text, self.content = status, text, content
        self.headers = headers or {}

    def json(self):
        return json.loads(self.text)


PAGINA = ("<input type='hidden' name='GXState' value='"
          '{"AJAX_SECURITY_TOKEN":"t","GX_AUTH_FRONTEND.VERPUBLICACIONES":"a"}'
          "'/>")


class Sesion:
    """El Poder Judicial falso: la página, el evento por fecha y el PDF."""

    def __init__(self, evento=None, pdf=None, pagina=PAGINA):
        self.evento, self.pdf, self.pagina = evento, pdf, pagina
        self.pedidos = []

    def get(self, url, **kw):
        self.pedidos.append(("get", url))
        if url.startswith(ae.URL_PDF):
            return self.pdf
        return Resp(text=self.pagina)

    def post(self, url, data=None, headers=None, **kw):
        self.pedidos.append(("post", url, json.loads(data), headers))
        return self.evento


CON_PDF = Resp(text=json.dumps({"gxProps": [{"x": "getPDFCEVU.php?id=abc123"}]}))
SIN_PDF = Resp(text=json.dumps({"gxProps": []}))


def cliente(sesion):
    return ae.Cliente(sesion, dormir=lambda s: None)


def test_una_publicacion_leida_trae_el_numero_y_los_bytes():
    datos = pdf_valido()
    s = Sesion(CON_PDF, Resp(content=datos,
                             headers={"Content-Disposition": "inline; filename=Publicacion_1133.pdf"}))
    assert cliente(s).publicacion(date(2099, 1, 5)) == (ae.LEIDA, 1133, datos)
    _, url, cuerpo, enc = s.pedidos[1]
    assert cuerpo["parms"] == ["2099/01/05 00:00:00"]
    assert cuerpo["events"] == ["VFECHAFILTRO.ISVALID"]
    assert enc["X-GXAUTH-TOKEN"] == "a", "sin este encabezado el evento no anda (sección 2)"
    assert s.pedidos[2] == ("get", ae.URL_PDF + "abc123")


def test_sin_enlace_en_una_respuesta_reconocida_es_sin_publicacion():
    assert cliente(Sesion(SIN_PDF)).publicacion(date(2099, 1, 5))[0] == ae.SIN_PUBLICACION


@pytest.mark.parametrize("evento", [
    Resp(status=401, text=""),
    Resp(text="<html>error</html>"),
    Resp(text=json.dumps(["no", "es", "lo", "esperado"])),
], ids=["error", "html con 200", "json desconocido"])
def test_una_respuesta_que_no_se_reconoce_nunca_es_sin_publicacion(evento):
    """Una página de error con 200 no trae el enlace, y tomarla por "no hubo"
    taparía el hueco (sección 14.1)."""
    assert cliente(Sesion(evento)).publicacion(date(2099, 1, 5))[0] == ae.NO_LEIDA


def test_un_pdf_que_no_es_pdf_no_se_da_por_leido():
    s = Sesion(CON_PDF, Resp(content=b"<html>error</html>"))
    assert cliente(s).publicacion(date(2099, 1, 5))[0] == ae.NO_LEIDA


def test_sin_estado_en_la_pagina_no_se_manda_el_evento():
    s = Sesion(CON_PDF, pagina="<html></html>")
    assert cliente(s).publicacion(date(2099, 1, 5))[0] == ae.NO_LEIDA
    assert [p[0] for p in s.pedidos] == ["get"]


def test_una_excepcion_de_red_no_sale_y_no_trae_la_url():
    class Rota(Sesion):
        def get(self, url, **kw):
            raise ConnectionError("https://secreto/ruta")
    assert cliente(Rota()).publicacion(date(2099, 1, 5)) == (ae.NO_LEIDA, None, None)


def test_un_pdf_que_no_abre_no_se_puede_abrir():
    assert ae.se_puede_abrir(pdf_valido())
    assert not ae.se_puede_abrir(b"%PDF-1.4 roto")


def test_estado_del_archivo_cuenta_solo_las_publicaciones(tmp_path):
    (tmp_path / "2099-01-05.pdf").write_bytes(b"x" * 10)
    (tmp_path / "2099-01-07.pdf").write_bytes(b"x" * 5)
    (tmp_path / "otra-cosa.txt").write_bytes(b"x" * 100)
    (tmp_path / "2099-01-08.pdf.tmp").write_bytes(b"x" * 100)
    assert ae.estado_archivo(tmp_path) == {
        "publicaciones": 2, "bytes": 15,
        "mas_vieja": date(2099, 1, 5), "mas_nueva": date(2099, 1, 7)}


def test_sin_carpeta_el_archivo_esta_vacio_y_no_falla(tmp_path):
    assert ae.estado_archivo(tmp_path / "no-existe")["publicaciones"] == 0


def test_guardar_escribe_de_una_vez_y_solo_para_el_proceso(tmp_path):
    ae._guardar(tmp_path / "e", date(2099, 1, 5), b"%PDF")
    p = tmp_path / "e" / "2099-01-05.pdf"
    assert p.read_bytes() == b"%PDF"
    assert p.stat().st_mode & 0o777 == 0o600
    assert not list((tmp_path / "e").glob("*.tmp"))


def test_rotar_borra_los_archivos_viejos_y_deja_los_de_la_ventana(tmp_path):
    for d in ("2099-01-01", "2099-01-02", "2099-01-03"):
        (tmp_path / f"{d}.pdf").write_bytes(b"x")
    (tmp_path / "nota.txt").write_bytes(b"x")
    conn = dobles.ConexionFalsa()
    assert ae.rotar(conn, tmp_path, date(2099, 1, 2)) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2099-01-02.pdf", "2099-01-03.pdf", "nota.txt"]
    assert any("delete from edictos_dias" in sql for sql, _ in conn.ejecutado), \
        "la rotación borra también las filas, en la misma corrida"


def test_la_rotacion_se_lleva_el_precomputado_con_su_pdf(tmp_path):
    """Los tres archivos de una publicación se van juntos (26/09/2026).

    SI EL `.pre` SOBREVIVIERA A SU PDF, la búsqueda seguiría encontrando entradas
    de una publicación que el archivo ya no tiene, y **la página del resultado no
    podría mostrarlas**: quedaría prometiendo algo que no está. Y al revés, si se
    fuera antes, la búsqueda volvería a tardar 73 s sin que nada lo dijera.
    """
    for d in ("2099-01-01", "2099-01-03"):
        for ext in ("pdf", "txt", "pre"):
            (tmp_path / f"{d}.{ext}").write_bytes(b"x")
    conn = dobles.ConexionFalsa()
    # Cuenta publicaciones y no archivos: el `.txt` y el `.pre` no se cuentan.
    assert ae.rotar(conn, tmp_path, date(2099, 1, 2)) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "2099-01-03.pdf", "2099-01-03.pre", "2099-01-03.txt"]


def test_el_precomputado_se_escribe_con_el_texto_y_sale_de_las_mismas_paginas(tmp_path):
    """El `.pre` se genera en la misma corrida que el `.txt`, de las mismas
    páginas: releer el `.txt` para armarlo permitiría dos versiones (14.4).

    SE EJERCE EL EFECTO: se guarda y se vuelve a leer con el lector de verdad,
    y las entradas que salen son las que tiene la publicación.
    """
    import edictos
    fecha = date(2099, 5, 4)
    paginas = [(0, "JUZGADO DE EJEMPLO\nINVENTADO EJEMPLO, MARIA (IUE 999-99999/2099)\n"
                   "Emplazase a quien corresponda. Edicto Nro. 5 - Aviso Nro. 9")]
    ae._escribir(ae.ruta_texto(tmp_path, fecha), edictos.texto_guardable(paginas))
    ae._escribir(ae.ruta_precomputado(tmp_path, fecha),
                 edictos.guardar_precomputado(edictos.entradas_de_paginas(paginas)))
    assert ae.ruta_precomputado(tmp_path, fecha).exists()
    con = ae.ruta_precomputado(tmp_path, fecha).read_text(encoding="utf-8")
    vuelta = list(edictos.leer_precomputado(con.split("\n")))
    assert [e.edicto for e in vuelta] == [
        e.edicto for e in edictos.entradas_de_paginas(paginas)]
    assert vuelta and vuelta[0].pagina_desde == 0, "las páginas salen de donde se saben"


def test_hoy_sin_publicacion_no_se_registra(tmp_path):
    """Puede no haber salido todavía: el día se cierra mañana.

    LO QUE SÍ QUEDA ES EL PEDIDO (15/09/2026): preguntamos igual, así que la
    cuenta de lo que le pedimos al Poder Judicial lo tiene que decir aunque el
    día no se registre. El caso viejo se conserva con la expectativa nueva
    (sección 14.3).
    """
    conn = dobles.ConexionFalsa()
    hoy = date(2099, 1, 5)
    assert ae.bajar_dia(conn, cliente(Sesion(SIN_PDF)), tmp_path, hoy, hoy) is None
    assert not [sql for sql, _ in conn.ejecutado if "edictos_dias" in sql]
    assert (metricas.PEDIDOS_PJ, hoy) in conn.contados


@pytest.mark.parametrize("ahora, adentro", [
    (datetime(2099, 1, 5, 7, 59), False),     # lunes, antes
    (datetime(2099, 1, 5, 8, 0), True),
    (datetime(2099, 1, 5, 18, 59), True),
    (datetime(2099, 1, 5, 19, 0), False),
    (datetime(2099, 1, 10, 12, 0), False),    # sábado
])
def test_la_franja_judicial(ahora, adentro):
    assert ae.en_horario_judicial(ahora) is adentro


def test_con_la_ventana_sin_fijar_no_corre_nada(monkeypatch, capsys):
    """Guardar publicaciones por un plazo que nadie decidió es justo lo que no
    se hace (R8, decisión 2)."""
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://no-se-usa/x")
    for accion in ("bajar", "llenar"):
        assert ae.main([accion]) == 2
    assert "no está fijada" in capsys.readouterr().err


def test_el_llenado_no_corre_en_horario_judicial(monkeypatch, capsys):
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", True)
    monkeypatch.setenv("DATABASE_URL", "postgresql://no-se-usa/x")
    monkeypatch.setattr(ae, "en_horario_judicial", lambda ahora: True)
    assert ae.main(["llenar"]) == 2
    assert "horario judicial" in capsys.readouterr().err


def test_las_dos_ventanas_se_dicen_en_meses_y_los_dias_salen_de_ahi():
    """Doce y seis, partidas el 26/09/2026. Los textos dicen "los últimos doce
    meses" o "seis" y los días corridos se derivan: no son cuatro números que
    alguien tenga que mantener iguales (sección 14.4)."""
    import textos
    assert politicas.DIAS_ARCHIVO_EDICTOS == politicas.MESES_ARCHIVO_EDICTOS * 365 // 12
    assert politicas.DIAS_NOMBRE_EDICTOS == politicas.MESES_NOMBRE_EDICTOS * 365 // 12
    for texto in (textos.EDICTOS_BUSQUEDA_HACIA_ATRAS,
                  dict(textos.FAQ_CON_EDICTOS)["Si aparece un edicto en la búsqueda, ¿significa que todavía estoy a tiempo?"],
                  dict(textos.FAQ_CON_EDICTOS)["¿Cómo funcionan la búsqueda y la vigilancia de edictos?"]):
        assert f"{politicas.DIAS_ARCHIVO_EDICTOS} días" not in texto
        assert f"{politicas.DIAS_NOMBRE_EDICTOS} días" not in texto


def test_el_archivo_nunca_guarda_menos_de_lo_que_la_busqueda_mira():
    """Una búsqueda por nombre lee del archivo: si el archivo guardara menos que
    su ventana, le faltarían publicaciones SIEMPRE y nada lo diría (14.1)."""
    assert politicas.MESES_ARCHIVO_EDICTOS >= politicas.MESES_NOMBRE_EDICTOS


def test_la_ventana_de_nombre_es_la_del_archivo():
    """13/10/2026, decisión del responsable (R8): UNA SOLA constante. La de nombre
    deriva de la del archivo, así que no pueden separarse sin que alguien lo
    escriba en `politicas.py` y rompa esto."""
    assert politicas.MESES_NOMBRE_PRODUCCION == politicas.MESES_ARCHIVO_PRODUCCION
    assert politicas.MESES_NOMBRE_PRODUCCION == 12
    assert politicas.DIAS_NOMBRE_EDICTOS == politicas.DIAS_ARCHIVO_EDICTOS


def test_el_reparto_de_los_textos_entre_las_dos_ventanas():
    """QUÉ VENTANA NOMBRA CADA TEXTO (26/09/2026, reparto del responsable):
    «guardamos» habla del archivo, «buscamos» habla de la ventana de nombre.

    Lo que esto evita es que alguien, al mover una de las dos, arrastre textos
    de la otra: los dos números conviven en pantalla y son plausibles los dos.
    """
    import textos
    faq = dict(textos.FAQ_CON_EDICTOS)
    archivo_dice = textos.meses_en_palabras(politicas.MESES_ARCHIVO_EDICTOS)
    # LA VENTANA DE NOMBRE SE PUEDE DECIR EN MESES O EN DÍAS, y las dos formas
    # salen de la misma política: el responsable pasó dos textos a días en la
    # revisión del 27/09/2026. **Lo que este test cuida es CUÁL ventana nombra
    # cada texto, no en qué unidad**: exigir «seis meses» hacía que un cambio de
    # unidad se leyera como un texto arrastrado de la otra ventana.
    # B906: con doce meses la ventana se dice «del último año» (`textos.de_la_ventana`).
    nombre_dice = (textos.meses_en_palabras(politicas.MESES_NOMBRE_EDICTOS),
                   textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS),
                   f"{politicas.DIAS_NOMBRE_EDICTOS} días")
    # B397 (18/10/2026): LA FAQ REVISADA YA NO DICE QUÉ GUARDAMOS DEL ARCHIVO
    # («Guardamos las publicaciones de los últimos doce meses, tal como las sube
    # el Poder Judicial, y su texto»): «¿Qué hacen con el nombre que ingreso…?»
    # habla del nombre y no del archivo. Lo que sigue exigiéndose es que la FAQ
    # no nombre la ventana del archivo como si fuera la de la búsqueda, y que
    # las que hablan de buscar nombren la de nombre.
    for pregunta, respuesta in faq.items():
        if "publicaciones de los últimos" in " ".join(respuesta.split()):
            assert any(d in " ".join(respuesta.split()) for d in nombre_dice), pregunta
    # B270 (10/10/2026): el texto de la espera de la búsqueda es el del
    # responsable y NO nombra ningún período («esas publicaciones»). Lo que se
    # exige entonces es que no nombre la ventana EQUIVOCADA.
    sin_periodo = " ".join(textos.BUSCAR_EDICTOS_PEDIDA_SIN_ARCHIVO.split())
    assert archivo_dice not in sin_periodo, "no puede nombrar la del archivo"
    for texto in (textos.EDICTOS_BUSQUEDA_HACIA_ATRAS,
                  textos.BUSCAR_EDICTOS_CONFIRMAR,
                  textos.EDICTOS_ACTIVADO_SIN_ARCHIVO,
                  textos.EDICTOS_ACTIVADO_DEMORADO,
                  faq["¿Cómo funcionan la búsqueda y la vigilancia de edictos?"],
                  faq["Si aparece un edicto en la búsqueda, ¿significa que todavía estoy a tiempo?"]):
        plano = " ".join(texto.split())
        assert any(x in plano for x in nombre_dice), "lo que buscamos es la de nombre"


def test_la_busqueda_por_nombre_no_espera_al_archivo_entero(tmp_path):
    """La ventana va como parámetro (26/09/2026). Con una ventana más corta que la
    del archivo cubierta, la búsqueda corre aunque al archivo le falten meses: sin
    el parámetro quedaría esperando, y nadie vería por qué. Desde el 13/10/2026 la
    de nombre es la del archivo, así que el caso se arma con una más corta a
    propósito: es lo que prueba que el parámetro se respeta."""
    import archivo_edictos
    hoy = date(2026, 9, 26)
    corta = 182
    desde = archivo_edictos.inicio_ventana(hoy, corta)
    dias = {desde + timedelta(days=i): {"estado": archivo_edictos.LEIDA}
            for i in range((hoy - desde).days)}
    assert archivo_edictos.ventana_cubierta(dias, hoy, corta)
    assert not archivo_edictos.ventana_cubierta(dias, hoy)


def test_una_fila_leida_sin_su_pdf_en_disco_se_reporta(tmp_path):
    """B181, 20/09/2026. La contabilidad del archivo y el archivo mismo se leían
    por separado y nunca se comparaban: en la base de prueba había 21 días
    «leída» con su número y su tamaño y `local/edictos/` no existía. Los PDF
    estaban en el scratchpad de una sesión, o sea que el llenado corrió con
    `EDICTOS_ARCHIVO` apuntando a una carpeta temporal mientras las filas
    quedaban en la base, que es permanente.

    LAS DOS DIRECCIONES: el día que SÍ tiene su PDF no se reporta. Si la
    función devolviera todas las filas, la alerta saldría siempre y dejaría de
    leerse.

    LO QUE NO CUBRE: que la consulta filtre bien por estado y por ventana, que
    es SQL y lo ejerce la base (14.3, los dobles no alcanzan para el SQL).
    """
    class ConFilas(dobles.ConexionFalsa):
        """Devuelve dos días «leída»; el disco decide cuál falta."""

        def execute(self, sql, params=None):
            cur = super().execute(sql, params)
            if "edictos_dias" in sql:
                cur.fetchall = lambda: [(date(2099, 1, 1),), (date(2099, 1, 2),)]
            return cur

    (tmp_path / "2099-01-02.pdf").write_bytes(b"%PDF-1.4")
    faltan = ae.leidas_sin_archivo(ConFilas(), date(2099, 1, 3), tmp_path)
    assert faltan == [date(2099, 1, 1)], "solo el día cuyo PDF no está"


def test_la_ventana_cubierta_exige_cada_dia_hasta_anteayer():
    """B180 (c), 20/09/2026. La cuenta vivía adentro de `tanda_edictos.correr` y
    ahora la miran dos: la tanda, para no gastar un rastreo sobre un archivo a
    medio llenar, y el bot, para decírselo en el momento a quien activa.

    LAS TRES DIRECCIONES: con todos los días está cubierta; con uno del medio
    sin estado, no; y ayer sin estado NO la descubre, porque la bajada no
    registra un día sin publicación hasta que termina.
    """
    hoy = date(2099, 6, 1)
    desde = ae.inicio_ventana(hoy)
    todos = {desde + timedelta(days=i): {} for i in range((hoy - desde).days + 1)}
    assert ae.ventana_cubierta(todos, hoy)
    assert ae.ventana_cubierta({d: v for d, v in todos.items()
                                if d < hoy - timedelta(days=1)}, hoy), "ayer no decide"
    sin_uno = dict(todos)
    del sin_uno[desde + timedelta(days=30)]
    assert not ae.ventana_cubierta(sin_uno, hoy)
    assert not ae.ventana_cubierta({}, hoy)


def test_la_bajada_cuenta_los_titulos_que_no_conocemos(tmp_path, monkeypatch):
    """B237 (4): con un título nuevo, ese grupo sale sin tipo, y el resumen lo
    dice. Se mira al bajar la publicación, una vez."""
    import edictos
    conn = dobles.ConexionFalsa()
    hoy = date(2099, 1, 5)

    class Cliente:
        pedidos = 0

        def publicacion(self, fecha):
            return ae.LEIDA, None, b"%PDF"
    monkeypatch.setattr(ae, "se_puede_abrir", lambda d: True)
    monkeypatch.setattr(edictos, "titulos_desconocidos", lambda d: 1)
    ae.bajar_dia(conn, Cliente(), tmp_path, hoy, hoy)
    assert any(c[0] == metricas.EDICTOS_TITULOS_DESCONOCIDOS for c in conn.contados)


def test_B596_H16_un_pdf_que_no_se_puede_leer_para_los_titulos_cuenta_la_lectura_fallida_y_no_dice_todos_conocidos(tmp_path, monkeypatch):
    """`titulos_desconocidos` devuelve None si el PDF no se leyó (antes 0, que es lo mismo que «todos conocidos»): la bajada lo cuenta como lectura fallida y no como títulos desconocidos."""
    import edictos
    conn = dobles.ConexionFalsa()
    hoy = date(2099, 1, 5)

    class Cliente:
        pedidos = 0

        def publicacion(self, fecha):
            return ae.LEIDA, None, b"%PDF"
    monkeypatch.setattr(ae, "se_puede_abrir", lambda d: True)
    monkeypatch.setattr(edictos, "titulos_desconocidos", lambda d: None)
    ae.bajar_dia(conn, Cliente(), tmp_path, hoy, hoy)
    contadas = [c[0] for c in conn.contados]
    assert metricas.EDICTOS_LECTURA_FALLIDA in contadas
    assert metricas.EDICTOS_TITULOS_DESCONOCIDOS not in contadas


def test_la_bajada_cuenta_las_entradas_sin_corte_de_firma(tmp_path, monkeypatch):
    """B8: una entrada sin corte no muestra su texto en la página, y al buscarla
    se mira también la firma (B250). Si la proporción se mueve, cambió la forma
    de las firmas del Poder Judicial."""
    import edictos
    conn = dobles.ConexionFalsa()
    hoy = date(2099, 1, 5)
    con_firma = "Cítase. Montevideo, 1 de enero de 2099.\nANA INVENTADO, Actuario.\n"
    lista = edictos.entradas(
        con_firma + "Edicto Nro. 1 - Aviso Nro. 1\n"
        "Cítase sin fecha ni firma. Edicto Nro. 2 - Aviso Nro. 2\n")

    class Cliente:
        pedidos = 0

        def publicacion(self, fecha):
            return ae.LEIDA, 7, b"%PDF"

    monkeypatch.setattr(ae, "se_puede_abrir", lambda d: True)
    monkeypatch.setattr(edictos, "titulos_desconocidos", lambda d: 0)
    monkeypatch.setattr(edictos, "entradas_de_pdf", lambda d: lista)
    ae.bajar_dia(conn, Cliente(), tmp_path, hoy, hoy)
    contadas = {p[1]: p[2] for sql, p in conn.ejecutado
                if "metricas_diarias" in sql and p and len(p) == 3}
    assert contadas.get(metricas.EDICTOS_ENTRADAS) == 2
    assert contadas.get(metricas.EDICTOS_SIN_CORTE_FIRMA) == 1


def test_una_publicacion_que_no_se_puede_leer_no_frena_la_bajada(tmp_path, monkeypatch):
    """La publicación ya quedó guardada: lo único que se pierde es la cuenta de
    ese día, y queda en el log."""
    import edictos
    conn = dobles.ConexionFalsa()
    hoy = date(2099, 1, 5)

    class Cliente:
        pedidos = 0

        def publicacion(self, fecha):
            return ae.LEIDA, 7, b"%PDF"

    monkeypatch.setattr(ae, "se_puede_abrir", lambda d: True)
    monkeypatch.setattr(edictos, "titulos_desconocidos", lambda d: 0)
    def revienta(d):
        raise ValueError("no se puede leer")
    monkeypatch.setattr(edictos, "entradas_de_pdf", revienta)
    assert ae.bajar_dia(conn, Cliente(), tmp_path, hoy, hoy) == ae.LEIDA


def test_la_bajada_guarda_el_texto_al_lado_del_pdf(tmp_path, monkeypatch):
    """B258 (24/09/2026, decisión del responsable): extraer el texto era casi
    todo lo que tardaba una búsqueda, y se rehacía en cada una. Guardado, la
    búsqueda lee texto. Lo que sigue prohibido es el índice POR NOMBRE."""
    import edictos
    conn = dobles.ConexionFalsa()
    hoy = date(2099, 1, 5)
    monkeypatch.setattr(edictos, "paginas_de_pdf", lambda d: [(0, "una"), (1, "dos")])
    monkeypatch.setattr(edictos, "titulos_desconocidos", lambda d: 0)
    monkeypatch.setattr(edictos, "entradas_de_pdf", lambda d: [])
    monkeypatch.setattr(ae, "se_puede_abrir", lambda d: True)

    class Cliente:
        pedidos = 0

        def publicacion(self, fecha):
            return ae.LEIDA, 7, b"%PDF"

    # POR EL CAMINO DE LA BAJADA, no llamando a `guardar_texto` de una: lo que
    # se verifica es que la bajada lo haga, y un test que llama a la función
    # directo pasa igual aunque la bajada deje de llamarla.
    ae.bajar_dia(conn, Cliente(), tmp_path, hoy, hoy)
    guardado = ae.ruta_texto(tmp_path, hoy)
    assert guardado.exists() and guardado.read_text() == "una\fdos"
    assert oct(guardado.stat().st_mode)[-3:] == "600", "legible solo por el proceso"


def test_si_no_se_puede_extraer_no_se_guarda_texto_y_la_busqueda_lee_el_pdf(tmp_path, monkeypatch):
    import edictos

    def revienta(d):
        raise ValueError("no se puede")

    monkeypatch.setattr(edictos, "paginas_de_pdf", revienta)
    assert ae.guardar_texto(tmp_path, date(2099, 1, 5), b"%PDF") is False
    assert not ae.ruta_texto(tmp_path, date(2099, 1, 5)).exists()


def test_la_rotacion_borra_el_texto_con_su_pdf_y_cuenta_publicaciones(tmp_path):
    """El texto se va con el PDF: si quedara, el archivo diría que la
    publicación no está y sus nombres seguirían en disco. Y el número que el
    resumen muestra son PUBLICACIONES, no archivos."""
    vieja, nueva = date(2099, 1, 1), date(2099, 2, 1)
    for f in (vieja, nueva):
        ae.ruta(tmp_path, f).write_bytes(b"%PDF")
        ae.ruta_texto(tmp_path, f).write_text("texto")
    conn = dobles.ConexionFalsa()
    assert ae.rotar(conn, tmp_path, date(2099, 1, 15)) == 1
    assert not ae.ruta(tmp_path, vieja).exists()
    assert not ae.ruta_texto(tmp_path, vieja).exists()
    assert ae.ruta(tmp_path, nueva).exists() and ae.ruta_texto(tmp_path, nueva).exists()


def test_el_indice_por_iue_se_escribe_y_se_va_con_su_publicacion(tmp_path):
    """LAS CUATRO GARANTÍAS SE HEREDAN (B280): lo escribe la misma corrida que el
    precomputado, de la misma lista, y la rotación se lleva los cuatro archivos.
    Un índice que sobreviviera a su publicación diría que hay un edicto de esa
    IUE en una publicación que ya no está."""
    import archivo_edictos as ae
    fecha = date(2026, 9, 25)
    assert ae.ruta_indice_iue(tmp_path, fecha).name == "2026-09-25.iue"
    ae.ruta_texto(tmp_path, fecha).write_text("x", encoding="utf-8")
    ae.ruta_precomputado(tmp_path, fecha).write_text("x", encoding="utf-8")
    ae.ruta_indice_iue(tmp_path, fecha).write_text("x", encoding="utf-8")
    ae.ruta(tmp_path, fecha).write_bytes(b"%PDF")
    for p in tmp_path.iterdir():
        assert ae._ARCHIVO.match(p.name), f"{p.name} no lo reconoce la rotación"


def test_el_resumen_cuenta_publicaciones_y_no_archivos(tmp_path):
    """UNA PUBLICACIÓN SON CUATRO ARCHIVOS, y el resumen venía diciendo el
    cuádruple sin que nada fallara: un número que se ve preciso y con el que se
    decide (14.5)."""
    import archivo_edictos as ae
    for dia in (24, 25):
        fecha = date(2026, 9, dia)
        ae.ruta(tmp_path, fecha).write_bytes(b"%PDF")
        ae.ruta_texto(tmp_path, fecha).write_text("x", encoding="utf-8")
        ae.ruta_precomputado(tmp_path, fecha).write_text("x", encoding="utf-8")
        ae.ruta_indice_iue(tmp_path, fecha).write_text("x", encoding="utf-8")
    estado = ae.estado_archivo(tmp_path)
    assert estado["publicaciones"] == 2, "cuenta publicaciones, no archivos"
    assert estado["mas_vieja"] == date(2026, 9, 24)
    assert estado["mas_nueva"] == date(2026, 9, 25)
