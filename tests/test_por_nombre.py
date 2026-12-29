"""«consulta de expedientes por nombre y apellido» y las páginas con `noindex`.

El texto está escrito acá, no leído de `textos.py`, para que el test compare contra lo aprobado. La lista de lo indexable también está escrita acá: una página que entra
o sale de la lista blanca tiene que pasar por este test."""
import re

import textos
import web.app as mod_app
from tests.test_web import montar  # noqa: F401 (fixture)

PREGUNTA = "¿Se puede consultar un expediente por nombre y apellido?"
RESPUESTA = ("No. El Poder Judicial no tiene una consulta pública de expedientes por nombre: hay que tener el número "
             "(IUE). expe tampoco la tiene, y es a propósito: unir el nombre de una persona con sus juicios es justo lo "
             "que no queremos guardar. Lo que sí se puede buscar por nombre son los edictos, porque son publicaciones "
             "hechas para que cualquiera las lea. expe busca tu nombre en ellos, con sus reglas: "
             "[cómo funciona](https://expe.com.uy/edictos).")
# Lo único que se indexa. Todo lo demás, incluidas `/alta` y `/contacto`, lleva `noindex`.
INDEXABLES = {"portada", "faqs", "privacidad", "terminos", "como_ver_un_expediente", "edictos_info", "sobre_expe"}


def test_solo_se_indexan_las_publicas_y_todo_lo_demas_lleva_noindex(montar):
    assert set(mod_app.INDEXABLES) == INDEXABLES
    cliente, *_ = montar()
    for ruta, esperado in (("/", "index, follow"), ("/faqs", "index, follow"), ("/edictos", "index, follow"),
                           ("/alta", "noindex, nofollow"), ("/contacto", "noindex, nofollow"),
                           ("/edictos/alta", "noindex, nofollow"),
                           # Los datos están copiados y nadie de expe los verificó; queda afuera.
                           ("/ayuda-gratuita", "noindex, nofollow"),
                           ("/no-existe-b722", "noindex, nofollow")):
        r = cliente.get(ruta)
        assert r.headers["X-Robots-Tag"] == esperado, ruta
        if r.status_code in (301, 302, 303, 307, 308):  # `/edictos/alta` con los edictos apagados manda a la portada
            continue
        meta = re.findall(r'<meta name="robots" content="([^"]+)"', r.get_data(as_text=True))
        assert meta == [esperado], (ruta, meta)
