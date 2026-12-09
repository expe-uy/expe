"""B1014: los .env con secretos son de lectura solo para el dueño (modo 600)."""
import re
from pathlib import Path
from tests.taller_marca import solo_en_el_taller

RAIZ = Path(__file__).resolve().parents[1]


@solo_en_el_taller
def test_instalar_deja_los_env_en_600():
    s = (RAIZ / "despliegue" / "instalar.sh").read_text()
    assert re.search(r'chmod 600 "\$e"', s) and '"$RAIZ/.env"' in s and "local/prueba.env" in s

