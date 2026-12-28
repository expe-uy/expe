"""Una publicación de edictos inventada entera, para recorrer el camino completo con el archivo en disco y la base (R5).
Se inventa y no se baja: una real son los nombres de mil personas (R8), no se le pide nada a la fuente y es repetible. Se arma a
mano, sin dependencia: lo que tiene que ser fiel es la forma de la entrada (el cierre «Edicto Nro. N - Aviso Nro. M» y la línea
de fecha con la firma).
"""

import datetime

# Los datos, inventados enteros (R5). El año hace imposible el expediente, y el
# nombre es el mismo que el proyecto usa como ejemplo en los textos del bot.
IUE = "999-99999/2099"
APELLIDOS = "Rodríguez Silva"
NOMBRES = "María Fernanda"
EDICTO = 12345
AVISO = 67890
# Un número de publicación que ninguna real tiene: las reales tienen cuatro cifras.
PUBLICACION = 999999
FECHA = datetime.date(2099, 9, 1)

# El edicto escribe el nombre sin tildes, y no es un atajo: el Poder Judicial
# escribe sin tildes, así que la entrada fiel va así **y de paso
# ejercita la tolerancia**: la persona declara "Rodríguez Silva" y el edicto
# dice "RODRIGUEZ SILVA". Si el fixture llevara las tildes, la prueba pasaría
# por un camino que en producción no existe.
# Y la forma es la más común de las medidas: dos apellidos y un solo nombre
# aparece en más de la mitad de los nombres de los edictos.
SIN_TILDES = "RODRIGUEZ SILVA, MARIA"

ENTRADA = [
    "JUZGADO INVENTADO DE EJEMPLO 1er TURNO",
    # CON PUNTO: una persona nombrada en medio de una frase larga sin
    # ninguna barrera es una coincidencia DÉBIL, y estos fixtures existen para
    # forzar el camino de una coincidencia que se avisa y se muestra. La frase
    # del juzgado queda cortada por su punto, como en los edictos que traen el
    # nombre en su propia línea.
    "cita y emplaza por el termino de treinta dias.",
    SIN_TILDES,
    "IUE %s" % IUE,
    "Montevideo, 1 de setiembre de 2099.",
    "Actuario",
    "Edicto Nro. %d - Aviso Nro. %d" % (EDICTO, AVISO),
]


def _escapar(linea):
    return linea.replace("\\", "\\\\").replace("(", r"\(").replace(")", r"\)")


def pdf(lineas=None):
    """Un PDF de una página con esas líneas, legible por `edictos.texto_de_pdf`."""
    lineas = ENTRADA if lineas is None else lineas
    texto = ("BT /F1 10 Tf 40 780 Td 12 TL\n"
             + "".join("(%s) Tj T*\n" % _escapar(l) for l in lineas) + "ET")
    objetos = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        "<< /Length %d >>\nstream\n%s\nendstream" % (len(texto), texto),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    salida, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objetos, 1):
        offsets.append(len(salida))
        salida += ("%d 0 obj\n%s\nendobj\n" % (i, obj)).encode("latin-1")
    inicio = len(salida)
    salida += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)).encode()
    salida += "".join("%010d 00000 n \n" % o for o in offsets).encode()
    salida += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
               % (len(objetos) + 1, inicio)).encode()
    return salida


def escribir(archivo, fecha=FECHA):
    """Deja la publicación en el archivo, con el nombre que usa la bajada."""
    destino = archivo / ("%s.pdf" % fecha.isoformat())
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(pdf())
    return destino
