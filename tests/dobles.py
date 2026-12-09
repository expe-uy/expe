"""
Dobles compartidos por los tests.

Están juntos porque las métricas las escriben cuatro procesos, y una conexión
falsa por archivo de test serían cuatro versiones de lo mismo con cuatro
comportamientos que se van separando.
"""

from contextlib import contextmanager


class CursorFalso:
    rowcount = 0

    def __init__(self, fila=None):
        self._fila = fila

    def fetchone(self):
        return self._fila

    def fetchall(self):
        return []


class ConexionFalsa:
    """Conexión mínima. Registra los `execute`, que hoy son las métricas, y
    soporta `transaction()` porque el worker envuelve cada expediente."""

    def __init__(self):
        self.ejecutado = []
        self.transacciones = 0
        self.topes = {}
        self.maximos = {}

    @contextmanager
    def transaction(self):
        self.transacciones += 1
        yield self

    def execute(self, sql, params=None):
        self.ejecutado.append((sql, params))
        # IMITA EL UPSERT DE `topes.py` (sección 14.3: un doble que no imita
        # el comportamiento real da confianza falsa). El real devuelve el
        # valor acumulado de la hora; devolver None haría que el código de
        # producción necesitara una rama solo para los tests.
        if "insert into topes_por_hora" in sql:
            clave = (params[0], params[1])
            self.topes[clave] = self.topes.get(clave, 0) + 1
            return CursorFalso(fila=(self.topes[clave],))
        # Y LA LECTURA, DESDE B137 (25/09/2026): mirar el tope de aperturas dejó
        # de gastarlo, así que ahora hay un `select` sobre la misma tabla. El
        # real devuelve la fila si existe y ninguna si no; el doble hace lo
        # mismo, porque devolver siempre cero escondería la diferencia entre
        # «nunca se abrió» y «se abrió y la cuenta es cero», que es justo lo que
        # el código pregunta.
        if "select valor from topes_por_hora" in sql:
            clave = (params[0], params[1])
            return CursorFalso(fila=((self.topes[clave],) if clave in self.topes
                                     else None))
        # IMITA `metricas.maximo` Y `metricas.ultimo`, por lo mismo. El real
        # lee con `coalesce(max(valor), 0)`, así que SIEMPRE devuelve una fila:
        # un cursor vacío haría que el código de producción necesitara una rama
        # que contra Postgres no se ejecuta nunca.
        if "coalesce(max(valor)" in sql:
            return CursorFalso(fila=(self.maximos.get(params[0], 0),))
        if "insert into metricas_diarias" in sql and "greatest" in sql:
            clave, valor = params[1], params[2]
            self.maximos[clave] = max(self.maximos.get(clave, 0), valor)
        return CursorFalso()

    @property
    def contados(self):
        """Las métricas registradas, como (clave, fecha).

        Sale de `ejecutado` y no de un registro aparte: así el doble no puede
        decir que se contó algo que el código no contó.
        """
        return [(p[1], p[0]) for sql, p in self.ejecutado
                if p and "metricas_diarias" in sql]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def contadas(conn):
    """Las claves de métrica que se escribieron en esa conexión."""
    return [p[1] for sql, p in conn.ejecutado if "metricas_diarias" in sql]


def en_html(texto, html):
    """¿Aparece este texto en la página?

    Compara con los espacios normalizados de los dos lados. Los textos de
    `textos.py` traen el corte duro del mail, y la página los reflowea porque
    el ancho es del medio y no del texto (sección 7). Comparar literal ataría
    los tests a un detalle de presentación que ya decidimos que no es del
    texto.

    Y compara BLOQUE POR BLOQUE, porque la página parte los párrafos en `<p>`:
    lo que importa es que el contenido esté, no que llegue en una sola cadena.
    """
    plano = " ".join(html.split())
    bloques = [" ".join(b.split()) for b in texto.split("\n\n") if b.strip()]
    return all(b in plano for b in bloques)


def visible(html):
    """Solo lo que la persona ve: el contenido de `<main>`.

    Buscar en el documento entero mete la hoja de estilos en la comparación, y
    ahí cualquier cadena corta aparece por casualidad: el test de "la página
    no muestra un error técnico" falló porque un color hexadecimal contenía
    "500". Lo que se promete es sobre el CONTENIDO, no sobre el archivo.
    """
    import re
    m = re.search(r"<main[^>]*>(.*)</main>", html, re.S)
    return m.group(1) if m else html
