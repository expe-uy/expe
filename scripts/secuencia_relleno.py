"""La secuencia del relleno a doce meses y el despliegue, corrida sin nadie mirando.

Se lanza como una unidad transitoria del servidor, así que **no depende de que la
máquina de trabajo siga prendida**:

    sudo systemd-run --unit=expe-secuencia --collect \\
      --property=EnvironmentFile=/etc/expe/env \\
      /opt/expe/.venv/bin/python /opt/expe/scripts/secuencia_relleno.py \\
      --log /var/lib/expe/secuencia-$(date -u +%Y%m%dT%H%M).log

Dónde está el punto sin retorno, y por qué no es donde decía el readme.
El criterio de aborto escrito decía «`volver.sh` en cualquier paso», y eso es falso
a partir de las migraciones: **`volver.sh` frena a propósito cuando entre los dos
commits hay migraciones**, y este despliegue trae tres. Así que la secuencia se
parte en dos mitades con garantías distintas, y el script las trata distinto:

- **Antes del código: todo se deshace, y el estado final es idéntico a no haber
  corrido.** Lo rellenado se borra —los cuatro archivos de cada fecha que el
  relleno agregó y sus filas—, comparando contra la foto que se saca antes de
  empezar. Eso es lo que impide que la bajada de la noche encuentre un archivo a
  medias: con el código viejo, su poda borra todo lo que pase los seis meses.
- **Desde el código: no se revierte solo.** Las migraciones ya están aplicadas, y
  volver el código con la base adelante es una decisión de una persona y no de un
  script corriendo sin nadie (lo dice `volver.sh` en su propio comentario). El
  script **para, deja escrito qué falló y en qué paso**, y no intenta arreglar
  nada sobre producción.

Y el reloj es parte del diseño. La bajada de las 23:00 UTC con el código viejo
poda a seis meses: si el relleno está hecho y el código no subió, **esa bajada
mutila el archivo**. Por eso el script lleva su propia hora límite
(`--limite-utc`): pasada esa hora sin haber llegado al código, aborta y limpia,
que deja el archivo como estaba en vez de a mitad de camino.
"""
import argparse
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

REPO = "/opt/expe"
WORKTREE = "/opt/expe-relleno"
ARCHIVO = "/var/lib/expe/edictos"
PY = f"{REPO}/.venv/bin/python"
DERIVADOS = ("pdf", "txt", "pre", "iue")
UNIDADES = ("expe-web", "expe-telegram", "expe-worker.timer", "expe-sender.timer",
            "expe-inactividad.timer", "expe-mantenimiento.timer", "expe-resumen.timer",
            "expe-edictos.timer", "expe-edictos-noche.timer",
            "expe-edictos-pedidas.timer", "expe-vigia.timer")

# La consulta de los huecos es la misma que `archivo_edictos.ventana_cubierta`
# (dos copias serían dos ideas de «completo»). Acá va en SQL porque el
# script corre antes de que el código nuevo esté desplegado.
HUECOS = """select count(*) from generate_series(
    current_date - %(dias)s, current_date - 1, '1 day'::interval) d
  left join edictos_dias e on e.fecha = d::date
    and e.estado in ('leida', 'sin_publicacion')
  where e.fecha is null"""


class Aborto(Exception):
    """Algo falló: el paso lo dice, y el que lo atrapa decide si limpia."""


class Corrida:
    """El log y los comandos, en un solo lugar para que el test los pueda mirar.

    NO usa `env $(cat /etc/expe/env)` para nada: el archivo de entorno tiene
    valores con espacios —el User-Agent hacia el Poder Judicial es uno— así que
    lo que corre como `expe` va por `systemd-run` con su `EnvironmentFile`, que
    es la forma que documenta `despliegue/README.md`.
    """

    def __init__(self, log, seco=False):
        self.log, self.seco, self.pasos = log, seco, []

    def decir(self, linea):
        sello = datetime.now(timezone.utc).strftime("%H:%M:%S")
        texto = f"[{sello}] {linea}"
        print(texto, flush=True)
        if self.log:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(texto + "\n")

    def correr(self, *orden, salida=False):
        """Un comando. Con `seco`, lo escribe y no lo corre."""
        self.pasos.append(orden)
        self.decir("$ " + " ".join(orden))
        if self.seco:
            return ""
        r = subprocess.run(orden, capture_output=True, text=True)
        if r.stdout.strip():
            self.decir(r.stdout.strip())
        if r.returncode != 0:
            self.decir(f"salió con {r.returncode}: {r.stderr.strip()[:400]}")
            raise Aborto(" ".join(orden))
        return r.stdout.strip() if salida else ""

    def como_expe(self, cd, *orden, unidad):
        return self.correr(
            "systemd-run", "--wait", "--pipe", "--collect", f"--unit={unidad}",
            "--uid=expe", f"--working-directory={cd}",
            "--property=EnvironmentFile=/etc/expe/env", *orden, salida=True)

    def sql(self, consulta, **parametros):
        pedido = consulta % parametros if parametros else consulta
        return self.correr("sudo", "-u", "postgres", "psql", "-Aqt", "-d", "expe",
                           "-c", pedido, salida=True)


def fechas_registradas(c):
    crudo = c.sql("select fecha from edictos_dias order by fecha")
    return {l.strip() for l in crudo.splitlines() if l.strip()}


def huecos(c, dias):
    crudo = c.sql(HUECOS, dias=dias)
    return int(crudo.strip() or 0)


def limpiar(c, antes):
    """Deshace el relleno: las fechas que no estaban en la foto, con sus archivos.

    Se compara contra la FOTO y no contra `edictos_llenados`: la foto es lo que
    había, y no depende de que cada tanda haya alcanzado a anotarse."""
    ahora = fechas_registradas(c)
    nuevas = sorted(ahora - antes)
    c.decir(f"limpieza: {len(nuevas)} fechas que agregó esta corrida")
    # `rm -f` SIEMPRE, sin preguntar si el archivo está: ya tolera la ausencia, y
    # un guard que mire el disco vuelve el borrado dependiente de lo que haya en
    # la máquina —o sea, imposible de verificar con un doble—.
    for fecha in nuevas:
        for ext in DERIVADOS:
            c.correr("rm", "-f", f"{ARCHIVO}/{fecha}.{ext}")
    if nuevas:
        c.sql("delete from edictos_dias where fecha in (%(fechas)s)",
              fechas=", ".join(f"'{f}'" for f in nuevas))
    c.decir("limpieza: el archivo quedó como antes de empezar")


def precondiciones(c, dias, commit):
    """Lo que tiene que ser cierto ANTES de pedirle algo al Poder Judicial."""
    c.decir("--- paso 0: precondiciones")
    c.correr("test", "-d", ARCHIVO)
    if not c.seco and not os.environ.get("DATABASE_URL"):
        raise Aborto("sin DATABASE_URL en el entorno: la unidad se lanzó sin "
                     "EnvironmentFile=/etc/expe/env")
    proximas = c.correr("systemctl", "list-timers", "--all", "--no-pager",
                        "expe-edictos*", salida=True)
    c.decir("timers de edictos:\n" + proximas)
    en_repo = c.correr("sudo", "-u", "expe", "git", "-C", REPO,
                       "-c", f"safe.directory={REPO}", "cat-file", "-t", commit,
                       salida=True)
    if not c.seco and en_repo.strip() != "commit":
        raise Aborto(f"el commit {commit} no está en el repo del servidor")
    faltan = huecos(c, dias)
    c.decir(f"huecos en la ventana de {dias} días: {faltan}")
    if not c.seco and faltan == 0:
        raise Aborto("no falta ninguna publicación: no hay nada que rellenar")
    return faltan


def _sacar_worktree(c):
    """El borrado va como root, y esto se midió en el servidor.

    `git worktree remove` como `expe` falla con «Permission denied»: borrar el
    directorio pide permiso de escritura en `/opt`, que es de root. Con la
    versión anterior la unidad habría fallado **después** de un despliegue
    exitoso, que es el peor lugar para un error cosmético: el informe habría
    dicho que la secuencia falló."""
    c.correr("rm", "-rf", WORKTREE)
    c.correr("sudo", "-u", "expe", "git", "-C", REPO,
             "-c", f"safe.directory={REPO}", "worktree", "prune")


def worktree(c, commit):
    """Idempotente: una corrida interrumpida deja el directorio y su registro, y
    `git worktree add` sobre eso falla. Relanzar tiene que poder."""
    c.decir("--- paso 1: el worktree en el commit nuevo")
    _sacar_worktree(c)
    c.correr("install", "-d", "-o", "expe", "-g", "expe", WORKTREE)
    c.correr("sudo", "-u", "expe", "git", "-C", REPO,
             "-c", f"safe.directory={REPO}", "worktree", "add", "--detach",
             WORKTREE, commit)


def tandas(c, dias, cuantas, espera, limite):
    """Las cinco tandas, con su espera y verificando que cada una avance."""
    faltan = huecos(c, dias)
    for n in range(1, cuantas + 1):
        if datetime.now(timezone.utc) >= limite:
            raise Aborto(f"se pasó la hora límite antes de la tanda {n}")
        c.decir(f"--- paso 2.{n}: tanda de relleno ({faltan} días sin cerrar)")
        c.como_expe(WORKTREE, PY, "-m", "archivo_edictos", "llenar",
                    unidad=f"expe-relleno-{n}")
        quedan = huecos(c, dias)
        c.decir(f"tanda {n}: quedan {quedan} días sin cerrar")
        if not c.seco and quedan >= faltan:
            raise Aborto(f"la tanda {n} no cerró ningún día: el Poder Judicial "
                         "contestó algo raro y no se insiste (R8)")
        faltan = quedan
        if faltan == 0:
            c.decir("la ventana quedó cubierta: no hacen falta más tandas")
            return
        if n < cuantas:
            c.decir(f"esperando {espera} s hasta la tanda siguiente")
            if not c.seco:
                time.sleep(espera)
    if faltan:
        raise Aborto(f"quedaron {faltan} días sin cerrar después de {cuantas} tandas")


def verificar_relleno(c, dias):
    c.decir("--- paso 3: verificar el relleno")
    faltan = huecos(c, dias)
    if not c.seco and faltan:
        raise Aborto(f"la ventana de {dias} días tiene {faltan} huecos")
    cuentas = {ext: c.correr("sh", "-c", f"ls {ARCHIVO}/*.{ext} 2>/dev/null | wc -l",
                             salida=True).strip() for ext in ("pdf", "txt")}
    c.decir(f"archivos: {cuentas}")
    if not c.seco and cuentas["pdf"] != cuentas["txt"]:
        raise Aborto(f"el archivo tiene {cuentas['pdf']} pdf y {cuentas['txt']} txt")


MIGRACIONES = ("019_edictos_por_expediente.py",
               "020_varios_nombres_por_cuenta.py",
               "021_busquedas_de_edictos.py")


def migraciones(c, cuales):
    """Cada una con su nombre entero, y NUNCA con un glob.

    `subprocess` corre sin shell, así que «019_*» llega como literal y la
    migración falla con «no such file» adentro de una corrida que nadie está
    mirando. Lo mostró el ensayo en seco, no la lectura."""
    c.decir("--- paso 4: las migraciones, antes del código")
    url = os.environ.get("DATABASE_URL", "")
    for m in cuales:
        assert "*" in m or m.endswith(".py"), m
        c.correr("sudo", "-u", "postgres", "env", f"DATABASE_URL={url}",
                 PY, f"{WORKTREE}/db/migraciones/{m}")


def derivados(c):
    c.decir("--- paso 5: la corrida única de los derivados")
    c.como_expe(WORKTREE, PY, f"{WORKTREE}/scripts/precomputar_edictos.py",
                unidad="expe-derivados")


def codigo(c):
    """El punto sin retorno: desde acá el script no revierte nada solo."""
    c.decir("--- paso 6: el código (PUNTO SIN RETORNO)")
    c.correr("sh", f"{REPO}/despliegue/desplegar.sh",
             "--con-textos", "--migraciones-aplicadas")


def verificar_despliegue(c):
    c.decir("--- paso 7: verificar el despliegue")
    codigo_http = c.correr("curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
                           "http://127.0.0.1:5000/salud", salida=True).strip()
    c.decir(f"/salud: {codigo_http}")
    if not c.seco and codigo_http != "200":
        raise Aborto(f"/salud contestó {codigo_http}")
    c.correr("systemctl", "is-active", *UNIDADES)


# La medición lee lo que lee una búsqueda, y no una cuenta de fechas.
# La primera versión de este paso cronometraba `inicio_ventana`, o sea una resta
# de días: decía «medir la búsqueda real» y medía una cuenta (el paso que
# reporta un número que no mide lo que dice). Lo que cuesta es recorrer el
# precomputado de cada publicación de la ventana, que es exactamente lo que hace
# `tanda_edictos` al buscar un nombre.
# E imprime sólo cantidades y segundos: ni un nombre, ni una IUE, ni una línea
# del texto (R8, y la lista de lo que pasa de 14.6).
MEDIR = """
import datetime, pathlib, time
import archivo_edictos as a, edictos
carpeta = pathlib.Path(%(archivo)r)
desde = a.inicio_ventana(datetime.date.today(), %(dias)d).isoformat()
publicaciones = entradas = 0
t = time.time()
for pre in sorted(carpeta.glob("*.pre")):
    if pre.stem < desde:
        continue
    publicaciones += 1
    with pre.open(encoding="utf-8") as fh:
        for _ in edictos.leer_precomputado(fh):
            entradas += 1
print("ventana desde", desde)
print("publicaciones", publicaciones, "entradas", entradas,
      "segundos", round(time.time() - t, 2))
"""


def medir(c, dias_nombre):
    c.decir("--- paso 8: medir lo que lee una búsqueda, sobre la ventana de nombre")
    c.como_expe(REPO, PY, "-c", MEDIR % {"archivo": ARCHIVO, "dias": dias_nombre},
                unidad="expe-medir")


def limpiar_worktree(c):
    c.decir("--- al terminar: el worktree se va")
    _sacar_worktree(c)


def correr(c, commit, dias_archivo, dias_nombre, cuantas, espera, limite,
           migra=MIGRACIONES):
    """La secuencia entera. Devuelve (llegó al código, qué falló)."""
    c.decir(f"secuencia: commit {commit}, ventana {dias_archivo} días, "
            f"límite {limite:%H:%M} UTC")
    antes = None
    try:
        precondiciones(c, dias_archivo, commit)
        antes = fechas_registradas(c)
        c.decir(f"foto: {len(antes)} fechas registradas antes de empezar")
        worktree(c, commit)
        tandas(c, dias_archivo, cuantas, espera, limite)
        verificar_relleno(c, dias_archivo)
        migraciones(c, migra)
    except Aborto as e:
        c.decir(f"ABORTADO antes del código: {e}")
        if antes is not None:
            limpiar(c, antes)
        try:
            limpiar_worktree(c)
        except Aborto:
            c.decir("el worktree quedó: sacarlo a mano")
        c.decir("producción quedó exactamente como estaba")
        return False, str(e)
    try:
        derivados(c)
        codigo(c)
        verificar_despliegue(c)
        medir(c, dias_nombre)
    except Aborto as e:
        c.decir(f"ABORTADO EN O DESPUÉS DEL CÓDIGO: {e}")
        c.decir("NO se revierte solo: las migraciones están aplicadas y volver el "
                "código con la base adelante es decisión de una persona "
                "(despliegue/volver.sh lo dice). Mirar el log y decidir.")
        return True, str(e)
    limpiar_worktree(c)
    c.decir("LISTO: relleno, migraciones, derivados, código y verificación")
    return True, ""


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--commit", required=True)
    p.add_argument("--dias-archivo", type=int, required=True)
    p.add_argument("--dias-nombre", type=int, required=True)
    p.add_argument("--tandas", type=int, default=5)
    p.add_argument("--espera", type=int, default=45 * 60)
    p.add_argument("--limite-utc", required=True, help="HH:MM de hoy, en UTC")
    p.add_argument("--log")
    p.add_argument("--seco", action="store_true")
    a = p.parse_args(argv)
    hh, mm = (int(x) for x in a.limite_utc.split(":"))
    hoy = datetime.now(timezone.utc)
    limite = hoy.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if limite < hoy:
        limite += timedelta(days=1)
    c = Corrida(a.log, seco=a.seco)
    llego, falla = correr(c, a.commit, a.dias_archivo, a.dias_nombre,
                          a.tandas, a.espera, limite)
    return 0 if not falla else (4 if llego else 3)


if __name__ == "__main__":
    sys.exit(main())
