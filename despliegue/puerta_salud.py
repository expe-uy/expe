#!/usr/bin/env python3
"""La puerta que decide si un despliegue quedó bien: el criterio de afuera.

`salud_workers.py` mandó a
`volver.sh` **dos veces seguidas sobre un despliegue sano**, y las dos veces se
anuló a mano con el criterio escrito. Como la vuelta atrás es
automática y sin humano, así que **un instrumento que miente así va a deshacer
un despliegue bueno solo**: la puerta pasa a ser el criterio que viene
acertando.

El criterio, que es el que se mide desde afuera: pedir `/salud` hasta ver el
commit nuevo en **dos pids distintos**, con tope de **5 minutos**. Nada más.

Las tres diferencias con el viejo, que son las que lo hacían fallar:

1. **Los pids se aprenden de las respuestas**, no de una lista previa del
   cgroup. Exigirle un 200 a un pid que la lista dice que existe falla cuando
   ese worker todavía está arrancando: importa la app y corre el chequeo de
   esquema, y mientras tanto no toma pedidos. **La pregunta no es «¿contestaron
   todos los que hay?» sino «¿contestó más de uno con el código nuevo?».**
2. **El tope es TIEMPO y no intentos.** El viejo hacía 60 pedidos seguidos con
   medio segundo de pausa, o sea unos 30 segundos: en una máquina de un núcleo
   real, con dos workers arrancando, eso puede terminar antes de que el segundo
   atienda su primer pedido.
3. **Mira el commit y no el 200 por pid.** Lo que el despliegue tiene que
   afirmar es que el código nuevo está corriendo, y eso lo dice el commit que
   informa cada respuesta.

Lo que no se afloja, y es lo que vino a arreglar: la garantía sigue siendo
que **más de un worker** corre el commit nuevo. Un solo 200 no alcanza, porque
`/salud` contesta por el worker que atienda y un worker que quedó atrás pasaría
desapercibido la mitad de las veces.

Lo que esto no cubre: por qué el viejo falla. Eso lo contesta su registro, que
sigue corriendo al lado sin decidir nada (`salud_workers.py --registro`), con
los datos de los próximos tres despliegues.

    python3 despliegue/puerta_salud.py --commit $(git rev-parse --short HEAD)
"""
import argparse
import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from salud_workers import PARALELO, pedir, tanda  # noqa: E402  — una sola forma de pedir

# Dos, que es «más de uno» y no «todos». El servicio corre con
# `gunicorn --workers 2`, así que hoy dos es también todos; lo que la puerta
# afirma es lo segundo que importa —que no quedó un worker con el código
# viejo— y no cuántos hay, que es justo el dato que el viejo usaba y que falla
# cuando uno todavía está arrancando.
PIDS_MINIMOS = 2
TOPE_SEGUNDOS = 300


def puerta(commit, pedir_una=pedir, url="", tope=TOPE_SEGUNDOS,
           minimos=PIDS_MINIMOS, reloj=time.monotonic, dormir=time.sleep,
           anotar=None, paralelo=1):
    """(ok, mensaje). Pide hasta ver `commit` en `minimos` pids distintos.

    `paralelo` pedidos a la vez en cada vuelta (ver `salud_workers.tanda`): de a uno, el worker
    caliente se queda con todos y el otro no aparece aunque esté sano.

    `anotar(pid, codigo, commit)` registra cada intento, y es lo que deja los
    datos para arreglar el chequeo viejo.
    """
    fin = reloj() + tope
    con_el_nuevo, otros = set(), {}
    intentos = 0
    while True:
        for codigo, cuerpo in tanda(pedir_una, url, paralelo):
            intentos += 1
            pid, suyo = cuerpo.get("pid"), cuerpo.get("commit", "")
            if anotar is not None:
                anotar(pid, codigo, suyo)
            if pid is not None:
                if codigo == 200 and suyo == commit:
                    con_el_nuevo.add(pid)
                    otros.pop(pid, None)
                else:
                    otros[pid] = (codigo, suyo)
        if len(con_el_nuevo) >= minimos:
            return True, (f"{len(con_el_nuevo)} workers contestan 200 con el commit "
                          f"{commit} ({intentos} pedidos): {sorted(con_el_nuevo)}")
        if reloj() >= fin:
            break
        dormir(0.5)
    # Las dos fallas se dicen distinto, porque mandan a lugares distintos: uno
    # que contesta con OTRO commit quedó atrás del disco y lo arregla
    # reiniciar el servicio; que no aparezca un segundo pid es otra cosa.
    if otros:
        return False, (f"tras {intentos} pedidos en {tope} s vi el commit {commit} "
                       f"en {sorted(con_el_nuevo)} y estos contestaron otra cosa: "
                       f"{sorted(otros.items())}")
    return False, (f"tras {intentos} pedidos en {tope} s el commit {commit} apareció "
                   f"en {len(con_el_nuevo)} pid(s) distintos ({sorted(con_el_nuevo)}) "
                   f"y hacen falta {minimos}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://127.0.0.1:5000/salud")
    ap.add_argument("--commit", required=True)
    ap.add_argument("--tope", type=int, default=TOPE_SEGUNDOS)
    ap.add_argument("--paralelo", type=int, default=PARALELO)
    a = ap.parse_args(argv)
    ok, mensaje = puerta(a.commit, url=a.url, tope=a.tope, paralelo=a.paralelo)
    print(("despliegue sano: " if ok else "NO: ") + mensaje,
          file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
