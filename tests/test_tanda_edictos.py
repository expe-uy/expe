"""
La tanda de edictos (R8, decisión 2): qué días necesita cada persona, y los
controles antes de arrancar. Lo que escribe en la base corre contra Postgres en
`tests/test_integracion.py`.
"""

from datetime import date, datetime, timedelta
import pathlib
import re

import pytest

from bot import repositorio as bot_repo
import edictos
import politicas
from tests import dobles
import tanda_edictos as tanda

HOY = date(2099, 1, 20)
DESDE = date(2099, 1, 10)
DIAS = {date(2099, 1, 12): {"estado": "leida", "numero": 101, "intentos": 0},
        date(2099, 1, 13): {"estado": "no_leida", "numero": None, "intentos": 1},
        date(2099, 1, 14): {"estado": "sin_publicacion", "numero": None, "intentos": 0},
        date(2099, 1, 15): {"estado": "leida", "numero": 102, "intentos": 0}}


def seg(**cambios):
    base = dict(rastreo_pedido_at=None, rastreo_hecho_at=None, nombre_desde=None,
                ultima_publicacion_leida=None, dias_por_releer=[])
    base.update(cambios)
    return base


def test_el_rastreo_pendiente_lee_todas_las_leidas_de_la_ventana():
    rastreo, a_leer, sin_leer = tanda._plan(seg(rastreo_pedido_at=datetime(2099, 1, 19)),
                                            DIAS, DESDE, HOY)
    assert rastreo and a_leer == {date(2099, 1, 12), date(2099, 1, 15)}
    assert sin_leer == {date(2099, 1, 13)}, "sin publicación no es un hueco"


def test_con_el_nombre_cambiado_el_rastreo_mira_desde_ese_dia():
    _, a_leer, sin_leer = tanda._plan(seg(rastreo_pedido_at=datetime(2099, 1, 19),
                                          nombre_desde=date(2099, 1, 14)), DIAS, DESDE, HOY)
    assert a_leer == {date(2099, 1, 15)} and sin_leer == set()


def test_hacia_adelante_solo_lo_posterior_a_la_ultima_leida():
    _, a_leer, _ = tanda._plan(seg(rastreo_hecho_at=datetime(2099, 1, 11, tzinfo=politicas.TZ),
                                   ultima_publicacion_leida=101), DIAS, DESDE, HOY)
    assert a_leer == {date(2099, 1, 15)}


def test_un_dia_por_releer_que_ya_se_leyo_entra_aunque_su_numero_sea_viejo():
    dias = {**DIAS, date(2099, 1, 13): {"estado": "leida", "numero": 100, "intentos": 1}}
    _, a_leer, sin_leer = tanda._plan(
        seg(rastreo_hecho_at=datetime(2099, 1, 11, tzinfo=politicas.TZ),
            ultima_publicacion_leida=102, dias_por_releer=[date(2099, 1, 13)]), dias, DESDE, HOY)
    assert a_leer == {date(2099, 1, 13)} and sin_leer == set()


def test_un_dia_por_releer_fuera_de_la_ventana_se_olvida():
    _, _, sin_leer = tanda._plan(seg(rastreo_hecho_at=datetime(2099, 1, 11, tzinfo=politicas.TZ),
                                     dias_por_releer=[date(2099, 1, 2)]), DIAS, DESDE, HOY)
    assert date(2099, 1, 2) not in sin_leer


def test_sin_rastreo_mira_desde_que_se_activo():
    _, a_leer, _ = tanda._plan(seg(nombre_desde=date(2099, 1, 15)), DIAS, DESDE, HOY)
    assert a_leer == {date(2099, 1, 15)}


@pytest.mark.parametrize("activo, ventana", [(False, True), (True, False), (False, False)])
def test_no_corre_con_el_seguimiento_apagado_o_la_ventana_sin_fijar(monkeypatch, activo, ventana):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", activo)
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", ventana)
    monkeypatch.setenv("DATABASE_URL", "postgresql://no-se-usa/x")
    assert tanda.main([]) == 2


def test_no_corre_en_horario_judicial(monkeypatch):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", True)
    monkeypatch.setenv("DATABASE_URL", "postgresql://no-se-usa/x")
    monkeypatch.setattr(tanda.archivo, "en_horario_judicial", lambda ahora: True)
    assert tanda.main([]) == 2


def test_la_busqueda_al_pedirla_corre_en_horario_judicial(monkeypatch):
    """B208: no le pide nada al Poder Judicial, así que la guarda del horario,
    que es de la bajada, no la frena. La tanda entera sí sigue frenada."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", True)
    monkeypatch.setenv("DATABASE_URL", "postgresql://no-se-usa/x")
    monkeypatch.setattr(tanda.archivo, "en_horario_judicial", lambda ahora: True)
    llamadas = []
    monkeypatch.setattr(tanda, "buscar_pedidas", lambda dsn: llamadas.append(dsn) or 0)
    assert tanda.main(["--solo-rastreos"]) == 0
    assert llamadas == ["postgresql://no-se-usa/x"]


def test_la_busqueda_al_pedirla_con_el_seguimiento_apagado_sale_bien_y_no_hace_nada(
        monkeypatch):
    """Corre cada minuto: un código de error cada minuto es un timer que queda
    `failed` y que nadie mira, que es lo que pasó con la corrida de la noche."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", True)
    monkeypatch.setenv("DATABASE_URL", "postgresql://no-se-usa/x")
    monkeypatch.setattr(tanda, "buscar_pedidas", lambda dsn: pytest.fail("no corre"))
    assert tanda.main(["--solo-rastreos"]) == 0


def test_la_busqueda_al_pedirla_y_la_bajada_no_van_juntas():
    with pytest.raises(SystemExit):
        tanda.main(["--solo-rastreos", "--con-bajada"])


def test_un_archivo_que_falta_se_lee_como_no_leido(tmp_path):
    assert tanda.leer_del_archivo(tmp_path)(date(2099, 1, 5)) is None


def test_el_umbral_del_rastreo_trabado_sale_de_la_cadencia():
    """B180, 20/09/2026. La tanda corre UNA VEZ POR DÍA, pegada a la bajada de
    las 20:00. Un rastreo pedido a las 08:00 se resuelve esa misma noche y uno
    pedido a las 20:05 espera hasta la noche siguiente: el techo normal es menos
    de 24 horas más lo que dure la tanda.

    POR QUÉ 48 Y NO UN NÚMERO REDONDO: a las 48 ya hubo DOS corridas, así que no
    se resolvió por algo y no por la espera. Este test existe para que el día
    que alguien lo baje a 24 tenga que leer el motivo: con 24 la alerta saldría
    por un rastreo que está esperando su primera corrida, y una alerta que grita
    por nada se deja de escuchar (14.3).
    """
    assert politicas.HORAS_RASTREO_TRABADO >= 48, (
        "por debajo de dos corridas la alerta salta por un rastreo que todavía "
        "no tuvo su turno")


def test_la_consulta_de_trabados_pide_los_pendientes_pasado_el_umbral():
    """LO QUE FIJA ES QUÉ PREGUNTA, no cuántos devuelve: que exija el pedido
    hecho, el resuelto vacío y la fecha por debajo del umbral. Las tres juntas
    son lo que distingue «trabado» de «todavía no le tocó».

    Lo que no cubre: que el SQL corra, que es de la base (14.3).
    """
    class Conn(dobles.ConexionFalsa):
        def execute(self, sql, params=None):
            self.sql, self.params = sql, params
            return super().execute(sql, params)

    conn = Conn()
    ahora = datetime(2099, 1, 10, 12, 0, tzinfo=politicas.TZ)
    bot_repo.rastreos_trabados(conn, ahora)
    sql = " ".join(conn.sql.split())
    assert "rastreo_pedido_at is not null" in sql
    assert "rastreo_hecho_at is null" in sql
    assert "rastreo_pedido_at < %s" in sql
    esperado = ahora - timedelta(hours=politicas.HORAS_RASTREO_TRABADO)
    assert conn.params == (esperado,), "el corte no sale del umbral"


class ConnDemora(dobles.ConexionFalsa):
    """Conexión que contesta el `select ... for update` del aviso de demora."""

    def __init__(self, avisada_at=None, sigue=True):
        super().__init__()
        self._sigue = sigue
        self._fila = (avisada_at,)
        self.sqls = []

    def execute(self, sql, params=None):
        self.sqls.append((" ".join(sql.split()), params))
        cur = super().execute(sql, params)
        # DOS CONSULTAS DESDE LA MIGRACIÓN 020, y el doble las imita a las dos
        # (14.3: un doble que no imita al real da confianza falsa). La primera
        # dice si el seguimiento sigue pendiente; la segunda trae la marca, que
        # ahora vive en `usuarios` porque es un hecho de la persona.
        if "from edictos_seguimientos" in sql and "for update" in sql:
            cur.fetchone = lambda: (1,) if self._sigue else None
        elif "edictos_demora_avisada_at from usuarios" in sql:
            cur.fetchone = lambda: self._fila
        return cur


def seg_demora(**cambios):
    # `id` ES LA UNIDAD DESDE LA ETAPA 5 (B269): las guardas y el aviso miran
    # esa fila y no la cuenta, porque una cuenta puede vigilar dos nombres.
    base = dict(id=11, usuario_id=7, destino_id=3, demora_avisada_at=None,
                rastreo_pedido_at=datetime(2099, 1, 1, tzinfo=politicas.TZ))
    base.update(cambios)
    return base


AHORA = datetime(2099, 1, 10, 21, 0, tzinfo=politicas.TZ)


def test_el_aviso_de_demora_sale_pasado_el_umbral_y_una_sola_vez():
    """B180 (b), 20/09/2026. Quien pidió la búsqueda hacia atrás y sigue
    esperando recibe un aviso por su canal: el silencio se lee como «no salió
    nada», que es lo contrario de lo que pasa (14.1).

    LAS TRES DIRECCIONES. Pasado el umbral sale, con el motivo nuevo y SIN
    rango de publicaciones, porque no leyó ninguna. Con la marca puesta no
    vuelve a salir: sin eso, el mismo mensaje saldría todas las noches mientras
    el archivo esté a medias. Y antes del umbral no sale, porque un pendiente de
    hoy se resuelve esta noche y avisar sería ruido.
    """
    conn = ConnDemora()
    assert tanda._avisar_demora(conn, seg_demora(), AHORA) == 1
    inserts = [(s, p) for s, p in conn.sqls if "insert into edictos_avisos" in s]
    assert len(inserts) == 1
    sql, params = inserts[0]
    assert "'demora'" in sql and params == (7, 3, 11)
    assert "publicacion_desde" not in sql, "una demora no leyó ninguna publicación"
    assert any("edictos_demora_avisada_at = now()" in s for s, _ in conn.sqls)

    # Ya avisado: no se repite, y NI SIQUIERA PREGUNTA. La marca ya vino con los
    # seguimientos, así que abrir una transacción por cada persona que espera
    # sería trabajo de base por nada, todas las noches.
    conn = ConnDemora(avisada_at=AHORA)
    assert tanda._avisar_demora(conn, seg_demora(demora_avisada_at=AHORA), AHORA) == 0
    assert conn.sqls == [], "con la marca puesta no se toca la base"

    # Todavía no le tocó: la tanda corre una vez por día.
    reciente = AHORA - timedelta(hours=politicas.HORAS_RASTREO_TRABADO - 1)
    conn = ConnDemora()
    assert tanda._avisar_demora(conn, seg_demora(rastreo_pedido_at=reciente), AHORA) == 0
    assert conn.sqls == []


def test_si_apago_el_seguimiento_entre_la_lectura_y_el_aviso_no_se_escribe_nada():
    """La misma guarda que al guardar un aviso: la fila se vuelve a mirar con
    `for update`, porque entre que la tanda leyó los seguimientos y llega acá la
    persona pudo apagar, y el aviso saldría sobre un nombre que ya borramos."""
    conn = ConnDemora(sigue=False)
    assert tanda._avisar_demora(conn, seg_demora(), AHORA) == 0
    assert not any("insert into edictos_avisos" in s for s, _ in conn.sqls)
    assert any("for update" in s for s, _ in conn.sqls)


# LEER LAS PUBLICACIONES DE A VARIAS (B246, 22/09/2026, pedido del responsable).
FECHA, FECHA2 = date(2099, 1, 18), date(2099, 1, 19)


def _planes(*nombres):
    # `rastreo` lo trae todo plan que arma `correr` (B366): decide si la lectura
    # conserva las coincidencias débiles.
    return [{"seg": {"apellidos": a, "nombres": n}, "a_leer": {FECHA}, "rastreo": False}
            for a, n in nombres]


def test_lo_que_vuelve_de_leer_una_publicacion_son_paginas_y_nada_mas():
    """R8: de leer una publicación no sale el texto, ni el nombre, ni qué
    entrada. Solo desde qué página hasta qué página coincidió cada pedido."""
    lista = edictos.entradas(
        "JUZGADO INVENTADO\nRODRIGUEZ SILVA, MARIA (IUE 999-99999/2099)\n"
        "Emplázase. Edicto Nro. 101 - Aviso Nro. 9001\n")
    hallado = tanda._buscar_en(lista, [(0, "Rodriguez Silva", "Maria"),
                                       (1, "Inventado Otro", "Ana")])
    assert list(hallado) == [0], "solo el que coincidió"
    # Sin páginas conocidas es None, y con páginas son dos enteros: nunca texto.
    assert hallado[0] is None or all(isinstance(v, int) for v in hallado[0])


def test_con_su_propio_leer_la_tanda_no_abre_ningun_proceso(monkeypatch):
    """Los tests pasan su propio `leer`, que no tiene carpeta: ahí es
    secuencial, y así sigue siendo el mismo camino que se venía probando."""
    monkeypatch.setattr(politicas, "PROCESOS_EDICTOS", 4)
    monkeypatch.setattr(tanda, "ProcessPoolExecutor", None)  # usarlo reventaría
    leido = []

    def leer(fecha):
        leido.append(fecha)
        return []

    assert list(tanda._leer_todas(leer, [FECHA, FECHA2], _planes(("Perez", "Ana")))) == [
        (FECHA, {}), (FECHA2, {})]
    assert leido == [FECHA, FECHA2]


def test_leyendo_del_archivo_varias_a_la_vez_el_resultado_es_el_mismo(tmp_path):
    """El pool corre de verdad, con procesos aparte. Una publicación que NO ESTÁ
    vuelve como None y cuenta como día sin leer, igual que antes.

    Las que están traen su precomputado, que desde el 26/09/2026 es lo único que
    el lector lee: un `.pre` que falta con la publicación en el archivo revienta,
    y eso tiene su propio test."""
    import archivo_edictos as archivo
    import edictos
    paginas = [(0, "Cítase a PEREZ INVENTADO, ANA. Edicto Nro. 5 - Aviso Nro. 7\n")]
    for f in (FECHA, FECHA2):
        (tmp_path / f"{f}.pdf").write_bytes(b"x")
        archivo.ruta_precomputado(tmp_path, f).write_text(
            edictos.guardar_precomputado(edictos.entradas_de_paginas(paginas)),
            encoding="utf-8")
    leer = tanda.leer_del_archivo(str(tmp_path))
    planes = _planes(("Perez Inventado", "Ana"))
    planes[0]["a_leer"] = {FECHA, FECHA2}
    salida = dict(tanda._leer_todas(leer, [FECHA, FECHA2], planes))
    assert set(salida) == {FECHA, FECHA2}
    assert all(v == {0: (0, 0)} for v in salida.values()), salida


def test_cuantas_publicaciones_a_la_vez_sale_del_entorno():
    """B246: el default es 1, que es lo que mide el servidor —se comporta como
    de un solo núcleo—, y el banco lo sube. Un valor raro no rompe la tanda."""
    assert politicas._procesos_edictos({}) == 1
    assert politicas._procesos_edictos({"EDICTOS_PROCESOS": "4"}) == 4
    assert politicas._procesos_edictos({"EDICTOS_PROCESOS": "ocho"}) == 1
    assert politicas._procesos_edictos({"EDICTOS_PROCESOS": "0"}) == 1


def test_la_busqueda_al_pedirla_despacha_su_aviso_en_el_momento(monkeypatch):
    """B255 (22/09/2026): resolver el rastreo tarda segundos y el sender corre
    cada quince minutos, así que el mensaje llegaba minutos después de una
    búsqueda que ya estaba hecha. Ahora sale en la misma corrida. Y si
    despachar falla, NO se pierde: queda en la cola para el sender."""
    import psycopg
    from sender import envio
    llamadas = []
    monkeypatch.setattr(envio, "despachar_edictos",
                        lambda conn, **kw: llamadas.append(True) or {"enviado": 1})
    conn = dobles.ConexionFalsa()
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: _Contexto(conn))
    monkeypatch.setattr(tanda.metricas, "del_dia", lambda *a, **k: {})
    monkeypatch.setattr(tanda.archivo, "candado", lambda c: _Contexto(True))
    monkeypatch.setattr(tanda.archivo, "directorio", lambda: "/no/existe")

    for rastreos, despacha in ((1, True), (0, False)):
        llamadas.clear()
        monkeypatch.setattr(tanda, "correr",
                            lambda *a, **k: {"rastreos": rastreos, "fallidos": 0})
        assert tanda.buscar_pedidas("postgresql://falso") == 0
        assert bool(llamadas) is despacha


class _Contexto:
    """Un `with` que devuelve lo que se le dio."""

    def __init__(self, valor):
        self.valor = valor

    def __enter__(self):
        return self.valor

    def __exit__(self, *a):
        return False


def test_la_busqueda_lee_el_precomputado_y_sin_el_revienta(tmp_path):
    """EL LECTOR NO TIENE CAMINO DE RESPALDO (26/09/2026, decisión del
    responsable), y este test reemplaza al de B258 que probaba la cadena vieja
    —el texto si estaba, si no el PDF—.

    POR QUÉ SE SACÓ EL RESPALDO: con el precomputado, esa cadena tendría **un
    camino lento y mudo** —volver a los 73 segundos por publicación sin que nada
    lo diga—, que es la garantía que cuando se rompe se ve igual que cuando
    funciona (14.7). Lo que lo hace posible es que el archivo esté siempre
    completo: la tanda escribe los tres juntos, la rotación se los lleva juntos,
    la corrida única se los dio a los que ya estaban y el despliegue frena si
    falta alguno.

    LAS TRES DIRECCIONES. Con su `.pre`, las entradas son las de la publicación
    —lo verifica el contenido, no la forma, como el de B258—. Con la publicación
    en el archivo y sin `.pre`, REVIENTA. Y sin la publicación, sigue dando None,
    que es otra cosa: un día que no se pudo leer, que se cuenta y se alerta.
    """
    import archivo_edictos as archivo
    import edictos
    fecha = date(2099, 1, 5)
    paginas = [(0, "Cítase a INVENTADO EJEMPLO, ANA. Edicto Nro. 5 - Aviso Nro. 7\n")]
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        edictos.guardar_precomputado(edictos.entradas_de_paginas(paginas)),
        encoding="utf-8")
    leer = tanda.leer_del_archivo(str(tmp_path))
    lista = list(leer(fecha))
    assert [e.edicto for e in lista] == [5]
    assert edictos.buscar(lista, "Inventado Ejemplo", "Ana")

    # Sin `.pre` y con la publicación en el archivo: ruidoso, no silencioso.
    archivo.ruta_precomputado(tmp_path, fecha).unlink()
    archivo.ruta(tmp_path, fecha).write_bytes(b"%PDF inventado")
    with pytest.raises(FileNotFoundError, match="precomputar_edictos"):
        leer(fecha)

    # Y sin la publicación, None: día sin leer, como siempre.
    archivo.ruta(tmp_path, fecha).unlink()
    assert leer(fecha) is None


# --- B273: un aviso antes de llegar al tope del día --------------------------

@pytest.fixture
def avisados(monkeypatch):
    import alertas
    salida = []
    monkeypatch.setattr(alertas, "avisar",
                        lambda m, **kw: salida.append(m) or alertas.Aviso(True, "1"))
    return salida


def test_avisa_al_cruzar_el_umbral_y_no_antes(avisados):
    """El pedido: enterarse cuando el día se acerca al tope, no al día siguiente.

    SE AVISA AL CRUZAR, no mientras esté encima: la tanda de los rastreos corre
    cada minuto, así que «avisar si está sobre el umbral» serían cientos de
    mensajes.
    """
    umbral = politicas.RASTREOS_EDICTOS_AVISO

    tanda._avisar_si_se_acerca_al_tope(umbral - 3, 1)
    assert avisados == [], "todavía no lo cruzó"

    tanda._avisar_si_se_acerca_al_tope(umbral - 1, 1)
    assert len(avisados) == 1, "lo cruzó en esta corrida"
    assert str(umbral) in avisados[0]
    assert str(politicas.MAX_RASTREOS_EDICTOS_DIA) in avisados[0], \
        "dice contra qué tope, o el número no significa nada"

    tanda._avisar_si_se_acerca_al_tope(umbral + 1, 1)
    assert len(avisados) == 1, "ya estaba encima: no se repite"


def test_avisa_TAMBIEN_al_alcanzar_el_tope_con_cuantas_esperan(avisados):
    """La segunda alerta (B273): acercarse y llegar son dos hechos distintos, y
    el segundo trae el número que importa —cuántas quedaron esperando—."""
    tope = politicas.MAX_RASTREOS_EDICTOS_DIA
    tanda._avisar_si_se_acerca_al_tope(tope - 1, 1, postergados=3)
    assert len(avisados) == 1
    assert "tope del día" in avisados[0] and "3 quedaron esperando" in avisados[0]

    tanda._avisar_si_se_acerca_al_tope(tope, 0, postergados=5)
    assert len(avisados) == 1, "ya estaba en el tope: no se repite"


def test_el_umbral_avisa_ANTES_del_tope():
    """Un umbral que no queda abajo del tope no avisa antes de nada."""
    assert 0 < politicas.RASTREOS_EDICTOS_AVISO < politicas.MAX_RASTREOS_EDICTOS_DIA


def test_el_umbral_del_aviso_se_mueve_con_el_tope():
    """El umbral es una FRACCIÓN del tope, no un número escrito a mano (14.4).

    POR QUÉ NO ALCANZA CON COMPARARLO CONTRA LA FÓRMULA, que es lo que hacía el
    test de arriba hasta el 25/09/2026: `RASTREOS_EDICTOS_AVISO == int(MAX *
    FRACCION)` es la misma cuenta contra sí misma, y con el tope en 20 un `= 15`
    literal la pasa en verde (14.3). Lo único que los separa es **mover el otro
    valor**: con el tope en el doble, un literal se queda quieto y la cuenta no.
    """
    fuente = pathlib.Path(politicas.__file__).read_text(encoding="utf-8")
    otro = re.sub(r"^MAX_RASTREOS_EDICTOS_DIA = \d+$",
                  f"MAX_RASTREOS_EDICTOS_DIA = {politicas.MAX_RASTREOS_EDICTOS_DIA * 2}",
                  fuente, count=1, flags=re.M)
    assert otro != fuente, "no encontré la línea del tope"
    ns = {}
    exec(compile(otro, "politicas_con_otro_tope", "exec"), ns)
    assert ns["RASTREOS_EDICTOS_AVISO"] == int(
        politicas.MAX_RASTREOS_EDICTOS_DIA * 2 * politicas.FRACCION_AVISO_RASTREOS)
    assert ns["RASTREOS_EDICTOS_AVISO"] != politicas.RASTREOS_EDICTOS_AVISO


def test_el_aviso_no_lleva_nada_de_nadie(avisados):
    """R8 y 14.6: números y nada más. Ni un nombre, ni una IUE, ni un chat."""
    import re
    tanda._avisar_si_se_acerca_al_tope(politicas.RASTREOS_EDICTOS_AVISO - 1, 1,
                                       postergados=2)
    assert avisados
    numeros = re.findall(r"\d+", avisados[0])
    assert set(numeros) <= {str(politicas.RASTREOS_EDICTOS_AVISO),
                            str(politicas.MAX_RASTREOS_EDICTOS_DIA), "2"}, numeros


def test_el_aviso_de_que_hoy_no_entro_sale_una_sola_vez():
    """B274 (25/09/2026): quien queda afuera del tope del día recibe un aviso.

    Hasta hoy no recibía nada: la tanda lo salteaba, el resumen lo contaba, y
    ella seguía esperando con el texto del alta prometiéndole que le
    escribíamos. Lo midió B271.

    UNA SOLA VEZ, y sin eso serían uno por minuto: la tanda de los rastreos
    corre cada minuto y este caso se repite mientras el día esté sobre el tope.
    """
    conn = ConnDemora()
    assert tanda._avisar_tope(conn, seg_demora()) == 1
    inserts = [(s, p) for s, p in conn.sqls if "insert into edictos_avisos" in s]
    assert len(inserts) == 1
    sql, params = inserts[0]
    # EL `id` DE LA FILA VA EN EL AVISO (etapa 5): con dos nombres vigilados,
    # la página y el borrado tienen que saber de cuál es.
    assert "'tope'" in sql and params == (7, 3, 11)

    assert tanda._avisar_tope(conn, seg_demora(demora_avisada_at=AHORA)) == 0, \
        "con la marca puesta no vuelve a salir"
    assert tanda._avisar_tope(conn, seg_demora(destino_id=None)) == 0, \
        "sin canal verificado no hay a dónde avisar"


def test_el_cruce_por_iue_no_abre_el_precomputado_si_no_hubo_coincidencias(tmp_path):
    """ETAPA 1 DE B269: con una IUE que no está, el `.pre` no se lee.

    El `.iue` son 1,9 MB sin un solo nombre y el `.pre` 108 con todos, así que
    el día que la IUE no aparece —el caso normal, porque son 11.770 en el año—
    **los nombres de terceros no se leen ni una vez** (R8, decisión 2).

    SE EJERCE CON UN `.pre` QUE REVIENTA SI SE LEE: existe, para que el camino
    no lo confunda con una publicación que falta, y su contenido no tiene la
    forma de un precomputado.

    LO QUE NO CUBRE, Y LO ENCONTRÓ EL HARNESS (01/10/2026): **no distingue «no
    abrió el archivo» de «lo abrió y no leyó nada»**, porque
    `entradas_por_linea` con la lista vacía retorna sin leer una línea. O sea que la guarda
    `if not posiciones` evita un `open()` y nada más, y por eso no hay mutación
    que pueda ponerlo rojo: una guarda sin comportamiento observable no se
    puede mutar. Lo que sostiene la propiedad de verdad es
    `test_al_precomputado_se_le_piden_SOLO_las_lineas_que_coincidieron`, que
    mira cuántas líneas se piden.
    """
    import archivo_edictos as archivo
    fecha = date(2099, 1, 6)
    paginas = [(0, "Cítase a INVENTADO EJEMPLO, ANA. I.U.E. 999-99999/2099. "
                   "Edicto Nro. 5 - Aviso Nro. 7\n")]
    entradas = list(edictos.entradas_de_paginas(paginas))
    archivo.ruta_indice_iue(tmp_path, fecha).write_text(
        edictos.guardar_indice_iue(entradas), encoding="utf-8")
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        "esto no es un precomputado y revienta si alguien lo lee\n",
        encoding="utf-8")

    # una IUE que NO está: no se abre el `.pre`, así que la basura no molesta
    assert tanda.cruzar_iues_del_archivo(
        tmp_path, fecha, ["999-11111/2099"]) == {}
    # y con la lista vacía tampoco
    assert tanda.cruzar_iues_del_archivo(tmp_path, fecha, []) == {}


def test_el_cruce_por_iue_trae_la_entrada_cuando_la_iue_esta(tmp_path):
    """Y con el `.pre` de verdad, la entrada vuelve entera: el índice dice en
    qué línea está y se la trae sin leer las otras."""
    import archivo_edictos as archivo
    fecha = date(2099, 1, 7)
    paginas = [(0, "Cítase a OTRO INVENTADO, LUIS. I.U.E. 2-88888/2088. "
                   "Edicto Nro. 3 - Aviso Nro. 4\n"
                   "Cítase a INVENTADO EJEMPLO, ANA. I.U.E. 999-99999/2099. "
                   "Edicto Nro. 5 - Aviso Nro. 7\n")]
    entradas = list(edictos.entradas_de_paginas(paginas))
    archivo.ruta_indice_iue(tmp_path, fecha).write_text(
        edictos.guardar_indice_iue(entradas), encoding="utf-8")
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        edictos.guardar_precomputado(entradas), encoding="utf-8")

    # escrita con otro relleno, que es el caso que importa: la persona declara
    # `999-99999/2099` y el edicto puede traerla con ceros, o al revés
    hallado = tanda.cruzar_iues_del_archivo(
        tmp_path, fecha, ["0999-099999/2099"])
    assert list(hallado) == ["0999-099999/2099"], "no devolvió la IUE como la pidieron"
    assert [e.edicto for e in hallado["0999-099999/2099"]] == [5]

    # y la publicación que no está sigue dando None: día sin leer, como siempre
    assert tanda.cruzar_iues_del_archivo(
        tmp_path, date(2099, 1, 8), ["999-99999/2099"]) is None


def test_al_precomputado_se_le_piden_SOLO_las_lineas_que_coincidieron(tmp_path, monkeypatch):
    """LA PROPIEDAD POR LA QUE EL ÍNDICE EXISTE, y la que sí es observable.

    El `.pre` lleva los nombres de miles de terceros y el `.iue` ninguno, así
    que lo que R8 protege (decisión 2) es **cuánto del `.pre` se lee**: con una
    IUE que coincide en una línea, se le pide esa línea y no el archivo.

    POR QUÉ ESTE TEST Y NO EL DE «NO ABRE EL `.pre`» (01/10/2026, lo encontró el
    harness): `if not posiciones: return {}` **evita un `open()` y nada más**,
    porque `entradas_por_linea` con la lista vacía retorna sin leer una sola
    línea.
    O sea que esa guarda no tiene comportamiento que mutar, y la mutación que
    le apuntaba no podía ponerse roja nunca. La propiedad que sí se puede
    romper es ésta: pasarle más líneas de las que coincidieron.
    """
    import archivo_edictos as archivo
    fecha = date(2099, 1, 9)
    paginas = [(0, "Cítase a OTRO INVENTADO, LUIS. I.U.E. 2-88888/2088. "
                   "Edicto Nro. 3 - Aviso Nro. 4\n"
                   "Cítase a INVENTADO EJEMPLO, ANA. I.U.E. 999-99999/2099. "
                   "Edicto Nro. 5 - Aviso Nro. 7\n")]
    entradas = list(edictos.entradas_de_paginas(paginas))
    archivo.ruta_indice_iue(tmp_path, fecha).write_text(
        edictos.guardar_indice_iue(entradas), encoding="utf-8")
    archivo.ruta_precomputado(tmp_path, fecha).write_text(
        edictos.guardar_precomputado(entradas), encoding="utf-8")

    pedidas = []
    real = edictos.entradas_por_linea
    def espiando(lineas, posiciones):
        pedidas.append(sorted(posiciones))
        return real(lineas, posiciones)
    monkeypatch.setattr(edictos, "entradas_por_linea", espiando)

    tanda.cruzar_iues_del_archivo(tmp_path, fecha, ["999-99999/2099"])
    assert pedidas == [[1]], (
        f"se le pidieron al precomputado las líneas {pedidas}: la única que "
        f"coincidió es la 1, y cada línea de más son los nombres de un edicto "
        f"de terceros leídos sin motivo (R8, decisión 2)")


def test_un_precomputado_con_retornos_de_carro_SE_LEE_ENTERO(tmp_path):
    """B297, 01/10/2026, Y ES EL CASO QUE ESTABA ROTO EN PRODUCCIÓN.

    El extractor del servidor produce retornos de carro —medido: **69.161 `\\r`
    en diez publicaciones**— y en modo texto Python los toma por fin de línea,
    así que **cada entrada se partía en varias y el precomputado reventaba**.
    Lo que llegaba a la persona era lo peor que este producto puede decir mal:
    «no encontramos tu nombre en ningún edicto», con el archivo entero sin leer
    (sección 5: en edictos un falso negativo puede ser un plazo corriendo).

    A NADIE LE PASÓ, verificado contra la base de producción el 01/10/2026: cero
    seguimientos, cero avisos y cero búsquedas. Lo encontró medir la etapa 1 de
    B269 contra el archivo real, no una alerta.

    SE EJERCE CON UN ARCHIVO ESCRITO A MANO CON `\\r` CRUDOS, que es cómo están
    los 248 de producción: el arreglo del escritor no los toca, así que lo que
    este test sostiene es **el lector**.
    """
    import archivo_edictos as archivo
    fecha = date(2099, 1, 11)
    # EL ARCHIVO SE ARMA COMO QUEDÓ PRODUCCIÓN: el guardado bueno, con el
    # escape de los saltos vuelto a `\r` crudo, que es lo que dejaba el
    # escritor viejo. Así las formas precomputadas son las de verdad y lo único
    # raro es lo que se está probando.
    paginas = [(0, "Cítase a INVENTADO EJEMPLO, ANA.\nI.U.E. 999-99999/2099.\n"
                   "Edicto Nro. 5 - Aviso Nro. 7\n"
                   "Cítase a OTRO INVENTADO, LUIS.\nI.U.E. 2-88888/2088.\n"
                   "Edicto Nro. 6 - Aviso Nro. 8\n")]
    bueno = edictos.guardar_precomputado(edictos.entradas_de_paginas(paginas))
    assert "\\n" in bueno, "el caso no se puede armar: el texto no trae saltos"
    crudo = bueno.replace("\\n", "\r")
    archivo.ruta_precomputado(tmp_path, fecha).write_bytes(crudo.encode("utf-8"))

    leidas = list(tanda.leer_del_archivo(str(tmp_path))(fecha))
    assert len(leidas) == 2, (
        f"leyó {len(leidas)} de 2 entradas: los `\\r` partieron las líneas, que "
        f"es el bug de producción de B297")
    assert [e.edicto for e in leidas] == [5, 6]
    # y el texto sigue completo, con su `\r` adentro donde estaba
    assert "I.U.E." in leidas[0].texto
    # y la búsqueda por nombre encuentra sobre eso, que es el punto
    assert edictos.buscar(leidas, "Inventado Ejemplo", "Ana")


def test_el_escritor_no_deja_retornos_de_carro_crudos():
    """La otra mitad de B297: que los que se escriban de ahora en adelante no
    tengan el problema. Las dos hacen falta —ésta evita que vuelva, el lector
    recupera los 248 que ya están—."""
    paginas = [(0, "Cítase a INVENTADO EJEMPLO, ANA.\rI.U.E. 999-99999/2099.\r"
                   "Edicto Nro. 5 - Aviso Nro. 7\n")]
    guardado = edictos.guardar_precomputado(edictos.entradas_de_paginas(paginas))
    assert "\r" not in guardado, "un `\\r` crudo en el archivo parte la entrada"
    assert guardado.count("\n") == 0, "una entrada, una línea"


def test_los_DOS_ESCRITORES_del_precomputado_dan_EL_MISMO_ARCHIVO(tmp_path):
    """LA CAUSA DE FONDO DE B297, Y NO ERA EL EXTRACTOR (02/10/2026).

    La noche del 01/10 esto se anotó como «el extractor del servidor produce
    `\\r` y el de la Mac no». **Es falso, medido el 02/10 con el MISMO PDF en
    las dos máquinas: las dos producen `\\r\\n`** —7.336 en una publicación— y
    las dos tienen las mismas versiones fijas (pypdfium2 5.13.0, pypdf 6.18.0).

    LO QUE DIFERÍA ERA QUIÉN ESCRIBE EL `.pre`, y son dos:

      * **la bajada diaria** (`archivo_edictos.guardar_texto`) lo arma de las
        páginas **en memoria**, así que el `\\r` llega al archivo;
      * **la corrida única** (`scripts/precomputar_edictos.py`) lee el `.txt`
        con `read_text`, y ahí **las líneas universales de Python ya tradujeron
        `\\r\\n` a `\\n`**, así que su `.pre` sale limpio.

    Medido en producción: **124 de 248 `.pre` con `\\r` y 124 sin**, mezclados
    por fecha. Y en la Mac los 122 vienen todos de la corrida única, o sea
    limpios: **por eso el banco no reproducía producción en el dato de entrada,
    y por eso ningún test podía verlo.** Es 14.4 —el mismo hecho con dos
    escritores— y este test es el que cierra esa puerta.
    """
    import archivo_edictos as archivo
    texto = ("Cítase a INVENTADO EJEMPLO, ANA.\r\nI.U.E. 999-99999/2099.\r\n"
             "Edicto Nro. 5 - Aviso Nro. 7\r\n")

    # (1) el camino de la bajada: de las páginas en memoria, con los `\r` puestos
    por_memoria = edictos.guardar_precomputado(
        edictos.entradas_de_paginas(edictos.paginas_de_texto(texto)))

    # (2) el camino de la corrida única: el mismo texto, leído del `.txt`
    (tmp_path / "x.txt").write_bytes(texto.encode("utf-8"))
    leido = (tmp_path / "x.txt").read_text(encoding="utf-8", errors="ignore")
    por_archivo = edictos.guardar_precomputado(
        edictos.entradas_de_paginas(edictos.paginas_de_texto(leido)))

    assert por_memoria == por_archivo, (
        "los dos escritores del precomputado dan archivos distintos para la "
        "misma publicación: es la causa de B297, y el que lo escribe depende "
        "de si la publicación entró por la bajada diaria o por la corrida única")
    assert "\r" not in por_memoria


def test_un_precomputado_ILEGIBLE_no_devuelve_lo_que_alcanzo_a_leer(tmp_path):
    """B297, SEGUNDA MITAD (02/10/2026, decisión del responsable).

    **Un derivado ilegible falla fuerte, igual que uno ausente.** Acá se
    loggeaba «no se pudo leer» y se devolvía lo que alcanzó a leer, y eso es lo
    que hizo que la búsqueda en producción pareciera funcionar: el día contaba
    como LEÍDO con una fracción de sus entradas, así que la persona recibía «no
    encontramos el nombre que buscabas» sobre una publicación que no se leyó.

    SON EL MISMO HECHO CON DOS TRATAMIENTOS (14.4): un `.pre` que falta
    mientras la publicación está revienta, y uno que está y no se puede parsear
    es la misma inconsistencia. **El día que no se pudo bajar sigue siendo otra
    cosa y sigue dando None**, y eso también se ejerce acá.
    """
    import archivo_edictos as archivo
    fecha = date(2099, 1, 12)
    bueno = edictos.guardar_precomputado(edictos.entradas_de_paginas(
        [(0, "Cítase a INVENTADO EJEMPLO, ANA.\nI.U.E. 999-99999/2099.\n"
             "Edicto Nro. 5 - Aviso Nro. 7\n")]))
    # UNA PRIMERA LÍNEA BUENA Y UNA SEGUNDA CORTADA: así se prueba que no
    # entrega la buena. Un archivo roto de entrada no distinguiría las dos
    # cosas (un stream vacío se ve igual que uno cortado).
    archivo.ruta_precomputado(tmp_path, fecha).write_bytes(
        (bueno + "\ncortada\tsin\tlos\tdoce\n").encode("utf-8"))

    with pytest.raises(tanda.ArchivoIlegible):
        list(tanda.leer_del_archivo(str(tmp_path))(fecha))

    # Y LA PUBLICACIÓN QUE NO ESTÁ SIGUE SIENDO OTRA COSA: None, o sea un día
    # para releer, que es lo que el resumen cuenta aparte.
    assert tanda.leer_del_archivo(str(tmp_path))(date(2099, 1, 13)) is None


def test_el_precomputado_LO_ESCRIBE_UNA_SOLA_FUNCION():
    """B297, criterio del responsable (02/10/2026): «una sola función que
    escriba el `.pre` desde el texto, llamada desde la bajada diaria y desde la
    corrida única».

    POR QUÉ ESTE TEST Y NO SOLO EL DE AL LADO: correr el mismo texto por los dos
    caminos y exigir el mismo archivo prueba que **hoy** coinciden, no que no se
    puedan separar mañana. Esto es la guarda de que nadie vuelva a abrir el
    segundo camino — y el camino existió y dejó 124 de 248 publicaciones de
    producción en otro formato.

    ES UN TEST DE FORMA, Y LOS DE FORMA PUEDEN DAR FALSO VERDE (14.3): lo que
    verifica el EFECTO es el de al lado, que compara los archivos byte a byte.
    Van juntos.

    SE LEE CON `ast` Y NO CON UN `grep`: lo que importa es **adentro de qué
    función** está cada llamada, y eso una línea de texto no lo dice. Y por lo
    mismo no lleva números de línea, que es el error que el catálogo de
    mutaciones ya catalogó cuatro veces.
    """
    import ast
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parent.parent
    ESCRITORES = {"guardar_precomputado", "guardar_indice_iue"}
    llamadas = []
    for ruta in sorted(list(raiz.glob("*.py")) + list((raiz / "scripts").glob("*.py"))):
        arbol = ast.parse(ruta.read_text())
        for fn in ast.walk(arbol):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for nodo in ast.walk(fn):
                if not isinstance(nodo, ast.Call):
                    continue
                f = nodo.func
                nombre = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                if nombre in ESCRITORES:
                    llamadas.append((ruta.name, fn.name))
    assert set(llamadas) == {("archivo_edictos.py", "escribir_derivados")}, (
        f"el precomputado se escribe desde {sorted(set(llamadas))}: tiene que "
        f"haber UN solo escritor, `archivo_edictos.escribir_derivados`, porque "
        f"dos caminos produjeron dos formatos para la misma publicación (14.4)")


def test_el_lector_del_archivo_siempre_trae_su_carpeta(tmp_path):
    """De ahí sale la carpeta del camino por IUE (B269, etapa 4).

    SE VERIFICA PORQUE SIN ESO EL CAMINO NO CORRE Y NO FALLA: `correr` lo saca
    con `getattr`, así que un lector sin carpeta lo saltea. Eso está bien para
    un doble de un test —y queda dicho en el log y en las cuentas— y en
    producción sería la 14.1 entera: un camino que no corre y un camino que
    corre sin encontrar nada se ven iguales.
    """
    leer = tanda.leer_del_archivo(tmp_path)
    assert leer.carpeta == tmp_path
