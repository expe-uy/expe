"""B1164: en `/e/`, cuando el Poder Judicial no responde, el botón para volver a probar reaparece (después del mensaje, con el foco
en el mensaje) y el segundo intento muestra la respuesta sin recargar. Corre `edicto.js` con node sobre un DOM mínimo; sin node se
SALTA. Datos inventados (R5)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="B1164: sin node")

GUION = r"""
const fs = require("fs");
const codigo = fs.readFileSync(process.argv[2], "utf8");
function El(id) { this.id = id || ""; this.a = {}; this.hijos = []; this.parentNode = null; this.escuchas = {}; this._html = ""; }
El.prototype = {
  setAttribute(k, v) { this.a[k] = String(v); }, getAttribute(k) { return k in this.a ? this.a[k] : null; },
  removeAttribute(k) { delete this.a[k]; },
  get innerHTML() { return this._html; }, set innerHTML(v) { this._html = v; },
  addEventListener(t, f) { this.escuchas[t] = f; },
  get nextSibling() { const i = this.parentNode.hijos.indexOf(this); return this.parentNode.hijos[i + 1] || null; },
  insertBefore(n, ref) {
    const h = this.hijos; if (n.parentNode) { n.parentNode.hijos.splice(n.parentNode.hijos.indexOf(n), 1); }
    n.parentNode = this; const i = ref ? h.indexOf(ref) : h.length; h.splice(i < 0 ? h.length : i, 0, n);
  },
  querySelector(s) {
    if (s === ".pj-espera") { return this.hijos.find(h => h.id === "espera") || null; }
    if (s === "[data-pj-que]") { return this.hijos.find(h => "data-pj-que" in h.a) || null; }
    return null;
  },
  focus() { global.enfocado = this; },
};
const origen = new El("pj-origen");
Object.entries({ "data-pj": "/e/tok/pj", "data-completo": "/e/tok?completo=1", "data-espera": "5", "data-entre": "1",
  "data-maximo": "5", "data-sondeo": "5" }).forEach(([k, v]) => origen.setAttribute(k, v));
const pregunta = new El("pregunta"), boton = new El("boton"), espera = new El("espera"), zona = new El("pj-juzgado-7");
boton.setAttribute("data-pj-que", "juzgado"); espera.setAttribute("hidden", "");
zona.setAttribute("data-pj-zona", "juzgado"); zona.setAttribute("data-pj-edicto", "7"); zona.setAttribute("data-pj-pub", "3");
[boton, espera, zona].forEach(h => pregunta.insertBefore(h, null));
const plantilla = new El("pj-sin-juzgado"); plantilla.innerHTML = "<p>no pudimos consultar</p>";
const todos = { "pj-origen": origen, "pj-sin-juzgado": plantilla, "pj-juzgado-7": zona };
global.window = global; global.document = {
  getElementById: id => todos[id] || null,
  querySelectorAll(s) { return s.startsWith("[data-pj-zona") ? [zona] : s === "[data-pj-que]" ? [boton] : []; },
  documentElement: new El("html"),
};
const respuestas = [{ ok: false, status: 502 }, { ok: true, json: async () => ({ grupos: [{ edicto: "7", juzgado: "<p>Juzgado inventado</p>" }] }) }];
global.fetch = async () => respuestas.shift();
eval(codigo);
const quieto = () => new Promise(r => setTimeout(r, 50));
(async () => {
  const sal = {};
  boton.escuchas.click(); await quieto();
  sal.error = zona.innerHTML; sal.boton_vuelve = !("data-pj-pedido" in pregunta.a);
  sal.orden = pregunta.hijos.indexOf(boton) > pregunta.hijos.indexOf(zona); sal.foco = global.enfocado === zona;
  boton.escuchas.click(); await quieto();
  sal.segundo = zona.innerHTML; sal.pedido = pregunta.a["data-pj-pedido"];
  console.log(JSON.stringify(sal));
  process.exit(0);
})();
"""


PEDIDO_FALLIDO = '{ ok: false, status: 502 }'
# B1174: el servidor contesta 200 y lo que dibujó es que no pudo consultar.
ERROR_CONTESTADO = ('{ ok: true, json: async () => ({ grupos: [{ edicto: "7", fallo: ["juzgado"], '
                    'juzgado: "<p>no pudimos consultar</p>" }] }) }')


@pytest.mark.parametrize("primera", [PEDIDO_FALLIDO, ERROR_CONTESTADO], ids=["pedido", "contestado"])
def test_con_error_vuelve_el_boton_y_el_segundo_intento_muestra_la_respuesta(tmp_path, primera):
    guion = tmp_path / "prueba.js"
    assert PEDIDO_FALLIDO in GUION
    guion.write_text(GUION.replace(PEDIDO_FALLIDO, primera))
    r = subprocess.run(["node", str(guion), str(RAIZ / "web/static/edicto.js")],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    s = json.loads(r.stdout.strip().splitlines()[-1])
    assert "no pudimos consultar" in s["error"]
    assert s["boton_vuelve"] is True
    assert s["orden"] is True, "el botón va después del mensaje en el orden de lectura"
    assert s["foco"] is True
    assert s["segundo"] == "<p>Juzgado inventado</p>"
    assert s["pedido"] == "listo"


def test_al_reintentar_no_se_borra_ni_se_vuelve_a_pedir_lo_que_otro_edicto_ya_contesto(tmp_path):
    """B1174: dos edictos, el segundo con error contestado. El botón que vuelve pide solo ese."""
    def respuesta(edicto, texto, fallo=""):
        return ('{ ok: true, json: async () => ({ grupos: [{ edicto: "%s", fallo: [%s], juzgado: "%s" }] }) }'
                % (edicto, fallo, texto))

    dos = ('const otra = new El("pregunta2"), zona2 = new El("pj-juzgado-8");\n'
           'zona2.setAttribute("data-pj-zona", "juzgado"); zona2.setAttribute("data-pj-edicto", "8");\n'
           'zona2.setAttribute("data-pj-pub", "3"); otra.insertBefore(zona2, null);\n'
           'const pedidos = [], respuestas = [%s, %s, %s];\n'
           'global.fetch = async url => { pedidos.push(url); return respuestas.shift(); };\n'
           % (respuesta("7", "bueno"), respuesta("8", "mal", '"juzgado"'), respuesta("8", "ahora si")))
    cabeza, resto = GUION.split("const respuestas = ", 1)
    cabeza = cabeza.replace('"pj-juzgado-7": zona };', '"pj-juzgado-7": zona, get "pj-juzgado-8"() { return zona2; } };')
    cabeza = cabeza.replace('? [zona] :', '? [zona, zona2] :')
    cuerpo = r"""eval(codigo);
const quieto = () => new Promise(r => setTimeout(r, 50));
(async () => {
  boton.escuchas.click(); await quieto();
  boton.escuchas.click(); await quieto();
  console.log(JSON.stringify({ uno: zona.innerHTML, dos: zona2.innerHTML, pedidos }));
  process.exit(0);
})();
"""
    guion = tmp_path / "dos.js"
    guion.write_text(cabeza + dos + cuerpo)
    r = subprocess.run(["node", str(guion), str(RAIZ / "web/static/edicto.js")],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    s = json.loads(r.stdout.strip().splitlines()[-1])
    assert (s["uno"], s["dos"]) == ("bueno", "ahora si")
    assert [u.split("edicto=")[1][0] for u in s["pedidos"]] == ["7", "8", "8"]
