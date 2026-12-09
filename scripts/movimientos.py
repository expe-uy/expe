"""
Diccionario de tipos de movimiento del Poder Judicial (SGJWeb).

Lo más importante de este archivo, y lo que tardamos en ver:

**El campo `tipo` no dice qué pasó. Dice dónde está el expediente.**

Es un registro de ruteo interno, no de hechos. La evidencia estaba a la vista
desde el primer día, en los nombres mismos: Mesa De Giro, Oficina Actuaria,
Mesa De Prueba, Casillero Término, Despacho Del Juez. Son oficinas y
casilleros. Aun así el diccionario se armó traduciendo cada uno como si fuera
un evento, y tres de esas traducciones afirmaban hechos que la fuente no
respalda, justo las tres marcadas como señal alta:

    "El expediente se archivó" -> pasó por la oficina de Archivo
    "Hay una audiencia" -> entró al casillero de audiencias
    "Se está notificando a las partes" -> pasó por la oficina de Notificaciones

Un caso real: en un mismo día el expediente pasó por Despacho del Juez,
Mesa de Giro, Archivo y Mesa Parte Policial en un Juzgado de Paz, y ese mismo
día salió hacia el Letrado. "Archivo" ahí era cerrar el legajo en esa sede
antes de remitirlo, no el fin de la causa. Nuestro texto decía que el
expediente se archivó, y era falso.

De ahí las reglas de redacción de este archivo:

1. **El `titulo` describe una ubicación, nunca un hecho.** "Pasó por la oficina
   de Archivo", no "se archivó".
2. **La inferencia va en el `detalle` y va marcada como probable.** "Suele
   significar", "puede indicar". Nunca en el título, que es lo único que se lee
   en el mail y en la lista.
3. **`Decreto` es la única excepción.** Es el único tipo con contenido real
   detrás, y el texto del decreto respalda lo que el título afirma.

Construido sobre 130 movimientos reales de 2 expedientes del interior
(2025-2026). NO es exhaustivo: el manual del PJ muestra tipos que no aparecen
acá (presentado, al despacho, bajo de despacho) y seguro hay más. Por eso
`clasificar` nunca falla: lo desconocido se marca para revisión.

Qué falta validar con un abogado: **"¿qué hace cada una de estas oficinas?"**. Ninguna de las
descripciones de abajo está confirmada por nadie que sepa: son lecturas del
nombre de la oficina más lo que se ve en los datos.

Campos:
  nivel ALTA / MEDIA / NULA -> si dispara aviso
  titulo una línea, describe DÓNDE ESTUVO el expediente, en pasado
  titulo_ahora se deriva de `titulo`, no se escribe. Era
                el mismo hecho en dos lugares, quince veces: hoy
                coinciden porque alguien los tipeó en pares, y el día que
                alguien corrija uno solo, la ficha y el día de abajo dicen
                cosas distintas a dos líneas — que es el bug que el par
                existía para arreglar, vuelto del otro lado.
                Lo devuelve `titulo_ahora`, y vale para el día que es la
          está en Mesa De Giro" se contradice; "Está en el despacho del juez"
          en un día de hace un mes es falso. No lo llevan los que describen un
          hecho (el decreto, la salida hacia otro juzgado): un hecho de hoy
          también pasó.
  Detalle explicación corta, donde vive cualquier inferencia
  recibo solo en las entradas alta: la palabra con que el
          recibo de `/menos` nombra lo que ese nivel avisa. El recibo se ARMA
          desde acá (`reglas.lo_que_avisa`) y no se escribe a mano, para que
          no pueda nombrar cuatro tipos cuando el nivel avisa nueve.
          Varias entradas pueden compartir palabra, y las que el informe de
          diseño no nombra una por una llevan `RECIBO_PARECIDOS`, que el
          recibo pone último: «... Y pasos parecidos». Un test se pone rojo si
          una entrada ALTA no la tiene.
"""

import textos


NULA, MEDIA, ALTA = "NULA", "MEDIA", "ALTA"

# La palabra del recibo de `/menos` para lo ALTA que el informe de diseño no nombra una por una (ETEC, sus pedidos, los cedulones, el
# alguacil). Va última en la lista y con «y».
RECIBO_PARECIDOS = "pasos parecidos"


def _sin_tildes(texto):
    """Igual que `reglas.normalizar` pero sin subir a mayúsculas: las claves
    de este diccionario están en minúscula.

    No importa `worker.reglas` para no invertir la dependencia: este módulo es
    la fuente y `reglas` lo importa a él.
    """
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", texto or "")
                   if unicodedata.category(c) != "Mn")

# De dónde sale cada traducción. Va en el código y no en un reporte, porque
# cuando esto vaya a validación con un abogado la pregunta es distinta para
# los verificados que para los deducidos, y en seis meses nadie se acuerda de
# cuál era cuál.
NOMBRE = "nombre de la oficina"  # Traducción literal del nombre, nada más
DEDUCCION = "deducción propia"  # Qué hace esa oficina: lo deduje yo
VERIFICADO = "verificado contra datos"  # Lo respalda lo que se ve en la serie
CONFIRMADO = "confirmado por el usuario"  # Lo confirmó alguien, no lo dedujimos
# Fuentes abiertas y leídas. Una entrada del
# diccionario de la RAE vale como respaldo uruguayo SOLO si trae la marca "Ur."
DPEJ_UR = ("Diccionario panhispánico del español jurídico, entrada marcada "
           "para Uruguay")
DPEJ_GENERAL = ("Diccionario panhispánico del español jurídico, acepción "
                "general sin marca de Uruguay: orientación, no respaldo")
CGP_79 = "CGP art. 79, en IMPO"
CGP_89 = "CGP art. 89, en IMPO"
APARICION = "dónde apareció, en la muestra de ocho expedientes"
# Sin nivel asignado: el tipo está en la tabla, con su explicación, y todavía
# no está clasificado. Avisa en los tres niveles (`reglas.avisa`), igual que
# un tipo que no está en la tabla. Es el lado seguro, decidido.
SIN_NIVEL = None
MANUAL_ACTUARIOS = "Manual para Actuarios, SECAP, Poder Judicial, 2014"
LOT_117_122 = "Ley 15.750 (Orgánica de la Judicatura) arts. 117 y 122, en IMPO"
LOT_132_136 = "Ley 15.750 (Orgánica de la Judicatura) arts. 132 y 136, en IMPO"
CGP_107 = "CGP art. 107, en IMPO"
CONCURSO_ALGUACIL = "Material de estudio del concurso de Alguacil, Poder Judicial, 2017"
ESTRUCTURA_PJ = "Estructura del Poder Judicial, material de estudio, 2018"
# Sin la ruta de la página de la 44/2025, que tiene la forma de una IUE y la frena el escaneo de R5.
CIRCULARES_REMISIONES = ("Circulares de la Dirección General de los Servicios Administrativos del Poder Judicial "
                         "nº 12/2022, nº 62/2022 y nº 44/2025 (remisiones electrónicas del Sistema de Gestión de "
                         "Juzgados Multimateria; la 44/2025 las amplía a peritos y rematadores desde el 1/4/2025), "
                         "en poderjudicial.gub.uy")
VADEMECUM_CAU = "Vademécum del Colegio de Abogados 2023 y 2024, «Remisión electrónica de oficios al abogado»"
# Las fuentes del PJ de las siglas de cuatro letras y de tres oficinas.
TABLA_GIROS = ("Circular 42/08 de la Dirección General de los Servicios Administrativos, Tabla Única de Giros "
               "(poderjudicial.gub.uy/contenido/download/5423/4241/19.html)")
GIROS_COMUNES = ("Programa de Fortalecimiento del Poder Judicial, giros más comunes "
                 "(poderjudicial.gub.uy/contenido/download/1748/21/19.html)")
MANUAL_ORGANIZACION = ("Manual de Organización y Funciones del Poder Judicial (División Servicios Inspectivos, depende "
                       "de la Suprema Corte de Justicia)")
PROCESO_TRIBUNALES = ("Proceso de los Tribunales de Apelación, «Pase a Estudio» "
                      "(poderjudicial.gub.uy/images/stories/proy/19.pdf)")
APROBADO_B957 = "confirmado por el responsable (bandeja 28/11/2026 16:51)"
_B957_TRIBUTOS = "El expediente espera que se pague un tributo que falta."

# Los cuatro no son intercambiables y por eso están separados. CONFIRMADO no es
# VERIFICADO: uno es alguien que sabe diciéndolo, el otro es un patrón en la
# serie. Y ninguno de los dos es DEDUCCION, que es lo que hay que llevarle al
# abogado.

MOVIMIENTOS = {
    # ---------- SEÑAL ALTA: siempre avisar ----------
    "decreto": {
        "nivel": ALTA,
        "recibo": "resoluciones del juez",
        "titulo": "Resolución del juzgado",
        # «El juzgado escribió una resolución. Es el único movimiento que trae un texto, y lo podés leer
        # acá abajo.» Se sacó «acá abajo»: el mismo detalle sale en el aviso del bot y del correo, donde no hay
        # nada «abajo». Lo demás es el literal del informe.
        "detalle": "El juzgado escribió una resolución. Es el único "
                   "movimiento que trae un texto, y lo podés leer.",
        # `Verificado contra datos` es sobre la DETECCIÓN, no sobre el
        # significado: lo que se verificó es que el campo `decreto` trae texto
        # y que ese texto se puede leer. Qué ES un decreto no lo verificó
        # nadie, y es justo lo que está en duda.
        "procedencia": VERIFICADO,
        "evidencia": "Se leyeron 16 textos de decreto de un expediente real. "
                     "Eso verifica que hay texto detrás, no qué es un "
                     "decreto.",
        # En duda, y es la entrada más importante del diccionario. Una fuente
        # uruguaya especializada define el decreto como una resolución de MERO
        # TRÁMITE que el juez dicta para impulsar el proceso, y que NO resuelve
        # el fondo del asunto.
        # El título decía "el juez resolvió algo" y se cambió. Si el decreto
        # es de mero trámite, "resolvió algo" sugiere una decisión de fondo
        # que casi nunca ocurrió: el error de `Archivo` otra vez, en el único
        # tipo que se muestra con su texto y que avisa en los tres niveles.
        # "El juez decretó" dice lo que hizo y no qué alcance tuvo. No
        # necesita saber si resuelve el fondo, porque no lo afirma: es la
        # misma disciplina que el título que describe una ubicación y no un
        # hecho, aplicada al único tipo que sí describe un hecho.
        # La duda sigue abierta igual, y la pregunta al abogado también: saber
        # qué es un decreto cambia el DETALLE, el nivel y lo que el producto
        # puede prometer, no solo esta línea.
        "duda": "¿El decreto es una resolución de mero trámite que impulsa el "
                "proceso y no resuelve el fondo? Si lo es, el título afirma "
                "de más.",
        "alternativa": "El juez firmó una resolución de trámite",
        # Único tipo que puede AFIRMAR un hecho, porque el texto lo respalda.
        "traer_texto": True,
    },
    "casillero de audiencias": {
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "recibo": "audiencias",
        "titulo": "Entró al casillero de audiencias",
        # Sin detalle a propósito. Acá decía "no sabemos qué significa
        # exactamente este casillero, por el nombre parece relacionado con
        # audiencias, pero el sistema no dice si hay una fijada...". Cuatro
        # líneas para admitir que no sabemos.
        # Explicar que no entendemos algo no le sirve a nadie: ocupa la
        # pantalla, le pide a la persona que lea un párrafo para quedar donde
        # estaba, y con el largo hace parecer que dice algo. El título nombra
        # la ubicación, que es lo único que la fuente afirma, y eso alcanza.
        # Cuando el abogado conteste qué es este casillero, acá va
        # lo que sepamos. Hasta entonces, nada.
        # (mejora 3): ahora SÍ lleva detalle, y es de dos oraciones sobre lo que el sistema registra, que es
        # lo único verificado. Es señal alta y llega a todos: «audiencias» solo asusta o hace creer que hay una
        # fecha. Qué es el casillero y cómo llega una citación va al abogado y NO se escribe.
        "detalle": "El sistema registra que pasó por este casillero. No dice "
                   "si hay una audiencia fijada ni cuándo.",
        "procedencia": DEDUCCION,
        "evidencia": "CONTRAEJEMPLO: en un expediente con una audiencia "
                     "convocada por decreto para una fecha concreta, ese día "
                     "el sistema registró Oficina Actuaria, Oficios, Mesa De "
                     "Giro, Despacho Del Juez y un Decreto, y ningún "
                     "Casillero De Audiencias. En 111 movimientos no apareció "
                     "nunca. La audiencia vivía en el TEXTO del decreto, no "
                     "en el tipo de movimiento.",
        "revisar": True,
    },
    # La confusión más probable de todo el diccionario, marcada por los
    # abogados. En castellano común "archivo" quiere decir que algo terminó y
    # se guardó, así que la persona lee el título y da la causa por cerrada.
    # Son dos cosas distintas y este movimiento solo registra la primera:
    # - Archivo como OFICINA: por dónde pasó el expediente. Es lo que dice
    # este movimiento, y es un pase de trámite como cualquier otro.
    # - "Archivado" como ESTADO PROCESAL de la causa: si el juicio terminó o
    # quedó suspendido. Este movimiento NO lo dice.
    # El error original del proyecto fue exactamente traducir el pase como si
    # fuera el estado: el título decía "El expediente se archivó".
    "archivo": {
        # Bajó de alta a media, y es consecuencia directa del hallazgo del
        # ruteo. Estaba en ALTA porque la traducción vieja decía "el
        # expediente se archivó", o sea un final de causa, y perderse eso
        # habría sido grave. Cuando se descubrió que era un pase por una
        # oficina se arregló el TEXTO y nadie volvió a mirar el NIVEL que ese
        # texto falso justificaba.
        # Como pase, casi siempre es trámite interno: el caso verificado es el
        # cierre del legajo antes de remitirlo, y esa remisión ya avisa por su
        # cuenta con `otro juzgado (remite)`, que sí es ALTA.
        # El archivado DE VERDAD, el que cierra la causa, se resuelve por
        # decreto y vive en el texto de la resolución, no en el ruteo: es la
        # misma clase de cosa que una audiencia. `Decreto` es
        # ALTA, así que ese caso está cubierto.
        "nivel": MEDIA,
        "titulo": "Pasó por la oficina de Archivo",
        # Nunca en presente: "Está en la oficina de Archivo"
        # se lee como "el expediente está archivado", que es lo que el
        # detalle de esta entrada existe para negar.
        "sin_presente": True,
        # «Para que una causa se archive tiene que haber previamente un decreto del juez solicitando esa
        # acción, que luego se constata cuando el expediente pasa a archivo». El pase lo ejecuta; la orden está en el decreto.
        "detalle": "Es una oficina por la que pasa el expediente, no el estado "
                   "de tu juicio. Una causa se archiva cuando el juez lo ordena "
                   "antes en un decreto, y después el expediente pasa por "
                   "Archivo. Si pasó por acá sin ese decreto, no quiere decir "
                   "que el juicio terminó. Para saberlo, fijate si hubo ese "
                   "decreto o preguntá en el juzgado.",
        "procedencia": VERIFICADO,
        "evidencia": "Apareció el mismo día que la remisión, en el Juzgado de "
                     "Paz, y el expediente siguió en el Letrado cuatro días "
                     "después. O sea: pasó por Archivo y la causa siguió "
                     "viva, que es la prueba de que el pase no es el estado.",
    },
    "otro juzgado (remite)": {
        "nivel": ALTA,
        "recibo": "cambios de juzgado",
        "titulo": "Salió hacia otro juzgado",
        "detalle": "El expediente pasó a otro juzgado. Los movimientos que "
                   "sigan van a aparecer con el nombre del juzgado nuevo.",
        "procedencia": VERIFICADO,
        "evidencia": "Cuatro días después del movimiento, la sede de la serie "
                     "cambia de Jdo.Paz a Jdo.Ldo.",
    },

    # ---------- SEÑAL MEDIA: avisar, sin urgencia ----------
    "notificaciones": {
        # Subió de media a alta, o sea que ahora avisa también en MENOS.
        # El motivo es el plazo. Que se esté notificando algo es la señal de
        # que puede empezar a correr un término, y los plazos son lo único de
        # este expediente que se pierde solo con dejar pasar los días. Quien
        # pidió MENOS avisos es justamente quien menos puede permitirse no
        # enterarse de eso: es la misma asimetría por la que un tipo
        # desconocido avisa en los tres niveles.
        # El sistema NO dice a quién se notifica ni de qué (el campo
        # `vencimiento` viene vacío en los 130 movimientos medidos), así que
        # el detalle no puede afirmarlo y no lo afirma.
        # Este nivel se apoya en una deducción sin confirmar. No sabemos si
        # pasar por la oficina de Notificaciones significa que efectivamente
        # se notificó algo a alguien. Puede ser un paso administrativo que no
        # siempre termina en notificación, y en ese caso la razón para ponerlo
        # en ALTA —el plazo que empieza a correr— se cae, y hay que revisar el
        # nivel Y el texto de `BOT_NIVEL_MENOS`, que ahora las nombra.
        # Es la pregunta destacada de la lista del abogado.
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "recibo": "notificaciones",
        "titulo": "Pasó por la oficina de Notificaciones",
        # Dice lo que el sistema registra y nada sobre lo que puede venir.
        "detalle": "Es la oficina del juzgado que se encarga de las "
                   "notificaciones. El sistema registra que el expediente pasó "
                   "por ahí, pero no qué se notificó ni a quién.",
        "procedencia": DEDUCCION,
    },
    "casillero termino": {
        "nivel": MEDIA,
        "titulo": "Estuvo en el casillero de término",
        "detalle": "Es el casillero donde quedan los expedientes a la espera "
                   "de que venza un plazo. El sistema no indica a quién "
                   "corresponde ese plazo: puede ser para vos, para la otra "
                   "parte o para un organismo. Si tenés abogado, consultale.",
        "procedencia": DEDUCCION,
        "evidencia": "«Término» como sinónimo de plazo es jerga jurídica "
                     "estándar, pero que el expediente ESPERE un plazo es "
                     "deducción.",
    },
    "etec": {
        # En alta, por este motivo. Estaba en MEDIA, o sea que NO le llegaba a quien pidió
        # menos avisos. Lo que ETEC puede ser del lado de la persona es un
        # turno al que hay que ir —una pericia—, la citación llega por la
        # policía, y si no la ubican se pierde el turno. Es la asimetría de la
        # audiencia, y es el mismo argumento que puso `notificaciones` en
        # MENOS: lo que no se puede leer tarde no puede ser el costo de haber
        # pedido menos mensajes.
        # El nivel sube y el texto no cambia todavía, a propósito: ETEC no
        # siempre es pericia, y cuando lo es puede ser para cualquiera de las
        # dos partes, cosa que solo dice el decreto. Decir "puede que te
        # citen" sería inventar de qué lado está la persona (BACKLOG).
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "titulo": "Estuvo con el equipo técnico (ETEC)",
        "recibo": RECIBO_PARECIDOS,
        "detalle": "ETEC es el equipo técnico del Poder Judicial. Que el "
                   "expediente esté ahí suele significar que se pidió o se "
                   "está haciendo un informe, pero el sistema no dice cuál ni "
                   "para qué.",
        "procedencia": CONFIRMADO,
        "evidencia": "La sigla la confirmó el usuario: ETEC es equipo técnico. "
                     "LO QUE SIGUE SIN RESPALDO, y va a la lista del abogado: "
                     "qué hace ese equipo dentro de un expediente. «Informes o "
                     "pericias» sigue siendo deducción.",
        "revisar": True,
    },
    "casillero solicitudes etec": {
        # Subido de nula a alta. En NULA no
        # le llegaba a NADIE, en ningún nivel, y con lo que ahora sabemos de
        # ETEC eso no se sostiene: si este casillero es el paso previo, es la
        # señal más temprana de un turno al que hay que ir.
        # No está confirmado que sea lo mismo que etec, y va igual con el mismo
        # nivel: es la pregunta 11 del abogado, y mientras tanto avisar de más
        # cuesta menos que no avisar. Queda marcado para revisar con su
        # respuesta.
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "titulo": "Estuvo en el casillero de pedidos al equipo técnico",
        "recibo": RECIBO_PARECIDOS,
        # El detalle dice el hecho, que es una ubicación, y no «movimiento administrativo»:
        # explicar que no sabemos no es explicar. NO repite la explicación de ETEC: los dos caen el
        # mismo día y quedan uno debajo del otro.
        "detalle": "Es el casillero donde el juzgado deja los pedidos al equipo técnico.",
        "procedencia": CONFIRMADO,
        "evidencia": "La sigla está confirmada. NO está confirmado si este "
                     "casillero es lo mismo que ETEC o el paso previo; desde el "
                     "16/09/2026 los dos están en ALTA. En 5 días "
                     "con actividad de ETEC aparecen juntos 3 veces; el único "
                     "día con el casillero solo (03/12) es el día anterior al "
                     "único día con ETEC solo (04/12), que es consistente con "
                     "«paso previo» pero es un caso, no evidencia.",
        "revisar": True,
    },
    "mesa de prueba": {
        "nivel": MEDIA,
        "titulo": "Pasó por la Mesa de Prueba",
        "detalle": "Es la oficina que maneja las pruebas del juicio: testigos, "
                   "informes de peritos, documentos. Suele indicar que algo se "
                   "movió en esa etapa, pero el sistema no dice qué.",
        "procedencia": DEDUCCION,
        "revisar": True,
    },
    "mesa parte policial / of. aut. administrativa": {
        "nivel": MEDIA,
        "titulo": "Pasó por la mesa de partes policiales",
        "detalle": "Es la oficina por donde entran los informes de la policía y "
                   "los documentos de oficinas del Estado. Suele indicar que "
                   "llegó un documento de ese tipo.",
        "procedencia": DEDUCCION,
        "revisar": True,
    },

    # ---------- RUIDO: registrar, no avisar ----------
    "mesa de giro": {
        "nivel": NULA,
        "titulo": "Pasó por Mesa de Giro",
        "detalle": "Es por donde pasa el expediente cuando va de una oficina a "
                   "otra dentro del juzgado.",
        "procedencia": MANUAL_ACTUARIOS,
    },
    "despacho del juez": {
        "nivel": NULA,
        "titulo": "Estuvo en el despacho del juez",
        "detalle": "Es donde el expediente queda en manos del juez. Suele venir seguido de una "
                   "resolución en los días siguientes.",
        "procedencia": VERIFICADO,
        "evidencia": "En 14 de 17 apariciones hay un decreto dentro de los "
                     "cinco días (82%).",
    },
    "oficina actuaria": {
        "nivel": NULA,
        "titulo": "Estuvo en la Oficina Actuaria",
        "detalle": "Es la oficina administrativa del juzgado. Ahí se preparan "
                   "los documentos, se comunican las resoluciones del juez y "
                   "se guardan los expedientes.",
        "procedencia": f"{MANUAL_ACTUARIOS}; {LOT_117_122}; {DPEJ_UR}",
    },
    "oficios": {
        "nivel": NULA,
        "titulo": "Pasó por la oficina de Oficios",
        # Los ejemplos («la policía, un banco, un registro») son los del informe; el informe dice que
        # salen del Manual para Actuarios y que, si no están ahí, se sacan. No se verificó contra el Manual
        # (no está en el repo): quedan, para que los mire el abogado.
        "detalle": "Un oficio es una comunicación del juzgado a otra "
                   "institución (la policía, un banco, un registro). El "
                   "sistema no dice si se mandó o se recibió uno.",
        # Qué es un oficio tiene fuente; que "Oficios" sea una oficina propia
        # sigue siendo deducción, y está en el título.
        "procedencia": f"{MANUAL_ACTUARIOS}; {ESTRUCTURA_PJ}; {DEDUCCION}",
    },
    "casillero": {
        "nivel": NULA,
        "titulo": "Pasó por un casillero",
        "detalle": "Es un lugar del juzgado donde se guarda el expediente.",
        "procedencia": MANUAL_ACTUARIOS,
    },
    # --- SIN NIVEL ----------------------------------------------
    # Tipos vistos y todavía sin clasificar. La explicación solo se muestra en
    # la página, al tocar la oficina. Sin nivel avisan en los tres: la regla
    # está escrita en `reglas.avisa`. Clasificar uno es completar su fila con
    # nivel y título, no moverlo a otra estructura.
    "secretaria": {
        "nivel": SIN_NIVEL,
        "detalle": "Es la secretaría de la sede. Por el nombre, probablemente "
                   "es donde se ordenan y preparan los trámites del expediente.",
        "procedencia": DEDUCCION,
    },
    "mesa circula": {
        "nivel": SIN_NIVEL,
        "detalle": "Por el nombre, probablemente es el paso por el que el "
                   "expediente circula entre las oficinas de la sede.",
        "procedencia": DEDUCCION,
    },
    # "Por letra del apellido" era una deducción probablemente falsa: el
    # Manual para Actuarios usa "en la letra" como ubicación del expediente
    # en el sistema (p. 46). Qué quiere decir, no lo sabemos.
    "casillero letra": {
        # Clasificado, y es el único de los dieciséis que se
        # puede bajar hoy. Sin nivel avisaba en los tres, así que clasificar
        # solo cambia algo cuando BAJA, y bajar es la dirección donde
        # equivocarse hace que alguien no se entere. Acá se puede porque el
        # Manual para Actuarios del SECAP dice qué es —una ubicación de guarda
        # en la sede— y no hay nada que la persona pueda hacer con eso.
        "nivel": NULA,
        "titulo": "Estuvo en un casillero del juzgado",
        "detalle": "Es un casillero del juzgado donde se guarda el "
                   "expediente.",
        "procedencia": MANUAL_ACTUARIOS,
    },
    "mesa de entrada": {
        "nivel": SIN_NIVEL,
        "detalle": "Por el nombre, probablemente es donde el juzgado recibe "
                   "los escritos y los documentos que le llegan.",
        "procedencia": DEDUCCION,
    },
    "despacho ministro": {
        "nivel": SIN_NIVEL,
        "detalle": "Lo vimos solo en un expediente en apelación. Por el "
                   "nombre, probablemente el expediente está con uno de los "
                   "ministros, que son los jueces del tribunal.",
        "procedencia": f"{APARICION}; {DEDUCCION}",
    },
    "casillero para archivar": {
        "nivel": SIN_NIVEL,
        "detalle": "Es un casillero de la sede. Por el nombre, probablemente "
                   "el expediente espera ahí para pasar a Archivo. Pasar por "
                   "Archivo no quiere decir que el juicio terminó.",
        "procedencia": DEDUCCION,
    },
    "mesa de acuerdo": {
        "nivel": SIN_NIVEL,
        "detalle": "Lo vimos solo en un expediente en apelación. Por el "
                   "nombre, probablemente es donde los jueces del tribunal se "
                   "reúnen para decidir.",
        "procedencia": f"{APARICION}; {DEDUCCION}",
    },
    "mesa de resena": {
        "nivel": SIN_NIVEL,
        "detalle": "Por el nombre, probablemente es donde se registra un "
                   "resumen del expediente.",
        "procedencia": DEDUCCION,
    },
    # Tenía "ninguna lectura". El Manual para Actuarios
    # habla del "retiro en confianza del expediente, a efectos de su estudio"
    # (p. 27), y el CGP art. 107.2 dice quién lo retira. Que el movimiento sea
    # ese retiro es lo más probable, no está dicho.
    "en confianza": {
        "nivel": SIN_NIVEL,
        # El número cuelga de la hipótesis porque la hipótesis es nuestra
        # Los «hasta tres días
        # hábiles» son del CGP 107.2, el retiro para estudio, verificado en
        # IMPO: «Podrán también ser retirados en la misma forma,
        # para su estudio, por un plazo de hasta tres días hábiles». Pero que
        # ESTE movimiento sea el 107.2 es deducción nuestra —el 107.1 es otro
        # retiro, para expresar agravios, con otro plazo—, así que el «si es
        # para estudiarlo» ata el número a lo que suponemos. Sin eso sería un
        # número cierto atribuido a lo que puede no ser: el error de Archivo.
        # Con su motivo: no se puede
        # suponer que quien usa expe no tiene abogado. «por él» con tilde.
        "detalle": "Probablemente el expediente salió de la oficina en "
                   "préstamo, para que lo estudie un abogado o una persona "
                   "autorizada por él. Si es para estudiarlo, la ley le da hasta "
                   "tres días hábiles para devolverlo.",
        "procedencia": f"{MANUAL_ACTUARIOS}; {CGP_107}; {DEDUCCION}",
    },
    "mesa exhorto": {
        "nivel": SIN_NIVEL,
        "detalle": "Un exhorto es el pedido de un juzgado a otro para que "
                   "haga una diligencia. Por el nombre, probablemente es la "
                   "oficina que tramita esos pedidos.",
        "procedencia": DEDUCCION,
    },
    # La fuente dice qué es el documento, no qué significa que esté en ese
    # casillero: la segunda oración lo separa.
    "casillero cedulon para retirar": {
        # Clasificado, hacia arriba, por lo mismo: un cedulón
        # sin entregar es una comunicación esperando, y los plazos son lo
        # único que se pierde solo con dejar pasar los días. El detalle
        # conserva la salvedad de la fuente: no todo cedulón notifica en
        # persona, y el sistema no dice si hay uno sin entregar.
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "recibo": RECIBO_PARECIDOS,
        "titulo": "Estuvo en el casillero de cedulones para retirar",
        # No todo cedulón notifica en persona: en un desalojo se coloca un
        # "cedulón genérico" en la finca, que "no es un emplazamiento, pues no
        # es personal, sino una simple noticia" (concurso de Alguacil, p. 13).
        # No dice «lo que ordenó el juez»: el CGP dice algo más ancho. El
        # artículo 76 del CGP, leído en IMPO: «Toda actuación judicial, salvo
        # disposición expresa en contrario, debe ser inmediatamente notificada
        # a los interesados». «Actuación judicial» NO es «orden del juez»: por
        # cedulón puede llegar el traslado de un escrito de la otra parte, una
        # vista, una providencia de trámite. No era falso de plano, y afirmaba
        # más precisión que la fuente, y del lado de la persona decía «hay una
        # decisión judicial sobre vos» cuando puede no haberla.
        # CÓMO APARECIÓ, que importa más que el texto: el test que afirmaba que
        # el alguacil era la ÚNICA entrada con una orden atribuida al juez lo
        # tapaba su propio patrón, que buscaba «ordena» y no cubría el pasado
        # (buscar una grafía en vez del hecho). Lo destapó reescribir el
        # alguacil en pasado, no una revisión.
        # PENDIENTE DE REVISIÓN.
        "detalle": "Es el casillero donde quedan los cedulones para retirar. "
                   "Un cedulón es el documento que se deja en un domicilio "
                   "para comunicar algo que pasó en el expediente. El sistema "
                   "no dice para quién es.",
        "procedencia": f"{DPEJ_UR}; {CGP_79}; {CONCURSO_ALGUACIL}; {DEDUCCION}",
    },
    "casillero oficios prontos": {
        "nivel": SIN_NIVEL,
        "detalle": "Un oficio es una comunicación formal del juzgado a otra "
                   "institución. Por el nombre, probablemente hay oficios "
                   "listos para salir.",
        "procedencia": DEDUCCION,
    },
    "mesa de sentencias": {
        "nivel": SIN_NIVEL,
        "detalle": "Lo vimos solo en un expediente en apelación. Por el "
                   "nombre, probablemente es donde se preparan o se registran "
                   "las sentencias. Que pase por acá no dice qué se decidió.",
        "procedencia": f"{APARICION}; {DEDUCCION}",
    },
    "alguacil": {
        # Clasificado, hacia arriba. No cambia nada hoy —sin
        # nivel ya avisaba en los tres— y lo que cambia es que sale de la cola
        # con su motivo escrito: el alguacil ejecuta fuera del juzgado un
        # embargo, un desalojo o una intimación, que es de lo más consecuente
        # que puede aparecer en un expediente. La fuente es el material del
        # concurso del Poder Judicial, no una deducción.
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "recibo": RECIBO_PARECIDOS,
        "titulo": "Estuvo con el alguacil",
        # La intimación no la ordena el juez, y acá decía que sí (leído el art. 132 de la Ley 15.750 en IMPO). Su ordinal
        # 2º le manda al alguacil «ejecutar a pedido de los interesados y sin
        # necesidad de orden judicial, las intimaciones de pago»; el embargo y
        # el desalojo sí son del ordinal 1º, las diligencias que los jueces le
        # encomiendan. Puesta como ejemplo de «lo que ordena el juez», la
        # intimación le decía a la persona que había una decisión judicial
        # detrás, y puede no haberla: es la forma de Archivo —atribuirle a la
        # fuente un hecho que no afirma— en el dato que a quien recibió una
        # intimación le cambia la lectura entera. Revisado el diccionario, es
        # la única entrada que atribuye una orden al juez.
        # PENDIENTE DE REVISIÓN.
        "detalle": "El alguacil es el funcionario que actúa fuera del "
                   "juzgado: hace un embargo o un desalojo que ordenó el "
                   "juez, o va a un domicilio a intimar un pago a pedido de "
                   "una de las partes. El sistema no dice cuál de esas cosas "
                   "pasó en este expediente.",
        # Fuente uruguaya y oficial, la mejor que hay: el
        # material del concurso de Alguacil, con los formularios de cada
        # diligencia. Reemplazó a la RAE, que no tenía marca de Uruguay.
        "procedencia": f"{CONCURSO_ALGUACIL}; {MANUAL_ACTUARIOS}; {LOT_132_136}",
    },
    "distribucion (side)": {
        "nivel": SIN_NIVEL,
        "detalle": "Por el nombre, probablemente es la oficina que reparte "
                   "los expedientes entre los juzgados o las salas.",
        "procedencia": DEDUCCION,
    },
    # Los textos aprobados, literales, con la fuente del PJ al lado. Sin nivel, que es el lado
    # seguro: avisan en los tres. Ninguno habla de un plazo, así que el aviso también los explica.
    "casillero tributos impagos": {
        "nivel": SIN_NIVEL,
        "detalle": _B957_TRIBUTOS,
        "procedencia": f"{TABLA_GIROS} (TIMP); {GIROS_COMUNES}; {APROBADO_B957}",
    },
    # La misma oficina con su sigla de la Tabla Única de Giros: dos grafías, una explicación.
    "timp": {
        "nivel": SIN_NIVEL,
        "detalle": _B957_TRIBUTOS,
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "alde": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente pasó al despacho del juez para que lo mire o resuelva.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "bade": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente volvió del despacho del juez a la oficina.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "cepa": {
        "nivel": SIN_NIVEL,
        "detalle": "Llegó un cedulón (una notificación) para agregar al expediente.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "noti": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente está en notificaciones: hay que avisarle a alguien de una resolución.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "ofac": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente está en la oficina del actuario, que lo tramita dentro del juzgado.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "pres": {
        "nivel": SIN_NIVEL,
        "detalle": "Se presentó un escrito en el expediente.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "remi": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente se mandó a otra oficina judicial.",
        "procedencia": f"{TABLA_GIROS}; {GIROS_COMUNES}; {APROBADO_B957}",
    },
    "servicios inspectivos": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente fue a Servicios Inspectivos, la oficina de la Suprema Corte que controla a los "
                   "juzgados.",
        "procedencia": f"{MANUAL_ORGANIZACION}; {APROBADO_B957}",
    },
    "mesa pasaje a estudio": {
        "nivel": SIN_NIVEL,
        "detalle": "El expediente pasó a estudio: los jueces del tribunal lo leen antes de resolver.",
        "procedencia": f"{PROCESO_TRIBUNALES}; {APROBADO_B957}",
    },
    # El texto aprobado, tal como se propuso, con su fuente. Sin nivel, que es el lado seguro: avisa en los tres.
    # No dice a quién se mandó, porque el tipo no lo dice, y no habla de un plazo, así que el aviso también la explica.
    "remisiones electronicas": {
        "nivel": SIN_NIVEL,
        "detalle": "El juzgado mandó un oficio por vía electrónica, por ejemplo al abogado o a un perito. Un "
                   "oficio es una comunicación del juzgado a otra persona u oficina.",
        "procedencia": f"{CIRCULARES_REMISIONES}; {VADEMECUM_CAU}; confirmado por el responsable (bandeja 27/11/2026 09:03)",
    },
    # ALTA: es el paso
    # previo a una publicación que puede valer como notificación aunque nadie
    # la lea (CGP art. 89). Estaba sin nivel esperando al abogado,
    # y sin nivel ya avisaba en los tres, así que en /menos no cambia nada; lo
    # que suma ALTA es la línea propia en el correo y la marca del recorrido.
    # «puede» y no «suele»: lo medido no alcanza para afirmar una frecuencia (un solo
    # expediente con este casillero en las bases, y los expedientes con edicto medidos sí lo tenían).
    "casillero de edictos": {
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "recibo": "edictos",
        "titulo": "Entró al casillero de edictos",
        "detalle": f"{textos.EDICTO_QUE_ES} Por el nombre, es el casillero donde "
                   "se preparan los edictos del juzgado. Que el expediente pase por acá "
                   "puede significar que se va a publicar un edicto, y una "
                   "publicación puede valer como notificación aunque nadie "
                   "la lea.",
        "procedencia": f"{CGP_89}; {DEDUCCION}; un expediente propio, "
                       "cruzado con la publicación diaria (21/09/2026)",
    },
    "casillero esperando publicaciones": {
        "nivel": SIN_NIVEL,
        "detalle": f"{textos.EDICTO_QUE_ES} Por el nombre, probablemente el "
                   "juzgado espera que se publique un edicto de este expediente. Un edicto puede "
                   "contar como notificación desde su última publicación, "
                   "aunque nadie lo lea.",
        "procedencia": f"{CGP_89}; {DEDUCCION}",
    },
}


# El tiempo verbal, derivado. Cuatro reemplazos al principio de la frase,
# verificados contra las quince entradas que lo tenían escrito: quince de quince,
# sin ninguna excepción. Si alguna vez una no entra en la regla, la función
# devuelve None y quien llama usa el pasado, que es el lado seguro: una ubicación
# en pasado es cierta siempre, y en presente solo el día que está ahí.
_EN_PRESENTE = (("Entró al ", "Está en el "), ("Entró a la ", "Está en la "),
                ("Pasó por ", "Está en "), ("Estuvo ", "Está "))


def titulo_ahora(ficha):
    """La ubicación en presente, o None si no corresponde decirla.

    No corresponde en dos casos, y son distintos:

    1. **El título no describe un lugar.** "El juez decretó" y "Salió hacia
       otro juzgado" son hechos, y la regla no los toca porque sus verbos no
       son de ubicación. Sale solo, sin lista.
    2. **la entrada lo declara** (`sin_presente`). Hoy solo `archivo`: es la
       confusión más probable de todo el diccionario, porque en castellano común "archivo" ya quiere decir que
       algo terminó. "Pasó por la oficina de Archivo" es cierto y deja ver que
       fue un pase; **"Está en la oficina de Archivo" empuja hacia "el
       expediente está archivado"**, que es justo lo que el detalle de esa
       entrada tiene que negar.

    Se declara en la entrada y no en una lista acá: una lista de lo que
    se tapa olvida un caso, y el caso olvidado se escapa. El día que entre otro
    tipo así, quien lo escriba ve el campo al lado del título.
    """
    if (ficha or {}).get("sin_presente"):
        return None
    titulo = (ficha or {}).get("titulo") or ""
    for pasado, presente in _EN_PRESENTE:
        if titulo.startswith(pasado):
            return presente + titulo[len(pasado):]
    return None


# El aviso explica cada oficina de su línea de ubicación, SALVO las cuyo detalle habla de un plazo. Un plazo que no dice de quién es, en un correo que llega sin pedirlo, queda en la página
# (`tests/test_envio.py::test_el_mail_no_explica_lo_que_puede_esperar`). Una oficina nueva cuyo detalle nombre un plazo
# entra acá; lo vigila `tests/test_b758_oficinas_en_el_aviso.py`.
HABLAN_DE_UN_PLAZO = frozenset({"casillero termino", "en confianza"})


def clasificar(tipo):
    """Devuelve la ficha del tipo. Nunca falla: lo desconocido se marca
    como MEDIA para que la persona igual se entere, y se loggea."""
    # SIN TILDES, no solo casefold. El PJ escribe sin ellas, y `casillero
    # término` es la única clave que las tiene: escrito sin tilde caía como
    # tipo desconocido, avisaba en los tres niveles y degradaba MENOS.
    #
    # Es el único de los tres lugares que comparan texto del PJ que HOY se
    # nota, porque un tipo desconocido entra en `tipos_desconocidos` y sale
    # destacado en el resumen diario. Por eso fue el último de la lista.
    clave = _sin_tildes(" ".join((tipo or "").split()).casefold())
    ficha = MOVIMIENTOS.get(clave)
    if ficha and ficha["nivel"] is not SIN_NIVEL:
        return {**ficha, "conocido": True, "clave": clave,
                "nivel_asignado": ficha["nivel"],
                "explicacion": ficha.get("detalle")}
    # Sin nivel asignado, porque no está en la tabla o porque está sin
    # clasificar, se presenta como desconocido: mismo título en el aviso, y
    # sigue contando en `tipos_desconocidos` para el resumen. La explicación
    # viaja aparte y solo la usa la página.
    # (mejora 2): el título dice POR DÓNDE pasó, como los demás días, y no «Novedad». El detalle dice que
    # no tenemos la explicación SOLO si es verdad: un tipo sin nivel pero con explicación la guarda aparte
    # (la usa la página), y decir que falta sería falso.
    tiene_explicacion = bool((ficha or {}).get("detalle"))
    return {
        "nivel": MEDIA,
        "titulo": (f"Pasó por «{' '.join(tipo.split())}»" if (tipo or "").strip()
                   else "Novedad en el expediente"),
        "detalle": "" if tiene_explicacion else textos.OFICINA_SIN_EXPLICACION,
        "conocido": False,
        "revisar": True,
        "clave": clave,
        "nivel_asignado": SIN_NIVEL,
        "explicacion": (ficha or {}).get("detalle"),
    }



# La clave de la oficina de Archivo, para preguntar por ella sin escribir el
# literal en otro lado. Quien pregunta usa `es_archivo`, que pasa por
# `clasificar` y hereda su normalización: preguntar por el texto crudo dejaría
# afuera "ARCHIVO" y "Archivo " sin que nada falle.
ARCHIVO = "archivo"


def es_archivo(tipo):
    """¿Este movimiento es un pase por la oficina de Archivo?

    NO dice que la causa esté archivada, y esa distinción es la más cara del
    diccionario: Archivo es una oficina, el archivado de la causa
    lo resuelve el juez por decreto, y en un caso real el expediente pasó por
    Archivo y siguió vivo en otra sede cuatro días después. Lo que contesta es
    lo único que la fuente afirma: por dónde pasó.
    """
    return clasificar(tipo).get("clave") == ARCHIVO
