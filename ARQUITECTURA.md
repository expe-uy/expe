# Cómo está armado el código

Un mapa para quien llega por primera vez. Dice qué hace cada carpeta, cómo viaja un movimiento de un expediente hasta que le
llega un aviso a una persona, y dónde viven las reglas de privacidad. Lo que no está acá se encuentra con el docstring de cada
módulo, que empieza con dos o tres líneas de qué hace y quién lo usa.

## Los procesos

Son programas separados que comparten una base PostgreSQL (el esquema está en `db/schema.sql`; los cambios, en `db/migraciones/`).
Se hablan sobre todo a través de la base: el worker anota, el sender lee lo anotado. La web también consulta al Poder Judicial cuando alguien pide un alta o abre una resolución.

| Proceso | Carpeta | Qué hace |
|---|---|---|
| Worker | `worker/` | Consulta cada expediente seguido en el servicio del Poder Judicial, decide si hay un movimiento nuevo y lo anota. |
| Sender | `sender/` | Toma lo anotado, arma el aviso y lo manda por el canal de cada persona. |
| Bot | `bot/` + `telegram/` | `bot/` es el núcleo (qué se responde a cada mensaje); `telegram/` lo conecta con Telegram. |
| Web | `web/` | La portada, el alta, la ficha de cada expediente, la página de cada resolución y la baja. |
| Edictos | `archivo_edictos.py`, `tanda_edictos.py`, `consulta_edictos.py` | Baja la publicación diaria de edictos, la guarda y avisa a quien pidió que se vigile un nombre o un expediente. |
| Otros | `inactividad/`, `resumen/`, `vigia.py`, `latido.py` | Aviso de expediente quieto, resumen diario para quien administra, alerta de servidor caído. |

`despliegue/` tiene las unidades de systemd y los scripts para instalarlo en un servidor Linux.

## Cómo viaja un movimiento

1. **El worker lee.** `worker/chequeo.py` toma los expedientes con alguna suscripción activa (uno por número, aunque lo sigan
   muchas personas) y los consulta en el Poder Judicial. El cliente del servicio es `scripts/consulta_expedientes.py` (lo importan `worker/chequeo.py` y el bot); `genexus.py` es el de la Ventanilla Única y los edictos.
2. **Decide.** `worker/reglas.py` compara lo que trajo con lo que ya había: si es un movimiento nuevo, si dispara un aviso y qué
   nivel de aviso es (`scripts/movimientos.py` clasifica el tipo). No toca la base ni la red, para poder probarlo solo.
3. **Anota.** `worker/repositorio.py` guarda el movimiento y pone una fila en la cola `envios` por cada suscripción afectada.
4. **El sender manda.** `sender/envio.py` lee la cola, arma el texto (`textos.py` tiene todo lo que le llega a la persona),
   lo convierte en correo con `sender/html_correo.py` y lo entrega con `sender/transporte.py`. Si el proveedor falla, el envío se
   reintenta sin volver a consultar al Poder Judicial.
5. **La persona abre el enlace.** El aviso trae un enlace con una ficha secreta (token) a `web/app.py`, que muestra qué pasó
   y trae la resolución del Poder Judicial en ese momento. Por Telegram, el mismo aviso sale por `telegram/`.

La primera consulta de un expediente nuevo no avisa: solo guarda lo que ya había.

## Dónde viven las reglas de privacidad

Son las que más importan y están escritas en el código, con su motivo.

- **R1, la carátula no sale del servidor.** Tiene los nombres de las partes. No va en un mensaje ni en el asunto de un correo; solo
  detrás de un enlace con ficha. Se cuida en `textos.py` (qué se arma para cada canal) y en `web/app.py` (quién puede ver la ficha). La
  única excepción, y por qué, está en el README.
- **R2, el texto de las resoluciones no se guarda.** `web/decreto.py` lo trae de la fuente en cada carga y no lo escribe en ningún
  lado (ni base, ni caché, ni log). Por eso `db/schema.sql` no tiene una tabla de resoluciones.
- **R3, el resumen con IA tiene condiciones.** Está decidido y sin construir: el resumen no se guarda, como el texto (R2), y el
  original no se toca. Hoy solo existe el contador de pedidos (`/v/<token>/explicacion`).
- **R4, la consulta a un abogado de datos.** Sobre el criterio para fuentes públicas; no frena nada del código.
- **R5, los datos de ejemplo se inventan enteros.** Nunca se deriva un ejemplo de un dato real cambiándole una parte;
  `scripts/verificar.py --r5` lo escanea en el CI.
- **R6, la base de desarrollo puede tener datos reales.** Lo que habilita algo de prueba exige una base de prueba
  (`bases.es_base_de_prueba`), y nada que salga de la base entra al repositorio (`.gitignore`).
- **R7, de las audiencias entra lo mínimo.** `audiencias_db.py` guarda solo el número del expediente, la fecha y la hora, y solo de
  lo que alguien sigue.
- **R8, los edictos no se indexan por nombre.** `archivo_edictos.py` guarda las publicaciones tal como las publica el Poder Judicial;
  `partes_edictos.py` decide cuándo una coincidencia es una persona y no dos palabras cercanas; `topes.py`, `registro_busquedas.py`
  y `ataques.py` acotan cuánto se puede buscar. Nunca se guarda la asociación entre un nombre y una cuenta fuera de lo que la
  persona misma pidió vigilar.
- **R8, extensión: la consulta del edicto encontrado.** El edicto que aparece por nombre es de un expediente que la persona no
  sigue; la página puede preguntarle al Poder Judicial el juzgado y dónde más se publicó, y bajar el PDF, con los topes de
  `politicas.MAX_PREGUNTAS_EDICTO_HORA` y `MAX_PDF_EDICTO_DIA`. La dirección que se toca es del cliente y no es confiable: todo se
  vuelve a derivar del aviso.
- **Lo que se loguea está acotado.** Una excepción de la base no puede escribir en el log los valores de una fila: hay un solo lugar
  que convierte los errores de la base en clase, código y tabla.

## El resto de la raíz

- `politicas.py`: todos los números que usa más de un proceso (plazos, topes, interruptores), en un solo lugar para que no diverjan.
- `textos.py`: todo el texto que le llega a una persona. Está en la raíz porque lo usan la web, el bot y el sender.
- `bases.py`, `esquema.py`: qué base es de prueba y qué migraciones tiene la base.
- `calendario.py`, `dias.py`, `fechas.py`: días hábiles judiciales y fechas.
- `tests/`: la suite. Cada regla de privacidad tiene al menos un test que falla si se rompe.
- **El banco**: la instalación de prueba, con datos inventados, que corre el mismo código que producción. Lo que tiene distinto se prende con las variables `*_PRUEBA` de `politicas.DIFERENCIAS_PRUEBA`.

## Lo que es difícil de leer

Algunos archivos son largos: `web/app.py` (crear_app, unas 2.300 líneas), `web/alta.py` (el alta, casi 1.000),
`bot/sesion.py` y `textos.py`. Las funciones más largas son `crear_app`, `crear_blueprint` y `resumen/job.py::capacidad`.
