/* El botón «Por correo» abre el formulario debajo. Mejora progresiva: sin JavaScript el botón no se muestra y el formulario
   ya está a la vista (lo resuelve la hoja de estilos). Con esto, tocar el botón muestra el formulario, lo deja anunciado
   (`aria-expanded`) y baja hasta él, que a 390 px queda fuera de la pantalla. Nada de afuera, nada que se guarde, ningún pedido. */
document.querySelectorAll(".medios").forEach(function (seccion) {
  var boton = seccion.querySelector(".medio-correo-boton");
  var formulario = seccion.querySelector(".formulario-correo");
  if (!boton || !formulario) { return; }
  seccion.classList.add("con-medios-js");
  var reducido = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var bajar = function () { formulario.scrollIntoView({ behavior: reducido ? "auto" : "smooth", block: "start" }); };
  var abrir = function (abierto) {
    boton.setAttribute("aria-expanded", abierto ? "true" : "false");
    formulario.hidden = !abierto;
  };
  boton.addEventListener("click", function () {
    var abrira = boton.getAttribute("aria-expanded") !== "true";
    abrir(abrira);
    if (abrira) { bajar(); var campo = formulario.querySelector("input:not([type=hidden]):not([tabindex='-1'])"); if (campo) { campo.focus({ preventScroll: true }); } }
  });
  // Volvió con un error del servidor: ya viene abierto, y lo primero que se tiene que ver es el error (está ARRIBA de las dos opciones).
  var error = document.querySelector("main .destacado");
  if (boton.getAttribute("aria-expanded") === "true") {
    if (error) { error.scrollIntoView({ behavior: "auto", block: "start" }); } else { bajar(); }
  }
});
