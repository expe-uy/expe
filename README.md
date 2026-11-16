# expe

> Seguimiento de expedientes judiciales y edictos de Uruguay, explicado en castellano llano.

**expe** avisa cuando se mueve un expediente judicial que estás siguiendo y te explica qué pasó, sin jerga. También avisa si
un nombre aparece en los edictos que publica el Poder Judicial. Está pensado para la persona que tiene un juicio y no es
abogada: con o sin abogado, desde un teléfono barato, con lector de pantalla, o ayudando a un familiar.

Funciona en [expe.com.uy](https://expe.com.uy) y por Telegram. Hoy un expediente o un nombre se empieza a seguir desde el
bot de Telegram; el alta desde la web, y con ella el aviso por correo, está construida y todavía apagada. Es gratuito, independiente y sin fines de lucro. **No es un
servicio oficial del Poder Judicial y no reemplaza las notificaciones del juzgado.**

---

## Qué hace

- **Avisa de los movimientos.** Revisa varias veces por día los expedientes que alguien sigue, por su número (la IUE), y
  avisa por Telegram o por correo cuando aparece algo nuevo en la consulta pública del Poder Judicial.
- **Explica.** Cada movimiento va con una explicación de lo que significa y un glosario de las palabras de los juzgados.
  Cuando no sabemos qué significa algo, lo decimos.
- **Busca en los edictos.** Lee la publicación diaria de edictos del Poder Judicial y avisa si aparece el nombre que la
  persona declaró para sí misma, o un edicto de un expediente que sigue.
- **Se puede leer con lector de pantalla.** Las páginas se construyen siguiendo las pautas WCAG 2.2 nivel AA. La consulta
  pública del Poder Judicial hoy no se puede usar con un lector de pantalla, y eso es parte de por qué existe expe.

## Privacidad desde el diseño

Las reglas están escritas en el código, con su motivo, y varias las sostiene un test:

- **La carátula no sale del servidor.** Tiene los nombres de las partes y la materia del juicio: no va en un mensaje ni en
  el asunto de un correo, solo en una página detrás de un enlace con una ficha secreta. Hay una sola excepción, decidida a
  propósito: la pantalla «¿Es tu expediente?» muestra los primeros 15 caracteres de la carátula, solo después de probar el
  canal y sin guardarlos, para que nadie siga por error el expediente de otra persona.
- **De las audiencias entra lo mínimo.** Solo el número del expediente, la fecha y la hora, y solo de expedientes que alguien
  sigue; nunca los autos ni el defensor.
- **El texto de las resoluciones no se guarda.** Se trae de la fuente oficial cada vez que alguien lo abre. No hay tabla de
  decretos en el esquema, a propósito.
- **Los edictos no se indexan por nombre.** Se guardan las publicaciones tal como las publica el Poder Judicial, para poder
  buscar en ellas, pero no se arma ningún índice ni perfil de las personas que aparecen. Dos registros acotados, a la vista: de toda búsqueda
  por nombre se guarda la dirección IP 48 horas (sin el nombre), y ante un ataque se guardan los nombres buscados, cifrados,
  90 días.
- **Lo que se loguea está acotado**: una excepción de la base no puede escribir en el log los valores de una fila.

## Cómo está hecho

Para un mapa del código —qué hace cada carpeta, cómo viaja un movimiento y dónde están las reglas de privacidad— leé [ARQUITECTURA.md](ARQUITECTURA.md).

- **Python 3.13**, con **Flask** para las páginas, **PostgreSQL 17** para lo poco que se guarda y **gunicorn** en el servidor.
- **Un núcleo y adaptadores**: la conversación del bot (`bot/`) no sabe de Telegram (`telegram/`); el que manda los avisos
  (`sender/`) no sabe de dónde salieron (`worker/`).
- **Todos los textos de cara a la persona viven en un solo lugar**, `textos.py`, en castellano rioplatense.
- **Los números que comparte más de un proceso** (topes, plazos, ventanas) viven en `politicas.py`, cada uno con su motivo.
- **El servidor** es un Linux con systemd: las unidades y los timers están en `despliegue/systemd/`.

```
bot/            la conversación (comandos, sesión), sin canal
telegram/       el adaptador de Telegram
web/            la web: páginas, alta, plantillas, estáticos
worker/         el chequeo de expedientes contra el Poder Judicial
sender/         el envío de avisos (Telegram y correo)
resumen/        el resumen diario de quien opera
inactividad/    el barrido de cuentas inactivas
db/             el esquema (schema.sql) y las migraciones
datos/          el directorio de asesoramiento gratuito y el vocabulario
scripts/        el cliente del web service, el diccionario de movimientos y herramientas
despliegue/     unidades de systemd, nginx y los guiones de despliegue
tests/          la suite
```

## Correrlo en local, con datos inventados

Necesitás Python 3.13 y PostgreSQL 17 corriendo en tu máquina, con un usuario que pueda crear bases.

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
```

**Los tests.** Cada carpeta usa su propia base de pruebas, que la suite crea sola (`expe_<carpeta>_<hash>_test`, ver
`bases.py`); si querés otra, poné su DSN en `DATABASE_URL_TEST`. Los tests que borran esquemas se niegan a correr contra una
base cuyo nombre no termine en `_test`, `_integracion` o `_prueba`.

```bash
.venv/bin/python -m pytest -q
```

**Antes de los tests**, en una instalación nueva de PostgreSQL hacen falta estos roles y bases (el CI los arma igual):

```bash
psql -d postgres -v ON_ERROR_STOP=1 <<'SQL'
create role admin nologin;
create role expe nologin;
create role expe_lectura nologin;
create database expe_integracion;
create database expe_prueba;
SQL
```

**La web, con datos inventados.** La base de ejemplo tiene que terminar en `_prueba`: así el sistema la reconoce como de
prueba y acepta una dirección local para los enlaces.

```bash
createdb expe_local_prueba
psql -q -d expe_local_prueba -f db/schema.sql
DATABASE_URL=postgresql:///expe_local_prueba .venv/bin/python scripts/sembrar_banco.py --cuentas 5
DATABASE_URL=postgresql:///expe_local_prueba BASE_URL=http://127.0.0.1:5001 \
  .venv/bin/python -m flask --app web.app run --port 5001
```

y abrí <http://127.0.0.1:5001>. `scripts/sembrar_banco.py` arma cuentas, expedientes y nombres **inventados enteros**: las
IUE son de la familia `9NN-NNNNN/2099` (no hay expedientes de 2099) y los nombres salen de sílabas sueltas. Con `--limpiar`
borra lo que sembró.

Así la portada dice «Próximamente» y `/alta` redirige: el bot público, el alta por web y los edictos están apagados. Para
verlos en local se agregan `BOT_PUBLICO_PRUEBA=1`, `ALTA_WEB_ACTIVA_PRUEBA=1` y `EDICTOS_ACTIVO_PRUEBA=1` al comando de la
web; las tres exigen una base de prueba.

**Los demás procesos** se corren como módulos, con las variables en el entorno (ver `.env.example`):

```bash
DATABASE_URL=postgresql:///expe_local_prueba .venv/bin/python -m worker.chequeo   # consulta al Poder Judicial
DATABASE_URL=postgresql:///expe_local_prueba BASE_URL=http://127.0.0.1:5001 REMITENTE="expe <avisos@ejemplo.invalid>" \
  .venv/bin/python -m sender.envio --dry-run                                       # arma los avisos sin guardar ni mandar nada
```

**Ojo con el worker:** consulta el web service real del Poder Judicial, y lo que vuelve son datos de personas reales
(carátulas, nombres de las partes, texto de resoluciones). No los copies a un test, a un issue ni a un ejemplo: los datos de
ejemplo se inventan enteros, nunca se derivan de uno real cambiándole una parte.

## Qué no incluye este repositorio

- **Datos.** Ni la base de producción, ni el archivo de edictos, ni respuestas del Poder Judicial. El directorio de
  defensorías (`datos/recursos_legales.json`) va sin los nombres de las personas que atienden.
- **El servidor.** Ni direcciones, ni llaves, ni el `.env` de producción, ni los guiones de operación que solo sirven para
  esa máquina. Lo que está en `despliegue/` sirve de referencia: supone un Linux con systemd, un usuario `expe` y el código
  en `/opt/expe`.
- **La historia.** Este repositorio arranca de una copia del código; el desarrollo anterior no se publica porque trabajaba
  con datos reales.

## Cómo contribuir

- **Abrí un issue antes de un cambio grande**, contando qué problema resuelve para quien usa expe. Las decisiones de
  producto se resuelven a favor de esa persona.
- **Los datos de ejemplo se inventan enteros.** Una IUE de ejemplo lleva el año 2099 o 2088; `1-12345/2025` es el ejemplo de
  los textos. `tests/test_garantias.py` frena cualquier otra.
- **La suite entera pasa antes de un pull request**, y un cambio de comportamiento va con su test. Se corre con
  `.venv/bin/python -m pytest -q` (ver «Correrlo en local»). El CI (`.github/workflows/ci.yml`) hace lo mismo en cada push
  y en cada pull request, contra un PostgreSQL 17 real con los mismos roles y bases, y antes corre
  `python scripts/verificar.py --r5`, que frena si lo versionado trae un número de expediente que no sea de ejemplo.
- **Los textos de cara a la persona** van en `textos.py`, en castellano rioplatense, en voseo y sin jerga.
- **La accesibilidad no es opcional**: un cambio en una página no puede empeorar cómo se lee con lector de pantalla, a 320 px
  de ancho o con el texto al 200 %.

## Cómo se hizo

expe lo dirigió su responsable y lo programó Claude Code (Anthropic). Es lo que en inglés se llama *vibe coding*, pero con
método: la persona responsable decidió qué hacer, qué no y por qué; la IA escribió el código, y cada cambio pasó por pruebas
automáticas, pruebas de mutación y revisiones de seguridad, accesibilidad y textos hechas por sesiones aparte.

## Licencia

- **El código**: [Licencia Pública de la Unión Europea, versión 1.2](LICENSE) (EUPL-1.2). El texto oficial está en `LICENSE`;
  la Comisión Europea lo publica en todas las lenguas de la Unión, castellano incluido, y todas las versiones valen igual.
- **Los textos para la persona y el glosario** —las explicaciones, las preguntas frecuentes y el glosario que contienen
  `textos.py`, `web/glosario.py` y `scripts/movimientos.py`— se pueden usar además bajo [Creative Commons Atribución 4.0](LICENSE-CC-BY-4.0.txt)
  (CC BY 4.0). Ver `NOTICE`.

## Contacto

- **Sitio:** [expe.com.uy](https://expe.com.uy)
- **Correo:** [hola@expe.com.uy](mailto:hola@expe.com.uy). No damos asesoramiento sobre casos.
