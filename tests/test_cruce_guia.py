"""El emparejamiento de la guía de oficinas contra la tabla de sedes (B141).

ESTO ES EL INSTRUMENTO, no el producto: de acá salen los números que decide
mirando el responsable, así que un error suyo no produce una pantalla rota,
produce un informe creíble y falso (14.3). Los casos son formas REALES de la
guía, copiadas de `local/guia/guia-2026-09-19.json`, que es dónde ya falló.

Los correos son institucionales del Poder Judicial y no son de ninguna persona.
"""
from scripts import cruce_guia as C


def test_una_ficha_que_junta_turnos_se_parte_en_uno_por_turno():
    """El caso que pasó el responsable: sin «de» antes del ordinal, y con los
    turnos salteados. Cortando por « de <ordinal>» la cabeza salía entera y la
    ficha no se expandía."""
    assert C.turnos_de("Juzgados Letrados de Rocha 1º, 2º y 6º Turnos") == [
        ("Juzgados Letrados de Rocha de 1º Turno", "1"),
        ("Juzgados Letrados de Rocha de 2º Turno", "2"),
        ("Juzgados Letrados de Rocha de 6º Turno", "6")]


def test_la_otra_forma_de_la_guia_da_lo_mismo():
    """La misma guía escribe «de Pando de 3º…»: el «de» de más no puede quedar
    en la cabeza, porque el nombre saldría con dos."""
    assert C.turnos_de("Juzgados Letrados de Pando de 3º, 4° y 6º Turnos") == [
        ("Juzgados Letrados de Pando de 3º Turno", "3"),
        ("Juzgados Letrados de Pando de 4º Turno", "4"),
        ("Juzgados Letrados de Pando de 6º Turno", "6")]


def test_un_turno_sin_ordinal_cuenta_igual():
    """«15º y 16 Turnos», tal cual está en la guía: el 16 sin marca de ordinal
    es un turno, y sin esto el Juzgado Letrado de Familia 16 quedaba sin par."""
    assert [t for _n, t in
            C.turnos_de("Juzgados Letrados de Familia de 15º y 16 Turnos")] == ["15", "16"]


def test_los_numeros_de_despues_de_turnos_no_son_turnos():
    """Lo que va después de la palabra «Turnos» no agrega turnos.

    ES UNA PRECAUCIÓN Y SE DICE: medido sobre las 515 fichas del 19/09/2026,
    **ninguna** cambia de resultado por este corte —«(TAF 1 y 2)» repite los
    números que ya estaban—. El título de abajo está CONSTRUIDO con la forma
    del paréntesis que la guía usa de verdad y un número que no es un turno,
    que es lo que pasaría con «(Ley 19.293)» o con un número de edificio."""
    assert [t for _n, t in C.turnos_de(
        "Tribunales de Apelaciones de Familia de 1º y 2º Turnos (TAF 7)")] == ["1", "2"]


def test_sin_ordinales_el_titulo_queda_como_esta():
    assert C.turnos_de("Juzgado de Paz Departamental de Pando") == [
        ("Juzgado de Paz Departamental de Pando", None)]


def test_el_correo_va_al_turno_que_lleva_su_numero():
    f = {"titulo": "Juzgados Letrados de Rocha 1º, 2º y 6º Turnos",
         "correo_electronico": ["jrocha1@poderjudicial.gub.uy",
                                "jrocha2@poderjudicial.gub.uy",
                                "jrocha6@poderjudicial.gub.uy"]}
    assert C.correo_del_turno(f, "6") == "jrocha6@poderjudicial.gub.uy"


def test_el_correo_no_se_reparte_por_orden():
    """Los turnos son 2, 4 y 8 y los correos son tres, pero uno es de la oficina
    de ejecución: repartir por orden le daba al turno 4 el correo del 8. Sin
    correo propio, sin correo."""
    f = {"titulo": "Juzgados Letrados de Paysandú de 2º, 4º y 8º Turnos y de "
                   "Ejecución y Vigilancia",
         "correo_electronico": ["jpaysandu2@poderjudicial.gub.uy",
                                "jpaysandu8@poderjudicial.gub.uy",
                                "jejecyvigpaysandu@poderjudicial.gub.uy"]}
    assert C.correo_del_turno(f, "2") == "jpaysandu2@poderjudicial.gub.uy"
    assert C.correo_del_turno(f, "4") is None


def test_un_correo_de_dos_turnos_no_es_de_ninguno():
    """Sección 2: un correo que figura para dos oficinas no se carga. Mostrar el
    correo de otro juzgado es peor que no mostrar ninguno."""
    f = {"titulo": "Juzgados Letrados en lo Penal Especializados en Crimen "
                   "Organizado de 1º y 2º Turnos",
         "correo_electronico": ["jespcrimenorg_1_2@poderjudicial.gub.uy",
                                "jespcrimenorg2@poderjudicial.gub.uy"]}
    assert C.correo_del_turno(f, "1") is None


def test_el_numero_del_turno_no_es_un_pedazo_de_otro_numero():
    """`jcivil10` no es del turno 1 aunque su nombre contenga un 1.

    CASO REAL DE LA GUÍA, y no una precaución: buscar el número como texto
    suelto deja al 10 sin correo —porque el 1 del otro turno también está
    adentro de `jcivil10`— y es uno de los dos correos que se pierden así."""
    f = {"titulo": "Juzgados Letrados en lo Civil de 1º y 10º Turnos",
         "correo_electronico": ["jcivil1@poderjudicial.gub.uy",
                                "jcivil10@poderjudicial.gub.uy"]}
    assert C.correo_del_turno(f, "1") == "jcivil1@poderjudicial.gub.uy"
    assert C.correo_del_turno(f, "10") == "jcivil10@poderjudicial.gub.uy"


def test_con_una_sola_oficina_y_un_solo_correo_es_suyo():
    f = {"titulo": "Juzgado Letrado de Pando 5º Turno",
         "correo_electronico": ["jpando5@poderjudicial.gub.uy"]}
    assert C.correo_del_turno(f, "5") == "jpando5@poderjudicial.gub.uy"


def test_la_misma_sede_escrita_de_dos_formas_da_la_misma_estructura():
    """Las dos fuentes son del mismo organismo y escriben distinto el mismo
    juzgado. La reescritura se aplica a los DOS lados, así que no decide a favor
    de ninguna: solo hace comparable lo que ya era lo mismo."""
    for guia, pdf in (
            ("Juzgado de Paz de la 10ª Sección de Florida", "Jdo.Paz 10 Secc. Florida"),
            ("Juzgado Letrado de Ciudad de la Costa de 1º Turno", "Jdo.Ldo. Ciudad la Costa 1 T"),
            ("Juzgado Letrado de Paso de los Toros de 2º Turno", "Jdo.Ldo. Paso los Toros 2 T")):
        assert C.estructura(guia) == C.estructura(pdf) is not None, guia


def test_lo_que_no_tiene_lugar_conocido_se_empareja_por_la_materia():
    """`clave_estructura` devuelve None sin lugar, y con razón: «letrado 2º
    turno» son decenas de juzgados. Pero «Ejecución y Vigilancia 2º Turno»
    identifica uno solo, y esta clave vive en el reporte y no en el producto."""
    assert (C.estructura("Juzgado Letrado de Ejecución y Vigilancia de 2º Turno")
            == C.estructura("Jdo.Ldo. Ejec. y Vig. 2 T") is not None)


def test_sin_lugar_y_sin_materia_no_se_empareja_nada():
    """Ante la duda, nada: una dirección equivocada manda a alguien a un juzgado
    que no es el suyo."""
    assert C.estructura("Juzgado Letrado de 2º Turno") is None


# --------------------------------------------------------------------------
# Completar lo vacío (`scripts/completar_sedes.py`)

class ConexionFalsa:
    """Lo único que `propuestas` le pide a la base: las filas de `sedes`."""

    def __init__(self, filas):
        self._filas = filas

    def execute(self, _sql):
        return self

    def fetchall(self):
        return self._filas


def _sede(**kv):
    fila = {"clave": "", "nombre": "", "estructura": None,
            "direccion": None, "telefono": None, "mail": None}
    fila.update(kv)
    return fila


def test_solo_se_propone_lo_que_esta_vacio():
    """El enfoque entero: completar, no reemplazar. Una sede que ya tiene el
    correo no aparece ni para mirar, y una que no lo tiene sí."""
    from scripts import completar_sedes as CS
    fichas = [{"titulo": "Juzgados Letrados de Rocha 1º, 2º y 6º Turnos",
               "direccion": "Lavalleja 156",
               "telefono": "1907 internos 8761 - 8762",
               "correo_electronico": ["jrocha1@poderjudicial.gub.uy",
                                      "jrocha2@poderjudicial.gub.uy",
                                      "jrocha6@poderjudicial.gub.uy"]}]
    lleno = _sede(nombre="Jdo.Ldo. Rocha 1 T", direccion="Otra 100",
                  telefono="algo", mail="otro@poderjudicial.gub.uy")
    vacio = _sede(nombre="Jdo.Ldo. Rocha 2 T", direccion="Otra 100",
                  telefono="algo")
    salida = CS.propuestas(ConexionFalsa([lleno, vacio]), fichas)
    assert [(s["nombre"], campo, valor) for s, campo, valor, _f in salida] == [
        ("Jdo.Ldo. Rocha 2 T", "mail", "jrocha2@poderjudicial.gub.uy")]


def test_ningun_script_tiene_escrita_una_ruta_de_la_mac():
    """B211: `cruce_guia.GUIA` era `/home/usuario/...`, y en el servidor
    `completar_sedes` no encontraba la guía sin que nada fallara a la vista.
    Se mira con `ast` para que un comentario que cuenta el caso no cuente."""
    import ast
    import pathlib
    malas = []
    for p in sorted(pathlib.Path("scripts").glob("*.py")):
        for nodo in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if (isinstance(nodo, ast.Constant) and isinstance(nodo.value, str)
                    and nodo.value.startswith("/Users/")):
                malas.append(f"{p}:{nodo.lineno}")
    assert not malas, f"rutas de la Mac escritas a mano: {malas}"


def test_la_guia_se_lee_de_la_ruta_que_se_le_pasa(tmp_path):
    """`completar_sedes --guia` tiene que llegar a `fichas`: si la ruta se
    ignorara, en el servidor se leería la de por defecto, que no está."""
    import json
    guia = tmp_path / "guia.json"
    guia.write_text(json.dumps({"fichas": [{"titulo": "inventada"}]}),
                    encoding="utf-8")
    assert C.fichas(guia) == [{"titulo": "inventada"}]
    assert C.GUIA.is_relative_to(C.RAIZ)


# --------------------------------------------------------------------------
# B389: el teléfono en línea reemplaza al cargado, en cuatro sedes

class ConexionTelefonos:
    def __init__(self, tabla):
        self.tabla = tabla

    def execute(self, _sql, params):
        self._fila = self.tabla.get(params[0])
        return self

    def fetchone(self):
        return self._fila


def test_el_telefono_en_linea_reemplaza_solo_si_difiere():
    from scripts import completar_sedes as CS
    assert len(CS.TELEFONO_EN_LINEA) == 4
    tabla = {c: {"nombre": c, "telefono": "viejo"} for c in CS.TELEFONO_EN_LINEA}
    una = next(iter(CS.TELEFONO_EN_LINEA))
    tabla[una]["telefono"] = CS.TELEFONO_EN_LINEA[una]
    salida = CS.telefonos_en_linea(ConexionTelefonos(tabla))
    assert len(salida) == 3 and una not in [c for _n, c, _a, _v in salida]
    assert all(a == "viejo" and n == CS.TELEFONO_EN_LINEA[c]
               for _nom, c, a, n in salida)
    assert CS.telefonos_en_linea(ConexionTelefonos({})) == []
