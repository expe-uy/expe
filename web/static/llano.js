/* «Explicar esta resolución». La explicación se pide sin cambiar de página y aparece donde estaba el botón: se
   manda el mismo formulario a su misma ruta y de la página que vuelve se toma solo la caja de la respuesta. Mientras
   tanto el botón dice `data-llano` («Preparando la explicación…»), con la ruedita girando y `aria-busy`, y la región `status` de la caja se lo
   dice al lector de pantalla. El botón NO se deshabilita (`disabled` le saca el foco y el foco cae al `body`): se marca
   `aria-disabled` y el doble envío se frena acá. Si el pedido falla o vuelve algo que no se entiende, o en un teléfono
   sin `fetch`, va el formulario de siempre, que carga la página entera. */
(function () {
  "use strict";

  function esperar(form) {
    var boton = form.querySelector("button[type=submit]");
    form.llanoMandado = true;
    form.llanoAntes = Array.prototype.slice.call(boton.childNodes);
    /* La ruedita que gira al lado del texto. Es decorativa (`aria-hidden`): lo que se anuncia es el texto, por
       la región `status`. Con «reducir movimiento» queda quieta (`base.css`). Se va con el resto del botón al volver,
       y con la caja entera cuando llega la respuesta. */
    var ruedita = document.createElement("span");
    ruedita.className = "ruedita";
    ruedita.setAttribute("aria-hidden", "true");
    boton.textContent = "";
    boton.appendChild(ruedita);
    boton.appendChild(document.createTextNode(form.getAttribute("data-llano")));
    boton.setAttribute("aria-busy", "true");
    boton.setAttribute("aria-disabled", "true");
    form.parentNode.querySelector("[role=status]").textContent = form.getAttribute("data-llano");
  }

  function volver(form) {
    var boton = form.querySelector("button[type=submit]");
    if (!form.llanoMandado) { return; }
    form.llanoMandado = false;
    boton.textContent = "";
    form.llanoAntes.forEach(function (n) { boton.appendChild(n); });
    boton.removeAttribute("aria-busy");
    boton.removeAttribute("aria-disabled");
    form.parentNode.querySelector("[role=status]").textContent = "";
  }

  /* La respuesta es la caja con el resumen (o con la línea de que no se pudo); si no se pudo traer la resolución, es el
     aviso que lo dice, y el botón vuelve para probar de nuevo. */
  function poner(form, html) {
    var caja = form.parentNode;
    var pagina = new DOMParser().parseFromString(html, "text/html");
    var nueva = pagina.getElementById(caja.id);
    if (!nueva || !nueva.hasAttribute("data-foco")) { nueva = pagina.querySelector("main [data-foco]"); }
    if (!nueva) { throw new Error("sin respuesta"); }
    nueva = document.importNode(nueva, true);
    if (nueva.classList.contains("llano")) {
      caja.parentNode.replaceChild(nueva, caja);
    } else {
      volver(form);
      Array.prototype.forEach.call(caja.querySelectorAll(".aviso"), function (a) { caja.removeChild(a); });
      caja.appendChild(nueva);
    }
    var titulo = nueva.querySelector(".llano__titulo");
    if (titulo) { titulo.setAttribute("tabindex", "-1"); }
    (titulo || nueva).focus();
  }

  document.addEventListener("submit", function (evento) {
    var form = evento.target;
    if (!form.hasAttribute("data-llano")) { return; }
    if (form.llanoMandado) { evento.preventDefault(); return; }
    var datos = window.fetch && window.DOMParser && window.URLSearchParams ?
      new URLSearchParams(new FormData(form)) : null;
    esperar(form);
    if (!datos) { return; }
    evento.preventDefault();
    window.fetch(form.getAttribute("action"), { method: "POST", body: datos, credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) { throw new Error("respuesta " + r.status); }
        return r.text();
      })
      .then(function (html) { poner(form, html); })
      .catch(function () { form.submit(); });
  });

  /* Volver atrás: el navegador puede restaurar la página con un formulario ya marcado como mandado. */
  window.addEventListener("pageshow", function (evento) {
    if (!evento.persisted) { return; }
    Array.prototype.forEach.call(document.querySelectorAll("form[data-llano]"), volver);
  });
})();

/* «¿Se entendió?». El formulario manda un POST normal y la ruta contesta 204, sin cuerpo: el navegador no
   cambia de página. Al mandarlo se esconden la pregunta y los botones y, en el mismo lugar, la región `aria-live`
   que estaba vacía recibe «Gracias por responder.» (igual para Sí y No). El foco pasa a esa región para no caer al
   `body`. Sin JavaScript el voto se cuenta igual y no se ve el mensaje. Escucha en el documento porque la caja de la
   respuesta puede llegar después de cargar. */
(function () {
  document.addEventListener("submit", function (evento) {
    var form = evento.target;
    if (!form.hasAttribute("data-gracias")) { return; }
    var aviso = form.querySelector(".llano__gracias");
    if (!aviso) { return; }
    /* Después de armar los datos: esconder antes sacaría el valor del botón apretado. */
    window.setTimeout(function () {
      var hijos = form.children;
      for (var j = 0; j < hijos.length; j++) { if (hijos[j] !== aviso) { hijos[j].hidden = true; } }
      aviso.hidden = false;
      aviso.textContent = form.getAttribute("data-gracias");
      aviso.focus();
    }, 0);
  });
})();
