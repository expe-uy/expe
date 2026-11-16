"""Marca para los tests que comprueban algo contra material del taller que no se publica (`BACKLOG.md`, `CLAUDE.md`, los informes, el guion del
servidor): en el repositorio completo corren; en la copia pública, donde ese material no está, se saltean diciendo por qué."""
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent

solo_en_el_taller = pytest.mark.skipif(not (RAIZ / "CLAUDE.md").exists(),
                                       reason="comprueba algo contra material del taller (documentos, informes o guiones) que no se publica")
