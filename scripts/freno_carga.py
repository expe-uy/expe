"""El freno de la prueba de carga: la prueba NUNCA deja el servicio caído.

    Resultado = correr_con_freno(tareas, maximo_concurrentes=4, segundos_maximo=120,
                                 salud=lambda: servicio_responde, cada_segundos=2)

Antes de medir carga hay que poder pararla. Tres cosas la paran, y la primera que ocurra gana:
1. Un límite de concurrencia: nunca hay más de `maximo_concurrentes` tareas en vuelo a la vez.
2. Un corte por tiempo: pasados `segundos_maximo` no se lanza ninguna tarea más.
3. Un corte por salud: cada `cada_segundos` se pregunta si el servicio contesta; a la primera
   respuesta negativa, o si la pregunta falla o NO CONTESTA en `segundos_salud`, no se lanza ninguna
   más. Un servicio medio caído es justo el que no contesta la pregunta de salud: esperarla sin tope
   colgaría el freno entero y también el corte por tiempo.

Se frena antes de lanzar, no matando lo que ya está en vuelo: una tarea a medias contra el servicio
es peor que dejarla terminar. Lo que ya salió se espera (con un tope) y se devuelve el motivo.

Los hilos son daemon: una tarea trabada no puede retener el proceso al salir (un `ThreadPoolExecutor`
une sus hilos al terminar el intérprete). Es una pieza chica y sin red a propósito: recibe las tareas y
la pregunta de salud como funciones, así que se prueba con tareas de juguete.
"""
import threading
import time


def _en_hilo(funcion, destino):
    """Corre `funcion` en un hilo daemon; deja en `destino` ('ok', valor) o ('error', excepción)."""
    def cuerpo():
        try:
            destino.append(("ok", funcion()))
        except BaseException as e:  # noqa: BLE001 — se cuenta, no se propaga
            destino.append(("error", e))
    hilo = threading.Thread(target=cuerpo, daemon=True)
    hilo.start()
    return hilo


def _salud_con_tope(salud, segundos):
    """(bien, motivo si no). No poder preguntar, o no obtener respuesta a tiempo, NO es «está bien»."""
    destino = []
    hilo = _en_hilo(salud, destino)
    hilo.join(segundos)
    if not destino:
        return False, f"corte por salud (la pregunta no contestó en {segundos} s)"
    tipo, valor = destino[0]
    if tipo == "error":
        return False, f"corte por salud (la pregunta falló: {type(valor).__name__})"
    return (True, "") if valor else (False, "corte por salud (el servicio no contestó)")


def correr_con_freno(tareas, maximo_concurrentes, segundos_maximo, salud=None, cada_segundos=1.0,
                     espera_final=30.0, segundos_salud=5.0, reloj=time.monotonic, dormir=time.sleep):
    """{lanzadas, terminadas, errores, motivo}. `motivo` dice por qué se paró, o «terminó» si se agotaron las tareas."""
    if maximo_concurrentes < 1:
        raise ValueError("maximo_concurrentes tiene que ser 1 o más")
    tareas = list(tareas)
    inicio = reloj()
    ultima_salud = -cada_segundos
    en_vuelo = []  # [(Hilo, destino)]
    lanzadas = terminadas = errores = 0
    motivo = "terminó"

    def cosechar():
        nonlocal terminadas, errores
        for par in [p for p in en_vuelo if not p[0].is_alive()]:
            en_vuelo.remove(par)
            terminadas += 1
            errores += 1 if par[1] and par[1][0][0] == "error" else 0

    i = 0
    while i < len(tareas):
        cosechar()
        ahora = reloj() - inicio
        if ahora >= segundos_maximo:
            motivo = f"corte por tiempo ({segundos_maximo} s)"
            break
        if salud is not None and ahora - ultima_salud >= cada_segundos:
            ultima_salud = ahora
            bien, por_que = _salud_con_tope(salud, segundos_salud)
            if not bien:
                motivo = por_que
                break
        if len(en_vuelo) >= maximo_concurrentes:
            dormir(0.01)
            continue
        destino = []
        en_vuelo.append((_en_hilo(tareas[i], destino), destino))
        lanzadas += 1
        i += 1
    limite = reloj() + espera_final
    while en_vuelo and reloj() < limite:
        cosechar()
        dormir(0.01)
    cosechar()
    if en_vuelo:
        motivo += f"; {len(en_vuelo)} tareas no terminaron en {espera_final} s"
    return {"lanzadas": lanzadas, "terminadas": terminadas, "errores": errores, "motivo": motivo}
