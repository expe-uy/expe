"""El banco confirma qué menú quedó registrado (B335, 14/10/2026).

EL CASO: el 12/10 el bot de prueba mostró el menú viejo después de recargar y no
se pudo saber por qué, porque el log decía «menú de comandos publicado: 16» **y
el menú viejo y el nuevo tenían los mismos 16** —se cambió un comando por otro—.
Un renglón que no distingue lo que dice distinguir es el modo degradado con la
cara del normal (14.1) y una afirmación sin verificar (14.3).

EL INSTRUMENTO, NO EL PRODUCTO: un error acá **da por bueno un banco que corre
con otro menú**, y lo que se prueba ahí decide qué se despliega.
"""

from tests.taller_marca import solo_en_el_taller
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "despliegue"))
import menu_del_banco as m  # noqa: E402

MENU = [{"command": "vigilar", "description": "vigilar un nombre"},
        {"command": "ayuda", "description": "qué puedo hacer"}]


def test_la_huella_distingue_un_comando_cambiado():
    """ES LO QUE «publicado: 16» NO PODÍA: el menú viejo y el nuevo tenían la
    misma cantidad, porque se cambió un comando por otro."""
    otro = [dict(MENU[0], command="avisarme_edictos"), MENU[1]]
    assert m.huella(MENU) != m.huella(otro)


def test_la_huella_distingue_el_ORDEN():
    """Telegram devuelve el menú en el orden en que se publicó, así que dos
    menús con los mismos comandos en distinto orden son distintos para
    `getMyCommands` y tienen que serlo acá."""
    assert m.huella(MENU) != m.huella(list(reversed(MENU)))


def test_la_huella_no_lleva_nada_de_nadie():
    """14.6: un comando es `/vigilar` y su descripción, que son textos
    nuestros; la huella además no deja leer ninguno."""
    h = m.huella(MENU)
    assert len(h) == 8 and all(c in "0123456789abcdef" for c in h)
    assert "vigilar" not in h


def test_coincide_lo_dice_con_la_huella():
    ok, mensaje = m.veredicto(list(MENU), list(MENU))
    assert ok
    assert m.huella(MENU) in mensaje


def test_no_coincide_DICE_QUE_HAY_REGISTRADO():
    """Las dos huellas y **los comandos que quedaron**: sin eso, quien lee el
    fallo no sabe qué menú está viendo la persona, que es la pregunta del
    12/10 que no se pudo contestar."""
    otro = [dict(MENU[0], command="avisarme_edictos"), MENU[1]]
    ok, mensaje = m.veredicto(otro, list(MENU))
    assert not ok
    assert "/avisarme_edictos" in mensaje, "dice lo que de verdad quedó"
    assert m.huella(MENU) in mensaje and m.huella(otro) in mensaje


def test_no_poder_leer_se_dice_DISTINTO_de_no_coincidir():
    """Son dos hechos (14.5): el primero deja la pregunta abierta y el segundo
    la contesta mal. Un solo texto para los dos no los separa."""
    ok, mensaje = m.veredicto(None, list(MENU))
    assert not ok
    assert "no sé si quedó bien" in mensaje
    assert "NO:" not in mensaje, "no afirma que no coincida: no pudo mirar"


@solo_en_el_taller
def test_el_banco_confirma_el_menu_despues_de_recargar():
    """LA MITAD DE FORMA, y se dice (14.3): que `banco.sh` lo llame. Puede dar
    falso verde si alguien lo llama y después ignora lo que dice — acá eso está
    a la vista, porque la llamada termina en `|| true` a propósito: el menú es
    comodidad y no puede frenar el banco."""
    raiz = pathlib.Path(__file__).resolve().parents[1]
    banco = (raiz / "despliegue" / "banco.sh").read_text()
    assert "menu_del_banco.py" in banco, (
        "banco.sh recarga el bot y no confirma qué menú quedó: es lo que el "
        "12/10 no se pudo contestar")
    # CONTRA EL COMMIT DEL BANCO Y NO CONTRA EL ÁRBOL: el banco corre el commit
    # desplegado, así que su menú puede ser legítimamente otro.
    assert 'menu_del_banco.py" "$BANCO"' in banco
    # Y NO EN UN `trap`: ahí correría cuando el script sale por otro error.
    assert "trap" not in banco or "menu_del_banco" not in banco.split("trap")[1][:200]


def test_el_log_del_arranque_dice_QUE_menu_publico(caplog):
    """La otra mitad del 12/10: `publicar_comandos` logueaba solo la cantidad.

    SE EJERCE EL LOG, no se busca la llamada en el fuente: la primera versión
    de este test miraba si el archivo contenía `huella_del_menu(comandos)`, **y
    eso aparece también en la DEFINICIÓN de la función**, así que no podía
    fallar (14.4: buscar una grafía en vez del hecho). Lo encontró su mutación.
    """
    from telegram.api import API, huella_del_menu

    class ApiFalsa(API):
        def __init__(self):
            self.pedidos = []

        def _pedir(self, metodo, datos, timeout=None):
            self.pedidos.append(metodo)
            return {}

    api = ApiFalsa()
    with caplog.at_level("INFO"):
        api.publicar_comandos(MENU)
    assert api.pedidos == ["setMyCommands"]
    assert huella_del_menu(MENU) in caplog.text, (
        "el log del arranque no dice QUÉ publicó, y el menú viejo y el nuevo "
        "tenían los mismos 16 comandos")


def test_el_menu_del_commit_se_calcula_con_el_entorno_del_bot_de_prueba(tmp_path):
    """25/10/2026: el verificador calculaba el menú SIN `prueba.env` y con `BOT_PUBLICO_PRUEBA=1` daba otro que el bot:
    un «NO» falso. El entorno sale del archivo, sin comentarios ni líneas en blanco."""
    env = tmp_path / "prueba.env"
    env.write_text("# un comentario\nTELEGRAM_TOKEN=abc\n\nBOT_PUBLICO_PRUEBA=1\n   # otro\n")
    assert m.entorno_del_bot(env) == {"TELEGRAM_TOKEN": "abc", "BOT_PUBLICO_PRUEBA": "1"}
