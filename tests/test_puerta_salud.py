"""La puerta que decide si un despliegue quedó bien (B371, 16/10/2026).

EL CASO: `salud_workers.py` mandó a `volver.sh` **dos veces seguidas sobre
despliegues sanos** —los dos workers corriendo el commit nuevo, medido desde
afuera en el momento— y las dos veces se anuló a mano. Con B368 la vuelta atrás
es automática y sin humano, así que un instrumento que miente así **deshace un
despliegue bueno solo**.

LO QUE ESTOS TESTS SOSTIENEN son los tres casos que pidió el responsable: dos
pids con el commit nuevo dentro del tope pasa; un solo pid en todo el tope
falla; un pid con el commit viejo pasado el tope falla. **El reloj y los pedidos
se inyectan**, así que ninguno depende de la hora ni tarda cinco minutos (14.3:
un test que depende del reloj pasa o falla según la hora).
"""
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "despliegue"))
import puerta_salud  # noqa: E402
import salud_workers  # noqa: E402

NUEVO, VIEJO = "4a6fad0", "baee978"


class Reloj:
    """Un reloj que avanza medio segundo por consulta, como el `dormir` real."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def dormir(self, segundos):
        self.t += segundos


def _correr(respuestas, tope=300):
    """Corre la puerta con `respuestas` como una cola que se repite al final."""
    reloj = Reloj()
    cola = list(respuestas)
    pedidos = []

    def pedir(url):
        r = cola.pop(0) if len(cola) > 1 else cola[0]
        pedidos.append(r)
        return r

    ok, mensaje = puerta_salud.puerta(NUEVO, pedir_una=pedir, tope=tope,
                                      reloj=reloj, dormir=reloj.dormir)
    return ok, mensaje, len(pedidos)


def test_dos_pids_con_el_commit_nuevo_dentro_del_tope_pasa():
    ok, mensaje, pedidos = _correr([(200, {"pid": 1, "commit": NUEVO}),
                                    (200, {"pid": 2, "commit": NUEVO})])
    assert ok, mensaje
    assert "[1, 2]" in mensaje and pedidos == 2, mensaje


def test_el_SEGUNDO_pid_que_tarda_en_arrancar_igual_pasa():
    """EL CASO REAL DEL 16/10, en chico: un worker todavía arrancando no toma
    pedidos, y el viejo lo contaba como «no está atendiendo» a los 30 segundos.
    Acá el segundo aparece recién después de 40 consultas, o sea 20 segundos."""
    tarde = [(200, {"pid": 1, "commit": NUEVO})] * 40 + [(200, {"pid": 2, "commit": NUEVO})]
    ok, mensaje, pedidos = _correr(tarde)
    assert ok and pedidos == 41, (mensaje, pedidos)


def test_un_solo_pid_en_todo_el_tope_falla():
    """Lo que la garantía de B363 no afloja: un solo worker contestando puede
    ser el otro quedado atrás del disco, y `/salud` no lo diría nunca."""
    ok, mensaje, _ = _correr([(200, {"pid": 1, "commit": NUEVO})])
    assert not ok
    assert "hacen falta 2" in mensaje, mensaje


def test_un_pid_con_el_commit_viejo_pasado_el_tope_falla():
    ok, mensaje, _ = _correr([(200, {"pid": 1, "commit": NUEVO}),
                              (200, {"pid": 2, "commit": VIEJO})])
    assert not ok
    assert "contestaron otra cosa" in mensaje and VIEJO in mensaje, mensaje


def test_una_web_que_no_contesta_falla_y_lo_dice():
    """Un 0 no es un pid: sin respuesta no hay nada que afirmar."""
    ok, mensaje, _ = _correr([(0, {})])
    assert not ok and "0 pid(s)" in mensaje, mensaje


def test_el_tope_son_cinco_minutos_y_no_una_cuenta_de_intentos():
    """De dónde sale el número: es el criterio escrito antes de desplegar —los
    dos workers con el commit nuevo dentro de 5 minutos— que acertó las dos
    veces que el viejo falló."""
    assert puerta_salud.TOPE_SEGUNDOS == 300
    assert puerta_salud.PIDS_MINIMOS == 2


def test_el_registro_anota_pid_hora_y_codigo_por_intento(tmp_path):
    """Lo que deja datos para arreglar el chequeo viejo (B371): sin esto, lo
    único que hay es la hipótesis del arranque lento."""
    destino = tmp_path / "sub" / "salud.log"
    anotar = salud_workers.anotar_en(str(destino))
    anotar(557362, 200, NUEVO)
    anotar(None, 0, "")
    lineas = destino.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 2
    assert "pid=557362 codigo=200 commit=" + NUEVO in lineas[0], lineas[0]
    assert lineas[0][:4].isdigit() and lineas[0][10] == "T", "falta la hora ISO"
    assert "pid=None codigo=0 commit=-" in lineas[1], lineas[1]


def test_un_registro_que_no_se_puede_escribir_no_frena_el_despliegue(capsys):
    """Un registro es un dato, no una garantía: si no se puede abrir, se dice y
    se sigue. Frenar un despliegue por el archivo de diagnóstico sería frenar
    por algo que no afecta a lo verificado (14.3)."""
    salud_workers.anotar_en("/no/existe/ni/puede/salud.log")(1, 200, NUEVO)
    assert "no se pudo anotar" in capsys.readouterr().err
