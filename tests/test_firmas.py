"""La clave de las firmas del antiabuso (`firmas.py`): propia, larga, obligatoria en producción y distinta en cada uso."""
import pathlib
import subprocess
import sys

import pytest

import firmas

RAIZ = pathlib.Path(__file__).resolve().parents[1]
CLAVE_BUENA = "ab" * 32


def test_en_produccion_sin_la_variable_es_un_error_dicho():
    with pytest.raises(RuntimeError, match=firmas.VARIABLE):
        firmas.leer_clave({"DATABASE_URL": "postgresql:///expe"})


def test_fuera_de_produccion_sin_la_variable_no_hay_clave_y_se_usa_una_al_azar():
    assert firmas.leer_clave({}) is None
    assert firmas.leer_clave({"DATABASE_URL": "postgresql:///expe_prueba"}) is None


def test_una_clave_corta_es_un_error_dicho_en_cualquier_entorno():
    with pytest.raises(RuntimeError, match="demasiado corta"):
        firmas.leer_clave({firmas.VARIABLE: "corta"})
    with pytest.raises(RuntimeError, match="demasiado corta"):
        firmas.leer_clave({firmas.VARIABLE: "a" * 63, "DATABASE_URL": "postgresql:///expe"})


def test_una_clave_larga_se_lee_con_o_sin_produccion():
    assert firmas.leer_clave({firmas.VARIABLE: CLAVE_BUENA, "DATABASE_URL": "postgresql:///expe"}) == CLAVE_BUENA.encode()
    assert firmas.leer_clave({firmas.VARIABLE: CLAVE_BUENA + "\n"}) == CLAVE_BUENA.encode()


def test_cada_uso_firma_con_su_propia_subclave():
    assert firmas.firmar("uno", "texto") == firmas.firmar("uno", "texto")
    assert firmas.firmar("uno", "texto") != firmas.firmar("otro", "texto")
    assert firmas.firmar("uno", "texto") != firmas.firmar("uno", "otro texto")


def test_ningun_modulo_deriva_una_clave_de_la_base():
    """Recorre TODO el código de producción: solo `firmas.py` (que mira si la base es de pruebas) y `bases.py` (que hashea el nombre de una carpeta)
    pueden nombrar `DATABASE_URL` y a la vez un hash o un HMAC."""
    ls = subprocess.run(["git", "ls-files", "*.py"], cwd=RAIZ, capture_output=True, text=True, check=True).stdout.split()
    fuera = {"tests", "scripts", "informes", "db", "docs", ".claude", "migraciones"}
    malos = []
    for nombre in ls:
        if set(pathlib.PurePath(nombre).parts[:-1]) & fuera or nombre in ("firmas.py", "bases.py"):
            continue
        fuente = (RAIZ / nombre).read_text(encoding="utf-8")
        if "DATABASE_URL" in fuente and ("hashlib" in fuente or "hmac" in fuente):
            malos.append(nombre)
    assert not malos, malos
    assert "hmac" not in (RAIZ / "bases.py").read_text(encoding="utf-8")


def _importar_web(entorno):
    base = {"PATH": "/usr/bin:/bin", "HOME": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "BASE_URL": "https://ejemplo.invalido"}
    return subprocess.run([sys.executable, "-c", "import web.app"], cwd=RAIZ, env={**base, **entorno}, capture_output=True, text=True, timeout=120)


def test_el_servidor_web_de_produccion_no_arranca_sin_la_clave_y_con_ella_si():
    sin = _importar_web({"DATABASE_URL": "postgresql:///expe"})
    assert sin.returncode != 0 and firmas.VARIABLE in sin.stderr
    con = _importar_web({"DATABASE_URL": "postgresql:///expe", firmas.VARIABLE: CLAVE_BUENA})
    assert con.returncode == 0, con.stderr[-800:]


def test_ningun_log_de_la_web_lleva_un_correo_entero():
    """Solo el dominio (sección 3, qué puede aparecer en un log): una llamada a log o a `errores.loguear` que recibe `email` sin pasar por `rpartition`."""
    import re
    patron = re.compile(r"(\blog\w*\.(info|warning|error|debug|exception)\(|errores\.loguear\()")
    malas = []
    for ruta in sorted((RAIZ / "web").glob("*.py")):
        lineas = ruta.read_text(encoding="utf-8").splitlines()
        for i, linea in enumerate(lineas):
            if patron.search(linea):
                llamada = " ".join(lineas[i:i + 3])
                if re.search(r"\b(email|correo)\b\s*[,)]", llamada) and "rpartition" not in llamada:
                    malas.append(f"{ruta.name}:{i + 1}")
    assert not malas, malas


def test_el_readme_de_despliegue_no_trae_datos_de_acceso_al_servidor():
    """Ni el usuario administrador, ni la llave, ni el comando de entrada, ni el proveedor y la región de la máquina: el repositorio se publica."""
    texto = (RAIZ / "despliegue" / "README.md").read_text(encoding="utf-8")
    for prohibido in ("ssh -i", ".pem", "admin@", "Lightsail", "sa-east-1"):
        assert prohibido not in texto, prohibido


def test_dos_procesos_con_la_misma_variable_firman_igual_y_con_otra_firman_distinto():
    """Los dos workers de gunicorn leen la misma clave del archivo de entorno: si `firmar` ignorara la variable, una ficha de un worker no valdría en el otro."""
    codigo = "import firmas; print(firmas.firmar('uso', 'texto'))"
    base = {"PATH": "/usr/bin:/bin", "HOME": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1"}

    def firma(clave):
        r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, env={**base, firmas.VARIABLE: clave}, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-500:]
        return r.stdout.strip()

    assert firma(CLAVE_BUENA) == firma(CLAVE_BUENA)
    assert firma(CLAVE_BUENA) != firma("cd" * 32)


def test_la_clave_del_entorno_es_la_que_firma():
    import hashlib
    import hmac
    sub = hmac.new(firmas._CLAVE, b"expe-firmas|uso", hashlib.sha256).digest()
    esperada = hmac.new(sub, b"texto", hashlib.sha256).hexdigest()[:32]
    assert firmas.firmar("uso", "texto") == esperada
