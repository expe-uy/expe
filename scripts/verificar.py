"""Una sola forma de preguntar si los tests pasan: el código de salida.

    python3 scripts/verificar.py [argumentos de pytest]
    python3 scripts/verificar.py --mutar archivo buscar reemplazar -- [argumentos de pytest]
    python3 scripts/verificar.py --r5 (antes de cada commit; frena con código 1)

Por qué existe: decidir leyendo la salida en vez del código de salida da lo contrario de lo
que pasa. `pytest | tail -5 && commit` (verificar: permitido — es el ejemplo del error) commitea
con tests en rojo, y buscar "failed" en la última línea falla porque ahí `conftest.py` imprime
los tests salteados. Acá la decisión sale de `returncode` y de nada más: la salida
se guarda solo para mostrarla.

`--mutar` rompe el archivo, corre los tests, y exige verde antes y rojo con la
mutación. El archivo queda como estaba, pase lo que pase.
"""
import ipaddress
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def limpiar_pyc(raiz=RAIZ):
    """El bytecode viejo hace que un test corra el código de antes."""
    for d in pathlib.Path(raiz).rglob("__pycache__"):
        if ".venv" not in d.parts:
            shutil.rmtree(d, ignore_errors=True)


class Colgado(Exception):
    """Una corrida de pytest que pasó el tope de tiempo.

    Es una excepción y no un `verde=False`, y esa es toda la decisión
    (parte 2). Un test colgado NO es un test que falla: para
    el harness de mutaciones, `verde_mutado=False` significa «la mutación la
    agarró el test», o sea SOSTENIDA. Si un cuelgue se devolviera como rojo, el
    catálogo afirmaría que una regla está verificada **porque su test no
    terminó**, que es la peor clase de falso verde de todo el proyecto.

    EL CASO: la mutación «el guion sigue desde la copia» dejó al guion de
    juguete haciendo `exec sh "$0"`, que vuelve a entrar en el mismo `case` y
    se re-ejecuta para siempre. El test no falló: se colgó. **Seis horas de
    cierre, y lo que se veía era «la corrida tarda».** Y al matar el pytest a
    mano, el harness lo leyó como rojo y lo contó como SOSTENIDA.
    """


# El tope, y de dónde sale el número: la mutación más lenta que este proyecto
# midió tardó **casi nueve minutos** al 100 % de CPU («un test que solo
# cuesta cuando falla»), y la suite entera tarda unos 220 s. Veinte minutos deja
# las dos adentro con margen y corta un cuelgue en vez de dejarlo seis horas.
TOPE_SEGUNDOS = 1200


# --- El grupo de procesos, y por qué no alcanza matar al hijo -----------------
# Una corrida cortada por afuera antes de su tope puede dejar procesos vivos por
# horas, con el padre muerto (PPID 1): `subprocess.run(timeout=...)` mata al
# HIJO DIRECTO, y el nieto —el `sh` del guion de juguete— queda huérfano y
# sigue. Un TERM al harness no corre ningún `finally`. Así que el hijo se lanza
# en **su propio grupo de procesos** (`start_new_session=True`, que con eso
# vuelve al PID el líder del grupo) y lo que se mata es **el grupo entero**:
# `killpg` llega al nieto aunque el hijo haya terminado.
# Y se mata el grupo también en el camino normal, no solo en el tope: un pytest
# que termina puede dejar un nieto vivo.
ESPERA_TRAS_SENAL = 1.0

# Los PIDs de los pytest vivos que lanzó este proceso. Es lo que miran el
# centinela y la limpieza de restos de `cerrar.py`: **por PID y nunca por
# nombre**, que es el instrumento prohibido del proyecto.
HIJOS = set()
CENTINELA = RAIZ / "local" / ".mutaciones-en-curso"
_CORTE_PUESTO = False


def matar_grupo(pid, espera=ESPERA_TRAS_SENAL):
    """TERM al grupo de `pid`, KILL a lo que quede. Devuelve qué señales mandó.

    El grupo es `pid` y no `os.getpgid(pid)`: el hijo se lanza con
    `start_new_session`, así que es el líder y el número coincide. Preguntarle
    `getpgid` sirve solo mientras el hijo vive, y **el caso que esto arregla es
    el hijo muerto con un nieto vivo**, que es cuando `getpgid` ya falla.
    """
    mandadas = []
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            return mandadas
        mandadas.append("TERM" if sig == signal.SIGTERM else "KILL")
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            time.sleep(0.05)
            try:
                os.killpg(pid, 0)
            except OSError:
                return mandadas
    return mandadas


def anotar_hijo(pid):
    """Suma el PID a los vivos y lo deja en el centinela, si hay centinela.

    El centinela es el único lugar que sobrevive al proceso, y por eso los
    hijos van ahí: si algo mata al harness, el que viene necesita saber **qué
    PIDs lanzó** para limpiarlos por PID. La primera y la segunda línea no se
    tocan: la primera es el contrato que lee el hook `PreToolUse`.
    """
    HIJOS.add(pid)
    _escribir_hijos()


def olvidar_hijo(pid):
    HIJOS.discard(pid)
    _escribir_hijos()


def _escribir_hijos():
    if not CENTINELA.exists():
        return  # Una corrida sin centinela no inventa uno
    lineas = CENTINELA.read_text(encoding="utf-8").splitlines()
    if len(lineas) < 2:
        return
    CENTINELA.write_text(centinela_texto(lineas[0].strip(), lineas[1].strip()),
                         encoding="utf-8")


def _al_cortar(sig, marco):
    """TERM o INT al harness: se lleva a los hijos y a sus nietos, y después
    levanta una excepción, para que corran los `finally` que restauran.

    No se restaura la acción por defecto ni se re-manda la señal: el proceso moriría SIN
    DESENROLLAR, y el `finally` de `mutar` y el de `mutaciones.py` —lo único que devuelve el
    archivo mutado a su contenido— no correrían. El árbol quedaría mutado con el centinela como
    única marca.

    Una excepción y no `sys.exit` directo: `SystemExit` y `KeyboardInterrupt`
    atraviesan los `except Exception` de quien está en medio, y suben por los
    `finally` de todos. El código de salida es el convencional (128 + señal), así
    que quien espera a este proceso distingue «lo cortaron» de «falló».
    """
    for pid in sorted(HIJOS):
        matar_grupo(pid)
    HIJOS.clear()
    if sig == signal.SIGINT:
        raise KeyboardInterrupt
    raise SystemExit(128 + sig)


def _instalar_corte():
    global _CORTE_PUESTO
    if _CORTE_PUESTO:
        return
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, _al_cortar)
    except ValueError:
        return  # No es el hilo principal: no es su trabajo
    _CORTE_PUESTO = True


def correr(args, cwd=RAIZ, tope=TOPE_SEGUNDOS):
    """(verde, salida). Verde es el código de salida en cero: la salida no
    decide nada.

    Pasado `tope`, mata el GRUPO del pytest y levanta `Colgado`: quien llama
    tiene que decidir qué hacer, y lo único que no puede hacer es tratarlo como
    rojo.
    """
    limpiar_pyc(cwd)
    proc = subprocess.Popen([sys.executable, "-m", "pytest", "-q", "--no-header",
                             "-p", "no:cacheprovider", *args],
                            cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    anotar_hijo(proc.pid)
    _instalar_corte()
    try:
        try:
            salida, err = proc.communicate(timeout=tope)
        except subprocess.TimeoutExpired:
            matar_grupo(proc.pid)
            try:
                salida, err = proc.communicate(timeout=ESPERA_TRAS_SENAL * 10)
            except subprocess.TimeoutExpired:
                salida, err = "", ""
            raise Colgado(f"pytest pasó los {tope} s con {' '.join(map(str, args))}")
    finally:
        # El grupo se limpia siempre: un pytest que terminó bien puede dejar un nieto vivo.
        matar_grupo(proc.pid)
        olvidar_hijo(proc.pid)
    return proc.returncode == 0, salida + err


def centinela_texto(pid, archivo):
    """El contenido del centinela de mutaciones: **el PID primero**.

    Vive acá y no en el harness, y es a propósito: el harness no tiene tests
    —es una decisión escrita, no una deuda— y esta línea es **el contrato que
    lee el hook `PreToolUse`**: primera línea = PID de quien está mutando. Sin
    el PID, el hook no puede distinguir «hay una corrida viva» de «quedó a
    medias», que son dos hechos distintos: uno manda a esperar y el otro a
    restaurar a mano.

    Lo trajo una mutación NO EJERCIDA: la primera versión escribía
    el PID dentro del harness, y la mutación que lo sacaba no ponía en rojo a
    nadie, porque los tests del hook escriben su propio centinela de juguete.
    La salida no fue aflojar el test: fue mover la decisión a un lugar donde se
    la puede probar, que es la regla del núcleo con UNA definición.

    Y después del PID y la ruta van los hijos, uno por línea, con la forma
    `hijo <PID>`: son los pytest que esta corrida lanzó, y es lo
    único que le queda al que viene para limpiar **por PID** los restos de una
    corrida que se cortó. El hook lee `head -1`, así que las líneas de más no
    le cambian nada, y sin hijos vivos el texto es el de siempre.
    """
    hijos = "".join(f"hijo {h}\n" for h in sorted(HIJOS))
    return f"{pid}\n{archivo}\n{hijos}"


def mutar(archivo, buscar, reemplazar, args, cwd=RAIZ, tope=TOPE_SEGUNDOS):
    """"sostenida", "no la ejerce", "rojo antes", "patrón ausente" o "colgó"."""
    ruta = pathlib.Path(cwd) / archivo
    original = ruta.read_text()
    if original.count(buscar) != 1:
        return "patrón ausente"
    verde_antes, _ = correr(args, cwd, tope)
    if not verde_antes:
        return "rojo antes"
    try:
        ruta.write_text(original.replace(buscar, reemplazar))
        verde_mutado, _ = correr(args, cwd, tope)
    except Colgado:
        return "colgó"          # NUNCA "sostenida": ver la clase Colgado
    finally:
        ruta.write_text(original)
    return "no la ejerce" if verde_mutado else "sostenida"


# R5: cómo se reconoce una IUE inventada. Una sola definición para el escaneo
# que frena los commits y para `tests/test_garantias.py`. Había dos:
# acá, cuatro IUEs escritas a mano; allá, la regla del año imposible más los
# ejemplos del manual. La más estricta ganaba en el commit y obligó a cambiar un
# test que ya cumplía la regla.
# La regla: el año hace imposible el expediente. No hay expedientes de 2099 ni
# de 2088, así que una IUE con esos años no puede coincidir con la de nadie.
ANIOS_INVENTADOS = {"2099", "2088"}
# Lo que no puede seguir la regla, enumerado con su motivo.
IUES_PERMITIDAS = {
    # Ejemplos del manual del web service del PJ (manualWebService.pdf),
    # ficticios de origen pero con años reales. Verificados en el PDF. `0024-000012/2014` es la forma con ceros del mismo ejemplo.
    "0024-000012/2014", "0024-12/2014", "2-123/2010", "2-174/2010",
    # Ilustran el patrón del escaneo o el parser. No son expedientes.
    "02-12345/2020", "1234-5/2020", "2345-6/2020",
}


# El ejemplo de los textos: sede 1, NÚMERO 12345, AÑO 2025.
# Lo que lo sostiene: se verificó a mano que ese expediente no existe, y 2025
# es un año cerrado para la numeración, así que no va a existir. Un número
# verosímil enseña el formato; el 999-99999 se leía como relleno. La excepción es
# EXACTA, el IUE entero: el mismo par con otro año, u otra sede con ese número,
# siguen siendo una IUE posible y el escaneo los frena.
IUE_DE_EJEMPLO = "1-12345/2025"


def inventada(iue):
    """True si la IUE no puede ser la de nadie: año imposible, el ejemplo de los
    textos (exacto, con su año), o enumerada."""
    iue = iue.replace(" ", "")
    _, _, anio = iue.rpartition("/")
    return (anio in ANIOS_INVENTADOS or iue == IUE_DE_EJEMPLO
            or iue in IUES_PERMITIDAS)


# Sin dígitos pegados antes ni después: "12345-6/2020" no es una IUE con otra
# pegada, es un número inventado más largo (tests/test_bot.py).
_IUE = re.compile(r"(?<![0-9])[0-9]{1,4} *- *[0-9]{1,6} */ *[0-9]{4}(?![0-9])")
_TOKEN = re.compile(r"[0-9]{6,12}:[A-Za-z0-9_-]{35}")

# La dirección del servidor y la llave ssh no van en el repo, porque el repo se publica.
# Viven en `local/servidor.env`, fuera del repo, y un comando las nombra con `$EXPE_SERVIDOR` y `$EXPE_CLAVE`.
# Se frenan tres cosas:
# - una IPv4 pública (las de documentación, privadas y locales pasan);
# - el nombre que Lightsail le pone a sus llaves;
# - los valores reales de `servidor.env`, si el archivo está en esta máquina.
# Los valores se leen en memoria y nunca se imprimen. En CI el archivo no está, y valen las dos primeras.
SERVIDOR_ENV = pathlib.Path(os.environ.get("EXPE_SERVIDOR_ENV", pathlib.Path.home() / "expe" / "local" / "servidor.env"))
_IPV4 = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])")
_LLAVE_LIGHTSAIL = re.compile(r"Lightsail[A-Za-z]*Key[A-Za-z0-9_-]*\.pem")
# Las IP públicas que pasan son exactas, y cada una lleva su motivo.
IPS_PERMITIDAS = {
    "200.40.202.163": "a donde resolvía el DNS del Poder Judicial: es de la fuente, no nuestro",
    "1.2.3.4": "un ejemplo que un informe cuenta que se sacó de un comentario",
}
# El respaldo toma la llave de `$EXPE_CLAVE`; no hay archivo que la nombre, así que no hay excepción.


def valores_del_servidor(ruta=None):
    """Los valores reales de `servidor.env`: la dirección sin el usuario y el nombre de la llave. Vacío si no está."""
    try:
        texto = pathlib.Path(ruta or SERVIDOR_ENV).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()
    valores = set()
    for linea in texto.splitlines():
        m = re.match(r"\s*(?:export\s+)?(EXPE_SERVIDOR|EXPE_CLAVE)=(.*)", linea)
        if not m:
            continue
        valor = m.group(2).strip().strip("\"'")
        valor = valor.rpartition("@")[2] if m.group(1) == "EXPE_SERVIDOR" else valor.rpartition("/")[2]
        if len(valor) >= 6:
            valores.add(valor)
    return valores


def hallazgos_del_servidor(texto, reales=frozenset(), ruta=""):
    """Lo que dice dónde está el servidor o cómo se entra: una lista de motivos, sin el valor."""
    hallazgos = []
    for m in _IPV4.finditer(texto):
        try:
            ip = ipaddress.ip_address(m.group())
        except ValueError:
            continue
        if ip.is_global and m.group() not in IPS_PERMITIDAS:
            hallazgos.append("una IP pública (va en $EXPE_SERVIDOR)")
    if _LLAVE_LIGHTSAIL.search(texto):
        hallazgos.append("el nombre de la llave (va en $EXPE_CLAVE)")
    if any(v in texto for v in reales):
        hallazgos.append("un valor de servidor.env")
    return sorted(set(hallazgos))
_DATOS = (".json", ".csv", ".log", ".xml", ".env")
# La única configuración que es un `.json` y va al repo:
# la del hook `Stop`, que Claude Code exige en ese formato. Se amplía la lista
# y no se cambia lo que la viola porque no hay forma de expresarla de otra
# manera, que es lo que decide entre las dos. Va por RUTA EXACTA y no
# por directorio: un `.json` de datos colgado de `.claude/` sigue frenando el
# commit, y `tests/test_garantias.py` además exige que ahí adentro no haya
# nada que no sean hooks.
# Los `.json` que sí pasan, cada uno con su motivo y ninguno por comodidad. El
# escaneo frena todo archivo de datos, que es lo correcto —la lista es de lo que
# PASA— y ampliarla es la puerta que desactiva un test de R5 sin que se
# note, así que se amplía solo cuando lo que la viola es correcto Y
# necesario, Y la ampliación va con una aserción que la acote.
_CONFIGURACION = (
    ".claude/settings.json",
    # El directorio de asesoramiento jurídico gratuito que
    # publica el pie de los avisos. **Es contenido de producto, como los
    # textos**, no un volcado: tiene que estar versionado para que el despliegue
    # lo lleve. **y lo que acota la excepción es un test, no esta línea**:
    # `tests/test_recursos.py` exige que no traiga ninguna IUE, ningún nombre
    # con forma de carátula y ningún correo cuya parte local parezca de una
    # persona —la regla de que un correo es de una oficina solo si su parte
    # local lo dice—. Verificado: los 16 recursos no traen ni el
    # bloque `personas`.
    "datos/recursos_legales.json",
    # Los nombres de los defensores de ese directorio, aparte para que el repo público no los lleve (no está en `publico/permitidos.txt`).
    # Son funcionarios publicados por la fuente oficial, y lo que acota la excepción es `tests/test_recursos.py`: cada persona tiene cargo.
    "datos/defensorias-personas.json",
)


def escanear_r5(rutas):
    """Lo que no puede entrar al repo: IUEs que no son de las inventadas,
    tokens de bot y archivos de datos. Lista vacía si está limpio.

    Por qué es una función. El escaneo de R5 se escribía a mano en
    cada comando, y una vez imprimió un hallazgo y el commit salió igual: lo
    miraba una persona, no el código de salida.
    """
    hallazgos = []
    reales = valores_del_servidor()
    for ruta in map(pathlib.Path, rutas):
        if not ruta.is_file():
            continue
        if ruta.suffix in _DATOS and not str(ruta).endswith(_CONFIGURACION):
            hallazgos.append(f"{ruta}: archivo de datos")
            continue
        try:
            texto = ruta.read_text()
        except UnicodeDecodeError:
            continue
        for m in _IUE.finditer(texto):
            iue = m.group().replace(" ", "")
            if not inventada(iue):
                hallazgos.append(f"{ruta}: IUE {iue}")
        if _TOKEN.search(texto):
            hallazgos.append(f"{ruta}: token de bot")
        hallazgos += [f"{ruta}: {h}" for h in hallazgos_del_servidor(texto, reales, ruta)]
    return hallazgos


def archivos_a_commitear(cwd=RAIZ):
    """Lo que entraría con `git add -A`, más lo que ya está en el índice."""
    rutas = set()
    r = subprocess.run(["git", "add", "-An", "--dry-run", "."], cwd=cwd,
                       capture_output=True, text=True, check=True)
    rutas |= {l[len("add '"):-1] for l in r.stdout.splitlines() if l.startswith("add '")}
    r = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=cwd,
                       capture_output=True, text=True, check=True)
    rutas |= set(r.stdout.split())
    return [pathlib.Path(cwd) / p for p in sorted(rutas)]


# La forma que falló cuatro veces: la salida de la verificación por un
# pipe a `tail`, en una cadena que decide. Se busca línea por línea y no se
# exceptúa ningún archivo entero: una excepción por archivo deja un punto ciego
# justo en la pieza que hace cumplir la regla. Una línea que CUENTA el error lleva el marcador explícito con su
# motivo —`verificar: permitido — <motivo>`—, y el marcador vale solo en su
# línea. Sin motivo no exime. Cada exención se lista, y cuántas hay está fijado
# en `tests/test_cerrar.py`: agregar una nueva pone ese test en rojo.
MARCADOR_PIPE = re.compile(r"verificar: permitido\s+[—-]+\s*(\S.*)")


def _es_pipe(linea):
    return ("verificar.py" in linea or "pytest" in linea) and "| tail" in linea  # verificar: permitido — es el propio chequeo


def pipes_de_verificacion(rutas, exentas=None):
    """Las líneas que pasan la verificación por un pipe a `tail` sin un marcador
    con motivo. Si se pasa una lista en `exentas`, ahí van las que el marcador
    exime, con su motivo."""
    malos = []
    for f in rutas:
        f = pathlib.Path(f)
        if not f.is_file():
            continue
        for n, l in enumerate(f.read_text(errors="ignore").splitlines(), 1):
            if not _es_pipe(l):
                continue
            m = MARCADOR_PIPE.search(l)
            if m and m.group(1).strip(" )"):
                if exentas is not None:
                    exentas.append(f"{f}:{n} — {m.group(1).strip(' )')}")
            else:
                malos.append(f"{f}:{n}")
    return malos


def archivos_de_herramientas(raiz=RAIZ):
    """Lo que puede ejecutar una verificación: `scripts/` y `despliegue/`."""
    return sorted(p for d in ("scripts", "despliegue")
                  for p in (pathlib.Path(raiz) / d).rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--r5"]:
        hallazgos = escanear_r5(archivos_a_commitear())
        for h in hallazgos:
            print(h)
        print("R5: HALLAZGOS, no commitear" if hallazgos else "R5: limpio")
        sys.exit(1 if hallazgos else 0)
    if a[:1] == ["--pipes"]:
        exentas = []
        malos = pipes_de_verificacion(archivos_de_herramientas(), exentas)
        for e in exentas:
            print("exenta:", e)
        for m in malos:
            print("PIPE:", m)
        print(f"{len(exentas)} exentas, {len(malos)} sin exención")
        sys.exit(1 if malos else 0)
    if a[:1] == ["--mutar"]:
        if len(a) < 5 or a[4] != "--":
            sys.exit("uso: verificar.py --mutar ARCHIVO BUSCAR REEMPLAZAR -- [pytest]")
        # Igual que `mutaciones.py`: en una copia descartable y nunca en la raíz de verdad.
        import copia_descartable
        if os.environ.get(copia_descartable.MARCA) != str(RAIZ):
            sys.exit(copia_descartable.correr_en_copia(RAIZ, "scripts/verificar.py", a))
        copia_descartable.exigir(RAIZ)
        veredicto = mutar(a[1], a[2], a[3], a[5:])
        print(veredicto.upper())
        sys.exit(0 if veredicto == "sostenida" else 1)
    verde, salida = correr(a)
    print(salida.rstrip())
    # El veredicto dice si algo se salteó.
    # `conftest.py` ya lo imprime arriba, bajo "reglas sin verificar", pero
    # quien lee solo la última línea —o la lee desde un aviso en el celular—
    # ve "VERDE" y nada más. El test de integración es el ÚNICO que cubre la
    # familia de la 14.2, las fallas que viven entre dos piezas correctas, y
    # se saltea solo si no hay Postgres: un verde que lo esconde afirma más de
    # lo que se verificó.
    salteados = sum(int(n) for n in re.findall(r"(\d+) skipped", salida))
    if verde and salteados:
        print(f"VERDE, con {salteados} tests salteados: mirá REGLAS SIN "
              f"VERIFICAR, arriba")
    else:
        print("VERDE" if verde else "ROJO: el código de salida no es cero")
    sys.exit(0 if verde else 1)
