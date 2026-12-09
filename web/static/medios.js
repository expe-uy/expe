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
  // El botón relleno es el del canal que se está usando: con el formulario abierto, «Por correo».
  var telegram = seccion.querySelector(".medio-telegram");
  // Donde hay `.paso-telegram` es una elección entre dos: «Por Telegram» solo elige y muestra «Abrir Telegram».
  var paso = seccion.querySelector(".paso-telegram");
  // La línea de ayuda habla de Telegram: con el correo elegido se esconde, y vuelve si se cierra el formulario.
  var ayuda = seccion.querySelector(":scope > .ayuda");
  var estado = paso ? "aria-pressed" : "aria-expanded";
  // Elige uno de los dos y muestra lo suyo; tocar el elegido otra vez lo deja elegido.
  var elegir = function (correo) {
    boton.setAttribute("aria-pressed", correo ? "true" : "false");
    telegram.setAttribute("aria-pressed", correo ? "false" : "true");
    formulario.hidden = !correo;
    paso.hidden = correo;
    boton.classList.toggle("secundario", !correo);
    telegram.classList.toggle("secundario", correo);
  };
  var abrir = function (abierto) {
    if (paso) { elegir(abierto); return; }
    boton.setAttribute("aria-expanded", abierto ? "true" : "false");
    formulario.hidden = !abierto;
    if (ayuda) { ayuda.hidden = abierto; }
    boton.classList.toggle("secundario", !abierto);
    if (telegram) { telegram.classList.toggle("secundario", abierto); }
  };
  if (paso) { telegram.addEventListener("click", function () { abrir(false); }); }
  boton.addEventListener("click", function () {
    var abrira = paso ? true : boton.getAttribute(estado) !== "true";
    abrir(abrira);
    if (abrira) { bajar(); var campo = formulario.querySelector("input:not([type=hidden]):not([tabindex='-1'])"); if (campo) { campo.focus({ preventScroll: true }); } }
  });
  // Volvió con un error del servidor: ya viene abierto, y lo primero que se tiene que ver es el error (está ARRIBA de las dos opciones).
  // El botón «Por correo» de /edictos llega con `#formulario-correo`: el formulario se abre sin tocar otra vez «Por correo».
  if (window.location.hash === "#formulario-correo" && boton.getAttribute(estado) !== "true") { abrir(true); }
  var error = document.querySelector("main .destacado[role='alert']");
  // Llega abierto (un error): la línea de Telegram se esconde igual que al tocar el botón. Sin error no baja.
  if (boton.getAttribute(estado) === "true") {
    abrir(true);
    if (error) { error.scrollIntoView({ behavior: "auto", block: "start" }); }
    else if (window.location.hash === "#formulario-correo") { bajar(); }
  }
});
