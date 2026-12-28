"""
Candados sobre los textos al usuario.

No verifican redacción, que se valida con un abogado. Verifican lo que no
puede pasar nunca: que falte el pie, o que se cuele algo que R1, R2 o la
sección 7 prohíben.
"""

from tests.taller_marca import solo_en_el_taller
import pathlib
import re
import os
from pathlib import Path

import pytest

import textos

BAJA = "https://ej.uy/b/tok"

DATOS = {
    textos.MOVIMIENTO: dict(alias="divorcio", lista="  03/09/2026 · Algo",
                            cta=textos.CTA_SIN_DECRETO, limite="",
                            ubicacion="",
                            link="https://ej.uy/v/t"),
    # La fecha del lote y el párrafo de las audiencias, que el sender pasa siempre (vacío si no hay ninguna).
    textos.DESAPARICION: dict(alias="divorcio", link="https://ej.uy/v/t", fecha="08/09/2026", audiencias=""),
    textos.RESERVA: dict(alias="divorcio", audiencias=""),
    textos.INACTIVIDAD: dict(alias="divorcio", meses=6, fecha_baja="15/03/2027", segundo="",
                             fecha_ultimo="03/09/2026", link_seguir="https://ej.uy/s/t"),
    # El mismo aviso con el expediente en Archivo: mismos datos, otro cuerpo
    # (BACKLOG B91). Entró solo a los tests de abajo, que es para lo que existe
    # que esta lista se cruce contra `CUERPOS`.
    textos.INACTIVIDAD_ARCHIVO: dict(alias="divorcio", meses=6,
                                     fecha_baja="15/03/2027", segundo="", fecha_ultimo="03/09/2026",
                                     link_seguir="https://ej.uy/s/t"),
    textos.RENOVACION: dict(alias="divorcio", link="https://ej.uy/v/t"),
    textos.BIENVENIDA: dict(alias="divorcio", link="https://ej.uy/v/t"),
    # Sin alias: se borra todo, no un expediente.
    textos.BORRAR: dict(link="https://ej.uy/borrar/t"),
    # SIN ALIAS TAMBIÉN, y por otro motivo: esto le llega a quien sigue
    # uno o tres, y el mensaje vale igual para los dos casos. Nombrar uno sería
    # elegir cuál (R1 además: no nombra ningún expediente).
    textos.EDICTOS_YA_ESTABAS: dict(),
}


def test_estan_todos_los_motivos():
    """La lista de casos sale de `CUERPOS` y no de una lista escrita a mano:
    un motivo nuevo entra solo a los tests de abajo en vez de quedar afuera
    sin que nadie lo note.

    Esto NO garantiza que alguien produzca el motivo, que es otra cosa y es la
    que dejó al aviso de desaparición sin existir durante meses (sección 14).
    """
    assert set(DATOS) == set(textos.CUERPOS)


@pytest.mark.parametrize("motivo", list(DATOS))
def test_el_pie_va_en_todos(motivo):
    """Es el punto que más importa: sin esto alguien puede creer que quedó
    notificado y no presentarse a algo."""
    _, cuerpo = textos.armar(motivo, BAJA, **DATOS[motivo])
    assert "no reemplaza las notificaciones del juzgado" in " ".join(cuerpo.split())
    assert cuerpo.count(textos.PIE) == 1


@pytest.mark.parametrize("motivo", list(DATOS))
def test_todos_ofrecen_la_baja(motivo):
    _, cuerpo = textos.armar(motivo, BAJA, **DATOS[motivo])
    assert BAJA in cuerpo


@pytest.mark.parametrize("motivo", list(DATOS))
def test_ningun_asunto_identifica_el_expediente(motivo):
    """R1: el asunto no nombra el expediente ni deja ver la materia."""
    asunto, _ = textos.armar(motivo, BAJA, **DATOS[motivo])
    assert "divorcio" not in asunto.lower()
    assert not any(c.isdigit() for c in asunto)


@pytest.mark.parametrize("motivo", list(DATOS))
def test_la_primera_linea_de_telegram_tampoco_identifica_el_expediente(motivo):
    """La primera línea de Telegram es como el asunto del correo (R1): sin alias ni IUE. En el cuerpo sí."""
    import re
    # Lo que sale por Telegram lleva arriba el asunto del correo (`sender.envio.armar`).
    primera = str(textos.con_asunto(*textos.armar(motivo, None, canal="telegram", **DATOS[motivo]))).split("\n")[0]
    assert "divorcio" not in primera.lower(), primera
    assert not re.search(r"\d+-\d+/\d{4}", primera), primera


def test_los_bloques_vacios_no_dejan_renglones_de_mas():
    """Un bloque opcional vacío (la ubicación, la lista de días) dejaba
    sus saltos de línea igual, y el aviso salía con tres renglones en blanco en
    el medio. No lo arregla `strip`, que solo toca las puntas."""
    assert textos._un_renglon_entre_bloques("a\n\n\n\nb") == "a\n\nb"
    assert textos._un_renglon_entre_bloques("a\n\nb") == "a\n\nb"
    assert textos._un_renglon_entre_bloques("a\nb") == "a\nb"
    # Y el cuerpo armado con los dos bloques vacíos no los deja pasar.
    _, cuerpo = textos.armar(textos.MOVIMIENTO, BAJA,
                             alias="divorcio", lista="", ubicacion="",
                             limite="", cta="", link="")
    assert "\n\n\n" not in cuerpo


IUE_EJEMPLO = "999-99999/2099"


def test_ningun_mail_trae_una_iue():
    """Sección 7: la IUE no va nunca en el cuerpo del mail.

    Se revisan los textos que efectivamente se mandan, que es donde aplica la
    regla. El bot sí muestra una IUE de ejemplo, porque tiene que enseñar el
    formato; el test de abajo se ocupa de que sea la sintética.
    """
    import re
    for nombre, valor in list(textos.ASUNTOS.items()) + list(textos.CUERPOS.items()):
        assert not re.search(r"\d+-\d+/\d{4}", valor), nombre
    for nombre in ("PIE", "BAJA", "PIE_PAGINA"):
        assert not re.search(r"\d+-\d+/\d{4}", getattr(textos, nombre)), nombre


def test_toda_iue_del_modulo_es_la_sintetica():
    """Los textos del bot enseñan el formato con un ejemplo. Que no se cuele
    ahí una IUE real, que es un puntero a la carátula de alguien."""
    import re
    for nombre, valor in textos_de_usuario():
        if nombre.startswith("_") or not isinstance(valor, str):
            continue
        for hallada in re.findall(r"\d+-\d+/\d{4}", valor):
            # EL DE LOS TEXTOS ES 1-12345/2025, y es el único: el de 2099 no aparece en ningún texto. ESCRITO ACÁ Y NO LEÍDO
            # DE `textos.EJEMPLO_IUE`: comparar contra la constante haría pasar cualquier valor que alguien le ponga (lo
            # mostró la prueba de romperlo, 19/09/2026).
            assert hallada == "1-12345/2025", f"{nombre}: {hallada}"


def test_el_pie_no_se_puede_pisar_desde_afuera():
    """`armar` lo concatena siempre. Intentar anularlo por parámetro no hace
    nada, que es justo lo que se quiere: no hay forma de mandar un mail sin
    el pie salvo editando este módulo, y editarlo manda el cambio a revisión."""
    _, cuerpo = textos.armar(textos.DESAPARICION, BAJA, PIE="",
                             **DATOS[textos.DESAPARICION])
    assert textos.PIE in cuerpo


def test_motivo_desconocido_es_error():
    with pytest.raises(ValueError):
        textos.armar("cualquiera", BAJA, alias="x")


def test_alias_automatico():
    assert textos.ALIAS_AUTOMATICO.format(n=2) == "Expediente 2"


@solo_en_el_taller
def test_no_hay_textos_que_nadie_use():
    """No hay textos que nadie use."""
    import collections
    import pathlib
    import re

    # SE LEE EL PROYECTO, NO EL ENTORNO. Antes era un `rglob`
    # sobre `.`, que **entraba a `.venv`**: escaneaba miles de archivos de las
    # dependencias, y además un nombre que apareciera en una librería contaba
    # como uso. Las dos cosas están mal, y la segunda es de correctitud.
    FUERA = {".venv", ".git", "tests", "local", "node_modules", "__pycache__"}
    archivos = [p for p in pathlib.Path(".").rglob("*.py")
                if not FUERA & set(p.parts)]
    archivos += list(pathlib.Path("web").rglob("*.html"))
    todo = "\n".join(p.read_text(encoding="utf-8") for p in archivos)

    # UNA SOLA PASADA, NO UNA POR CONSTANTE. Eran 296 búsquedas sobre el
    # proyecto entero y se comía 76 de los 90 segundos de la suite: el 84%.
    # Contar los identificadores una vez y mirar el contador da exactamente lo
    # mismo, porque `\b<NOMBRE>\b` y el token completo coinciden: `BOT_TOPE_X`
    # no aporta a `BOT_TOPE` en ninguna de las dos formas.
    veces = collections.Counter(re.findall(r"\b_?[A-Z][A-Z0-9_]*\b", todo))

    # `textos.py` cuenta: `CUERPOS` y `ASUNTOS` los usan desde ahí. Por eso se
    # exige MÁS de una aparición: la definición más al menos un uso.
    huerfanos = [n for n in vars(textos)
                 if n.isupper() and isinstance(getattr(textos, n), str)
                 and veces[n] < 2]
    assert huerfanos == [], f"textos que nadie emite: {huerfanos}"


def test_ningun_texto_nombra_la_caratula():
    """Ningún TEXTO nombra la carátula (la palabra «Carátula»).

    R1 tiene UNA excepción, decidida por el responsable: la pantalla «¿Es tu expediente?» muestra los primeros 15
    caracteres, que es el fragmento y no la palabra; este test sigue afirmando que ningún texto de usuario dice
    «Carátula», y el alcance del fragmento lo fija `tests/test_b582_fragmento_alcance.py`. Antes hubo un fragmento
    TAPADO que se revirtió (con apellidos cortos no hay recorte posible)."""
    for motivo, datos in DATOS.items():
        _, cuerpo = textos.armar(motivo, BAJA, **datos)
        assert "Carátula" not in cuerpo, motivo

    nombran = [n for n, v in textos_de_usuario()
               if n.isupper() and isinstance(v, str) and "Carátula" in v
               and n != "WEB_FICHA_CARATULA"]  # La ficha del resultado lleva la carátula con los nombres tapados
    assert nombran == [], nombran


# --- Los textos de nivel nombran lo que el nivel avisa -----------

# Palabra que puede aparecer en el texto -> tipo del diccionario que la
# respalda. Si el texto nombra algo, ese algo tiene que avisar en ese nivel.
PALABRAS_DE_NIVEL = {
    "decreto": "decreto",
    "audiencia": "casillero de audiencias",
    "archivo": "archivo",
    "juzgado": "otro juzgado (remite)",
    "notificaci": "notificaciones",
    "término": "casillero término",
    "prueba": "mesa de prueba",
    "equipo técnico": "etec",
}


@pytest.mark.parametrize("nivel, plantilla", [
    ("MENOS", "BOT_NIVEL_MENOS"), ("MAS", "BOT_NIVEL_MAS")])
def test_el_texto_del_nivel_no_promete_avisos_que_no_llegan(nivel, plantilla):
    """`MENOS` no avisa de notificaciones: son CLAVE. Un texto que promete un
    aviso que no llega es la falla silenciosa en su forma más cara, porque la
    persona deja de mirar confiando en que le vamos a avisar."""
    from worker import reglas

    # `avisa` solo lo usa MENOS; a MAS le sobra y `format` lo ignora.
    texto = getattr(textos, plantilla).format(alias="x", avisa=reglas.lo_que_avisa(reglas.MENOS)).lower()
    for palabra, tipo in PALABRAS_DE_NIVEL.items():
        if palabra in texto:
            assert reglas.avisa(tipo, nivel), (
                f"{plantilla} nombra {palabra!r} y {nivel} no avisa de {tipo!r}")


def test_ningun_texto_del_bot_dice_notificar():
    """El bot no promete «notificar»: la notificación judicial tiene efectos. Se prohíbe que el sujeto seamos nosotros, no la
    palabra, que explica qué es un edicto.
    """
    # El verbo con nosotros de sujeto o la persona de objeto, con límite de palabra («quedaste notificado» contiene «te
    # notifica»).
    nuestras = re.compile(
        r"\b(notificamos|notificaremos|notificaré|notificarte"
        r"|te\s+(vamos\s+a\s+)?notifica\w*"
        r"|(vamos|podemos)\s+a?\s*notificar)\b", re.I)
    for nombre, valor in textos_de_usuario():
        if nombre in ("PIE", "PIE_PAGINA"):
            continue          # Son los que EXPLICAN la diferencia
        hallado = nuestras.search(leido(valor))
        assert hallado is None, f"{nombre}: dice «{hallado.group(0)}»"


def test_el_aviso_dice_como_bajar_el_volumen():
    """Arranca en MAS. Sin una salida a mano, quien recibe más de lo que quiere no
    tiene forma de saber que se puede regular, y lo único que le queda es
    silenciar el chat o bloquear el bot.

    La salida estaba en la confirmación del alta, y el recorrido como usuario nuevo y el documento de
    los 21 textos la sacan de ahí: el alta junta demasiadas cosas. Queda donde la
    persona la necesita, en cada aviso de movimiento: el botón «Menos avisos» de Telegram, con la suscripción."""
    import politicas
    from sender import envio

    assert politicas.NIVEL_INICIAL == "MAS"
    assert "/menos" not in textos.BOT_ALTA_HECHA

    class Armado:
        link_vista, hay_decreto, boton_url, con_acciones, con_menos = "https://ej.uy/x", False, None, True, True
        link_cuenta = ""

    filas = envio.botones_de_aviso(Armado(), 7)
    assert [{"text": textos.BOTON_MENOS, "callback_data": "MENOS:7"}] in filas


def test_la_ayuda_no_dice_que_NOMBRE_use_el_ultimo_avisado():
    """Dejó de ser cierto cuando NOMBRE pasó a preguntar cuál."""
    assert "último expediente del que te avisé" not in textos.BOT_COMANDOS


# --- Pedir algo que el sistema va a rechazar --------------------------------

def test_ningun_texto_pide_una_sola_palabra():
    """EL SISTEMA ACEPTA VARIAS Y EL TEXTO PEDÍA UNA.

    El alias admite espacios hasta `MAX_ALIAS`, y tres textos decían "una
    palabra". Quien escribía "divorcio raro" hacía algo perfectamente válido
    creyendo que estaba mal, o peor: hacía exactamente lo que le pedimos y el
    bot le contestaba que no entendió (sección 14).
    """
    from bot import comandos

    assert comandos.parsear("ALIAS divorcio raro").argumento == "divorcio raro"
    # POR `textos_de_usuario` Y POR `leido`, no por `vars(textos)`:
    # así ve también la FAQ, que son 344 textos que este barrido no miraba,
    # y encuentra la frase aunque venga partida por el ancho del correo.
    for nombre, valor in textos_de_usuario():
        assert "una palabra" not in leido(valor), nombre


def test_el_texto_del_nombre_dice_el_tope_que_el_sistema_aplica():
    """Y si dice un número, que sea el que el código usa."""
    from bot import comandos

    t = textos.BOT_NOMBRE_SIN_ARGUMENTO.format(alias="x",
                                               tope=comandos.MAX_ALIAS)
    assert f"{comandos.MAX_ALIAS} caracteres" in t


# --- Números escritos adentro de una frase ---------------------------------

def _recorrer(nombre, valor):
    """Todo el texto de una constante, incluidas tuplas y listas (ahí está la FAQ). LO QUE NO CUBRE: textos armados en el código o que
    vengan de la base.
    """
    if isinstance(valor, str):
        yield nombre, valor
    elif isinstance(valor, dict):
        for clave, sub in valor.items():
            yield from _recorrer(f"{nombre}[{clave!r}]", sub)
    elif isinstance(valor, (tuple, list)):
        for i, sub in enumerate(valor):
            yield from _recorrer(f"{nombre}[{i}]", sub)


def textos_de_usuario():
    """Las constantes de `textos.py`, que es todo lo que la persona lee."""
    for nombre, valor in vars(textos).items():
        # `EMOJIS_PERMITIDOS` no es un texto que alguien lea: es la lista de lo
        # permitido, y su clave ES el emoji.
        if not nombre.isupper() or nombre in ("EMOJIS_PERMITIDOS", "SIMBOLOS_DE_MENU"):
            continue
        yield from _recorrer(nombre, valor)


def leido(valor):
    """El texto como se lee, con los saltos colapsados: todo barrido de frases pasa por acá, porque el corte del correo parte las
    frases.
    """
    return re.sub(r"\s+", " ", valor)


# UNA EXCEPCIÓN, DECLARADA Y POR EL VALOR: la pregunta nueva
# «¿Con qué frecuencia revisan…?» está APROBADA POR DELEGACIÓN del responsable
# con «varias veces al día, todos los días». Es la cadencia escrita en
# castellano que esta regla prohíbe, y se asume a sabiendas: es cierta hoy
# (cada dos horas, todos los días) y es la que más probablemente cambie. Si
# cambia la cadencia, esa respuesta es la primera que hay que revisar. La
# regla no se afloja para ningún otro texto (14.3).
_FRECUENCIA = "Revisamos el sistema del Poder Judicial varias veces al día, todos los días."


def _es_la_de_la_frecuencia(valor):
    return _FRECUENCIA in leido(valor)


def test_ningun_texto_anuncia_una_cadencia():
    """Ningún texto nombra una cadencia: cambia en `politicas` y nadie vuelve a los textos."""
    prohibidas = ("todos los días", "todos los dias", "cada día", "cada dia",
                  "cada hora", "una vez por día", "dos veces por día",
                  "diariamente", "por hora")
    # «Dejá de entrar todos los días a ver si pasó algo.» habla de lo que HACE LA PERSONA, no de cuándo consultamos
    # nosotros: no es una cadencia nuestra. Es la única excepción y va por nombre.
    es_de_la_persona = {"PORTADA_CIERRE_TITULO"}
    # La búsqueda de un nombre en los edictos sí es diaria y la persona preguntaba si lo era: la cuenta y el
    # correo para entrar lo dicen. La sostiene el timer, que se mira acá mismo para que el texto no quede mintiendo si cambia.
    timer = (Path(__file__).resolve().parent.parent / "despliegue" / "systemd" / "expe-edictos-noche.timer").read_text(encoding="utf-8")
    assert "OnCalendar=*-*-* 20:00:00" in timer
    es_de_la_persona |= {"CUENTA_EDICTO_ULTIMA", "VERIFICACION_NOMBRE"}
    for nombre, valor in textos_de_usuario():
        if nombre in es_de_la_persona:
            continue
        for frase in prohibidas:
            if _es_la_de_la_frecuencia(valor):
                continue
            assert frase not in leido(valor).lower(), f"{nombre}: dice «{frase}»"


def test_todo_numero_con_unidad_sale_de_una_constante():
    """Todo número con unidad sale de una constante, leyendo el fuente. Los ejemplos de IUE inventados quedan afuera (R5)."""
    import ast
    import re

    permitidos = {"BOT_PEDIR_IUE", "BOT_IUE_INVALIDA", "BOT_COMANDOS",
                  "ALTA_AYUDA_IUE", "BOT_QUE_ES"}
    unidad = (r"(minutos?|horas?|d[ií]as?|semanas?|meses|a[ñn]os?|"
              r"caracteres?|palabras?|veces|expedientes?|decretos?)")
    patron = re.compile(rf"\b\d+\s+{unidad}\b", re.I)

    fuente = Path(textos.__file__).read_text()
    for nodo in ast.parse(fuente).body:
        if not isinstance(nodo, ast.Assign):
            continue
        nombres = [t.id for t in nodo.targets
                   if isinstance(t, ast.Name) and t.id.isupper()]
        if not nombres or set(nombres) & permitidos:
            continue
        for sub in ast.walk(nodo.value):
            if not (isinstance(sub, ast.Constant) and isinstance(sub.value, str)):
                continue
            encontrado = patron.search(sub.value)
            assert encontrado is None, (
                f"{nombres[0]} (línea {sub.lineno}): «{encontrado.group(0)}» "
                f"escrito a mano. El número va en politicas.py y el texto "
                f"lo interpola.")


# --- La baja se llama igual en todos lados ----------------------------------

def test_la_ayuda_y_el_boton_nombran_la_baja_igual():
    """El comando no cambia (/baja es corto y se tipea bien), el nombre sí."""
    assert textos.BOTON_BAJA == "Dejar de seguir"


def test_el_texto_de_menos_dice_como_volver():
    """Reversible y pegado al de la baja: no confirma antes, avisa después.

    Un paso previo en algo reversible es fricción; un recibo sin salida en
    algo reversible es una trampa.
    """
    assert textos.BOT_NIVEL_MENOS == textos.CUENTA_NIVEL_MENOS


def test_ningun_texto_manda_a_escribir_lo_que_un_boton_resuelve():
    """Ningún texto con botones manda a escribir lo mismo, tampoco borrar todo: la fricción es el botón que dice lo que hace."""
    con_botones = (textos.BOT_RECONOCES, textos.BOT_BAJA_CONFIRMAR,
                   textos.BOT_NOMBRE_SIN_ARGUMENTO)
    for t in con_botones:
        assert "Escribí SI" not in t and "Respondé SI" not in t, t[:60]

    assert "escribí BORRAR TODO" not in textos.BOT_BORRAR_CONFIRMAR, (
        "la confirmación de borrado se toca, no se escribe (20/09/2026, B176)")
    assert textos.BOTON_BORRAR_SI and textos.BOTON_BORRAR_NO
    assert "borrar" in textos.BOTON_BORRAR_SI.lower(), (
        "el texto del botón ES la confirmación: tiene que decir qué hace")


def _plano(texto):
    return " ".join(texto.split()).lower()


def test_la_faq_publicada_no_ofrece_edictos_mientras_no_existan():
    """UNA PÁGINA QUE OFRECE ALGO QUE EL SISTEMA NO HACE (sección 14.5).

    Las preguntas de edictos están escritas y revisables, pero el seguimiento
    no existe. Mientras `politicas.EDICTOS_ACTIVO` sea False, la FAQ publicada
    (la página, el JSON-LD y el comando del bot) no puede nombrarlo.
    """
    if textos.politicas.EDICTOS_ACTIVO:
        assert list(textos.FAQ) == list(textos.FAQ_CON_EDICTOS)
    else:
        # Por contenido y no por identidad: desde que la lista está agrupada, la
        # plana se DERIVA de los grupos, así que no es el mismo objeto. Lo que
        # importa es que sean las mismas preguntas y las mismas respuestas.
        # CONTRA LO PUBLICABLE: `FAQ_SIN_EDICTOS` es el catálogo, y las
        # tapadas están ahí sin publicarse.
        assert sorted(textos.FAQ) == sorted(textos._sin_las_del_bot(textos.FAQ_SIN_EDICTOS))
        todo = _plano(" ".join(p + " " + r for p, r in textos.FAQ))
        assert "edicto" not in todo


def test_con_edictos_se_sabe_desde_arriba_que_son_dos_cosas():
    """Si edictos queda de pregunta quince, nadie se entera de que existe.

    CAMBIÓ DE FORMA DOS VECES Y NUNCA DE MOTIVO. Era "entre las tres primeras"; con la lista agrupada pasó a "en el
    primer grupo"; y con los seis grupos las de edictos tienen **un grupo propio**, que el índice de la página
    nombra. Lo que no se toca es lo de siempre: que el producto son dos cosas lo dice la PRIMERA respuesta, la que
    se lee sí o sí."""
    titulos = [t for t, _ in textos.FAQ_CON_EDICTOS_AGRUPADA]
    primera = textos.FAQ_CON_EDICTOS_AGRUPADA[0][1][0]
    assert "edicto" in _plano(primera[1]), "¿Qué es expe? no dice que son dos cosas"
    assert "Edictos" in titulos, f"no hay grupo de edictos: {titulos}"
    # Y apagado no hay grupo de edictos ni preguntas sueltas suyas.
    assert "Edictos" not in [t for t, _ in textos.FAQ_SIN_EDICTOS_AGRUPADA]


def test_cada_version_sin_edictos_apunta_a_una_pregunta_que_existe():
    """La versión sin edictos es explícita (`_SIN_EDICTOS`) y no se deriva
    de la publicada. Una clave mal escrita no falla: esa pregunta sale con su
    respuesta publicada, que nombra los edictos con el seguimiento apagado."""
    publicadas = {p for _, p, _ in textos._FAQ}
    assert not set(textos._SIN_EDICTOS) - publicadas, \
        set(textos._SIN_EDICTOS) - publicadas
    con = dict(textos._CON_EDICTOS_PLANA)
    for pregunta, (sin_p, respuesta_sin) in textos._SIN_EDICTOS.items():
        assert (sin_p, respuesta_sin) != (pregunta, con[pregunta]), \
            f"{pregunta!r}: la versión sin edictos no cambia nada: sobra"


def test_la_version_sin_edictos_no_nombra_edictos():
    """R8: con el seguimiento apagado la página no ofrece lo que no hace. Es lo
    que el canario de la reescritura cuidaba, dicho directo."""
    for pregunta, respuesta in textos.FAQ_SIN_EDICTOS:
        assert "edicto" not in (pregunta + respuesta).lower(), pregunta


def test_las_respuestas_comunes_se_escriben_UNA_VEZ():
    """La versión sin edictos son las preguntas publicadas MENOS el grupo de edictos, con las reescrituras declaradas
    en `_SIN_EDICTOS` y ninguna otra: todo lo demás es el mismo objeto, así que una corrección en una llega a las
    dos."""
    con = {p: r for g, p, r in textos._FAQ
           if g != textos.GRUPO_EDICTOS and p != textos.PREGUNTA_EXPEDIENTE_POR_NOMBRE}
    declaradas = {sin_p for sin_p, _ in textos._SIN_EDICTOS.values()}
    por_con = {textos._SIN_EDICTOS[p][0] if p in textos._SIN_EDICTOS else p: r
               for p, r in con.items()}
    sin = dict(textos.FAQ_SIN_EDICTOS)
    assert set(sin) == set(por_con)
    for pregunta, respuesta in sin.items():
        if pregunta not in declaradas:
            assert respuesta == por_con[pregunta], pregunta


# LOS BOTONES QUE HABLA LA PERSONA, no el sistema: "No estoy seguro" es su
# respuesta a nuestra pregunta, así que va en primera persona del singular y
# tiene que seguir yendo.
BOTONES_DE_LA_PERSONA = {"BOTON_NO_SEGURO", "ALTA_BOTON_NO_SEGURO"}

# Las preguntas de la FAQ son la voz de la persona: se eximen por su valor, tomado de la fuente.
PREGUNTAS_DE_LA_PERSONA = {
    pregunta
    for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS)
    for pregunta, _ in faq
} | set(textos.TITULOS_ANTERIORES) | set(textos.ANCLAS_ANTERIORES.values())

# Las formas que aparecieron en `textos.py`, no un intento de
# conjugar el castellano con una expresión regular. Una lista corta y medida no
# hace ruido; un patrón general marcaría "aviso" el sustantivo y "se" sin tilde,
# y un test que grita por nada se deja de escuchar (sección 14.3).
PRIMERA_PERSONA_SINGULAR = (
    "encontré", "avisaré", "te aviso ", "te muestro", "no entendí", "no pude",
    "no sé ", "yo guardo", "guardo tuyo", "voy a borrar", "estoy siguiendo",
    "volví a", "arranco", "soy expe", "no tengo ", "no vi ", "no registré",
    "puedo hacer", "puedo leer", "puedo seguir", "borré", "pasame", "empiezo",
)


def test_el_producto_habla_de_nosotros_y_no_de_yo():
    """La voz es «nosotros» en todos lados; la primera persona sugiere que alguien atiende."""
    import re
    encontrados = []
    for nombre, valor in textos_de_usuario():
        if nombre in BOTONES_DE_LA_PERSONA:
            continue
        if valor in PREGUNTAS_DE_LA_PERSONA:
            continue
        plano = " ".join(valor.split()).lower()
        for forma in PRIMERA_PERSONA_SINGULAR:
            # CON LÍMITE DE PALABRA, o "Este aviso es automático" cuenta como
            # "te aviso e": la subcadena marca lo que no es (sección 14.3, un
            # patrón que grita por nada se deja de escuchar).
            if re.search(rf"\b{re.escape(forma.strip())}\b", plano):
                encontrados.append((nombre, forma))
    assert encontrados == [], f"textos que hablan en singular: {encontrados}"


def test_ningun_texto_dice_vimos_ni_vemos():
    """"Vimos" y "vemos" son conversación, y además sugieren que quizás hay
    algo que no vemos. Se dice lo que está registrado, o cuándo
    consultamos."""
    import re
    patron = re.compile(r"\b(vimos|vemos)\b", re.IGNORECASE)

    def textos_de(valor):
        if isinstance(valor, str):
            yield valor
        elif isinstance(valor, dict):
            for k, v in valor.items():
                yield from textos_de(k)
                yield from textos_de(v)
        elif isinstance(valor, (list, tuple)):
            for v in valor:
                yield from textos_de(v)

    for nombre, valor in textos_de_usuario():
        if nombre.isupper():
            for t in textos_de(valor):
                assert not patron.search(_sin_frases_de_los_terminos(t)), f"{nombre}: {t[:80]!r}"


def test_con_el_seguimiento_construido_el_guardia_no_ve_faltantes():
    """El seguimiento existe. Este test decía lo contrario, "si hoy no encontrara nada que falte, el guardia no está
    mirando", y pasaba en verde por un error del guardia: le preguntaba al parser por `/edictos`, con la barra que
    el adaptador saca antes de llegar al núcleo (sección 14.3, el test que sostiene el error que existía para
    prevenir)."""
    from bot import sesion
    assert sesion.faltantes_de_edictos() == []


def test_el_guardia_pregunta_por_la_forma_que_llega_al_nucleo():
    from bot import comandos
    from telegram.adaptador import normalizar_comando
    assert comandos.parsear(normalizar_comando("/edictos")).nombre == comandos.EDICTOS


def test_prender_edictos_sin_la_funcionalidad_no_deja_arrancar():
    """EL INTERRUPTOR EXIGE LA FUNCIONALIDAD, NO AL REVÉS.

    Se prende en un proceso aparte, igual que lo prendería alguien editando
    `politicas.py`, y se importa lo que importan la web y el bot.
    """
    import subprocess
    import sys
    # Con el seguimiento construido, lo que falta se simula: la ventana sin
    # fijar. Sin esto el test pasaba por el error del guardia, no por su regla.
    codigo = ("import politicas; politicas.EDICTOS_ACTIVO = True; "
              "politicas.VENTANA_EDICTOS_FIJADA = False; "
              "from bot import sesion")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True,
                       text=True, cwd=Path(textos.__file__).parent)
    assert r.returncode != 0, "arrancó con edictos prendido y sin seguimiento"
    assert "EDICTOS_ACTIVO" in r.stderr, r.stderr[-400:]


def test_edictos_entra_a_la_ayuda_y_al_menu_solo_con_el_seguimiento_prendido():
    """/edictos entra a la ayuda y al menú solo con el seguimiento prendido; se mira `/buscar` y `/buscar_edictos`."""
    import subprocess
    import sys
    for comando in ("/edictos",):
        assert comando not in textos.BOT_COMANDOS, "apagado no se ofrece"

    codigo = ("import textos; from telegram import adaptador; "
              "print('/edictos' in textos.BOT_COMANDOS); "
              "print('edictos' in {c['command'] for c in adaptador.comandos_del_menu()})")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True,
                       text=True, cwd=Path(textos.__file__).parent,
                       env={**os.environ, "EDICTOS_ACTIVO_PRUEBA": "1",
                            "DATABASE_URL": "postgresql:///expe_prueba"})
    assert r.returncode == 0, r.stderr[-400:]
    assert r.stdout.split() == ["True", "True"], r.stdout


def test_los_nombres_viejos_de_los_comandos_no_vuelven():
    """Los comandos viejos (`/nombre`, `/seguir_edictos`, `/avisarme_edictos`) no vuelven: ni nombrados ni reconocidos.
    `/borrar_nombre` sigue.
    """
    import re
    viejos = (r"/nombre\b", r"/seguir_edictos\b", r"/avisarme_edictos\b")
    for nombre, texto in textos_de_usuario():
        plano = leido(texto)
        for patron in viejos:
            assert not re.search(patron, plano), f"{nombre} nombra {patron}"
    assert "/nombre" not in textos.BOT_COMANDOS and "/seguir_edictos" not in textos.BOT_COMANDOS
    assert "/avisarme_edictos" not in textos.BOT_COMANDOS

    # El parser no los reconoce como lo que nombraban (sin barra, como llegan al núcleo).
    import bot.comandos as comandos
    for escrito, prohibido in (("nombre divorcio", comandos.ALIAS),
                               ("nombre", comandos.ALIAS),
                               ("seguir_edictos", comandos.VIGILAR),
                               ("seguir edictos", comandos.VIGILAR),
                               # El nombre de entre medio, sin
                               # alias, en la forma de una y de dos palabras.
                               ("avisarme_edictos", comandos.VIGILAR),
                               ("avisarme edictos", comandos.VIGILAR),
                               ("avisarme_edictos cambiar", comandos.VIGILAR)):
        cmd = comandos.parsear(escrito)
        assert cmd.nombre != prohibido, \
            f"{escrito!r} sigue siendo el comando {prohibido}"


def test_todo_lo_que_muestra_la_faq_pasa_por_el_guardia():
    """El guardia vive en `bot/sesion.py`. Un módulo que muestre la FAQ sin
    importarlo se lo saltea, y nada falla."""
    raiz = Path(textos.__file__).parent
    for f in raiz.rglob("*.py"):
        rel = f.relative_to(raiz).as_posix()
        if rel.startswith((".venv/", "tests/")) or rel in ("textos.py", "bot/sesion.py"):
            continue
        fuente = f.read_text()
        if "textos.FAQ" in fuente:
            assert "from bot import sesion" in fuente or "import bot.sesion" in fuente, rel


def test_correo_y_enlace_nunca_mail_email_ni_link():
    """EL VOCABULARIO DEL ESTADO URUGUAYO PARA ESTE MISMO CASO (sección 15).

    AGESIC, en las preguntas frecuentes de Usuario gub.uy: "El sistema te
    enviará un enlace a tu correo electrónico". Convivían las tres formas. Los
    marcadores como `{link}` son código y no texto, igual que la clave de
    canal "email".
    """
    import re
    malas = re.compile(r"\b(e-?mails?|mails?|links?)\b", re.I)

    def cadenas(valor):
        if isinstance(valor, str):
            yield valor
        elif isinstance(valor, dict):
            for v in valor.values():
                yield from cadenas(v)
        elif isinstance(valor, (tuple, list)):
            for v in valor:
                yield from cadenas(v)

    for nombre, valor in textos_de_usuario():
        if not nombre.isupper():
            continue
        for s in cadenas(valor):
            if s == "email":
                continue
            sin_marcadores = re.sub(r"\{[^{}]*\}", "", s)
            assert not malas.search(sin_marcadores), f"{nombre}: {malas.search(sin_marcadores).group(0)!r}"


@solo_en_el_taller
def test_la_marca_de_revision_lleva_al_documento_del_abogado():
    """Una marca que no lleva a ningún lado es una decoración (sección 14).

    Cada texto en `PENDIENTE_REVISION` tiene que estar nombrado en alguno de
    los documentos de consulta (`consulta-*.md`), que es donde la revisión
    verdad ocurre. Se leen todos juntos porque la consulta se partió por
    destinatario y las preguntas de un mismo texto pueden quedar en dos.
    """
    raiz = Path(textos.__file__).parent
    documentos = sorted(raiz.glob("consulta-*.md"))
    assert documentos, "no hay ningún documento de consulta: la marca no lleva a ningún lado"
    doc = "\n".join(d.read_text() for d in documentos)
    assert textos.PENDIENTE_REVISION, "no hay nada marcado: ¿se revisó todo?"
    for nombre in textos.PENDIENTE_REVISION:
        assert hasattr(textos, nombre), nombre
        assert f"textos.{nombre}" in doc, f"{nombre} no está en el documento"


# --- Afirmar una ausencia (sección 14.5) ------------------------------------

# LAS FRASES DE ESTA CLASE YA IDENTIFICADAS. Tranquilizan o jerarquizan: dicen
# que algo no importa, que no hay nada que hacer, o que tal cosa es lo único
# relevante. El sistema no puede sostener ninguna, porque el listado dice por
# dónde pasó el expediente y no qué pasó. Se agregan acá a medida que aparecen.
AUSENCIAS_YA_VISTAS = (
    "nada que requiera algo de tu parte",
    "lo único que cambió para vos",
)


def test_ningun_texto_afirma_una_ausencia_ya_vista():
    import test_claridad
    from scripts.movimientos import MOVIMIENTOS
    textos_usuario = list(test_claridad.cadenas())
    for clave, ficha in MOVIMIENTOS.items():
        for campo in ("titulo", "titulo_ahora", "detalle"):
            if ficha.get(campo):
                textos_usuario.append((f"MOVIMIENTOS[{clave!r}][{campo}]", ficha[campo]))
    for nombre, texto in textos_usuario:
        plano = " ".join(texto.split()).lower()
        for frase in AUSENCIAS_YA_VISTAS:
            assert frase not in plano, f"{nombre}: {frase!r}"


# --- La tanda -------------------------------------------------

def test_sin_registrar_no_vuelve():
    """«Último movimiento: sin registrar» se leía como una falla nuestra."""
    for archivo in ("bot/sesion.py", "web/alta.py"):
        assert 'else "sin registrar"' not in (Path(__file__).resolve().parent.parent / archivo).read_text()
    assert all("sin registrar" not in v for v in (v for _, v in textos_de_usuario()))


def test_el_enlace_invalido_de_la_pagina_sirve_para_sus_causas():
    """Llega por un enlace incompleto y por el de alguien que dio de baja ese
    expediente. El del alta no dice «ya no seguís»: ahí el pedido pudo haberse
    confirmado.

    **LA REDACCIÓN CAMBIÓ**, y lo que se verifica es la PROPIEDAD y no las palabras viejas: que las dos causas sigan
    cubiertas (qué hacer, y que los enlaces de una baja dejan de andar) **sin anunciar la lista**. Un texto que las
    enumere vuelve a ser el que se sacó."""
    assert "de nuevo" in textos.LINK_INVALIDO, "tiene que decir qué hacer"
    # La causa ya no es «la baja», que era falsa (dar de baja deja el token vivo: `dar_de_baja`
    # solo pone `activa = false`); un token se va solo con `borrar_todo`.
    assert "borraste tus datos" in textos.LINK_INVALIDO, "y por qué pudo dejar de andar"
    assert "•" not in textos.LINK_INVALIDO, "sin lista de causas"
    assert "motivos" not in textos.LINK_INVALIDO, "sin anunciar los motivos"
    assert "ya no está en tu lista" not in textos.ALTA_LINK_INVALIDO


def test_el_seguimiento_de_edictos_no_se_prende_con_la_ventana_sin_fijar(monkeypatch):
    """La pregunta "¿Guardan mi nombre?" dice cuántos días de publicaciones
    guardamos. Con la ventana sin fijar ese número no está decidido, así que el
    interruptor no puede prenderse aunque todo lo demás esté (R8, decisión 2)."""
    import politicas
    from bot import sesion
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", False)
    assert any("ventana" in f for f in sesion.faltantes_de_edictos())
    monkeypatch.setattr(politicas, "VENTANA_EDICTOS_FIJADA", True)
    assert not any("ventana" in f for f in sesion.faltantes_de_edictos())


def test_ninguna_pregunta_de_edictos_dice_que_no_guardamos_las_publicaciones():
    """Con el archivo, decir que los nombres de otras personas no quedan escritos
    en ningún lado es falso (R8, decisión 2)."""
    import textos
    for pregunta, respuesta in textos.FAQ_CON_EDICTOS:
        assert "no queda\nescrito" not in respuesta and "no queda escrito" not in " ".join(respuesta.split()), pregunta


def test_ninguna_pregunta_queda_fuera_de_un_grupo():
    """Toda pregunta frecuente está en un grupo, o desaparece de la página."""
    for nombre, agrupada, plana in (
            ("apagado", textos.FAQ_SIN_EDICTOS_AGRUPADA, textos.FAQ_SIN_EDICTOS),
            ("con edictos", textos.FAQ_CON_EDICTOS_AGRUPADA, textos._CON_EDICTOS_PLANA)):
        en_grupos = [p for _, pares in agrupada for p, _ in pares]
        # LAS TAPADAS NO CUENTAN COMO SUELTAS: están en el catálogo y no
        # se publican mientras el bot no sea público. La lista es
        # declarada y chica, así que sacarlas de acá no afloja la regla: lo que
        # esta prueba cuida es la pregunta que desaparece **sin que nadie lo
        # haya decidido**.
        sueltas = [p for p, _ in plana
                   if p not in en_grupos and p not in textos.tapadas_y_retitulos()]
        assert not sueltas, f"{nombre}: quedaron fuera de todo grupo {sueltas}"
        assert len(en_grupos) == len(set(en_grupos)), f"{nombre}: alguna repetida"


def test_ningun_grupo_queda_con_una_sola_pregunta():
    """Con el interruptor apagado los tres grupos siguen existiendo, y ninguno
    se queda en una: un título para una sola pregunta es un encabezado de más,
    que es justo lo que la agrupación vino a sacar."""
    for nombre, agrupada in (("apagado", textos.FAQ_SIN_EDICTOS_AGRUPADA),
                             ("con edictos", textos.FAQ_CON_EDICTOS_AGRUPADA)):
        flacos = [(t, len(ps)) for t, ps in agrupada if len(ps) < 2]
        assert not flacos, f"{nombre}: {flacos}"


def test_ningun_texto_promete_explicar_la_resolucion():
    """Ningún texto promete explicar la resolución en llano (lista de las formas vistas)."""
    prohibidas = ("resolución en un lenguaje llano", "resolución en lenguaje llano",
                  "te explico qué dice la resolución",
                  "te explicamos qué dice la resolución")
    malos = [(n, f) for n, v in textos_de_usuario()
             if isinstance(v, str) and n.isupper()
             for f in prohibidas if f in " ".join(v.split())]
    assert not malos, f"prometen explicar la resolución: {malos}"


# UNA EXCEPCIÓN DECLARADA: «apagar el servicio» es CERRAR el
# proyecto, no el interruptor de una función, que es lo que esta regla y la de
# «activar» cuidan. Es la frase de «¿Qué pasa si algún día expe deja de
# funcionar?», aprobada por delegación; se saca de la lectura solo ella.
APAGAR_EL_SERVICIO = "tenemos que apagar el servicio"
# Y LAS FRASES DEL TEXTO LITERAL DE /terminos, que se aprobó tal cual.
# Cada una se saca de la lectura solo ella, con lo que dice en su contexto:
# - «si expe se apaga» es cerrar el proyecto, lo mismo que `APAGAR_EL_SERVICIO`;
# - «solo vemos lo que el listado público muestra» dice que hay algo que no vemos, que es lo que la regla
#   de «vemos» quiere que no se sugiera sin decirlo; y «si vemos un uso así» es detectar un abuso, no leer un expediente;
# - «es para tu nombre o para el de alguien que te pidió» admite buscar a otra persona, que es lo que B215 cuida.
FRASES_DE_LOS_TERMINOS = ("si expe se apaga", "solo vemos lo que el listado público muestra", "si vemos un uso así",
                          "la búsqueda de edictos es para tu nombre", "es para tu nombre o el de quien te lo pidió")


def _sin_frases_de_los_terminos(texto):
    for frase in FRASES_DE_LOS_TERMINOS:
        texto = re.sub(re.escape(frase), "", texto, flags=re.I)
    return texto


def test_ningun_texto_dice_apagar():
    """"DESACTIVAR" Y NO "APAGAR": es el par
    de "activar", que es como se prende el seguimiento de edictos. Con las dos
    palabras conviviendo, el botón decía una y la confirmación otra. Los nombres
    internos (la ruta, las constantes, el comando) no los ve nadie y siguen."""
    import re
    malos = [n for n, v in textos_de_usuario()
             if re.search(r"\bapag", _sin_frases_de_los_terminos(v.replace(APAGAR_EL_SERVICIO, "")), re.I)]
    assert malos == [], f"dicen apagar: {malos}"


def test_el_nombre_es_expe_en_minuscula_y_no_vuelve_el_dominio():
    """El nombre es «expe» en minúscula y sin «.uy» (Telegram lo enlaza a un dominio ajeno). No alcanza al usuario del bot, el
    dominio ni «Expe+».
    """
    import re as _re
    raiz = Path(__file__).resolve().parent.parent
    archivos = [raiz / "textos.py", raiz / "resumen" / "calendario_vencido.py"]
    archivos += sorted((raiz / "web" / "plantillas").glob("*.html"))
    mayuscula = _re.compile(r"\bExpe\b(?!\+)")
    for archivo in archivos:
        texto = archivo.read_text()
        # SIN LAS ETIQUETAS: la marca decía `Expe<b>.UY</b>`, o sea el nombre
        # viejo partido en dos por el marcado. Buscarlo en el archivo crudo no
        # lo encontraba, y del lado de la persona se lee igual que junto: el
        # mismo truco con el que un enlace se esconde de un filtro.
        if archivo.suffix == ".html":
            texto = _re.sub(r"<[^>]*>", "", texto)
            assert not mayuscula.search(texto), (
                f"{archivo.name}: el nombre va en minúscula (sección 0)")
        assert "Expe.UY" not in texto, (
            f"{archivo.name}: el producto se llama «expe» (sección 0)")

    for nombre, texto in _cadenas_de_textos():
        assert not mayuscula.search(texto), (
            f"{nombre}: el nombre va en minúscula, «expe» (sección 0)")


def _cadenas_de_textos():
    """Cada cadena de `textos`, incluidas las de las tuplas y los diccionarios.

    La FAQ es una tupla de pares: sin recorrerla, sus respuestas quedarían fuera
    con la suite en verde, que es la cobertura que se lee como "todos los
    textos" y es "los textos que son str" (14.3).
    """
    for nombre in dir(textos):
        if nombre.startswith("_"):
            continue
        valor = getattr(textos, nombre)
        if isinstance(valor, str):
            yield nombre, valor
        elif isinstance(valor, dict):
            for clave, s in valor.items():
                if isinstance(s, str):
                    yield f"{nombre}[{clave!r}]", s
        elif isinstance(valor, (tuple, list)):
            for i, item in enumerate(valor):
                partes = item if isinstance(item, (tuple, list)) else (item,)
                for j, s in enumerate(partes):
                    if isinstance(s, str):
                        yield f"{nombre}[{i}][{j}]", s
                    elif isinstance(s, (tuple, list)):
                        for k, s2 in enumerate(s):
                            if isinstance(s2, (tuple, list)):
                                for m, s3 in enumerate(s2):
                                    if isinstance(s3, str):
                                        yield f"{nombre}[{i}][{j}][{k}][{m}]", s3
                            elif isinstance(s2, str):
                                yield f"{nombre}[{i}][{j}][{k}]", s2


FRASE_DEL_EDICTO = ("la publicación de un edicto puede valer como notificación "
                    "oficial, aunque no te hayas enterado")


def test_ningun_texto_afirma_que_la_busqueda_no_se_recupera_NUNCA():
    """Ningún texto dice que la búsqueda no se recupera nunca: BORRAR TODO la devuelve."""
    absolutos = re.compile(
        r"no (vas a|podés|podemos|se puede)[^.]{0,40}"
        r"(pedir otra|volver a (mirar|buscar|pedir))"
        r"|ni con este nombre ni con otro|nunca más", re.I)
    for nombre, valor in textos_de_usuario():
        hallado = absolutos.search(leido(valor))
        assert hallado is None, f"{nombre}: «{hallado.group(0)}»"


def test_ningun_texto_dice_que_la_busqueda_es_para_el_nombre_propio():
    """Se puede buscar el nombre de otra persona, así que
    «es para tu nombre: si ponés el de otra persona, el tuyo no lo buscamos»
    se sacó entera de los tres textos que la usaban. Y se sacó SIN
    dejar hueco: ninguno de los tres queda con un renglón en blanco de más.
    La búsqueda sigue siendo una por CUENTA, y eso se dice donde ya se gastó."""
    for nombre, valor in textos_de_usuario():
        plano = _sin_frases_de_los_terminos(leido(valor).lower())
        for frase in ("es para tu nombre", "el tuyo no lo buscamos",
                      "tu propio nombre", "una sola por persona"):
            assert frase not in plano, f"{nombre}: «{frase}»"
    # EDICTOS_CAMBIO_CONFIRMAR_PENDIENTE se fue con B227 (con la búsqueda
    # pendiente ya no se puede cambiar el nombre).
    for nombre in ("EDICTOS_BUSQUEDA_HACIA_ATRAS", "BUSCAR_EDICTOS_CONFIRMAR",
                   "EDICTOS_CAMBIO_CONFIRMAR_SIN_BUSQUEDA"):
        valor = getattr(textos, nombre)
        armado = valor.format(nombre="Ana Pérez", advertencia="") if "{" in valor else valor
        assert "\n\n\n" not in armado, f"{nombre}: queda un renglón en blanco de más"
        assert not armado.endswith("\n"), f"{nombre}: termina en blanco"
    # «una sola por cuenta» dejó de ser cierto, y el texto que lo decía se fue con los intentos. Lo que ocupa su lugar
    # dice cuándo vuelve, no qué se perdió, así que la dirección que se verifica es la contraria.
    assert "una sola" not in leido(textos.BUSCAR_EDICTOS_SIN_CUPO).lower()
    assert "{fecha}" in textos.BUSCAR_EDICTOS_SIN_CUPO


# UNA FRASE DE LA FAQ REVISADA VA EN
# PERIFRÁSTICO: el título «¿Me van a avisar de cada movimiento…?», que es la
# persona preguntando con sus palabras. Se saca de la lectura ella y nada más:
# las otras tres que traía el CSV («vas a tener», «vamos a encontrar», «te
# vamos a avisar») se escribieron en sintético, y la regla de B168 sigue para
# todo el resto (14.3).
VOZ_DE_LA_FAQ_B397 = "¿Me van a avisar de cada movimiento"


# El recorrido web y correo va en «te vamos a avisar». Es posterior a B168 y
# vale solo para estas constantes.
RIOPLATENSE_B1122 = {"ALTA_CONFIRMAR_DESTINO", "VERIFICADA_AVISO", "CUERPO_BIENVENIDA", "CUERPOS['bienvenida']", "EDICTOS_WEB_LISTO", "EDICTOS_WEB_LISTO_RP",
                    "AUDIENCIA_RECORDATORIOS_LISTOS"}


@pytest.mark.usefixtures("textos_apagados")
def test_las_que_nombran_el_bot_estan_tapadas_mientras_no_sea_publico():
    """Toda pregunta que nombre el bot o Telegram está en la lista de tapadas mientras no sea público."""
    import politicas
    for pregunta, respuesta in textos._CON_EDICTOS_PLANA:
        plano = leido(pregunta + " " + respuesta).lower()
        if "telegram" in plano or re.search(r"\bbot\b", plano):
            assert pregunta in textos._TAPADAS_SIN_BOT, \
                f"{pregunta!r} nombra el canal y no está tapada"
    assert politicas.ALTA_WEB_ACTIVA is False


def test_el_juez_decreto_no_vuelve_a_un_texto_de_usuario():
    """CERRADO. El web service dice que hubo un movimiento de tipo `Decreto`, no quién lo firmó: «el juez decretó»
    atribuye al juez algo que el sistema no dice. Va «resolución». Mira los textos y los títulos y detalles del
    diccionario."""
    from scripts import movimientos
    pares = list(textos_de_usuario()) + [
        (f"MOVIMIENTOS[{k}].{c}", v[c]) for k, v in movimientos.MOVIMIENTOS.items()
        for c in ("titulo", "detalle", "titulo_ahora") if isinstance(v.get(c), str)]
    malos = [n for n, valor in pares if "el juez decret" in leido(valor).lower()]
    assert not malos, malos


# LOS EMOJIS.
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")


def test_el_unico_emoji_es_el_declarado_y_va_al_principio():
    """Una marca de estructura, no un tono. Sin esta regla, el primer emoji
    abre la puerta a un ✅ en una confirmación o un ⚠️ en un aviso: el mismo
    mensaje del fin de búsqueda sale cuando NO se encontró nada, y un ícono de
    alarma le pone urgencia a eso y llama la atención de quien mire la pantalla
    bloqueada (R1)."""
    sueltos, adentro = [], []
    for nombre, valor in textos_de_usuario():
        for m in _EMOJI.finditer(valor):
            if m.group(0) in textos.SIMBOLOS_DE_MENU:
                continue  # El dibujo del menú del teléfono, no un tono
            if m.group(0) not in textos.EMOJIS_PERMITIDOS:
                sueltos.append((nombre, m.group(0)))
            elif m.start() != 0:
                adentro.append((nombre, m.group(0)))
    assert not sueltos, f"emojis sin declarar en EMOJIS_PERMITIDOS: {sueltos}"
    assert not adentro, f"un emoji solo puede abrir el mensaje: {adentro}"


def test_cada_simbolo_de_menu_se_usa_y_dice_para_qué_es():
    usados = {m.group(0) for _, valor in textos_de_usuario()
              for m in _EMOJI.finditer(valor)}
    for simbolo, motivo in textos.SIMBOLOS_DE_MENU.items():
        assert simbolo in usados and len(motivo) > 20, simbolo


def test_cada_emoji_permitido_se_usa_y_dice_para_qué_es():
    """Una lista de permitidos que crece sola deja de ser una lista: cada uno
    tiene que estar en algún texto y tener su motivo escrito."""
    usados = {m.group(0) for _, valor in textos_de_usuario()
              for m in _EMOJI.finditer(valor)}
    for emoji, motivo in textos.EMOJIS_PERMITIDOS.items():
        assert emoji in usados, f"{emoji} no se usa en ningún texto"
        assert len(motivo) > 20, f"{emoji} sin motivo escrito"


# --- El vocabulario ---------------------------------

def _pares_de_usuario():
    """Todo lo que lee la persona, sin `ANCLAS_ANTERIORES` ni `_EDICTOS_RETITULAN`, que son datos del pasado."""
    historicos = {"ANCLAS_ANTERIORES", "TITULOS_ANTERIORES"}
    return [(n, v) for n, v in textos_de_usuario()
            if n.split("[")[0] not in historicos] + [
        (f"FAQ[{p}]", r) for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS)
        for p, r in faq]


def test_ningun_texto_dice_suscribirse():
    """Es jerga nuestra. La persona SIGUE un expediente."""
    import re
    for nombre, valor in _pares_de_usuario():
        assert not re.search(r"\bsuscrib\w*", valor, re.I), f"{nombre}: {valor[:60]}"


def test_ningun_texto_de_usuario_activa_ni_desactiva():
    """*activar* y *desactivar* son ajustes de operación, no producto.

    LO QUE SE PROHÍBE ES EL VERBO, NO EL ADJETIVO: «los expedientes activos» y
    «la suscripción activa» describen un estado y no un interruptor. Marcar el
    adjetivo daba 35 hallazgos de los que 11 eran ruido, y una verificación que
    grita por nada se deja de escuchar (14.3)."""
    import re
    verbo = re.compile(r"\b(desactiv\w*|activar\w*|activá\w*|activás|activamos|"
                       r"activalos?|activado\w*|activada\w*|apagar\w*|apagá\w*|"
                       r"apagalo|prender\w*|prendé\w*|prendido\w*)", re.I)
    for nombre, valor in _pares_de_usuario():
        m = verbo.search(valor.replace(APAGAR_EL_SERVICIO, ""))
        assert not m, f"{nombre}: «{m.group(0)}»"


def test_ningun_boton_usa_avisar_como_verbo():
    """*avisos* es sustantivo, lo que mandamos. Un botón nombra una acción de la persona, y «avisarme» convierte el
    aviso en algo que se enciende. El sustantivo sí va: «Menos avisos» es correcto.

    UNA SOLA EXCEPCIÓN: el segundo botón de `/edictos`, «Avisarme si aparece». Se pidió, después de B313, y la
    reemplaza para ese botón. Se exime el NOMBRE y el VALOR exacto: si el texto del botón cambia, vuelve a
    revisarse, y ningún otro botón entra (14.3: ampliar una lista de permitidos desactiva el test sin que se note)."""
    import re
    verbo = re.compile(r"\b(avisar\w*|avisá\w*|avisame|avisanos|avisándo\w*)", re.I)
    permitidos = {"BOTON_EDICTOS_CUAL_SEGUIR": "Avisarme si aparece"}
    eximidos = []
    for nombre, valor in _pares_de_usuario():
        if not nombre.startswith("BOTON"):
            continue
        if permitidos.get(nombre) == valor:
            eximidos.append(nombre)
            continue
        m = verbo.search(valor)
        assert not m, f"{nombre}: «{m.group(0)}»"
    assert eximidos == ["BOTON_EDICTOS_CUAL_SEGUIR"]


def test_seguir_no_lleva_un_nombre_como_objeto():
    """*Seguir* es para un expediente y un nombre se *busca*. Única excepción: «Seguimiento de edictos» en la bajada de la portada."""
    import re
    nombre_objeto = re.compile(
        r"(seguimiento de edictos|seguimiento por nombre|"
        r"segu\w+ (tu|el|ese|este) nombre|"
        r"(activ|desactiv|apag|prend)\w* el seguimiento|"
        r"el seguimiento (?!del expediente)(de|por|est|sigue|qued)\w*)", re.I)
    permitidas = {"PORTADA_BAJADA": "Seguimiento de edictos"}
    for nombre, valor in _pares_de_usuario():
        revisado = valor.replace(permitidas[nombre], "", 1) \
            if nombre in permitidas else valor
        m = nombre_objeto.search(revisado)
        assert not m, f"{nombre}: «{m.group(0)}»"


def test_la_unica_excepcion_a_seguimiento_de_edictos_es_la_bajada_de_la_portada():
    """La excepción de `test_seguir_no_lleva_un_nombre_como_objeto` no se
    ensancha: «seguimiento de edictos» aparece en UN solo
    texto de usuario, la bajada de la portada, y ahí no está suelta por
    descuido sino por pedido del responsable. Si aparece en otro, el rojo es de
    ese texto y no de este test. """
    import re
    frase = re.compile(r"seguimiento de edictos", re.I)
    con_la_frase = sorted(n for n, v in _pares_de_usuario() if frase.search(v))
    assert con_la_frase == ["PORTADA_BAJADA"], con_la_frase


def test_el_enlace_al_poder_judicial_dice_el_sitio_y_no_lleva_aclaracion():
    """Texto del responsable: «Ver en el sitio del Poder Judicial». Es el MISMO texto en las páginas que incluyen el
    botón y en el bot (un destino, un rótulo: 14.4), y la línea «Abre el sitio del Poder Judicial» que iba debajo se
    fue, porque repetía lo que el enlace ya dice.

    El valor esperado se escribe ACÁ y no se lee del código que se verifica
    (14.3): una constante comparada contra sí misma no puede fallar."""
    assert textos.PJ_VERIFICAR == "Ver en el sitio del Poder Judicial"
    assert not hasattr(textos, "PJ_ABRE_OTRO_SITIO")


def test_ningun_texto_de_edictos_dice_dias_ni_seis():
    """EL PERÍODO SE DICE EN MESES Y SALE DE LA CONSTANTE. La búsqueda hacia atrás pasó a doce meses (R8) y «182 días»
    desapareció. Este test falla si

    - un texto que nombra el período de la búsqueda lo dice en días;
    - aparece «180» o «182» en cualquier texto de usuario;
    - queda un «seis meses» o «6 meses» escrito a mano (el número sale de
      `politicas`, así que un «seis» a mano es el que se queda viejo, 14.4)."""
    import re
    import politicas
    pares = [(n, t) for n, t in textos_de_usuario() if not n.startswith("_")] + [
        (f"FAQ {p}", r) for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS)
        for p, r in faq]
    ventana = textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS)
    con_ventana = 0
    for nombre, texto in pares:
        plano = leido(texto)
        assert not re.search(r"\b(180|182)\b", plano), nombre
        assert not re.search(r"\b(seis|6) meses\b", plano), nombre
        if ventana in plano:
            con_ventana += 1
            assert not re.search(r"\bdías\b", plano), nombre
    assert con_ventana >= 5, "el test dejó de ver los textos que nombran el período"
    assert not hasattr(textos, "dias_de_la_ventana"), "no hay forma de decirlo en días"
