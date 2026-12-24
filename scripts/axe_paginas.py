"""Axe-core sobre cada página del sitio, en el banco.

.venv/bin/python scripts/axe_paginas.py [local/axe-informe.md]

Herramienta de taller, no producto («R8 gobierna el producto, no el
taller»): `playwright` y `axe-playwright-python` viven en `requirements-dev.txt` y
Chromium se baja con `python -m playwright install chromium`. El servidor no los
instala.

QUÉ HACE: monta la web con los MISMOS dobles de `tests/test_web.py` (repositorio
falso, consulta al PJ falsa, nada de base ni de red), la sirve en 127.0.0.1 y le
pasa axe a cada página, a dos anchos (1280 y 375) y en los dos temas (claro y
oscuro). No apunta a expe.com.uy ni al Poder Judicial. Todos los datos son
inventados enteros (R5).

Qué no puede ver, y hay que decirlo cada vez que se reporta: axe encuentra
una parte de los problemas (se suele citar un 30 a 40 %); el orden de foco real,
si un texto alternativo describe bien, si un encabezado dice lo que contiene y la
experiencia con un lector de pantalla quedan para una revisión con la pantalla
delante. **Un informe sin hallazgos no dice que la página sea accesible.**

El informe no lleva datos: por cada hallazgo, la regla, el impacto y el selector del
elemento. Nada del HTML de la página.
"""

import dataclasses
import sys
import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import dobles                                              # noqa: E402
import llano_ia                                            # noqa: E402
import politicas                                           # noqa: E402
import textos                                              # noqa: E402
import ventanilla                                          # noqa: E402
from _pytest.monkeypatch import MonkeyPatch                # noqa: E402
from sender import transporte                              # noqa: E402
from werkzeug.serving import make_server                   # noqa: E402
from web import app as mod_app                             # noqa: E402
from web import decreto as mod_decreto                     # noqa: E402

import test_alta                                           # noqa: E402
import test_b959_llano_ia as test_llano                    # noqa: E402
import test_vigilar_nombre_web as test_vigilar            # noqa: E402
import test_web                                            # noqa: E402
from web import alta as mod_alta                          # noqa: E402
from test_web import RepoFalso, fila, mov                  # noqa: E402

ANCHOS = (1280, 375)
TEMAS = ("light", "dark")
IMPACTOS = ("critical", "serious", "moderate", "minor")


def _montar(mp, f=None, movimientos=(), decretos=(), edictos=()):
    """El `montar` de los tests, sin pytest: deja la app lista para servir."""
    repo = RepoFalso(f, movimientos, None, decretos, edictos)
    mp.setattr(mod_app, "repo", repo)
    mp.setattr(mod_app, "bot_repo", repo)
    repo.despachados = []
    mp.setattr(mod_app.sender_envio, "despachar_ahora", lambda *a, **k: None)
    mp.setattr(mod_app.psycopg, "connect", lambda *a, **k: dobles.ConexionFalsa())
    mp.setattr(mod_decreto.pj, "consultar_decreto",
               lambda s, u, i, n: test_web.TEXTO_DECRETO)
    app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(),
                            transporte=transporte.TransporteFalso(),
                            remitente="avisos@ej.uy", base_url="https://ej.uy")
    return app, repo


class _Montar:
    """Imita al fixture `montar` para reusar `_montar_edicto` y `_con_edicto`."""

    def __init__(self, mp):
        self.mp = mp
        self.app = None

    def __call__(self, f=None, movimientos=(), **kw):
        self.app, repo = _montar(self.mp, f, movimientos, kw.get("decretos", ()),
                                 kw.get("edictos", ()))
        self.app.config["TESTING"] = True
        return self.app.test_client(), repo


def _montar_alta(mp, repo=None, base_url="https://ej.uy", remitente="avisos@ej.uy"):
    """El `montar` de `tests/test_alta.py`, sin pytest. La galería pasa el dominio de producción."""
    repo = repo or test_alta.RepoFalso()
    bot_repo = test_alta.BotRepoFalso()
    mp.setattr(mod_alta, "repo", repo)
    mp.setattr(mod_alta, "bot_repo", bot_repo)
    mp.setattr(mod_app, "repo", repo)
    repo.despachados = []
    mp.setattr(mod_app.sender_envio, "despachar_ahora", lambda *a, **k: None)
    mp.setattr(mod_app.psycopg, "connect", lambda *a, **k: dobles.ConexionFalsa())

    def consultar_iue(s, u, iue, timeout=None):
        return {"estado": test_alta.OK, "iue_consultada": iue,
                "movimientos": [{"fecha": "03/09/2026", "tipo": "Decreto",
                                 "sede": "Jdo.Ldo. Ejemplo 2ºT"}]}

    mp.setattr(mod_alta.pj, "consultar_iue", consultar_iue)
    # Los pedidos de acá se mandan sin navegador: nadie hace el cálculo de la prueba del envío.
    mp.setattr(mod_alta, "motivo_de_la_prueba", lambda conectar, form, ahora: None)
    return mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(),
                             transporte=transporte.TransporteFalso(),
                             remitente=remitente, base_url=base_url)


def _montar_vigilar(mp, vigilados=()):
    """`/v/tok/buscar-nombre`: las firmas son las de `tests/test_vigilar_nombre_web.py`."""
    app, repo = _montar(mp, fila(), [], [], [])
    repo.resolver = lambda conn, token, tipo: (
        dict(test_vigilar.FILA) if token == "tok" else None)
    mp.setattr(mod_app.bot_repo, "seguimiento_edictos", lambda conn, uid: None,
               raising=False)
    mp.setattr(mod_app.bot_repo, "cuantos_nombres_vigilados",
               lambda conn, uid: len(vigilados), raising=False)
    mp.setattr(mod_app.bot_repo, "nombres_vigilados",
               lambda conn, uid: list(vigilados), raising=False)
    return app


def _montar_cuenta(mp, vence_en_dias=10, expedientes=2):
    app, repo = _montar(mp, fila(), [], [], [])
    ahora = datetime.now(politicas.TZ)
    repo.cuenta_token = lambda conn, token: (
        {"token": token, "usuario_id": 5, "vence_at": ahora + timedelta(days=vence_en_dias)}
        if token == "tok" else None)
    repo.marcar_cuenta_usada = lambda conn, token: None
    # Con número, sede y último movimiento, como los trae la base. Los números son inventados (R5).
    inventados = [("1-12345/2025", "Jdo.Ldo. Ejemplo 2ºT", date(2026, 9, 3)), ("2-345/2099", None, None)]
    repo.expedientes_de_la_cuenta = lambda conn, uid: [
        {"suscripcion_id": 100 + n, "expediente_id": 50 + n, "iue_original": inventados[n % 2][0],
         "alias": f"Expediente {n + 1}", "iue": inventados[n % 2][0],
         "sede": inventados[n % 2][1], "ultimo_mov_at": inventados[n % 2][2]}
        for n in range(expedientes)]
    mp.setattr(mod_app.bot_repo, "token_de_vista",
               lambda conn, sus, vence, minimo_dias=0: "vista%d" % sus, raising=False)
    # La carátula en vivo, inventada: la página la pide al Poder Judicial y acá no hay ninguno.
    mp.setattr(mod_app.topes, "permitir_consulta", lambda conn: None, raising=False)
    mp.setattr(mod_app.metricas, "contar", lambda *a, **k: None, raising=False)
    mp.setattr(mod_app.chequeo.pj, "consultar_iue",
               lambda *a, **k: {"caratula": "PÉREZ, ANA C/ SOSA, LUIS - DAÑOS Y PERJUICIOS", "pedidos": 1}, raising=False)
    # «Lo último» de cada caja: movimientos y audiencias inventados.
    import audiencias_db
    from bot import repositorio as bot_repo_real
    repo.movimientos_para_ver = lambda conn, expediente_id: [
        mov("Decreto", "5/2026", fecha=date(2026, 9, 3)), mov("Mesa De Giro", fecha=date(2026, 9, 8))]
    repo.edictos_del_expediente = lambda conn, sid: []
    repo.expedientes_dejados_de_la_cuenta = lambda conn, uid: []
    mp.setattr(audiencias_db, "de_la_suscripcion", lambda conn, sid, hoy: [
        {"uid": "a1", "fecha": date(2027, 2, 12), "hora": time(10, 0)}], raising=False)
    mp.setattr(mod_app.bot_repo, "es_alias_automatico", bot_repo_real.es_alias_automatico, raising=False)
    mp.setattr(mod_app.bot_repo, "nombre_vigilado",
               lambda conn, uid, sid: {"id": sid, "alias": "nombre 1", "nombres": "Nombreinventado",
                                       "apellidos": "Apellidoinventado"}, raising=False)
    # Dos nombres: uno que apareció y otro que todavía no.
    mp.setattr(mod_app.bot_repo, "estado_vigilado", lambda conn, uid, sid: {
        "activado_at": ahora - timedelta(days=40), "rastreo_hecho_at": ahora, "nombre_desde": None, "sin_leer": 0,
        "token": "edictoinventado" if sid == 1 else None, "hallado_at": ahora - timedelta(days=3)}, raising=False)
    # Un nombre vigilado, con alias inventado.
    mp.setattr(mod_app.bot_repo, "nombres_vigilados",
               lambda conn, uid: [{"id": 1, "alias": "la tía", "solo_busqueda": False},
                                  {"id": 2, "alias": "el primo", "solo_busqueda": False}], raising=False)
    return app


def escenarios():
    """Una lista de (nombre, ruta, preparar) donde `preparar(mp)` monta el escenario
    y devuelve la app. Los pasos se corren de a uno: cada escenario monta lo suyo."""
    ahora = datetime.now(politicas.TZ)
    movs = [mov("Notificaciones", "123/2026"), mov("Mesa De Giro", fecha=date(2026, 9, 8))]
    base = dict(vence_at=ahora + timedelta(days=10),
                ultimo_chequeo_at=ahora - timedelta(hours=2), movimientos_totales=29)

    def expediente(f=None, **kw):
        def preparar(mp):
            app, repo = _montar(mp, f or fila(**base), movs,
                                [{"decreto": "123/2026", "fecha": date(2026, 9, 3)}], [])
            return app
        return preparar

    def edicto(estado="ok", **tok):
        def preparar(mp):
            m = _Montar(mp)
            if estado == "pj_caido":
                test_web._con_edicto(m, mp, consulta=test_web._consulta("error"),
                                     fila_token=test_web._token_edicto(**tok))
            else:
                test_web._con_edicto(m, mp, fila_token=test_web._token_edicto(**tok))
            return m.app
        return preparar

    def edicto_con_expedientes(numeros, seguidos=(), puede=True):
        """El edicto que NOMBRA expedientes (uno o dos), con la cuenta siguiendo algunos o ninguno. Sin esto el bloque `seguir-edicto`
        (el botón, la frase de las fuentes y los enlaces) no se dibujaría nunca: el edicto de los dobles no nombra ningún expediente."""
        def preparar(mp):
            m = _Montar(mp)
            test_web._con_edicto(m, mp, ficha=test_web._ficha_con(*numeros), fila_token=test_web._token_edicto())
            subs = [{"id": 700 + n, "iue": iue} for n, iue in enumerate(seguidos)]
            mp.setattr(mod_app.bot_repo, "suscripciones", lambda conn, uid: list(subs), raising=False)
            mp.setattr(mod_app.bot_repo, "puede_seguir", lambda conn, uid: puede, raising=False)
            mp.setattr(mod_app.bot_repo, "token_de_vista", lambda conn, sus, vence, minimo_dias=0: "vista%d" % sus, raising=False)
            return m.app
        return preparar

    def borrar_todo():
        """`/borrar/tok` lista, antes del botón, los expedientes y las audiencias que vienen: los pide al repositorio, a
        `bot_repo.suscripciones` y a `audiencias_db.del_usuario`, y acá van sus dobles."""
        def preparar(mp):
            app, repo = _montar(mp, fila(tipo="borrar", usado_at=None, **base), movs, [], [])
            repo.usuario_de = lambda conn, sus: 5
            mp.setattr(mod_app.bot_repo, "suscripciones", lambda conn, uid: [
                {"id": 3, "alias": "Expediente 1", "iue": "999-99999/2099"}], raising=False)
            mp.setattr(mod_app.audiencias_db, "del_usuario", lambda conn, uid, hoy: [
                {"alias": "Expediente 1", "iue": "999-99999/2099", "fecha": (ahora + timedelta(days=12)).date(),
                 "hora": time(10, 30), "anio_inferido": False, "decreto_fecha": date(2026, 9, 3)}])
            return app
        return preparar

    def sin_nada():
        def preparar(mp):
            app, _ = _montar(mp, None)
            return app
        return preparar

    por_iue = dict(suscripcion_id=3, iue="999-99999/2099", seguimiento_id=None,
                   motivo="expediente")
    lista = [
        # LAS PÚBLICAS
        ("portada", "/", sin_nada()),
        ("preguntas frecuentes", "/faqs", sin_nada()),
        ("privacidad (B636)", "/privacidad", sin_nada()),
        ("asesoramiento gratuito (B913)", "/ayuda-gratuita", sin_nada()),
        ("sobre expe", "/sobre-expe", sin_nada()),
        ("contacto (B627)", "/contacto", sin_nada()),
        ("cómo ver un expediente", "/como-ver-un-expediente", sin_nada()),
        ("edictos (información)", "/edictos", sin_nada()),
        ("alta de expediente, la pregunta de medios", "/alta", lambda mp: _montar_alta(mp)),
        ("alta de edictos, la pregunta de medios", "/edictos/alta", lambda mp: _montar_alta(mp)),
        ("alta de expediente (con un error)", ("POST", "/alta",
         {"email": "sin-arroba", "iue": "1-12345/2025"}), lambda mp: _montar_alta(mp)),
        ("alta de edictos (con un error)", ("POST", "/edictos/alta",
         {"email": "sin-arroba", "apellidos": "Inventado", "nombres": "Ana"}),
         lambda mp: _montar_alta(mp)),
        ("alta de expediente, el enlace del correo: ¿es tu expediente?", "/alta/verificar/tok",
         lambda mp: _montar_alta(mp, test_alta.RepoFalso(pendiente=test_alta.pendiente()))),
        ("alta de expediente, ¿es tu expediente? con un nombre que no vale", ("POST", "/alta/verificar/tok", {"alias": "2"}),
         lambda mp: _montar_alta(mp, test_alta.RepoFalso(pendiente=test_alta.pendiente()))),
        ("alta de edictos, verificar el correo", "/edictos/alta/verificar/tok",
         lambda mp: _montar_alta(mp, test_alta.RepoFalso(
             pendiente=test_alta.pendiente_edictos()))),
        ("tus expedientes (la cuenta)", "/m/tok", lambda mp: _montar_cuenta(mp)),
        ("tus expedientes, sin ninguno", "/m/tok", lambda mp: _montar_cuenta(mp, expedientes=0)),
        ("tus edictos (la cuenta)", "/m/tok/edictos", lambda mp: _montar_cuenta(mp)),
        ("configuración de la cuenta", "/m/tok/configuracion", lambda mp: _montar_cuenta(mp)),
        ("enlace de cuenta vencido", "/m/tok", lambda mp: _montar_cuenta(mp, vence_en_dias=-1)),
        # CON TOKEN
        ("el expediente", "/v/tok", expediente()),
        ("lo último", "/v/tok/actual", expediente()),
        ("lista de resoluciones", "/v/tok/decretos", expediente()),
        ("un decreto", "/v/tok/decreto/123%2F2026", expediente()),
        ("vigilar edictos", "/v/tok/buscar-nombre", lambda mp: _montar_vigilar(mp)),
        ("vigilar edictos, con dos nombres", "/v/tok/buscar-nombre", lambda mp: _montar_vigilar(
            mp, [{"id": 1, "alias": "Nombre 1"}, {"id": 2, "alias": "Nombre 2"}])),
        ("preguntas frecuentes con token", "/v/tok/faqs", expediente()),
        ("confirmar baja", "/b/tok", expediente(fila(tipo="baja", **base))),
        ("seguimiento", "/s/tok", expediente(fila(tipo="seguir", **base))),
        ("enlace inválido", "/v/tok", sin_nada()),
        ("enlace vencido", "/v/tok", expediente(fila(vence_at=ahora - timedelta(days=1)))),
        # Edictos: el resultado
        ("resultado de edictos por nombre", "/e/tok?completo=1", edicto()),
        ("resultado de edictos por nombre (con JavaScript)", "/e/tok", edicto()),
        ("resultado de edictos por IUE", "/e/tok?completo=1", edicto(**por_iue)),
        ("resultado de edictos con el PJ caído", "/e/tok?completo=1",
         edicto("pj_caido")),
        # Los pasos del recorrido que no tenían escenario (la galería los dibuja todos): «revisá tu correo» después de pedir el alta, el enlace de
        # verificación vencido, el contacto con error, borrar todo y la baja hecha.
        ("alta de expediente, revisá tu correo", ("POST", "/alta", {"email": "ana@ejemplo.invalid", "iue": "999-99999/2099", "desde": "0"}),
         lambda mp: _montar_alta(mp)),
        ("alta de edictos, revisá tu correo", ("POST", "/edictos/alta", {"email": "ana@ejemplo.invalid", "apellidos": "Inventado", "nombres": "Ana", "desde": "0"}),
         lambda mp: _montar_alta(mp)),
        ("alta de expediente, listo (después de confirmar que es el suyo)", ("POST", "/alta/verificar/tok", {}),
         lambda mp: _montar_alta(mp, test_alta.RepoFalso(pendiente=test_alta.pendiente()))),
        ("alta de expediente, enlace de verificación vencido o usado", "/alta/verificar/tok",
         lambda mp: _montar_alta(mp, test_alta.RepoFalso(pendiente=None))),
        ("contacto (con un error)", ("POST", "/contacto", {"nombre": "", "correo": "", "comentario": ""}), sin_nada()),
        ("borrar todo, confirmar", "/borrar/tok", borrar_todo()),
        ("borrar todo, «no borres nada»", "/borrar/tok/no", borrar_todo()),
        ("baja hecha", ("POST", "/b/tok", {}), expediente(fila(tipo="baja", **base))),
        # Los estados que los dobles de antes no producían (un edicto que nombra expedientes), con números inventados (R5)
        ("edicto que nombra un expediente que la persona sigue", "/e/tok?completo=1",
         edicto_con_expedientes([test_web.IUE_EDICTO], seguidos=[test_web.IUE_EDICTO])),
        ("edicto que nombra un expediente que la persona no sigue", "/e/tok?completo=1",
         edicto_con_expedientes([test_web.IUE_EDICTO])),
        ("edicto que nombra dos expedientes", "/e/tok?completo=1",
         edicto_con_expedientes([test_web.IUE_EDICTO, test_web.IUE_OTRA], seguidos=[test_web.IUE_OTRA])),
    ]
    return lista


# LOS ESTADOS: lo que aparece recién cuando la persona aprieta algo. Cada uno lleva en `preparar.paso` los gestos que
# llegan hasta él, y cada paso ESPERA lo que tiene que quedar a la vista: si no aparece, el guion falla en vez de medir otra
# pantalla. Van aparte de `escenarios()` porque la galería y los volcados dibujan sin apretar nada. El número es el inventado
# de los textos de usuario (R5).
IUE_ESTADOS = "1-12345/2025"
RESOLUCION = "3031/2026"
# Un resumen que `llano_ia.agrega_de_mas` o `atribuye_de_mas` descarta: es como se llega a «sin resumen».
RESUMEN_DESCARTADO = "El juzgado le da 10 días a la otra parte."


def _con_paso(preparar, paso):
    preparar.paso = paso
    return preparar


def _edicto_listo(p):
    p.wait_for_selector(".dia", timeout=20000)


def _preguntar(p):
    """Aprieta las dos preguntas al Poder Judicial y espera a que ninguna quede esperando."""
    _edicto_listo(p)
    botones = p.locator("[data-pj-que]").all()
    assert botones, "la página del edicto no dibujó sus preguntas"
    for boton in botones:
        boton.click()
        p.wait_for_function("() => [...document.querySelectorAll('.pj-espera')].every(e => e.hidden)", timeout=30000)


def _abrir_todo(p):
    p.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")


def _edicto_abierto(p):
    _preguntar(p)
    p.wait_for_selector("[data-pj-zona][data-lleno]", state="attached")
    assert not p.locator("[data-pj-zona][data-error]").count(), "«abierto» no es el estado de error"
    _abrir_todo(p)


def _edicto_pedido_fallido(p):
    """El pedido falla, sale el mensaje y vuelve el botón."""
    p.route("**/e/tok/pj**", lambda ruta: ruta.fulfill(status=502, body=""))
    _preguntar(p)
    p.wait_for_selector("[data-pj-zona][data-error]", state="attached")
    assert all(b.is_visible() for b in p.locator("[data-pj-que]").all()), "con el error el botón vuelve"
    _abrir_todo(p)


def _edicto_pj_caido(p):
    """El servidor contesta, y lo que dice es que el Poder Judicial no respondió."""
    _preguntar(p)
    p.wait_for_selector("[data-pj-zona][data-error]", state="attached")
    assert all(b.is_visible() for b in p.locator("[data-pj-que]").all()), "con el error el botón vuelve"
    _abrir_todo(p)


def _explicar(p):
    p.get_by_role("button", name=textos.EXPLICACION_BOTON_IA).first.click()


def _con_resumen(p):
    _explicar(p)
    p.wait_for_selector(".llano__entendio")


def _sin_resumen(p):
    _explicar(p)
    p.get_by_text(textos.LLANO_IA_SIN_RESUMEN).wait_for()


def _cargando(p):
    # El pedido de `llano.js` no contesta nunca: queda la espera a la vista todo lo que tarde axe. El guion va adentro de
    # una función: suelto, Playwright llamaría al doble y esperaría su promesa para siempre.
    p.evaluate("() => { window.fetch = () => new Promise(() => {}); }")
    _explicar(p)
    p.locator("form[data-llano] [aria-busy=true]").first.wait_for(state="visible")


def _preparar_edicto(caido=False):
    def preparar(mp):
        # El banco contesta en el acto: sin esto, cada pregunta espera 3 s por pasada y el test no entra en el cierre.
        mp.setattr(politicas, "SEGUNDOS_ENTRE_SONDEOS_EDICTO", 1)
        montar = _Montar(mp)
        token = test_web._token_edicto()
        ficha = dataclasses.replace(test_web._ficha(), iue=IUE_ESTADOS, todas=(IUE_ESTADOS,))
        test_web._con_edicto(montar, mp, ficha=ficha, fila_token=token,
                             consulta=test_web._consulta("error") if caido else None)
        if caido:
            mp.setattr(test_web.mod_resultado, "ubicacion",
                       lambda session, iue: ventanilla.Ubicacion(ventanilla.NO_DISPONIBLE))
        mp.setattr(mod_app.bot_repo, "suscripciones", lambda conn, uid: [], raising=False)
        mp.setattr(mod_app.bot_repo, "puede_seguir", lambda conn, uid: True, raising=False)
        return montar.app
    return preparar


def _preparar_explicacion(respuesta):
    def preparar(mp):
        mp.setattr(llano_ia, "habilitado", lambda entorno=None: True)
        mp.setattr(llano_ia, "cliente_del_entorno", lambda: test_llano.Modelo(respuesta))
        montar = _Montar(mp)
        movs = [mov("Decreto", RESOLUCION, date(2026, 9, 8))]
        montar(fila(iue=IUE_ESTADOS), movs, decretos=[{"decreto": RESOLUCION, "fecha": date(2026, 9, 8)}])
        mp.setattr(mod_decreto.pj, "consultar_decreto", lambda s, u, i, n: test_llano.CORTA)
        return montar.app
    return preparar


def estados():
    """Los escenarios con gestos: mismo formato que `escenarios()`, y `preparar.paso(pagina)` después de abrir."""
    lista = [
        ("edicto, plegado", "/e/tok", _con_paso(_preparar_edicto(), _edicto_listo)),
        ("edicto, abierto", "/e/tok", _con_paso(_preparar_edicto(), _edicto_abierto)),
        ("edicto, el pedido al Poder Judicial falla", "/e/tok", _con_paso(_preparar_edicto(), _edicto_pedido_fallido)),
        ("edicto, el Poder Judicial no responde", "/e/tok", _con_paso(_preparar_edicto(caido=True), _edicto_pj_caido)),
    ]
    for pagina, ruta in (("el expediente", "/v/tok"), ("un decreto", "/v/tok/decreto/" + RESOLUCION)):
        for estado, respuesta, paso in (("con resumen", test_llano.RESUMEN, _con_resumen),
                                        ("sin resumen", RESUMEN_DESCARTADO, _sin_resumen),
                                        ("cargando", test_llano.RESUMEN, _cargando)):
            lista.append((f"{pagina}, explicar: {estado}", ruta, _con_paso(_preparar_explicacion(respuesta), paso)))
    return lista


def ESPERA_ERROR(nombre):
    """Las pantallas de error SON la página a auditar: un enlace inválido o vencido
    es lo que ve la persona cuando algo salió mal."""
    return "inválido" in nombre or "vencido" in nombre or "error" in nombre


# Las etiquetas de las reglas WCAG de nivel A y AA (2.0, 2.1 y 2.2). Sin ellas axe corre también sus buenas
# prácticas, que no son criterios de la norma; con ellas, "cero violaciones" quiere decir cero de los criterios A y AA que axe sabe mirar.
ETIQUETAS_WCAG_A_AA = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]


def revisar(lista, informe, anchos=None, temas=None, etiquetas=None, texto_al_200=False):
    """`anchos`, `temas`, `etiquetas` y `texto_al_200` son; sin ellos, es lo de siempre.

    `texto_al_200` agranda el texto de la raíz al doble (el 200 % de WCAG 1.4.4) y suma un hallazgo `desborde-horizontal` si la
    página se sale del ancho: a 320 px es la reflujo de 1.4.10, y con el texto al doble es lo que se rompe primero."""
    from axe_playwright_python.sync_playwright import Axe
    from playwright.sync_api import sync_playwright

    por_pagina = []
    sin_auditar = []
    with sync_playwright() as pw:
        navegador = pw.chromium.launch()
        axe = Axe()
        for nombre, ruta, preparar in lista:
            mp = MonkeyPatch()
            servidor = None
            try:
                # Las dos puertas, prendidas: al lanzar lo estarán, y apagadas
                # sus páginas redirigen y no se auditarían.
                mp.setattr(politicas, "ALTA_WEB_ACTIVA", True)
                mp.setattr(politicas, "EDICTOS_ACTIVO", True)
                # El día del lanzamiento se prenden las dos llaves; las páginas de acción preguntan por el medio.
                mp.setattr(politicas, "BOT_PUBLICO", True)
                app = preparar(mp)
                app.config["TESTING"] = True
                servidor = make_server("127.0.0.1", 0, app, threaded=True)
                hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
                hilo.start()
                url = f"http://127.0.0.1:{servidor.server_port}{ruta}"
                hallazgos = {}
                estado = None
                for ancho in (anchos or ANCHOS):
                    for tema in (temas or TEMAS):
                        ctx = navegador.new_context(
                            viewport={"width": ancho, "height": 900},
                            color_scheme=tema,
                            bypass_csp=texto_al_200)   # La CSP no deja inyectar el estilo; solo la saltea la pasada que inyecta
                        pagina = ctx.new_page()
                        if isinstance(ruta, tuple):
                            # Un post que devuelve el formulario con su error: se pide
                            # con la API del contexto y el HTML se pone en la página
                            # (el estilo va inline, así que se ve igual).
                            _, r_, datos = ruta
                            base_ = f"http://127.0.0.1:{servidor.server_port}"
                            resp = ctx.request.post(base_ + r_, form=datos)
                            estado = resp.status
                            pagina.goto(base_ + "/robots.txt")
                            pagina.set_content(resp.text())
                        else:
                            respuesta = pagina.goto(url)
                            estado = respuesta.status
                        if "/e/" in ruta and "completo" not in ruta and not hasattr(preparar, "paso"):
                            # La página busca en segundo plano y sondea cada 3 s
                            pagina.wait_for_timeout(1500)
                        if estado >= 500 or (estado == 404 and not ESPERA_ERROR(nombre)):
                            ctx.close()
                            break
                        if hasattr(preparar, "paso"):
                            preparar.paso(pagina)
                        if texto_al_200:
                            pagina.add_style_tag(content="html { font-size: 200% !important; }")
                            pagina.wait_for_timeout(200)
                            if pagina.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 1"):
                                d = hallazgos.setdefault(("desborde-horizontal", "serious"), {
                                    "ayuda": "con el texto al 200 % la página se sale del ancho", "donde": set(), "nodos": set()})
                                d["donde"].add(f"{ancho} px, {tema}, texto al 200 %")
                        opciones = {"runOnly": {"type": "tag", "values": etiquetas}} if etiquetas else None
                        resultado = axe.run(pagina, options=opciones)
                        for v in resultado.response["violations"]:
                            clave = (v["id"], v["impact"])
                            d = hallazgos.setdefault(clave, {
                                "ayuda": v["help"], "donde": set(), "nodos": set()})
                            d["donde"].add(f"{ancho} px, {tema}")
                            for n in v["nodes"]:
                                d["nodos"].add(" ".join(map(str, n["target"])))
                        ctx.close()
                if estado >= 500 or (estado == 404 and not ESPERA_ERROR(nombre)):
                    sin_auditar.append((nombre, ruta, estado))
                else:
                    por_pagina.append((nombre, ruta, estado, hallazgos))
            finally:
                if servidor:
                    servidor.shutdown()
                mp.undo()
        navegador.close()
    return por_pagina, sin_auditar


def escribir(por_pagina, sin_auditar, salida):
    hoy = date.today().strftime("%d/%m/%Y")
    L = [f"# Accesibilidad con axe-core ({hoy})", "",
         "Banco local con datos inventados (R5), `scripts/axe_paginas.py`. "
         "Anchos 1280 y 375 px, temas claro y oscuro.", "",
         "**Lo que esto NO cubre:** axe encuentra una parte de los problemas. El orden de "
         "foco real, si un texto alternativo describe bien, si un encabezado dice lo que "
         "contiene y el uso con un lector de pantalla quedan para una revisión con la "
         "pantalla delante. **Cero hallazgos no es «es accesible».** Ningún texto del "
         "sitio afirma que se cumple WCAG.", ""]
    total = {i: 0 for i in IMPACTOS}
    for nombre, ruta, estado, hall in por_pagina:
        ruta = ruta if isinstance(ruta, str) else f"{ruta[0]} {ruta[1]}"
        L += [f"## {nombre}", f"Ruta de prueba: `{ruta}` (HTTP {estado})", ""]
        if not hall:
            L += ["Sin hallazgos de axe.", ""]
            continue
        for (regla, impacto), d in sorted(
                hall.items(), key=lambda kv: IMPACTOS.index(kv[0][1] or "minor")):
            total[impacto or "minor"] += 1
            L += [f"- **{impacto}** · `{regla}` — {d['ayuda']}. "
                  f"Se ve en: {', '.join(sorted(d['donde']))}.",
                  "  Elementos: " + ", ".join(f"`{n}`" for n in sorted(d["nodos"])[:8])
                  + (" …" if len(d["nodos"]) > 8 else "")]
        L.append("")
    if sin_auditar:
        L += ["## No auditadas", ""]
        L += [f"- {n} (`{r if isinstance(r, str) else r[1]}`): HTTP {e}"
              for n, r, e in sin_auditar]
        L.append("")
    L += ["## Resumen (reglas distintas por página, sumadas)", ""]
    L += [f"- {i}: {total[i]}" for i in IMPACTOS]
    Path(salida).write_text("\n".join(L) + "\n", encoding="utf8")
    return total


if __name__ == "__main__":
    salida = sys.argv[1] if len(sys.argv) > 1 else "local/axe-informe.md"
    por_pagina, sin_auditar = revisar(escenarios() + estados(), salida)
    total = escribir(por_pagina, sin_auditar, salida)
    print(salida, total, "no auditadas:", [n for n, _, _ in sin_auditar])
