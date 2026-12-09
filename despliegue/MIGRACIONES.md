# La vuelta atrás de cada migración

**El código se revierte; una migración aplicada no.** No hace falta tener escrito cómo deshacerlas todas: hace falta **saber antes de necesitarlo** cuáles obligan a hacer algo.

La pregunta correcta no es «¿se puede deshacer?» sino **«¿hace falta?»**. Agregar una tabla o una columna que el código viejo ignora es inocuo: se vuelve atrás el código y la migración se queda donde está. Lo que obliga a actuar es **lo que el código viejo ROMPE**: una restricción (`check`) que rechaza filas nuevas, o datos que la migración reescribió.

Cada migración declara en su propio archivo (`db/migraciones/`) cómo comprobar que está aplicada (`APLICADA`) y, si se puede, cómo deshacerla (`REVERTIR`). Lo de abajo es el resumen para decidir sin abrir cada archivo.

**Orden al subir.** Salvo que la fila diga otra cosa, la migración va **antes** que el código que la usa (el código nuevo contra el esquema viejo revienta). Las que solo agregan algo que nadie lee todavía dan igual.

**Qué se vuelve atrás y en qué orden, cuando la fila dice «sí».** Primero el despliegue (`volver.sh`), después la migración, y antes de restaurar un `check` se borran o reescriben las filas que ese `check` rechazaría.

| migración | qué hizo | ¿hace falta deshacerla? |
|---|---|---|
| **001** hash normalizado | recalculó el hash de todo lo guardado y juntó duplicados, borrando filas | **NO SE PUEDE.** Los hashes viejos no se guardaron y las filas borradas no vuelven. Volver atrás el código sin deshacerla hace que la fórmula vieja no coincida con lo guardado, el historial entero entre como nuevo y cada persona reciba su expediente completo. **Se arregla hacia adelante.** |
| **002** `topes_por_hora` | tabla nueva | No. `drop table` pierde solo conteos por hora. |
| **003** `sedes` | tabla nueva | No. `drop table` pierde la carga, que se rehace desde el PDF de la guía. |
| **004** `conversaciones.intentos` | columna nueva | No. |
| **005** `expedientes.historial_cargado_at` | columna nueva | No, pero volver atrás el código reintroduce la pérdida de avisos de la primera corrida que esta migración arregla. La columna se queda. |
| **006** las tablas de edictos | tablas nuevas | No: con el seguimiento apagado nada las toca. **Antes del código**: el resumen diario las lee y sin ellas falla. |
| **007** `envios.motivo` con `bienvenida` | reemplazó un `check` | **Sí, en orden:** el `check` viejo rechaza las filas con motivo `bienvenida`; primero se borran o reescriben, después se restaura el `check`. |
| **008** `edictos_avisos.paginas_desde` y `paginas_hasta` | dos columnas y un `check` | No: el código viejo no las nombra y las filas con nulos pasan el `check`. |
| **009** `expedientes.ultimo_fallo_at` | columna y relleno | No: el código viejo vuelve a sellar `ultimo_chequeo_at` ante un fallo, que no rompe nada. |
| **010** `sedes.suprimida` y compañeras | columnas y un `check` | No: las fichas vuelven a mostrarse sin la marca. |
| **011** `movimientos.posicion` y `ocurrencia` | columnas y un relleno de `posicion` | No, pero volver atrás el código tiene costo: la segunda pasada por una oficina el mismo día vuelve a colapsar. Se muestra de más, que es el lado seguro. **Se aplica con el worker parado** (`systemctl stop expe-worker.timer`) y, después, `python3 -m scripts.repeticiones_pasadas` (primero sin `--aplicar`) guarda las repeticiones viejas como históricas. |
| **012** motivo `demora` en `edictos_avisos` | reemplazó dos `check`, aflojó cuatro `not null` | **Sí, si ya salió algún aviso de demora:** el código viejo revienta con un motivo que no conoce. Primero se borran las filas con `motivo = 'demora'` (no dicen nada de nadie). |
| **013** `edictos_seguimientos.solo_busqueda` | columna nueva | No: molesta (una búsqueda de una sola vez empieza a mirar hacia adelante) pero no rompe; se corta apagando el seguimiento desde el bot. |
| **014** borrar desde el correo | reemplazó dos `check` y el índice de uno por día | **Sí, si ya se pidió algún borrado:** se borran las filas con `motivo = 'borrar'` y los tokens `borrar`. **Al subir es al revés**: la migración se aplica **después** del código, porque el `on conflict` del código nuevo implica el índice viejo. |
| **016** `edictos_avisos.reenvios` | columna con default | No. Si se vuelve atrás el código, un aviso reencolado por un reenvío anuncia otra vez una búsqueda que terminó: molesta, no rompe. Antes del código. |
| **017** motivo `tope` en `edictos_avisos` | reemplazó tres `check` | **Sí, si ya salió algún aviso de tope**, igual que la 012. Antes del código. |
| **019** `edictos_avisos.suscripcion_id` y `suscripciones.edictos_avisar` | dos columnas | No. Borrar `edictos_avisar` perdería el interruptor de quien lo apagó, que es una decisión suya: se avisa antes. |
| **020** más de un nombre por cuenta | movió una clave primaria y una columna | **Sí, si ya hay más de un nombre de la misma persona:** devolver la clave a `usuario_id` falla, y decidir cuál se borra es dato de alguien. Con un nombre por cuenta no hace falta. **Antes del código.** |
| **021** `edictos_busquedas` | tabla nueva | No. Borrarla devolvería a todos su cupo entero: se avisa antes. Antes del código. |
| **022** descartar `edictos_iues` | **borra una tabla**, su índice y su trigger | **Sí, y se revierte corriendo la 018** (que vive en `db/migraciones/espera/` justamente por eso). Las filas no vuelven. **Antes de borrar vuelca a `/opt/expe/local/volcados/` con fecha** (fuera del directorio que lee el sistema), aunque esté vacía. Los tres pasos van juntos o ninguno: mover la 022 al directorio, sacar la 018 de él y sacar la tabla de `schema.sql`. |
| **023** `altas_pendientes` guarda un expediente o un nombre | `iue` nullable, dos columnas y un `check` | **Sí, si hay filas de edictos sin verificar:** tienen `iue` nulo y devolverle el `not null` falla. Se borran (es lo que les pasa al vencer). Antes del código. |
| **024** línea y huella de cada coincidencia | dos columnas nullable y un `check` | No: lo único que se pierde es velocidad. **Antes del código** (el sender las lee), y **después** va el relleno (`scripts/rellenar_lineas_edictos.py --aplicar`), que no le pide nada al Poder Judicial. |
| **025** el motivo del mensaje a quien ya estaba | un valor más en el `check` de `envios.motivo` y fuera del índice del tope diario | **Sí, si ya se encoló alguno:** devolver el `check` viejo falla con una fila de ese motivo; se borran (son avisos nuestros). Antes del código. El `check` y el índice son un solo cambio: con uno sin el otro el aviso se encola y el unique lo rechaza el día que el expediente se movió. |
| **026** descartar `edictos_rastreos_usados` | **borra una tabla** y su clave, con una fila | **Sí, y está escrita y probada:** `REVERTIR` vuelve a crear la tabla y la fila se repone desde el CSV que la migración deja en `/opt/expe/local/volcados/`. La fila no se traspasó a la tabla nueva. |
| **027** alias de cada nombre vigilado y de qué nombre es cada aviso | `edictos_seguimientos.alias` (`not null`, con relleno) y su unique por cuenta; `edictos_avisos.seguimiento_id` con su FK | No, y la vuelta está probada: son cuatro `alter table` que no pierden una fila. **Antes del código.** Hay una ventana de minutos en la que el código viejo inserta sin alias y activar un nombre nuevo falla: se cierra haciendo migración y despliegue en secuencia inmediata. |
| **028** calificar el esquema en las funciones de trigger | `create or replace` de dos funciones | No, y es la que permite restaurar cualquier otra: sin ella un volcado de `pg_dump` falla al restaurar. El orden con el código da igual. Va con los `alter default privileges` para el rol de la aplicación, que cubren lo que cree `postgres` (el rol con que corren las migraciones) pero no lo que creen `admin` o `expe`. |
| **029** `edictos_pj` | tabla nueva | Sí y no pierde nada: `drop table if exists edictos_pj` (todo se vuelve a pedir). Antes del código. |
| **030** `pj_fuentes` y `pj_episodios` | tablas nuevas | Sí y no pierde nada que no se vuelva a medir: `REVERTIR`. |
| **031** `tokens_cuenta` | tabla nueva | Sí y no pierde nada que no se vuelva a crear: `REVERTIR`. |
| **032** audiencias y recordatorios | dos tablas nuevas (nunca el texto del decreto) | Sí y no pierde nada que no se vuelva a leer del decreto: `REVERTIR`. Se aplica con `--migrar`, que hace antes el respaldo. |
| **033** registro de ataques | dos tablas, con las cabeceras y los nombres buscados cifrados | Sí: `REVERTIR` (pierde el registro, que es lo único que guarda). Se aplica con `--migrar`. Sin la clave pública en `/etc/expe/ataques.pub` no se guarda nada. |
| **034** registro corto de búsquedas sin cuenta | dos tablas (IP, subred, hora; sin nombre ni IUE) | Sí: `REVERTIR`. Se aplica con `--migrar`, después de la 033. |
| **035** `altas_pendientes.usado_at` | columna nullable | **Sí, en este orden:** primero se vuelve atrás el despliegue y después la columna (el código nuevo la nombra y falla sin ella). |
| **036** el texto libre del primer mensaje del bot | reemplaza `destinos.optin_texto` de Telegram por la constante | **No se puede, a propósito:** no guarda lo que reemplaza, que es justo el dato que se deja de tener. Se aplica con `--migrar`, y conviene contar antes cuántas filas tiene `destinos.optin_texto`. |
| **037** el conteo del lenguaje judicial | dos tablas (semana, fuente, palabra o huella, conteos; ninguna columna de persona) | Sí: `REVERTIR`. Se aplica con `--migrar`. |
| **038** las bajas de nombre vigilado | una tabla (la cuenta y el momento; nunca el nombre) | Sí: `REVERTIR`. Se aplica con `--migrar`. Aditiva: el código anterior no la nombra. |
| **039** el día de la última actividad de cada cuenta | columna nullable en `usuarios` (solo la fecha) | Sí: `REVERTIR`. Se aplica con `--migrar`. Aditiva: el código anterior no la nombra. |
| **040** el texto de las fórmulas del lenguaje judicial | deja en nulo el `texto` de `lenguaje_formulas` (la columna queda; R2: no se persiste) | **No se puede, a propósito:** no guarda lo que borra, que es justo el dato que se deja de tener. Lo cubre el respaldo que hace `--migrar`. |
| **041** `codigos_inicio` | tabla nueva: códigos de un solo uso del «Seguir por Telegram» (15 minutos, se borra al canjear) | No. Nada del código anterior la lee; `drop table` pierde solo códigos que vencen solos. |
| **042** «Edicto erróneo» | dos tablas nuevas, solo hashes: `edictos_avisos_huellas` (huella de cada edicto de un aviso por nombre) y `edictos_descartados` (las que la persona marcó, por nombre vigilado) | No. Nada del código anterior las lee; `REVERTIR` borra las dos y se pierde solo qué edictos marcó cada persona. |
| **043** la hora de cada envío | dos columnas en `envios`: `creado_at` y `enviado_at` (nula). Las filas de antes quedan con `creado_at` en la hora de la migración y `enviado_at` nulo | Sí: `REVERTIR` (se pierden solo las horas), **después** de volver atrás el código: el sender nuevo nombra `enviado_at`. Se aplica con `--migrar`. Aditiva: el código anterior no las nombra. |

Las migraciones **015** y **018** están en `db/migraciones/espera/`: **no existen para el sistema** (el esquema lee solo el directorio principal). Están escritas y probadas, y esperan una decisión.

**La regla que hay que retener:** la única clase que obliga a actuar es la que cambia una restricción (007, 012, 014, 017, 023, 025). Las que agregan algo se quedan; la que reescribió datos (001) no se puede deshacer y por eso la vuelta atrás de esa versión no existe.

**Si se recarga la tabla de sedes** (`scripts/cargar_sedes.py --aplicar` la borra y la reinserta) se pierde lo que completó `scripts/completar_sedes.py` desde la guía de oficinas, y nadie lo ve. Después de cada carga: `python3 -m scripts.completar_sedes` (dice qué haría) y `--aplicar` (respalda y escribe). Es idempotente y necesita el JSON de la guía en `local/guia/`.
