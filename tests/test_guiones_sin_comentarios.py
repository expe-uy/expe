"""Una limpieza de documentación no cambia lo que hacen los guiones de despliegue (B667).

Para cada guion de `despliegue/` (shell) se guarda el hash de su contenido SIN las líneas que son solo comentario (ni la primera línea `#!`).
Si una pasada de comentarios toca una sola instrucción, este test lo dice. Cuando un guion cambia a propósito (otra fila), se regenera:

    .venv/bin/python tests/test_guiones_sin_comentarios.py regenerar

y el cambio del archivo `guiones_sin_comentarios.txt` va en el mismo commit, a la vista.
"""
import hashlib
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUARDADO = pathlib.Path(__file__).with_name("guiones_sin_comentarios.txt")


def huella(ruta):
    lineas = ruta.read_text(encoding="utf-8").split("\n")
    sin = [l.rstrip() for i, l in enumerate(lineas) if not (i > 0 and l.lstrip().startswith("#")) and l.strip()]
    return hashlib.sha256("\n".join(sin).encode()).hexdigest()


def guiones():
    return sorted(p for p in (RAIZ / "despliegue").rglob("*.sh"))


def actuales():
    return {str(p.relative_to(RAIZ)): huella(p) for p in guiones()}


def test_ningun_guion_cambio_salvo_sus_comentarios():
    guardado = {l.split()[1]: l.split()[0] for l in GUARDADO.read_text(encoding="utf-8").splitlines() if l.strip()}
    ahora = actuales()
    cambiados = sorted(f for f in ahora if f in guardado and ahora[f] != guardado[f])
    nuevos = sorted(set(ahora) - set(guardado))
    assert not (cambiados or nuevos), (
        f"guion distinto del guardado (regenerar con `python tests/test_guiones_sin_comentarios.py regenerar` si fue a propósito): "
        f"cambiados={cambiados} nuevos={nuevos}")


if __name__ == "__main__" and sys.argv[1:] == ["regenerar"]:
    GUARDADO.write_text("".join(f"{h}  {f}\n" for f, h in sorted(actuales().items())), encoding="utf-8")
    print("regenerado:", len(actuales()), "guiones")
