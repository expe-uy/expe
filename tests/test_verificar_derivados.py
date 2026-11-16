"""El verificador de derivados (B299, 02/10/2026).

EL INSTRUMENTO, NO EL PRODUCTO, y por eso lleva tests: es lo que decide si un
despliegue sale, y un error acá no rompe ninguna pantalla —deja pasar un archivo
que no se puede leer, que es exactamente lo que pasó en B297—.
"""
from datetime import date

import archivo_edictos as archivo
import edictos
from scripts.verificar_derivados import revisar

PAGINAS = [(0, "Cítase a INVENTADO EJEMPLO, ANA.\nI.U.E. 999-99999/2099.\n"
               "Edicto Nro. 5 - Aviso Nro. 7\n")]


def _publicacion(carpeta, fecha=date(2099, 1, 14), paginas=PAGINAS):
    archivo.ruta_texto(carpeta, fecha).write_text(
        edictos.texto_guardable(paginas), encoding="utf-8")
    archivo.escribir_derivados(carpeta, fecha, paginas)
    return fecha


def test_un_archivo_que_se_lee_entero_no_dice_nada(tmp_path):
    _publicacion(tmp_path)
    leidas, entradas, rotas = revisar(tmp_path)
    assert (leidas, entradas, rotas) == (1, 1, [])


def test_un_precomputado_cortado_frena_con_su_fecha(tmp_path):
    """EL CASO DE B297: el archivo está, el freno viejo lo contaba, y no se lee."""
    fecha = _publicacion(tmp_path)
    pre = archivo.ruta_precomputado(tmp_path, fecha)
    pre.write_bytes(pre.read_bytes() + b"\ncortada\tsin\tlos\tdoce\n")
    leidas, _entradas, rotas = revisar(tmp_path)
    assert leidas == 0 and len(rotas) == 1
    assert rotas[0][0] == "2099-01-14"
    assert "campos" in rotas[0][1], rotas[0][1]
    # Y SIN UNA LÍNEA DEL ARCHIVO: lo que sale son fechas y el tipo de error.
    assert "INVENTADO" not in rotas[0][1]


def test_una_publicacion_que_se_lee_y_no_tiene_nada_tambien_frena(tmp_path):
    """SE LEE Y NO TIENE NADA es la misma falla con otra cara: del lado de la
    persona, una publicación vacía y una ilegible dan el mismo resultado —no
    encontramos— y ninguna de las dos es un hecho del Poder Judicial."""
    fecha = _publicacion(tmp_path)
    archivo.ruta_precomputado(tmp_path, fecha).write_bytes(b"")
    leidas, _entradas, rotas = revisar(tmp_path)
    assert leidas == 0 and len(rotas) == 1 and "ninguna entrada" in rotas[0][1]
