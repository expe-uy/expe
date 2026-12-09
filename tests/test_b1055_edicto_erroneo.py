"""«Edicto erróneo» (B1055, el responsable 02/12/2026): quien recibe el aviso de un edicto por NOMBRE lo marca como que no es suyo y no se le
vuelve a avisar de él. La vigilancia del nombre sigue prendida, otro edicto del mismo nombre sí se avisa, y el token vale solo para
su aviso. Solo hashes en la base (R2, R8). Nombres inventados (R5)."""
from datetime import date, timedelta

import edictos
import politicas
import sender.edictos as sender_edictos
import tanda_edictos
import web.repositorio as repo_web
from bot import repositorio as bot_repo
from tests.test_integracion import _completar_ventana, base  # noqa: F401  (el fixture)

HOY = date(2099, 1, 20)
AVISO = ("insert into edictos_avisos (usuario_id, destino_id, motivo, publicaciones, fechas, publicacion_desde,"
         " publicacion_hasta, seguimiento_id) values (%s, %s, 'nuevo', '{1}', '{2099-01-15}', 1, 1, %s) returning id")


def _entrada(texto, numero):
    return edictos.Entrada(texto, numero, numero, False, pagina_desde=1, pagina_hasta=1)


UNO = _entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 1 - Aviso Nro. 1", 1)
OTRO = _entrada("INVENTADO EJEMPLO, ANA. Edicto Nro. 9 - Aviso Nro. 9", 9)


def _armar(conn, monkeypatch):
    monkeypatch.setattr(politicas, "DIAS_ARCHIVO_EDICTOS", 10)
    monkeypatch.setattr(politicas, "DIAS_NOMBRE_EDICTOS", 10)
    uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    conn.execute("insert into destinos (usuario_id, tipo, valor, verificado_at)"
                 " values (%s, 'telegram', '1', now())", (uid,))
    bot_repo.activar_edictos(conn, uid, "Inventado Ejemplo", "Ana", True)
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes) values (%s, 'leida', 101, 10)",
                 (HOY - timedelta(days=5),))
    _completar_ventana(conn, HOY, 10)
    seg = conn.execute("select id from edictos_seguimientos").fetchone()[0]
    return uid, seg


def _publicar(conn, fecha, numero):
    conn.execute("insert into edictos_dias (fecha, estado, numero, bytes) values (%s, 'leida', %s, 10)",
                 (fecha, numero))


def test_el_aviso_guarda_la_huella_y_descartar_no_apaga_ni_vuelve_a_avisar(base, monkeypatch):
    conn = base
    uid, seg = _armar(conn, monkeypatch)
    publicado = {HOY - timedelta(days=5): [UNO]}
    leer = lambda f: publicado.get(f, [])

    assert tanda_edictos.correr(conn, HOY, leer)["avisos"] == 1
    aviso = conn.execute("select id from edictos_avisos where seguimiento_id = %s", (seg,)).fetchone()[0]
    assert conn.execute("select huella from edictos_avisos_huellas where aviso_id = %s",
                        (aviso,)).fetchall() == [(edictos.huella_de(UNO),)]

    # Marcarlo: queda la huella para ese nombre, y la vigilancia sigue.
    assert repo_web.descartar_edicto(conn, seg, aviso) == 1
    assert conn.execute("select huella from edictos_descartados where seguimiento_id = %s",
                        (seg,)).fetchall() == [(edictos.huella_de(UNO),)]
    assert conn.execute("select count(*) from edictos_seguimientos where id = %s", (seg,)).fetchone()[0] == 1
    assert repo_web.descartar_edicto(conn, seg, aviso) == 1, "marcarlo dos veces no revienta ni duplica"
    assert conn.execute("select count(*) from edictos_descartados").fetchone()[0] == 1

    # Mañana el MISMO edicto se publica de nuevo: no se avisa. Y al otro día sale OTRO edicto del mismo nombre: sí.
    manana = HOY + timedelta(days=1)
    _publicar(conn, HOY, 102)
    publicado[HOY] = [UNO]
    assert tanda_edictos.correr(conn, manana, leer)["avisos"] == 0
    _publicar(conn, manana, 103)
    publicado[manana] = [OTRO]
    assert tanda_edictos.correr(conn, manana + timedelta(days=1), leer)["avisos"] == 1
    nuevo = conn.execute("select id from edictos_avisos where motivo = 'nuevo'").fetchone()[0]
    assert conn.execute("select huella from edictos_avisos_huellas where aviso_id = %s",
                        (nuevo,)).fetchall() == [(edictos.huella_de(OTRO),)]


def test_el_token_de_otro_aviso_no_marca_los_edictos_de_este(base, monkeypatch):
    conn = base
    uid, seg = _armar(conn, monkeypatch)
    otro_uid = conn.execute("insert into usuarios default values returning id").fetchone()[0]
    destino = conn.execute("select id from destinos where usuario_id = %s", (uid,)).fetchone()[0]
    conn.execute("insert into edictos_seguimientos (usuario_id, apellidos, nombres, alias) values (%s, 'Otro Distinto', 'Beto', 'nombre 1')",
                 (otro_uid,))
    otro_seg = conn.execute("select id from edictos_seguimientos where usuario_id = %s", (otro_uid,)).fetchone()[0]
    aviso = lambda s: conn.execute(
        AVISO, (uid, destino, s)).fetchone()[0]
    a, b = aviso(seg), aviso(otro_seg)
    conn.execute("insert into edictos_avisos_huellas values (%s, 'h-a'), (%s, 'h-b')", (a, b))
    token_b = sender_edictos.crear_token(conn, uid, b)
    fila = repo_web.resolver_edicto(conn, token_b)
    assert fila["aviso_id"] == b and fila["seguimiento_id"] == otro_seg
    repo_web.descartar_edicto(conn, fila["seguimiento_id"], fila["aviso_id"])
    assert conn.execute("select seguimiento_id, huella from edictos_descartados").fetchall() == [(otro_seg, "h-b")], (
        "marcar con el token de un aviso no toca los edictos de otro")


def test_el_token_dice_si_el_nombre_se_vigila_o_fue_una_busqueda(base, monkeypatch):
    conn = base
    uid, seg = _armar(conn, monkeypatch)
    destino = conn.execute("select id from destinos").fetchone()[0]
    token = sender_edictos.crear_token(conn, uid, conn.execute(AVISO, (uid, destino, seg)).fetchone()[0])
    for solo in (False, True):
        conn.execute("update edictos_seguimientos set solo_busqueda = %s where id = %s", (solo, seg))
        assert repo_web.resolver_edicto(conn, token)["solo_busqueda"] is solo


def test_un_aviso_sin_huellas_no_marca_nada(base, monkeypatch):
    conn = base
    uid, seg = _armar(conn, monkeypatch)
    destino = conn.execute("select id from destinos").fetchone()[0]
    a = conn.execute(AVISO, (uid, destino, seg)).fetchone()[0]
    assert repo_web.edictos_del_aviso(conn, a) == 0
    assert repo_web.descartar_edicto(conn, seg, a) == 0
    assert not sender_edictos.tiene_edictos_marcables(conn, a)
    assert conn.execute("select count(*) from edictos_descartados").fetchone()[0] == 0


def test_las_tablas_no_tienen_nombre_ni_iue_ni_texto(base):
    columnas = lambda t: [c for (c,) in base.execute(
        "select column_name from information_schema.columns where table_name = %s order by ordinal_position",
        (t,)).fetchall()]
    assert columnas("edictos_descartados") == ["seguimiento_id", "huella", "creado_at"]
    assert columnas("edictos_avisos_huellas") == ["aviso_id", "huella"]


def test_dejar_de_vigilar_se_lleva_las_marcas(base, monkeypatch):
    conn = base
    uid, seg = _armar(conn, monkeypatch)
    conn.execute("insert into edictos_descartados (seguimiento_id, huella) values (%s, 'h')", (seg,))
    bot_repo.apagar_edictos(conn, uid, seg)
    assert conn.execute("select count(*) from edictos_descartados").fetchone()[0] == 0


def test_buscar_en_saca_los_marcados_y_devuelve_las_huellas_de_los_que_quedan():
    lista = [UNO, OTRO]
    pedidos = [(0, "Inventado Ejemplo", "Ana")]
    hallado = tanda_edictos._buscar_en(lista, pedidos)
    assert sorted(hallado.huellas[0]) == sorted([edictos.huella_de(UNO), edictos.huella_de(OTRO)])
    hallado = tanda_edictos._buscar_en(lista, pedidos, descartadas={0: {edictos.huella_de(UNO)}})
    assert hallado.huellas == {0: [edictos.huella_de(OTRO)]}
    todos = {edictos.huella_de(UNO), edictos.huella_de(OTRO)}
    assert tanda_edictos._buscar_en(lista, pedidos, descartadas={0: todos}) == {}
