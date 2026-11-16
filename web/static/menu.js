// El menú ☰ de la barra en el celular. Sin esto los enlaces se ven siempre (el CSS solo los pliega bajo la clase `con-js`).
// El ícono pasa a ✕ mientras está abierto, y el menú se cierra con el botón, con Escape (el foco vuelve al botón),
// al tocar un enlace y al tocar fuera de la barra.
(function () {
  var boton = document.querySelector(".menu-boton");
  var lista = document.getElementById("menu-enlaces");
  if (!boton || !lista) { return; }
  var icono = boton.querySelector("span");
  document.documentElement.classList.add("con-js");
  function abrir(si) {
    lista.classList.toggle("abierto", si);
    boton.setAttribute("aria-expanded", si ? "true" : "false");
    if (icono) { icono.textContent = si ? "✕" : "☰"; }
  }
  function abierto() { return boton.getAttribute("aria-expanded") === "true"; }
  boton.addEventListener("click", function () {
    abrir(!abierto());
  });
  lista.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest("a")) { abrir(false); }
  });
  document.addEventListener("click", function (e) {
    if (abierto() && !boton.contains(e.target) && !lista.contains(e.target)) { abrir(false); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && abierto()) {
      abrir(false);
      boton.focus();
    }
  });
})();
