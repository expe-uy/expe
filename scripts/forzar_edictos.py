"""Fuerza contra la base de prueba lo que ningún test recorrió (BACKLOG).

Qué agrega sobre `tests/test_edictos_forzados.py`, que ya cubre los cuatro
estados y la lectura en vivo. Los tests sustituyen el borde del Poder Judicial
y verifican **qué estado cae**. Esto corre las dos cosas que los dobles no
pueden ver:

1. **la rotación con la ventana llena**, que borra archivos de verdad. Un
   borrado que nunca corrió es donde aparece el caso que ningún test previó, y
   el caso borde es el día que cae JUSTO en el inicio de la ventana: un `<` que
   fuera `<=` borra el más viejo que todavía sirve, y no lo nota nadie.
2. **el camino entero por HTTP, con Postgres en el medio**, que es lo que
   reproduce lo que ve la persona: la ruta, la plantilla y los límites
   juntándose. Es lo que hizo aparecer el bug del límite gastado una vez por
   publicación.

**Y muestra el texto de cada pantalla como sale**, no qué estado cayó: si los
tres estados de error dicen algo que le sirve a alguien es una pregunta de
texto, y para contestarla hay que leerlos.

Se niega a correr si la base no es de prueba (`bases.es_base_de_prueba`, el
mismo criterio del test de integración y de la ventana reducida).

El escenario es inventado entero (R5, `edictos_inventados`): usuario, destino,
nombre, IUE y publicación. **No toca lo que ya hay en la base**, que es el
estado de la prueba del flow y tiene un nombre real: se crea al lado y se borra
al terminar. La carpeta también es propia.

Uso:
    DATABASE_URL=postgresql:///expe_prueba EDICTOS_MESES_PRUEBA=1 \\
.venv/bin/python -m scripts.forzar_edictos
"""

import os
import pathlib
import re
import secrets
import sys
from datetime import date, timedelta

import psycopg
from psycopg.rows import dict_row

import bases


# --- El texto de la pantalla -------------------------------------------------

_BLOQUE = re.compile(r"</(p|h1|h2|h3|li|div|tr|form|section|details)>", re.I)


def como_se_ve(html):
    """El texto visible, como lo lee la persona. No es un parser: alcanza para
    leer el tono, que es para lo que se imprime."""
    t = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S | re.I)
    t = _BLOQUE.sub("\n", t)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = (t.replace("&nbsp;", " ").replace("&amp;", "&")
          .replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'")
          .replace("&quot;", '"').replace("&middot;", "·"))
    lineas = [re.sub(r"[ \t]+", " ", l).strip() for l in t.splitlines()]
    salida, blanco = [], False
    for l in lineas:
        if l:
            salida.append(l)
            blanco = False
        elif not blanco and salida:
            salida.append("")
            blanco = True
    return "\n".join(salida).strip()


def mirar(cliente, ruta, titulo, espera=None):
    """Imprime la pantalla como se ve, y verifica que sea la que se quiso.

    `espera` es un fragmento del texto del estado que este paso fuerza. Sin eso,
    un paso que no logró forzar lo que decía —el Poder Judicial contestando otra
    cosa, una dirección que sí contesta— imprime **otra pantalla bajo el título
    de la que se buscaba**, y eso se lee como el resultado. Es la forma del
    instrumento: lo que sale de acá es lo que después se reporta.
    """
    r = cliente.get(ruta)
    html = r.get_data(as_text=True)
    visible = como_se_ve(html)
    print("\n" + "=" * 78)
    print(titulo)
    print("=" * 78)
    print("HTTP %s · %d bytes" % (r.status_code, len(html)))
    if espera is not None:
        plano = " ".join(visible.split())
        # Hasta la primera marca, y no el bloque entero: los textos traen
        # `{enlace}` y `{hora}`, que la página reemplaza. Comparar el bloque
        # crudo daba NO SALIÓ sobre la pantalla correcta —el estado 2 es el único
        # con la marca en el primer bloque—, o sea un falso rojo del propio
        # chequeo (un instrumento corregido sigue sin verificar, y se
        # verifica en las dos direcciones).
        frase = " ".join(espera.split("\n\n")[0].split("{")[0].split())
        print("el estado que se quiso forzar: %s"
              % ("SALIÓ" if frase in plano else "NO SALIÓ ← la pantalla es otra"))
    print("-" * 78)
    print(visible)
    print("-" * 78)
    return html


class SesionContada:
    """Cuenta y delega. No es un doble: cada pedido va al `requests.Session`
    real con los mismos argumentos y devuelve lo que devuelve el real, así que
    no puede inventar ninguna conducta. Lo único que hace es anotar a qué host
    fue cada pedido, que es lo que permite decir cuántos le hicimos al Poder
    Judicial de verdad y cuántos fueron a una dirección muerta.
    """

    def __init__(self):
        import requests
        self._real = requests.Session()
        self.por_host = {}

    def __getattr__(self, nombre):
        return getattr(self._real, nombre)

    def _contar(self, url):
        import urllib.parse
        host = urllib.parse.urlsplit(url).hostname or "?"
        self.por_host[host] = self.por_host.get(host, 0) + 1

    def get(self, url, **kw):
        self._contar(url)
        return self._real.get(url, **kw)

    def post(self, url, **kw):
        self._contar(url)
        return self._real.post(url, **kw)



# --- El único doble, y su cruce contra el real (BACKLOG) ----------------

class ClienteVivo:
    """El ÚNICO doble del arnés, y está acá arriba para que se vea.

    Por qué no puede ser el real, y es estructural: para que la página acepte
    una publicación pedida en vivo, el número que vuelve tiene que ser el
    inventado, y eso solo lo puede decir algo nuestro. El Poder Judicial nunca
    va a contestar ese número.

    Qué devuelve el real, copiado de `archivo_edictos.Cliente.publicacion`:
    **TRES valores, `(estado, número, bytes)`**. Con dos, la página revienta al
    desempacar, y eso ya pasó acá (mirar la firma en vez de suponerla).
    """

    # Las fechas que le pidieron, para poder decir cuántas veces se usó.
    pedidos_hechos = []

    def __init__(self, session, pausa=None, dormir=None):
        self.session = session
        self.pedidos = 0

    def publicacion(self, fecha):
        """(estado, número de publicación, bytes del PDF), como el real."""
        import archivo_edictos
        import edictos_inventados as inventada
        ClienteVivo.pedidos_hechos.append(fecha)
        self.pedidos += 1
        return archivo_edictos.LEIDA, inventada.PUBLICACION, inventada.pdf()


def _forma(func):
    """Los parámetros de una función, sin `self`.

    Se descarta el primero SOLO si se llama `self`, y no siempre: descontarlo
    de prepo es lo que hizo que `tests/test_dobles_fieles.py` comparara mal un
    doble estático.
    """
    import inspect
    ps = list(inspect.signature(func).parameters.values())
    if ps and ps[0].name == "self":
        ps = ps[1:]
    return ps


def cruzar_firmas():
    """El doble contra lo que reemplaza. Devuelve la lista de diferencias.

    Lo que cubre: que la llamada que hace el sistema al real sirva igual para
    el doble —los mismos nombres en el mismo orden, y ningún parámetro que el
    doble exija y el real no—, y que el doble no invente métodos que el real no
    tiene.

    Lo que no cubre, y queda escrito porque es el caso que costó caro: **la
    conducta**. Un doble puede tener la firma perfecta y devolver dos valores
    donde el real devuelve tres, o lanzar donde el real declara que no lanza.
    Esto es un chequeo de cómo se declara algo, y esos pueden dar falso verde
   . Lo único que sostiene la conducta es abrir el real antes de
    escribir el doble.
    """
    import archivo_edictos
    real = archivo_edictos.Cliente
    problemas = []
    for nombre in ("__init__", "publicacion"):
        if not hasattr(real, nombre):
            problemas.append(f"el real ya no tiene {nombre}()")
            continue
        suyos = _forma(getattr(real, nombre))
        nuestros = _forma(getattr(ClienteVivo, nombre))
        if [p.name for p in nuestros] != [p.name for p in suyos]:
            problemas.append(
                f"{nombre}(): el doble toma {[p.name for p in nuestros]} y el "
                f"real {[p.name for p in suyos]}")
            continue
        vacio = __import__("inspect").Parameter.empty
        de_mas = [p.name for p, q in zip(nuestros, suyos)
                  if p.default is vacio and q.default is not vacio]
        if de_mas:
            problemas.append(
                f"{nombre}(): el doble exige {de_mas} y el real los tiene con "
                f"valor por defecto, así que rechaza llamadas que el real acepta")
    return problemas



# --- El escenario inventado --------------------------------------------------

def crear(conn, carpeta, inventada):
    """Devuelve (usuario_id, aviso_id, token). Todo inventado (R5)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("insert into usuarios default values returning id")
        usuario = cur.fetchone()["id"]
        cur.execute(
            "insert into destinos (usuario_id, tipo, valor, verificado_at,"
            " optin_texto) values (%s, 'telegram', %s, now(), 'prueba')"
            " returning id",
            (usuario, "inventado-%s" % secrets.token_hex(4)))
        destino = cur.fetchone()["id"]
        cur.execute(
            "insert into edictos_seguimientos (usuario_id, apellidos, nombres,"
            " ultima_publicacion_leida) values (%s, %s, %s, %s)",
            (usuario, inventada.APELLIDOS, inventada.NOMBRES,
             inventada.PUBLICACION))
        fecha = date.today() - timedelta(days=2)
        cur.execute(
            "insert into edictos_dias (fecha, estado, numero, bytes)"
            " values (%s, 'leida', %s, %s) on conflict (fecha) do update"
            " set numero = excluded.numero, estado = 'leida',"
            " bytes = excluded.bytes",
            (fecha, inventada.PUBLICACION, 1234))
        cur.execute(
            "insert into edictos_avisos (usuario_id, destino_id, motivo,"
            " publicacion_desde, publicacion_hasta, publicaciones, fechas,"
            " fecha_desde, fecha_hasta, estado)"
            " values (%s, %s, 'nuevo', %s, %s, %s, %s, %s, %s, 'enviado')"
            " returning id",
            (usuario, destino, inventada.PUBLICACION, inventada.PUBLICACION,
             [inventada.PUBLICACION], [fecha], fecha, fecha))
        aviso = cur.fetchone()["id"]
        token = secrets.token_urlsafe(32)
        cur.execute(
            "insert into edictos_tokens (token, usuario_id, aviso_id, vence_at)"
            " values (%s, %s, %s, now() + interval '30 days')",
            (token, usuario, aviso))
    inventada.escribir(carpeta, fecha)
    return usuario, aviso, token, fecha


def borrar(conn, usuario):
    with conn.cursor() as cur:
        cur.execute("delete from edictos_avisos where usuario_id = %s", (usuario,))
        cur.execute("delete from edictos_seguimientos where usuario_id = %s", (usuario,))
        cur.execute("delete from destinos where usuario_id = %s", (usuario,))
        cur.execute("delete from usuarios where id = %s", (usuario,))


# --- 1. La rotación con la ventana llena -------------------------------------

def forzar_rotacion(conn, carpeta, inventada):
    """Llena la ventana entera y rota de verdad, con archivos en disco.

    El caso que importa no es que borre lo viejo: es **el día que cae justo en
    el inicio de la ventana**. `rotar` compara con `<`, así que ese día se
    queda; con `<=` se borraría el más viejo que todavía sirve, y del lado de
    la persona eso es una publicación que la página pide en vivo sin
    necesidad, o que no puede mostrar. Nada falla.
    """
    import archivo_edictos
    hoy = date.today()
    desde = archivo_edictos.inicio_ventana(hoy)
    dias = (hoy - desde).days
    print("\n" + "=" * 78)
    print("1. LA ROTACIÓN CON LA VENTANA LLENA")
    print("=" * 78)
    print("ventana: %d días, del %s al %s" % (dias, desde, hoy))

    # La ventana entera, más tres de afuera y el borde exacto.
    fechas = [desde + timedelta(days=i) for i in range(dias + 1)]
    afuera = [desde - timedelta(days=i) for i in (1, 2, 30)]
    with conn.cursor() as cur:
        for i, f in enumerate(sorted(fechas + afuera)):
            inventada.escribir(carpeta, f)
            cur.execute(
                "insert into edictos_dias (fecha, estado, numero, bytes)"
                " values (%s, 'leida', %s, 999) on conflict (fecha) do update"
                " set estado = 'leida', numero = excluded.numero, bytes = 999",
                (f, 900000 + i))
    antes = sorted(p.name for p in carpeta.glob("*.pdf"))
    ocupa = sum(p.stat().st_size for p in carpeta.glob("*.pdf"))
    print("antes: %d publicaciones en disco, %.1f KB" % (len(antes), ocupa / 1024))
    print("  la más vieja: %s   el borde (inicio de ventana): %s"
          % (antes[0][:-4], desde))

    borrados = archivo_edictos.rotar(conn, carpeta, desde)

    quedaron = sorted(p.name[:-4] for p in carpeta.glob("*.pdf"))
    with conn.cursor() as cur:
        cur.execute("select min(fecha), max(fecha), count(*) from edictos_dias")
        mn, mx, n = cur.fetchone()
    print("\nDESPUÉS DE ROTAR:")
    print("  archivos borrados      %d   (esperaba %d)" % (borrados, len(afuera)))
    print("  quedaron en disco      %d" % len(quedaron))
    print("  el más viejo en disco  %s" % quedaron[0])
    print("  filas en edictos_dias  %d, del %s al %s" % (n, mn, mx))

    print("\nQUÉ SE VE:")
    ok_borde = quedaron[0] == desde.isoformat()
    print("  el día del borde (%s) %s" % (
        desde, "SIGUE en disco" if ok_borde else "SE BORRÓ ← el `<` es `<=`"))
    print("  los 3 de afuera       %s"
          % ("se borraron" if borrados == len(afuera) else "NO: borró %d" % borrados))
    print("  archivos y filas      %s"
          % ("coinciden" if n == len(quedaron) else
             "NO COINCIDEN: %d filas contra %d archivos" % (n, len(quedaron))))
    # Lo que la rotación NO toca, y conviene verlo: un archivo que no tiene la
    # forma del nombre no se mira siquiera.
    intruso = carpeta / "no-es-una-fecha.pdf"
    intruso.write_bytes(b"%PDF-1.4\n")
    archivo_edictos.rotar(conn, carpeta, desde)
    print("  un archivo con otro nombre: %s"
          % ("queda, no se toca" if intruso.exists() else "SE BORRÓ"))
    intruso.unlink(missing_ok=True)
    return len(quedaron)


# --- 2. El camino entero por HTTP --------------------------------------------

def forzar_pantallas(conn, carpeta, inventada, token, fecha, url):
    """Los cinco casos por HTTP, con un solo doble.

    Hasta hoy cada caso lo forzaba un lambda que reemplazaba a
    `consulta_edictos.consultar` o a `resultado_edictos.ubicacion`, y **cuatro de
    esos dobles no imitaban al real**: uno LANZABA donde el real declara y
    cumple "Nunca lanza" —y eso hizo diagnosticar un bug del sistema que no
    existía—, otro devolvía dos valores donde el real devuelve tres, otro parcheó
    un módulo que no estaba importado ahí, y el de la Ventanilla devolvía `None`,
    que el real **no devuelve nunca con una IUE**: devuelve un `Ubicacion`.

    Ahora cada caso se fuerza desde afuera, y el real corre entero:

    - **El estado 2 y la Ventanilla**, con la IUE inventada contra el real: ya
      está verificado que contesta la lista vacía y "no existe";
    - **El estado 3**, con una dirección que no contesta. El cliente real corre
      su propio `except` y devuelve lo que devuelve en producción. **Una
      dirección muerta no puede inventar una conducta**, que es lo único que un
      lambda sí puede;
    - **El estado 4**, sin nada: `armar` corta antes de consultar, así que con el
      límite gastado no hay a quién imitar;
    - **La publicación que vuelve con otro número**, pidiéndole al Poder Judicial
      la publicación real de esa fecha, que nunca va a traer el número inventado.

    Queda un solo doble, el de la lectura en vivo ACEPTADA, y el motivo es
    estructural: está escrito donde vive.
    """
    import archivo_edictos
    import consulta_edictos
    import politicas
    import textos
    import ventanilla
    from web import app as mod_app

    contada = SesionContada()
    app = mod_app.crear_app(dsn=url, sesion_pj=contada)
    app.config["TESTING"] = True
    c = app.test_client()

    # Una dirección que no contesta: un puerto cerrado en loopback. Nada escucha
    # ahí, así que `requests` falla de verdad y el estado lo decide la función
    # real. No sale de la máquina y no le pide nada al Poder Judicial.
    MUERTA = "http://127.0.0.1:1/"
    vivas = (consulta_edictos.URL, ventanilla.URL, archivo_edictos.URL)

    def limpiar_topes():
        with conn.cursor() as cur:
            cur.execute("delete from topes_por_hora")

    print("\n\n" + "=" * 78)
    print("2. LAS PANTALLAS, POR HTTP, CON POSTGRES EN EL MEDIO")
    print("=" * 78)
    print("La publicación está en disco y el nombre coincide. Lo que cambia en")
    print("cada caso es qué contesta el Poder Judicial, y cada caso se fuerza")
    print("desde afuera: la IUE inventada, una dirección que no contesta, o el")
    print("límite gastado. Un solo doble, al final, con su motivo.")

    try:
        # ESTADO 2: consultado y SIN RESULTADO. Sin doble: la IUE inventada
        # contra la consulta real, que ya se capturó contestando la lista vacía.
        limpiar_topes()
        mirar(c, "/e/%s" % token,
              "ESTADO 2 — consultado y SIN RESULTADO (el real, IUE inventada)",
              espera=textos.EDICTOS_PAGINA_SIN_RESULTADO)

        # ESTADO 3: no pudimos consultar. Sin doble: la dirección muerta.
        consulta_edictos.URL = ventanilla.URL = MUERTA
        limpiar_topes()
        mirar(c, "/e/%s" % token,
              "ESTADO 3 — NO PUDIMOS CONSULTAR (dirección que no contesta)",
              espera=textos.EDICTOS_PAGINA_SIN_CONSULTA)

        # ESTADO 4: el límite por token. Sin doble y sin nada: `armar` corta
        # antes de consultar, así que gastado el límite no se consulta a nadie.
        limpiar_topes()
        for _ in range(politicas.MAX_PREGUNTAS_EDICTO_HORA + 1):
            c.get("/e/%s" % token)
        mirar(c, "/e/%s" % token,
              "ESTADO 4 — LÍMITE POR TOKEN (después de %d aperturas)"
              % politicas.MAX_PREGUNTAS_EDICTO_HORA,
              espera=textos.EDICTOS_PAGINA_LIMITE.split("{hora}")[0])

        # La publicación que vuelve con otro número: el quinto caso, y
        # tampoco necesita doble. Se borra el PDF del disco —que es lo que hace
        # la rotación— y se le pide al Poder Judicial la publicación real de esa
        # fecha: su número no es el inventado, así que no se acepta. El PDF se
        # descarta sin extraer, porque el número se compara antes.
        limpiar_topes()
        archivo_edictos.URL = vivas[2]
        pdf = archivo_edictos.ruta(carpeta, fecha)
        pdf.unlink(missing_ok=True)
        print("\n(se borró %s del disco: la publicación rotó)" % pdf.name)
        mirar(c, "/e/%s" % token,
              "LA PUBLICACIÓN ROTÓ Y VUELVE CON OTRO NÚMERO (el real)",
              espera=textos.EDICTOS_PAGINA_NO_DISPONIBLE)

        # La lectura en vivo aceptada: **el único doble que queda.**
        # por qué no puede ser el real, y es estructural y no pereza: para que la
        # página acepte la publicación, el número que vuelve tiene que ser el
        # inventado (`edictos_inventados.PUBLICACION`), y eso solo lo puede decir
        # algo nuestro. El Poder Judicial nunca va a contestar ese número: es el
        # caso de arriba.
        # Qué devuelve el real, que es la superficie donde este doble ya falló
        # una vez: `archivo_edictos.Cliente.publicacion(fecha)` devuelve
        # **TRES valores, `(estado, número, bytes)`**, y `Cliente(session)` toma
        # la sesión. Con dos valores la página revienta al desempacar, y eso ya
        # pasó acá (mirar la firma en vez de suponerla). Las dos
        # alternativas para sacarlo mueven el riesgo sin sacarlo: una sesión
        # falsa imita una librería de terceros, y un servidor local obliga a
        # inventar la forma de la respuesta de GeneXus, y una forma mal inventada
        # produce una pantalla plausible, que es lo peor. Queda, y lo cruza.
        # El doble vive arriba, a la vista, y su firma se cruzó contra el real
        # al arrancar (`cruzar_firmas`).
        ClienteVivo.pedidos_hechos = pedidos = []

        guardado_cliente = mod_app.archivo_edictos.Cliente
        mod_app.archivo_edictos.Cliente = ClienteVivo
        limpiar_topes()
        mirar(c, "/e/%s" % token,
              "LA PUBLICACIÓN ROTÓ — se lee EN VIVO y se acepta (único doble)")
        print("el doble recibió %d pedido(s) de publicación: %s"
              % (len(pedidos), pedidos))
        mod_app.archivo_edictos.Cliente = guardado_cliente
    finally:
        consulta_edictos.URL, ventanilla.URL, archivo_edictos.URL = vivas
        inventada.escribir(carpeta, fecha)

    print("\n" + "=" * 78)
    print("PEDIDOS, POR HOST")
    print("=" * 78)
    for host, n in sorted(contada.por_host.items()):
        print("  %-42s %d  %s" % (host, n,
              "← no salió de la máquina" if host.startswith("127.") else ""))
    print("Los de 127.0.0.1 son la dirección muerta: cuentan como intento en")
    print("`metricas.PEDIDOS_PJ`, igual que un pedido que falla en producción.")


def main(argv=None, entorno=os.environ):
    url = entorno.get("DATABASE_URL", "")
    if not bases.es_base_de_prueba(url):
        print("Solo contra una base de prueba (_test, _integracion o _prueba). "
              "No se conectó a nada.", file=sys.stderr)
        return 2
    # El doble se cruza contra el real antes de tocar nada (backlog).
    # Un doble infiel acá no produce un test en rojo: produce una pantalla que
    # se cree y un informe que la describe. Por eso se niega a correr en vez de
    # avisar: un aviso en la salida de un script largo se lee después del daño.
    diferencias = cruzar_firmas()
    if diferencias:
        print("EL DOBLE YA NO IMITA AL REAL, así que no se corre nada:",
              file=sys.stderr)
        for d in diferencias:
            print("  -", d, file=sys.stderr)
        return 3
    carpeta = pathlib.Path(entorno.setdefault(
        "EDICTOS_ARCHIVO", "local/edictos-forzado"))
    carpeta.mkdir(parents=True, exist_ok=True)
    import edictos_inventados as inventada

    with psycopg.connect(url, autocommit=True) as conn:
        # La rotación toca `edictos_dias` entera, así que corre contra una base
        # de prueba y sobre lo que este script mismo escribió.
        with conn.cursor() as cur:
            cur.execute("select count(*) from edictos_dias")
            print("edictos_dias antes de empezar: %d filas" % cur.fetchone()[0])
        usuario = None
        try:
            forzar_rotacion(conn, carpeta, inventada)
            usuario, aviso, token, fecha = crear(conn, carpeta, inventada)
            forzar_pantallas(conn, carpeta, inventada, token, fecha, url)
        finally:
            if usuario is not None:
                borrar(conn, usuario)
            with conn.cursor() as cur:
                cur.execute("delete from edictos_dias where numero >= 900000"
                            " or numero = %s", (inventada.PUBLICACION,))
            for p in carpeta.glob("*.pdf"):
                p.unlink()
            print("\nescenario borrado, archivo limpio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
