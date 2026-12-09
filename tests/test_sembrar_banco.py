"""B373 (a): los datos sintéticos del banco. Todo inventado entero (R5), solo en una base de prueba (R6)."""
import bases
import pathlib
import sys

import psycopg
import pytest

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ))
import bases  # noqa: E402
import sembrar_banco  # noqa: E402
import verificar  # noqa: E402

BASE = bases.propia_de_la_carpeta("sembrar")
DSN = f"postgresql:///{BASE}"


@pytest.fixture
def base():
    assert bases.es_base_de_prueba(DSN)
    try:
        admin = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres")
    with admin:
        admin.execute(f'drop database if exists "{BASE}"')
        admin.execute(f'create database "{BASE}"')
        try:
            with psycopg.connect(DSN) as c:
                c.execute((RAIZ / "db" / "schema.sql").read_text())
            yield DSN
        finally:
            admin.execute(f'drop database if exists "{BASE}"')


def test_el_plan_es_determinista_y_distinto_con_otra_semilla():
    assert sembrar_banco.generar(10, 7) == sembrar_banco.generar(10, 7)
    assert sembrar_banco.generar(10, 7) != sembrar_banco.generar(10, 8)


def test_todo_lo_generado_es_inventado_entero():
    plan = sembrar_banco.generar(60, 3)
    iues = [i for c in plan for i in c["expedientes"]]
    assert len(iues) == len(set(iues)), "ninguna IUE repetida"
    for iue in iues:
        assert verificar.inventada(iue), f"{iue} no es de la familia inventada (R5)"
        assert iue.endswith("/2099")
    silabas = set(sembrar_banco.SILABAS)
    for c in plan:
        assert int(c["chat_id"]) >= sembrar_banco.CHAT_ID_BASE, "rango que Telegram no asigna"
        assert c["mail"].endswith("@banco.invalido")
        for apellidos, nombres in c["nombres"]:
            for palabra in (apellidos + " " + nombres).lower().split():
                resto = palabra
                while resto:
                    asoma = [s for s in silabas if resto.startswith(s)]
                    assert asoma, f"{palabra!r} no sale de las sílabas inventadas"
                    resto = resto[len(max(asoma, key=len)):]


@pytest.mark.parametrize("nombre", ["expe", "expe_dev", "expe_desarrollo", "produccion", "expe_prueba_final"])
def test_se_niega_a_sembrar_donde_no_es_una_base_de_prueba(nombre):
    with pytest.raises(SystemExit) as e:
        sembrar_banco._exigir_base_de_prueba(f"postgresql:///{nombre}")
    assert "no es una base de prueba" in str(e.value)


def test_siembra_y_limpia_solo_lo_suyo(base):
    with psycopg.connect(base) as c:
        # una cuenta "de otra persona", fuera del rango sintético: no se puede tocar
        ajeno = c.execute("insert into usuarios default values returning id").fetchone()[0]
        c.execute("insert into destinos (usuario_id, tipo, valor, optin_texto) values (%s, 'telegram', '12345', 'x')", (ajeno,))
        # y otra con un chat_id ALTO, como podría llegar a tenerlo una persona real: sin la marca, no se toca
        alto = c.execute("insert into usuarios default values returning id").fetchone()[0]
        c.execute("insert into destinos (usuario_id, tipo, valor, optin_texto) values (%s, 'telegram', '9000000123', 'real')", (alto,))
        plan = sembrar_banco.generar(12, 5)
        cuentas, exps, nombres = sembrar_banco.sembrar(c, plan)
        assert cuentas == 12
        assert exps == sum(len(p["expedientes"]) for p in plan) == c.execute("select count(*) from suscripciones").fetchone()[0]
        assert nombres == sum(len(p["nombres"]) for p in plan) == c.execute("select count(*) from edictos_seguimientos").fetchone()[0]
        assert c.execute("select count(*) from usuarios").fetchone()[0] == 14
        borradas, huerfanos = sembrar_banco.limpiar(c)
        assert borradas == 12 and huerfanos == len({i for p in plan for i in p["expedientes"]})
        assert sorted(c.execute("select id from usuarios").fetchall()) == sorted([(ajeno,), (alto,)]), \
            "solo queda lo que no era suyo, aunque su chat_id sea alto"
        assert c.execute("select count(*) from expedientes").fetchone()[0] == 0
        assert sembrar_banco.limpiar(c) == (0, 0), "limpiar dos veces no rompe"
