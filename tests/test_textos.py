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
    # B752: la fecha del lote y el párrafo de las audiencias, que el sender pasa siempre (vacío si no hay ninguna).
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
    # Sin alias a propósito: se borra todo, no un expediente (B148).
    textos.BORRAR: dict(link="https://ej.uy/borrar/t"),
    # SIN ALIAS TAMBIÉN, y por otro motivo (B305): esto le llega a quien sigue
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
    """R1 EN LOS DOS CANALES (B294, 01/10/2026, decisión del responsable).

    **La primera línea de Telegram es la misma superficie que el asunto del
    correo**: es lo que se ve en la pantalla bloqueada sin abrir nada, y hasta
    hoy la regla estaba sostenida en un canal solo. El alias lo elige la
    persona y puede ser tan revelador como la carátula —«divorcio Juan»,
    «Cautelar»—, así que lo que vale para el asunto vale acá.

    Lo que el alias no puede es estar en la PRIMERA línea; en el cuerpo sí va,
    porque ahí la persona ya abrió el mensaje.

    **QUÉ SE VERIFICA, Y POR QUÉ NO ES LO MISMO QUE EN EL ASUNTO:** el asunto
    no lleva NINGÚN dígito, que es un proxy barato de «no lleva la IUE» y se
    puede sostener porque el asunto es una frase corta y fija. Acá se verifica
    lo que R1 protege de verdad —el alias y la IUE— porque la primera línea
    puede traer un dato que no identifica a nadie: «Hace 6 meses que no hay
    movimientos» no dice de qué expediente se trata. **No es aflojar el test
    del asunto**, que queda igual: es verificar la regla en la superficie que
    corresponde, en vez de copiar un proxy de otra (14.3).
    """
    import re
    _, cuerpo = textos.armar(motivo, None, canal="telegram", **DATOS[motivo])
    primera = cuerpo.split("\n")[0]
    assert "divorcio" not in primera.lower(), primera
    assert not re.search(r"\d+-\d+/\d{4}", primera), primera


def test_los_bloques_vacios_no_dejan_renglones_de_mas():
    """B294: un bloque opcional vacío —la ubicación, la lista de días— dejaba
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
            # EL DE LOS TEXTOS ES 1-12345/2025 desde el 18/10/2026 (R5, B397-b;
            # antes el 999-99999 del 19/09), y es el único: el de 2099 no
            # aparece en ningún texto. ESCRITO ACÁ Y NO LEÍDO DE `textos.EJEMPLO_IUE`:
            # comparar contra la constante haría pasar cualquier valor que
            # alguien le ponga (lo mostró la prueba de romperlo, 19/09/2026).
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
    """Un texto sin quien lo emita es la versión de escritorio del caso sin
    productor (sección 14): queda ahí, se lee bien, y afirma cómo se comporta
    un sistema que ya no se comporta así.

    Pasó con `BOT_ALIAS_SIN_REFERENCIA`, que decía "no sé a cuál ponerle
    nombre, respondé EXPEDIENTES para verlos" y quedó muerto cuando NOMBRE
    pasó a preguntar con botones.
    """
    import collections
    import pathlib
    import re

    # SE LEE EL PROYECTO, NO EL ENTORNO (16/09/2026). Antes era un `rglob`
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
    veces = collections.Counter(re.findall(r"\b[A-Z][A-Z0-9_]*\b", todo))

    # `textos.py` cuenta: `CUERPOS` y `ASUNTOS` los usan desde ahí. Por eso se
    # exige MÁS de una aparición: la definición más al menos un uso.
    huerfanos = [n for n in vars(textos)
                 if n.isupper() and isinstance(getattr(textos, n), str)
                 and veces[n] < 2]
    assert huerfanos == [], f"textos que nadie emite: {huerfanos}"


def test_ningun_texto_dice_responde():
    """El bot no responde mensajes: la persona escribe comandos. "Respondé"
    sugiere una conversación, y este bot no conversa (sección 8)."""
    for nombre, valor in textos_de_usuario():
        if True:
            assert "espondé" not in valor, f"textos.{nombre}"


def test_ningun_texto_nombra_la_caratula():
    """Ningún TEXTO nombra la carátula (la palabra «Carátula»).

    R1 tiene UNA excepción, decidida por el responsable el 29/10/2026 (B582): la pantalla «¿Es tu expediente?» muestra los primeros 15 caracteres, que es el
    fragmento y no la palabra; este test sigue afirmando que ningún texto de usuario dice «Carátula», y el alcance del fragmento lo fija
    `tests/test_b582_fragmento_alcance.py`. Antes hubo un fragmento TAPADO que se revirtió (con apellidos cortos no hay recorte posible).
    """
    for motivo, datos in DATOS.items():
        _, cuerpo = textos.armar(motivo, BAJA, **datos)
        assert "Carátula" not in cuerpo, motivo

    nombran = [n for n, v in textos_de_usuario()
               if n.isupper() and isinstance(v, str) and "Carátula" in v]
    assert nombran == [], nombran


# --- los textos de nivel nombran lo que el nivel avisa de verdad -----------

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
    """"Notificación" tiene un significado propio acá: la notificación
    judicial tiene efectos legales y plazos que corren desde ella, y el pie de
    cada aviso existe para decir que esto no es eso.

    Que el bot diga "te notificaré" tira para el lado contrario, y el daño de
    esa confusión es directo: alguien que no se presenta a algo porque creyó
    que quedó notificado. El sinónimo del proyecto es avisar.

    LO QUE SE PROHÍBE ES QUE EL SUJETO SEAMOS NOSOTROS, no la palabra (B203,
    20/09/2026). Este test miraba solo las constantes planas, o sea 373 de los
    881 textos, y al abrirlo a lo que la persona de verdad lee apareció la
    respuesta de «¿Qué es un edicto?»: «para **notificar** a alguien que el
    juzgado no pudo encontrar». **Eso es correcto y es el tema de la
    pregunta**: describe lo que hace el juzgado, que es justo lo que la persona
    necesita entender para saber que un edicto sí puede valer como
    notificación (sección 5).

    NO SE AFLOJA NI SE LE AGREGA A LA LISTA DE EXCEPCIONES —que ya tenía dos
    nombres y habría crecido a tres, y una lista por nombre envejece (14.5)—:
    se precisa la regla por su FORMA. Lo peligroso nunca fue el verbo, fue
    prometerlo nosotros, y eso se reconoce sin lista.
    """
    # El verbo con nosotros de sujeto, o con la persona de objeto. El
    # infinitivo suelto y las formas en tercera persona pasan: son las que
    # explican qué hace un edicto o un juzgado.
    #
    # CON LÍMITE DE PALABRA, y no es un detalle: sin él, «quedaste notificado»
    # —que es la frase que EXPLICA la diferencia, y tiene que poder decirse—
    # contiene «te notifica» adentro. Buscar la grafía en vez del hecho, por
    # tercera vez en el día y ahora adentro del patrón (14.4).
    nuestras = re.compile(
        r"\b(notificamos|notificaremos|notificaré|notificarte"
        r"|te\s+(vamos\s+a\s+)?notifica\w*"
        r"|(vamos|podemos)\s+a?\s*notificar)\b", re.I)
    for nombre, valor in textos_de_usuario():
        if nombre in ("PIE", "PIE_PAGINA"):
            continue          # son los que EXPLICAN la diferencia
        hallado = nuestras.search(leido(valor))
        assert hallado is None, f"{nombre}: dice «{hallado.group(0)}»"


def test_el_aviso_dice_como_bajar_el_volumen():
    """Arranca en MAS. Sin una salida a mano, quien recibe más de lo que quiere no
    tiene forma de saber que se puede regular, y lo único que le queda es
    silenciar el chat o bloquear el bot.

    La salida estaba en la confirmación del alta, y el recorrido como usuario nuevo (B909, punto 3) y el documento de
    los 21 textos (bandeja 25/11/2026 03:50, n.º 3) la sacan de ahí: el alta junta demasiadas cosas. Queda donde la
    persona la necesita, en cada aviso de movimiento: el botón «Menos avisos» de Telegram, con la suscripción."""
    import politicas
    from sender import envio

    assert politicas.NIVEL_INICIAL == "MAS"
    assert "/menos" not in textos.BOT_ALTA_HECHA

    class Armado:
        link_vista, hay_decreto, boton_url, con_acciones = "https://ej.uy/x", False, None, True

    filas = envio.botones_de_aviso(Armado(), 7)
    assert [{"text": textos.BOTON_MENOS, "callback_data": "MENOS:7"}] in filas


def test_la_ayuda_no_dice_que_NOMBRE_use_el_ultimo_avisado():
    """Dejó de ser cierto cuando NOMBRE pasó a preguntar cuál."""
    assert "último expediente del que te avisé" not in textos.BOT_COMANDOS


# --- pedir algo que el sistema va a rechazar --------------------------------

def test_ningun_texto_pide_una_sola_palabra():
    """EL SISTEMA ACEPTA VARIAS Y EL TEXTO PEDÍA UNA.

    El alias admite espacios hasta `MAX_ALIAS`, y tres textos decían "una
    palabra". Quien escribía "divorcio raro" hacía algo perfectamente válido
    creyendo que estaba mal, o peor: hacía exactamente lo que le pedimos y el
    bot le contestaba que no entendió (sección 14).
    """
    from bot import comandos

    assert comandos.parsear("ALIAS divorcio raro").argumento == "divorcio raro"
    # POR `textos_de_usuario` Y POR `leido`, no por `vars(textos)` (B203):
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


# --- números escritos adentro de una frase ---------------------------------

def _recorrer(nombre, valor):
    """Todo el texto que cuelga de una constante, sea como sea que esté armada.

    RECORRE TAMBIÉN TUPLAS Y LISTAS DESDE EL 20/09/2026 (B160). Antes miraba
    `str` y `dict` y nada más, así que **las doce constantes de tipo tupla
    quedaban afuera, y ahí vive TODA la FAQ**: seis tests que recorren esto
    creían cubrir lo que la persona lee y cubrían la mitad. Por eso «todos los
    días» vivió en la respuesta de edictos sin que
    `test_ningun_texto_anuncia_una_cadencia` lo frenara.

    Es la lista incompleta adentro del instrumento (14.5), y del lado que no se
    ve: lo que queda afuera no aparece como hueco, aparece como nada.

    LO QUE NO CUBRE: un texto que no esté colgado de una constante en
    mayúsculas de `textos.py` —uno armado en el código, o uno que venga de la
    base—. Eso lo miran otros tests, cada uno el suyo.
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
        # permitido, y su clave ES el emoji (B254).
        if not nombre.isupper() or nombre in ("EMOJIS_PERMITIDOS", "SIMBOLOS_DE_MENU"):
            continue
        yield from _recorrer(nombre, valor)


def test_la_publicacion_del_poder_judicial_se_llama_publicacion_diaria():
    """"PUBLICACIÓN DIARIA" ES EL TÉRMINO FIJO (19/09/2026, decisión del
    responsable). "Archivos" suena a un formato y "edictos diarios" se confunde
    con el Diario Oficial y los diarios de la zona, que son otros medios. "La
    oficina de Archivo" va con mayúscula y es otra cosa: el patrón distingue
    mayúsculas a propósito."""
    import re
    pares = list(textos_de_usuario()) + [
        (f"FAQ {p}", r) for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS)
        for p, r in faq]
    # «guardar el expediente en el archivo» explica la fórmula «archívese» (`FORMULAS_LLANO`, texto literal aprobado,
    # B927): es el lugar donde se guardan los expedientes, no las publicaciones. Se exceptúa esa entrada sola.
    exceptuados = {"FORMULAS_LLANO['Archívese']"}
    for nombre, texto in pares:
        plano = " ".join(texto.split())
        assert nombre in exceptuados or not re.search(r"\barchivos?\b", plano), nombre
        assert "edictos diarios" not in plano.lower(), nombre
    # B397: las preguntas frecuentes revisadas (18/10/2026) dicen «publicaciones»
    # y no «publicación diaria»; lo que el término fijo prohíbe sigue prohibido
    # arriba, y el término positivo sigue en los textos del bot y de la página.
    assert any("publicación diaria" in _plano(v) for _, v in textos_de_usuario())


def leido(valor):
    """El texto como se LEE, con los saltos de línea colapsados.

    TODO BARRIDO QUE BUSCA UNA FRASE CON ESPACIOS PASA POR ACÁ (B203,
    20/09/2026). Los textos de `textos.py` traen el corte duro a los ~70
    caracteres, porque el correo es de ancho fijo, así que una frase puede
    venir partida en el medio: «Todos\nlos días». Buscar `"todos los días"`
    ahí no encuentra nada, **y el test pasa en verde sobre el texto que existe
    para prohibir**.

    Pasó, y es lo que destapó la FAQ al entrar a los barridos: la respuesta de
    «¿Pueden dejar de funcionar?» anuncia una cadencia desde que se escribió, y
    `test_ningun_texto_anuncia_una_cadencia` nunca la vio. Es la forma de 14.4
    —buscar una grafía en vez del hecho— adentro del instrumento, que es donde
    más caro sale: un barrido que no encuentra se ve igual que uno que no tiene
    nada que encontrar (14.1).

    LO QUE NO CUBRE: una frase partida por algo que no sea espacio en blanco
    —un guion de corte, una etiqueta en el medio— sigue sin encontrarse. Hoy
    ningún texto se parte así.
    """
    return re.sub(r"\s+", " ", valor)


# UNA EXCEPCIÓN, DECLARADA Y POR EL VALOR (B397, 18/10/2026): la pregunta nueva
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
    """UNA FRECUENCIA ESCRITA EN CASTELLANO ES UN VALOR COMPARTIDO.

    `CUERPO_DESAPARICION` decía "lo seguimos consultando todos los días" y el
    worker corre de lunes a viernes: el expediente que desaparece el viernes
    no se vuelve a mirar hasta el lunes. No fallaba nada, y no había ningún
    número a la vista que alguien fuera a cruzar contra `politicas.py`.

    La cadencia cambió tres veces en un mes —dos corridas diarias, después una
    sola a las 07:00, después por hora de 12 a 19— y ninguna de esas veces
    alguien pensó en abrir los textos. Por eso la regla acá no es "que el
    número salga de `politicas.py`" sino que **no se nombre**: lo que la
    persona necesita saber es que lo seguimos mirando, y eso es cierto con
    cualquier cadencia.
    """
    prohibidas = ("todos los días", "todos los dias", "cada día", "cada dia",
                  "cada hora", "una vez por día", "dos veces por día",
                  "diariamente", "por hora")
    # B603 (el responsable, 31/10/2026): «Dejá de entrar todos los días a ver si pasó algo.» habla de lo que HACE LA PERSONA, no de cuándo
    # consultamos nosotros: no es una cadencia nuestra. Es la única excepción y va por nombre.
    es_de_la_persona = {"PORTADA_CIERRE_TITULO"}
    for nombre, valor in textos_de_usuario():
        if nombre in es_de_la_persona:
            continue
        for frase in prohibidas:
            if _es_la_de_la_frecuencia(valor):
                continue
            assert frase not in leido(valor).lower(), f"{nombre}: dice «{frase}»"


def test_todo_numero_con_unidad_sale_de_una_constante():
    """Si un texto nombra una cantidad, el número tiene que ser un hueco.

    `{tope} caracteres` está bien; `30 caracteres` escrito a mano es el mismo
    valor en dos lados, y el que se olvida de cambiar es el texto, porque no
    lo lee ningún test (sección 14).

    SE LEE EL ARCHIVO, NO EL VALOR. En tiempo de ejecución
    `CUERPO_RENOVACION` dice "30 días" y está perfecto: lo interpola de
    `politicas.TOKEN_VISTA_DIAS`. La diferencia entre un número correcto y uno
    escrito a mano no existe una vez que el string está armado, así que el
    único lugar donde se puede ver es el fuente. Es la misma razón por la que
    el escaneo de R5 mira el diff y no la base.

    Los ejemplos de formato de IUE quedan afuera: son datos inventados
    enteros (R5), no políticas. Van por nombre para que sumar uno sea una
    decisión y no un descuido.
    """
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


# --- la baja se llama igual en todos lados ----------------------------------

def test_ningun_texto_de_baja_habla_de_silenciar():
    """"Dejar de avisarme" suena a SILENCIAR, que es lo que hace /menos.

    Lo que la baja hace es dejar de SEGUIR el expediente: no es que los avisos
    se apaguen, es que el expediente sale de la lista y deja de consultarse.
    Que dos acciones distintas se nombren parecido es cómo alguien toca una
    creyendo que toca la otra.
    """
    confusas = ("dejar de avisarme", "dejamos de avisarte", "dar de baja")
    for nombre, valor in textos_de_usuario():
        for frase in confusas:
            assert frase not in leido(valor).lower(), f"{nombre}: «{frase}»"


def test_la_ayuda_y_el_boton_nombran_la_baja_igual():
    """El comando no cambia —/baja es corto y se tipea bien—, el nombre sí."""
    assert "dejar de seguir" in textos.BOT_COMANDOS.lower()
    assert textos.BOTON_BAJA == "Dejar de seguir"


def test_el_texto_de_menos_dice_como_volver():
    """Reversible y pegado al de la baja: no confirma antes, avisa después.

    Un paso previo en algo reversible es fricción; un recibo sin salida en
    algo reversible es una trampa.
    """
    assert "/mas" in textos.BOT_NIVEL_MENOS


def test_ningun_texto_manda_a_escribir_lo_que_un_boton_resuelve():
    """UN COMANDO ENLAZADO QUE IGUAL OBLIGA A TIPEAR NO ES UN ATAJO.

    Los textos que salen con botones no pueden mandar a escribir la misma
    respuesta: la persona toca, se le escribe el comando en el campo, y el
    texto le pide que escriba otra cosa igual. Pasó en los tres pasos del
    alta y en la confirmación de la baja.

    Y DESDE EL 20/09/2026 NO HAY EXCEPCIÓN: `BORRAR TODO` TAMBIÉN VA CON
    BOTONES (B176, decisión del responsable). Hasta ese día este test fijaba lo
    contrario —«retipear el comando es fricción deliberada sobre lo único
    irreversible del sistema, y un botón lo volvería un toque»— y lo que dio
    vuelta la decisión es que **el tipeo no protegía**: cualquier otro texto
    repetía la pantalla entera, así que el responsable escribió «dfs» y la
    recibió cuatro veces en diez minutos. La fricción es **el botón que dice lo
    que hace**: «Sí, borrar todo» es difícil de apretar por error, «Sí» solo
    no. Y el botón de otra sesión de borrado no borra: lleva la marca de la
    pregunta (14.6).

    ASÍ QUE EL TEST SIGUE FIJANDO ALGO, ahora lo nuevo: que la confirmación de
    borrado NO mande a escribir nada y que sus dos botones existan.
    """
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


def test_la_faq_conserva_lo_que_decia_la_prosa():
    """LA FAQ REEMPLAZA LA PROSA DE `/que-es`, Y NINGUNA AFIRMACIÓN SE CAE.

    Cambia la forma, no lo que dice. Estas son las frases que ya estaban
    revisadas en `QUE_ES` y `QUE_ES_LIMITES`; si alguien reescribe una
    respuesta y se lleva una, este test lo dice antes que el abogado.

    La única que NO está es "No te avisamos de todo... los filtramos", y a
    propósito: desde que el nivel inicial es MAS arrancamos avisando de todo,
    así que conservarla textual era conservar algo falso (sección 5).
    """
    todo = _plano(" ".join(p + " " + r for p, r in textos.FAQ))
    for frase in (
        # LAS FRASES DE LA REVISIÓN DEL RESPONSABLE (19/09/2026, tanda
        # «compartido»). Cada afirmación de antes sigue, con la redacción
        # nueva. Salen dos, por decisión suya y no por descuido: "no sabemos de
        # quién son los plazos" y "no calculamos plazos ni vencimientos", que
        # el texto nuevo del plazo reemplaza sin prometer ni prohibir avisos de
        # fechas (sección 5, el aviso de audiencia).
        # La primera respuesta dice lo mismo con palabras distintas en cada
        # versión: vale cualquiera de las dos, y una tiene que estar.
        # LA PLANILLA DEL 21/09/2026 (B235) las reescribió de nuevo, y cada
        # afirmación sigue con su redacción nueva. La de la audiencia dentro de
        # la resolución quedó repartida: «no qué pasó» en la de los avisos, y
        # «si el texto del decreto menciona una fecha, una audiencia o un
        # plazo» en la de «no entiendo»; las dos se exigen.
        "sin depender de que alguien más le avise",
        "no somos parte del poder judicial",
        "no reemplaza el consejo ni el trabajo de un profesional",
        "sin fines de lucro",
        "no para llevar la cartera de un estudio",
        "solo anota por qué oficina pasó el expediente, sin decir qué se decidió",
        "si el texto menciona una audiencia, una intimación, una fecha o un plazo",
        "el texto de la resolución tal como lo escribió el juzgado",
        "no dice a quién le corre",
        # B1228: salió «no significa que hayas quedado notificado»; queda el «no» de arriba.
        "no tienen valor legal",
        "puede haber actuaciones que todavía no se cargaron en la consulta pública",
    ):
        opciones = frase if isinstance(frase, tuple) else (frase,)
        assert any(o in todo for o in opciones), f"se cayó en la conversión: {frase!r}"
    # B397: la derivación de la FAQ es la del CSV revisado (Defensoría Pública y
    # consultorios jurídicos; B1100 sacó «preguntá antes si cumplís»), y ya
    # no la constante compartida `DERIVACION`, que sigue en el pie de la página
    # de detalle. Lo que se exige es que no falte.
    assert "defensoría pública" in todo and "según tus ingresos" in todo


def test_la_pregunta_de_no_entiendo_va_arriba_y_no_asesora():
    """Es el momento en que la persona más nos necesita, y a esta página se
    llega desde el pie de una resolución. Va en el primer grupo, deriva, y dice
    con todas las letras lo que no podemos hacer.

    CON SIETE GRUPOS PASÓ A «Expedientes» (22/09/2026, decisión del
    responsable): «Empezá por acá» quedó con lo que alguien mira ANTES de
    decidir si lo usa, y esta pregunta es de quien ya está recibiendo avisos.
    Lo que se exige sigue siendo que no quede enterrada: va en uno de los dos
    primeros grupos. Y lo que sostenía el lugar nunca fue el orden, porque el
    pie de una resolución enlaza el ancla de esta pregunta (`ancla_faq`), no el
    principio de la página.
    """
    preguntas = [p for p, _ in textos.FAQ]
    i = preguntas.index(textos.PREGUNTA_NO_ENTIENDO)
    arriba = [p for _, pares in textos.FAQ_AGRUPADA[:2] for p, _ in pares]
    assert textos.PREGUNTA_NO_ENTIENDO in arriba, (
        "quedó enterrada abajo de grupos de menos peso")
    respuesta = _plano(textos.FAQ[i][1])
    assert "lo que no hacemos es interpretar qué significa para tu caso" in respuesta
    assert "defensoría pública" in respuesta


def test_la_faq_publicada_no_ofrece_edictos_mientras_no_existan():
    """UNA PÁGINA QUE OFRECE ALGO QUE EL SISTEMA NO HACE (sección 14.5).

    Las preguntas de edictos están escritas y revisables, pero el seguimiento
    no existe. Mientras `politicas.EDICTOS_ACTIVO` sea False, la FAQ publicada
    —la página, el JSON-LD y el comando del bot— no puede nombrarlo.
    """
    if textos.politicas.EDICTOS_ACTIVO:
        assert list(textos.FAQ) == list(textos.FAQ_CON_EDICTOS)
    else:
        # Por contenido y no por identidad: desde que la lista está agrupada, la
        # plana se DERIVA de los grupos, así que no es el mismo objeto. Lo que
        # importa es que sean las mismas preguntas y las mismas respuestas.
        # CONTRA LO PUBLICABLE (B214): `FAQ_SIN_EDICTOS` es el catálogo, y las
        # tapadas están ahí a propósito sin publicarse.
        assert sorted(textos.FAQ) == sorted(textos._sin_las_del_bot(textos.FAQ_SIN_EDICTOS))
        todo = _plano(" ".join(p + " " + r for p, r in textos.FAQ))
        assert "edicto" not in todo


def test_la_faq_con_edictos_conserva_lo_mismo_y_no_entiendo_sigue_arriba(monkeypatch):
    """Las reglas de la FAQ publicada valen igual para la que está apagada:
    si no, el día que se prende entra con las frases revisadas caídas."""
    monkeypatch.setattr(textos, "FAQ", textos.FAQ_CON_EDICTOS)
    test_la_faq_conserva_lo_que_decia_la_prosa()
    test_la_pregunta_de_no_entiendo_va_arriba_y_no_asesora()


def test_con_edictos_se_sabe_desde_arriba_que_son_dos_cosas():
    """Si edictos queda de pregunta quince, nadie se entera de que existe.

    CAMBIÓ DE FORMA DOS VECES Y NUNCA DE MOTIVO. Era "entre las tres primeras";
    con la lista agrupada pasó a "en el primer grupo" (16/09/2026); y con los
    seis grupos del 19/09/2026 las de edictos tienen **un grupo propio**, que el
    índice de la página nombra. Lo que no se toca es lo de siempre: que el
    producto son dos cosas lo dice la PRIMERA respuesta, la que se lee sí o sí.
    """
    titulos = [t for t, _ in textos.FAQ_CON_EDICTOS_AGRUPADA]
    primera = textos.FAQ_CON_EDICTOS_AGRUPADA[0][1][0]
    assert "edicto" in _plano(primera[1]), "¿Qué es expe? no dice que son dos cosas"
    assert "Edictos" in titulos, f"no hay grupo de edictos: {titulos}"
    # Y apagado no hay grupo de edictos ni preguntas sueltas suyas.
    assert "Edictos" not in [t for t, _ in textos.FAQ_SIN_EDICTOS_AGRUPADA]


def test_cada_version_sin_edictos_apunta_a_una_pregunta_que_existe():
    """B397: la versión sin edictos es explícita (`_SIN_EDICTOS`) y no se deriva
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
    """B114, desde B397: la versión sin edictos son las preguntas publicadas
    MENOS el grupo de edictos, con las reescrituras declaradas en
    `_SIN_EDICTOS` y ninguna otra: todo lo demás es el mismo objeto, así que una
    corrección en una llega a las dos."""
    con = {p: r for g, p, r in textos._FAQ if g != textos.GRUPO_EDICTOS}
    declaradas = {sin_p for sin_p, _ in textos._SIN_EDICTOS.values()}
    por_con = {textos._SIN_EDICTOS[p][0] if p in textos._SIN_EDICTOS else p: r
               for p, r in con.items()}
    sin = dict(textos.FAQ_SIN_EDICTOS)
    assert set(sin) == set(por_con)
    for pregunta, respuesta in sin.items():
        if pregunta not in declaradas:
            assert respuesta == por_con[pregunta], pregunta


def test_la_consulta_de_expedientes_busca_por_numero_y_los_edictos_no():
    """La frase decía "el sistema del Poder Judicial busca por número", y con
    edictos sí buscamos por nombre en otra publicación. Tiene que decir cuál
    sistema, en las dos versiones."""
    # DESDE EL 19/09/2026 la respuesta publicada no nombra ningún sistema: la
    # frase se fue con la revisión del responsable. Y el agregado de edictos
    # sobre "¿Cómo consigo el número…?" también, porque con el grupo propio lo
    # dice una pregunta entera: la diferencia entre las dos búsquedas es de las
    # que hay que explicar, no de las que se dejan en una coletilla.
    pregunta = "¿Dónde encuentro el número de expediente (IUE)?"
    assert "buscamos tu nombre" not in _plano(dict(textos.FAQ_SIN_EDICTOS)[pregunta])
    con = _plano(dict(textos.FAQ_CON_EDICTOS)[
        "¿Por qué para los edictos sí se usa el nombre y para los expedientes no?"])
    assert "exige el número (iue)" in con
    assert "no existe un buscador público por nombre de las partes" in con


def test_la_respuesta_sobre_otra_persona_dice_que_se_puede():
    """B215 (21/09/2026, decisión del responsable): SE PUEDE buscar el nombre de
    otra persona. La respuesta lo dice de entrada, dice que el resultado le
    llega solo a quien lo pidió, y sostiene lo que R8 no cambia: no hacemos un
    buscador de nombres. Sin advertencias a quien abusa, que enseñan qué evitar.

    Y "¿Cómo funciona?" dice lo que cambia al cambiar el nombre, que es la
    medida que le importa a quien usa el servicio bien.
    """
    faq = dict(textos.FAQ_CON_EDICTOS)
    r = _plano(faq["¿Puedo buscar en los edictos el nombre de un familiar fallecido o de otra persona?"])
    assert r.startswith("sí."), r[:40]
    assert "te llega solo a vos" in r
    assert "no busca expedientes por nombre" in r  # CSV revisado, B397
    for frase in ("tu propio nombre", "rastrea", "identificamos", "cuidado"):
        assert frase not in r, frase
    # DESDE LA PLANILLA (B235) lo que cambia al cambiar el nombre lo dice
    # «¿Puedo buscar más de un nombre?», que es donde se pregunta por eso.
    # B397: el CSV revisado ya no trae la frase de lo que pasa con la búsqueda
    # hacia atrás al cambiar el nombre; «¿Cuántos nombres puedo dejar en
    # vigilancia?» dice cuántos y cuántas veces se cambia, nada más.
    como = _plano(faq["¿Cuántos nombres puedo dejar en vigilancia?"])
    assert "se puede cambiar en telegram, escribiendo /vigilar o por correo, desde la" in como  # B936: el comando dice que es de Telegram


# LOS BOTONES QUE HABLA LA PERSONA, no el sistema: "No estoy seguro" es su
# respuesta a nuestra pregunta, así que va en primera persona del singular y
# tiene que seguir yendo.
BOTONES_DE_LA_PERSONA = {"BOTON_NO_SEGURO", "ALTA_BOTON_NO_SEGURO"}

# Y LAS PREGUNTAS DE LA FAQ SON LA MISMA VOZ (20/09/2026, B160). «¿Puedo
# seguir el expediente de otra persona?» es la persona preguntando, no el
# producto hablando en primera persona del singular. Aparecieron al hacer que
# este barrido viera las preguntas frecuentes, que antes quedaban afuera
# enteras.
#
# SE EXIME POR EL VALOR Y NO POR EL NOMBRE NI POR LA POSICIÓN: la misma
# pregunta vive en ocho constantes distintas —planas, agrupadas, con y sin
# edictos— y una exención por índice se rompería con el primer reordenamiento.
# La lista sale de la fuente, así que una pregunta nueva entra sola y una que
# se borra deja de eximir (14.5).
PREGUNTAS_DE_LA_PERSONA = {
    pregunta
    for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS)
    for pregunta, _ in faq
} | set(textos.TITULOS_ANTERIORES) | set(textos.ANCLAS_ANTERIORES.values())

# Las formas que aparecieron de verdad en `textos.py`, no un intento de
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
    """UNA SOLA VOZ (BACKLOG B71, 15/09/2026).

    Convivían dos grupos de textos escritos por manos distintas: "No encontramos
    el expediente" como título y "No encontré ese expediente" abajo, en la misma
    pantalla. El bot decía "te aviso" y el correo "te avisamos".

    La voz es "nosotros" en todos lados, y no es solo consistencia: la primera
    persona del singular sugiere que hay alguien atendiendo del otro lado, que es
    justo lo que "sin conversación libre" evita (sección 8).
    """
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
    algo que no vemos (14/09/2026). Se dice lo que está registrado, o cuándo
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


def test_un_edicto_encontrado_no_se_afirma_de_la_persona_ni_trae_plazo():
    """Homónimos y edictos con varias personas (sección 5), y ningún plazo en
    un texto sin saber de qué, para quién y desde cuándo (sección 14.5)."""
    import re
    # LA PREGUNTA SE UNIFICÓ (19/09/2026): «Apareció un edicto con mi nombre,
    # ¿seguro que es para mí?» y esta decían lo mismo, así que quedó una sola.
    r = _plano(dict(textos.FAQ_CON_EDICTOS)["Apareció un edicto con el nombre que busqué, ¿qué hago ahora?"])
    assert "otra persona que se llama exactamente igual" in r
    assert not re.search(r"\d", r)


def test_con_el_seguimiento_construido_el_guardia_no_ve_faltantes():
    """El seguimiento existe desde el 15/09/2026. Este test decía lo contrario,
    "si hoy no encontrara nada que falte, el guardia no está mirando", y pasaba
    en verde por un error del guardia: le preguntaba al parser por `/edictos`,
    con la barra que el adaptador saca antes de llegar al núcleo (sección 14.3,
    el test que sostiene el error que existía para prevenir)."""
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
    """17/09/2026, lo notó el responsable: /edictos no aparecía en la ayuda.

    NO FALTABA POR ESTAR APAGADO: no estaba escrito. La ayuda es un texto fijo,
    así que prender no lo habría hecho aparecer, y el menú nativo de Telegram
    SALE DE LA AYUDA, así que tampoco estaba ahí.

    Y NO PUEDE IR SIEMPRE: apagado, el comando existe en el parser y contesta
    "no entendí", y una ayuda que enseña un comando que el propio bot rechaza
    es la falla que su otro test existe para prevenir.

    LAS DOS DIRECCIONES, y la de prendido corre en un proceso aparte porque el
    interruptor se lee al importar. No cubre que el flujo de /edictos funcione:
    eso es de `test_bot_edictos.py`.

    Y SE MIRA EL PAR ENTERO DESDE EL 20/09/2026 (B179, decisión del
    responsable): son `/buscar_edictos` y `/vigilar`, y el que la ayuda
    tiene que ofrecer es el segundo. Con `/edictos` solo, este test pasaba
    mirando la subcadena de `/buscar_edictos` y no verificaba nada del otro.
    """
    import subprocess
    import sys
    for comando in ("/buscar_edictos", "/vigilar"):
        assert comando not in textos.BOT_COMANDOS, "apagado no se ofrece"

    codigo = ("import textos; from telegram import adaptador; "
              "print(all(c in textos.BOT_COMANDOS "
              "for c in ('/buscar_edictos', '/vigilar'))); "
              "print({'buscar_edictos', 'vigilar'} <= "
              "{c['command'] for c in adaptador.comandos_del_menu()}); "
              # B314: el menú que se publica en Telegram NO trae el nombre viejo.
              "print('avisarme_edictos' not in "
              "{c['command'] for c in adaptador.comandos_del_menu()})")
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True,
                       text=True, cwd=Path(textos.__file__).parent,
                       env={**os.environ, "EDICTOS_ACTIVO_PRUEBA": "1",
                            "DATABASE_URL": "postgresql:///expe_prueba"})
    assert r.returncode == 0, r.stderr[-400:]
    assert r.stdout.split() == ["True", "True", "True"], r.stdout


def test_los_nombres_viejos_de_los_comandos_no_vuelven():
    """B265 (24/09/2026): `/nombre` pasó a `/alias` y `/seguir_edictos` a
    `/avisarme_edictos`; **B314 (11/10/2026): ese pasó a `/vigilar`**. Los viejos
    NO se conservan, ninguno de los tres.

    Nadie más usa el bot todavía, así que no hay nada que mantener andando: lo
    que hay que impedir es que vuelvan por una copia olvidada, que es cómo un
    texto termina enseñando un comando que el parser va a rechazar (14.5).

    MIRA LAS DOS PUNTAS, y las dos hacen falta: que ningún texto los NOMBRE, y
    que el parser no los RECONOZCA. Un texto sin el comando pero con el parser
    aceptándolo dejaría dos nombres para lo mismo sin que nada lo diga; el
    parser limpio con un texto viejo manda a la persona a escribir algo que le
    vamos a rechazar.

    `/borrar_nombre` NO entra: sigue existiendo y contiene la palabra, así que
    el patrón lleva el límite por delante.
    """
    import re
    viejos = (r"/nombre\b", r"/seguir_edictos\b", r"/avisarme_edictos\b")
    for nombre, texto in textos_de_usuario():
        plano = leido(texto)
        for patron in viejos:
            assert not re.search(patron, plano), f"{nombre} nombra {patron}"
    assert "/nombre" not in textos.BOT_COMANDOS and "/seguir_edictos" not in textos.BOT_COMANDOS
    assert "/avisarme_edictos" not in textos.BOT_COMANDOS

    # Y QUE EL PARSER NO LOS RECONOZCA. Se prueba la forma que llega al núcleo,
    # que es SIN barra: la saca el adaptador, y preguntar con barra es preguntar
    # por una forma que el núcleo nunca recibe (14.3).
    #
    # LO QUE SE EXIGE ES QUE NO SEAN EL COMANDO QUE NOMBRABAN, y no que sean
    # «no entendí». Es una diferencia real y queda escrita: `seguir edictos`
    # ahora cae en `SEGUIR`, que es el comando del enlace de inactividad, así
    # que el bot contesta que no tiene ningún expediente llamado «edictos». No
    # hace nada y no promete nada, que es lo único que importa acá.
    import bot.comandos as comandos
    for escrito, prohibido in (("nombre divorcio", comandos.ALIAS),
                               ("nombre", comandos.ALIAS),
                               ("seguir_edictos", comandos.VIGILAR),
                               ("seguir edictos", comandos.VIGILAR),
                               # B314 (11/10/2026): el nombre de entre medio, sin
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
    los documentos de consulta (`consulta-*.md`), que es donde la revisión de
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


# --- afirmar una ausencia (sección 14.5) ------------------------------------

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


def test_el_pie_y_la_faq_nombran_la_defensoria_desde_la_misma_constante():
    """Escrito dos veces eran dos textos casi iguales, que en un año dicen
    cosas distintas sobre quién puede acceder a qué (sección 11)."""
    assert textos.DEFENSORIA in textos.PIE_PAGINA
    # B397: la FAQ lleva su propia derivación (la del CSV revisado), con las
    # dos mismas instituciones; ya no se arma desde `DERIVACION`.
    for pregunta in (textos.PREGUNTA_NO_ENTIENDO, "¿Usar expe reemplaza tener un abogado?"):
        respuesta = " ".join(dict(textos.FAQ)[pregunta].split())
        assert "Defensoría Pública" in respuesta and "consultorios jurídicos gratuitos" in respuesta


# --- la tanda del 14/09/2026 -------------------------------------------------

def test_sin_registrar_no_vuelve():
    """«Último movimiento: sin registrar» se leía como una falla nuestra."""
    for archivo in ("bot/sesion.py", "web/alta.py"):
        assert 'else "sin registrar"' not in (Path(__file__).resolve().parent.parent / archivo).read_text()
    assert all("sin registrar" not in v for v in (v for _, v in textos_de_usuario()))


def test_los_textos_no_prometen_ni_niegan_lo_que_depende_del_expediente():
    assert "día hábil" not in textos.VERIFICADA_AVISO
    faq = dict(textos.FAQ)["¿Me van a avisar de cada movimiento que tenga el expediente?"]
    assert "nada para vos" not in faq


def test_el_enlace_invalido_de_la_pagina_sirve_para_sus_causas():
    """Llega por un enlace incompleto y por el de alguien que dio de baja ese
    expediente. El del alta no dice «ya no seguís»: ahí el pedido pudo haberse
    confirmado.

    **LA REDACCIÓN CAMBIÓ EL 06/10/2026** (B317, decisión del responsable: «me
    parece de excesiva explicación»), y lo que se verifica es la PROPIEDAD y no
    las palabras viejas: que las dos causas sigan cubiertas —qué hacer, y que
    los enlaces de una baja dejan de andar— **sin anunciar la lista**. Un texto
    que las enumere vuelve a ser el que se sacó.
    """
    assert "de nuevo" in textos.LINK_INVALIDO, "tiene que decir qué hacer"
    # B934 (26/11/2026): la causa ya no es «la baja», que era falsa (dar de baja deja el token vivo: `dar_de_baja`
    # solo pone `activa = false`); un token se va solo con `borrar_todo`.
    assert "borrado tus datos" in textos.LINK_INVALIDO, "y por qué pudo dejar de andar"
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


@pytest.mark.usefixtures("textos_apagados")
def test_ninguna_tapada_se_publica_con_el_bot_apagado():
    """B214: LAS DOS VERSIONES, y el retítulo incluido.

    ESTE TEST FALTABA Y EL DEFECTO LLEGÓ A PRODUCCIÓN (27/09/2026). El filtro
    comparaba solo el título base, y con el seguimiento de edictos prendido
    `_EDICTOS_RETITULAN` le cambia el nombre a dos preguntas: «¿Quién puede ver
    los expedientes que sigo?» pasó el filtro con su nombre nuevo y **se publicó
    nombrando Telegram**. Lo encontré mirando la página servida, no acá: en local
    los edictos están apagados y ahí ese retítulo no existe.

    POR ESO SE MIRAN LAS DOS VERSIONES Y NO LA QUE ESTÉ PRENDIDA HOY: el
    interruptor de edictos decide cuál se publica, y verificar solo una deja la
    otra sin nadie que la mire.
    """
    import politicas
    tapadas = set(textos._TAPADAS_SIN_BOT)
    assert tapadas <= {p for p, _ in textos.FAQ_SIN_EDICTOS}, \
        "una tapada que no existe en el catálogo no tapa nada: se escribió mal"
    assert not politicas.BOT_PUBLICO, "con el bot público se publican todas"
    for nombre, publicada in (("con edictos", textos.FAQ_CON_EDICTOS),
                              ("plana publicada", textos.FAQ)):
        titulos = {p for p, _ in publicada}
        for titulo in textos.tapadas_y_retitulos():
            assert titulo not in titulos, f"{nombre}: se publica {titulo!r}"
        # Y LA DIRECCIÓN QUE IMPORTA DE VERDAD, que no depende de la lista: que
        # nada de lo publicado nombre el canal.
        for pregunta, respuesta in publicada:
            plano = leido(pregunta + " " + respuesta).lower()
            assert "telegram" not in plano, f"{nombre}: {pregunta!r} nombra Telegram"
            assert " bot" not in plano, f"{nombre}: {pregunta!r} nombra el bot"


def test_ninguna_pregunta_queda_fuera_de_un_grupo():
    """UNA PREGUNTA QUE NO ESTÁ EN NINGÚN GRUPO DESAPARECE DE LA PÁGINA.

    Los grupos nombran a las preguntas por su texto, así que una pregunta
    reescrita —o un grupo con la clave mal copiada— la deja afuera **y no falla
    nada**: la página sale con catorce en vez de quince y nadie lo ve. Es la
    forma de la lista escrita a mano (14.5), y acá la lista es el orden entero
    de la página.
    """
    for nombre, agrupada, plana in (
            ("apagado", textos.FAQ_SIN_EDICTOS_AGRUPADA, textos.FAQ_SIN_EDICTOS),
            ("con edictos", textos.FAQ_CON_EDICTOS_AGRUPADA, textos._CON_EDICTOS_PLANA)):
        en_grupos = [p for _, pares in agrupada for p, _ in pares]
        # LAS TAPADAS NO CUENTAN COMO SUELTAS (B214): están en el catálogo y no
        # se publican a propósito mientras el bot no sea público. La lista es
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
    """B96 (17/09/2026): la portada decía que mostramos qué dice la resolución
    "en un lenguaje llano", y el decreto se muestra tal cual: explicarlo es el
    resumen de R3, que no existe. Es la SEGUNDA vez de la misma frase —la
    primera fue la ayuda del bot, corregida el 14/09 (`textos.PRESENTACION`)—.

    Es una lista de las formas que aparecieron y no una regla general, por lo
    mismo que la de los textos que tranquilizan: "te lo contamos en lenguaje
    llano" es cierto cuando habla del MOVIMIENTO, que sí explicamos (cada
    oficina tiene su texto), y una regex no distingue de qué habla. No cubre
    una forma nueva de prometerlo: esa se agrega acá cuando aparezca."""
    prohibidas = ("resolución en un lenguaje llano", "resolución en lenguaje llano",
                  "te explico qué dice la resolución",
                  "te explicamos qué dice la resolución")
    malos = [(n, f) for n, v in textos_de_usuario()
             if isinstance(v, str) and n.isupper()
             for f in prohibidas if f in " ".join(v.split())]
    assert not malos, f"prometen explicar la resolución: {malos}"


# UNA EXCEPCIÓN DECLARADA (B397/B398): «apagar el servicio» es CERRAR el
# proyecto, no el interruptor de una función, que es lo que esta regla y la de
# «activar» cuidan. Es la frase de «¿Qué pasa si algún día expe deja de
# funcionar?», aprobada por delegación; se saca de la lectura solo ella.
APAGAR_EL_SERVICIO = "tenemos que apagar el servicio"
# Y LAS FRASES DEL TEXTO LITERAL DE /terminos, que se aprobó tal cual.
# Cada una se saca de la lectura solo ella, con lo que dice en su contexto:
# - «si expe se apaga» es cerrar el proyecto, lo mismo que `APAGAR_EL_SERVICIO`;
# - «solo vemos lo que el listado público muestra» dice justamente que hay algo que no vemos, que es lo que la regla
#   de «vemos» quiere que no se sugiera sin decirlo; y «si vemos un uso así» es detectar un abuso, no leer un expediente;
# - «es para tu nombre o para el de alguien que te pidió» admite buscar a otra persona, que es lo que B215 cuida.
FRASES_DE_LOS_TERMINOS = ("si expe se apaga", "solo vemos lo que el listado público muestra", "si vemos un uso así",
                          "la búsqueda de edictos es para tu nombre", "es para tu nombre o el de quien te lo pidió")


def _sin_frases_de_los_terminos(texto):
    for frase in FRASES_DE_LOS_TERMINOS:
        texto = re.sub(re.escape(frase), "", texto, flags=re.I)
    return texto


def test_ningun_texto_dice_apagar():
    """"DESACTIVAR" Y NO "APAGAR" (18/09/2026, pedido del responsable): es el par
    de "activar", que es como se prende el seguimiento de edictos. Con las dos
    palabras conviviendo, el botón decía una y la confirmación otra. Los nombres
    internos —la ruta, las constantes, el comando— no los ve nadie y siguen."""
    import re
    malos = [n for n, v in textos_de_usuario()
             if re.search(r"\bapag", _sin_frases_de_los_terminos(v.replace(APAGAR_EL_SERVICIO, "")), re.I)]
    assert malos == [], f"dicen apagar: {malos}"


def test_el_nombre_es_expe_en_minuscula_y_no_vuelve_el_dominio():
    """EL PRODUCTO SE LLAMA «expe», EN MINÚSCULA Y SIN EL «.UY» (19/09/2026,
    decisión del responsable, en dos pasos el mismo día).

    El «.UY» se fue porque tiene forma de dominio y Telegram lo convierte en un
    enlace a expe.uy, que es de un tercero; verificado con el bot de prueba, la
    palabra sola no genera ningún enlace. La minúscula es del isologo.

    ESTE TEST MIRA DOS COSAS Y LAS DOS HACEN FALTA:

    1. que «Expe.UY» no vuelva en ningún archivo de los que lee la persona
       —textos, asuntos y plantillas—, ni siquiera en un comentario, porque de
       ahí se copia;
    2. que en los TEXTOS no aparezca «Expe» con mayúscula. Va sobre las cadenas
       y no sobre el archivo, porque los comentarios hablan del producto y
       nombrarlo en mayúscula al empezar una oración no le llega a nadie.

    Lo que NO se toca, y por eso el patrón es con límite de palabra: el usuario
    del bot (`ExpeUYbot`), el dominio y la sigla del expediente. Tampoco
    «Expe+», que es otro servicio y la pregunta de B720 lo nombra como se llama.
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


def test_la_frase_del_edicto_es_UNA_SOLA_y_dice_lo_mismo_en_los_tres_lugares():
    """Tres textos decían lo mismo con tres redacciones (19/09/2026, decisión
    del responsable): «puede contar como notificación», «puede contar como
    notificación judicial, aunque no la hayas visto» y «puede valer como
    notificación oficial».

    Es la cosa más cara del producto para decir distinto: de eso depende que
    alguien entienda que un edicto que no vio puede haberlo notificado
    igual (sección 5). Ahora es una sola frase, y este test es lo que impide
    que vuelvan a separarse: si alguien mejora una, las otras dos se ponen rojas.

    Va con «puede», que es lo que podemos afirmar: si el edicto notifica y desde
    cuándo corren los plazos está preguntado al abogado (`consulta-1`).
    """
    lugares = {
        "la página del resultado": textos.EDICTOS_PAGINA_SALVEDAD,
    }
    for donde, texto in lugares.items():
        assert FRASE_DEL_EDICTO in _plano(texto), (
            f"{donde}: la frase del edicto quedó escrita distinta")
    # B397 (18/10/2026): LAS PREGUNTAS FRECUENTES REVISADAS NO USAN ESTA FRASE.
    # «Apareció un edicto…» dice «la publicación del edicto cuenta como
    # notificación legal y los plazos corren aunque recién te enteres», y la
    # de «¿Qué es un edicto…?» dice que el juicio sigue igual. Es la afirmación
    # procesal más fuerte del producto, y está publicada por decisión expresa
    # del responsable (B135 (6) y B397: «me hago cargo»); la pregunta al abogado
    # (`consulta-1`) sigue sin contestar. **Las dos redacciones divergen y es
    # sabido**: si la del resultado se endurece o la de la FAQ se suaviza, este
    # es el lugar donde se las vuelve a mirar juntas.
    r = _plano(dict(textos.FAQ_CON_EDICTOS)[
        "Apareció un edicto con el nombre que busqué, ¿qué hago ahora?"])
    assert "cuenta como notificación legal" in r and "aunque recién te enteres" in r


@solo_en_el_taller
def test_la_promesa_de_avisar_si_cerramos_esta_escrita_y_tiene_su_fila():
    """B398 (18/10/2026): ESTE TEST DECÍA LO CONTRARIO Y SE DIO VUELTA POR
    DECISIÓN DEL RESPONSABLE. Antes (B32, 19/09/2026) ningún texto prometía
    avisar si el proyecto cierra, porque no existía la forma de avisarle a todos.
    Ahora la FAQ lo promete («te vamos a avisar por el mismo canal») **antes de
    que el mecanismo exista**: «lo construiremos después, pero es una decisión y
    lo diremos así en la FAQ; vamos a salir sin tenerlo».

    Lo que se exige es que no sea un descuido: la promesa está en la respuesta,
    el comentario que la declara está junto al texto, y la fila del mecanismo
    (B398) existe en el backlog. **Si B398 se da de baja, la promesa se saca.**
    """
    r = _plano(dict(textos.FAQ)["¿Qué pasa si algún día expe deja de funcionar?"])
    assert "te avisaremos por el mismo canal" in r
    fuente = pathlib.Path(textos.__file__).read_text()
    # B677: el comentario ya no cuenta que se escribió antes de existir; nombra el
    # mecanismo que la cumple, y el mecanismo tiene que existir.
    assert "scripts/avisar_cierre.py" in fuente
    assert (pathlib.Path(textos.__file__).parent / "scripts" / "avisar_cierre.py").exists()
    backlog = (pathlib.Path(textos.__file__).parent / "BACKLOG.md").read_text()
    assert "| B398 |" in backlog, "la promesa de avisar si cerramos perdió su fila"



def test_ningun_texto_afirma_que_la_busqueda_no_se_recupera_NUNCA():
    """B204 (20/09/2026): «después no podemos volver a mirar hacia atrás, ni con
    este nombre ni con otro» era falso, porque BORRAR TODO devuelve la búsqueda
    —y eso es una decisión del 15/09, no un agujero—. Se corrigió en la
    confirmación y **quedó en otro texto**, el de borrar el nombre: «después no
    vas a poder pedir otra». Lo encontró buscar la forma, no releer.

    Se puede decir lo que es cierto —que borrar el nombre no la devuelve, que es
    una sola por persona— y no el absoluto. Tampoco se nombra la salida: eso lo
    decidió el responsable el mismo día.
    """
    absolutos = re.compile(
        r"no (vas a|podés|podemos|se puede)[^.]{0,40}"
        r"(pedir otra|volver a (mirar|buscar|pedir))"
        r"|ni con este nombre ni con otro|nunca más", re.I)
    for nombre, valor in textos_de_usuario():
        hallado = absolutos.search(leido(valor))
        assert hallado is None, f"{nombre}: «{hallado.group(0)}»"


def test_ningun_texto_dice_que_la_busqueda_es_para_el_nombre_propio():
    """B215 (21/09/2026): se puede buscar el nombre de otra persona, así que
    «es para tu nombre: si ponés el de otra persona, el tuyo no lo buscamos»
    se sacó entera de los tres textos que la usaban (era B158). Y se sacó SIN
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
    # B284: «una sola por cuenta» dejó de ser cierto, y el texto que lo decía se
    # fue con los intentos. Lo que ocupa su lugar dice cuándo vuelve, no qué se
    # perdió, así que la dirección que se verifica es la contraria.
    assert "una sola" not in leido(textos.BUSCAR_EDICTOS_SIN_CUPO).lower()
    assert "{fecha}" in textos.BUSCAR_EDICTOS_SIN_CUPO


# UNA FRASE DE LA FAQ REVISADA (B397, aprobada por delegación) VA EN
# PERIFRÁSTICO: el título «¿Me van a avisar de cada movimiento…?», que es la
# persona preguntando con sus palabras. Se saca de la lectura ella y nada más:
# las otras tres que traía el CSV («vas a tener», «vamos a encontrar», «te
# vamos a avisar») se escribieron en sintético, y la regla de B168 sigue para
# todo el resto (14.3).
VOZ_DE_LA_FAQ_B397 = "¿Me van a avisar de cada movimiento"


# B1122 (chat de decisiones, 04/12/2026 03:10): el recorrido web y correo va en «te vamos a avisar». Es posterior a B168 y
# vale solo para estas constantes.
RIOPLATENSE_B1122 = {"EDICTOS_WEB_CONFIRMAR_RESTO", "EDICTOS_WEB_CONFIRMAR_CUENTA_RESTO", "EDICTOS_WEB_CONFIRMAR",
                    "ALTA_CONFIRMAR_DESTINO", "VERIFICADA_AVISO", "CUERPO_BIENVENIDA", "CUERPOS['bienvenida']", "EDICTOS_WEB_LISTO", "EDICTOS_WEB_LISTO_RP",
                    "AUDIENCIA_RECORDATORIOS_LISTOS"}


@solo_en_el_taller
def test_el_futuro_va_en_sintetico():
    """B168 (21/09/2026, decisión del responsable): «te avisaremos» y no «te
    vamos a avisar». Ningún texto de usuario tiene «ir» conjugado + «a» + un
    infinitivo. Sobre los 881 y por `leido`, para que una frase partida por el
    ancho del correo no se escape (B203). «Vas a la sede» no entra: detrás de la
    «a» no va un infinitivo."""
    perifrastico = re.compile(r"\b(voy|vas|va|vamos|van)\s+a\s+\w+(ar|er|ir)\b", re.I)
    # La excepción: los textos del documento de los 21 aprobados literales el 24/11/2026 (B907, bandeja
    # 25/11/2026 03:50), que son posteriores a B168. Solo con el valor exacto aprobado: reescrito, vuelve a la regla.
    from scripts import aprobaciones_textos
    aprobados_b907 = {n: a["valor"] for n, a in aprobaciones_textos.cargar().items() if a["fila"] == "B907"}
    for nombre, valor in textos_de_usuario():
        # Los del cambio de términos son literales de la bandeja: 03/12/2026 19:33 (B769) y 07/12/2026 21:50 (B1198).
        if aprobados_b907.get(nombre) == valor or nombre in RIOPLATENSE_B1122 | {
                "TERMINOS_AVISO_CAMBIO", "TERMINOS_CORREO_CAMBIO", "TERMINOS_CORREO_NO_PEDIMOS"}:
            continue
        # B1216: palabras textuales del responsable (bandeja 08/12/2026 07:32); se exime la oración y no la constante.
        hallado = perifrastico.search(leido(valor).replace(VOZ_DE_LA_FAQ_B397, "")
                                      .replace("Desde ahora no vas a recibir avisos de expe.", ""))
        assert hallado is None, f"{nombre}: «{hallado.group(0)}»"


def test_como_borro_todo_nombra_el_comando_y_el_comando_existe():
    """B149, y desde el 21/09/2026 (B235, decisión del responsable) SOLO EL
    COMANDO: la única persona dada de alta por correo en producción es él, y la
    respuesta dejó de nombrar ese camino. El camino sigue existiendo (B148), y
    eso se exige también: sacarlo de la respuesta no es sacarlo del sistema.
    B936 (26/11/2026): con el alta por correo prendida (`ALTA_WEB_ACTIVA`, apagada en producción) la respuesta vuelve
    a dar ese camino, porque ya no es de una sola persona; apagada sigue diciendo solo el comando."""
    from bot import comandos
    respuesta = dict(textos.FAQ)["¿Cómo me doy de baja y borro todos mis datos?"]
    assert "/borrar_todo" in respuesta
    assert comandos.parsear("BORRAR TODO").nombre != "DESCONOCIDO"
    assert textos.BORRAR_OFERTA_BOTON, "la página de la baja ofrece borrar todo"


@pytest.mark.usefixtures("textos_apagados")
def test_las_que_nombran_el_bot_estan_tapadas_mientras_no_sea_publico():
    """B397: LO QUE SOSTENÍA `_segun_alta_web` YA NO ESTÁ. El CSV revisado
    describe solo el bot en «¿Tengo que crear una cuenta…?» y «¿Cómo sé si el
    seguimiento ya quedó activo?», así que el interruptor de la alta web ya no
    elige entre dos versiones de esas preguntas: **con la alta web prendida, esas
    dos seguirían diciendo solo el bot**. Se acepta (están tapadas hasta que el
    bot sea público) y queda dicho acá.

    Lo que se cuida ahora es la otra dirección: toda pregunta que nombre el bot o
    Telegram en su título o respuesta ESTÁ en la lista de las tapadas. Una
    pregunta nueva que lo nombre y no se tape se publicaría ofreciendo un canal
    que la portada niega (14.5).
    """
    import politicas
    for pregunta, respuesta in textos._CON_EDICTOS_PLANA:
        plano = leido(pregunta + " " + respuesta).lower()
        if "telegram" in plano or re.search(r"\bbot\b", plano):
            assert pregunta in textos._TAPADAS_SIN_BOT, \
                f"{pregunta!r} nombra el canal y no está tapada"
    assert politicas.ALTA_WEB_ACTIVA is False


@pytest.mark.usefixtures("textos_apagados")
def test_empieza_por_aca_no_queda_cojo_con_el_alta_web_apagada():
    """B217: ninguna pregunta desaparece con el alta web apagada.

    CON SIETE GRUPOS SON CINCO Y NO SEIS (22/09/2026): «¿Qué hago si recibo un
    aviso y no lo entiendo?» se fue a «Expedientes» por decisión del
    responsable, y el grupo se quedó con lo que alguien mira antes de decidir si
    lo usa. Lo que el test cuida es que no se caiga ninguna, no el número."""
    grupos = dict(textos.FAQ_AGRUPADA)
    titulo = next(t for t in grupos if "Empezá por acá" in str(t))
    # EL NÚMERO SE DERIVA DE LOS GRUPOS MENOS LAS TAPADAS (B214): con «¿Tengo que
    # crear una cuenta?» tapada son cuatro, y escribirlo a mano obligaría a
    # editar este test cada vez que se tapa o se destapa una.
    del_grupo = next(ps for tt, ps in textos._GRUPOS if "Empezá por acá" in str(tt))
    esperadas = [p for p in del_grupo if p not in textos._TAPADAS_SIN_BOT]
    assert len(grupos[titulo]) == len(esperadas)


def test_el_juez_decreto_no_vuelve_a_un_texto_de_usuario():
    """B125, CERRADO EL 21/09/2026 (decisión del responsable, B231). El web
    service dice que hubo un movimiento de tipo `Decreto`, no quién lo firmó:
    «el juez decretó» atribuye al juez algo que el sistema no dice. Va
    «resolución». Mira los textos y los títulos y detalles del diccionario."""
    from scripts import movimientos
    pares = list(textos_de_usuario()) + [
        (f"MOVIMIENTOS[{k}].{c}", v[c]) for k, v in movimientos.MOVIMIENTOS.items()
        for c in ("titulo", "detalle", "titulo_ahora") if isinstance(v.get(c), str)]
    malos = [n for n, valor in pares if "el juez decret" in leido(valor).lower()]
    assert not malos, malos


# LOS EMOJIS (B254, 22/09/2026, decisión del responsable).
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
                continue  # el dibujo del menú del teléfono, no un tono (B412)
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


# --- el vocabulario (B313 (3), 05/10/2026) ---------------------------------

def _pares_de_usuario():
    """Todo lo que la persona lee, incluidas las preguntas frecuentes.

    SIN LOS TÍTULOS VIEJOS, Y NO ES UNA LISTA DE PERMITIDOS FLOJA (14.3):
    `ANCLAS_ANTERIORES` y las claves de `_EDICTOS_RETITULAN` son **datos del
    pasado** —qué pregunta nombraba cada `pN` publicado, para que un enlace
    guardado siga cayendo en ella— y por eso conservan el vocabulario de
    entonces. Corregirlos rompería los enlaces que existen para sostener, que
    es lo contrario de lo que esta regla busca.
    """
    historicos = {"ANCLAS_ANTERIORES", "TITULOS_ANTERIORES"}
    return [(n, v) for n, v in textos_de_usuario()
            if n.split("[")[0] not in historicos] + [
        (f"FAQ[{p}]", r) for faq in (textos.FAQ_SIN_EDICTOS, textos.FAQ_CON_EDICTOS)
        for p, r in faq]


def test_ningun_texto_dice_suscribirse():
    """B313 (3): es jerga nuestra. La persona SIGUE un expediente."""
    import re
    for nombre, valor in _pares_de_usuario():
        assert not re.search(r"\bsuscrib\w*", valor, re.I), f"{nombre}: {valor[:60]}"


def test_ningun_texto_de_usuario_activa_ni_desactiva():
    """B313 (3): *activar* y *desactivar* son ajustes de operación, no producto.

    LO QUE SE PROHÍBE ES EL VERBO, NO EL ADJETIVO: «los expedientes activos» y
    «la suscripción activa» describen un estado y no un interruptor. Marcar el
    adjetivo daba 35 hallazgos de los que 11 eran ruido, y una verificación que
    grita por nada se deja de escuchar (14.3).
    """
    import re
    verbo = re.compile(r"\b(desactiv\w*|activar\w*|activá\w*|activás|activamos|"
                       r"activalos?|activado\w*|activada\w*|apagar\w*|apagá\w*|"
                       r"apagalo|prender\w*|prendé\w*|prendido\w*)", re.I)
    for nombre, valor in _pares_de_usuario():
        m = verbo.search(valor.replace(APAGAR_EL_SERVICIO, ""))
        assert not m, f"{nombre}: «{m.group(0)}»"


def test_ningun_boton_usa_avisar_como_verbo():
    """B313 (3): *avisos* es sustantivo, lo que mandamos. Un botón nombra una
    acción de la persona, y «avisarme» convierte el aviso en algo que se
    enciende. El sustantivo sí va: «Menos avisos» es correcto.

    UNA SOLA EXCEPCIÓN (B906, bandeja 25/11/2026 03:50, opción C): el segundo
    botón de `/edictos`, «Avisarme si aparece». Se pidió el 24/11/2026 a las
    19:00 (B909, punto 6), después de B313, y la reemplaza para ese botón. Se
    exime el NOMBRE y el VALOR exacto: si el texto del botón cambia, vuelve a
    revisarse, y ningún otro botón entra (14.3: ampliar una lista de permitidos
    desactiva el test sin que se note)."""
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
    """B313 (3): *seguir* es para un expediente; un nombre en los edictos se
    VIGILA. Son dos productos y cada uno tiene su verbo: sin esto, «el
    seguimiento» no dice cuál de los dos es.

    UNA SOLA EXCEPCIÓN (10/10/2026, B198, decisión posterior y expresa del
    responsable): la bajada de la portada, que él escribió y dice «Seguimiento
    de edictos y expedientes judiciales para gente de a pie». Se quita de ESA
    constante únicamente la frase «Seguimiento de edictos», y el resto del texto
    se sigue revisando; la regla no se afloja para nada más (14.3: ampliar una
    lista de permitidos desactiva el test sin que se note). Que sea la única la
    sostiene el test que sigue."""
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
    ensancha (B198, 10/10/2026): «seguimiento de edictos» aparece en UN solo
    texto de usuario, la bajada de la portada, y ahí no está suelta por
    descuido sino por pedido del responsable. Si aparece en otro, el rojo es de
    ese texto y no de este test. """
    import re
    frase = re.compile(r"seguimiento de edictos", re.I)
    con_la_frase = sorted(n for n, v in _pares_de_usuario() if frase.search(v))
    assert con_la_frase == ["PORTADA_BAJADA"], con_la_frase


def test_el_enlace_al_poder_judicial_dice_el_sitio_y_no_lleva_aclaracion():
    """B329, texto del responsable (07/10/2026): «Ver en el sitio del Poder
    Judicial». Es el MISMO texto en las páginas que incluyen el botón y en el bot
    (un destino, un rótulo: 14.4), y la línea «Abre el sitio del Poder Judicial»
    que iba debajo se fue, porque repetía lo que el enlace ya dice.

    El valor esperado se escribe ACÁ y no se lee del código que se verifica
    (14.3): una constante comparada contra sí misma no puede fallar.
    """
    assert textos.PJ_VERIFICAR == "Ver en el sitio del Poder Judicial"
    assert not hasattr(textos, "PJ_ABRE_OTRO_SITIO")


def test_pegar_visto_saca_el_punto_final_y_no_aplana_las_marcas():
    """B166, y B334 (4) lo rescata de un test que ya no lo ejerce: la confirmación
    del alta dejó de pegar la marca con un guion (ahora son dos oraciones), pero
    el AVISO sí la pega. Sin el punto final quedaba «. —», un final y un «sigue» al
    mismo tiempo; y con `Marcado` no se puede aplanar, o la etiqueta se escapa."""
    import marcado
    r = textos.pegar_visto("Ahora está en Mesa De Giro, desde el 11/09/2026.",
                           " — consultado hoy 20:32")
    assert r == "Ahora está en Mesa De Giro, desde el 11/09/2026 — consultado hoy 20:32"
    linea = marcado.armar(textos.BOT_DONDE_ESTA, oficina=marcado.negrita("Mesa De Giro"),
                          fecha="11/09/2026", habiles="")
    r = textos.pegar_visto(linea, marcado.cursiva(" — consultado hoy 20:32"))
    assert isinstance(r, marcado.Marcado)
    assert "<b>Mesa De Giro</b>" in r and "&lt;" not in r, r
    assert ". —" not in marcado.sin_marcas(r)
    # sin marca, la línea queda como estaba, con su punto
    assert textos.pegar_visto("Ahora está en X.", "") == "Ahora está en X."


def test_ningun_texto_de_edictos_dice_dias_ni_seis():
    """EL PERÍODO SE DICE EN MESES Y SALE DE LA CONSTANTE (13/10/2026, decisión
    del responsable tras probar /vigilar: «Se sigue hablando de 180 días en vez de
    12 meses»). La búsqueda hacia atrás pasó a doce meses (R8) y «182 días»
    desapareció. Este test falla si:

    - un texto que nombra el período de la búsqueda lo dice en días;
    - aparece «180» o «182» en cualquier texto de usuario;
    - queda un «seis meses» o «6 meses» escrito a mano (el número sale de
      `politicas`, así que un «seis» a mano es el que se queda viejo, 14.4).
    """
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
