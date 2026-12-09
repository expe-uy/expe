// El texto de cada resolución se ve en sus primeras líneas, con un botón para leerlo entero.
// Sin JavaScript se ve entero. Lo plegado sigue en la página: el lector de pantalla lo lee igual, y si el foco
// cae en una palabra tapada, se abre.
(function () {
  "use strict";
  var textos = document.querySelectorAll("[data-plegar]");
  Array.prototype.forEach.call(textos, function (texto) {
    texto.classList.add("resolucion--plegada");
    if (texto.scrollHeight <= texto.clientHeight + 4) {
      texto.classList.remove("resolucion--plegada");
      return;
    }
    var boton = document.createElement("button");
    boton.type = "button";
    boton.className = "secundario boton-accion leer-entera";
    boton.setAttribute("aria-controls", texto.id);
    function poner(abierto) {
      texto.classList.toggle("resolucion--plegada", !abierto);
      boton.setAttribute("aria-expanded", abierto ? "true" : "false");
      boton.textContent = texto.getAttribute(abierto ? "data-menos" : "data-mas");
      if (!abierto) { texto.scrollTop = 0; }
    }
    poner(false);
    boton.addEventListener("click", function () {
      poner(boton.getAttribute("aria-expanded") !== "true");
    });
    texto.addEventListener("focusin", function () { poner(true); });
    // En una fila con el «Copiar» de ese texto, que va a su derecha. Plegada, la fila no se dibuja (`base.css`).
    var fila = document.createElement("div");
    fila.className = "fila-botones";
    texto.parentNode.insertBefore(fila, texto.nextSibling);
    fila.appendChild(boton);
    var copiar = fila.nextElementSibling;
    if (copiar && copiar.classList.contains("copiar")) { fila.appendChild(copiar); }
  });
})();
