"""EL GUARDIA DE LA MÁQUINA QUE MANDA (B108).

Una instancia restaurada trae el token y las credenciales adentro, así que lo
que la distingue de la original no está en el disco sino en el nombre de la
máquina. Estos tests exigen las tres direcciones, y la que importa es la
tercera: que el guardia NO frene donde no hay a quién proteger.
"""

import maquina
import pytest

from sender import envio as mod_envio
from telegram import adaptador as mod_bot


def test_sin_la_variable_no_frena_nada():
    """La Mac de desarrollo y las pruebas no la declaran. Si frenara ahí, lo
    primero que haría alguien es sacar el guardia."""
    assert maquina.revisar({}, "la-que-sea") is None


def test_con_el_mismo_nombre_deja_mandar():
    assert maquina.revisar({maquina.VARIABLE: "expe"}, "expe") is None


def test_con_otro_nombre_no_manda_y_dice_los_dos_nombres():
    """El motivo tiene que decir CUÁL es cuál: quien lo lee está restaurando
    algo a las apuradas y necesita saber si es la copia o la original."""
    motivo = maquina.revisar({maquina.VARIABLE: "expe"}, "expe-restaurada")
    assert motivo and "expe-restaurada" in motivo and "expe" in motivo
    assert maquina.VARIABLE in motivo, "no dice qué cambiar si de verdad reemplaza"


@pytest.mark.parametrize("main, extra", [
    (mod_envio.main, {"BASE_URL": "https://expe.com.uy", "REMITENTE": "x",
                      "TELEGRAM_TOKEN": "x"}),
    (mod_bot.main, {"BASE_URL": "https://expe.com.uy", "TELEGRAM_TOKEN": "x"}),
])
def test_los_dos_procesos_que_mandan_se_niegan_a_arrancar(main, extra, monkeypatch, capsys):
    """LO QUE SE VERIFICA ES QUE NO ARRANQUE, no que el guardia esté escrito.

    Un test que solo mirara que la línea existe es de los que dan falso verde
    (14.3): lo que importa es que el proceso muera antes de tocar la cola.
    """
    monkeypatch.setattr(maquina.socket, "gethostname", lambda: "otra-maquina")
    for k, v in dict(extra, DATABASE_URL="postgresql:///nada",
                     **{maquina.VARIABLE: "la-de-produccion"}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr("sys.argv", ["x"])
    assert main() == 1
    # Y SE MIRA POR QUÉ (18/09/2026): cuando se agregó el control de la
    # dirección base antes que este, el test siguió en verde porque el proceso
    # moría por la dirección, y el catálogo lo marcó como NO EJERCIDA. Un
    # "no arrancó" sin motivo se sostiene con cualquier control que vaya antes.
    assert "otra-maquina" in capsys.readouterr().err


# ───────────────────────────────────────────────────────────────────────────
# LA GUARDA POR INSTANCIA (B343, 13/10/2026)
#
# Distingue una COPIA RESTAURADA por el `instance-id` de la metadata, que no
# viaja con el disco. Las tres direcciones, y la que importa es la tercera: que
# NO frene donde no hay a quién proteger (la Mac, el banco).
# ───────────────────────────────────────────────────────────────────────────

import pathlib
import re
import sys

import psycopg  # noqa: F401  (los arranques lo importan; falla temprano si falta)

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def _no_se_lee(*a, **k):
    raise AssertionError("sin la variable declarada no hay nada que preguntarle a la metadata")


def test_sin_la_variable_no_pregunta_ni_frena():
    """La Mac y el banco no la declaran. **Y no se le pregunta nada a la
    metadata**: en la Mac no responde, y esperar el timeout en cada arranque
    sería castigar al único entorno que no tiene a quién proteger."""
    assert maquina.revisar_instancia({}, _no_se_lee) is None
    assert maquina.revisar_instancia({maquina.VARIABLE_INSTANCIA: "  "}, _no_se_lee) is None


def test_con_la_misma_instancia_deja_correr():
    assert maquina.revisar_instancia(
        {maquina.VARIABLE_INSTANCIA: "i-prod"}, lambda: "i-prod") is None


def test_con_otra_instancia_no_corre_y_dice_cual_es_cual_en_una_linea():
    motivo = maquina.revisar_instancia(
        {maquina.VARIABLE_INSTANCIA: "i-prod"}, lambda: "i-copia")
    assert motivo and "i-copia" in motivo and "i-prod" in motivo
    assert maquina.VARIABLE_INSTANCIA in motivo, "no dice qué cambiar si reemplaza"
    assert "\n" not in motivo, "el pedido es un mensaje de UNA línea"


def test_si_la_metadata_no_responde_con_la_variable_declarada_no_corre():
    """LA DIRECCIÓN QUE FALLA EN SILENCIO: una guarda que ante la duda deja pasar
    es la que no frena nada el día que AWS tarda en contestar."""
    motivo = maquina.revisar_instancia(
        {maquina.VARIABLE_INSTANCIA: "i-prod"}, lambda: None)
    assert motivo, "con la metadata callada y la variable declarada tiene que negarse"
    assert "metadata" in motivo, "tiene que decir POR QUÉ: no es lo mismo que una copia"


# LAS SEIS ENTRADAS QUE HABLAN HACIA AFUERA. Se llaman de verdad, con la
# variable declarada y una instancia que no es: lo que se verifica es que NO
# ARRANQUEN y que lo digan, no que la línea esté escrita (14.3).
def _entradas():
    from archivo_edictos import main as bajada
    from resumen.job import main as resumen
    from sender.envio import main as sender
    from tanda_edictos import main as tanda
    from telegram.adaptador import main as bot
    from worker.chequeo import main as worker
    base_bot = {"BASE_URL": "https://expe.com.uy", "TELEGRAM_TOKEN": "x"}
    return [
        ("bot", bot, base_bot, []),
        ("sender", sender, dict(base_bot, REMITENTE="x"), []),
        ("worker", worker, {}, []),
        ("tanda", tanda, {}, []),
        ("bajada", lambda: bajada(["bajar"]), {}, []),
        ("resumen", resumen, {}, []),
    ]


@pytest.mark.parametrize("nombre", ["bot", "sender", "worker", "tanda", "bajada", "resumen"])
def test_cada_arranque_que_habla_hacia_afuera_se_niega_en_una_copia(nombre, monkeypatch, capsys):
    """El código de salida es el de ESTA guarda y no el de otra falla, y el
    motivo nombra la instancia: el test viejo de B108 quedó en verde una vez
    porque el proceso moría por OTRO control que iba antes (18/09/2026)."""
    entradas = {n: (f, env) for n, f, env, _ in _entradas()}
    main, env = entradas[nombre]
    monkeypatch.setattr(maquina, "instancia_de_la_metadata", lambda timeout=2: "i-copia")
    for k, v in dict(env, DATABASE_URL="postgresql:///nada",
                     **{maquina.VARIABLE_INSTANCIA: "i-de-produccion"}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr("sys.argv", ["x"])
    assert main() == maquina.CODIGO_INSTANCIA
    err = capsys.readouterr().err
    assert "i-copia" in err and "i-de-produccion" in err, err


# QUÉ VA ADENTRO Y QUÉ AFUERA, UNIDAD POR UNIDAD (decisión del 13/10/2026). Una
# lista hecha a mano no tiene verificación (14.5), así que el test exige que
# TODA unidad del repo figure en una de las dos: una unidad nueva obliga a
# decidir, y la decisión queda escrita con su motivo.
ADENTRO = {
    "expe-telegram": "bot: habla con las personas",
    "expe-sender": "manda los avisos",
    "expe-worker": "consulta al Poder Judicial",
    "expe-edictos-noche": "tanda con bajada: consulta al Poder Judicial y avisa",
    "expe-edictos-pedidas": "la tanda en su modo de búsqueda, cada minuto; la guarda va al "
                            "principio de `main`, así que cubre los tres modos",
    "expe-edictos": "bajada de las 07:00: consulta al Poder Judicial",
    "expe-resumen": "manda un correo a administración",
    "expe-actividad": "manda el parte de la noche al chat de alertas",
    "expe-reintento-pj": "consulta al Poder Judicial (B464)",
}
AFUERA = {
    "expe-web": "nadie llega a una copia (decisión del responsable, 13/10/2026)",
    "expe-inactividad": "solo encola en la base; el que manda es el sender",
    "expe-mantenimiento": "solo limpia tablas y topes en la base",
    "expe-vigia": "es el canal por el que nos enteramos: si una copia nace, tiene "
                  "que poder avisar que sus unidades se niegan",
    "expe-caido@": "lo dispara OnFailure; avisa por el bot de prueba",
    "expe-recursos": "mira el certificado, el disco y la memoria de ESTA máquina (B561); solo avisa",
    "expe-dump": "sube la base de ESTA máquina (B558); en una copia la credencial del remoto no está "
                 "(se pone a mano en /etc/expe) y el script sale con 2 sin subir nada",
}


def _unidades():
    return {p.stem for p in (RAIZ / "despliegue" / "systemd").glob("expe-*.service")}


def test_toda_unidad_esta_clasificada_adentro_o_afuera():
    sin = _unidades() - set(ADENTRO) - set(AFUERA)
    assert not sin, f"unidad sin decidir si lleva la guarda por instancia: {sorted(sin)}"
    sobran = (set(ADENTRO) | set(AFUERA)) - _unidades()
    assert not sobran, f"clasificadas pero ya no existen: {sorted(sobran)}"
    assert not (set(ADENTRO) & set(AFUERA))


def test_el_modulo_de_cada_unidad_de_adentro_llama_a_la_guarda():
    """La otra mitad de la clasificación: no alcanza con decir «adentro», el
    módulo que la unidad ejecuta tiene que llamar a la guarda. Mira el FUENTE,
    así que agarra el olvido y no el comportamiento (ese lo ejerce el test de
    arriba); un módulo nuevo que cambie de nombre lo pone en rojo acá."""
    for unidad in ADENTRO:
        texto = (RAIZ / "despliegue" / "systemd" / f"{unidad}.service").read_text(encoding="utf-8")
        modulo = re.search(r"-m ([\w.]+)", texto).group(1)
        ruta = RAIZ / (modulo.replace(".", "/") + ".py")
        assert "maquina.exigir_instancia()" in ruta.read_text(encoding="utf-8"), (
            f"{unidad} corre {modulo} y no llama a maquina.exigir_instancia()")


def test_la_unidad_del_bot_no_reintenta_el_codigo_con_que_se_niega():
    """Sin esto una copia se reiniciaría cada 10 segundos para volver a negarse,
    con un OnFailure por vuelta. El número lo escribe la unidad y lo define
    `maquina.py`: dos lugares para el mismo hecho (14.4), así que se cruzan."""
    texto = (RAIZ / "despliegue" / "systemd" / "expe-telegram.service").read_text(encoding="utf-8")
    m = re.search(r"^RestartPreventExitStatus=(.+)$", texto, re.M)
    assert m, "la unidad del bot no declara RestartPreventExitStatus"
    assert str(maquina.CODIGO_INSTANCIA) in m.group(1).split()


def test_el_codigo_de_la_instancia_no_se_pisa_con_los_de_otras_fallas():
    assert maquina.CODIGO_INSTANCIA not in (0, 1, 2)
