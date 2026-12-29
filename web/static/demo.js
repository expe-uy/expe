/* Las dos pantallas de la portada. La primera muestra un aviso por vez y el botón trae el siguiente; la segunda recorre
   sola el expediente y se puede parar. Sin JavaScript, o si la persona pidió menos movimiento, no corre nada: los
   avisos se ven todos en fila y el expediente se desliza con el dedo. No habla con nadie ni guarda nada. */
(function () {
  var avisos = document.querySelector(".px-demo__avisos");
  var llegaElEdicto = function () {};
  var volverAlPrimero = function () {};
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
    var edicto = avisos.querySelector(".px-demo__aviso--edicto");
    volverAlPrimero = function () { actual = 0; edicto.classList.remove("llego"); mostrar(); };
    // Llega un segundo aviso, el del edicto, arriba del primero.
    llegaElEdicto = function () { volverAlPrimero(); edicto.hidden = false; edicto.classList.add("llego"); };
    otro.addEventListener("click", function () { edicto.classList.remove("llego"); actual = (actual + 1) % cajas.length; mostrar(); });
  }
  var ventana = document.querySelector(".px-demo__ventana");
  var boton = document.querySelector(".px-demo__control button[data-pausar]");
  if (!ventana || !boton || !window.matchMedia || window.matchMedia("(prefers-reduced-motion: reduce)").matches) { return; }
  ventana.classList.add("corre");
  boton.hidden = false;
  // Cuánto hay que subir para que la resolución (o el edicto) quede arriba: ahí se frena, se toca «Explicar» y aparece
  // la explicación.
  var medir = function (nombre) {
    var rollo = ventana.querySelector(nombre);
    var caja = rollo.querySelector(".px-demo__resolucion");
    rollo.style.setProperty("--resolucion", (rollo.getBoundingClientRect().top - caja.getBoundingClientRect().top) + "px");
  };
  // Panel, expediente, aviso del edicto, edicto, y de nuevo. Cada tramo es una animación de `portada.css`: así «Pausar» las frena todas.
  ventana.addEventListener("animationend", function (evento) {
    if (evento.animationName === "px-panel") { ventana.classList.add("en-expediente"); medir(".px-demo__expediente"); }
    else if (evento.animationName === "px-rollo") { ventana.classList.add("explicado"); }
    else if (evento.animationName === "px-resto") { ventana.classList.add("llega-edicto"); llegaElEdicto(); }
    else if (evento.animationName === "px-espera") { ventana.classList.add("con-edicto"); medir(".px-demo__edicto"); }
    else if (evento.animationName === "px-pedir") { ventana.classList.add("explicado-edicto"); }
    else if (evento.animationName === "px-edicto") { ventana.classList.remove("en-expediente", "explicado", "llega-edicto", "con-edicto", "explicado-edicto"); volverAlPrimero(); }
  });
  boton.addEventListener("click", function () {
    var parado = ventana.classList.toggle("parado");
    boton.textContent = boton.getAttribute(parado ? "data-seguir" : "data-pausar");
  });
})();
