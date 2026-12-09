"""El resumen diario entero, contra Postgres: `juntar` llama a funciones de otros
módulos, y una que se renombra o se saca solo se ve al correrlo. Con dobles, un
`AttributeError` así pasó tres días en producción sin que la suite lo viera."""
from datetime import date

from resumen import job
from sender import transporte
from tests.test_integracion import base  # noqa: F401


def test_el_resumen_entero_corre_contra_la_base(base, monkeypatch):
    monkeypatch.setattr(job, "revisar_circulares", lambda conn, dia, session=None: None)
    t = transporte.TransporteFalso()
    total = job.correr(base, t, "avisos@ejemplo.invalid", "admin@ejemplo.invalid", date(2026, 11, 20))
    assert total["enviado"] is True
    assert len(t.enviados) >= 1
