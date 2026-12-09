"""«Edicto erróneo» (B1055): la web en dos pasos y el aviso, con dobles. La parte con la base está en
`test_b1055_edicto_erroneo.py`. Datos inventados (R5)."""
import pytest

import sender.edictos as sender_edictos
import textos


class _RepoWeb:
    def __init__(self, fila, huellas=1):
        self.fila, self.huellas, self.marcados = fila, huellas, []

    def resolver_edicto(self, conn, token):
        return self.fila

    def edictos_del_aviso(self, conn, aviso_id):
        return self.huellas

    def descartar_edicto(self, conn, seg_id, aviso_id):
        self.marcados.append((seg_id, aviso_id))
        return self.huellas


def _cliente(monkeypatch, repo):
    from web import app as mod_app
    from tests import dobles
    monkeypatch.setattr(mod_app, "repo", repo)
    monkeypatch.setattr(mod_app.psycopg, "connect", lambda *a, **k: dobles.ConexionFalsa())
    app = mod_app.crear_app(dsn="postgresql://inventada/expe_test")
    app.config["TESTING"] = True
    return app.test_client()


FILA = {"token": "t", "usuario_id": 7, "aviso_id": 3, "seguimiento_id": 11}


def test_el_GET_solo_muestra_el_boton_y_el_POST_marca(monkeypatch):
    repo = _RepoWeb(FILA)
    c = _cliente(monkeypatch, repo)
    r = c.get("/e/tok/erroneo")
    assert r.status_code == 200 and textos.EDICTOS_ERRONEO in r.get_data(as_text=True)
    assert repo.marcados == [], "un escáner de correo hace GET: no puede marcar"
    r = c.post("/e/tok/erroneo")
    assert r.status_code == 200 and repo.marcados == [(11, 3)]
    assert "no te volveremos a avisar de este edicto" in r.get_data(as_text=True)


@pytest.mark.parametrize("solo", [True, False])
def test_solo_a_quien_vigila_el_nombre_se_le_dice_que_seguimos_mirando(monkeypatch, solo):
    c = _cliente(monkeypatch, _RepoWeb({**FILA, "solo_busqueda": solo}))
    antes = " ".join(c.get("/e/tok/erroneo").get_data(as_text=True).split())
    despues = " ".join(c.post("/e/tok/erroneo").get_data(as_text=True).split())
    for pagina in (antes, despues):
        assert "no te volveremos a avisar de este edicto." in pagina
    assert ("Seguimos vigilando tu nombre" in antes) is not solo
    assert ("Seguimos mirando los nuevos" in despues) is not solo


def test_un_aviso_de_expediente_no_marca_nada(monkeypatch):
    repo = _RepoWeb({**FILA, "seguimiento_id": None})
    c = _cliente(monkeypatch, repo)
    assert c.post("/e/tok/erroneo").status_code == 200
    assert repo.marcados == []


def test_un_aviso_sin_edictos_guardados_no_promete_nada(monkeypatch):
    repo = _RepoWeb(FILA, huellas=0)
    c = _cliente(monkeypatch, repo)
    cuerpo = c.get("/e/tok/erroneo").get_data(as_text=True)
    assert textos.EDICTOS_ERRONEO_SIN_MARCA_TITULO in cuerpo and "/erroneo" not in cuerpo
    assert "Listo" not in c.post("/e/tok/erroneo").get_data(as_text=True)


def test_un_token_que_no_existe_da_404(monkeypatch):
    c = _cliente(monkeypatch, _RepoWeb(None))
    assert c.get("/e/tok/erroneo").status_code == 404
    assert c.post("/e/tok/erroneo").status_code == 404


def test_el_correo_lleva_el_enlace_solo_si_se_lo_dan():
    aviso = {"id": 1, "usuario_id": 1, "destino_id": 1, "motivo": "nuevo", "suscripcion_id": None,
             "seguimiento_id": 2, "publicaciones": [5], "chat_id": "a@b.invalido", "destino_tipo": "email",
             "bloqueado_at": None, "reenvios": 0, "intentos": 0}
    enlace = "https://expe.invalido/e/TOK/erroneo"
    args = (aviso, "texto", "https://expe.invalido/e/V", "https://expe.invalido/e/A/apagar",
            "expe@expe.invalido", textos.PIE)
    con = sender_edictos.armar_correo(*args, erroneo=enlace)
    sin = sender_edictos.armar_correo(*args)
    cuerpo = lambda m: m.get_body(("plain",)).get_content()
    assert enlace in cuerpo(con) and textos.EDICTOS_ERRONEO_CORREO in cuerpo(con)
    assert "/erroneo" not in cuerpo(sin)


class _RepoSender:
    """Lo mínimo que `procesar` le pide al repositorio, con el token creado anotado."""

    def __init__(self, marcables):
        self.marcables, self.tokens = marcables, []

    def crear_token(self, conn, usuario_id, aviso_id):
        self.tokens.append(aviso_id)
        return f"tok{len(self.tokens)}"

    def alias_del_nombre(self, conn, seg_id):
        return None

    def nombre_es_solo_busqueda(self, conn, seg_id):
        return False

    def tiene_edictos_marcables(self, conn, aviso_id):
        return self.marcables

    def marcar_enviado(self, conn, aviso_id, proveedor_id):
        pass


class _Transporte:
    def __init__(self):
        self.mensajes = []

    def enviar(self, mensaje):
        self.mensajes.append(mensaje)
        from types import SimpleNamespace
        return SimpleNamespace(ok=True, proveedor_id="p", permanente=False, error=None, bloquea=False)


def _aviso_por_nombre():
    return {"id": 1, "usuario_id": 1, "destino_id": 1, "motivo": "nuevo", "suscripcion_id": None,
            "seguimiento_id": 2, "publicaciones": [5], "chat_id": "1", "destino_tipo": "telegram",
            "bloqueado_at": None, "reenvios": 0, "intentos": 0}


def test_telegram_lleva_el_boton_por_nombre_con_edictos_guardados_y_sin_ellos_no():
    for marcables in (True, False):
        t = _Transporte()
        r = sender_edictos.procesar(None, t, _aviso_por_nombre(), "https://expe.invalido", _RepoSender(marcables))
        assert r == "enviado"
        _, _, botones = t.mensajes[0]
        urls = [b["url"] for fila in botones for b in fila if "url" in b]
        assert any(u.endswith("/erroneo") for u in urls) is marcables
