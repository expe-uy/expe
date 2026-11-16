"""El candado del bot de Telegram: un solo proceso haciendo `getUpdates` con el mismo token.

Dos procesos con el mismo token se reparten los mensajes de las personas, y
Telegram lo avisa con `409 Conflict: terminated by other getUpdates request`
matando a uno de los dos, sin que nadie decida cuál. Morir ante el 409 es lo
que evita repartirse los updates en silencio, y por eso el 409 queda fuera de
los códigos transitorios. El candado hace que el segundo proceso **no llegue a
pedir el primer update**.

**LA REGLA: el segundo se niega a arrancar y lo dice. El que ya corre no se
toca.** Sale de `pg_try_advisory_lock`, que no espera: el primero se lo queda y
el segundo recibe `false` en el acto.

**Por qué un candado de la base y no un archivo de pid:** un pid en disco no
sobrevive a un reinicio sucio —queda el archivo y no el proceso— y hay que
decidir cuándo está rancio, que es exactamente la clase de decisión que falla
en silencio. El candado lo libera Postgres cuando la conexión se va, pase lo
que pase del otro lado, y el proyecto ya lo usa para la bajada de edictos.

**La conexión hay que retenerla.** Un advisory lock de sesión vive lo que vive
su conexión, así que quien lo toma se la guarda mientras el proceso viva. Por
eso esto no es un `revisar` como las otras guardas del arranque: devuelve lo
que hay que conservar.

**Lo que no cubre, escrito para no atribuirle lo que no hace:**

- **Dos procesos contra BASES DISTINTAS.** El candado vive en la base, así que
  una copia restaurada —que trae su propia base y el token adentro— no lo ve.
  **Eso lo cubre `maquina.py`**, comparando el hostname declarado, y las
  dos guardas son complementarias: ésta frena el despliegue que dejó el proceso
  viejo vivo; la otra, la máquina que no es la declarada. **Ninguna de las dos
  cubre una copia restaurada con el mismo nombre de máquina.**
- **La conexión que se cae con el proceso vivo.** Si Postgres pierde la
  conexión del candado, el candado se libera y este proceso sigue atendiendo
  sin tenerlo. Queda como límite y no se tapa acá: taparlo pide revisarlo en
  cada vuelta del bucle, y el bucle es lo que atiende a las personas.
- **El banco y producción no se pisan**, y eso es deseable: son bases
  distintas, así que cada uno tiene su propio candado. Lo que los separa de
  verdad es que son dos tokens.
"""

import politicas


def conectar_y_tomar(dsn, clave=None, quien="otro proceso", conectar=None):
    """(conexión que hay que retener, None) si lo tomó; (None, motivo) si no.

    Envuelve el `connect` a propósito: sin esto, una base que no responde al
    arrancar sale como un **traceback**, y el traceback imprime la línea del
    `connect` con la palabra `DATABASE_URL` adentro. El arranque muere con un
    motivo, como las otras tres guardas, en vez de con un volcado de pila.
    """
    import psycopg
    conectar = psycopg.connect if conectar is None else conectar
    try:
        conn = conectar(dsn, autocommit=True)
    except Exception as e:
        return None, (f"no pude conectarme a la base para tomar el candado del "
                      f"bot ({type(e).__name__}): sin base no se puede atender "
                      f"a nadie, así que no se arranca.")
    motivo = tomar(conn, clave=clave, quien=quien)
    if motivo:
        conn.close()
        return None, motivo
    return conn, None


def tomar(conn, clave=None, quien="otro proceso"):
    """None si el candado quedó tomado, o el motivo por el que no, para morir.

    Devuelve el motivo en vez de levantar, igual que `maquina.revisar` y
    `esquema.revisar_al_arrancar`: quien llama decide cómo muere y el texto
    queda en un solo lugar.

    **La conexión la retiene quien llama**: el candado se va con ella.
    """
    clave = politicas.CANDADO_TELEGRAM if clave is None else clave
    tomado = conn.execute("select pg_try_advisory_lock(%s)", (clave,)).fetchone()[0]
    if tomado:
        return None
    return (f"Ya hay {quien} atendiendo este bot con el mismo token: no se "
            f"arranca un segundo, porque los dos se repartirían los mensajes "
            f"de las personas hasta que Telegram mate a uno (409). El que ya "
            f"corre sigue andando y no se toca. Si el que corre es un proceso "
            f"viejo de un despliegue, matalo y este arranca solo.")
