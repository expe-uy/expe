"""La salida del seguimiento de edictos desde el correo (B9, pieza 1).

POR QUÉ EXISTE ESTA RUTA. Apagar el seguimiento vivía solo en el bot. Sumar el
correo como canal sin esto deja a la persona **recibiendo avisos sobre su juicio
sin ninguna forma de dejar de recibirlos**: tendría que instalar Telegram para
apagar algo que le llega al correo, que es el mismo argumento con el que se
resolvió B86 por la opción (b). Y es la falla que B33 acababa de arreglar para
el alta.

Y no se pudo reusar la baja que ya existe: `tokens` cuelga de la suscripción y
los de edictos cuelgan del usuario.
"""

import datetime

import pytest

import textos
import web.repositorio as repo_web


class Repo:
    """Lo mínimo que la ruta le pide al repositorio, con lo que pasó anotado."""

    def __init__(self, fila=None):
        self.fila, self.apagados = fila, []

    def resolver_edicto(self, conn, token):
        return self.fila

    def apagar_edictos(self, conn, usuario_id, seg_id):
        self.apagados.append((usuario_id, seg_id))

    # B266: la confirmación dice también que la búsqueda usada no vuelve, y eso
    # sale de acá. El real la tiene, así que el doble la trae (14.3). POR FILA
    # DESDE LA ETAPA 5: con dos nombres, «la búsqueda» es la de ese nombre.
    def rastreo_edictos_hecho(self, conn, seg_id):
        return False

    # B1123: si el aviso es de una búsqueda sin vigilar, la salida dice «borrar» y no «dejar de vigilar».
    def busqueda_sin_vigilar(self, conn, aviso_id):
        return None


FILA = {"token": "t", "usuario_id": 7, "aviso_id": 1,
        "vence_at": datetime.datetime(2099, 1, 1), "usado_at": None,
        "motivo": "nuevo", "publicaciones": [1], "fechas": [],
        # DE QUÉ NOMBRE ES EL AVISO (etapa 5): `resolver_edicto` lo trae siempre.
        "seguimiento_id": 11}


@pytest.fixture
def cliente(monkeypatch):
    """La app real con el repositorio sustituido. NO se sustituye la ruta: lo
    que se prueba es el camino entero de Flask, que es donde vive el GET/POST."""
    from web import app as mod_app
    import dobles

    def armar(fila=FILA):
        repo = Repo(fila)
        monkeypatch.setattr(mod_app, "repo", repo)
        monkeypatch.setattr(mod_app.psycopg, "connect",
                            lambda *a, **k: dobles.ConexionFalsa())
        app = mod_app.crear_app(dsn="postgresql://inventada/expe_test")
        app.config["TESTING"] = True
        return app.test_client(), repo
    return armar


def test_el_GET_muestra_el_boton_y_NO_apaga(cliente):
    """Los escáneres de correo hacen GET a los links del mail, y el RFC 8058
    dice que no hay forma mecánica de distinguirlos de una persona. Acá apagar
    borra el nombre y los avisos: con un GET, un antivirus le borra a alguien el
    seguimiento que pidió."""
    c, repo = cliente()
    r = c.get("/e/tok/apagar")
    assert r.status_code == 200
    assert repo.apagados == [], "el GET no puede ejecutar"


def test_el_POST_apaga_al_usuario_del_token(cliente):
    c, repo = cliente()
    r = c.post("/e/tok/apagar")
    assert r.status_code == 200
    assert repo.apagados == [(7, 11)], (
        "apaga ESE nombre: con dos vigilados, apagar por la cuenta se llevaba el otro")


def test_un_aviso_que_no_es_de_ningun_nombre_no_apaga_nada_ni_dice_que_lo_hizo(cliente):
    """El enlace de apagar viaja en TODO correo de edictos, también en el de un
    expediente (etapa 5, 07/10/2026). Ahí no hay un nombre que borrar: decir
    «listo, dejamos de vigilarlo» sería afirmar una acción que no hicimos (14.5),
    y apagar «el que haya» sería apagar uno que no es de este aviso."""
    c, repo = cliente(dict(FILA, seguimiento_id=None))
    for pedido in (c.get("/e/tok/apagar"), c.post("/e/tok/apagar")):
        html = pedido.get_data(as_text=True)
        assert pedido.status_code == 200
        assert textos.EDICTOS_APAGADO_WEB not in html, "no hicimos nada: no lo dice"
        assert "no hay nada para dejar de vigilar" in " ".join(html.split())
    assert repo.apagados == []


def test_un_token_que_no_existe_no_apaga_a_nadie(cliente):
    c, repo = cliente(None)
    assert c.get("/e/tok/apagar").status_code == 404
    assert c.post("/e/tok/apagar").status_code == 404
    assert repo.apagados == []


def test_UN_TOKEN_VENCIDO_IGUAL_DEJA_APAGAR(cliente):
    """El token de vista vence a los 30 días. Negarle la salida a alguien porque
    pasaron 30 días lo deja sin forma de parar los avisos, que es justo lo que
    esta ruta existe para no hacer. Es el criterio de la baja, que no vence
    nunca (sección 9): un unsubscribe que falla se convierte en denuncia de
    spam, y eso cuesta más que lo que el token protegía."""
    c, repo = cliente(dict(FILA, vence_at=datetime.datetime(2020, 1, 1)))
    assert c.post("/e/tok/apagar").status_code == 200
    assert repo.apagados == [(7, 11)]


def test_el_texto_es_EL_MISMO_que_el_del_bot():
    """No una segunda versión: es la misma operación y dice lo mismo (sección
    15). Dos redacciones del mismo hecho divergen solas."""
    assert textos.EDICTOS_APAGAR_CONFIRMAR.startswith("Si dejamos de vigilar ese nombre")
    assert "lo borramos" in textos.EDICTOS_APAGAR_CONFIRMAR
    assert textos.EDICTOS_APAGADO == "Listo, dejamos de vigilarlo y borramos el nombre."


def test_apagar_borra_el_nombre_y_los_avisos_pero_NO_las_dos_cuentas():
    """R8, la asimetría: las dos cuentas sobreviven a apagar, porque si se
    borraran, apagar y prender saltearía el límite del rastreo. Solo BORRAR TODO
    las borra, porque ahí la persona pidió que no quede nada.

    **LAS DOS CUENTAS SON `edictos_cambios_nombre` Y `edictos_busquedas`**, y
    esta línea decía `edictos_rastreos_usados` (16/10/2026, migración 026). Esa
    era la casa VIEJA del cupo: se mudó a `edictos_busquedas` el 27/09/2026
    (B284) y el 16/10 se descartó de la base. O sea que el test **afirmaba la
    asimetría de R8 sobre una tabla que no contaba nada** —se leía bien y
    verificaba media propiedad (14.3)—, y no se arregló de apuro: la
    reescritura espera a saber qué tiene que medir, que es lo que la 026 pedía.
    """
    hechas = []

    class Conn:
        def execute(self, sql, params=None):
            hechas.append(" ".join(sql.split()))

    repo_web.apagar_edictos(Conn(), 7, 11)
    tocadas = {s.split("from ")[1].split()[0] for s in hechas if "delete" in s}
    assert tocadas == {"edictos_avisos", "edictos_seguimientos"}
    for cuenta in ("edictos_cambios_nombre", "edictos_busquedas"):
        assert not any(cuenta in s for s in hechas), cuenta
