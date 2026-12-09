"""`volver.sh` dice «sano: NO» y cómo seguir cuando un servicio no quedó activo.

Con `set -eu`, un `systemctl is-active` suelto cortaba el guion en silencio: la
persona que vuelve atrás no veía ni la línea de «vuelto» ni a qué journal mirar.
Se corre el tramo final del guion, desde el reinicio, con `systemctl`, `sleep`
y `curl` de juguete.
"""
import pathlib
import subprocess

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
GUION = RAIZ / "despliegue" / "volver.sh"


def _tramo_final():
    texto = GUION.read_text(encoding="utf-8")
    inicio = texto.index("systemctl restart expe-web expe-telegram")
    return texto[inicio:]


def _correr(tmp_path, activo, caida=""):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    # Como el real: con varias units, `is-active` sale con 0 si CUALQUIERA está activa.
    caidas = caida if activo else "expe-web expe-telegram"
    (bin_ / "systemctl").write_text(
        "#!/bin/sh\n[ \"$1\" = is-active ] || exit 0\nshift\n"
        "for u in \"$@\"; do\n"
        "  case \"$u\" in --*) continue ;; esac\n"
        f"  case ' {caidas} ' in *\" $u \"*) ;; *) exit 0 ;; esac\n"
        "done\nexit 3\n")
    (bin_ / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (bin_ / "curl").write_text("#!/bin/sh\nprintf 200\n")
    for f in bin_.iterdir():
        f.chmod(0o755)
    repo = tmp_path / "repo"
    repo.mkdir()                                   # sin puerta_salud.py ni desplegar.sh
    guion = ("set -eu\n"
             f'REPO="{repo}"\nactual=anterior\n'
             'g() { echo abc1234; }\n' + _tramo_final())
    return subprocess.run(["sh", "-c", guion], capture_output=True, text=True,
                          env={"PATH": f"{bin_}:/usr/bin:/bin"})


def test_con_un_servicio_caido_dice_sano_no_y_a_que_journal_mirar(tmp_path):
    r = _correr(tmp_path, activo=False)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "sano: NO" in r.stdout
    assert "journalctl -u expe-web -u expe-telegram" in r.stderr


@pytest.mark.parametrize("unit", ["expe-web", "expe-telegram"])
def test_con_uno_solo_caido_tambien_dice_sano_no(tmp_path, unit):
    """B1131: se mira cada servicio por separado; con la web arriba un bot caído pasaba por sano."""
    r = _correr(tmp_path, activo=True, caida=unit)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "sano: NO" in r.stdout


def test_con_los_servicios_activos_y_el_200_dice_sano_si(tmp_path):
    r = _correr(tmp_path, activo=True)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "sano: sí" in r.stdout
