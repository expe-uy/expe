/* Las dos pantallas de la portada. La primera muestra un aviso por vez y el botón trae el siguiente; la segunda recorre
   sola el expediente y se puede parar. Sin JavaScript, o si la persona pidió menos movimiento, no corre nada: los
   avisos se ven todos en fila y el expediente se desliza con el dedo. No habla con nadie ni guarda nada. */
(function () {
  var avisos = document.querySelector(".px-demo__avisos");
  var otro = document.querySelector(".px-demo [data-otro]");
  if (avisos && otro) {
    var cajas = avisos.querySelectorAll(".px-demo__aviso");
    var actual = 0;
    var mostrar = function () {
      for (var i = 0; i < cajas.length; i++) { cajas[i].hidden = i !== actual; }
    };
    avisos.classList.add("con-js");
    otro.hidden = false;
    mostrar();
    otro.addEventListener("click", function () { actual = (actual + 1) % cajas.length; mostrar(); });
  }
  var ventana = document.querySelector(".px-demo__ventana");
  var boton = document.querySelector(".px-demo__control button[data-pausar]");
  if (!ventana || !boton || !window.matchMedia || window.matchMedia("(prefers-reduced-motion: reduce)").matches) { return; }
  ventana.classList.add("corre");
  boton.hidden = false;
  boton.addEventListener("click", function () {
    var parado = ventana.classList.toggle("parado");
    boton.textContent = boton.getAttribute(parado ? "data-seguir" : "data-pausar");
  });
})();
