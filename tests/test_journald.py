"""La retención de los registros del servidor: 30 días (D3, 21/10/2026)."""
from tests.taller_marca import solo_en_el_taller
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def test_el_archivo_de_journald_dice_30_dias():
    t = "\n".join(l for l in (RAIZ / "despliegue/journald/expe.conf").read_text().splitlines()
                  if not l.lstrip().startswith("#"))
    assert re.search(r"(?m)^\[Journal\]\nMaxRetentionSec=30day$", t)


@solo_en_el_taller
def test_el_readme_dice_donde_va_y_quien_lo_aplica():
    r = (RAIZ / "despliegue/journald/README.md").read_text()
    assert "/etc/systemd/journald.conf.d/expe.conf" in r and "a mano" in r
