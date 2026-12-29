/* Las casillas de aviso de la audiencia se guardan al tocarlas: se manda esa sola (`solo`) a la ruta del formulario y la
   respuesta se dice en la región `status`. Si no se pudo guardar, la casilla vuelve a como estaba y se dice.
   Y el nombre del juzgado de la caja lleva a sus datos, que están plegados: se abren. */
(function () {
  "use strict";
  document.addEventListener("change", function (evento) {
    var casilla = evento.target;
    var form = casilla.form;
    // Sin nada guardado todavía, las casillas solo eligen: guarda el botón.
    if (!form || !form.classList.contains("audiencia__avisos") || form.hasAttribute("data-sin-guardar")) { return; }
    var estado = form.querySelector("[role=status]");
    var cuerpo = new URLSearchParams();
    cuerpo.append("solo", casilla.value);
    if (casilla.checked) { cuerpo.append("antes", casilla.value); }
    estado.textContent = "";
    casilla.disabled = true;
    function fallo() {
      casilla.checked = !casilla.checked;
      estado.textContent = form.getAttribute("data-fallo");
    }
    fetch(form.getAttribute("action"), { method: "POST", body: cuerpo, credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.ok) { casilla.checked = !casilla.checked; }
        var caja = form.closest(".audiencia");
        var resumen = caja && caja.querySelector("[data-resumen]");
        if (resumen && d.ok) { resumen.textContent = d.resumen || ""; }
        estado.textContent = d.texto;
      }, fallo)
      .then(function () { casilla.disabled = false; });
  });

  // El primer pedido también se contesta en la caja: la línea con lo que quedó y, desde ahí, cada casilla se guarda al tocarla.
  document.addEventListener("submit", function (evento) {
    var form = evento.target;
    if (!form.classList.contains("audiencia__avisos") || !form.hasAttribute("data-sin-guardar")) { return; }
    evento.preventDefault();
    var boton = form.querySelector("button[type=submit]");
    var estado = form.querySelector("[role=status]");
    estado.textContent = "";
    boton.disabled = true;
    fetch(form.getAttribute("action"), { method: "POST", body: new URLSearchParams(new FormData(form)), credentials: "same-origin",
                                         headers: { "X-En-El-Lugar": "1" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.ok) { boton.disabled = false; estado.textContent = d.texto; return; }
        Array.prototype.forEach.call(form.querySelectorAll("input[name=antes]"), function (casilla) {
          casilla.checked = d.pedidos.indexOf(casilla.value) !== -1;
        });
        var linea = document.createElement("p");
        linea.className = "audiencia__hecho";
        linea.setAttribute("data-resumen", "");
        linea.setAttribute("tabindex", "-1");
        linea.textContent = d.texto;
        form.parentNode.insertBefore(linea, form);
        form.removeAttribute("data-sin-guardar");
        boton.remove();
        // Queda como al volver a entrar: las casillas plegadas en «Cambiar».
        var plegado = document.createElement("details");
        var titulo = document.createElement("summary");
        plegado.className = "audiencia__cambiar";
        titulo.textContent = d.cambiar;
        form.querySelector("legend").textContent = d.elegir;
        form.parentNode.insertBefore(plegado, form);
        plegado.appendChild(titulo);
        plegado.appendChild(form);
        linea.focus();
      })
      .catch(function () { form.submit(); });
  });

  // Que ya se abrió un calendario para una audiencia queda anotado solo en este dispositivo: nosotros no podemos saber si la guardó.
  function marcarAgendadas() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-agendada]"), function (linea) {
      try {
        if (window.localStorage.getItem("agendada:" + linea.getAttribute("data-agendada"))) {
          linea.textContent = linea.getAttribute("data-texto");
          linea.hidden = false;
        }
      } catch (e) { /* sin almacenamiento: no se dice nada */ }
    });
  }
  document.addEventListener("click", function (evento) {
    var boton = evento.target.closest && evento.target.closest(".audiencia__calendarios a");
    var linea = boton && boton.closest(".audiencia").querySelector("[data-agendada]");
    if (!linea) { return; }
    try { window.localStorage.setItem("agendada:" + linea.getAttribute("data-agendada"), "1"); } catch (e) { return; }
    marcarAgendadas();
  });
  marcarAgendadas();

  function abrir(ancla) {
    var nodo = ancla === "#juzgado-datos" ? document.getElementById("juzgado-datos") : null;
    var plegado = nodo && nodo.closest("details");
    if (plegado) { plegado.open = true; return; }
    var mas = nodo && nodo.parentNode.querySelector("details.juzgado--mas");
    if (mas) { mas.open = true; }
  }
  window.addEventListener("hashchange", function () { abrir(window.location.hash); });
  document.addEventListener("click", function (evento) {
    var enlace = evento.target.closest && evento.target.closest(".audiencia a[href$='#juzgado-datos']");
    if (enlace) { abrir("#juzgado-datos"); }
  });
  abrir(window.location.hash);
})();
