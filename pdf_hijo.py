"""El hijo que extrae el texto de un PDF con un techo de memoria. Solo Linux, lo lanza `edictos.paginas_de_pdf`.

    python3 pdf_hijo.py <bytes de RLIMIT_AS> (el pedido va por la entrada estándar: una línea de JSON con `solo`, y después el PDF)

Pone `RLIMIT_AS` ANTES de importar `edictos` (pypdf y pdfium): una bomba de descompresión pasa a ser `MemoryError` acá adentro, en vez
de un OOM que el sistema resuelve con SIGKILL sobre el worker. Sale con 3 si fue `MemoryError`; con 0 y un JSON `["ok", páginas]`
o `["error", clase]` en la salida estándar si no. De un error va SOLO la clase (R8: nunca contenido ni mensaje). Se usa JSON y no
pickle: la salida sale de leer un PDF ajeno, y el padre no debe deserializar nada que pueda ejecutar código.
"""
import json
import sys


def main():
    limite = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if limite:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (limite, limite))
    pedido = sys.stdin.buffer.read()
    encabezado, _, datos = pedido.partition(b"\n")
    solo = json.loads(encabezado)["solo"]
    solo = tuple(solo) if solo is not None else None
    try:
        import edictos
        salida = edictos._paginas_de_pdf(datos, solo)
    except MemoryError:
        sys.exit(3)
    except Exception as e:
        sys.stdout.write(json.dumps(["error", type(e).__name__]))
        return
    sys.stdout.write(json.dumps(["ok", salida]))


if __name__ == "__main__":
    main()
