"""B1015: el comentario de HSTS en nginx dice lo mismo que el `max-age` que corre (un año, 31536000)."""
import pathlib
import re

CONF = (pathlib.Path(__file__).resolve().parent.parent / "despliegue" / "nginx" / "expe.conf").read_text(encoding="utf-8")


def test_el_valor_es_un_ano_y_el_comentario_lo_dice():
    m = re.search(r'add_header Strict-Transport-Security "max-age=(\d+)"', CONF)
    assert m and m.group(1) == "31536000"
    comentario = CONF[: m.start()]
    assert "max-age=31536000" in comentario
    assert "UNA SEMANA" not in comentario
    assert "604800" not in comentario
