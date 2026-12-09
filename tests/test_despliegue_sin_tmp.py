"""Ningún guion ni documento de `despliegue/` ejecuta algo de `/tmp`.

`/tmp` lo puede escribir cualquier usuario de la máquina: un archivo que se deja
ahí y después se ejecuta (y casi todo lo de `despliegue/` corre como root) se puede
cambiar en el medio. La copia va a `/run` con `mktemp`, o el contenido entra por
la entrada estándar.
"""
import pathlib
import re
from tests.taller_marca import solo_en_el_taller

RAIZ = pathlib.Path(__file__).resolve().parents[1]
DESPLIEGUE = RAIZ / "despliegue"
EJECUTA_DE_TMP = re.compile(r"(\bsh|\bexec|\bbash|python[0-9.]*|\binstall|\btar|pip)\b[^|;&\n]*/tmp/")

# Histórico: su `exit 1` corta antes de llegar a la copia a `/tmp`.
HISTORICO = DESPLIEGUE / "prender_edictos.sh"


def _archivos():
    return sorted(p for p in DESPLIEGUE.rglob("*")
                  if p.is_file() and p.suffix in {".sh", ".md", ".py", ".service", ".conf", ""})


def test_nada_de_despliegue_ejecuta_un_archivo_de_tmp():
    malas = []
    for p in _archivos():
        if p == HISTORICO:
            continue
        for n, linea in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if EJECUTA_DE_TMP.search(linea):
                malas.append(f"{p.relative_to(RAIZ)}:{n}: {linea.strip()}")
    assert not malas, "\n".join(malas)


@solo_en_el_taller
def test_el_historico_corta_antes_de_su_copia_a_tmp():
    texto = HISTORICO.read_text()
    assert texto.index("\nexit 1\n") < texto.index("/tmp/expe-prender-edictos.sh\n")


def test_el_patron_ve_lo_que_tiene_que_ver():
    assert EJECUTA_DE_TMP.search("sudo sh /tmp/d.sh")
    assert EJECUTA_DE_TMP.search("pip install -r /tmp/req.txt")
    assert EJECUTA_DE_TMP.search("sudo install -m 750 /tmp/x /usr/local/sbin/y")
    assert not EJECUTA_DE_TMP.search('D=$(sudo mktemp /run/expe-d.XXXXXX) && sudo sh "$D"')
    assert not EJECUTA_DE_TMP.search("rclone copyto remoto:volcado /tmp/expe-restaurar.dump")
