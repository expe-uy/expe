// El texto de cada resolución se ve en sus primeras líneas, con un botón para leerlo entero.
// Sin JavaScript se ve entero. Lo plegado sigue en la página: el lector de pantalla lo lee igual, y si el foco
// cae en una palabra tapada, se abre.
// Plegado, el texto abre con la comilla y termina en «…» (`.corte`) después de la última palabra que se ve, sin
// la comilla de cierre; el botón dice «Mostrar más» y después «Mostrar menos», abajo a la derecha.
(function () {
  "use strict";

  // Dónde termina el último renglón que se ve: el borde derecho de su último pedazo de texto, relativo a la caja.
  function finDelUltimoRenglon(texto) {
    var caja = texto.getBoundingClientRect();
    var estilo = getComputedStyle(texto);
    var piso = caja.bottom - parseFloat(estilo.borderBottomWidth) - parseFloat(estilo.paddingBottom) + 1;
    var recorrido = document.createTreeWalker(texto, NodeFilter.SHOW_TEXT, null);
    var rango = document.createRange();
    var mejor = null;
    var nodo;
    while ((nodo = recorrido.nextNode())) {
      if (nodo.parentNode.closest(".corte")) { continue; }
      rango.selectNodeContents(nodo);
      var rects = rango.getClientRects();
      for (var i = 0; i < rects.length; i++) {
        var r = rects[i];
        if (r.width < 1 || r.bottom > piso) { continue; }
        if (!mejor || r.top > mejor.top + 1 || (Math.abs(r.top - mejor.top) <= 1 && r.right > mejor.right)) {
          mejor = { top: r.top, right: r.right, nodo: nodo };
        }
      }
    }
    if (!mejor) { return null; }
    // Pegado a la última letra de ese renglón, no después del espacio que lo termina.
    var letras = mejor.nodo.nodeValue;
    for (var k = letras.length - 1; k >= 0; k--) {
      if (/\s/.test(letras.charAt(k))) { continue; }
      rango.setStart(mejor.nodo, k);
      rango.setEnd(mejor.nodo, k + 1);
      var letra = rango.getBoundingClientRect();
      if (letra.bottom <= piso && Math.abs(letra.top - mejor.top) <= 1) { mejor.right = letra.right; break; }
    }
    return { x: mejor.right - caja.left - parseFloat(estilo.borderLeftWidth),
             y: mejor.top - caja.top - parseFloat(estilo.borderTopWidth) };
  }

  var textos = document.querySelectorAll("[data-plegar]");
  Array.prototype.forEach.call(textos, function (texto) {
    texto.classList.add("resolucion--plegada");
    if (texto.scrollHeight <= texto.clientHeight + 4) {
      texto.classList.remove("resolucion--plegada");
      return;
    }
    var corte = document.createElement("span");
    corte.className = "corte";
    corte.setAttribute("aria-hidden", "true");
    corte.textContent = "…";
    texto.appendChild(corte);
    function ubicarCorte() {
      if (!texto.classList.contains("resolucion--plegada")) { return; }
      var fin = finDelUltimoRenglon(texto);
      corte.hidden = !fin;
      if (fin) {
        corte.style.left = fin.x + "px";
        corte.style.top = fin.y + "px";
      }
    }
    var boton = document.createElement("button");
    boton.type = "button";
    boton.className = "secundario boton-accion leer-entera";
    boton.setAttribute("aria-controls", texto.id);
    function poner(abierto) {
      texto.classList.toggle("resolucion--plegada", !abierto);
      boton.setAttribute("aria-expanded", abierto ? "true" : "false");
      boton.textContent = texto.getAttribute(abierto ? "data-menos" : "data-mas");
      if (!abierto) { texto.scrollTop = 0; ubicarCorte(); }
    }
    poner(false);
    window.addEventListener("resize", ubicarCorte);
    boton.addEventListener("click", function () {
      poner(boton.getAttribute("aria-expanded") !== "true");
    });
    texto.addEventListener("focusin", function () { poner(true); });
    // En una fila abajo a la derecha, con el «Copiar» de ese texto a su derecha (que se ve con el texto entero).
    var fila = document.createElement("div");
    fila.className = "fila-botones";
    texto.parentNode.insertBefore(fila, texto.nextSibling);
    fila.appendChild(boton);
    var copiar = fila.nextElementSibling;
    if (copiar && copiar.classList.contains("copiar")) { fila.appendChild(copiar); }
  });
})();
