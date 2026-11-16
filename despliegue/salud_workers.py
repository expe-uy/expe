#!/usr/bin/env python3
"""`/salud` contesta por UN worker de dos: esto pregunta hasta ver todos.

`/salud` puede devolver un pid distinto en cada respuesta: son los dos workers de
`gunicorn --workers 2` del mismo servicio, así que el pid alternando es normal.

**Lo que no es normal es la garantía que `/salud` afirma.** `version.Version` se
construye por proceso, así que `al_dia` y el 200/503 son **del worker que
atienda ese pedido**. Hoy no divergen porque `systemctl restart` reinicia los
tres juntos; **un worker que el maestro recree tras un crash nace con el código
del disco de ESE momento**, y desde ahí `/salud` contesta 200 o 503 según a
quién le toque. Un despliegue que mira un solo 200 se da por bueno con la mitad
del servicio atrás (el modo degradado con la cara del normal: una
garantía más chica de la que parece).

**Por qué en python y no en el `.sh`:** lo que decide —cuándo están todos, qué
pasa con un 503, qué pasa si el commit no coincide— es lógica, y en el shell no
se puede ejercer. Los `.sh` lo llaman y nada más.

**Lo que no cubre:** el bot y los demás procesos, que no tienen endpoint. Para
ellos sigue valiendo el log de `version.avisar` (su docstring).

    python3 despliegue/salud_workers.py --commit $(git rev-parse --short HEAD)
"""
import argparse
import json
import pathlib
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request  # `Urllib.error` se importa aparte:
# Que `request` lo arrastre es un detalle de la implementación, y apoyarse en
# eso es una hipótesis sobre un tercero.

CGROUP = "/sys/fs/cgroup/system.slice/{servicio}/cgroup.procs"


def pids_del_servicio(servicio, leer_cgroup=None, main_pid=None):
    """Los pid que ATIENDEN: los del cgroup menos el maestro.

    El maestro de gunicorn no atiende pedidos, así que exigirle un 200 colgaría
    el despliegue para siempre. Se lo saca por su `MainPID`, que es el dato que
    systemd da sobre quién es.
    """
    leer_cgroup = leer_cgroup or _leer_cgroup
    main_pid = _main_pid(servicio) if main_pid is None else main_pid
    pids = {int(l) for l in leer_cgroup(servicio).split() if l.strip().isdigit()}
    return pids - {main_pid}


def _leer_cgroup(servicio):
    try:
        return pathlib.Path(CGROUP.format(servicio=servicio)).read_text()
    except OSError:
        return ""


def _main_pid(servicio):
    try:
        r = subprocess.run(["systemctl", "show", servicio, "-p", "MainPID",
                            "--value"], capture_output=True, text=True, timeout=5)
        return int(r.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def pedir(url):
    """(codigo, cuerpo). Nunca lanza: una web que no contesta ES el caso."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}
    except Exception:
        return 0, {}


def tanda(pedir_una, url, cuantos):
    """Los resultados de `cuantos` pedidos hechos a la vez: [(codigo, cuerpo)].

    Por qué a la vez (con los datos de 9 despliegues). Los pedidos de a uno
    los contesta SIEMPRE el worker que ya está caliente: gunicorn con workers de a un pedido y
    un bucle secuencial dejan al otro sin recibir ninguno, aunque esté sano. En el registro de
    `salud-despliegues.log`, 5 de 9 despliegues fueron contestados por un solo pid los 60
    pedidos, y en 3 el segundo apareció una o dos veces. Con varias conexiones abiertas a la vez,
    el primer worker está ocupado y el accept lo toma el otro. Con `cuantos == 1` es el pedido
    de siempre.
    """
    if cuantos <= 1:
        return [pedir_una(url)]
    salida = [None] * cuantos

    def uno(i):
        salida[i] = pedir_una(url)
    hilos = [threading.Thread(target=uno, args=(i,), daemon=True) for i in range(cuantos)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(15)
    return [s if s is not None else (0, {}) for s in salida]


# El registro por intento: pid, hora y código de cada pedido.
# Este chequeo no decide nada (la puerta es `puerta_salud.py`): el registro sirve
# para contestar con datos por qué un despliegue sano se dio por caído.
REGISTRO = "/opt/expe/local/salud-despliegues.log"
# Cuántos pedidos a la vez en cada vuelta de los dos chequeos. Más que los workers (2) para que haya
# siempre uno esperando mientras el primero atiende; sin pasarse: es `/salud`, no una prueba de carga.
PARALELO = 4


def anotar_en(ruta):
    """Devuelve un `anotar(pid, codigo, commit)` que escribe una línea por intento.

    No revienta si no puede escribir: esto corre dentro de un despliegue, y un
    registro que no se puede abrir no es motivo para frenarlo. Lo que no hace es
    callarse: deja la línea en la salida.
    """
    import datetime

    def anotar(pid, codigo, commit_visto):
        linea = (f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
                 f" pid={pid} codigo={codigo} commit={commit_visto or '-'}\n")
        try:
            destino = pathlib.Path(ruta)
            destino.parent.mkdir(parents=True, exist_ok=True)
            with destino.open("a", encoding="utf-8") as f:
                f.write(linea)
        except OSError as e:
            print(f"OJO: no se pudo anotar en {ruta} ({type(e).__name__})",
                  file=sys.stderr)
    return anotar


def revisar(esperados, commit, pedir_una=pedir, url="", intentos=60, dormir=time.sleep,
            anotar=None, paralelo=1):
    """(ok, mensaje). Pide hasta ver 200 desde cada pid de `esperados`.

    Tres fallas distintas y tres mensajes, porque un solo texto para las tres no
    las separa: un worker que contesta **503** quedó atrás del disco; uno
    que **nunca aparece** puede estar colgado o no atender; y un **commit
    distinto** del desplegado es otro código corriendo.
    """
    if not esperados:
        return False, ("no pude leer ningún pid del servicio: sin eso, un 200 no "
                       "dice de cuántos workers viene")
    vistos, viejos, commits = set(), {}, {}
    for i in range(intentos):
        for codigo, cuerpo in tanda(pedir_una, url, paralelo):
            pid = cuerpo.get("pid")
            if anotar is not None:
                anotar(pid, codigo, cuerpo.get("commit", ""))
            if pid in esperados:
                commits[pid] = cuerpo.get("commit", "")
                if codigo == 200:
                    vistos.add(pid)
                    viejos.pop(pid, None)
                else:
                    viejos[pid] = codigo
        if vistos == set(esperados):
            break
        if i + 1 < intentos:
            dormir(0.5)
    if viejos:
        return False, (f"{len(viejos)} worker(s) contestan que quedaron atrás del "
                       f"disco: {sorted(viejos.items())}. Reiniciá expe-web (systemctl restart expe-web)")
    faltan = set(esperados) - vistos
    if faltan:
        return False, (f"tras {intentos} pedidos no vi un 200 de {sorted(faltan)} "
                       f"(sí de {sorted(vistos)}): ese worker no está atendiendo")
    if commit:
        distintos = {p: c for p, c in commits.items() if c != commit}
        if distintos:
            sin = [p for p, c in distintos.items() if not c]
            if sin:
                return False, (f"los workers {sorted(sin)} no informan su commit: "
                               "sin eso no se puede comparar con lo desplegado")
            return False, (f"workers con otro commit que el desplegado ({commit}): "
                           f"{sorted(distintos.items())}")
    return True, (f"los {len(vistos)} workers del servicio contestan 200"
                  + (f" con el commit {commit}" if commit else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--servicio", default="expe-web.service")
    ap.add_argument("--url", default="http://127.0.0.1:5000/salud")
    ap.add_argument("--commit", default="", help="el desplegado, para comparar")
    ap.add_argument("--intentos", type=int, default=60)
    ap.add_argument("--paralelo", type=int, default=PARALELO,
                    help="pedidos a la vez en cada vuelta (ver `tanda`)")
    ap.add_argument("--registro", default=REGISTRO,
                    help="dónde anotar pid, hora y código de cada intento")
    a = ap.parse_args(argv)
    ok, mensaje = revisar(pids_del_servicio(a.servicio), a.commit,
                          url=a.url, intentos=a.intentos,
                          anotar=anotar_en(a.registro), paralelo=a.paralelo)
    print(("/salud en todos los workers: " if ok else "NO (y esto YA NO DECIDE): ") + mensaje, file=sys.stdout if ok else sys.stderr)
    # Sigue devolviendo su código y el despliegue lo IGNORA: cambiarlo a 0 acá
    # haría que el día que vuelva a decidir afirme que todo está bien.
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
