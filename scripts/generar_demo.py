"""Las pantallas de la demo de la portada, sacadas de la app de verdad.

Levanta las páginas reales con datos inventados (R5), las abre en un teléfono de 375 px, toca lo que toca la demo
(«Recordarme», «Explicar») y guarda lo que quedó en `web/plantillas/demo/`. Cuando cambie el diseño de la app, se corre
de nuevo y la demo queda igual:

    python scripts/generar_demo.py

No toca ninguna base ni llama a nadie: el Poder Judicial y la IA son dobles.
"""

import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(RAIZ), str(RAIZ / "scripts"), str(RAIZ / "tests")]
os.environ.setdefault("EXPE_LLANO_IA", "1")
os.environ.setdefault("ANTHROPIC_API_KEY", "clave-de-mentira")

import textos  # noqa: E402
import juzgados  # noqa: E402
import politicas  # noqa: E402
import llano_ia  # noqa: E402
import axe_paginas  # noqa: E402
import captura_b973  # noqa: E402
from tests import test_audiencias_web as ta  # noqa: E402
from tests import test_web as tw  # noqa: E402
from tests.test_copiar import SEDE, mov  # noqa: E402

SALIDA = RAIZ / "web" / "plantillas" / "demo"
RESOLUCION = textos.PORTADA_DEMO_RESOLUCION_NUMERO
# La resolución inventada, con año: así la app no agrega la aclaración de que no lo dice.
DECRETO = textos.PORTADA_DEMO_TEXTO.strip("«»").replace("12 de febrero a la", "12 de febrero de 2027 a la")

# Lo que los dobles traen con nombres de prueba, puesto como se quiere ver.
CAMBIOS = [
    ["12 de febrero de 2027 a la", "12 de febrero a la"],
    ["viernes 12 de febrero de 2027", "jueves 12 de febrero de 2026"], ["viernes 12 de febrero", "jueves 12 de febrero"],
    ["12/02/2027", "12/02/2026"],
    ["Juzgado Letrado de Ejemplo de 2º Turno", textos.PORTADA_DEMO_JUZGADO],
    ["999-99999/2099", textos.PORTADA_DEMO_NUMERO],
]
CAMBIOS_CUENTA = [
    ["Expediente 1", textos.PORTADA_DEMO_ALIAS],
    ["PÉREZ, ANA C/ SOSA, LUIS - DAÑOS Y PERJUICIOS", textos.PORTADA_DEMO_CARATULA],
    ["Jdo.Ldo. Ejemplo 2ºT", textos.PORTADA_DEMO_JUZGADO],
    ["Juzgado Letrado de Ejemplo de 2º Turno", textos.PORTADA_DEMO_JUZGADO],
    ["5/2026", RESOLUCION], ["03/09/2026", "05/02/2026"], ["08/09/2026", "08/02/2026"],
    ["viernes 12 de febrero de 2027", "jueves 12 de febrero de 2026"],
]
CAMBIOS_EDICTO = [
    ["999-99999/2099", textos.PORTADA_DEMO_NUMERO],
    ["Lo que dice el edicto inventado.", textos.PORTADA_DEMO_EDICTO_TEXTO],
    ["05/01/2099", "10/02/2026"],
]

# Deja la página como se ve y sin nada que haga algo: sin scripts, sin destinos, sin campos ocultos y sin foco.
LIMPIAR = """([cambios, selector, usados]) => {
  const raiz = document.querySelector(selector).cloneNode(true);
  raiz.querySelectorAll('script, noscript, template, input[type=hidden], .saltar, .menu-enlaces, .menu-ancla--cerrar, .instalar-alta').forEach(e => e.remove());
  [raiz, ...raiz.querySelectorAll('*')].forEach(e => {
    for (const a of [...e.attributes]) {
      // De los `data-*` quedan los que la hoja de estilo mira; los demás llevan textos para los scripts de la app.
      if ((a.name.startsWith('data-') && !usados.includes(a.name)) || ['id', 'action', 'method', 'target', 'rel', 'name', 'style', 'for',
          'aria-controls', 'aria-labelledby', 'aria-describedby', 'aria-live'].includes(a.name)) { e.removeAttribute(a.name); }
    }
    if (e.hasAttribute('href')) { e.setAttribute('href', '#'); }
    if (e.matches('a, button, input, summary, select, textarea, [tabindex]')) { e.setAttribute('tabindex', '-1'); }
  });
  const nodos = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT);
  const cambiar = t => cambios.reduce((s, [viejo, nuevo]) => s.split(viejo).join(nuevo), t);
  let n;
  while ((n = nodos.nextNode())) { n.nodeValue = cambiar(n.nodeValue); }
  raiz.querySelectorAll('[aria-label]').forEach(e => e.setAttribute('aria-label', cambiar(e.getAttribute('aria-label'))));
  return selector === 'body' ? raiz.innerHTML.trim() : raiz.outerHTML;
}"""


class _Todas:
    def __contains__(self, huella):
        return True


def _con_token_de_cuenta(mp):
    mp.setattr(type(tw.mod_app.bot_repo), "token_de_cuenta", lambda self, *a, **k: "tok", raising=False)


def _abierto_al_publico(mp):
    """Las llaves como en producción: sin esto faltan la solapa de edictos y sus botones."""
    for llave in ("ALTA_WEB_ACTIVA", "EDICTOS_ACTIVO", "BOT_PUBLICO"):
        mp.setattr(politicas, llave, True)


def panel(mp):
    _abierto_al_publico(mp)
    return axe_paginas._montar_cuenta(mp, expedientes=1)


def expediente(mp):
    _abierto_al_publico(mp)
    modelo = captura_b973.t959.Modelo(textos.PORTADA_DEMO_LLANO)
    mp.setattr(llano_ia, "habilitado", lambda entorno=None: True)
    mp.setattr(llano_ia, "cliente_del_entorno", lambda: modelo)
    sede = dict(SEDE, direccion=textos.PORTADA_DEMO_AUDIENCIA_DIRECCION, localidad=None, mail=None)
    mp.setattr(juzgados.sedes, "datos_de", lambda conn, nombre: dict(sede))
    ta.falsas._get_wrapped_function()(mp)
    movimientos = [mov("Decreto", RESOLUCION, date(2026, 2, 5))]
    for fecha, oficinas in textos.PORTADA_DEMO_RECORRIDO:
        d, m, a = (int(x) for x in fecha.split("/"))
        movimientos += [mov(o, None, date(2000 + a, m, d)) for o in oficinas]
    movimientos += [mov("Despacho", None, date(2025, 12, 1) - timedelta(days=7 * i))
                    for i in range(textos.PORTADA_DEMO_DIAS_MAS)]
    movimientos.sort(key=lambda x: x["fecha"] if isinstance(x, dict) else x.fecha, reverse=True)
    montar = tw.montar._get_wrapped_function()(mp)
    cliente, _ = montar(tw.fila(nivel="MAS", usuario_id=1, alias=textos.PORTADA_DEMO_ALIAS,
                                iue_original=textos.PORTADA_DEMO_NUMERO),
                        movimientos=movimientos, decretos=[dict(tw.DECRETOS[0], decreto=RESOLUCION, fecha=date(2026, 2, 5))],
                        decreto_texto=DECRETO)
    mp.setattr(tw.mod_app.chequeo.pj, "consultar_iue",
               lambda *a, **k: {"caratula": textos.PORTADA_DEMO_CARATULA, "pedidos": 1}, raising=False)
    _con_token_de_cuenta(mp)
    return cliente.application


def edicto(mp):
    _abierto_al_publico(mp)
    # El cliente de la IA se pide al crear la app: el doble va antes.
    modelo = captura_b973.t959.Modelo(textos.PORTADA_DEMO_EDICTO_LLANO)
    mp.setattr(llano_ia, "habilitado", lambda entorno=None: True)
    mp.setattr(llano_ia, "cliente_del_entorno", lambda: modelo)
    app = axe_paginas._preparar_edicto()(mp)
    # Es un aviso de un nombre: la página pregunta «¿Reconocés este edicto?».
    mp.setattr(tw.mod_app.repo, "marcas_del_aviso", lambda conn, aviso_id: (_Todas(), []), raising=False)
    _con_token_de_cuenta(mp)
    return app


def _guardar(nombre, clase, cuerpo):
    cabeza = "{# Generado por scripts/generar_demo.py desde la app, con datos inventados. No se edita a mano. #}\n"
    etiqueta = f'<body class="{clase}">' if clase else "<body>"
    (SALIDA / f"{nombre}.html").write_text(cabeza + "{% raw %}\n" + etiqueta + cuerpo + "</body>\n{% endraw %}\n",
                                           encoding="utf-8")


def _estados(cuerpo, bloque, despues):
    """El cuerpo con el bloque en cada uno de sus estados; `demo.js` muestra uno por vez."""
    assert bloque in cuerpo, "no encontré el bloque que cambia"
    partes = [bloque.replace("<div", '<div data-estado="0"', 1)]
    partes += [d.replace("<div", f'<div data-estado="{i}" hidden', 1) for i, d in enumerate(despues, 1)]
    return cuerpo.replace(bloque, "".join(partes), 1)


def main():
    from playwright.sync_api import sync_playwright
    usados = sorted(set(re.findall(r"\[(data-[a-z-]+)", (RAIZ / "web" / "static" / "base.css").read_text(encoding="utf-8"))))
    SALIDA.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        navegador = pw.chromium.launch()
        for nombre, preparar, ruta, cambios in (("panel", panel, "/m/tok", CAMBIOS_CUENTA),
                                                ("expediente", expediente, "/v/tok", CAMBIOS),
                                                ("edicto", edicto, "/e/tok", CAMBIOS_EDICTO)):
            mp, servidor = captura_b973._servir(preparar)
            try:
                p = navegador.new_page(viewport={"width": 375, "height": 740})
                assert p.goto(f"http://127.0.0.1:{servidor.server_port}{ruta}").status == 200
                p.wait_for_timeout(1500)
                if nombre == "edicto":
                    p.wait_for_selector("form[data-llano] button", timeout=15000)
                    p.wait_for_timeout(4000)

                def sacar(selector):
                    # La fecha de hoy que escribe la página («Abriste esta página el…»), la de la demo.
                    return p.evaluate(LIMPIAR, [cambios + [[f"{date.today():%d/%m/%Y}", "10/02/2026"]], selector, usados])

                clase = p.evaluate("() => document.body.className")
                cuerpo = sacar("body")
                if nombre == "expediente":
                    bloque = sacar(".bloque-resolucion")
                    p.get_by_role("button", name=textos.AUDIENCIA_AVISOS_PEDIR).click()
                    p.wait_for_selector(".audiencia__hecho[data-resumen]")
                    con_avisos = sacar(".bloque-resolucion")
                    p.locator(".bloque-resolucion form[data-llano] button").first.click()
                    p.wait_for_selector(".llano__entendio")
                    p.wait_for_timeout(500)
                    cuerpo = _estados(cuerpo, bloque, [con_avisos, sacar(".bloque-resolucion")])
                elif nombre == "edicto":
                    # Lo que cambia al explicar: la caja que tiene el botón.
                    p.locator("form[data-llano]").first.evaluate("f => f.closest('div').classList.add('demo-cambia')")
                    cuerpo = sacar("body")
                    bloque = sacar(".demo-cambia")
                    p.locator("form[data-llano] button").first.click()
                    p.wait_for_selector(".llano__entendio")
                    p.wait_for_timeout(500)
                    cuerpo = _estados(cuerpo, bloque, [sacar(".demo-cambia")])
                _guardar(nombre, clase, cuerpo)
                print(nombre, len(cuerpo), "caracteres")
                p.close()
            finally:
                servidor.shutdown()
                mp.undo()
        navegador.close()


if __name__ == "__main__":
    main()
