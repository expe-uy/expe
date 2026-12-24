"""B360 parte 1: los huecos por los que se entra desde afuera.

**PEDIDO LITERAL DEL RESPONSABLE (14/10/2026):** «¿No debería hacer una revisión
profunda sobre posibles bugs que permitan hackeos externos a las páginas y bot
cuando estén en producción real?». Es **condición de lanzamiento**.

ESTE ARCHIVO ES LA PARTE MEDIBLE, y lo que vale de él no es que esté verde hoy:
es que **se ponga rojo el día que alguien abra uno de estos huecos**. Lo que no
se puede medir con una aserción —la configuración del servidor, el criterio de
un atacante— está en las partes 2 y 3 de B360.

**LO QUE ESTE ARCHIVO NO CUBRE, dicho entero porque es la mayor parte del
riesgo:** la configuración del servidor (ssh, firewall, TLS, HSTS, el formato
del log de nginx), que es la parte 2 y se mira con el responsable; y lo que un
atacante encuentre mirando con intención, que es la parte 3 y se hace en una
sesión sin este contexto.

    .venv/bin/python -m pytest tests/test_seguridad.py -q
"""
import re
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fechas                                       # noqa: E402
import marcado                                      # noqa: E402
import politicas                                    # noqa: E402
import textos                                       # noqa: E402
from web import glosario                            # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]

# EL TEXTO HOSTIL, UNO SOLO Y COMPARTIDO: cada pieza cubre un escape distinto
# —la etiqueta, el atributo con comillas, el `&` que puede romper una entidad, y
# un `onerror` que no necesita `<script>` para ejecutarse—.
HOSTIL = ('Vista <script>alert(1)</script> & "comillas" '
          '<img src=x onerror=alert(2)> &amp; \'simples\' téngase presente')


def etiquetas_de(html):
    """Las etiquetas HTML que quedaron en la salida, abiertas sin escapar.

    **ASÍ Y NO BUSCANDO «onerror=»**, que fue la primera versión y marcaba texto
    inofensivo: con el `<img` escapado, `onerror=alert(2)` queda como texto
    visible y no puede ejecutarse. Una aserción que grita por eso se deja de
    escuchar (14.3). Lo que de verdad importa es **qué etiquetas hay**: si las
    únicas son las nuestras, nada de lo que vino de afuera se interpreta.
    """
    return set(re.findall(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9]*)", html))


# --- (1) tokens ---------------------------------------------------------------


def test_los_tokens_tienen_256_bits_y_los_genera_una_sola_funcion():
    """`secrets.token_urlsafe(32)` son 32 bytes = 256 bits = 43 caracteres.

    **DE AHÍ SALE QUE NO HAGA FALTA COMPARARLOS EN TIEMPO CONSTANTE** (punto 1):
    no hay comparación propia —el token se busca con un `where token = %s`, o
    sea un lookup por índice— y un ataque de timing sobre eso tendría que
    adivinar primero el token. Con 256 bits no hay nada que enumerar.
    """
    assert len(secrets.token_urlsafe(32)) == 43
    fuentes = [p for p in RAIZ.rglob("*.py")
               if ".venv" not in p.parts and "tests" not in p.parts
               and "scripts" not in p.parts]
    cortos = []
    for p in fuentes:
        for n, linea in enumerate(p.read_text(encoding="utf-8").split("\n"), 1):
            m = re.search(r"token_urlsafe\((\d+)\)", linea)
            if m and int(m.group(1)) < 32:
                cortos.append(f"{p.relative_to(RAIZ)}:{n}: {m.group(0)}")
    assert not cortos, f"un token más corto que 32 bytes: {cortos}"


# --- (4) inyección ------------------------------------------------------------


def test_el_texto_del_poder_judicial_se_escapa_antes_de_entrar_al_html():
    """El decreto se inserta con `|safe` en dos plantillas, así que **lo que lo
    escapa es el glosario** y no Jinja. Si eso se rompe, un decreto con
    `<script>` llega a la página de la persona.

    **ESTE TEST EXISTE PORQUE NO HABÍA NINGUNO** (medido el 14/10/2026): el
    escapado funcionaba y nada lo verificaba, así que el día que alguien tocara
    el glosario o agregara un `|safe` no se enteraba nadie (14.8).
    """
    html, _ = glosario.resaltar(HOSTIL)
    # LA ÚNICA ETIQUETA ES LA NUESTRA: el `<a>` del término. Todo lo que vino de
    # afuera quedó como texto.
    assert etiquetas_de(html) == {"a"}, etiquetas_de(html)
    assert "&lt;script&gt;" in html, "el texto tiene que estar, escapado"
    assert '<a class="termino"' in html, "y el término sí es nuestro HTML"


def test_lo_que_escribe_la_persona_se_escapa_antes_de_ir_a_telegram():
    """Telegram recibe `parse_mode=HTML`, así que un alias con `<b>` cambiaría
    el formato del mensaje, y uno con una etiqueta abierta lo rompería: Telegram
    rechaza el mensaje entero y **el aviso no sale** (14.1)."""
    assert etiquetas_de(str(marcado.a_html(HOSTIL))) == set(), "quedó una etiqueta cruda"
    armado = marcado.armar("Hola {quien}", quien=HOSTIL)
    assert etiquetas_de(str(armado)) == set(), (
        f"una etiqueta de lo que escribió la persona llegó cruda: {etiquetas_de(str(armado))}")
    assert "&lt;script&gt;" in str(armado), "el texto llega, escapado"


def test_ninguna_consulta_arma_sql_con_lo_que_escribe_la_persona():
    """Los parámetros van con `%s` y los pone psycopg. Un f-string con una
    constante del código es otra cosa —hoy hay dos, con la lista de columnas— y
    eso no es inyectable: lo que no puede pasar es una variable de datos.
    """
    sospechosas = []
    # `db` ENTRA, Y LO MARCÓ EL VERIFICADOR (14/10/2026): el barrido recorría
    # cuatro directorios y dejaba afuera las migraciones, que son **lo único que
    # hace DDL**. Ahí hay un tercer f-string —`{TABLA}` en la 026— y es correcto,
    # porque `TABLA` es una constante literal del módulo; lo que no estaba era el
    # test que lo distinguiera de una variable de datos. `rglob` entra también a
    # `espera/`.
    for d in ("bot", "web", "worker", "sender", "db"):
        for p in (RAIZ / d).rglob("*.py"):
            texto = p.read_text(encoding="utf-8")
            for n, linea in enumerate(texto.split("\n"), 1):
                if re.search(r'execute\(\s*f["\']', linea):
                    # Un f-string en un execute: se acepta solo si lo que
                    # interpola es una CONSTANTE (mayúsculas), no un dato.
                    if not re.search(r"\{_?[A-Z][A-Z_]*\}", linea):
                        sospechosas.append(f"{p.relative_to(RAIZ)}:{n}: {linea.strip()[:70]}")
    assert not sospechosas, (
        "SQL armado con un f-string que no interpola una constante:\n  "
        + "\n  ".join(sospechosas))


# --- (8) dependencias ---------------------------------------------------------


def test_las_dependencias_estan_fijadas_y_no_en_rango():
    """Una dependencia que se mueve sola hace que la misma versión del código
    ande distinto en dos máquinas, sin que nadie vea un error (14.7)."""
    req = (RAIZ / "requirements.txt").read_text(encoding="utf-8")
    malas = []
    for linea in req.split("\n"):
        linea = linea.split("#")[0].strip()
        if not linea:
            continue
        if "==" not in linea:
            malas.append(linea)
    assert not malas, f"dependencias sin versión fija: {malas}"


@pytest.mark.skipif(not (RAIZ / ".venv" / "bin" / "pip-audit").exists(),
                    reason="pip-audit no está instalado: `pip install pip-audit`")
def test_ninguna_dependencia_tiene_una_vulnerabilidad_conocida():
    """B360 punto 8. **Se saltea si `pip-audit` no está**, y el salteo se ve al
    final de la corrida: un test que no corre es una regla sin verificar.
    """
    r = subprocess.run([str(RAIZ / ".venv" / "bin" / "pip-audit"), "--strict",
                        "-r", str(RAIZ / "requirements.txt")],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"pip-audit encontró algo:\n{r.stdout}\n{r.stderr}"


# --- B552: lo INSTALADO, no el árbol que `-r requirements.txt` resuelve --------

PISOS_TRANSITIVAS = {"certifi": (2026, 10, 19), "urllib3": (2, 8, 0), "werkzeug": (3, 1, 9)}


def _sin_red(r):
    """`pip-audit` no pudo consultar la base: es la red, no el repo (como en `cerrar.py`)."""
    salida = (r.stdout + r.stderr).lower()
    return r.returncode != 0 and ("connectionpool" in salida or "max retries" in salida
                                  or "timeout" in salida or "temporary failure" in salida)


def _version(texto):
    return tuple(int(x) for x in re.findall(r"\d+", texto)[:3])


def test_requirements_fija_las_transitivas_con_aviso_en_o_sobre_el_piso_arreglado():
    """B552. Sin esto el servidor queda con lo que `requests`/`flask` dejaron
    resolver el día de la instalación (27/10: seis avisos, auditoría en verde)."""
    fijadas = {}
    for linea in (RAIZ / "requirements.txt").read_text().splitlines():
        m = re.match(r"^([A-Za-z0-9._-]+)==([0-9][^\s#]*)", linea)
        if m:
            fijadas[m.group(1).lower()] = m.group(2)
    for nombre, piso in PISOS_TRANSITIVAS.items():
        assert nombre in fijadas, f"{nombre} no está fijada en requirements.txt"
        assert _version(fijadas[nombre]) >= piso, (nombre, fijadas[nombre], piso)


def test_el_cierre_instalado_incluye_las_transitivas_y_deja_afuera_las_herramientas():
    import dependencias_instaladas as d
    cierre = d.cierre_instalado(d.nombres_de_requirements((RAIZ / "requirements.txt").read_text()))
    for nombre in PISOS_TRANSITIVAS:
        assert nombre in cierre, f"{nombre} no entró al cierre: no se auditaría"
    assert "pytest" not in cierre and "pip-audit" not in cierre


def test_nombres_de_requirements_ignora_comentarios_y_extras():
    import dependencias_instaladas as d
    assert d.nombres_de_requirements("# x\npsycopg[binary]==3.3.5  # y\n\nFlask_X==1\n") == ["psycopg", "flask-x"]


@pytest.mark.skipif(not (RAIZ / ".venv" / "bin" / "pip-audit").exists(),
                    reason="pip-audit no está instalado: `pip install pip-audit`")
def test_lo_instalado_que_arrastra_requirements_no_tiene_vulnerabilidades(tmp_path):
    """B552. Se audita el freeze de lo instalado (`--no-deps`): es lo que corre."""
    import dependencias_instaladas as d
    f = tmp_path / "instalado.txt"
    f.write_text(d.freeze((RAIZ / "requirements.txt").read_text()))
    r = subprocess.run([str(RAIZ / ".venv" / "bin" / "pip-audit"), "--strict", "--no-deps", "--disable-pip",
                        "-r", str(f)], capture_output=True, text=True)
    if _sin_red(r):
        pytest.skip("sin red: no se pudo consultar la base de vulnerabilidades")
    assert r.returncode == 0, f"pip-audit encontró algo en lo instalado:\n{r.stdout}\n{r.stderr}"


@pytest.mark.skipif(not (RAIZ / ".venv" / "bin" / "pip-audit").exists(),
                    reason="pip-audit no está instalado: `pip install pip-audit`")
def test_la_auditoria_de_lo_instalado_se_pone_roja_con_certifi_viejo(tmp_path):
    """B552, la mutación hecha test: con `certifi==2026.7.22` en el freeze la
    auditoría TIENE que fallar. Si da verde, audita otra cosa."""
    f = tmp_path / "viejo.txt"
    f.write_text("certifi==2026.7.22\n")
    r = subprocess.run([str(RAIZ / ".venv" / "bin" / "pip-audit"), "--strict", "--no-deps", "--disable-pip",
                        "-r", str(f)], capture_output=True, text=True)
    if _sin_red(r):
        pytest.skip("sin red: no se pudo consultar la base de vulnerabilidades")
    assert r.returncode != 0 and "PYSEC-2026-4320" in r.stdout


# --- (1) enumeración y (2) aislamiento entre cuentas --------------------------
#
# Estos usan el montaje de `tests/test_web.py`: su `montar` y su `fila` ya
# arman la app con el repositorio falso. Importarlos es mejor que copiar el
# fixture, por lo de siempre: dos montajes divergen (14.4).

from test_web import fila, montar  # noqa: E402,F401  (el fixture entra por nombre)


# LAS RUTAS QUE EXIGEN EL TOKEN PARA MOSTRAR ALGO. `/v/{t}/faqs` y
# `/v/{t}/que-es` quedan afuera **y eso no es un hueco**: son las preguntas
# frecuentes, que son públicas, y el token solo decide el enlace de «Volver al
# expediente». `/e/{t}` va en `tests/test_edictos_*`, que es donde está su
# montaje: traerla acá habría pedido un segundo repositorio falso (14.4).
INSTANTE = datetime(2026, 10, 17, 15, 50, tzinfo=politicas.TZ)
RUTAS_CON_TOKEN = [
    "/v/{t}", "/v/{t}/actual", "/v/{t}/decretos", "/v/{t}/buscar-nombre",
    "/b/{t}", "/borrar/{t}", "/s/{t}",
]


@pytest.mark.parametrize("plantilla", RUTAS_CON_TOKEN)
def test_un_token_inventado_da_lo_mismo_en_todas_las_rutas(montar, plantilla):
    """B360 punto 1: la respuesta a un token que no existe **no puede depender
    de cuál sea**, porque entonces se puede buscar a tientas.

    Se compara el cuerpo entero: un mensaje distinto, o un 404 en una ruta y un
    200 en otra, es información sobre qué tokens existen.
    """
    # EL RELOJ VA CONGELADO (17/10/2026, CI rojo): toda página lleva «generada a
    # las HH:MM», y en el runner lento los cinco pedidos cruzaron el minuto: dos
    # cuerpos distintos por la hora, que el test leía como «depende del token».
    cliente, _ = montar(None, ahora=lambda: INSTANTE)    # el repositorio no encuentra nada
    vistas = {cliente.get(plantilla.format(t=secrets.token_urlsafe(32))).data
              for _ in range(5)}
    assert len(vistas) == 1, "la respuesta cambia entre tokens inventados"


@pytest.mark.parametrize("plantilla", RUTAS_CON_TOKEN)
def test_el_resultado_no_depende_de_la_hora_sino_solo_de_ella(montar, plantilla):
    """Con un reloj que avanza un MINUTO por pedido los cuerpos difieren, y
    **solo en la hora**: se reemplaza la hora que dibujó el reloj —no «la línea»—
    y el resto tiene que quedar idéntico. Una diferencia que dependiera del token
    seguiría saltando. (La entrada de la bandeja pedía que pasara sin normalizar;
    eso es imposible mientras la página lleve la hora, y quitarla del cuerpo era
    lo que la misma entrada prohibía.)"""
    relojes = iter(INSTANTE + timedelta(minutes=i) for i in range(5))
    cliente, _ = montar(None, ahora=lambda: next(relojes))
    cuerpos = []
    for _ in range(5):
        r = cliente.get(plantilla.format(t=secrets.token_urlsafe(32))).data.decode()
        for i in range(5):
            r = r.replace(fechas.con_hora(INSTANTE + timedelta(minutes=i)), "<HORA>")
        cuerpos.append(r)
    assert len(set(cuerpos)) == 1, "algo además de la hora cambia entre pedidos"


@pytest.mark.parametrize("plantilla", RUTAS_CON_TOKEN)
def test_el_404_de_un_token_inventado_no_contiene_ese_token(montar, plantilla):
    """B360 punto 1, la garantía real: la respuesta no repite lo que se pidió."""
    cliente, _ = montar(None, ahora=lambda: INSTANTE)
    token = secrets.token_urlsafe(32)
    r = cliente.get(plantilla.format(t=token))
    assert r.status_code == 404, "un token inventado es un 404"
    assert token not in r.data.decode()


def test_la_enumeracion_la_frena_el_limite_por_ip_y_eso_es_mejor_que_el_tiempo(montar):
    """El test de enumeración que pidió el responsable (punto 1), **y lo que
    midió no es lo que la consigna esperaba.**

    Pedir 1000 tokens inventados **no llega a 1000**: a los pocos cientos la app
    contesta **429**, porque el límite por IP ya está puesto. O sea que la
    defensa contra enumerar no es el tiempo constante —que acá no existe y no
    hace falta, porque no hay comparación propia: es un lookup por índice— sino
    que **no se puede preguntar tantas veces**.

    **ASÍ QUE ESTE TEST VERIFICA LAS DOS COSAS, en este orden:** que dentro del
    límite todo token inventado dé el mismo 404, y que pasado el límite aparezca
    el 429. Si alguien saca el límite, el segundo `assert` se pone rojo.

    EL TIEMPO SE MIRA CON UN MARGEN ANCHO, y el motivo va escrito: esto corre en
    una máquina compartida con el resto de la suite, así que un umbral fino daría
    rojos que no son del código (14.3). Lo que un margen ancho sí agarra es la
    clase de diferencia que importa: una comparación byte a byte.
    """
    cliente, _ = montar(None)
    tiempos, cuerpos, corte = [], set(), None
    for n in range(1000):
        t0 = time.perf_counter()
        r = cliente.get("/v/" + secrets.token_urlsafe(32))
        if r.status_code == 429:
            corte = n
            break
        assert r.status_code == 404, f"un token inventado dio {r.status_code}"
        tiempos.append(time.perf_counter() - t0)
        cuerpos.add(r.data)
    assert corte is not None, (
        "mil tokens inventados y ninguno dio 429: el límite por IP no está "
        "frenando la enumeración")
    assert len(cuerpos) == 1, "los 404 no son todos iguales"
    tiempos.sort()
    p50, p90 = tiempos[len(tiempos) // 2], tiempos[int(len(tiempos) * 0.9)]
    assert p90 < p50 * 20 + 0.05, (
        f"el tiempo depende del token: mediana {p50*1000:.2f} ms, p90 {p90*1000:.2f} ms")


def test_el_aviso_de_otra_cuenta_no_se_alcanza_por_id(montar):
    """B360 punto 2, la ruta que reenvía el enlace de un edicto: el `aviso` viene
    del cliente, y con el token de A no puede alcanzar el aviso de B.

    **404 Y NO 403**, que es lo que el responsable pidió: un 403 confirma que el
    recurso existe, y eso ya es información.
    """
    cliente, repo = montar(fila(), edictos=[{"aviso": 11, "huella": "h", "fechas": [],
                                             "publicaciones": [1], "hallado": None}])
    assert cliente.post("/v/tok/edicto/11/nuevo").status_code != 404, (
        "el aviso propio tiene que alcanzarse"
    )
    r = cliente.post("/v/tok/edicto/99/nuevo")      # 99 no es de este expediente
    assert r.status_code == 404, f"un aviso ajeno dio {r.status_code}"
    assert textos.LINK_INVALIDO_TITULO.encode() in r.data


# --- (5) cabeceras ------------------------------------------------------------


def test_ninguna_pagina_se_puede_meter_en_un_iframe(montar):
    """B360 punto 5: `frame-ancestors 'none'` en la CSP, que es lo que reemplaza
    a `X-Frame-Options`. **Las dos a la vez serían dos lugares con la misma
    política** (14.4), y la CSP gana donde se entienden las dos."""
    cliente, _ = montar(fila())
    for ruta in ("/", "/faqs", "/v/tok"):
        csp = cliente.get(ruta).headers["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in csp, ruta


def test_las_cabeceras_que_protegen_el_token_estan_en_toda_pagina(montar):
    """`same-origin` (B597) para que el token no viaje a OTRO sitio al seguir un enlace, `no-store`
    para que no quede en ningún caché, y `nosniff`."""
    cliente, _ = montar(fila())
    for ruta in ("/", "/faqs", "/v/tok", "/v/tok/decretos"):
        h = cliente.get(ruta).headers
        assert h["Referrer-Policy"] == "same-origin", ruta
        assert "no-store" in h["Cache-Control"], ruta
        assert h["X-Content-Type-Options"] == "nosniff", ruta


# --- (3) los botones del bot con un id de otra cuenta -------------------------
#
# Cada `callback_data` con un id viene del cliente: Telegram lo manda tal como
# estaba en el mensaje, y nada impide que alguien lo edite o reuse el de otro
# chat. **Lo que lo frena es que toda lectura filtre por la cuenta**, y esto es
# lo que lo ejerce callback por callback.

CALLBACKS_CON_ID = [
    "BAJA:{id}", "ULTIMOS:{id}", "VER_EXPEDIENTE:{id}", "VER_NOMBRE {id}",
    "BUSCAR ALIAS {id}", "BUSCAR APAGAR {id}", "BUSCAR CAMBIAR {id}",
]


@pytest.mark.parametrize("plantilla", CALLBACKS_CON_ID)
def test_un_callback_con_el_id_de_otra_cuenta_no_toca_nada(plantilla, monkeypatch):
    """B360 punto 3: con el id de otra cuenta, **respuesta neutra y nada
    tocado**.

    El id que se usa (99999) no existe para esta cuenta, que es exactamente el
    caso de un id ajeno: las lecturas filtran por `usuario_id`, así que un id de
    otro es indistinguible de uno que no existe — **y eso es lo correcto**, por
    lo mismo que el 404 y no el 403 en la web: contestar distinto confirmaría
    que existe.
    """
    import politicas as pol
    monkeypatch.setattr(pol, "EDICTOS_ACTIVO", True)
    import dobles
    from bot import sesion
    from test_bot_edictos import RepoEdictos, DOS_NOMBRES, UNA_BUSQUEDA

    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES],
                       busquedas=UNA_BUSQUEDA)
    antes = [dict(s) for s in repo._segs]
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1,
                         plantilla.format(id=99999), lambda i: {}, explicito=True)
    assert r, "una respuesta vacía deja la pantalla muda (14.5)"
    # NADA TOCADO: ninguna fila cambió y ninguna acción se registró sobre un id
    # que no es de esta cuenta.
    assert [dict(s) for s in repo._segs] == antes, "cambió una fila con un id ajeno"
    assert not [x for x in repo.ids if x[1] == 99999], (
        f"se actuó sobre el id ajeno: {[x for x in repo.ids if x[1] == 99999]}")


# --- (7) ningún GET actúa -----------------------------------------------------


# `/e/{t}/apagar` NO ESTÁ ACÁ Y YA ESTÁ CUBIERTA:
# `tests/test_edictos_apagar_web.py::test_el_GET_muestra_el_boton_y_NO_apaga`,
# con su propio montaje —esa ruta usa `resolver_edicto`, que el repositorio
# falso de la web no tiene—. Traerla habría pedido un segundo montaje del mismo
# endpoint, y dos montajes divergen (14.4). **Se nombra para que el barrido diga
# dónde está lo que no recorre.**
GETS_QUE_NO_ACTUAN = ["/b/{t}", "/borrar/{t}"]


@pytest.mark.parametrize("plantilla", GETS_QUE_NO_ACTUAN)
def test_ningun_get_de_un_enlace_del_correo_ejecuta_nada(plantilla, montar):
    """B360 punto 7, y es RFC 8058 aplicado a todo lo demás: **los escáneres de
    correo piden todos los enlaces del mensaje**, sin que nadie haga clic, y «no
    hay forma mecánica de distinguir» uno de una persona (sección 6.3).

    Así que el GET muestra una página con un botón y **no ejecuta**; lo que
    ejecuta es el POST. Una baja o un borrado disparado por un antivirus de
    correo deja a la persona sin enterarse de su juicio **y sin enterarse de que
    dejó de enterarse** (14.1).

    Lo que se mira es el EFECTO: que el repositorio no registre ninguna
    escritura, no que la plantilla tenga un botón.
    """
    cliente, repo = montar(fila(tipo="baja"))
    repo.escrituras = []
    cliente.get(plantilla.format(t="tok"))
    hechas = [x for x in getattr(repo, "escrituras", [])]
    assert not hechas, f"un GET escribió: {hechas}"


def test_bandit_no_encuentra_nada_de_severidad_alta():
    """B360 punto 8. **Se saltea si `bandit` no está**, y el salteo se ve al
    final de la corrida.

    SOLO SEVERIDAD ALTA, y el motivo va escrito: bandit marca por patrón, así que
    en media y baja da cosas que acá son correctas —un `assert` en un test, un
    `subprocess` con lista de argumentos— y un test que grita por eso se deja de
    escuchar (14.3). Lo que sí no puede haber es un hallazgo alto.
    """
    bandit = RAIZ / ".venv" / "bin" / "bandit"
    if not bandit.exists():
        pytest.skip("bandit no está instalado: `pip install bandit`")
    r = subprocess.run(
        [str(bandit), "-q", "-r", "bot", "web", "worker", "sender",
         "-ll", "-i", "--severity-level", "high", "-f", "txt"],
        capture_output=True, text=True, cwd=RAIZ)
    assert "Issue:" not in r.stdout, f"bandit encontró algo de severidad alta:\n{r.stdout}"


# --- (1 bis) el token no puede quedar en el log de nginx ----------------------


def test_el_log_de_nginx_enmascara_TODA_ruta_con_token():
    """B360 punto 1, ampliado por el responsable: «el access log de nginx y el
    journal de la web no pueden guardar la URL con token».

    **MEDIDO EN PRODUCCIÓN EL 14/10/2026: 12 líneas con un token en texto
    plano** —2 en el log vivo y 10 en dos rotados—, porque el `map` cubría
    `/v/`, `/b/` y `/s/` y **no** `/e/`, `/borrar/` ni los dos de verificación
    del alta. El de `/e/` es el que abre el nombre buscado.

    ESTE TEST SACA LAS RUTAS DEL CÓDIGO, no de una lista escrita acá: así, la
    próxima ruta con token que alguien agregue en `web/` aparece sola si el
    `map` no la cubre. Es la diferencia entre un test que verifica lo que había
    y uno que verifica lo que hay (14.5).
    """
    conf = (RAIZ / "despliegue" / "nginx" / "expe-log.conf").read_text(encoding="utf-8")
    # Los patrones del `map`, tal como los va a aplicar nginx.
    patrones = [re.compile(p) for p in re.findall(r"~\^(\S+)\s+\"", conf)]
    assert patrones, "no se encontró ningún patrón en el map del log"

    # LAS RUTAS SALEN DE `web/`: todo decorador con `<token>` adentro.
    rutas = set()
    for archivo in ("app.py", "alta.py"):
        texto = (RAIZ / "web" / archivo).read_text(encoding="utf-8")
        rutas |= set(re.findall(r'@(?:app|bp)\.(?:get|post|route)\("([^"]*<token>[^"]*)"',
                                texto))
    assert len(rutas) > 10, f"se encontraron pocas rutas con token: {len(rutas)}"

    sin_enmascarar = []
    for ruta in sorted(rutas):
        # La ruta como la ve nginx: el token es un valor concreto.
        concreta = re.sub(r"<[^>]+>", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", ruta)
        if not any(p.match(concreta) for p in patrones):
            sin_enmascarar.append(ruta)
    assert not sin_enmascarar, (
        "estas rutas dejan el token en el access log de nginx:\n  "
        + "\n  ".join(sin_enmascarar))


def test_la_app_dibuja_la_hora_del_reloj_que_se_le_inyecta(montar):
    """Sin esto los dos tests de arriba podrían pasar con el reloj real."""
    # B518: la hora pasó de la cabecera al pie de las páginas CON token, así que la página de un token que no
    # existe ya no la lleva; se mira una que sí.
    # B1333: el pie dice la hora de la última consulta, no la de ahora. El reloj inyectado se ve en el aviso de atraso:
    # con una consulta de hace una hora no sale, y con el mismo dato dos días después sí.
    chequeo = INSTANTE - timedelta(hours=1)
    aviso = textos.sin_consultar_desde(chequeo, False)
    cliente, _ = montar(fila(ultimo_chequeo_at=chequeo), ahora=lambda: INSTANTE)
    html = cliente.get("/v/tok").data.decode()
    assert textos.consultado_al_pie(chequeo) in html and aviso not in html
    cliente, _ = montar(fila(ultimo_chequeo_at=chequeo), ahora=lambda: INSTANTE + timedelta(days=2))
    assert aviso in cliente.get("/v/tok").data.decode()
