"""El candado del bot de Telegram: un solo proceso haciendo `getUpdates` con el mismo token. Con dos, Telegram reparte los mensajes
y mata a uno (409). El segundo se niega a arrancar y el que corre no se toca.
Es un `pg_try_advisory_lock` y no un archivo de pid, porque Postgres lo libera solo. Quien lo toma tiene que retener la
conexión.
No cubre: procesos contra bases distintas (una copia restaurada; lo cubre `maquina.py`, salvo que tenga el mismo hostname) ni
una conexión del candado que se cae con el proceso vivo.
"""

import politicas


def conectar_y_tomar(dsn, clave=None, quien="otro proceso", conectar=None):
    """(conexión que hay que retener, None) si lo tomó; (None, motivo) si no.

    Envuelve el `connect`: sin esto, una base que no responde al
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
    """None si tomó el candado, o el motivo para no arrancar. La conexión la retiene quien llama: el candado se va con ella."""
    clave = politicas.CANDADO_TELEGRAM if clave is None else clave
    tomado = conn.execute("select pg_try_advisory_lock(%s)", (clave,)).fetchone()[0]
    if tomado:
        return None
    return (f"Ya hay {quien} atendiendo este bot con el mismo token: no se "
            f"arranca un segundo, porque los dos se repartirían los mensajes "
            f"de las personas hasta que Telegram mate a uno (409). El que ya "
            f"corre sigue andando y no se toca. Si el que corre es un proceso "
            f"viejo de un despliegue, matalo y este arranca solo.")
