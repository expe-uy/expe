"""B520 (26/10/2026, hallazgo 5 de B360 parte 3): toda unit de systemd del repo lleva las tres directivas de endurecimiento que no restringen escritura.

`NoNewPrivileges=yes` (el servicio y sus hijos no ganan privilegios), `PrivateTmp=yes` (un `/tmp` propio) y `ProtectHome=yes` (sin ver
`/home`, `/root` ni `/run/user`). Se mide que NINGUNA unit del código dependa de lo que cierran: sin `sudo`/`su` en el `ExecStart`, sin
`$HOME` y sin compartir `/tmp` entre units. `ProtectSystem=strict` con `ReadWritePaths` solo lo llevan las units cuya escritura se MIDIÓ (`MEDIDAS` más abajo). NO SE PROBÓ CONTRA UN systemd REAL: se escribió en una Mac, y las units siguen arrancando en el
banco de pruebas solo en el sentido de que launchd es otra cosa. Lo confirma el primer despliegue con `--con-units` (B520).
"""
from tests.taller_marca import solo_en_el_taller
import pathlib
import re

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
UNITS = sorted((RAIZ / "despliegue" / "systemd").glob("*.service"))
DIRECTIVAS = ("NoNewPrivileges=yes", "PrivateTmp=yes", "ProtectHome=yes")


def _seccion_service(texto):
    m = re.search(r"^\[Service\]\n(.*?)(?=^\[|\Z)", texto, re.S | re.M)
    return m.group(1) if m else ""


def test_hay_units_que_mirar():
    assert len(UNITS) >= 13


@pytest.mark.parametrize("unit", UNITS, ids=lambda p: p.name)
def test_cada_unit_lleva_las_tres_directivas_en_su_seccion_service(unit):
    seccion = _seccion_service(unit.read_text(encoding="utf-8"))
    lineas = {l.strip() for l in seccion.splitlines() if not l.strip().startswith("#")}
    faltan = [d for d in DIRECTIVAS if d not in lineas]
    assert not faltan, f"{unit.name} no tiene {faltan} en [Service]"


@pytest.mark.parametrize("unit", UNITS, ids=lambda p: p.name)
def test_ninguna_unit_usa_lo_que_esas_directivas_cierran(unit):
    activo = "\n".join(l for l in unit.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("#"))
    assert not re.search(r"\b(sudo|su -|pkexec)\b", activo), "una unit con sudo no puede llevar NoNewPrivileges"
    assert "$HOME" not in activo and "/home/" not in activo and "~/" not in activo, "ProtectHome=yes esconde /home"
    assert "/tmp/" not in activo, "PrivateTmp=yes le da a cada unit su /tmp: no se comparte nada ahí"


# LAS UNITS CON `ProtectSystem=strict` SON LAS QUE TIENEN SU ESCRITURA MEDIDA, cada una con su lista exacta de `ReadWritePaths`. La medición en producción es por usuario
# (todas corren como `expe`), así que la lista es la misma para todas y una unit nueva tiene que entrar acá con la suya.
MEDIDAS = {f"expe-{n}.service": ("/var/lib/expe",) for n in (
    "actividad", "caido@", "dump", "edictos", "edictos-noche", "edictos-pedidas", "inactividad", "mantenimiento",
    "recursos", "reintento-pj", "resumen", "sender", "telegram", "vigia", "web", "worker")}
DOC_ESCRITURAS = RAIZ / "docs" / "13" / "escrituras-de-las-units-medidas-con-un-gancho-de-auditoria.md"


def _activo(unit):
    return "\n".join(l for l in unit.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("#"))


def test_toda_unit_medida_existe_y_no_sobra_ninguna():
    assert set(MEDIDAS) == {u.name for u in UNITS}


def test_solo_las_units_medidas_llevan_proteccion_de_escritura_y_con_su_lista_exacta():
    for unit in UNITS:
        activo = _activo(unit)
        if unit.name in MEDIDAS:
            assert re.search(r"^ProtectSystem=strict$", activo, re.M), f"{unit.name}: medida y sin ProtectSystem=strict"
            rutas = tuple(re.findall(r"^ReadWritePaths=(.+)$", activo, re.M))
            assert rutas == (" ".join(MEDIDAS[unit.name]),), f"{unit.name}: ReadWritePaths no es la lista medida {MEDIDAS[unit.name]}"
        else:
            assert "ProtectSystem" not in activo and "ReadWritePaths" not in activo, f"{unit.name}: restringe la escritura sin haberla medido"


@solo_en_el_taller
def test_el_documento_de_las_escrituras_nombra_cada_unit_con_su_resultado_o_su_motivo():
    doc = DOC_ESCRITURAS.read_text(encoding="utf-8")
    for unit in UNITS:
        nombre = unit.name.removesuffix(".service").removesuffix("@")
        assert nombre in doc, f"{unit.name} no está en el documento: ni medida ni con el motivo de no medirla"
    for unit in MEDIDAS:
        for ruta in MEDIDAS[unit]:
            assert ruta in doc, f"la lista medida de {unit} no está en el documento"
