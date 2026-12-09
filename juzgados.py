"""
El juzgado donde está un expediente: datos de contacto, horario y qué hace.

Lo usan el comando /juzgado del bot, la ficha de la página de detalle y la
página del decreto. No va en los avisos: ahí se vuelve firma y deja de leerse.

De dónde sale cada cosa:

- **Dirección, teléfono y correo:** la tabla de sedes (`sedes.py`), cargada
  del listado de autoridades del PJ. Si la sede no mapea, no se inventa nada.
- **El horario:** `politicas.HORARIO_ATENCION_PUBLICO`, con su fuente y la
  fecha en que se verificó. Pasada la validez no se muestra, igual que el
  calendario de ferias.
- **Qué hace ese juzgado:** borradores propios, escritos para la consulta al abogado.
  **Se publican sin validar**, decidido: el nombre de la sede
  solo no le dice nada a nadie, y una explicación imperfecta es preferible a
  ninguna. El riesgo está asumido. La procedencia queda acá, no en la
  pantalla. Un test exige que estos textos sean los del documento.

EL TELÉFONO: el PJ escribe "1907 Int. 7771", central más interno. El enlace
`tel:` lleva solo la central, y el interno va al lado como texto, porque se
marca después de que atienden. Se muestra "Tel: 1907 Interno 7771" en la
página y en el bot, desde las mismas constantes.

Lo que se enlaza. Con el filtro por turno se sabe qué número es de qué
turno, y se enlazan además cuatro formas que no reescriben el texto ni adivinan un número:
la etiqueta del turno propio cuando el filtro ya se aplicó, dos teléfonos
separados por guion cuando los dos tienen forma de teléfono, el guion dentro
del número y varios internos. Lo que sigue sin forma de teléfono va tal cual y sin
enlace.
"""

import errores
import logging
import re
from urllib.parse import quote_plus

import politicas
import marcado
import sedes
from scripts import sedes_pj

log = logging.getLogger("juzgados")

BORRADOR = "borrador propio, sin validar"
# Sin texto, y declarado: el tipo sigue en la tabla para que el guardia siga
# exigiendo que estén TODOS —sacarlo haría que un olvido se vea igual que una
# decisión— y lo que no tiene es la descripción.
SIN_DESCRIPCION = "sin descripción: el tipo no dice la materia"
BORRADOR_SIN_FUENTE = ("borrador propio, sin validar "
                       "y sin respaldo en la página oficial")

# Los títulos son exactamente `sedes_pj.TIPOS_JUZGADO`, y los textos son los
# del documento: `tests/test_juzgados.py` cruza las dos cosas.
# Describen qué hace, no dónde está: definirlo por la ubicación ("el juzgado
# del interior donde empiezan...") no distingue, porque hay muchos en el
# interior, y la dirección ya dice dónde está.
DESCRIPCIONES = {
    "Juzgado Letrado de Primera Instancia en lo Civil": (
        "Es donde empiezan los juicios por asuntos civiles y comerciales: "
        "deudas, contratos, propiedades, daños y perjuicios.", BORRADOR),
    "Juzgado Letrado de Familia": (
        "Atiende asuntos de familia: divorcios, pensiones alimenticias, "
        "régimen de visitas, tenencia de hijos, sucesiones y reconocimiento "
        "de paternidad.", BORRADOR),
    "Juzgado Letrado de Familia Especializado": (
        "Atiende situaciones de familia que necesitan intervención urgente, "
        "y los casos de violencia doméstica y de violencia contra las "
        "mujeres.", BORRADOR),
    "Juzgado Letrado del Trabajo": (
        "Atiende los conflictos entre una persona y su empleador: despidos, "
        "salarios impagos, licencias.", BORRADOR),
    "Juzgado Letrado de Primera Instancia en lo Penal": (
        "Es donde se tramitan los casos por delitos, desde el principio del "
        "proceso.", BORRADOR),
    "Juzgado Letrado de Primera Instancia de Menores": (
        "Atiende los casos de adolescentes acusados de cometer delitos, y "
        "las situaciones de niños y adolescentes en abandono.", BORRADOR),
    "Juzgado Letrado de Primera Instancia de Aduana": (
        "Atiende los casos de contrabando y otras infracciones aduaneras.",
        BORRADOR),
    "Juzgado Letrado de Concurso": (
        "Atiende los casos de empresas y personas que no pueden pagar sus "
        "deudas: concursos, quiebras y liquidaciones.", BORRADOR),
    "Juzgado Letrado de lo Contencioso Administrativo": (
        "Atiende los juicios contra el Estado cuando se le reclama una "
        "indemnización, las expropiaciones y las acciones de amparo.",
        BORRADOR),
    # El juzgado letrado del interior no tiene descripción, y es una decisión: en el interior el tipo NO dice
    # la materia (la dice el turno), así que una descripción por tipo nombraría materias que esos juzgados no
    # atienden, contra la competencia que publica la guía del Poder Judicial. `descripcion` devuelve None y la
    # ficha sale sin esa línea: **mostrar de menos es barato; afirmar lo que no es, no**. La salida es
    # describir por competencia, no por tipo.
    "Juzgado Letrado de Primera Instancia del Interior": (None, SIN_DESCRIPCION),
    "Juzgado de Paz Departamental de la Capital": (
        "Atiende asuntos de menor cuantía y trámites que no son juicios entre "
        "partes. También los asuntos de alquileres en Montevideo.", BORRADOR),
    "Juzgado de Paz Departamental del Interior": (
        "Atiende asuntos de menor cuantía y trámites que no son juicios entre "
        "partes.", BORRADOR),
    "Juzgado de Paz de ciudad, villa o pueblo": (
        "Atiende asuntos de menor cuantía.", BORRADOR),
    "Juzgado de Paz rural": (
        "Atiende asuntos de menor cuantía.", BORRADOR),
    "Tribunal de Apelaciones": (
        "Es donde se revisa una sentencia cuando alguna de las partes no está "
        "de acuerdo. Deciden tres jueces, no uno.", BORRADOR),
    "Juzgado de Faltas": (
        "Atiende las faltas, que son infracciones más leves que un delito.",
        BORRADOR),
    "Juzgado Letrado Especializado en Violencia de Género, Doméstica y Sexual": (
        "Atiende los casos de violencia contra las mujeres, de violencia "
        "doméstica y de violencia sexual.", BORRADOR_SIN_FUENTE),
    "Juzgado Letrado de Ejecución y Vigilancia": (
        "Controla que se cumplan las penas dictadas en causas penales que ya "
        "terminaron. No es donde se decide si alguien es culpable.",
        BORRADOR_SIN_FUENTE),
    "Juzgado de Conciliación": (
        "Es donde se intenta que las partes lleguen a un acuerdo antes de "
        "empezar un juicio.", BORRADOR_SIN_FUENTE),
}

# "1907 Int. 7771", "4452 2138" o "44522138". Nada más: lo que no tiene esta
# forma va como texto y sin enlace.
# EL TURNO. Un campo como "3º Tº 1907 Int. 7770 - 4º y 5º Tº 1907
# Int. 7771" le daría a alguien de Rocha 5º también el interno del 3º. No se
# inventa estructura: si el texto nombra turnos y nombra el de la sede, quedan
# los tramos de ese turno y los que no nombran ninguno. Si no nombra el de la
# sede, va completo: mejor de más que nada.
_ORDINAL = r"(?:er|ro|do|to|mo|vo|no)?"
_TURNO_T = re.compile(
    rf"(?<!\d)(\d{{1,2}})\s*{_ORDINAL}\s*[º°ª]?\s*"
    rf"(?:y\s*(\d{{1,2}})\s*{_ORDINAL}\s*[º°ª]?\s*)?(?:T\.|Tº|T°|T\b|turno)", re.I)
_TURNO_ENTRE_PARENTESIS = re.compile(r"\(\s*(\d{1,2})\s*[º°ª]\s*\)")
_TELEFONO_SIMPLE = re.compile(
    r"^(?P<central>\d{4}\s?\d{4}|1907)(?:\s*int\.?\s*(?P<interno>\d{3,5}))?$", re.I)
# La forma que se enlaza: la simple, más el guion dentro del número y varios
# internos ("Int. 7771 y 7772").
_TELEFONO_ENLAZABLE = re.compile(
    r"^(?P<central>\d{4}\s?-?\s?\d{4}|1907)"
    r"(?:\s*int\.?\s*(?P<interno>\d{3,5}(?:\s*(?:y|,)\s*\d{3,5})*))?$", re.I)


# El nombre de la sede, escrito entero, para mostrar.
# El PJ abrevia ("Jdo.Ldo. Rocha 2 T"), y "Jdo.Ldo." no le dice nada a nadie.
# Se reemplazan SOLO abreviaturas conocidas, sin inventar estructura: lo que no
# tiene una forma reconocida queda tal cual, y un nombre que ya viene entero
# también. Es para mostrar: la clave, el cruce con la tabla de sedes y el hash
# siguen usando el nombre del PJ.
# Las dos formas: la del PDF ("Jdo.Paz 8 Secc. Soriano") y la del web service,
# sin espacios ("Jdo.Paz 7a.Sec.Rocha").
_SECCION_PAZ = re.compile(r"^Jdo\.\s*Paz\s+(\d{1,2})\s*[ªa]?\.?\s*Secc?\.?\s*(?P<lugar>[^()\d.]+)$", re.I)
_PREFIJOS = (
    (re.compile(r"^Jdo\.\s*Paz\s+Dptal\.\s*", re.I), "Juzgado de Paz Departamental"),
    (re.compile(r"^Jdo\.\s*Paz\s+", re.I), "Juzgado de Paz"),
    (re.compile(r"^Jdo\.\s*Ldo\.\s*", re.I), "Juzgado Letrado"),
    (re.compile(r"^Trib\.\s*Apel\.\s*", re.I), "Tribunal de Apelaciones"),
    (re.compile(r"^Juzgado\s+(?=Conciliaci[oó]n\b)", re.I), "Juzgado"),
)
_TURNO_FINAL = re.compile(
    r"^(?P<cuerpo>.+?)\s+(?P<n>\d{1,2})\s*[º°]?\s*(?:T\.?|Tº|T°|Turno)\s*(?:-\s*)?"
    r"(?:(?P<paren>\(.*\))|(?P<esp>Esp\.?\s+en\s+VBG,\s*VD\s+y\s+Sexual))?$", re.I)
# Lo más específico primero. Todo patrón tiene que cubrir el cuerpo entero.
_MATERIAS = (
    (r"Penal\s+Esp\.?\s+en\s+Crimen\s+Org\.?", "en lo Penal Especializado en Crimen Organizado"),
    (r"Familia\s+Esp\.?", "de Familia Especializado"),
    (r"Ejec\.?\s+y\s+Vig\.?", "de Ejecución y Vigilancia"),
    (r"Cont\.?\s+Adm\w*\.?|Contencioso\s+Adm\w*\.?", "de lo Contencioso Administrativo"),
    (r"Conciliaci[oó]n", "de Conciliación"),
    (r"Cap\.?|Capital", "de la Capital"),
    (r"Civil", "en lo Civil"),
    (r"Penal", "en lo Penal"),
    (r"Familia", "de Familia"),
    (r"Trabajo", "del Trabajo"),
    (r"Adolescentes", "de Adolescentes"),
    (r"Menores", "de Menores"),
    (r"Concurso", "de Concurso"),
    (r"Aduana", "de Aduana"),
)
_LUGAR = re.compile(r"^[A-Za-zÁÉÍÓÚÑáéíóúñ][A-Za-zÁÉÍÓÚÑáéíóúñ ]*$")


def _cuerpo_legible(cuerpo):
    cuerpo = " ".join(cuerpo.split())
    for patron, reemplazo in _MATERIAS:
        if re.fullmatch(patron, cuerpo, re.I):
            return reemplazo
    # "Ejec. Y Vig. Libertad": la materia y el lugar, sin turno. Solo esta
    # forma: con otras materias, lo que sigue puede no ser un lugar.
    m = re.fullmatch(r"Ejec\.?\s+y\s+Vig\.?\s+(?P<lugar>.+)", cuerpo, re.I)
    if m and _LUGAR.match(m.group("lugar")):
        return f"de Ejecución y Vigilancia de {m.group('lugar')}"
    return f"de {cuerpo}" if _LUGAR.match(cuerpo) else None


def nombre_legible(nombre):
    """"Jdo.Ldo. Rocha 2 T" pasa a "Juzgado Letrado de Rocha de 2º Turno".

    Si el nombre no tiene una forma reconocida, devuelve el nombre tal cual:
    preferimos la abreviatura del PJ a un nombre inventado.
    """
    if not nombre:
        return nombre
    original = " ".join(nombre.split())
    m = _SECCION_PAZ.match(original)
    if m:
        return f"Juzgado de Paz de la {int(m.group(1))}ª Sección de {m.group('lugar').strip()}"
    for patron, prefijo in _PREFIJOS:
        resto = patron.sub("", original, count=1)
        if resto == original:
            continue
        turno = _TURNO_FINAL.match(resto)
        cuerpo = turno.group("cuerpo") if turno else resto
        legible = _cuerpo_legible(cuerpo)
        if legible is None:
            return original
        salida = f"{prefijo} {legible}"
        if turno:
            salida += f" de {int(turno.group('n'))}º Turno"
            if turno.group("esp"):
                salida += " Especializado en Violencia de Género, Doméstica y Sexual"
            if turno.group("paren"):
                salida += " " + re.sub(r"\bCont\.\s*", "Contencioso ", turno.group("paren"))
        return salida
    return original


def descripcion(tipo):
    """Qué hace ese tipo de juzgado, o None si no lo sabemos."""
    par = DESCRIPCIONES.get(tipo or "")
    return par[0] if par else None


def _turnos(tramo):
    numeros = {int(x) for m in _TURNO_T.finditer(tramo) for x in m.groups() if x}
    return numeros | {int(x) for x in _TURNO_ENTRE_PARENTESIS.findall(tramo)}


def _tramos(parte):
    return [t.strip() for t in re.split(r"\s+-\s+|\s+-(?=\s*\()|(?<=\))-", parte)
            if t.strip()]


def _expandir_turno(texto):
    """"5º Tº", "1er T.", "(2°)" pasan a "5º Turno", "1º Turno", "(2º Turno)"."""
    texto = re.sub(rf"(?<!\d)(\d{{1,2}})\s*{_ORDINAL}\s*[º°ª]?\s*(?:T\.|Tº|T°|T\b)",
                   lambda m: f"{m.group(1)}º Turno", texto, flags=re.I)
    return _TURNO_ENTRE_PARENTESIS.sub(lambda m: f"({m.group(1)}º Turno)", texto)


def _solo_el_turno(partes, turno):
    """Los tramos del turno de la sede y los que no nombran ninguno, o None si
    el texto no permite filtrar sin inventar."""
    tramos = [(t, _turnos(t)) for p in partes for t in _tramos(p)]
    propios = [t for t, n in tramos if turno in n]
    ajenos = [t for t, n in tramos if n and turno not in n]
    if not propios or not ajenos:
        return None
    return [t for t, n in tramos if not n or turno in n]


def telefonos(texto, turno=None):
    """Cada teléfono del campo, con el número para `tel:` solo si la forma es
    simple. Los demás van con `tel` en None, para mostrarlos como texto, con
    las abreviaturas de turno escritas enteras."""
    partes = [p.strip() for p in (texto or "").split("|") if p.strip()]
    filtradas = _solo_el_turno(partes, turno) if turno is not None else None
    salida = []
    for parte in filtradas or partes:
        # Con el filtro aplicado, cada parte ya es un tramo del turno de la
        # sede, y la etiqueta del turno solo repite eso. Sin filtro, una parte
        # con " - " puede traer dos teléfonos.
        if filtradas:
            candidatos = [_sin_etiqueta_de_turno(parte) if turno in _turnos(parte)
                          else parte]
        else:
            candidatos = _tramos(parte)
        coincidencias = [_TELEFONO_ENLAZABLE.match(c) for c in candidatos]
        if candidatos and all(coincidencias):
            for c, m in zip(candidatos, coincidencias):
                interno = m.group("interno")
                salida.append({"texto": c, "central": m.group("central"),
                               "tel": re.sub(r"\D", "", m.group("central")),
                               "interno": " ".join(interno.split()) if interno else None})
        else:
            # Si un solo lado no tiene forma de teléfono, va entero y sin
            # enlace: partirlo sería elegir qué parte es el teléfono.
            salida.append({"texto": _expandir_turno(parte), "central": None,
                           "tel": None, "interno": None})
    return salida


def _sin_etiqueta_de_turno(tramo):
    sin = _TURNO_ENTRE_PARENTESIS.sub("", tramo)
    return _TURNO_T.sub("", sin).strip(" :-")


# El tipo de juzgado que se atiende en la ofgecen, con los turnos que su ficha
# lista. Los títulos son los de `sedes_pj.TIPOS_JUZGADO`: un test los
# cruza.
TIPO_PAZ_DE_LA_CAPITAL = "Juzgado de Paz Departamental de la Capital"
TIPO_CONCILIACION = "Juzgado de Conciliación"


def oficina_que_atiende(tipo, turno):
    """(nombre de la oficina, si su ficha lista este turno), o None si el
    juzgado tiene oficina propia.

    «Listado» decide qué horario se dice: los que la ficha lista toman el de la
    oficina, y los que no —el 22 y el 23— mandan a consultar por teléfono, que
    es mejor que afirmar una hora que la fuente no les da.
    """
    turnos = {TIPO_PAZ_DE_LA_CAPITAL: politicas.OFGECEN_TURNOS_PAZ,
              TIPO_CONCILIACION: politicas.OFGECEN_TURNOS_CONCILIACION}.get(tipo)
    if turnos is None:
        return None
    return politicas.OFGECEN_NOMBRE, turno in turnos


def horario_de_la_oficina(hoy):
    """El horario de la OFGECEN, o None si pasó su vigencia (la del general)."""
    return (politicas.OFGECEN_HORARIO
            if hoy <= politicas.HORARIO_VIGENTE_HASTA else None)


def horario(hoy):
    """El horario de atención al público, o None si pasó su vigencia.

    Vencido NO se muestra el viejo: un horario de invierno en verano puede
    mandar a alguien a una puerta cerrada.
    """
    return (politicas.HORARIO_ATENCION_PUBLICO
            if hoy <= politicas.HORARIO_VIGENTE_HASTA else None)


def horario_por_vencer(hoy):
    """Días que faltan para que venza el horario (negativo si ya venció), o None
    si falta más que el aviso."""
    faltan = (politicas.HORARIO_VIGENTE_HASTA - hoy).days
    return faltan if faltan <= politicas.DIAS_AVISO_HORARIO else None


def ficha(conn, hoy, sede=None, ventanilla=None):
    """La ficha del juzgado, una sola para expedientes y para edictos, o None.

    Hay dos fuentes del mismo hecho: la TABLA de sedes, sacada del
    listado de autoridades del Poder Judicial (`sedes.datos_de`), y la VENTANILLA
    ÚNICA, que llega con el edicto (`ventanilla.Ubicacion`). Una segunda forma de
    armar la ficha serían dos listas del mismo hecho sin que ninguna mande,
    así que la precedencia se escribe acá, campo por campo, y cada campo
    dice de dónde salió en `fuentes`:

    - QUÉ JUZGADO: la Ventanilla, si la trajo, porque da la sede ACTUAL; la del
      web service es la del último movimiento, que el día de una remisión nombra
      al juzgado que acaba de soltar el expediente. Sin Ventanilla, la
      sede del web service.
    - La fila de la tabla se busca con ese nombre. No siempre la encuentra:
      una sede sin estructura única en el listado no cruza.
    - DIRECCIÓN: la tabla, que trae la localidad; sin fila, la de la Ventanilla
      con su ciudad.
    - TELÉFONO: la Ventanilla primero, **porque es el orden escrito en R8,
      extensión**; sin Ventanilla, la tabla, filtrada por turno.
    - CORREO: solo la tabla. La Ventanilla no lo trae.
    - HORARIO: el general (`horario`), el mismo para todos, cuando hay algún
      dato del juzgado.
    - DESCRIPCIÓN: por el tipo de juzgado.

    Nunca rompe la página ni el bot: si la tabla no se puede leer, sale lo que
    haya. Sin Ventanilla, cada campo sale de la tabla de sedes.
    """
    v = ventanilla if ventanilla is not None and getattr(ventanilla, "sede", "") else None
    nombre = v.sede if v else sede
    if not nombre:
        return None
    try:
        fila = sedes.datos_de(conn, nombre)
    except Exception as e:
        errores.loguear(log, "no se pudieron leer los datos de la sede", e)
        fila = None
    tipo = (fila or {}).get("tipo_juzgado") or sedes_pj.tipo_juzgado(nombre)
    fuentes = {"nombre": "ventanilla" if v else "web service"}
    salida = {"nombre": nombre, "tiene_datos": bool(fila or v),
              "descripcion": descripcion(tipo), "direccion": None,
              "telefonos": [], "mail": None, "horario": None, "fuentes": fuentes,
              "atendido_en": None, "horario_por_telefono": False,
              "suprimida": bool(fila and fila.get("suprimida")), "vecinas": [],
              "nombre_completo": nombre_completo(fila, nombre)}
    if salida["suprimida"]:
        # Las vecinas son un dato de la tabla, no una deducción: otra sede en
        # la misma dirección y el mismo teléfono. Si no se pueden leer,
        # la marca sale igual: lo que no puede faltar es que figura suprimida.
        try:
            salida["vecinas"] = [nombre_legible(n)
                                 for n in sedes.vecinas_de(conn, fila)]
        except Exception as e:
            errores.loguear(log, "no se pudieron leer las sedes del mismo domicilio", e)
    if fila:
        salida["direccion"], fuentes["direccion"] = sedes.direccion_con_localidad(fila), "tabla"
    elif v and v.direccion:
        salida["direccion"] = ", ".join(x for x in (v.direccion, v.ciudad) if x)
        fuentes["direccion"] = "ventanilla"
    if v and v.telefono:
        salida["telefonos"], fuentes["telefonos"] = telefonos(v.telefono), "ventanilla"
    elif fila:
        salida["telefonos"] = telefonos(fila.get("telefono"), sedes_pj.clasificar(nombre)[2])
        fuentes["telefonos"] = "tabla"
    if fila and fila.get("mail"):
        salida["mail"], fuentes["mail"] = fila.get("mail"), "tabla"
    if salida["tiene_datos"]:
        salida["horario"] = horario(hoy)
        # Los juzgados sin oficina propia dicen dónde se atienden y toman
        # el horario de ESA oficina; el turno que su ficha no lista, ninguno.
        oficina = oficina_que_atiende(tipo, sedes_pj.clasificar(nombre)[2])
        if oficina:
            salida["atendido_en"] = oficina[0]
            salida["horario"] = horario_de_la_oficina(hoy) if oficina[1] else None
            salida["horario_por_telefono"] = not oficina[1]
    return salida


def _con_articulo(nombre):
    """«el Juzgado de Paz…», para que la frase se lea como escrita por alguien.

    Solo a lo que sabemos que es masculino: los nombres de `nombre_legible`
    empiezan por «Juzgado» o «Tribunal». Cualquier otra cosa va sin artículo,
    que queda seco pero nunca mal: «el Suprema Corte» es peor que «Suprema
    Corte».
    """
    return f"el {nombre}" if nombre.startswith(("Juzgado", "Tribunal")) else nombre


def linea_vecinas(vecinas, textos):
    """«En la misma dirección figura también X.», o None sin vecinas.

    Dos formas porque casi todas las sedes suprimidas tienen una sola vecina y
    unas pocas tienen dos: «figura» y «figuran» no son intercambiables, y un texto que
    dice «figuran también X» con una sola se lee escrito por una máquina.
    """
    if not vecinas:
        return None
    nombres = [_con_articulo(n) for n in vecinas]
    if len(nombres) == 1:
        return textos.JUZGADO_SUPRIMIDA_VECINA.format(sedes=nombres[0])
    lista = ", ".join(nombres[:-1]) + " y " + nombres[-1]
    return textos.JUZGADO_SUPRIMIDA_VECINAS.format(sedes=lista)


def linea_horario(juzgado, textos):
    """La línea del horario de la ficha, o None sin horario.

    El horario de un juzgado que se
    atiende en otra oficina es el de LA OFICINA, y la línea lo dice, para que
    quien llegue a las 16 a un juzgado de la mañana no lea una hora que el
    juzgado no dio. Los demás van sin rótulo. La usan el bot y la página:
    una sola redacción.
    """
    if not juzgado.get("horario"):
        return None
    if juzgado.get("atendido_en"):
        return textos.JUZGADO_HORARIO_DE_LA_OFICINA.format(horario=juzgado["horario"])
    return juzgado["horario"]


def nombre_completo(fila, sede):
    """El nombre del juzgado escrito entero: el de la tabla de sedes si
    la encontró, y si no el que manda el Poder Judicial. UNA definición para
    /ultimos y la página. La tabla guarda el del listado de
    autoridades, que se deja expandir («Jdo.Paz Dptal. Cap. 3 T»); el del web
    service a veces no («Juzgado Paz Dptal.Cap. 3o To»)."""
    return nombre_legible((fila or {}).get("nombre") or sede)


URL_MAPA = "https://www.google.com/maps/search/?api=1&query="


def enlace_mapa(direccion):
    """La búsqueda de la dirección en Google Maps, o None sin dirección. Solo la
    dirección de la sede, con el país: ni la IUE ni nada de la persona."""
    if not direccion:
        return None
    return URL_MAPA + quote_plus(f"{direccion}, Uruguay")


def ya_dice_tel(texto):
    """Si el texto del PJ ya trae "Tel:": anteponerlo otra vez dejaría "Tel:
    Tel:", y algunas sedes lo traen."""
    return "tel:" in (texto or "").lower()


def _lineas_telefono(juzgado, textos):
    """Una línea por teléfono, «Tel: …», igual en el bot y en los avisos."""
    lineas = []
    for t in juzgado["telefonos"]:
        if not t["tel"]:
            lineas.append(t["texto"] if ya_dice_tel(t["texto"])
                          else textos.JUZGADO_TEL.format(numero=t["texto"]))
        elif t["interno"]:
            lineas.append(textos.JUZGADO_TEL_INTERNO.format(
                central=t["central"], interno=t["interno"]))
        else:
            lineas.append(textos.JUZGADO_TEL.format(numero=t["central"]))
    return lineas


def bloque_aviso(juzgado, textos, canal):
    """El juzgado en el cuerpo de un aviso donde la persona tiene que ir o llamar (el recordatorio de una audiencia y la
    reserva): el nombre, la dirección con el mapa y el teléfono. Sin correo ni horario, que alargan el aviso y están en la
    ficha. En Telegram es `Marcado`, con el mapa como enlace; en el correo es texto, con el mapa escrito.

    Sin datos en la tabla de sedes, "" y el aviso sale como siempre: un dato de contacto que no tenemos no se muestra ni
    se anuncia que falta, y el nombre solo no dice a dónde ir."""
    if not juzgado or not juzgado["tiene_datos"] or not (juzgado["direccion"] or juzgado["telefonos"]):
        return ""
    telegram = canal == "telegram"
    nombre = nombre_legible(juzgado["nombre"])
    lineas = [marcado.negrita(nombre) if telegram else nombre]
    if juzgado.get("suprimida"):
        lineas.append(textos.JUZGADO_SUPRIMIDA)
    if juzgado.get("atendido_en"):
        lineas += [textos.JUZGADO_SE_ATIENDE_EN, juzgado["atendido_en"]]
    if juzgado["direccion"]:
        lineas.append(juzgado["direccion"])
        url = enlace_mapa(juzgado["direccion"])
        lineas.append(marcado.enlace(textos.JUZGADO_MAPA, url) if telegram
                      else textos.JUZGADO_MAPA_CORREO.format(enlace=url))
    lineas += _lineas_telefono(juzgado, textos)
    return marcado.unir("\n", lineas) if telegram else "\n".join(lineas)


def datos_aviso(juzgado, textos, sede=None):
    """El juzgado del aviso de una audiencia, en texto llano: `linea` («nombre · dirección»), `telefonos`
    («1907, int. 8761 y 8762») y `mapa` (el enlace, o None). Sin datos de la sede, el nombre de la sede si la hay; sin nada, None."""
    if juzgado and juzgado["tiene_datos"] and (juzgado["direccion"] or juzgado["telefonos"]):
        nombre = nombre_legible(juzgado["nombre"])
        direccion = juzgado["direccion"]
        return {"linea": f"{nombre} · {direccion}" if direccion else nombre,
                "telefonos": textos._telefonos_del_aviso(juzgado["telefonos"]), "mapa": enlace_mapa(direccion)}
    if sede:
        return {"linea": nombre_legible(sede), "telefonos": "", "mapa": None}
    return None


def texto_bot(alias, juzgado, textos):
    """El mensaje de /juzgado, con marcas. Telegram detecta solo los teléfonos
    y correos. El nombre de la sede va entero (`nombre_legible`)."""
    if not juzgado:
        return textos.BOT_JUZGADO_SIN_SEDE.format(alias=alias)
    lineas = [marcado.armar(textos.BOT_JUZGADO_TITULO,
                            alias=marcado.subrayado(marcado.negrita(alias))),
              "", marcado.negrita(nombre_legible(juzgado["nombre"]))]
    if juzgado.get("suprimida"):
        lineas += ["", marcado.negrita(textos.JUZGADO_SUPRIMIDA)]
    if juzgado["tiene_datos"]:
        if juzgado.get("atendido_en"):
            lineas += [textos.JUZGADO_SE_ATIENDE_EN, juzgado["atendido_en"]]
        if juzgado["direccion"]:
            lineas.append(juzgado["direccion"])
            lineas.append(marcado.enlace(textos.JUZGADO_MAPA, enlace_mapa(juzgado["direccion"])))
        lineas += _lineas_telefono(juzgado, textos)
        if juzgado["mail"]:
            lineas.append(textos.JUZGADO_CORREO.format(correo=juzgado["mail"]))
        if juzgado["horario"]:
            # SIN RÓTULO, a propósito: la
            # línea es el horario y nada más. La única
            # excepción es la de la OFGECEN: ahí el rótulo dice de quién es.
            lineas.append(linea_horario(juzgado, textos))
        elif juzgado.get("horario_por_telefono") and juzgado["telefonos"]:
            lineas.append(textos.JUZGADO_HORARIO_POR_TELEFONO)
        vecinas = linea_vecinas(juzgado.get("vecinas"), textos)
        if vecinas:
            lineas.append(vecinas)
    # Sin datos, el nombre y nada más: un
    # dato de contacto que no tenemos no se muestra ni se anuncia que falta.
    if juzgado["descripcion"]:
        lineas += ["", marcado.cursiva(juzgado["descripcion"])]
    return marcado.unir("\n", lineas)
