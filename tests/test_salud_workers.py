"""`/salud` contesta por un worker de dos, y el despliegue mira todos (B363).

EL HALLAZGO: el verificador vio `/salud` devolviendo dos pid distintos y
preguntó si eran dos workers o dos procesos. Medido en producción el
14/10/2026: son los dos workers de `gunicorn --workers 2` —normal— **y de paso
apareció que `al_dia` y el 200/503 son del worker que atienda**, porque
`version.Version` se construye por proceso. Un despliegue que se conforma con un
200 se da por bueno con la mitad del servicio atrás (14.1).

EL INSTRUMENTO, NO EL PRODUCTO: un error acá **deja pasar un despliegue a
medias**, que es la clase de falla que no se ve hasta que alguien abre la página.
"""

import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "despliegue"))
import salud_workers as sw  # noqa: E402

SIN_DORMIR = {"dormir": lambda _: None, "intentos": 20}


def _responde(secuencia):
    """Un `pedir` que devuelve la secuencia dada y después repite la última."""
    pasos = list(secuencia)

    def pedir(url):
        return pasos.pop(0) if len(pasos) > 1 else pasos[0]
    return pedir


def test_no_se_conforma_con_un_200_de_un_solo_worker():
    """ES EL CASO QUE LO MOTIVÓ: con `--workers 2`, un 200 puede venir siempre
    del mismo worker mientras el otro quedó atrás."""
    ok, msg = sw.revisar({11, 22}, "", pedir_una=_responde(
        [(200, {"pid": 11, "commit": "abc"})]), **SIN_DORMIR)
    assert not ok
    assert "[22]" in msg and "no está atendiendo" in msg


def test_con_un_200_de_cada_worker_da_por_bueno():
    ok, msg = sw.revisar({11, 22}, "", pedir_una=_responde([
        (200, {"pid": 11, "commit": "abc"}),
        (200, {"pid": 22, "commit": "abc"})]), **SIN_DORMIR)
    assert ok, msg
    assert "2 workers" in msg


def test_un_worker_que_quedo_atras_se_dice_distinto_de_uno_que_no_aparece():
    """Tres fallas distintas y tres mensajes: un 503 es «quedó atrás» y hay que
    reiniciar el servicio; no verlo nunca es otra cosa (14.5)."""
    ok, msg = sw.revisar({11, 22}, "", pedir_una=_responde([
        (200, {"pid": 11, "commit": "abc"}),
        (503, {"pid": 22, "commit": "abc"})]), **SIN_DORMIR)
    assert not ok
    assert "quedaron atrás" in msg and "systemctl restart expe-web" in msg
    assert "no está atendiendo" not in msg, "es la otra falla, no esta"


def test_un_worker_que_vuelve_al_dia_deja_de_contar_como_viejo():
    """Un 503 en el reintento y un 200 después es un worker que estaba
    arrancando: no puede quedar marcado para siempre."""
    ok, msg = sw.revisar({11, 22}, "", pedir_una=_responde([
        (503, {"pid": 22, "commit": "abc"}),
        (200, {"pid": 22, "commit": "abc"}),
        (200, {"pid": 11, "commit": "abc"})]), **SIN_DORMIR)
    assert ok, msg


def test_un_commit_distinto_del_desplegado_falla():
    ok, msg = sw.revisar({11, 22}, "nuevo", pedir_una=_responde([
        (200, {"pid": 11, "commit": "nuevo"}),
        (200, {"pid": 22, "commit": "viejo"})]), **SIN_DORMIR)
    assert not ok
    assert "otro commit" in msg and "viejo" in msg


def test_un_commit_vacio_falla_y_lo_dice_distinto():
    """`commit_del_disco` devuelve "" cuando no lo pudo leer, y eso no puede
    pasar en silencio: sin el commit no hay nada que comparar (14.1)."""
    ok, msg = sw.revisar({11}, "nuevo", pedir_una=_responde(
        [(200, {"pid": 11, "commit": ""})]), **SIN_DORMIR)
    assert not ok
    assert "no informan su commit" in msg


def test_sin_commit_esperado_no_compara_nada():
    """`recargar.sh` no despliega: solo quiere saber si los workers están al
    día, así que llama sin `--commit`."""
    ok, _ = sw.revisar({11}, "", pedir_una=_responde(
        [(200, {"pid": 11, "commit": "cualquiera"})]), **SIN_DORMIR)
    assert ok


def test_sin_ningun_pid_falla_en_vez_de_dar_por_bueno():
    """Si no se pudo leer el cgroup, un 200 no dice de cuántos workers viene:
    dar por bueno ahí es exactamente lo que esto vino a arreglar."""
    ok, msg = sw.revisar(set(), "", pedir_una=_responde([(200, {"pid": 1})]),
                         **SIN_DORMIR)
    assert not ok
    assert "ningún pid" in msg


def test_el_maestro_no_entra_en_los_esperados():
    """El maestro de gunicorn no atiende pedidos: exigirle un 200 colgaría el
    despliegue para siempre."""
    pids = sw.pids_del_servicio("x.service", leer_cgroup=lambda s: "100\n101\n102\n",
                                main_pid=100)
    assert pids == {101, 102}


# ---------------------------------------------------------------- de punta a punta

def test_los_dos_scripts_del_despliegue_preguntan_por_TODOS_los_workers():
    """LA MITAD DE FORMA, y por eso se dice qué no cubre: que los `.sh` llamen al
    chequeo. Puede dar falso verde si alguien lo llama y después ignora su código
    de salida — en `desplegar.sh` eso lo tapa el `if !`, que está a la vista."""
    raiz = pathlib.Path(__file__).resolve().parents[1]
    # `recargar.sh` es del banco de pruebas y no se publica: en la copia pública solo está `desplegar.sh`.
    for nombre in ("desplegar.sh",) + (("recargar.sh",) if (raiz / "despliegue" / "recargar.sh").exists() else ()):
        texto = (raiz / "despliegue" / nombre).read_text()
        assert "salud_workers.py" in texto, (
            f"{nombre} no pregunta por todos los workers: un 200 de uno solo deja "
            "pasar un despliegue con la mitad del servicio atrás")
    # Y EL QUE DESPLIEGA COMPARA EL COMMIT; el que recarga no, porque no despliega.
    assert "--commit" in (raiz / "despliegue" / "desplegar.sh").read_text()


# --- B371 (19/10/2026): los pedidos a la vez reparten entre los workers -------------------------

def _servicio_de_dos_workers(duracion=0.05):
    """Un `/salud` de juguete con la forma que medimos: dos workers que atienden de a UN pedido, y el
    primero que está libre se lo queda (gunicorn: el caliente gana el accept). De a uno, contesta
    siempre el 1; con pedidos simultáneos, el 1 está ocupado y toma el 2."""
    import threading
    import time
    ocupado = {1: False, 2: False}
    cerrojo = threading.Lock()

    def pedir_una(url):
        with cerrojo:
            libre = next((w for w in (1, 2) if not ocupado[w]), None)
            if libre is None:
                libre = 1                       # todos ocupados: espera en la cola del primero
            ocupado[libre] = True
        time.sleep(duracion)
        with cerrojo:
            ocupado[libre] = False
        return 200, {"pid": 1000 + libre, "commit": "abc1234"}
    return pedir_una


def test_de_a_uno_el_worker_caliente_se_queda_con_todos_los_pedidos():
    """El fallo que midió el registro de 9 despliegues: 60 pedidos, un solo pid."""
    import salud_workers
    pedir_una = _servicio_de_dos_workers()
    vistos = {salud_workers.tanda(pedir_una, "u", 1)[0][1]["pid"] for _ in range(20)}
    assert vistos == {1001}


def test_en_paralelo_se_ven_los_dos_workers_en_una_sola_vuelta():
    import salud_workers
    pedir_una = _servicio_de_dos_workers()
    vistos = {c["pid"] for _, c in salud_workers.tanda(pedir_una, "u", 4)}
    assert vistos == {1001, 1002}


def test_la_puerta_y_el_chequeo_viejo_ven_los_dos_pids_con_paralelo(tmp_path):
    import puerta_salud
    import salud_workers
    ok, msg = puerta_salud.puerta("abc1234", pedir_una=_servicio_de_dos_workers(), tope=5,
                                  dormir=lambda s: None, paralelo=4)
    assert ok and "[1001, 1002]" in msg
    ok, msg = salud_workers.revisar({1001, 1002}, "abc1234", pedir_una=_servicio_de_dos_workers(),
                                    intentos=3, dormir=lambda s: None, paralelo=4)
    assert ok and "2 workers" in msg


def test_de_a_uno_la_puerta_no_ve_el_segundo_aunque_este_sano():
    """La grieta que B371 dejó escrita: con un solo pid en todo el tope, un despliegue sano iría a volver.sh."""
    import puerta_salud
    ok, msg = puerta_salud.puerta("abc1234", pedir_una=_servicio_de_dos_workers(0.001), tope=0.3,
                                  paralelo=1)
    assert not ok and "[1001]" in msg


def test_el_cli_de_los_dos_pide_en_paralelo_por_omision():
    import puerta_salud
    import salud_workers
    assert salud_workers.PARALELO >= 3
    fuente_p = (pathlib.Path(puerta_salud.__file__)).read_text()
    fuente_s = (pathlib.Path(salud_workers.__file__)).read_text()
    assert "default=PARALELO" in fuente_p and "default=PARALELO" in fuente_s
