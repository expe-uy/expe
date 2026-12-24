/* La prueba de trabajo de la búsqueda por nombre (ver `prueba_de_trabajo.py`).
   Antes de mandar el formulario, el navegador busca un número `n` tal que SHA-256("<desafío>:<n>") empiece con `bits` bits en cero. El desafío viene firmado
   del servidor, dentro del propio formulario. Nada de afuera, nada que se guarde, ningún pedido: es un cálculo local de uno o dos segundos.
   Sin JavaScript o sin `crypto.subtle` el formulario se manda sin solución y el servidor lo dice con un texto claro. */
(function () {
  // Una página puede tener más de un formulario con prueba: cada uno con su desafío, su botón y su renglón de estado.
  Array.prototype.forEach.call(document.querySelectorAll("form[data-prueba-de-trabajo]"), function (form) {
  var estado = form.querySelector("[data-pt-estado]") || document.getElementById("estado-busqueda");
  var boton = form.querySelector("button[type=submit]");
  // UN NAVEGADOR QUE NO PUEDE HACER EL CÁLCULO (sin `crypto.subtle`: una página sin HTTPS o un teléfono muy viejo) NO es un navegador sin JavaScript: el
  // servidor le diría «permití JavaScript» y no tendría cómo arreglarlo. Se dice acá, con su propio texto, y no se manda.
  if (!window.crypto || !window.crypto.subtle || !window.TextEncoder || !window.Promise) {
    form.addEventListener("submit", function (evento) {
      evento.preventDefault();
      estado.textContent = estado.getAttribute("data-sin-soporte");
    });
    return;
  }
  var codificar = new TextEncoder();
  var LOTE = 256;

  // ¿Los primeros `bits` bits del hash son cero?
  function ceros(buffer, bits) {
    var b = new Uint8Array(buffer), enteros = bits >> 3, resto = bits & 7, i;
    for (i = 0; i < enteros; i++) { if (b[i] !== 0) { return false; } }
    return resto === 0 || (b[enteros] >> (8 - resto)) === 0;
  }

  // Prueba de a LOTE números por vuelta: el hash del navegador es asíncrono y de a uno el costo es la espera, no el cálculo.
  function resolver(desafio, bits) {
    var siguiente = 0;
    function lote() {
      var base = siguiente, pendientes = [], i;
      siguiente += LOTE;
      for (i = 0; i < LOTE; i++) {
        pendientes.push(window.crypto.subtle.digest("SHA-256", codificar.encode(desafio + ":" + (base + i))));
      }
      return Promise.all(pendientes).then(function (hashes) {
        for (var j = 0; j < hashes.length; j++) { if (ceros(hashes[j], bits)) { return base + j; } }
        return lote();
      });
    }
    return lote();
  }

  // Volver atrás: el navegador puede restaurar esta página desde su caché CON el botón deshabilitado y el formulario marcado como resuelto. Se limpia, así
  // la persona puede volver a mandar (el desafío ya gastado lo rechaza el servidor, y la respuesta trae uno nuevo).
  window.addEventListener("pageshow", function (evento) {
    if (!evento.persisted) { return; }
    boton.removeAttribute("aria-disabled");
    estado.textContent = "";
    form.removeAttribute("data-resuelto");
    form.elements["solucion"].value = "";
  });

  form.addEventListener("submit", function (evento) {
    if (form.getAttribute("data-resuelto")) { return; }
    var desafio = form.elements["desafio"].value;
    var bits = parseInt(desafio.split(".")[3], 10);
    if (!desafio || !bits) { return; }
    evento.preventDefault();
    /* `aria-disabled` y NO `disabled`: un botón que se deshabilita con el foco puesto lo pierde y el foco cae al `body` durante el cálculo. El doble envío se frena acá. */
    if (boton.getAttribute("aria-disabled")) { return; }
    boton.setAttribute("aria-disabled", "true");
    estado.textContent = estado.getAttribute("data-espera");
    resolver(desafio, bits).then(function (n) {
      form.elements["solucion"].value = String(n);
      form.setAttribute("data-resuelto", "1");
      form.submit();
    }).catch(function () {
      boton.removeAttribute("aria-disabled");
      estado.textContent = estado.getAttribute("data-error");
    });
  });
  });
})();
