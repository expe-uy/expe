/* La espera de una búsqueda que consulta al Poder Judicial se anuncia.
   Al mandar el formulario pasan unos segundos sin que el lector de pantalla diga nada (en producción, hasta el plazo de la
   consulta). `#estado-espera` es una región `status` que ya existe en la página, vacía; acá se le escribe el texto de `data-espera`, igual que en la búsqueda de edictos.
   Y el botón NO se deshabilita (`disabled` le saca el foco y el foco cae al `body`): se marca `aria-disabled` y el doble envío se frena acá. */
(function () {
  var form = document.querySelector("form[data-espera]");
  if (!form) { return; }
  var estado = document.getElementById("estado-espera");
  var boton = form.querySelector("button[type=submit]");
  var mandado = false;
  /* Volver atrás: el navegador puede restaurar la página con el formulario ya marcado como mandado. */
  window.addEventListener("pageshow", function (evento) {
    if (!evento.persisted) { return; }
    mandado = false;
    boton.removeAttribute("aria-disabled");
    estado.textContent = "";
  });
  form.addEventListener("submit", function (evento) {
    if (mandado) { evento.preventDefault(); return; }
    mandado = true;
    boton.setAttribute("aria-disabled", "true");
    estado.textContent = form.getAttribute("data-espera");
  });
})();
