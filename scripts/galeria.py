"""La galería de todo lo que pasa fuera de telegram, para revisarla mirando.

.venv/bin/python scripts/galeria.py [informes/galeria-AAAAMMDD]

Una corrida, una imagen de cada correo y de cada pantalla del recorrido web, con datos inventados enteros (R5), y un `indice.md` que dice qué es
cada una, en qué estado, y cuántos correos arma el código.

**Qué mira, y por qué no se arma a mano.** Unos dobles armados a mano no dibujan todos los estados. Acá los correos salen
de los productores reales (`sender/envio.py`, `sender/edictos.py`, `web/alta.py`) con sus dobles de prueba, interceptando `transporte.armar_mensaje*`,
que es por donde pasa TODO correo del sistema; y las pantallas, de los mismos escenarios que audita axe (`scripts/axe_paginas.py`), así que lo que
se mira y lo que se audita no pueden divergir.

**El conteo sale del código**: se cuentan las llamadas a `armar_mensaje(` y `armar_mensaje_simple(` en el código de producción, y el índice dice
cuáles dibujó la galería y cuáles no (con el motivo). Un correo nuevo que nadie sumó acá aparece como «sin dibujar»: no se pierde en silencio.

**Lo que no muestra**: cómo lo dibuja Gmail en Android u otro cliente real (queda para una prueba con un correo real) ni la
pantalla con JavaScript corriendo: las páginas se piden y se dibujan sin esperar sondeos.

Las imágenes son JPEG: 390 px de ancho en claro y oscuro, y 1280 px en claro para las páginas web. No se suben datos reales: nada de esto toca la
base ni el Poder Judicial.
"""
import re
import subprocess
import sys
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))
sys.path.insert(0, str(RAIZ / "scripts"))

import axe_paginas                                         # noqa: E402
import politicas                                           # noqa: E402
import test_envio                                          # noqa: E402
import textos                                              # noqa: E402
from _pytest.monkeypatch import MonkeyPatch               # noqa: E402
from sender import transporte                              # noqa: E402
from werkzeug.serving import make_server                   # noqa: E402

ANCHO_CORREO = 390
ANCHO_WEB = 1280
CALIDAD = 82


def _slug(texto):
    s = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:70]


# ---------------------------------------------------------------- Los correos, desde el código

def _llamadas_en_produccion():
    """Las llamadas a `armar_mensaje(` y `armar_mensaje_simple(` en el código que corre en producción (sin tests, scripts ni la definición)."""
    salida = []
    for ruta in sorted(RAIZ.rglob("*.py")):
        rel = ruta.relative_to(RAIZ).as_posix()
        if rel.startswith(("tests/", "scripts/", ".venv/", "local/", "informes/", "db/")):
            continue
        for n, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\barmar_mensaje(_simple)?\(", linea) and not linea.lstrip().startswith(("def ", "#")):
                salida.append((rel, n))
    return salida


class Captura:
    """Intercepta los dos armadores de mensajes: por ahí pasa todo correo del sistema."""

    def __init__(self):
        self.mensajes = []

    def __enter__(self):
        self._mp = MonkeyPatch()
        orig, orig_simple = transporte.armar_mensaje, transporte.armar_mensaje_simple

        def armar(*a, **k):
            m = orig(*a, **k)
            self.mensajes.append(m)
            return m

        def armar_simple(*a, **k):
            m = orig_simple(*a, **k)
            self.mensajes.append(m)
            return m

        self._mp.setattr(transporte, "armar_mensaje", armar)
        self._mp.setattr(transporte, "armar_mensaje_simple", armar_simple)
        return self

    def __exit__(self, *e):
        self._mp.undo()

    def tomar(self):
        salida, self.mensajes = self.mensajes, []
        return salida


def _html_de(msg):
    parte = msg.get_body(preferencelist=("html",))
    return parte.get_content() if parte is not None else None


def correos():
    """[(nombre, estado, mensaje o None, motivo si no se pudo)] y las llamadas que no dibujó."""
    salida = []
    hoy = date(2026, 9, 2)

    def sumar(nombre, estado, msgs, motivo=None):
        if not msgs:
            salida.append((nombre, estado, None, motivo or "no armó ningún mensaje"))
        for i, m in enumerate(msgs):
            salida.append((nombre, estado if len(msgs) == 1 else f"{estado} ({i + 1})", m, None))

    with Captura() as cap:
        # --- Los avisos de `sender/envio.py`: uno por cada motivo que tiene asunto en `textos.ASUNTOS` (la lista sale del código)
        movs_resolucion = [test_envio.mov(hoy, "Decreto", "123/2026"), test_envio.mov(hoy, "Oficina Actuaria")]
        movs_sin = [test_envio.mov(hoy, "Mesa De Giro"), test_envio.mov(hoy, "Oficina Actuaria")]
        movs_varios = [test_envio.mov(hoy - timedelta(days=n), t) for n, t in enumerate(("Decreto", "Notificaciones", "Mesa De Giro", "Casillero De Edictos"))]
        movs_varios[0]["decreto"] = "123/2026"
        for motivo, asunto in textos.ASUNTOS.items():
            variantes = [("", {}, movs_sin)]
            if motivo == textos.MOVIMIENTO:
                variantes = [("un día con resolución", {}, movs_resolucion), ("un día sin resolución", {}, movs_sin), ("varios días", {}, movs_varios)]
            for etiqueta, extra, movs in variantes:
                nombre = f"Aviso: {asunto}"
                try:
                    # `inactividad_archivo` NO es un motivo de la fila: es `inactividad` cuando el último día pasó por Archivo (`sender/envio.py`)
                    archivo = motivo == textos.INACTIVIDAD_ARCHIVO
                    with MonkeyPatch.context() as mp:
                        _, _, resultado = test_envio.correr(
                            mp, datos=dict({"motivo": textos.INACTIVIDAD if archivo else motivo, "nivel": "MAS", "destino_tipo": "email", "alias": "expediente 1"}, **extra),
                            movimientos=movs, tipos_ultimo_dia=("Archivo",) if archivo else ())
                    sumar(nombre, etiqueta or "motivo " + str(motivo), cap.tomar(), None if resultado == "enviado" else f"el despacho dio «{resultado}»")
                except Exception as e:  # noqa: BLE001: el motivo va al índice
                    cap.tomar()
                    sumar(nombre, etiqueta or "motivo " + str(motivo), [], f"no se pudo armar: {type(e).__name__}: {e}")

        # --- Los avisos de edictos de `sender/edictos.py`: por nombre, y de un expediente seguido
        from tests.test_b617_correos import RepoConBaja
        from tests.test_sender_edictos import TransporteCorreo, _aviso_correo
        from sender import edictos as sender_edictos
        for nombre, estado, kw in (
                ("Edictos: encontramos algo con el nombre", "una publicación", dict(seguimiento_id=9, motivo="nuevo", publicaciones=[1])),
                ("Edictos: búsqueda terminada", "con publicaciones leídas", dict(seguimiento_id=9, motivo="rastreo", publicaciones=[1133])),
                ("Edictos: búsqueda terminada", "sin resultados", dict(seguimiento_id=9, motivo="rastreo", publicaciones=[])),
                ("Edictos: novedades en un expediente que seguís", "por expediente seguido", dict(suscripcion_id=5, motivo="nuevo", publicaciones=[1]))):
            try:
                RepoConBaja.tokens, RepoConBaja.fallos = 0, []
                sender_edictos.procesar(None, None, _aviso_correo(**kw), "https://expe.com.uy", repo=RepoConBaja,
                                        transporte_correo=TransporteCorreo(), remitente="avisos@expe.com.uy")
                sumar(nombre, estado, cap.tomar())
            except Exception as e:  # noqa: BLE001
                cap.tomar()
                sumar(nombre, estado, [], f"no se pudo armar: {type(e).__name__}: {e}")

        # --- Las dos verificaciones del alta (`web/alta.py`): se piden por la web, con sus dobles
        for nombre, ruta, datos in (
                ("Verificación del alta de un expediente", "/alta", {"email": "ana@ejemplo.invalid", "iue": "999-99999/2099", "desde": "0"}),
                ("Verificación del alta de edictos", "/edictos/alta", {"email": "ana@ejemplo.invalid", "apellidos": "Inventado", "nombres": "Ana", "desde": "0"})):
            mp = MonkeyPatch()
            try:
                mp.setattr(politicas, "ALTA_WEB_ACTIVA", True)
                mp.setattr(politicas, "EDICTOS_ACTIVO", True)
                app = axe_paginas._montar_alta(mp)
                app.config["TESTING"] = True
                app.test_client().post(ruta, data=datos)
                sumar(nombre, "el correo que sale al pedir", cap.tomar())
            except Exception as e:  # noqa: BLE001
                cap.tomar()
                sumar(nombre, "el correo que sale al pedir", [], f"no se pudo armar: {type(e).__name__}: {e}")
            finally:
                mp.undo()

        # --- El recordatorio de audiencia: su armado vive en `sender/recordatorios._mandar`, que necesita una base; se arma acá con las MISMAS
        # funciones (`textos.audiencia_recordatorio`, `transporte.armar_mensaje`) y el mismo pegado. Es la única réplica de esta galería, y el índice lo dice.
        try:
            aud = {"fecha": date(2026, 11, 3), "hora": datetime(2026, 11, 3, 10, 0).time(), "decreto_fecha": date(2026, 10, 1)}
            enlace = "https://expe.com.uy/v/vistainventada/decretos"
            link_baja = "https://expe.com.uy/b/bajainventada"
            for antes in ("semana", "dia", "hora"):
                texto = textos.audiencia_recordatorio(antes, "mi juicio", aud, enlace)
                transporte.armar_mensaje("avisos@expe.com.uy", "ana@ejemplo.invalid", textos.AUDIENCIA_RECORDATORIO_ASUNTO,
                                         f"{texto}\n\n{textos.BAJA.format(link_baja=link_baja)}\n\n{textos.PIE}", link_baja)
                sumar("Recordatorio de una audiencia", f"{antes} antes (armado con las mismas funciones; el despacho necesita una base)", cap.tomar())
        except Exception as e:  # noqa: BLE001
            cap.tomar()
            sumar("Recordatorio de una audiencia", "—", [], f"no se pudo armar: {type(e).__name__}: {e}")
    return salida


# ---------------------------------------------------------------- Las imágenes

def _imagenes_correos(navegador, destino, filas):
    hechas = []
    for n, (nombre, estado, msg, motivo) in enumerate(filas, 1):
        if msg is None:
            hechas.append((nombre, estado, None, motivo))
            continue
        html = _html_de(msg)
        archivos = []
        for tema in ("light", "dark"):
            ctx = navegador.new_context(viewport={"width": ANCHO_CORREO, "height": 900}, color_scheme=tema)
            pag = ctx.new_page()
            pag.set_content(html)
            archivo = f"correo-{n:02d}-{_slug(nombre)}-{_slug(estado)}-{ANCHO_CORREO}-{'claro' if tema == 'light' else 'oscuro'}.jpg"
            pag.screenshot(path=str(destino / archivo), full_page=True, type="jpeg", quality=CALIDAD)
            archivos.append(archivo)
            ctx.close()
        hechas.append((nombre, estado, archivos, f"Asunto: «{msg['Subject']}»"))
    return hechas


def _imagenes_pantallas(navegador, destino):
    hechas = []
    for n, (nombre, ruta, preparar) in enumerate(axe_paginas.escenarios(), 1):
        mp = MonkeyPatch()
        servidor = None
        try:
            # Igual que el recorrido de axe: las dos puertas y el bot prendidos, que es como están en producción
            mp.setattr(politicas, "ALTA_WEB_ACTIVA", True)
            mp.setattr(politicas, "EDICTOS_ACTIVO", True)
            mp.setattr(politicas, "BOT_PUBLICO", True)
            app = preparar(mp)
            app.config["TESTING"] = True
            servidor = make_server("127.0.0.1", 0, app, threaded=True)
            threading.Thread(target=servidor.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{servidor.server_port}"
            archivos, estado = [], None
            for ancho, tema in ((ANCHO_CORREO, "light"), (ANCHO_CORREO, "dark"), (ANCHO_WEB, "light")):
                ctx = navegador.new_context(viewport={"width": ancho, "height": 900}, color_scheme=tema)
                pag = ctx.new_page()
                if isinstance(ruta, tuple):
                    _, r_, datos = ruta
                    resp = ctx.request.post(base + r_, form=datos)
                    estado = resp.status
                    pag.goto(base + "/robots.txt")
                    pag.set_content(resp.text())
                else:
                    estado = pag.goto(base + ruta).status
                    if "/e/" in ruta and "completo" not in ruta:
                        pag.wait_for_timeout(1500)
                archivo = f"pantalla-{n:02d}-{_slug(nombre)}-{ancho}-{'claro' if tema == 'light' else 'oscuro'}.jpg"
                pag.screenshot(path=str(destino / archivo), full_page=True, type="jpeg", quality=CALIDAD)
                archivos.append(archivo)
                ctx.close()
            hechas.append((nombre, ruta if isinstance(ruta, str) else f"{ruta[0]} {ruta[1]}", estado, archivos))
        finally:
            if servidor:
                servidor.shutdown()
            mp.undo()
    return hechas


def main(destino):
    from playwright.sync_api import sync_playwright
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    filas = correos()
    llamadas = _llamadas_en_produccion()
    with sync_playwright() as pw:
        navegador = pw.chromium.launch()
        correos_hechos = _imagenes_correos(navegador, destino, filas)
        pantallas = _imagenes_pantallas(navegador, destino)
        navegador.close()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=RAIZ, capture_output=True, text=True).stdout.strip()
    dibujados = [c for c in correos_hechos if c[2]]
    sin = [c for c in correos_hechos if not c[2]]
    L = [f"# Galería de lo que pasa fuera de Telegram ({date.today():%d/%m/%Y}, commit `{commit}`)", "",
         "Generada con `.venv/bin/python scripts/galeria.py` (un solo comando; se repite antes del despliegue y en el ensayo del 9/11). Datos inventados "
         "enteros (R5), sin tocar la base ni el Poder Judicial. JPEG: 390 px en claro y oscuro, y 1280 px en claro para las páginas web.", "",
         "**Lo que NO muestra:** cómo dibuja el correo Gmail en Android u otro cliente real (queda para una prueba con un correo real), ni las "
         "pantallas con JavaScript corriendo (se piden sin esperar sondeos).", "",
         "## Correos", "",
         f"**Cuántos arma el código:** {len(llamadas)} llamadas a `armar_mensaje(` o `armar_mensaje_simple(` en el código de producción:", ""]
    L += [f"- `{r}:{n}`" for r, n in llamadas]
    L += ["", f"La galería dibuja **{len(dibujados)} correos** de {len(correos_hechos)} intentos (`textos.ASUNTOS` trae {len(textos.ASUNTOS)} motivos de aviso, "
          "y los demás salen de los productores de edictos, del alta y del recordatorio de audiencia).", "",
          "**Correos internos que NO se dibujan** (van al responsable, texto plano, no son pantallas de la persona): `alertas.py`, el resumen diario "
          "(`resumen/job.py`) y el aviso del calendario vencido (`resumen/calendario_vencido.py`). **Tampoco el mensaje del formulario de contacto**, que llega "
          "a la casilla de quien opera expe (`web/contacto.py`).", "",
          "| n | correo | estado | asunto | 390 claro | 390 oscuro |", "|---|---|---|---|---|---|"]
    for n, (nombre, estado, archivos, extra) in enumerate(correos_hechos, 1):
        if archivos:
            L.append(f"| {n} | {nombre} | {estado} | {extra} | [{archivos[0]}]({archivos[0]}) | [{archivos[1]}]({archivos[1]}) |")
        else:
            L.append(f"| {n} | {nombre} | {estado} | SIN DIBUJAR: {extra} | — | — |")
    L += ["", "## Pantallas del recorrido web", "", "Salen de los escenarios de `scripts/axe_paginas.py`: lo que se mira es lo que audita axe.", "",
          "| n | pantalla | ruta | HTTP | 390 claro | 390 oscuro | 1280 claro |", "|---|---|---|---|---|---|---|"]
    for n, (nombre, ruta, estado, archivos) in enumerate(pantallas, 1):
        L.append(f"| {n} | {nombre} | `{ruta}` | {estado} | " + " | ".join(f"[{a}]({a})" for a in archivos) + " |")
    if sin:
        L += ["", "## Correos que el código arma y la galería no pudo dibujar", ""]
        L += [f"- {nombre} ({estado}): {extra}" for nombre, estado, _, extra in sin]
    (destino / "indice.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"{destino}/indice.md: {len(dibujados)} correos dibujados, {len(sin)} sin dibujar, {len(pantallas)} pantallas")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0] if args else f"informes/galeria-{date.today():%Y%m%d}")
