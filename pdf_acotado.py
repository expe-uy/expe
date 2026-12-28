"""Un PDF del Poder Judicial no se lee sin mirar cuánto pesa: `contenido_acotado` corta al pasar `politicas.MAX_BYTES_PDF_EDICTO`,
por `Content-Length` y por pedazos. Lo que excede se trata como publicación no leída y se reintenta; se loguea solo la clase
(R8).
"""
import politicas


class PdfDemasiadoGrande(Exception):
    """El PDF pasa el tope de bytes, o de páginas, o la extracción pasó el de memoria. Siempre se trata como «no leído»."""


def contenido_acotado(respuesta, maximo=None):
    """Los bytes del cuerpo, o `PdfDemasiadoGrande` si pasan `maximo` (por defecto `politicas.MAX_BYTES_PDF_EDICTO`).

    Con un objeto sin `iter_content` (los dobles de los tests) mira `.content`: el tope se verifica igual.
    """
    maximo = politicas.MAX_BYTES_PDF_EDICTO if maximo is None else maximo
    declarado = None
    try:
        declarado = int((getattr(respuesta, "headers", None) or {}).get("Content-Length") or 0)
    except (TypeError, ValueError):
        declarado = None
    if declarado and declarado > maximo:
        _cerrar(respuesta)
        raise PdfDemasiadoGrande("el encabezado declara más del tope")
    if not hasattr(respuesta, "iter_content"):
        cuerpo = respuesta.content or b""
        if len(cuerpo) > maximo:
            raise PdfDemasiadoGrande("el cuerpo pasa el tope")
        return cuerpo
    partes, total = [], 0
    try:
        for pedazo in respuesta.iter_content(chunk_size=65536):
            total += len(pedazo)
            if total > maximo:
                raise PdfDemasiadoGrande("el cuerpo pasa el tope")
            partes.append(pedazo)
    finally:
        _cerrar(respuesta)
    return b"".join(partes)


def _cerrar(respuesta):
    try:
        respuesta.close()
    except Exception:
        pass
