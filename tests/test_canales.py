"""B706 (bandeja 17/11/2026 11:30): la paridad entre canales es un test, no una auditoría (`canales.py`)."""
import canales
from bot import sesion
from web import app as mod_app


def _endpoints():
    app = mod_app.crear_app(dsn="postgresql://falso", sesion_pj=object(), transporte=None,
                            remitente="a@ej.uy", base_url="https://ej.uy")
    return {r.endpoint for r in app.url_map.iter_rules()}


def _comandos_del_bot():
    return set(sesion._ATENCION) | {"BORRAR"}


def test_cada_funcion_tiene_entrada_en_los_dos_canales():
    for funcion, canal in canales.FUNCIONES.items():
        assert set(canal) == {"telegram", "correo"}, funcion
        assert all(v.strip() for v in canal.values()), funcion


def test_lo_que_la_tabla_cita_existe():
    comandos, endpoints = _comandos_del_bot(), _endpoints()
    for funcion, canal in canales.FUNCIONES.items():
        if not canal["telegram"].startswith(canales.A_PROPOSITO):
            assert canal["telegram"] in comandos, (funcion, canal["telegram"])
        if not canal["correo"].startswith(canales.A_PROPOSITO):
            assert canal["correo"] in endpoints, (funcion, canal["correo"])


def test_todo_comando_del_bot_y_toda_pagina_de_la_web_esta_en_la_tabla():
    citados = {v for canal in canales.FUNCIONES.values() for v in canal.values()}
    sobran_comandos = _comandos_del_bot() - citados - set(canales.COMANDOS_DE_PASO)
    assert not sobran_comandos, f"comandos que la tabla no nombra: {sorted(sobran_comandos)}"
    sobran_paginas = _endpoints() - citados - canales.PAGINAS_DE_PASO
    assert not sobran_paginas, f"páginas que la tabla no nombra: {sorted(sobran_paginas)}"
    assert not (set(canales.COMANDOS_DE_PASO) - _comandos_del_bot()), "un comando de paso que ya no existe"
    assert not (canales.PAGINAS_DE_PASO - _endpoints()), "una página de paso que ya no existe"
