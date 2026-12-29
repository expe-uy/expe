// Las palabras subrayadas. Tocar una despliega su definición ahí mismo, en un recuadro debajo del renglón, con un
// botón «Cerrar»: el enlace al glosario pasa a ser un botón con `aria-expanded`. La definición sale del glosario que ya
// está en la página. Sin JavaScript queda el enlace.
//
// El glosario va plegado: cuando la página se abre ya con el ancla de una definición, esto lo abre. Los navegadores de hoy
// lo abren solos (medido con Chromium y WebKit); los de un teléfono viejo no.
(function () {
  "use strict";
  var glosario;

  function abrirGlosario() {
    var destino = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (!destino || !glosario || !glosario.contains(destino)) { return; }
    glosario.open = true;
    destino.scrollIntoView();
  }
  window.addEventListener("hashchange", abrirGlosario);

  var abierta = null; // { palabra, caja }

  function enfocar(elemento) {
    try { elemento.focus({ preventScroll: true }); } catch (e) { elemento.focus(); }
  }

  /* El primer carácter que cae en el renglón de abajo de la palabra: ahí se corta para poner el recuadro. Sin ninguno, el
     recuadro va al final del bloque. */
  function colocar(palabra, caja) {
    var bloque = palabra.parentNode;
    while (window.getComputedStyle(bloque).display === "inline") { bloque = bloque.parentNode; }
    var renglones = palabra.getClientRects();
    var piso = renglones[renglones.length - 1].bottom;
    var rango = document.createRange();
    var andador = document.createTreeWalker(bloque, NodeFilter.SHOW_TEXT, null, false);
    var nodo;
    andador.currentNode = palabra;
    while ((nodo = andador.nextNode())) {
      if (palabra.contains(nodo) || nodo.parentNode.classList.contains("solo-lector")) { continue; }
      for (var i = 0; i < nodo.length; i++) {
        rango.setStart(nodo, i);
        rango.setEnd(nodo, i + 1);
        var r = rango.getClientRects()[0];
        if (!r || !r.width || r.top < piso - r.height / 2) { continue; }
        var corte = nodo;
        while (corte.parentNode !== bloque && !corte.parentNode.contains(palabra)) { corte = corte.parentNode; }
        if (corte === nodo && i > 0) { corte = nodo.splitText(i); }
        corte.parentNode.insertBefore(caja, corte);
        return;
      }
    }
    bloque.appendChild(caja);
  }

  function cerrar(volver) {
    if (!abierta) { return; }
    var palabra = abierta.palabra, padre = abierta.caja.parentNode;
    padre.removeChild(abierta.caja);
    padre.normalize();
    palabra.setAttribute("aria-expanded", "false");
    palabra.removeAttribute("aria-controls");
    abierta = null;
    if (volver) { enfocar(palabra); }
  }

  function parte(etiqueta, clase, texto) {
    var e = document.createElement(etiqueta);
    e.className = clase;
    e.textContent = texto;
    return e;
  }

  function tocar(palabra) {
    var era = abierta && abierta.palabra;
    cerrar(false);
    if (era === palabra) { return; }
    // Con la resolución plegada, el foco en la palabra la abre antes de medir (`plegar.js`).
    enfocar(palabra);
    var termino = document.getElementById(palabra.getAttribute("data-definicion"));
    var caja = parte("span", "definicion", "");
    caja.id = "definicion-abierta";
    caja.setAttribute("role", "note");
    var boton = parte("button", "secundario boton-accion", document.querySelector("dl[data-cerrar]").getAttribute("data-cerrar"));
    boton.type = "button";
    boton.addEventListener("click", function () { cerrar(true); });
    caja.appendChild(parte("strong", "definicion__termino", termino.textContent));
    // El foco va al texto y no al recuadro: con el foco en el recuadro, VoiceOver en Safari saltaba lo que sigue.
    var texto = parte("span", "definicion__texto", termino.nextElementSibling.textContent);
    texto.setAttribute("tabindex", "-1");
    caja.appendChild(texto);
    caja.appendChild(boton);
    colocar(palabra, caja);
    abierta = { palabra: palabra, caja: caja };
    palabra.setAttribute("aria-expanded", "true");
    palabra.setAttribute("aria-controls", caja.id);
    enfocar(texto);
    // Solo si quedó fuera de la pantalla, y lo justo para verlo.
    if (caja.getBoundingClientRect().bottom > window.innerHeight) { caja.scrollIntoView({ block: "nearest" }); }
  }

  /* Se llama al cargar y otra vez cuando la página del edicto dibuja su cuerpo (`edicto.js`): ahí las palabras y el
     glosario no existían. La que ya es botón no tiene `href` y no se vuelve a enlazar. */
  function enlazar() {
    glosario = document.getElementById("glosario");
    var enlaces = document.querySelectorAll('a[href^="#def-"], a[href^="#oficina-"]');
    Array.prototype.forEach.call(enlaces, function (palabra) {
      var id = palabra.getAttribute("href").slice(1);
      if (!document.getElementById(id)) { return; }
      palabra.removeAttribute("href");
      palabra.setAttribute("data-definicion", id);
      palabra.setAttribute("role", "button");
      palabra.setAttribute("tabindex", "0");
      palabra.setAttribute("aria-expanded", "false");
      palabra.classList.add("palabra");
      palabra.addEventListener("click", function () { tocar(palabra); });
      palabra.addEventListener("keydown", function (e) {
        if (e.key !== "Enter" && e.key !== " ") { return; }
        e.preventDefault();
        tocar(palabra);
      });
    });
    abrirGlosario();
  }
  window.expeGlosario = enlazar;
  enlazar();
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { cerrar(true); }
  });
})();
