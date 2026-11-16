"""El hijo que extrae el texto de un PDF con un techo de memoria. Solo Linux, lo lanza `edictos.paginas_de_pdf`.

    python3 pdf_hijo.py <bytes de RLIMIT_AS> (el pedido va por la entrada estándar, pickle de (datos, solo))

Pone `RLIMIT_AS` ANTES de importar `edictos` (pypdf y pdfium): una bomba de descompresión pasa a ser `MemoryError` acá adentro, en vez
de un OOM que el sistema resuelve con SIGKILL sobre el worker. Sale con 3 si fue `MemoryError`; con 0 y un pickle `("ok", páginas)`
o `("error", clase)` en la salida estándar si no. De un error va SOLO la clase (R8: nunca contenido ni mensaje). El pickle viene de
nuestro propio proceso padre por un pipe: no es entrada de nadie más.
"""
import pickle
import sys


def main():
    limite = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if limite:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (limite, limite))
    datos, solo = pickle.loads(sys.stdin.buffer.read())
    try:
        import edictos
        salida = edictos._paginas_de_pdf(datos, solo)
    except MemoryError:
        sys.exit(3)
    except Exception as e:
        sys.stdout.buffer.write(pickle.dumps(("error", type(e).__name__)))
        return
    sys.stdout.buffer.write(pickle.dumps(("ok", salida)))


if __name__ == "__main__":
    main()
