-- Esquema del monitor de expedientes.
-- Referencia: CLAUDE.md sección 9. Las reglas R1 y R2 están materializadas
-- acá, no solo en el código: `expedientes` no tiene `caratula` y no existe
-- tabla de decretos.

create table usuarios (
  id            bigserial primary key,
  alias_seq     int not null default 0,     -- contador de alias, solo sube
  -- La advertencia del límite estructural (sección 5) se dice UNA VEZ por
  -- persona, no una vez por suscripción ni una vez por aviso. Quien ya la
  -- leyó la entendió para todos sus expedientes, y repetida en cada aviso
  -- deja de leerse justo cuando importa.
  --
  -- Por USUARIO y no por destino: es una cosa que la persona ya sabe, y lo
  -- que sabe no depende de por dónde se lo dijimos.
  limite_avisado_at timestamptz,
  -- QUE YA LE AVISAMOS QUE SU BÚSQUEDA DE EDICTOS ESTÁ DEMORADA (migración 020,
  -- 26/09/2026). Vivía en `edictos_seguimientos` y se mudó acá cuando esa tabla
  -- pasó a tener más de una fila por persona: describe un hecho DE LA PERSONA
  -- —una vez por episodio (B180)— y por nombre mandaría tres avisos iguales.
  -- Y va en `usuarios` por la VIDA ÚTIL, no por orden: tiene que sobrevivir a
  -- apagar el seguimiento —si no, apagar y prender devuelve el aviso— y morir
  -- con BORRAR TODO. `usuarios` es la única tabla que ya tiene esa vida sin que
  -- nadie se acuerde de sostenerla.
  edictos_demora_avisada_at timestamptz,
  creado_at     timestamptz not null default now(),
  -- El último día en que la cuenta hizo algo por su cuenta (migración 039): solo la fecha, se pisa, y muere con la fila.
  -- Lo cuenta el parte de la noche (`actividad.py`).
  ultima_actividad_dia date
);

create table destinos (
  id           bigserial primary key,
  usuario_id   bigint not null references usuarios(id) on delete cascade,
  tipo         text not null check (tipo in ('email','telegram')),
  valor        text not null,              -- dirección de mail, o chat_id
  verificado_at timestamptz,               -- email: clic en el link. telegram: /start
  optin_texto  text,                       -- literal del opt-in DEL CANAL, que
                                           -- no es el de la suscripción
  bloqueado_at timestamptz,                -- rebote duro, o bot bloqueado
  ultimo_msg_at timestamptz,               -- último envío. Era la ventana de
                                           -- 24h de Meta; ahora sostiene el
                                           -- límite por chat de Telegram, que
                                           -- el sender aplica en
                                           -- `esperar_turno`. El valor vive en
                                           -- politicas.SEGUNDOS_ENTRE_MENSAJES
  unique (tipo, valor)
);

create table expedientes (
  id                bigserial primary key,
  iue               text unique not null,
  iue_original      text not null,         -- el formato que aceptó el WS
  sede              text,
  estado            text,                  -- último `estado` devuelto por el WS
  estado_avisado_at timestamptz,           -- avisar UNA vez que desapareció
  -- La última consulta que TRAJO ALGO: es la marca "Última consulta" de la
  -- página, el bot y el aviso. YA NO decide la primera corrida (14/09/2026,
  -- sección 14.5), y desde el 18/09/2026 (B47) un fallo no la sella.
  ultimo_chequeo_at timestamptz,
  -- El último intento que falló, y nada más. La cola del worker espera desde
  -- la más nueva de las dos; una consulta buena lo limpia.
  ultimo_fallo_at   timestamptz,
  -- Si ya se cargó el historial: lo sella el alta con lo que consultó, o la
  -- primera corrida del worker. NULO es primera corrida (`chequeo.procesar`).
  -- Campo propio porque decidirlo con `ultimo_chequeo_at` perdía avisos.
  historial_cargado_at timestamptz,
  ultimo_mov_at     date,
  -- Cuántos movimientos devolvió el WS en la última corrida. NO es
  -- `count(*)` de `movimientos`: ahí se colapsan los que comparten hash, o
  -- sea dos pasadas por la misma oficina el mismo día. Este es el número que
  -- la persona puede verificar contra la web del PJ.
  movimientos_totales int,
  origen            text,                  -- la sede DE ORIGEN, distinta de
                                           -- `sede`, que es la actual
  fallos            int not null default 0 -- backoff
  -- SIN caratula: dato sensible, se trae en vivo (R1)
);

create table suscripciones (
  id            bigserial primary key,
  usuario_id    bigint not null references usuarios(id) on delete cascade,
  expediente_id bigint not null references expedientes(id),
  alias         text not null,             -- nunca vacío: si no lo puso
                                           -- la persona, se asigna automático
  nivel         text not null default 'MAS'  -- politicas.NIVEL_INICIAL
                check (nivel in ('MAS','CLAVE','MENOS')),
  activa        bool not null default true,
  optin_at      timestamptz not null default now(),
  optin_texto   text not null,             -- literal, para Meta
  -- LOS EDICTOS DE ESTE EXPEDIENTE (26/09/2026, migración 019). En `true`
  -- porque la decisión es que lleguen solos, avisados en el alta; el
  -- interruptor es lo que hace que eso no sea irreversible ni total. Vive acá
  -- y no en una tabla aparte porque describe un hecho DE ESTA SUSCRIPCIÓN y
  -- muere con ella: darla de baja se lo lleva sin que nadie se acuerde.
  edictos_avisar bool not null default true,
  unique (usuario_id, expediente_id),
  unique (usuario_id, alias)
);

create table movimientos (
  id            bigserial primary key,
  expediente_id bigint not null references expedientes(id),
  fecha         date not null,
  tipo          text not null,
  decreto       text,                      -- solo el NÚMERO, nunca el texto (R2)
  sede          text,
  hash          text not null,
  -- DÓNDE CAE EL MOVIMIENTO DENTRO DE SU DÍA, contando desde el más viejo
  -- (B138, 19/09/2026). El web service no da hora, pero lista de lo más nuevo
  -- a lo más viejo también dentro del día, y manda la respuesta entera en cada
  -- consulta: la posición se vuelve a fijar siempre. Antes el orden lo daba el
  -- `id`, o sea el orden en que insertamos, y eso deja de servir el día que un
  -- día recibe movimientos en DOS consultas: la fila nueva entra con un id más
  -- alto y se ordena mal. `order by fecha, posicion` es el orden en que se lee.
  posicion      int,
  -- LA K-ÉSIMA VEZ QUE LA MISMA OFICINA APARECE ESE DÍA, desde la más vieja.
  -- Entra al `hash` SOLO desde la segunda, así que ningún hash guardado
  -- cambió y no hubo migración de hashes: lo único que entra nuevo es la fila
  -- que antes se perdía contra el unique (sección 5).
  ocurrencia    int not null default 1,
  visto_at      timestamptz not null default now(),
  historico     bool not null default false,  -- vino en la primera corrida
                                              -- del expediente: se registra
                                              -- para comparar, nunca se avisa
  unique (expediente_id, hash)
);

-- Cola de trabajo del diccionario (sección 5). Agregado por tipo a propósito:
-- sin filas por aparición y sin vínculo a expedientes concretos. Para
-- clasificar vocabulario no hace falta saber en qué expediente de quién
-- apareció, y así la tabla no acumula rastro de casos.
create table tipos_desconocidos (
  tipo                  text primary key,
  veces                 int not null default 1,
  primera_vez           timestamptz not null default now(),
  ultima_vez            timestamptz not null default now(),
  expedientes_distintos int not null default 1
);

create table envios (
  id             bigserial primary key,
  suscripcion_id bigint not null references suscripciones(id) on delete cascade,
  -- CASCADE, igual que `suscripcion_id`. Sin esto `BORRAR TODO` falla con
  -- ForeignKeyViolation: el borrado del usuario cascadea a `destinos` y
  -- encuentra envíos todavía apuntando. Un envío sin destino no significa
  -- nada, así que se va con él.
  destino_id     bigint not null references destinos(id) on delete cascade,
  fecha_lote     date not null,
  motivo         text not null default 'movimiento'
                 check (motivo in ('movimiento','desaparicion','reserva',
                                   'inactividad','renovacion','bienvenida',
                                   'borrar','edictos_ya_estabas')),
  estado         text not null default 'pendiente'
                 check (estado in ('pendiente','enviando','enviado',
                                   'reintentar','fallido','descartado')),
  intentos       int not null default 0,
  proximo_intento_at timestamptz,          -- cuándo vuelve a la cola
  proveedor_id   text,                     -- wa message id o id del proveedor
  error          text,
  -- Cuándo se encoló y cuándo lo aceptó el proveedor (migración 043). `enviado_at` queda nulo en lo que no llegó a `enviado`.
  creado_at      timestamptz not null default now(),
  enviado_at     timestamptz
  -- El tope de un mensaje por día por canal NO es un unique de tabla sino un
  -- índice parcial, más abajo: `renovacion` tiene que quedar exento porque es
  -- un reemplazo de link que la persona pidió, no un aviso que mandamos.
);

create table tokens (
  token          text primary key,
  suscripcion_id bigint not null references suscripciones(id) on delete cascade,
  envio_id       bigint references envios(id) on delete set null,
  -- `borrar` (B148, migración 014): el enlace del correo que confirma borrar
  -- todo. VENCE y es de un solo uso, al revés que la baja.
  tipo           text not null check (tipo in ('vista','seguir','baja','borrar')),
  vence_at       timestamptz,               -- null = no vence (baja)
  usado_at       timestamptz,               -- vista: métrica. seguir: candado
  creado_at      timestamptz not null default now()
);

create table altas_pendientes (      -- alta web, antes de verificar
  token      text primary key,
  email      text not null,
  -- QUÉ SE PIDIÓ: un expediente, O un nombre para buscar en los edictos
  -- (migración 023). UNA SOLA TABLA Y NO DOS, porque el hecho es uno —un alta
  -- pedida por web esperando que se verifique el correo— y dos tablas serían
  -- dos barridos, dos plazos y dos clases de token para lo mismo (14.4).
  iue        text,
  apellidos  text,
  nombres    text,
  creado_at  timestamptz not null default now(),
  vence_at   timestamptz not null,
  -- B607 (migración 035): cuándo se USÓ el enlace. La fila usada se queda sin datos personales (correo, número, nombre en blanco) y solo
  -- recuerda que ya se confirmó, para decir «ya quedó hecho» en vez de «venció». El barrido por `vence_at` la borra.
  usado_at   timestamptz,
  -- EXACTAMENTE UNA DE LAS DOS FORMAS: sin esto la tabla admite una fila con
  -- las dos cosas, o con ninguna, y el que la lea después tiene que adivinar
  -- qué alta es (14.6: lo que no se puede usar no está).
  constraint altas_pendientes_forma_check
    check ((iue is not null and apellidos is null and nombres is null)
           or (iue is null and apellidos is not null and nombres is not null))
  -- A propósito NO hay usuario ni destino todavía. Si el alta escribiera en
  -- `usuarios` y `destinos` antes de verificar, cualquiera podría ocupar la
  -- casilla de otro: la víctima quedaría con un usuario creado por un tercero
  -- y no podría darse de alta después. Acá lo peor que consigue un atacante es
  -- un mail de verificación que nadie confirma.
  --
  -- ESTAS FILAS SE BORRAN AL VENCER, con barrido en `mantenimiento.py`.
  -- El plazo y la gracia viven en `politicas.py` y no se repiten acá: un
  -- número copiado en un comentario es un número que deja de ser cierto
  -- cuando alguien toca el otro, y nadie ve el error. Este comentario decía
  -- "4 horas" mientras el código aplicaba 48 más 24 de gracia.
  -- Guardan direcciones y expedientes de gente que no es usuaria de nada:
  -- sin el barrido, esta tabla termina siendo el rastro que el resto del
  -- sistema evita construir.
);

create table conversaciones (      -- estado del bot entre mensajes
  usuario_id      bigint primary key references usuarios(id) on delete cascade,
  iue_pendiente   text,                  -- esperando SI/NO para darlo de alta
  -- Confirmación pendiente de una acción destructiva. Una sola por vez, por
  -- construcción: armar una borra la otra.
  confirmacion    text check (confirmacion in ('borrar','baja')),
  confirmacion_id bigint,                -- la suscripción, cuando aplica
  eligiendo       text,                  -- comando esperando que la persona
                                         -- elija sobre cuál actuar. Los
                                         -- botones llevan `<COMANDO>:<id>`,
                                         -- o sea que elegir es lo mismo que
                                         -- haberlo escrito con el número
  eligiendo_id    bigint,                -- la suscripción que ya eligió, si
                                         -- el comando pide las dos cosas:
                                         -- NOMBRE necesita CUÁL y QUÉ nombre,
                                         -- y se piden de a una
  eligiendo_arg   text,                  -- el argumento que traía ese comando.
                                         -- NOMBRE llega con la palabra nueva
                                         -- y el botón solo puede devolver la
                                         -- suscripción, así que la palabra
                                         -- espera acá
  confirmacion_at timestamptz,           -- VENCE, contra el reloj y en
                                         -- `bot/sesion.confirmacion_vigente`;
                                         -- el plazo está en politicas.
                                         -- Una confirmación vieja no
                                         -- es una confirmación: si no vence,
                                         -- un BORRAR TODO de hace un mes
                                         -- sigue armado y el segundo intento
                                         -- borra sin preguntar.
  actualizado_at  timestamptz not null default now(),
  -- Respuestas que no contestaron la pregunta abierta. A la segunda se deja
  -- de preguntar (`bot/sesion._respuesta_invalida`); `guardar_estado` la
  -- vuelve a cero. Existe en bases viejas por db/migraciones/004.
  intentos        int not null default 0
);

-- EL SEGUIMIENTO DE EDICTOS, EN TABLAS PROPIAS (14/09/2026). No usa `envios`
-- ni `tokens`, que cuelgan de una suscripción: un error en edictos no puede
-- frenar los avisos de expedientes (sección 10). Todo cuelga del usuario con
-- cascada, así que BORRAR TODO lo alcanza; lo sostiene
-- `test_borrar_todo_borra_de_verdad`.
-- EL SEGUIMIENTO: el nombre que la persona declaró para sí misma (R8). SE BORRA
-- LA FILA AL APAGARLO. En dos campos, apellidos y nombres, porque la regla de
-- coincidencia es "todos los apellidos y el primer nombre" (14/09/2026).
create table edictos_seguimientos (
  -- UNA CUENTA PUEDE DECLARAR MÁS DE UN NOMBRE (migración 020, 26/09/2026):
  -- `usuario_id` era la clave primaria, o sea una fila por persona, y todos los
  -- modelos que quedan necesitan más de uno. La unicidad se movió al nombre.
  id                        bigserial primary key,
  usuario_id                bigint not null references usuarios(id) on delete cascade,
  apellidos                 text not null,
  nombres                   text not null,
  activado_at               timestamptz not null default now(),
  -- UN SOLO RASTREO HACIA ATRÁS POR USUARIO (R8, medida 1): pedido y hecho.
  rastreo_pedido_at         timestamptz,
  rastreo_hecho_at          timestamptz,
  -- CON UN NOMBRE CAMBIADO DESPUÉS DEL RASTREO, o activado con el rastreo ya
  -- usado, solo se miran las publicaciones de esta fecha en adelante (R8,
  -- medida 1). Es fecha y no número de publicación: al cambiar el nombre todavía
  -- no se sabe el número de la próxima, y el archivo se pide por fecha. Nulo:
  -- la ventana entera.
  nombre_desde              date,
  -- La tanda: el número de la última publicación comparada, y los días que no se
  -- pudieron leer y se vuelven a mirar cuando se lean. Fechas, sin nada del día.
  ultima_publicacion_leida  int,
  dias_por_releer           date[] not null default '{}',
  -- CUÁNDO SE BUSCÓ POR ÚLTIMA VEZ (migración 046): lo pone cada tanda, haya o no publicación nueva. Solo la hora, sin el resultado.
  revisado_at               timestamptz,
  -- EL NOMBRE PRECISADO (migración 048): los confirma la persona desde un edicto suyo; los que dicen otro no se avisan.
  segundo_nombre            text,
  segundo_apellido          text,
  -- UNA BÚSQUEDA PEDIDA SIN DEJAR SEGUIMIENTO ACTIVO (B179, 20/09/2026). El
  -- comando de buscar y el de seguir se reparten el único rastreo hacia atrás
  -- que tiene cada persona (R8, medida 1), así que los dos entran por acá y lo
  -- que los distingue es esta marca: con ella prendida, la tanda resuelve el
  -- rastreo y NO MIRA HACIA ADELANTE, así que nunca sale un aviso 'nuevo'.
  --
  -- Y LA FILA NO SE BORRA AL RESOLVERSE, aunque la primera versión de esto
  -- decía que sí: la página del resultado vuelve a buscar el nombre declarado
  -- dentro de la publicación, así que sin la fila el enlace que acabamos de
  -- mandar no muestra nada. El nombre vive lo mismo que el de un seguimiento,
  -- y se va con BORRAR TODO o al apagar.
  solo_busqueda             boolean not null default false,
  -- LA PREGUNTA ANUAL (migración 045): cuándo dijo que sí, cuántas preguntas van, cuándo salió la última, cuándo se intentó y el código del enlace.
  confirmado_at             timestamptz,
  preguntas                 smallint not null default 0,
  preguntado_at             timestamptz,
  intento_at                timestamptz,
  confirmar_token           text,
  -- QUE EL AVISO DE DEMORA SALGA UNA VEZ POR EPISODIO (B180 (b), 20/09/2026).
  -- Sin esto la tanda lo mandaría todas las noches mientras el archivo esté a
  -- medias, que es acoso y además enseña a ignorarlo. Se borra con el
  -- seguimiento, igual que el nombre.
  -- `demora_avisada_at` se fue a `usuarios` con la 020: es de la persona.
  -- EL ALIAS DE ESTE NOMBRE (migración 027, B269 etapa 5): con dos nombres
  -- buscados, el aviso no puede decir cuál es —el nombre no viaja, R1— así que
  -- lo nombra por el alias, igual que un expediente. **Se pide en el alta**, y
  -- por eso no hay contador: `usuarios.alias_seq` es el de los expedientes, y
  -- compartirlo diría «expediente 3» de un nombre y les saltearía números a
  -- ellos (14.5).
  alias                     text not null,
  constraint edictos_seguimientos_nombre_unico unique (usuario_id, apellidos, nombres),
  constraint edictos_seguimientos_alias_unico unique (usuario_id, alias)
);
create unique index edictos_seguimientos_confirmar_token on edictos_seguimientos (confirmar_token);

-- LOS CAMBIOS DE NOMBRE, CONTADOS SIN EL NOMBRE (R8, medida 3). No se borran al
-- apagar el seguimiento, porque apagar y prender sería la forma de saltar el
-- tope; sí con BORRAR TODO, por la cascada del usuario.
create table edictos_cambios_nombre (
  id          bigserial primary key,
  usuario_id  bigint not null references usuarios(id) on delete cascade,
  cambiado_at timestamptz not null default now()
);

-- LOS NOMBRES QUE LA CUENTA DEJÓ DE BUSCAR, SIN EL NOMBRE (R8, medida 3). Dejar de
-- buscar uno y anotar otro es cambiar el nombre por otro camino: la fila espera
-- hasta que la cuenta anote un nombre, y ahí se consume y cuenta como un cambio
-- en `edictos_cambios_nombre`. Una fila es una baja pendiente de cobrar.
create table edictos_bajas_nombre (
  usuario_id  bigint not null references usuarios(id) on delete cascade,
  borrado_at  timestamptz not null default now()
);

-- LOS CÓDIGOS DE UN SOLO USO DEL «INICIAR» DE TELEGRAM (migración 041, B1027). La web valida el pedido y deja un código; el bot lo canjea una vez.
-- `dato` es la IUE o el nombre ya validado y nada más. Vence a los 15 minutos; se borra al canjearla y la limpieza horaria borra la de más de 15: ninguna vive más de 75 minutos
-- (R8: no se acumula una lista de nombres).
create table codigos_inicio (
  codigo     text primary key,
  tipo       text not null check (tipo in ('expediente', 'edictos')),
  dato       text not null,
  creado_at  timestamptz not null default now()
);

-- EL RASTREO HACIA ATRÁS YA USADO, SIN EL NOMBRE (R8, medida 1). Sobrevive a
-- apagar el seguimiento, igual que los cambios de nombre: si se borrara con el
-- seguimiento, apagar y prender daría otra búsqueda hacia atrás. Se borra con
-- BORRAR TODO, por la cascada del usuario.
-- LAS BÚSQUEDAS HACIA ATRÁS, CON SU FECHA Y SIN EL NOMBRE (migración 021,
-- 26/09/2026). Una fila por búsqueda: el usuario y cuándo, nada más. Es la misma
-- forma que `edictos_cambios_nombre`, y por el mismo motivo (R8, medida 3):
-- guardar los nombres probados armaría la lista de nombres de terceros que
-- alguien buscó. Sostiene la ventana deslizante de la tabla B, y la EDAD de la
-- cuenta sale de `min(hecha_at)`: no se guarda aparte porque sería el mismo dato
-- dos veces (14.4). Se va con BORRAR TODO por la cascada; sobrevive a apagar el
-- seguimiento y a cambiar el nombre, porque si no apagar y prender saltearía el
-- límite (R8, la asimetría).
create table edictos_busquedas (
  id         bigserial primary key,
  usuario_id bigint not null references usuarios(id) on delete cascade,
  hecha_at   timestamptz not null default now()
);

create index edictos_busquedas_usuario on edictos_busquedas (usuario_id, hecha_at);

-- LO QUE DICE EL PODER JUDICIAL DE CADA EDICTO, PRECALCULADO (B383-d, migración
-- 029). La clave es el edicto: NINGUNA columna ni clave foránea apunta a una
-- persona, a un aviso ni a un token (R8), y `datos` no lleva el texto del
-- decreto (R2) ni la dirección del PDF, que es una credencial.
create table edictos_pj (
  publicacion    int not null,
  edicto         int not null,
  pregunta       text not null check (pregunta in ('juzgado', 'medios')),
  iue            text not null,
  estado         text not null
                 check (estado in ('consultando', 'ok', 'sin_datos', 'error')),
  datos          jsonb,
  intentos       int not null default 0,
  actualizado_at timestamptz not null default now(),
  primary key (publicacion, edicto, pregunta)
);

create index edictos_pj_estado on edictos_pj (estado, actualizado_at);

-- EL ESTADO DE CADA FUENTE DEL PODER JUDICIAL Y SUS EPISODIOS DE CAÍDA (B463, migración 030). Ninguna
-- columna guarda nada de nadie: una fuente, un tipo y unas horas (R5, R8).
create table pj_fuentes (
  fuente           text primary key
                   check (fuente in ('expedientes', 'decreto', 'edictos')),
  fallas_seguidas  int not null default 0,
  primera_falla_at timestamptz,
  ultima_falla_at  timestamptz,
  ultimo_tipo      text check (ultimo_tipo in ('mantenimiento', 'error', 'sin_respuesta')),
  ultimo_ok_at     timestamptz,
  ultima_prueba_at timestamptz
);

create table pj_episodios (
  id                bigserial primary key,
  fuente            text not null check (fuente in ('expedientes', 'decreto', 'edictos')),
  tipo              text not null check (tipo in ('mantenimiento', 'error', 'sin_respuesta')),
  inicio            timestamptz not null,
  fin               timestamptz,
  avisado_at        timestamptz,
  vuelta_avisada_at timestamptz,
  recordado_at      timestamptz
);

create unique index pj_episodios_abierto on pj_episodios (fuente) where fin is null;

-- EL TOKEN DE CUENTA (B27, migración 031): la credencial de la página que lista los expedientes de quien entra por
-- correo. Vence, y se va con la cuenta. No guarda nada de nadie: solo de quién es y hasta cuándo.
create table tokens_cuenta (
  token      text primary key,
  usuario_id bigint not null references usuarios(id) on delete cascade,
  vence_at   timestamptz not null,
  usado_at   timestamptz,
  creado_at  timestamptz not null default now(),
  usado_antes_at timestamptz  -- LA VISITA ANTERIOR (migración 047): la cuenta la muestra al pie. Solo la hora, ni quién ni desde dónde.
);

create index tokens_cuenta_usuario on tokens_cuenta (usuario_id);

-- EL ENLACE PARA COMPARTIR (migración 050): solo mirar. Aparte de `tokens_cuenta` para que ninguna ruta que cambia algo lo reconozca.
create table tokens_compartir (
  token      text primary key,
  usuario_id bigint not null unique references usuarios(id) on delete cascade,
  creado_at  timestamptz not null default now()
);

-- ACÁ VIVÍA `edictos_rastreos_usados`, LA CASA VIEJA DEL CUPO, y se descartó
-- con la migración 026 (16/10/2026, decisión del responsable del 07/10). El
-- cupo lo cuenta `edictos_busquedas` desde el 27/09/2026 (B284), y la tabla
-- quedó diez días sin un solo lector ni escritor. **La fila que tenía NO se
-- traspasó**, así que esa cuenta recuperó su búsqueda hacia atrás: era una
-- sola, de una cuenta del responsable, y él lo decidió sabiéndolo.
--
-- EL HALLAZGO QUE ESTO NO BORRA (`CLAUDE.md` 14.4): el cupo **se reseteó solo**
-- el 27/09/2026 para quien ya lo había usado, porque un límite cambió de casa
-- sin traer lo que contaba. Lo que se fue es la tabla; la forma queda escrita.

-- EL ARCHIVO DE PUBLICACIONES DE EDICTOS, día por día (R8, decisión 2). Solo la
-- fecha, qué contestó el Poder Judicial, el número de publicación y el tamaño:
-- el PDF va a disco tal como se publica, y el texto no se guarda nunca.
create table edictos_dias (
  fecha          date primary key,
  estado         text not null
                 check (estado in ('sin_publicacion', 'leida', 'no_leida')),
  numero         int,
  bytes          int,
  intentos       int not null default 0,
  actualizado_at timestamptz not null default now(),
  check ((estado = 'leida') = (bytes is not null))
);

-- EL LLENADO INICIAL, ANOTADO (R8, decisión 2): es lo más parecido a un scraper
-- que hace el sistema, así que queda cuándo se hizo, qué fechas cubrió y qué dio.
create table edictos_llenados (
  id              bigserial primary key,
  hecho_at        timestamptz not null default now(),
  desde           date not null,
  hasta           date not null,
  numero_desde    int,                      -- el rango de números que quedó
  numero_hasta    int,                      -- leído; nulos si no se leyó ninguna
  leidas          int not null,
  sin_publicacion int not null,
  no_leidas       int not null
);

create table edictos_avisos (
  id                 bigserial primary key,
  usuario_id         bigint not null references usuarios(id) on delete cascade,
  destino_id         bigint not null references destinos(id) on delete cascade,
  -- DE QUÉ EXPEDIENTE ES ESTE AVISO (26/09/2026, migración 019), para poder
  -- apagar los edictos por expediente. NULLABLE A PROPÓSITO: los avisos de una
  -- búsqueda POR NOMBRE no son de ningún expediente, y ahí `null` es el dato
  -- correcto (14.6: lo que no se puede usar no está). `cascade` como las otras
  -- dos: un aviso de un expediente que ya no se sigue no significa nada.
  suscripcion_id     bigint references suscripciones(id) on delete cascade,
  -- DE QUÉ NOMBRE BUSCADO ES ESTE AVISO (migración 027, B269 etapa 5). Es la
  -- otra mitad de `suscripcion_id`: con dos nombres por cuenta, la página del
  -- resultado tiene que saber **cuál** buscar adentro de la publicación, y
  -- borrar un nombre tiene que llevarse SUS enlaces y no los del otro (R8).
  -- NULLABLE A PROPÓSITO, igual que el otro: los avisos por IUE no son de
  -- ningún nombre, y los de un nombre que ya se borró tampoco (14.6).
  -- `cascade`: borrar la fila del nombre se lleva sus avisos, que es lo que
  -- hace que «dejar de buscar» cumpla lo que su texto dice.
  -- LA RESTRICCIÓN VA NOMBRADA, y eso no es prolijidad: `APLICADA` de la 027
  -- pregunta por ella por nombre, y sin nombrarla acá Postgres le pone
  -- `edictos_avisos_seguimiento_id_fkey` —otro nombre— así que una base creada
  -- desde este archivo diría que la migración no está aplicada.
  seguimiento_id     bigint constraint edictos_avisos_seguimiento_fkey
                     references edictos_seguimientos(id) on delete cascade,
  -- 'demora': todavía no pudimos hacer la búsqueda hacia atrás, y se lo
  -- decimos en vez de dejarla esperando (B180 (b), 20/09/2026). No leyó
  -- ninguna publicación, así que el rango y las fechas van en null: lo que no
  -- se puede usar no está (14.6).
  -- 'tope': hoy la búsqueda no entró en el día (B274, migración 017). Es
  -- otro estado que 'demora': ahí falta material y no se puede decir
  -- cuándo; acá está todo y se puede decir exactamente cuándo, que es
  -- mañana y sin volver a pedir nada (14.5).
  motivo             text not null check (motivo in ('rastreo', 'nuevo', 'demora', 'tope')),
  -- EL RANGO DE PUBLICACIONES LEÍDAS, por su número correlativo.
  publicacion_desde  int,
  publicacion_hasta  int,
  -- LAS PUBLICACIONES DONDE HUBO COINCIDENCIA, POR SU NÚMERO, Y NADA MÁS (R8,
  -- extensión, 14/09/2026): ni el nombre, ni la IUE, ni qué entrada. Dicen qué
  -- archivo abre la página: releer el rango es leer los nombres de miles de
  -- terceros en cada apertura, aunque sea de disco. El aviso existe solo si hubo coincidencia, así
  -- que el número agrega qué día, no si la hubo.
  publicaciones      int[] not null,
  -- LA FECHA DE CADA UNA, EN EL MISMO ORDEN (15/09/2026). ES EL MISMO DATO QUE
  -- EL NÚMERO, ESCRITO DE OTRA FORMA: número y fecha de publicación van uno a
  -- uno, así que no dice nada nuevo de la persona ni de la coincidencia. Hace
  -- falta porque la rotación borra de `edictos_dias` la fila que los une, y sin
  -- la fecha la página no puede pedir en vivo una publicación que ya salió del
  -- archivo con el enlace todavía vigente (R8, extensión).
  fechas             date[] not null default '{}',
  -- LA PÁGINA DE CADA COINCIDENCIA, DONDE EMPIEZA Y DONDE TERMINA, EN EL MISMO
  -- ORDEN (18/09/2026, B128, decidido por el responsable). Solo la página: ni el
  -- desplazamiento dentro de ella, ni el texto, ni qué entrada. NO AGREGA
  -- INFORMACIÓN, AGREGA VELOCIDAD: la página del resultado extraía las 213
  -- páginas de cada publicación para encontrar una o dos. EL ARGUMENTO EN
  -- CONTRA, que queda escrito: ante una filtración de la base, la página abarata
  -- la explotación. No cambia qué se puede saber, sí cuánto cuesta saberlo (R8).
  -- Nulas en un aviso anterior; un elemento nulo, no se pudo ubicar: en los dos
  -- casos la página lee la publicación entera.
  paginas_desde      int[],
  paginas_hasta      int[],
  -- Y LA LÍNEA DEL PRECOMPUTADO DE CADA COINCIDENCIA, CON SU HUELLA (B307,
  -- 03/10/2026). Misma clase de dato que la página —una posición en un
  -- documento público, sin ningún nombre— y lo que agrega es que **leer no
  -- toca ni una entrada de un tercero**: con la página hay que extraer las dos
  -- páginas enteras, y recorrer el precomputado hasta una posición parsea las
  -- ~480 anteriores. Medido en el servidor con 50 coincidencias: 6,71 s por
  -- página, 0,018 s por línea.
  --
  -- LA HUELLA ES LO QUE LO VUELVE SEGURO: una regeneración del `.pre` corre las
  -- líneas, y una línea corrida no muestra una versión vieja de la misma
  -- entrada sino **la de otra persona**. Es un hash de (número de edicto, IUE)
  -- —un hash y no el par, porque la IUE al lado de un nombre declarado es lo
  -- que R8, extensión marca «NO»— y al leer se verifica: si no coincide, se cae
  -- a la lectura por página, que es la de hoy, y eso se cuenta en el resumen.
  --
  -- Y DE ACÁ SALE EL NÚMERO DE B308 SIN NINGUNA COLUMNA PARA CONTAR: dos
  -- coincidencias del mismo edicto comparten su huella, así que «cuántos
  -- edictos» son las huellas distintas del aviso.
  lineas             int[],
  huellas            text[],
  -- LO QUE CUBRIÓ LA LECTURA: de qué fecha a qué fecha, y los días que no se
  -- pudieron leer. El mensaje de fin de rastreo lo dice (R8, decisión 2).
  fecha_desde        date,
  fecha_hasta        date,
  dias_sin_leer      date[] not null default '{}',
  -- CUÁNTAS PUBLICACIONES SE LEYERON (15/09/2026, BACKLOG B83). El mensaje de
  -- fin de rastreo lo dice, y NO se puede derivar del rango de números: entre
  -- `publicacion_desde` y `publicacion_hasta` puede haber días que no se
  -- pudieron leer, así que restar los extremos diría de más.
  -- Es nullable a propósito: `null` es un aviso anterior a esta columna, y ahí
  -- el mensaje sale sin el número en vez de inventar un cero.
  publicaciones_leidas int,
  estado             text not null default 'pendiente'
                     check (estado in ('pendiente','enviando','enviado',
                                       'reintentar','fallido')),
  -- CUÁNTAS VECES SE VOLVIÓ A MANDAR EL ENLACE (B266, 24/09/2026, migración
  -- 016). Volver el estado a 'pendiente' alcanza para que el sender lo despache
  -- de nuevo con un token nuevo; esta cuenta es para que el MENSAJE sea el del
  -- reenvío y no el de una búsqueda que terminó hace una semana (14.5), y para
  -- acotar cuántos salen (`politicas.MAX_REENVIOS_ENLACE_EDICTOS`).
  reenvios           int not null default 0,
  intentos           int not null default 0,
  proximo_intento_at timestamptz,
  proveedor_id       text,
  error              text,
  creado_at          timestamptz not null default now(),
  check (publicacion_desde <= publicacion_hasta),
  check (cardinality(fechas) = cardinality(publicaciones)),
  constraint edictos_avisos_paginas_check
    check ((paginas_desde is null and paginas_hasta is null)
           or (cardinality(paginas_desde) = cardinality(publicaciones)
               and cardinality(paginas_hasta) = cardinality(publicaciones))),
  -- UNO A UNO CON `publicaciones`, igual que las páginas: una lista más corta
  -- que la otra deja al que lea emparejando por posición contra un arreglo de
  -- otro largo, que es un dato mal atribuido sin que nada falle.
  constraint edictos_avisos_lineas_check
    check ((lineas is null and huellas is null)
           or (cardinality(lineas) = cardinality(publicaciones)
               and cardinality(huellas) = cardinality(publicaciones))),
  check (fecha_desde <= fecha_hasta),
  -- UN RASTREO SIN COINCIDENCIAS TAMBIÉN ES UN AVISO: el mensaje de fin sale
  -- igual, sin enlace. Un aviso "nuevo" existe solo si hubo coincidencia.
  constraint edictos_avisos_rango_check
    check ((motivo in ('rastreo', 'demora', 'tope') or cardinality(publicaciones) >= 1)
           and publicacion_desde <= all (publicaciones)
           and publicacion_hasta >= all (publicaciones)),
  -- Y UNA DEMORA NO PUEDE TRAER NADA DE UNA LECTURA QUE NO HUBO: con un rango
  -- adentro se mostraría como un rastreo hecho.
  constraint edictos_avisos_demora_check
    check (motivo not in ('demora', 'tope')
           or (publicacion_desde is null and publicacion_hasta is null
               and fecha_desde is null and fecha_hasta is null
               and cardinality(publicaciones) = 0))
);

-- ---------------------------------------------------------------------------
-- BUSCAR EDICTOS POR IUE, ADEMÁS DE POR NOMBRE (B269, 25/09/2026).
--
-- POR QUÉ UNA TABLA Y NO UNA COLUMNA EN `edictos_seguimientos`: esa tiene
-- `usuario_id` como clave primaria, o sea una fila por persona, y acá van hasta
-- `politicas.MAX_IUES_EDICTOS` por cuenta.
--
-- Y NO ES LO QUE R8 PROHÍBE, que es la pregunta obligatoria antes de guardar
-- cualquier cosa de edictos: lo prohibido es la asociación entre un nombre y un
-- expediente que armamos NOSOTROS al encontrar un edicto. Acá la IUE la declara
-- la propia persona, igual que al dar de alta un expediente, y sin un número
-- dado no hay búsqueda posible sobre lo guardado.
-- `edictos_iues` SE DESCARTÓ EL 05/10/2026 (migración 022, B269 etapa 5). La
-- fuente de las IUE que se miran es `suscripciones` con `edictos_avisar`, o sea
-- los expedientes que la persona ya sigue, así que la tabla no tuvo nunca un
-- lector ni un escritor. Con ella murió el tope de 3 IUE aparte: la unidad es
-- el expediente, y el tope ES el de expedientes.
--
-- SE REVIERTE con `db/migraciones/espera/018_edictos_por_iue.py`, que es
-- idempotente y la crea de nuevo con su trigger.

create table edictos_tokens (
  token      text primary key,
  usuario_id bigint not null references usuarios(id) on delete cascade,
  aviso_id   bigint not null references edictos_avisos(id) on delete cascade,
  vence_at   timestamptz not null,
  usado_at   timestamptz,               -- métrica de primera apertura, no candado
  creado_at  timestamptz not null default now()
);

-- «EDICTO ERRÓNEO» (migración 042, B1055). Solo hashes (R2, R8): la huella de cada edicto de un aviso por NOMBRE, y las que la persona
-- marcó como erróneas para ese nombre buscado. Ni nombre, ni IUE, ni texto. Las dos se van por cascada con el aviso y con el nombre.
create table edictos_avisos_huellas (
  aviso_id bigint not null references edictos_avisos(id) on delete cascade,
  huella   text   not null,
  primary key (aviso_id, huella)
);

create table edictos_descartados (
  seguimiento_id bigint not null references edictos_seguimientos(id) on delete cascade,
  huella         text   not null,
  creado_at      timestamptz not null default now(),
  primary key (seguimiento_id, huella)
);

create table webhooks_vistos (
  message_id text primary key,
  visto_at   timestamptz not null default now()
);

create table metricas_diarias (        -- agregado, sin datos de nadie
  fecha  date not null,
  clave  text not null,
  valor  bigint not null default 0,
  primary key (fecha, clave)
);

create table derivaciones (                -- métricas para el convenio (sección 11)
  id            bigserial primary key,
  suscripcion_id bigint references suscripciones(id) on delete set null,
  materia       text,
  departamento  text,
  creado_at     timestamptz not null default now(),
  -- Idempotente: pedir consulta dos veces sobre la misma suscripción no crea
  -- dos filas. La tabla es para contar, no para armar un registro de casos.
  unique (suscripcion_id)
);

-- topes:inicio
-- Contra la automatización (CLAUDE.md, sección 8). Un contador por clave y por
-- hora: 'consultas_pj' para todo el sistema, y 'consultas_pj:usuario:<id>'
-- para el número de expediente en el bot. Guarda CUÁNTAS VECES, nunca qué se
-- buscó. `topes.py` lo escribe y `mantenimiento.py` lo barre.
--
-- Este bloque lo lee también `db/migraciones/002_topes_por_hora.py`: por eso
-- va entre marcas y con `if not exists`.
create table if not exists topes_por_hora (
  clave  text not null,
  hora   timestamptz not null,
  valor  int not null default 0,
  primary key (clave, hora)
);
-- topes:fin

-- sedes:inicio
-- Dirección, teléfono y correo de las sedes judiciales, para mostrar a dónde
-- queda el juzgado (CLAUDE.md, sección 2). Sale del listado de autoridades del
-- PJ con `scripts/cargar_sedes.py`, que es el ÚNICO que escribe acá.
--
-- CADA CARGA QUEDA REGISTRADA: cuándo se hizo y contra qué PDF. El PDF lo
-- genera el sistema del PJ el día que se consulta y no trae versión, así que
-- la versión es su huella (sha256) y la fecha que imprime en el encabezado.
--
-- SOLO ENTRAN LAS SEDES CON DIRECCIÓN USABLE. Una suprimida, una con nota
-- "Asumió" o una dentro del grupo de otro departamento no está: lo que no se
-- puede usar no está, en vez de estar marcado (sección 14.6).
--
-- Este bloque lo lee también `db/migraciones/003_sedes.py`.
create table if not exists cargas_sedes (
  id          bigserial primary key,
  cargada_at  timestamptz not null default now(),
  fuente      text not null,
  pdf_sha256  text not null,
  pdf_fecha   date,                      -- la del encabezado del PDF
  sedes       int not null,              -- cuántas quedaron cargadas
  -- La huella de LO QUE SE EXTRAJO, además de la del PDF. Con solo la del PDF,
  -- una mejora del extractor sobre el mismo PDF daba "sin cambios" y no se
  -- podía recargar.
  filas_sha256 text not null,
  -- Se aceptó a mano una carga con MENOS sedes que la anterior. Sin esto una
  -- recarga que trae menos no sobrescribe (`cargar_sedes.py`).
  aceptada_con_menos bool not null default false
);
create table if not exists sedes (
  clave         text primary key,         -- el nombre normalizado
  nombre        text not null,            -- como lo escribe el PDF
  -- Tipo, lugar o materia, y número (`sedes_pj.clasificar`), SOLO si en todo
  -- el PDF esa combinación es de una única sede. El web service escribe los
  -- nombres distinto que el PDF: de las sedes reales medidas el 13/09/2026,
  -- una coincidía por nombre y cuatro de cinco por esta estructura. Si dos
  -- sedes del PDF comparten estructura, queda vacía: elegir una sería mandar
  -- a alguien al juzgado equivocado.
  estructura    text unique,
  tipo_juzgado  text,
  direccion     text not null,
  localidad     text,
  telefono      text,
  mail          text,
  -- LA GUÍA DE OFICINAS LA MARCA SUPRIMIDA Y EL PDF NO (B174, 19/09/2026).
  -- No se vacía la fila: las 19 que están así comparten domicilio con una sede
  -- que la guía no marca, o sea que el dato lleva al edificio donde hay que ir.
  -- Se marca, con QUIÉN lo dice y CUÁNDO lo leímos: una marca sin fuente no se
  -- puede revisar. `suprimida_leida_at` es cuándo leímos la guía, NO desde
  -- cuándo está suprimida: eso no lo dice ninguna de las dos fuentes.
  suprimida         boolean not null default false,
  suprimida_fuente  text,
  suprimida_leida_at date,
  constraint sedes_suprimida_con_fuente check (
    (suprimida and suprimida_fuente is not null and suprimida_leida_at is not null)
    or (not suprimida and suprimida_fuente is null and suprimida_leida_at is null)),
  carga_id      bigint not null references cargas_sedes(id)
);
-- sedes:fin

-- ---------------------------------------------------------------------------
-- Índices para las consultas del worker
-- ---------------------------------------------------------------------------

-- paso 1: IUEs distintas con suscripción activa
create index suscripciones_activas_idx on suscripciones (expediente_id)
  where activa;

-- el trigger de tope cuenta activas por usuario
create index suscripciones_usuario_activas_idx on suscripciones (usuario_id)
  where activa;

-- orden de chequeo y backoff
create index expedientes_chequeo_idx on expedientes (ultimo_chequeo_at nulls first);

create index movimientos_exp_fecha_idx on movimientos (expediente_id, fecha desc);

-- sostiene el count(distinct expediente_id) que recalcula expedientes_distintos
create index movimientos_tipo_idx on movimientos (tipo);

-- cola de envío: el sender toma de acá sin tocar el resto
create index envios_cola_idx on envios (proximo_intento_at nulls first, id)
  where estado in ('pendiente','reintentar');

-- 1 mensaje por día por canal. `renovacion`, `bienvenida` y `borrar` quedan afuera del
-- tope, y por el mismo motivo: son respuestas a algo que la persona hizo
-- recién, no avisos que mandamos nosotros. Si contaran, el alta de un día con
-- movimiento se comería el aviso de ese día. El original decía: es un
-- reemplazo de link que la persona pidió, no un aviso que mandamos nosotros.
--
-- `edictos_ya_estabas` ESTÁ AFUERA POR OTRO MOTIVO (B305, 05/10/2026): es un
-- aviso que mandamos nosotros, así que por el criterio de arriba contaría. Lo
-- que lo deja afuera es que **sale UNA SOLA VEZ**: a un aviso que se repite el
-- tope lo posterga, y a uno único lo ELIMINA. Bastaría con que ese día el
-- expediente se moviera para que la persona nunca se entere de que le
-- prendimos una función que no pidió.
create unique index envios_uno_por_dia_idx
  on envios (suscripcion_id, destino_id, fecha_lote)
  where motivo not in ('renovacion', 'bienvenida', 'borrar',
                       'edictos_ya_estabas');

create index tokens_envio_idx on tokens (envio_id);

-- tope de altas pendientes por dirección: que no se use el formulario para
-- bombardear la casilla de otro
create index altas_pendientes_email_idx on altas_pendientes (email, creado_at);

create index destinos_usuario_idx on destinos (usuario_id);

-- buscar el token vigente de una suscripción sin escanear la tabla
create index tokens_suscripcion_idx on tokens (suscripcion_id, tipo);

-- ---------------------------------------------------------------------------
-- Tope de 3 expedientes activos por usuario (sección 8)
-- ---------------------------------------------------------------------------
-- No se puede expresar como constraint declarativa. El advisory lock por
-- usuario evita que dos altas simultáneas cuenten 2 y pasen las dos.

-- `set search_path` Y `public.` LAS DOS, Y CADA UNA CUBRE LO QUE LA OTRA NO
-- (migración 028, B358, 14/10/2026). `pg_dump` fija `search_path = ''` en todo
-- volcado desde PG 10, así que una referencia sin calificar **impide restaurar
-- un respaldo**: el INSERT de `suscripciones` falla y arrastra a las cuatro
-- tablas que la referencian. Calificar es lo que se lee; el `search_path` cubre
-- la referencia nueva que alguien agregue sin calificar, que si no **no falla
-- hasta el día que haya que restaurar** (14.1). `pg_temp` va al final: adelante,
-- un objeto temporal con el nombre de una tabla secuestraría la consulta.
create or replace function chequear_tope_suscripciones() returns trigger
language plpgsql
set search_path = public, pg_temp
as $$
begin
  if not new.activa then
    return new;
  end if;

  -- Forma de UN argumento, que toma bigint. La de dos argumentos es
  -- (int, int) y `usuarios.id` es bigint: con ella el trigger falla en todo
  -- insert y no se puede crear ninguna suscripción. Para no compartir espacio
  -- de locks con el otro trigger, aquel usa el mismo id en negativo.
  perform pg_advisory_xact_lock(new.usuario_id);

  if (select count(*) from public.suscripciones
       where usuario_id = new.usuario_id
         and activa
         and id is distinct from new.id) >= 3 then
    raise exception 'tope de 3 expedientes activos por usuario (usuario_id=%)',
      new.usuario_id
      using errcode = 'check_violation';
  end if;

  return new;
end;
$$;

create trigger suscripciones_tope
  before insert or update of activa, usuario_id on suscripciones
  for each row execute function chequear_tope_suscripciones();


-- ---------------------------------------------------------------------------


-- ---------------------------------------------------------------------------
-- Tope de renovaciones de link por día (sección 7)
-- ---------------------------------------------------------------------------
-- Un envío que dispara una página pública es un vector de abuso: con un link
-- vencido ajeno, alguien puede bombardear una casilla que no es suya. El tope
-- vive en la base y no en el endpoint, porque el endpoint puede cambiar.

-- Calificada y con `search_path`, igual que la otra y por lo mismo (migración
-- 028): **esta nunca dio síntoma** porque su trigger solo corre con un envío de
-- motivo `renovacion`, y la restauración moría antes de llegar ahí. Era la
-- misma falla esperando otro día.
create or replace function chequear_tope_renovaciones() returns trigger
language plpgsql
set search_path = public, pg_temp
as $$
begin
  if new.motivo <> 'renovacion' then
    return new;
  end if;

  -- En negativo, para no colisionar con el lock por usuario del otro trigger.
  perform pg_advisory_xact_lock(-new.suscripcion_id);

  if (select count(*) from public.envios
       where suscripcion_id = new.suscripcion_id
         and motivo = 'renovacion'
         and fecha_lote = new.fecha_lote) >= 3 then
    raise exception 'tope de 3 renovaciones por día (suscripcion_id=%)',
      new.suscripcion_id
      using errcode = 'check_violation';
  end if;

  return new;
end;
$$;

create trigger envios_tope_renovaciones
  before insert on envios
  for each row execute function chequear_tope_renovaciones();

-- El índice del cascade y de la consulta del interruptor (migración 019): sin
-- él, borrar una suscripción recorre la tabla entera de avisos.
create index if not exists edictos_avisos_suscripcion
  on edictos_avisos (suscripcion_id)
  where suscripcion_id is not null;

-- Lo mismo para el nombre (migración 027): sin él, borrar un nombre buscado
-- recorre la tabla entera de avisos, y buscar los de un nombre recorre los de
-- la persona.
create index if not exists edictos_avisos_seguimiento_idx
  on edictos_avisos (seguimiento_id);

-- B580 (migración 032): la fecha y la hora de las audiencias que un decreto convoca. El DATO, nunca el texto (R2);
-- `uid` aleatorio, sin IUE ni nombres (R1). Se borran al pasar la fecha.
create table audiencias (
  id            bigserial primary key,
  expediente_id bigint not null references expedientes(id) on delete cascade,
  fecha         date not null,
  hora          time,
  anio_inferido boolean not null default false,
  fecha_anterior date,                     -- la fecha que una prórroga reemplazó (con `hora_anterior`): el UID no cambia
  hora_anterior  time,
  decreto       text,
  decreto_fecha date not null,
  uid           text not null unique,
  -- Salió de un edicto y no de una resolución: entonces `decreto_fecha` es el día en que se publicó (migración 049).
  de_edicto     boolean not null default false,
  creado_at     timestamptz not null default now()
);

create unique index audiencias_unica on audiencias (expediente_id, fecha, coalesce(hora, '00:00'));
create index audiencias_fecha on audiencias (fecha);

create table recordatorios_audiencia (
  id             bigserial primary key,
  audiencia_id   bigint not null references audiencias(id) on delete cascade,
  suscripcion_id bigint not null references suscripciones(id) on delete cascade,
  antes          text not null check (antes in ('semana','dia','hora')),
  enviar_at      timestamptz not null,
  enviado_at     timestamptz,
  -- B1291 (migración 044): los destinos por los que ya salió. `enviado_at` se pone cuando ninguno quedó con una falla blanda.
  destinos_enviados bigint[] not null default '{}',
  unique (audiencia_id, suscripcion_id, antes)
);

create index recordatorios_audiencia_pendientes on recordatorios_audiencia (enviar_at) where enviado_at is null;

-- B587 (migración 033): el registro de ataques a la búsqueda por nombre. EXCEPCIÓN A R8 DECIDIDA POR EL RESPONSABLE. Tablas aparte, sin referencias a
-- usuarios, suscripciones ni nombres buscados; las cabeceras y los nombres buscados viajan CIFRADOS en `sobre` (clave pública: el servidor no puede leerlos).
create table ataques_conexiones (
  red                text primary key,
  marcada_at         timestamptz not null,
  hasta              timestamptz not null,
  pruebas_invalidas  int not null default 0,
  ventana_desde      timestamptz,
  ultima_ip          text                       -- la IP que hizo pasar el umbral a una subred (Fede, 18:55)
);

create table ataques_pedidos (
  id               bigserial primary key,
  red              text not null,
  ip               text not null,
  momento          timestamptz not null,
  user_agent       text,
  resultado        int not null,
  motivo           text not null,
  prueba_resuelta  boolean,
  sobre            bytea not null,
  denuncia         boolean not null default false,
  subred           text
);

create index ataques_pedidos_momento on ataques_pedidos (momento);

-- B587 (migración 034): el registro corto de las búsquedas sin cuenta. La IP, la subred, la hora y la cadencia de TODA búsqueda, SIN el nombre ni la IUE;
-- 48 horas, y 90 días si salta una alerta (`conservar_hasta`). Las cabeceras viajan cifradas en `sobre`.
create table registro_busquedas (
  id              bigserial primary key,
  tipo            text not null check (tipo in ('edictos','expediente')),
  ip              text not null,
  red             text not null,
  subred          text not null,
  momento         timestamptz not null,
  intervalo_s     double precision,
  user_agent      text,
  sobre           bytea,
  prueba_resuelta boolean,
  resultado       int not null,
  conservar_hasta timestamptz,
  denuncia        boolean not null default false
);

create index registro_busquedas_momento on registro_busquedas (momento);
create index registro_busquedas_ip on registro_busquedas (ip, momento);

create table registro_alertas (
  dia     date not null,
  motivo  text not null,
  momento timestamptz not null,
  primary key (dia, motivo)
);

-- B402 (migración 037): el conteo del lenguaje judicial. SIN ninguna columna de persona, suscripción, token, IUE, número de edicto ni hash de unidad.
-- `texto` quedó SIEMPRE nulo (B1012, migración 040): de una fórmula se guarda huella y conteo, nunca el texto. La columna queda por compatibilidad con el código anterior.
create table lenguaje_palabras (
  semana  date not null,
  fuente  text not null check (fuente in ('edictos', 'movimientos', 'decretos')),
  palabra text not null,
  veces   bigint not null default 0,
  primary key (semana, fuente, palabra)
);
create table lenguaje_formulas (
  semana            date not null,
  fuente            text not null check (fuente in ('edictos', 'movimientos', 'decretos')),
  huella            text not null,
  veces             bigint not null default 0,
  fuentes_distintas int not null default 0,
  texto             text,
  primary key (semana, fuente, huella)
);
