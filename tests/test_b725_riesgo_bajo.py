"""El freno de riesgo bajo (bandeja 21/11/2026 15:38): un cambio que no toca nada de `despliegue/riesgo_alto.txt`
se despliega con la suite y el CI en verde, sin esperar el catálogo. Se corre el bloque REAL de `desplegar.sh`
con git de verdad, como `test_catalogo_aparte.py`, y el `riesgo_bajo.py` real copiado al servidor de juguete."""
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import riesgo_bajo  # noqa: E402
from tests.taller_marca import solo_en_el_taller

RAIZ = pathlib.Path(__file__).resolve().parents[1]
DESPLEGAR = (RAIZ / "despliegue" / "desplegar.sh").read_text(encoding="utf-8")
LISTA = (RAIZ / riesgo_bajo.LISTA).read_text(encoding="utf-8")


def _git(cwd, *a):
    r = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _diff(archivo, viejo, nuevo):
    return (f"diff --git a/{archivo} b/{archivo}\n--- a/{archivo}\n+++ b/{archivo}\n@@ -1 +1 @@\n"
            f"-{viejo}\n+{nuevo}\n")


def test_un_cambio_de_plantilla_o_de_texto_es_de_riesgo_bajo():
    d = _diff("web/plantillas/faqs.html", "<p>Hola</p>", "<p>Buen día</p>") + _diff("textos.py", 'A = "x"', 'A = "y"')
    assert riesgo_bajo.motivos(["web/plantillas/faqs.html", "textos.py"], d, LISTA) == []


def test_la_base_las_llaves_y_una_ruta_con_token_no_son_de_riesgo_bajo():
    for ruta in ("db/migraciones/039_algo.py", "politicas.py", "despliegue/desplegar.sh", "requirements.txt",
                 "bot/repositorio.py", "edictos.py", "firmas.py", ".github/workflows/ci.yml"):
        assert riesgo_bajo.motivos([ruta], "", LISTA) == [f"{ruta}: es una ruta de la lista"], ruta
    for nuevo in ('    @app.route("/v/<token>")', '    t = request.args["token"]', "    firmar_token(x)"):
        m = riesgo_bajo.motivos(["web/app.py"], _diff("web/app.py", "    pass", nuevo), LISTA)
        assert len(m) == 1 and m[0].startswith("web/app.py: cambia una línea con «") and "token" in m[0], nuevo
    # La palabra en una frase no es un token: un comentario que la nombra no saca el cambio del riesgo bajo.
    assert riesgo_bajo.motivos(["web/app.py"], _diff("web/app.py", "x", "    # una ruta con token no"), LISTA) == []
    # Las pruebas no se miran por línea: lo que encaja ahí encaja en lo que prueban.
    assert riesgo_bajo.motivos(["tests/test_x.py"], _diff("tests/test_x.py", "x", 'f("/v/<token>")'), LISTA) == []
    # Una línea sacada que empieza con «-- » es contenido, no el nombre de otro archivo.
    d = _diff("web/plantillas/x.html", "-- carátula", "nada")
    assert riesgo_bajo.motivos(["web/plantillas/x.html"], d, LISTA) == [
        "web/plantillas/x.html: cambia una línea con «car[aá]tula»"]


def test_una_lista_sin_patrones_se_niega_y_no_deja_pasar_todo():
    try:
        riesgo_bajo.motivos(["db/x.py"], "", "# vacía\n")
    except ValueError:
        return
    raise AssertionError("una lista vacía dejaba pasar cualquier cosa")


@solo_en_el_taller
def test_la_lista_vive_en_un_solo_lugar():
    """El guion del despliegue y `cerrar.py` la leen; ninguno trae una copia de los patrones."""
    patrones = [linea.split(" ", 1)[1] for linea in LISTA.splitlines() if linea.startswith(("ruta ", "linea "))]
    assert len(patrones) > 20
    cerrar = (RAIZ / "scripts" / "cerrar.py").read_text(encoding="utf-8")
    assert "riesgo_alto.txt" in DESPLEGAR and "riesgo_bajo.del_indice(" in cerrar
    for p in ("^politicas\\.py$", "^firmas\\.py$", "content-security-policy", "car[aá]tula"):
        assert p in patrones and p not in DESPLEGAR and p not in cerrar, p


def _mundo(tmp_path):
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    w = tmp_path / "w"
    _git(tmp_path, "clone", "-q", str(origin), str(w))
    for k, v in (("user.email", "p@p"), ("user.name", "p")):
        _git(w, "config", k, v)
    (w / "despliegue").mkdir()
    (w / "scripts").mkdir()
    (w / "web" / "plantillas").mkdir(parents=True)
    shutil.copy(RAIZ / riesgo_bajo.LISTA, w / riesgo_bajo.LISTA)
    shutil.copy(RAIZ / "scripts" / "riesgo_bajo.py", w / "scripts" / "riesgo_bajo.py")
    (w / "web" / "plantillas" / "faqs.html").write_text("<p>Hola</p>\n")
    return w, _commit(w, "uno")


def _commit(w, mensaje, archivos=None):
    for nombre, texto in (archivos or {}).items():
        (w / nombre).parent.mkdir(parents=True, exist_ok=True)
        (w / nombre).write_text(texto)
    _git(w, "add", ".")
    _git(w, "commit", "-q", "-m", mensaje)
    _git(w, "push", "-q", "origin", "main")
    return _git(w, "rev-parse", "HEAD")


def _frena(w, antes, nuevo):
    _git(w, "fetch", "-q", "origin")
    m = re.search(r"# RIESGO-BAJO-INICIO\n(.*?)# RIESGO-BAJO-FIN", DESPLEGAR, re.S)
    assert m, "desplegar.sh no trae el bloque de riesgo bajo"
    guion = (f'REPO="{w}"\ng() {{ git -C "{w}" "$@"; }}\npy_expe() {{ "{sys.executable}" "$@"; }}\n'
             f"{m.group(1)}\nriesgo_bajo_frena {antes} {nuevo}\n")
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    return r.returncode != 0, r.stderr


def test_una_plantilla_con_el_ci_verde_pasa_y_sin_el_ci_no(tmp_path):
    w, uno = _mundo(tmp_path)
    dos = _commit(w, "dos", {"web/plantillas/faqs.html": "<p>Buen día</p>\n"})
    frena, err = _frena(w, uno, dos)
    assert frena and "ci-verde" in err, "sin el CI, no pasa"
    _git(w, "push", "-q", "origin", f"{dos}:refs/heads/ci-verde")
    assert _frena(w, uno, dos) == (False, "riesgo bajo\n")
    tres = _commit(w, "tres", {"informes/notas.md": "solo texto\n"})
    assert _frena(w, uno, tres)[0] is False, "un documento de informes/ no corre el CI y no lo espera"
    cuatro = _commit(w, "cuatro", {"web/plantillas/faqs.html": "<p>Chau</p>\n"})
    frena, err = _frena(w, uno, cuatro)
    assert frena and "web/plantillas/faqs.html" in err and "el CI todavía no pasó" in err


def test_la_base_o_las_llaves_se_niegan_aunque_el_ci_este_verde(tmp_path):
    w, uno = _mundo(tmp_path)
    for archivos in ({"db/migraciones/039_algo.py": "x = 1\n"}, {"politicas.py": "TOPE = 3\n"},
                     {"web/app.py": '@app.route("/v/<token>")\n'}):
        nuevo = _commit(w, "otro", archivos)
        _git(w, "push", "-q", "--force", "origin", f"{nuevo}:refs/heads/ci-verde")
        frena, err = _frena(w, uno, nuevo)
        assert frena and list(archivos)[0] in err and "no es de riesgo bajo" in err, (archivos, err)


def test_sin_el_guion_en_la_version_que_corre_se_niega(tmp_path):
    w, _ = _mundo(tmp_path)
    (w / "scripts" / "riesgo_bajo.py").unlink()
    sin = _commit(w, "sin el guion")
    nuevo = _commit(w, "dos", {"web/plantillas/faqs.html": "<p>Buen día</p>\n"})
    _git(w, "push", "-q", "origin", f"{nuevo}:refs/heads/ci-verde")
    frena, err = _frena(w, sin, nuevo)
    assert frena and "no tiene scripts/riesgo_bajo.py" in err


def test_sin_la_bandera_el_freno_es_el_ci_y_no_el_catalogo():
    """B904 paso 7 (el responsable): desplegar es un comando, sin el catálogo de mutaciones adelante; el freno es el CI verde."""
    m = re.search(r"freno_del_despliegue\(\) \{\n(.*?)\n\}", DESPLEGAR, re.S)
    assert m and 'if [ "$riesgo_bajo" = si ]' in m.group(1) and 'ci_frena "$nuevo"' in m.group(1)
    assert 'riesgo_bajo_frena "$antes" "$nuevo"' in m.group(1)
    assert "riesgo_bajo=no\n" in DESPLEGAR
    assert "freno_del_despliegue || exit 9\n" in DESPLEGAR and "catalogo_frena" not in DESPLEGAR


def _frena_ci(w, nuevo):
    _git(w, "fetch", "-q", "origin")
    m = re.search(r"# RIESGO-BAJO-INICIO\n(.*?)# RIESGO-BAJO-FIN", DESPLEGAR, re.S)
    guion = f'g() {{ git -C "{w}" "$@"; }}\n{m.group(1)}\nci_frena {nuevo}\n'
    r = subprocess.run(["sh", "-c", guion], capture_output=True, text=True)
    return r.returncode != 0, r.stderr


def test_el_freno_del_ci_deja_pasar_la_base_si_el_ci_paso_y_frena_si_no(tmp_path):
    """Sin `--riesgo-bajo` una migración no se niega por la lista: la frena solo que el CI no haya pasado sobre ella."""
    w, uno = _mundo(tmp_path)
    nuevo = _commit(w, "migracion", {"db/migraciones/039_algo.py": "x = 1\n"})
    frena, err = _frena_ci(w, nuevo)
    assert frena and "ci-verde" in err
    _git(w, "push", "-q", "--force", "origin", f"{uno}:refs/heads/ci-verde")
    frena, err = _frena_ci(w, nuevo)
    assert frena and "db/migraciones/039_algo.py" in err
    _git(w, "push", "-q", "--force", "origin", f"{nuevo}:refs/heads/ci-verde")
    assert _frena_ci(w, nuevo)[0] is False


def test_con_el_pj_inventado_en_el_env_de_produccion_no_despliega(tmp_path):
    """B904: el PJ inventado avisaría movimientos falsos a personas reales. Se frena antes del respaldo y del código."""
    m = re.search(r"# PJ-INVENTADO-INICIO\n(.*?)# PJ-INVENTADO-FIN", DESPLEGAR, re.S)
    assert m and DESPLEGAR.index("# PJ-INVENTADO-INICIO") < DESPLEGAR.index("# --migrar: EL RESPALDO")
    env = tmp_path / "expe.env"
    for linea, frena in (("EXPE_PJ_INVENTADO=1", True), ("export EXPE_PJ_INVENTADO=1", True),
                         ("# EXPE_PJ_INVENTADO=1", False), ("DATABASE_URL=postgresql:///expe", False)):
        env.write_text(linea + "\n")
        r = subprocess.run(["sh", "-c", f'ENV_EXPE="{env}"\n{m.group(1)}\necho siguio\n'], capture_output=True, text=True)
        assert (r.returncode == 11) is frena and ("siguio" in r.stdout) is not frena, (linea, r)


def test_el_ci_publica_ci_verde_en_un_trabajo_aparte_y_solo_en_main():
    ci = (RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    trabajo = ci[ci.index("\n  ci-verde:\n"):]
    assert "needs: suite" in trabajo and "github.ref == 'refs/heads/main'" in trabajo
    assert "contents: write" in trabajo and "refs/heads/ci-verde" in trabajo
    assert ci.count("contents: write") == 1, "el permiso de escribir es solo del trabajo que publica"
