"""Diccionario de tipos de movimiento del Poder Judicial (SGJWeb).
El campo `tipo` no dice qué pasó: dice dónde está el expediente. Son oficinas y casilleros, y traducirlo como evento afirma
cosas falsas (un pase por Archivo no es que la causa se archivó). Reglas:
1. El `titulo` describe una ubicación, nunca un hecho.
2. La inferencia va en el `detalle`, marcada como probable.
3. `Decreto` es la excepción: tiene contenido real detrás.
No es exhaustivo (`clasificar` nunca falla: lo desconocido se marca) y las descripciones de las oficinas no las validó un
abogado.
Campos: nivel (ALTA, MEDIA, NULA: si avisa), titulo (en pasado), titulo_ahora (se deriva de `titulo`), detalle, y recibo (solo
en ALTA: la palabra con que `/menos` nombra lo que avisa; hay test).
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
        # El decreto es una resolución de mero trámite que impulsa el proceso y no resuelve el fondo, según una fuente uruguaya;
        # falta que lo confirme un abogado. Por eso el título dice «El juez decretó», sin afirmar su alcance, y no «resolvió
        # algo».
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
        # Lleva dos oraciones sobre lo que el sistema registra, que es lo único verificado: es señal alta y «audiencias» solo
        # asusta o hace creer que hay una fecha. Qué es el casillero lo tiene que contestar un abogado.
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
    # La confusión más probable: «archivo» se lee como causa terminada. Este movimiento solo registra el pase por la oficina de
    # Archivo, no el estado procesal.
    "archivo": {
        # MEDIA y no ALTA: como pase casi siempre es trámite interno, y la remisión ya avisa con `otro juzgado (remite)`. El
        # archivado que cierra la causa sale por decreto, que es ALTA.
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
        # ALTA, así que avisa también en MENOS: una notificación puede hacer correr un plazo. El sistema no dice a quién ni de
        # qué, así que el detalle no lo afirma. Se apoya en una deducción sin confirmar (que pasar por Notificaciones sea
        # notificar), pendiente de un abogado.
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
        # ALTA: ETEC puede ser un turno de pericia al que hay que ir, y eso no puede ser el costo de pedir menos mensajes. El
        # texto no dice que te citen, porque no siempre es pericia ni es para quien lee.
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
        # ALTA: si este casillero es el paso previo a ETEC, es la señal más temprana de un turno. Sin confirmar (pregunta al
        # abogado); mientras tanto, avisar de más cuesta menos.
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
        # Manual para Actuarios del SECAP dice qué es (una ubicación de guarda
        # en la sede) y no hay nada que la persona pueda hacer con eso.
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
        # Los «hasta tres días hábiles» son del retiro para estudio (CGP 107.2, verificado en IMPO). Que este movimiento sea ese
        # retiro es deducción nuestra, por eso el «si es para estudiarlo». No se supone que quien lee no tiene abogado.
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
        # No todo cedulón notifica en persona (el «cedulón genérico» de un desalojo es una noticia). No dice «lo que ordenó el
        # juez»: por el art. 76 del CGP se notifica toda actuación judicial, que no es lo mismo que una orden.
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
        # Clasificado, hacia arriba. No cambia nada hoy (sin
        # nivel ya avisaba en los tres) y lo que cambia es que sale de la cola
        # con su motivo escrito: el alguacil ejecuta fuera del juzgado un
        # embargo, un desalojo o una intimación, que es de lo más consecuente
        # que puede aparecer en un expediente. La fuente es el material del
        # concurso del Poder Judicial, no una deducción.
        "nivel": MEDIA,  # Baja de ALTA; «menos avisos» es solo el decreto y el pase a otro juzgado
        "destacar": True,  # Sigue con su línea propia en el aviso y la página, como cuando era ALTA
        "recibo": RECIBO_PARECIDOS,
        "titulo": "Estuvo con el alguacil",
        # La intimación de pago no requiere orden judicial (art. 132, ord. 2º, de la Ley 15.750), así que no se pone como
        # ejemplo de lo que ordena el juez. El embargo y el desalojo sí (ord. 1º).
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
    """La ubicación en presente, o None: si el título describe un hecho y no un lugar, o si la entrada lo declara con
    `sin_presente` (hoy `archivo`, porque «Está en Archivo» se lee como archivado). Se declara en la entrada y no en una lista
    acá.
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
    """Si el movimiento es un pase por la oficina de Archivo. No dice que la causa esté archivada: eso lo resuelve el juez por
    decreto.
    """
    return clasificar(tipo).get("clave") == ARCHIVO
