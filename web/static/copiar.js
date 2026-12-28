/* «Copiar». El texto sale de lo que ya está en la página: nada se pide ni se manda.
   - La primera línea dice qué es (`data-titulo`).
   - El texto de una resolución o de un edicto (`.resolucion`) va literal, con sus saltos.
   - Lo demás va sin lo que es solo para el lector de pantalla ni el «(mapa)».
   Si el teléfono no deja copiar, el texto queda seleccionado y el botón lo dice.
   El oyente va en el documento: la página del edicto dibuja parte de su contenido después de cargar. */
(function () {
  "use strict";
  document.documentElement.setAttribute("data-copiar-listo", "si");

  function visible(nodo) {
    if (nodo.nodeType === 3) { return nodo.nodeValue; }
    if (nodo.nodeType !== 1 || nodo.classList.contains("solo-lector") || nodo.classList.contains("mapa-chico") ||
        nodo.classList.contains("definicion") || nodo.classList.contains("no-copiar") || nodo.classList.contains("corte")) { return ""; }
    return Array.prototype.map.call(nodo.childNodes, visible).join("");
  }
  function renglon(nodo) { return visible(nodo).replace(/\s+/g, " ").trim(); }

  function parte(elemento, lineas) {
    if (lineas) {
      return Array.prototype.map.call(elemento.querySelectorAll(lineas), renglon).filter(Boolean).join("\n");
    }
    return elemento.classList.contains("resolucion") ? visible(elemento).trim() : renglon(elemento);
  }

  function armar(boton, elementos) {
    var partes = [boton.getAttribute("data-titulo")];
    if (!boton.hasAttribute("data-solo-titulo")) {
      elementos.forEach(function (e) { partes.push(parte(e, boton.getAttribute("data-lineas"))); });
    }
    return partes.filter(Boolean).join("\n\n");
  }

  /* El nombre accesible acompaña a lo que se ve: con «Copiado» a la vista no puede seguir diciendo «Copiar…». El
     aviso va a la región `status`, que al volver al botón de siempre queda vacía. */
  function decir(boton, texto, aviso, nombre) {
    boton.textContent = texto;
    if (nombre) { boton.setAttribute("aria-label", nombre); } else { boton.removeAttribute("aria-label"); }
    boton.parentNode.querySelector("[role=status]").textContent = aviso;
  }

  function seleccionar(elementos) {
    var ultimo = elementos[elementos.length - 1];
    var rango = document.createRange();
    rango.setStart(elementos[0], 0);
    rango.setEnd(ultimo, ultimo.childNodes.length);
    var seleccion = window.getSelection();
    seleccion.removeAllRanges();
    seleccion.addRange(rango);
  }

  function copiar(boton) {
    var elementos = boton.getAttribute("data-copiar").split(" ").map(function (id) {
      return document.getElementById(id);
    }).filter(Boolean);
    if (!elementos.length) { return; }
    var antes = boton.copiarAntes ||
      (boton.copiarAntes = { texto: boton.textContent, nombre: boton.getAttribute("aria-label") });
    window.clearTimeout(boton.copiarReloj);
    function volver() { decir(boton, antes.texto, "", antes.nombre); }
    volver();

    function a_mano() {
      var texto = boton.getAttribute("data-a-mano");
      /* Una definición abierta en medio del texto entraría en la selección: se cierra antes. */
      elementos.forEach(function (e) {
        Array.prototype.forEach.call(e.querySelectorAll(".definicion button"), function (b) { b.click(); });
      });
      seleccionar(elementos);
      decir(boton, texto, texto);
    }
    if (!navigator.clipboard || !navigator.clipboard.writeText) { a_mano(); return; }
    navigator.clipboard.writeText(armar(boton, elementos)).then(function () {
      var texto = boton.getAttribute("data-listo");
      decir(boton, texto, texto);
      boton.copiarReloj = window.setTimeout(volver, 4000);
    }, a_mano);
  }

  document.addEventListener("click", function (evento) {
    var nodo = evento.target;
    while (nodo && nodo.nodeType === 1 && !nodo.hasAttribute("data-copiar")) { nodo = nodo.parentNode; }
    if (nodo && nodo.nodeType === 1) { copiar(nodo); }
  });
})();
