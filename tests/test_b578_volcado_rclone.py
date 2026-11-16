"""B578 (29/10/2026): la copia diaria dice POR QUÉ falla la subida (código y clase, sin nombres) y exige la versión de rclone que se probó (1.75).

Con un `rclone` y un `pg_dump` FALSOS en el PATH: no hace falta rclone de verdad ni red. Datos inventados (R5)."""
import os
import pathlib
import subprocess

RAIZ = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "volcado_diario.sh"

# el mensaje real de un 403 de S3 al escribir, con un nombre de archivo y de carpeta adentro que NO tienen que llegar al journal
ERROR_403 = ("2026/10/29 10:15:01 ERROR : volcados-servidor/expe-20261029-111041.dump: Failed to copy: operation error S3: PutObject, "
             "https response error StatusCode: 403, RequestID: ABC123, HostID: xyz, api error AccessDenied: Access Denied")


def _mundo(tmp_path, version="v1.75.2", error="", copyto_ok=False):
    """Un PATH con `rclone` y `pg_dump` falsos. `rclone version` dice `version`; `copyto` falla escribiendo `error` en stderr (o anda)."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (tmp_path / "rclone.conf").write_text("")
    (tmp_path / "error.txt").write_text(error)
    rclone = bin_ / "rclone"
    rclone.write_text(f'''#!/bin/sh
case "$1" in
  version) echo "rclone {version}"; echo "- os/version: ejemplo"; exit 0 ;;
  copyto) {"exit 0" if copyto_ok else 'cat "$ERROR_FALSO" >&2; exit 1'} ;;
  size) echo '{{"bytes": 5}}'; exit 0 ;;
  lsf) exit 0 ;;
esac
exit 0
''')
    rclone.chmod(0o755)
    pg = bin_ / "pg_dump"
    pg.write_text('#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -f ] && out=$2; shift; done\nprintf "datos" > "$out"\n')
    pg.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "DATABASE_URL": "postgresql://nadie@localhost/ninguna",
            "RCLONE_CONFIG": str(tmp_path / "rclone.conf"), "VOLCADO_TMP": str(tmp_path), "VOLCADO_AHORA": "20261029-111041",
            "ERROR_FALSO": str(tmp_path / "error.txt")}


def _correr(env):
    return subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


# --- (1) LA CAUSA DE LA SUBIDA -------------------------------------------------------------------------

def test_una_subida_con_403_dice_el_codigo_y_la_clase(tmp_path):
    r = _correr(_mundo(tmp_path, error=ERROR_403))
    assert r.returncode == 1
    assert "volcado: la subida falló" in r.stdout
    assert "volcado: causa: código 403, clase AccessDenied" in r.stdout, r.stdout


def test_la_causa_no_lleva_ningun_nombre_ni_ruta_ni_clave_del_mensaje_original(tmp_path):
    r = _correr(_mundo(tmp_path, error=ERROR_403))
    for no_sale in ("expe-2026", ".dump", "volcados-servidor", "RequestID", "ABC123", "xyz", "S3", "PutObject"):
        assert no_sale not in r.stdout + r.stderr, no_sale


def test_solo_cuenta_el_ultimo_renglon_del_error(tmp_path):
    error = "2026/10/29 ERROR : algo: StatusCode: 500, api error InternalError\n" + ERROR_403 + "\n\n"
    r = _correr(_mundo(tmp_path, error=error))
    assert "código 403, clase AccessDenied" in r.stdout, r.stdout


def test_un_error_que_no_se_reconoce_lo_dice_y_no_inventa(tmp_path):
    r = _correr(_mundo(tmp_path, error="ERROR : cosa rara de un nombre-de-archivo-privado.dump sin código"))
    assert "volcado: causa: código ?, clase desconocida" in r.stdout, r.stdout
    assert "privado" not in r.stdout


def test_un_error_de_clave_mal_ofuscada_se_nombra(tmp_path):
    r = _correr(_mundo(tmp_path, error="Failed to create file system: password is not valid: is it obscured?"))
    assert "clase is it obscured" in r.stdout, r.stdout


def test_una_subida_buena_no_escribe_causa(tmp_path):
    r = _correr(_mundo(tmp_path, copyto_ok=True))
    assert "causa:" not in r.stdout and "la subida falló" not in r.stdout


# --- (2) LA VERSIÓN MÍNIMA ------------------------------------------------------------------------------

def test_una_rclone_vieja_sale_con_2_y_un_mensaje_claro_antes_de_tocar_nada(tmp_path):
    r = _correr(_mundo(tmp_path, version="v1.60.1"))
    assert r.returncode == 2
    assert "1.60.1" in r.stdout and "1.75" in r.stdout and ".deb oficial" in r.stdout, r.stdout
    assert "subido" not in r.stdout and "la subida falló" not in r.stdout, "no llegó a subir ni a intentarlo"


def test_la_version_probada_y_las_mas_nuevas_pasan(tmp_path):
    for version in ("v1.75.2", "v1.75.0", "v1.76.0", "v2.0.1"):
        sub = tmp_path / version.replace(".", "_")
        sub.mkdir()
        r = _correr(_mundo(sub, version=version, copyto_ok=True))
        assert "no sirve" not in r.stdout, (version, r.stdout)


def test_una_version_que_no_se_lee_tambien_se_rechaza(tmp_path):
    r = _correr(_mundo(tmp_path, version="de-juguete"))
    assert r.returncode == 2 and "sin versión legible" in r.stdout, r.stdout


def test_la_version_minima_se_puede_fijar_para_probar(tmp_path):
    env = _mundo(tmp_path, version="v1.60.1", copyto_ok=True)
    r = _correr({**env, "VOLCADO_RCLONE_MIN": "1.50"})
    assert "no sirve" not in r.stdout, r.stdout


# --- (3) LOS PASOS ESCRITOS ----------------------------------------------------------------------------

def test_ningun_paso_vigente_copia_la_credencial_con_config_show_ni_instala_rclone_con_apt():
    """`rclone config show` REVELA la contraseña del `crypt` (medido el 29/10/2026: salió en claro y el servidor la rechazó: «is it obscured?»), y la
    `rclone` de apt (1.60.1) lista pero da 403 al escribir. Los pasos de la copia diaria usan el bloque crudo con `awk` y el `.deb` oficial."""
    import re
    for archivo in sorted((RAIZ / "informes").glob("PARA-*.md")) + sorted((RAIZ / "despliegue").rglob("*.md")):
        texto = archivo.read_text(encoding="utf-8")
        for renglon in texto.splitlines():
            if "config show" in renglon:
                assert re.search(r"nunca|NUNCA|no uses|revela|REVELA", renglon), f"{archivo.name}: usa `config show`: {renglon[:120]}"
            if re.search(r"apt(-get)? install[^\n]*rclone", renglon):
                assert re.search(r"nunca|NUNCA|no |1\.60", renglon), f"{archivo.name}: instala rclone con apt: {renglon[:120]}"
