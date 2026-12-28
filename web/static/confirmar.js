/* La página del enlace del correo entra sola a la cuenta: manda su propio formulario.
   Va por acá y no en el GET porque muchos programas de correo abren los enlaces para revisarlos, sin mostrar la página:
   entrarían por la persona. Por eso espera a que la página esté a la vista, y un navegador manejado por un programa no
   manda nada. Sin JavaScript queda el botón. La espera la anuncia `espera.js`, que escucha el mismo envío. */
(function () {
  var formulario = document.querySelector("form[data-confirmar-solo]");
  if (!formulario || navigator.webdriver) { return; }
  var mandado = false;
  function mandar() {
    if (mandado || document.visibilityState !== "visible") { return; }
    mandado = true;
    if (formulario.requestSubmit) { formulario.requestSubmit(); } else { formulario.submit(); }
  }
  document.addEventListener("visibilitychange", mandar);
  mandar();
})();
