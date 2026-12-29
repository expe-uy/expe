"""El `.env.example` de la copia pública nombra todas las variables de entorno que lee el código de la aplicación.

Quien llega de afuera copia ese archivo para configurar su entorno: una variable que el código lee y el archivo no nombra es una
configuración que nadie va a encontrar. Las que no son configuración (interruptores de prueba, datos que pone el sistema) están
abajo con su motivo.
"""
import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EJEMPLO = RAIZ / ".env.example"

NO_SON_CONFIGURACION = {
    "REMOTE_ADDR": "lo pone el servidor web en cada pedido",
    "HTTP_X_REAL_IP": "lo pone el proxy inverso en cada pedido",
    "PATH_INFO": "lo pone el servidor web en cada pedido",
    "SERVICE_RESULT": "la pone systemd al correr una unidad",
    "EXPE_LOCK_LECTURA": "interruptor interno del taller",
    "PYTEST_XDIST_WORKER": "B1037: la pone pytest-xdist en cada worker; no es configuración",
    "EXPE_PJ_INVENTADO": "B732: solo del banco (local/prueba.env); en producción no va, y si va el guardia se niega",
    "ANTHROPIC_API_KEY": "B967: un secreto; en producción va en /etc/expe/env y nunca en un archivo del repo",
    "EXPE_LLANO_IA": "B967: interruptor de producción, lo prende el responsable en /etc/expe/env",
    "EXPE_PJ_INVENTADO_ESTADO": "B732: dónde guarda el banco el paso de cada escenario inventado",
    "EXPE_PDF_SIN_HIJO": "interruptor interno de las pruebas",
    "NO_PROXY": "la fija el corte de red de las pruebas (`conftest.py`)",
    "AWS_SHARED_CREDENTIALS_FILE": "la fija el corte de red de las pruebas (`conftest.py`)",
    "AWS_CONFIG_FILE": "la fija el corte de red de las pruebas (`conftest.py`)",
    "AWS_EC2_METADATA_DISABLED": "la fija el corte de red de las pruebas (`conftest.py`)",
    "EXPE_CONTRATO_PJ": "interruptor de las pruebas: deja salir a la red a la del contrato con el PJ",
    "COLA_DIR": "solo del taller: la carpeta de la cola que lee el hook de barreras",
    "COLA_SESION": "solo del taller: la marca de la sesión de la cola que lee el hook de barreras",
    "DATABASE_URL_TEST": "solo la usan los tests",
    "IUE_PRUEBA": "solo la usan los tests",
    "BOT_USUARIO_PRUEBA": "solo la usan los tests",
    "BOT_PUBLICO_PRUEBA": "interruptor del banco de pruebas",
    "ALTA_WEB_ACTIVA_PRUEBA": "interruptor del banco de pruebas",
    "ALTA_RESULTADO_PRIMERO_PRUEBA": "interruptor del banco de pruebas",
    "EDICTOS_ACTIVO_PRUEBA": "interruptor del banco de pruebas",
    "EDICTOS_ACTIVO_PRODUCCION": "interruptor de producción: lo fija el despliegue",
    "EDICTOS_MESES_PRUEBA": "interruptor del banco de pruebas",
    "EDICTOS_SIN_LIMITES_PRUEBA": "interruptor del banco de pruebas",
    "LENGUAJE_ACTIVO": "interruptor de producción: lo fija el despliegue",
    "LATIDO_ESTADO": "ruta de un archivo de estado del servidor",
    "VIGIA_ESTADO": "ruta de un archivo de estado del servidor",
    "PJ_USER_AGENT": "lo fija el proceso al arrancar con la identificación de la instancia",
    "NOMBRE_INSTANCIA": "variable de la función Lambda de reinicio, no de la aplicación",
    "TEMA_AVISO": "variable de la función Lambda de reinicio, no de la aplicación",
    "URL_SALUD": "variable de la función Lambda de reinicio, no de la aplicación",
    "PARAMETRO_ESTADO": "variable de la función Lambda de reinicio, no de la aplicación",
}


def _variables_que_lee_el_codigo():
    archivos = subprocess.run(["git", "ls-files", "*.py"], cwd=RAIZ, capture_output=True, text=True, check=True).stdout.split()
    archivos = [a for a in archivos if not a.startswith("docs/")]   # Lo archivado del taller no corre
    encontradas = {}
    for f in archivos:
        if f.startswith(("tests/", "scripts/")):
            continue
        texto = (RAIZ / f).read_text(encoding="utf-8")
        for m in re.finditer(r"""(?:environ(?:\.get)?|getenv|entorno(?:\.get)?)\s*[(\[]\s*["']([A-Z][A-Z0-9_]+)["']""", texto):
            encontradas.setdefault(m.group(1), f)
    return encontradas


def test_el_env_example_nombra_todas_las_variables_de_configuracion():
    ejemplo = EJEMPLO.read_text(encoding="utf-8")
    nombradas = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", ejemplo, re.M))
    faltan = {v: f for v, f in _variables_que_lee_el_codigo().items() if v not in nombradas and v not in NO_SON_CONFIGURACION}
    assert not faltan, f"el código lee variables que `.env.example` no nombra (agregalas, o ponelas en NO_SON_CONFIGURACION con su motivo): {faltan}"


def test_lo_que_se_declara_que_no_es_configuracion_existe_todavia():
    leidas = _variables_que_lee_el_codigo()
    # Quien lee las «solo del taller» no se publica: en la copia pública su falta no dice nada.
    en_el_taller = (RAIZ / "CLAUDE.md").exists()
    sobran = sorted(v for v, motivo in NO_SON_CONFIGURACION.items()
                    if v not in leidas and (en_el_taller or not motivo.startswith("solo del taller")))
    assert not sobran, f"ya nadie lee estas variables, sacalas de la lista: {sobran}"
