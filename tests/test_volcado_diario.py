"""B558: la copia diaria de la base (scripts/volcado_diario.sh) sube cifrado, verifica, borra solo lo viejo y falla fuerte.

Contra rclone de verdad con un remoto `crypt` sobre una carpeta local (sin red, sin datos reales) y un `pg_dump` de juguete.
"""
import os
import pathlib
import shutil
import subprocess

import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "volcado_diario.sh"
pytestmark = pytest.mark.skipif(shutil.which("rclone") is None, reason="sin rclone")

CONTENIDO = b"PGDMP-de-juguete" * 64


def _mundo(tmp_path, pg_dump_ok=True):
    crudo = tmp_path / "remoto"
    crudo.mkdir()
    (tmp_path / "rclone.conf").write_text("")
    falso = tmp_path / "pg_dump_falso.sh"
    if pg_dump_ok:
        # escribe el archivo que le piden con -f
        falso.write_text('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -f ] && out=$2; shift; done\nprintf "%s" "$CONTENIDO_FALSO" > "$out"\n')
    else:
        falso.write_text("#!/bin/sh\nexit 3\n")
    falso.chmod(0o755)
    clave = subprocess.run(["rclone", "obscure", "clave-de-juguete"], capture_output=True, text=True).stdout.strip()
    env = {
        **os.environ,
        "DATABASE_URL": "postgresql://nadie@localhost/ninguna",
        "RCLONE_CONFIG": str(tmp_path / "rclone.conf"),
        "RCLONE_CONFIG_PROBAC_TYPE": "crypt",
        "RCLONE_CONFIG_PROBAC_REMOTE": str(crudo),
        "RCLONE_CONFIG_PROBAC_PASSWORD": clave,
        "VOLCADO_REMOTO": "probac:",
        "VOLCADO_PG_DUMP": str(falso),
        "VOLCADO_TMP": str(tmp_path),
        "CONTENIDO_FALSO": CONTENIDO.decode(),
    }
    return env, crudo


def _correr(env, **extra):
    return subprocess.run(["sh", str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True, timeout=60)


def _remoto(env, carpeta="volcados-servidor/"):
    r = subprocess.run(["rclone", "lsf", "probac:" + carpeta], env=env, capture_output=True, text=True)
    return sorted(r.stdout.split())


def test_sube_el_volcado_cifrado_y_lo_deja_legible(tmp_path):
    env, crudo = _mundo(tmp_path)
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    assert r.returncode == 0, r.stdout + r.stderr
    assert _remoto(env) == ["expe-20261028-033000.dump"]
    # en disco el remoto está cifrado: ningún nombre ni contenido en claro
    todo = [p for p in crudo.rglob("*") if p.is_file()]
    assert todo and all("expe-2026" not in p.name for p in todo)
    assert all(CONTENIDO[:16] not in p.read_bytes() for p in todo)
    bajado = tmp_path / "bajado.dump"
    subprocess.run(["rclone", "copyto", "probac:volcados-servidor/expe-20261028-033000.dump", str(bajado)], env=env, check=True)
    assert bajado.read_bytes() == CONTENIDO


def test_la_copia_sale_con_la_configuracion_y_el_home_de_solo_lectura(tmp_path):
    """Lo que `ProtectSystem=strict` le deja a `expe-dump`: no puede escribir `rclone.conf` ni su `HOME` (`/opt/expe`)."""
    env, _ = _mundo(tmp_path)
    casa = tmp_path / "casa"
    casa.mkdir()
    casa.chmod(0o500)
    (tmp_path / "rclone.conf").chmod(0o400)
    r = _correr(env, VOLCADO_AHORA="20261028-033000", HOME=str(casa))
    casa.chmod(0o700)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _remoto(env) == ["expe-20261028-033000.dump"]
    assert not list(casa.iterdir())


def test_la_retencion_borra_lo_de_mas_de_15_dias_y_nada_mas_nuevo(tmp_path):
    env, _ = _mundo(tmp_path)
    for marca in ("20261010-033000", "20261012-033000", "20261013-033000", "20261020-033000", "20261027-033000"):
        r = _correr(env, VOLCADO_AHORA=marca, VOLCADO_DIAS="3650")
        assert r.returncode == 0, r.stdout
    # un archivo ajeno en la carpeta no se toca aunque sea viejo
    ajeno = tmp_path / "ajeno.txt"
    ajeno.write_text("x")
    subprocess.run(["rclone", "copyto", str(ajeno), "probac:volcados-servidor/notas-viejas.txt"], env=env, check=True)
    # hoy es el 28/10 a las 03:30: corte = 13/10 03:30 -> sobreviven 13/10 03:30 (no es MENOR que el corte) y lo posterior
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    assert r.returncode == 0, r.stdout
    assert _remoto(env) == ["expe-20261013-033000.dump", "expe-20261020-033000.dump", "expe-20261027-033000.dump",
                            "expe-20261028-033000.dump", "notas-viejas.txt"]
    assert "borrados 2" in r.stdout


def test_con_el_remoto_inalcanzable_sale_distinto_de_cero(tmp_path):
    env, _ = _mundo(tmp_path)
    env["RCLONE_CONFIG_PROBAC_REMOTE"] = str(tmp_path / "no" / "existe" / "ni" / "se" / "puede" / "crear")
    # una carpeta bajo un archivo no se puede crear ni listar
    (tmp_path / "archivo").write_text("x")
    env["RCLONE_CONFIG_PROBAC_REMOTE"] = str(tmp_path / "archivo" / "adentro")
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    assert r.returncode != 0 and "falló" in r.stdout


def test_si_pg_dump_falla_no_sube_nada_y_sale_distinto_de_cero(tmp_path):
    env, _ = _mundo(tmp_path, pg_dump_ok=False)
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    assert r.returncode != 0 and "pg_dump falló" in r.stdout
    assert _remoto(env) == []


def test_sin_configuracion_falla_antes_de_hacer_nada(tmp_path):
    env, _ = _mundo(tmp_path)
    env.pop("DATABASE_URL")
    r = _correr(env)
    assert r.returncode == 2 and "DATABASE_URL" in r.stdout
    env2, _ = _mundo(tmp_path / "otro") if (tmp_path / "otro").mkdir() is None else (None, None)
    env2["RCLONE_CONFIG"] = str(tmp_path / "no-esta.conf")
    r2 = _correr(env2)
    assert r2.returncode == 2


def test_el_log_no_lleva_la_cadena_de_conexion_ni_el_contenido(tmp_path):
    env, _ = _mundo(tmp_path)
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    salida = r.stdout + r.stderr
    assert "postgresql://" not in salida and "nadie" not in salida and CONTENIDO[:16].decode() not in salida
    texto = SCRIPT.read_text(encoding="utf-8")
    assert "echo \"$DATABASE_URL" not in texto and "echo $DATABASE_URL" not in texto


def test_la_unit_y_el_timer_estan_y_el_latido_se_llama_expe_dump():
    unit = (RAIZ / "despliegue" / "systemd" / "expe-dump.service").read_text(encoding="utf-8")
    timer = (RAIZ / "despliegue" / "systemd" / "expe-dump.timer").read_text(encoding="utf-8")
    assert "OnFailure=expe-caido@%n.service" in unit
    assert "ExecStopPost=-/opt/expe/.venv/bin/python -m latido %n" in unit
    assert "RCLONE_CONFIG=/etc/expe/rclone.conf" in unit
    assert "OnCalendar=*-*-* 03:30:00 America/Montevideo" in timer and "Persistent=true" in timer
    from latido import nombre_de
    assert nombre_de("expe-dump.service") == "expe-dump"


def _rclone_que_falla_en(tmp_path, env, subcomando, imprime=None):
    """Un `rclone` delante en el PATH que falla (o miente) en un subcomando y delega el resto en el de verdad."""
    real = shutil.which("rclone")
    carp = tmp_path / "bin"
    carp.mkdir(exist_ok=True)
    cuerpo = f'#!/bin/sh\nif [ "$1" = {subcomando} ]; then\n'
    cuerpo += f"  echo '{imprime}'; exit 0\n" if imprime else "  exit 1\n"
    cuerpo += f'fi\nexec {real} "$@"\n'
    (carp / "rclone").write_text(cuerpo)
    (carp / "rclone").chmod(0o755)
    return {**env, "PATH": f"{carp}:{env['PATH']}"}


def test_si_el_tamano_subido_no_coincide_no_se_da_por_subido(tmp_path):
    env, _ = _mundo(tmp_path)
    env = _rclone_que_falla_en(tmp_path, env, "size", imprime='{"count":1,"bytes":1}')
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    assert r.returncode != 0 and "no coincide" in r.stdout


def test_si_el_borrado_de_lo_viejo_falla_sale_distinto_de_cero(tmp_path):
    env, _ = _mundo(tmp_path)
    assert _correr(env, VOLCADO_AHORA="20261001-033000", VOLCADO_DIAS="3650").returncode == 0
    env = _rclone_que_falla_en(tmp_path, env, "deletefile")
    r = _correr(env, VOLCADO_AHORA="20261028-033000")
    assert r.returncode != 0 and "fallos 1" in r.stdout
