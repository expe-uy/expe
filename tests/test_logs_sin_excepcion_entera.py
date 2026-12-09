"""B1011 (hallazgo 3 de B1005): los `log.*` de producción que reciben la excepción entera.

El mensaje de una excepción puede traer datos que la sección 3 no deja loguear (la URL con una IUE ajena, el cuerpo de
una respuesta, un valor de la base). Por defecto, un log dentro de un `except` loguea `type(e).__name__`. Cada log que
pasa la excepción entera tiene que estar en `PERMITIDOS`, con el motivo por el que su mensaje no trae datos. Un log
nuevo con la excepción entera falla este test hasta que alguien lo justifique acá."""
import ast
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
NIVELES = {"debug", "info", "warning", "error", "critical", "exception"}
FUERA = ("tests/", "docs/", "local/", "scripts/", "publico/")

# (archivo, texto del primer argumento del log) -> por qué el mensaje no trae datos.
PERMITIDOS = {
    ("llano_ia.py", "llano: la API contestó con error: %s"):
        "`ErrorAPI` ya viene limpia de la clave y del texto (B962, `_error_de_la_api`)",
    ("worker/chequeo.py", "%s: fallo de consulta: %s: %s"):
        "el mensaje de la consulta al PJ nunca trae el cuerpo de la respuesta (B676, test_b676_log_del_chequeo)",
    ("telegram/api.py", "no se pudo leer el menú de comandos: %s"): "`TelegramError` lleva método y código, no texto de usuario",
    ("telegram/api.py", "no se pudo publicar el menú de comandos: %s"): "ídem",
    ("telegram/api.py", "no se pudo publicar %s: %s"): "ídem",
    ("telegram/api.py", "Telegram rechazó el formato; el mensaje sale sin marcas: %s"):
        "descripción de la API de Telegram sobre el formato, sin el texto enviado",
    ("sender/envio.py", "sin transporte de mail (%s)"): "falla de configuración del transporte, sin datos de personas",
    ("sender/envio.py", "sin transporte de mail (%s). Los envíos de ese canal van a quedar FALLIDOS y se ven en el resumen diario."):
        "ídem: armar `TransporteSES` solo lee credenciales y región del entorno",
    ("web/app.py", "SIN CORREO: %s. La página anda; el alta por web no puede mandar la verificación."): "ídem",
    ("telegram/api.py", "no se pudo acusar el botón (%s); la respuesta ya salió por el mensaje"):
        "`TelegramError`: método, código y descripción de Telegram, censurada del token (`censurar`)",
    ("telegram/api.py", "sin respuesta de Telegram en %s (%s); reintento %d de %d en %s s"): "ídem",
    ("telegram/adaptador.py", "sin respuesta de Telegram (%s); reintento en %s s"): "ídem",
    ("esquema.py", "migraciones: no se pudo revisar el esquema (%s)"):
        "`psycopg.Error` al leer solo el catálogo y los permisos (`revisar`, `_revisar_permisos`), sin filas de datos",
}


def _archivos():
    salida = subprocess.check_output(["git", "ls-files", "*.py"], text=True, cwd=RAIZ).split()
    return [f for f in salida if not f.startswith(FUERA)]


def _logs_con_excepcion_entera(fuente):
    """[(línea, primer argumento)] de cada `log.*(...)` dentro de un `except ... as e` que recibe `e` sin `type(e)`."""
    hallados = []
    for h in ast.walk(ast.parse(fuente)):
        if not (isinstance(h, ast.ExceptHandler) and h.name):
            continue
        for c in ast.walk(h):
            if not (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in NIVELES
                    and isinstance(c.func.value, ast.Name) and c.func.value.id in ("log", "logger")):
                continue
            for a in c.args[1:] + [k.value for k in c.keywords]:
                usa = any(isinstance(n, ast.Name) and n.id == h.name for n in ast.walk(a))
                solo_tipo = f"type({h.name})" in ast.unparse(a)
                if usa and not solo_tipo:
                    primero = c.args[0].value if c.args and isinstance(c.args[0], ast.Constant) else "?"
                    hallados.append((c.lineno, primero))
    return hallados


def _encontrados():
    out = set()
    for f in _archivos():
        for _, msg in _logs_con_excepcion_entera((RAIZ / f).read_text()):
            out.add((f, msg))
    return out


def test_ningun_log_nuevo_recibe_la_excepcion_entera():
    nuevos = sorted(_encontrados() - set(PERMITIDOS))
    assert not nuevos, (
        "log con la excepción entera sin justificar (usá type(e).__name__ o agregalo a PERMITIDOS con el motivo): "
        f"{nuevos}")


def test_lo_permitido_sigue_existiendo():
    viejos = sorted(set(PERMITIDOS) - _encontrados())
    assert not viejos, f"entradas de PERMITIDOS que ya no existen en el código; sacalas: {viejos}"


def test_el_detector_ve_la_excepcion_entera_y_no_el_tipo():
    malo = "try:\n    pass\nexcept Exception as e:\n    log.warning('x: %s', e)\n"
    bueno = "try:\n    pass\nexcept Exception as e:\n    log.warning('x: %s', type(e).__name__)\n"
    assert _logs_con_excepcion_entera(malo) == [(4, "x: %s")]
    assert _logs_con_excepcion_entera(bueno) == []
