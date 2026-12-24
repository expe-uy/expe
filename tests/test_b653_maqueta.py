"""B653 (el responsable, 10/11/2026 23:02 a 23:06): LAS PANTALLAS DEL ALTA Y DE EDICTOS, REDISEÑADAS CON CRITERIO DE MAQUETADOR.

Qué se afirma, sobre el CSS que sirve la web y sobre el HTML de cada pantalla (los textos literales del responsable se prueban en `test_puertas_lanzamiento.py` y en los tests de cada
pantalla; acá, la maqueta):
  - la columna es de 640 px (40 rem) como máximo y todo va alineado a la izquierda; la escala es la del pedido (18, 32 —26 en el teléfono—, 22, 15) y los botones no son píldora;
  - en el paso del número ningún texto se repite (la ayuda sale una sola vez) y el aviso de error es uno solo, con el campo marcado y lo escrito conservado;
  - el resultado de una búsqueda de edictos sin coincidencias es texto de cuerpo, sin clase de título, con el nombre COMO LO ESCRIBIÓ la persona («Inés García»), y el aviso de «otra persona
    con el mismo nombre» sale SOLO cuando hay coincidencia;
  - el foco que pone el código no dibuja contorno (el del teclado, sí);
  - el resultado de un expediente es UNA ficha con tres datos (`<dl>`), el número sin `<code>` ni letra fija.
"""
import _base_css
import pathlib
import re

import pytest

import politicas
from tests.test_alta import montar, RepoFalso, IUE  # noqa: F401  (fixture)
from tests.test_alta_edictos_resultado_primero import _buscar, archivo_con, puerta, _plano, OTRA, ENTRADA  # noqa: F401  (fixtures)
from tests.test_alta_resultado_primero import _con_base_compartida, llave

RAIZ = pathlib.Path(__file__).resolve().parent.parent
BASE = _base_css.leer((RAIZ / "web" / "plantillas" / "base.html"))
B653 = BASE[BASE.index("/* === diseño de las pantallas del alta"):BASE.index("/* === fin del diseño de las pantallas del alta y de edictos === */")]


def _regla(selector):
    m = re.search(re.escape(selector) + r" \{([^}]*)\}", B653)
    assert m, f"no hay una regla {selector!r} en el bloque de B653"
    return m.group(1)


def test_la_columna_es_de_640_px_como_maximo_y_va_alineada_a_la_izquierda():
    r = _regla(".pantalla-paso")
    assert "max-width: 40rem" in r and "text-align: left" in r and "margin: 0;" in r
    assert "text-align: center" not in B653.replace(".pantalla-paso .boton-accion.boton-accion", ""), "nada centrado dentro de una página que va a la izquierda"


def test_la_escala_tipografica_es_la_del_pedido():
    r = _regla(".pantalla-paso")
    assert "--t-base: 1.125rem" in r, "cuerpo de 18 px"
    assert "--t-xl: 2rem" in r, "título de la página de 32 px"
    assert "--t-lg: 1.375rem" in r, "subtítulo de 22 px"
    assert "--t-sm: 0.9375rem" in r, "ayuda de 15 px"
    assert "--alto-texto: 1.5" in r, "interlineado de 1,5"
    assert re.search(r"@media \(max-width: 40rem\) \{ \.pantalla-paso \{ --t-xl: 1\.625rem; \} \}", B653), "título de 26 px en el teléfono"
    # ningún tamaño de letra fuera de la escala: todos salen de las variables (o del botón, que es de la del sitio)
    assert not re.findall(r"font-size: \d", B653), "tamaños escritos a mano"
    assert ".pantalla-paso .tenue, .pantalla-paso .ayuda { font-size: var(--t-sm); color: var(--texto-2); }" in B653, "la ayuda, en el gris secundario"


def test_los_espacios_son_los_de_una_escala_de_8_16_24_32_y_48():
    usados = set(re.findall(r"var\(--e-(\d+)\)", B653))
    assert usados <= {"1", "2", "3", "4", "6", "8", "12"}, usados     # 8, 16, 24, 32 y 48 px, y el 12 px de la maqueta aprobada para la ficha (`--e-3`)
    sin_comentarios = re.sub(r"/\*.*?\*/", "", B653, flags=re.S)
    assert not re.search(r"(?<![\w-])\d+px", re.sub(r"(border[a-z-]*|box-shadow|outline[a-z-]*): [^;]*;", "", sin_comentarios)), "sin píxeles escritos a mano (salvo el grosor de los bordes)"


def test_el_boton_es_el_unico_de_la_web_y_no_se_redefine_en_las_pantallas_del_alta():
    """B653 REHECHA y B765 (el responsable, bandeja 25/11/2026 13:17): el botón de 42 px, esquinas de 8 px y letra de 16 px vive UNA vez, en `button, .boton` de la hoja general, y `.pantalla-paso` no lo toca (ni una regla de botón propia ni una píldora)."""
    assert "--radio-chico: 0.5rem" in BASE and "--btn-alto: 2.75rem" in BASE
    sin_comentarios = re.sub(r"/\*.*?\*/", "", B653, flags=re.S)
    assert ".boton-accion" not in sin_comentarios and "button" not in sin_comentarios, "ningún estilo de botón propio dentro de `.pantalla-paso`"
    assert "999" not in B653 and "pastilla" not in B653, "ninguna píldora"


def test_el_aviso_es_un_borde_de_3_px_a_la_izquierda_sin_caja_gigante():
    aviso = _regla(".pantalla-paso .destacado.error-campo, .pantalla-paso .destacado[role=\"note\"]")
    assert "border-left: 3px solid" in aviso and "padding: 0.75rem var(--e-4)" in aviso


def test_el_foco_que_pone_el_codigo_no_dibuja_contorno_y_el_del_teclado_si():
    assert ".pantalla-paso [data-foco]:focus:not(:focus-visible) { outline: none; }" in B653
    assert ".pantalla-paso [data-foco]:focus-visible { outline: 2px solid var(--acento); outline-offset: 4px;" in B653, "el contorno del teclado: fino y con el estilo de la web"
    assert "outline: none" not in B653.replace(".pantalla-paso [data-foco]:focus:not(:focus-visible) { outline: none; }", ""), "el contorno del teclado no se saca"


def test_el_resultado_de_edictos_tiene_su_aire_y_el_subtitulo_del_paso_siguiente_es_el_de_22_px():
    """B614 → B653: el resultado sin coincidencia respira (24 px arriba, 8 abajo) y el subtítulo del paso siguiente es el de 22 px de `.pantalla-paso h2`, no el del cuerpo."""
    assert ".pantalla-paso .resultado-texto { margin: var(--e-6) 0 var(--e-2); }" in B653
    assert ".pantalla-paso h2 { margin: var(--e-8) 0 var(--e-4); font-size: var(--t-lg); }" in B653
    assert ".resultado-busqueda + h2" not in BASE, "la regla vieja del escalón más abajo se fue con la tarjeta"


# --- el paso del número y su error ---------------------------------------------------------------------------------------------

def test_en_el_paso_del_numero_la_ayuda_sale_una_sola_vez_y_no_hay_textos_repetidos(montar, llave):
    cliente, *_ = montar(estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    for cuerpo in (cliente.get("/alta").get_data(as_text=True),
                   cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)):
        main = cuerpo[cuerpo.index("<main"):cuerpo.index("</main>")]
        plano = _plano(re.sub(r"<(script|style)\b.*?</\1>", "", main, flags=re.S))
        # B909 punto 7 (25/11/2026): la ayuda dice lo mismo que el bot
        assert plano.count("está en la citación o en el escrito, con este formato") == 1, "la ayuda, una sola vez"
        assert plano.count("¿no tenés telegram?") == 0
        # B928 (26/11/2026): la etiqueta es «Número de expediente» y la sigla pasó a la ayuda.
        assert plano.count("número de expediente") == 1, "la etiqueta, una sola vez"
        assert "¿qué expediente seguimos?" not in plano
        for frase in re.split(r"(?<=[.?!])\s+", plano):
            if len(frase) > 40:
                assert plano.count(frase) == 1, f"frase repetida: {frase!r}"


def test_el_error_de_no_encontrado_es_un_solo_aviso_con_el_campo_marcado_y_lo_escrito_conservado(montar, llave):
    cliente, *_ = montar(estado="NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA")
    r = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"})
    assert r.status_code == 404
    cuerpo = r.get_data(as_text=True)
    avisos = re.findall(r'<div class="destacado error-campo"[^>]*>(.*?)</div>', cuerpo, re.S)
    assert len(avisos) == 1
    aviso = _plano(re.sub(r"<[^>]+>", "", avisos[0]))
    # B935: el aviso dice las dos causas y «probá de nuevo en unos días».
    assert aviso.startswith(f"no encontramos el expediente {IUE}. puede haber un número mal escrito, o el juzgado "
                            "todavía no lo cargó. revisá el número; si está bien, probá de nuevo en unos días o "
                            "buscalo en el sistema del poder judicial.")
    assert aviso.count("no encontramos") == 1 and "te enviamos un correo" not in cuerpo
    assert "<p>No encontramos" not in avisos[0].replace(f'<p>No encontramos el expediente <span class="sin-corte">{IUE}</span>.', ""), "sin un título que repita el aviso"
    campo = re.search(r'<input[^>]*name="iue"[^>]*>', cuerpo).group(0)
    assert f'value="{IUE}"' in campo and 'aria-invalid="true"' in campo


# --- el resultado del expediente: una sola ficha ---------------------------------------------------------------------------------

def test_el_resultado_es_una_sola_ficha_con_tres_datos_y_el_numero_sin_codigo(montar, llave):
    cliente, *_ = montar()
    cuerpo = cliente.post("/alta/buscar", data={"iue": IUE, "desde": "0"}).get_data(as_text=True)
    assert "<h1>Encontramos el expediente</h1>" in cuerpo
    assert cuerpo.count('<dl class="ficha-datos">') == 1 and cuerpo.count('class="ficha ') == cuerpo.count('class="ficha alta__form"'), "una sola ficha de datos"
    ficha = re.search(r'<dl class="ficha-datos">(.*?)</dl>', cuerpo, re.S).group(1)
    assert re.findall(r"<dt>(.*?)</dt>", ficha) == ["Número de expediente", "Juzgado", "Último movimiento"]
    assert f"<dd>{IUE}</dd>" in ficha
    assert "<code" not in cuerpo
    main = cuerpo[cuerpo.index("<main"):cuerpo.index("</main>")]
    assert "ficha--compacta" not in main and 'class="iue"' not in main, "el número ya no va en una ficha ámbar ni en letra fija"
    assert "Te avisamos cada vez que se mueva el expediente en el Juzgado." in cuerpo and "¿Te avisamos" not in cuerpo


# --- el resultado de edictos ----------------------------------------------------------------------------------------------------

def _post_edictos(cliente, apellidos, nombres):
    import prueba_de_trabajo
    desafio = prueba_de_trabajo.nuevo_desafio()
    return cliente.post("/edictos/alta/buscar", data={"apellidos": apellidos, "nombres": nombres, "desde": "0", "desafio": desafio,
                                                      "solucion": str(prueba_de_trabajo.resolver(desafio))}).get_data(as_text=True)


def test_sin_coincidencia_el_resultado_es_texto_de_cuerpo_con_el_nombre_como_se_escribio(montar, puerta, archivo_con, monkeypatch):
    monkeypatch.setattr(politicas, "BOT_PUBLICO", True)
    archivo_con(OTRA, completa=True)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = _post_edictos(cliente, "García", "Inés")
    texto = re.search(r'<p class="resultado-texto"[^>]*>(.*?)</p>', cuerpo, re.S).group(1)
    # B906 (el responsable, 24/11/2026 18:44): doce meses se dicen «del último año».
    assert texto == "Buscamos «Inés García» en los edictos del último año y no apareció.", "como lo escribió la persona: con mayúsculas y tildes"
    assert not re.search(r'<p class="resultado-texto"[^>]*class="', cuerpo) and "<h1" not in texto
    assert 'tabindex="-1" data-foco' in cuerpo, "el foco programático se mantiene, por accesibilidad"
    # ni clase de título ni tamaño de título: es un párrafo, no un h2
    assert not re.search(r"<h2[^>]*>Buscamos", cuerpo)
    assert re.search(r'<p class="ayuda">Puede figurar escrito de otra forma o con otro apellido, por ejemplo el de casada\. Podés buscar también con ese\.</p>', cuerpo)
    # el aviso de «otra persona» NO sale sin coincidencia
    assert "otra persona" not in _plano(cuerpo)
    # lo que sigue: el subtítulo, los dos botones y, con Telegram elegido, «Abrir Telegram» con UNA línea de ayuda (B1121)
    assert "<h2>¿Te avisamos si aparece más adelante?</h2>" in cuerpo
    assert "Se abre Telegram. Tocá Iniciar (abajo de todo, o Start si tu Telegram está en inglés) y seguimos ahí." in cuerpo   # B1121: sin hablar del correo
    assert "¿No tenés Telegram?" not in cuerpo


def test_con_coincidencia_el_aviso_de_otra_persona_sale_en_una_linea_arriba_del_resultado(montar, puerta, archivo_con, monkeypatch):
    archivo_con(ENTRADA)
    cliente, repo, *_ = montar()
    _con_base_compartida(repo, monkeypatch)
    cuerpo = _post_edictos(cliente, "Inventado Ejemplo", "Ana")
    plano = _plano(cuerpo.split("</head>", 1)[1])
    aviso = "puede ser otra persona con el mismo nombre: buscamos por nombre, no por cédula."
    assert plano.count(aviso) == 1 and plano.index(aviso) < plano.index("encontramos al menos un edicto")


def test_la_ficha_lleva_una_linea_arriba_y_otra_abajo_y_los_valores_el_color_del_cuerpo():
    """B653 revisada contra la maqueta (chat de decisiones, 11/11/2026 19:05): la ficha del expediente tiene la línea fina ARRIBA y ABAJO, y los `<dd>` van en el color del texto
    de cuerpo, no en el gris de las etiquetas."""
    caja = re.search(r"\.pantalla-paso \.ficha-datos \{([^}]*)\}", B653).group(1)
    assert "border-top: 1px solid var(--borde)" in caja and "border-bottom: 1px solid var(--borde)" in caja
    valor = re.search(r"\.pantalla-paso \.ficha-datos dd \{([^}]*)\}", B653).group(1)
    assert "color: var(--texto);" in valor and "texto-2" not in valor
