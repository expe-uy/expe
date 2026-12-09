"""B540 (27/10/2026): `despliegue/auditoria_programados.sh` SOLO LEE. Corre como root en producción, así que lo sostiene este test.

Las mismas exigencias que el diagnóstico del servidor (B529), y dos más propias:
  - ninguna redirección a un archivo (`2>&1` y `2>/dev/null` están permitidas), ni `tee`, `rm`, `mv`, `cp`, `chmod`, `chown`, `ln`, `kill`, `dd`;
  - `systemctl` solo con subcomandos de lectura (`show`, `list-timers`, `list-unit-files`, `is-active`); nada de `curl`, `wget`, `pip install`;
  - NUNCA imprime una línea del journal: solo cuenta (`grep -c`), porque una línea puede traer una IUE o un nombre (R1, R8);
  - la línea que el responsable pega no lleva signo de pesos (regla del 27/10/2026: el importador de Google Docs toma dos en una línea como una ecuación);
  - sintaxis válida y cubre los ocho puntos que pidió la fila.
LO QUE NO CUBRE: que un comando de lectura tenga un efecto lateral propio; se leyó uno por uno.
"""
import pathlib
import re
import subprocess

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "despliegue" / "auditoria_programados.sh"


def _lineas_activas():
    return [l for l in SCRIPT.read_text(encoding="utf-8").splitlines() if l.strip() and not l.lstrip().startswith("#")]


def _sin_textos(linea):
    return re.sub(r'"[^"]*"|\'[^\']*\'', '""', linea)


def test_sintaxis_valida():
    assert subprocess.run(["sh", "-n", str(SCRIPT)], capture_output=True).returncode == 0


def test_ningun_comando_escribe():
    prohibidos = [r"(?<![&\d>])>>?(?!&)", r"\btee\b", r"\brm\b", r"\bmv\b", r"\bcp\b", r"\bchmod\b", r"\bchown\b", r"\bln\b", r"\bkill\b",
                  r"\bdd\b", r"\bsed\s+(-\w*i|--in-place)", r"\bfind\b.*(-delete|-exec)", r"\bcurl\b", r"\bwget\b", r"\bpip\s+install\b",
                  r"\bsystemctl\s+(start|stop|restart|reload|enable|disable|mask|unmask|daemon-reload|kill|edit|set-property|reset-failed)\b",
                  r"\bjournalctl\s+.*--(vacuum|rotate|flush)", r"\bcrontab\s+(-e|-r|[^-\s])", r"\batrm\b", r"\bread\b"]
    for linea in _lineas_activas():
        sin = _sin_textos(linea)
        for patron in prohibidos:
            assert not re.search(patron, sin), f"{patron!r} en: {linea}"


def test_del_journal_solo_se_cuenta_nunca_se_imprime_una_linea():
    for linea in _lineas_activas():
        if "journalctl" in linea and "--disk-usage" not in linea:
            assert re.search(r"grep\s+-c", linea), f"journalctl sin conteo: {linea}"


def test_la_linea_que_el_responsable_pega_no_lleva_signo_de_pesos():
    texto = SCRIPT.read_text(encoding="utf-8").splitlines()
    pegar = [l for l in texto if l.startswith("#   ssh ")]
    assert len(pegar) == 1, "tiene que haber UNA línea de uso con ssh"
    assert "$" not in pegar[0]


def test_no_toca_el_estado_del_vigia_mas_que_para_mirarlo():
    uso = [l for l in _lineas_activas() if "vigia.json" in l]
    assert uso and all(l.lstrip().startswith("stat ") for l in uso), uso


def test_cubre_lo_que_pidio_la_fila():
    t = SCRIPT.read_text(encoding="utf-8")
    for pieza in ("list-timers", "ExecMainStatus", "Result", "OnFailure", "Persistent", "TimersCalendar", "expe-caido@", "expe-vigia",
                  "vigia.json", "cron", "atq", "journalctl --disk-usage", "df -h", "7 days ago"):
        assert pieza in t, pieza
