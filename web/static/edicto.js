/* Lo del Poder Judicial, cuando la persona lo pide. La página del edicto se dibuja con lo del archivo, y cada
   pregunta —en qué juzgado está, dónde más se publicó— se le pide a
   /e/<token>/pj?que=… al apretar su botón, ya dibujada por el servidor con las
   mismas macros que la página completa. Nada de afuera, nada que se guarde.

   Por qué al apretar y no al cargar: lo que cuesta un pedido afuera va detrás
   de un botón, y pedir porque la página cargó sería consultar sin que nadie
   lo pidiera.

   Lo que tiene que cumplir una respuesta que llega después, y cómo se cumple
   cada cosa acá:
   - Lo que llega se anuncia. La zona de cada pregunta es una región viva
     (`aria-live="polite"`); al pedir se le pone `aria-busy="true"` y se baja al
     dibujar, así que el lector de pantalla espera y lee lo nuevo. Cuánto puede
     tardar lo dice el texto que está al lado del botón, antes de apretarlo.
   - Si no vuelve, la página lo dice. Pasados `data-espera` segundos —los mismos
     que el servidor y nginx le dan a un pedido, de `politicas.py`— se da por
     perdido y la zona muestra el estado que corresponda, dibujado en la página.
     Lo mismo si contesta con error. Nunca queda una espera colgada.
   - SIN `fetch` (un navegador viejo), la página completa de siempre.
   - Si este archivo no llega nunca, los botones no se ven (`.pj-preguntas` en
     `base.html` los muestra solo con `data-pj`) y el respaldo de CSS deja «no
     pudimos consultar»: un botón que no puede hacer nada es peor que no estar. */
(function () {
  var origen = document.getElementById("pj-origen");
  if (!origen) { return; }
  if (typeof window.fetch !== "function") {
    window.location.replace(origen.getAttribute("data-completo"));
    return;
  }
  document.documentElement.setAttribute("data-pj", "vivo");
  var espera = parseInt(origen.getAttribute("data-espera"), 10) * 1000;
  var error = document.getElementById("pj-error");
  var sinJuzgado = document.getElementById("pj-sin-juzgado");

  function zonas(que) {
    return document.querySelectorAll("[data-pj-zona='" + que + "']");
  }
  function perdido(que, zona) {
    /* El error lleva el número y el enlace de CADA edicto, así que hay
       una plantilla por edicto (`pj-error-<edicto>`); la general queda de
       respaldo. El id de la zona es `pj-<pregunta>-<edicto>`. */
    var propia = zona && zona.id ? document.getElementById(
      "pj-error-" + zona.id.slice(("pj-" + que + "-").length)) : null;
    var plantilla = que === "juzgado" ? sinJuzgado : (propia || error);
    return plantilla ? plantilla.innerHTML : "";
  }
  /* Sin pedir se ve el botón; pidiendo, la línea de espera (su `hidden`); con la
     respuesta, ninguna de las dos. `data-pj-pedido` saca el botón al pedir, así
     que nadie puede gastar dos preguntas del tope por la misma respuesta. */
  function espera_de(zona, ver) {
    var linea = zona.parentNode.querySelector(".pj-espera");
    if (!linea) { return; }
    if (ver) { linea.removeAttribute("hidden"); } else { linea.setAttribute("hidden", ""); }
  }
  function abrir(zona) {
    espera_de(zona, true);
    zona.setAttribute("aria-busy", "true");
    zona.parentNode.setAttribute("data-pj-pedido", "si");
  }
  function cerrar(zona, html) {
    espera_de(zona, false);
    zona.innerHTML = html;
    zona.setAttribute("aria-busy", "false");
    zona.setAttribute("data-lleno", "si");
    zona.removeAttribute("data-error");
    zona.parentNode.setAttribute("data-pj-pedido", "listo");
  }
  /* Con error la zona dice «podés volver a probar»: el botón vuelve, DESPUÉS del mensaje en el orden de lectura (se
     mueve el mismo botón, con su oyente), y apretarlo pide de nuevo sin recargar. */
  function fallado(zona, html) {
    cerrar(zona, html);
    zona.setAttribute("data-error", "si");
    var pregunta = zona.parentNode, boton = pregunta.querySelector("[data-pj-que]");
    pregunta.removeAttribute("data-pj-pedido");
    if (boton) { pregunta.insertBefore(boton, zona.nextSibling); }
  }
  function reabrir(zona) {
    zona.removeAttribute("data-lleno");
    zona.removeAttribute("data-error");
    zona.innerHTML = "";
  }
  /* El servidor también contesta el error ya dibujado: `fallo` dice en qué preguntas. */
  function recibida(zona, grupo, que) {
    var mal = grupo.fallo && grupo.fallo.indexOf(que) >= 0;
    (mal ? fallado : cerrar)(zona, grupo[que]);
  }
  /* Lo que falta contestar. Al reintentar, una respuesta buena de otro edicto no se borra ni se vuelve a pedir. */
  function sin_respuesta(que) {
    var i, salida = [], todas = zonas(que);
    for (i = 0; i < todas.length; i++) {
      if (!todas[i].getAttribute("data-lleno") || todas[i].getAttribute("data-error")) { salida.push(todas[i]); }
    }
    return salida;
  }
  /* Lo que no se llenó con la respuesta, con el estado que corresponda: una
     zona que se queda esperando es la espera infinita que no puede haber. */
  function completar(que, todas) {
    var i;
    for (i = 0; i < todas.length; i++) {
      if (!todas[i].getAttribute("data-lleno")) { fallado(todas[i], perdido(que, todas[i])); }
    }
    /* Al llegar la respuesta el botón desaparece; el foco se lleva a la primera respuesta, para que no quede lejos de donde estaba la persona
        (`tabindex="-1"`: se puede enfocar sin entrar en el orden del teclado). */
    if (todas.length) { todas[0].setAttribute("tabindex", "-1"); try { todas[0].focus(); } catch (e) { /* sin foco programático: queda donde estaba */ } }
  }

  /* Una pregunta, todos los edictos de la página. La respuesta trae un bloque
     por edicto, así que un botón contesta esa pregunta en todos: con tres
     coincidencias, apretar tres veces lo mismo sería gastar tres preguntas del
     tope por una sola respuesta.

     De a uno a medida que llegan.
     Un resultado con varios edictos puede tardar más que el plazo de un pedido, así que el servidor consulta lo que entra en su
     presupuesto y dice desde cuál sigue. Cada tanda se dibuja apenas llega, y la
     que no vuelva deja sus zonas con su estado. */
  function preguntar(que) {
    var terminado = false;
    var i, todas = sin_respuesta(que);
    for (i = 0; i < todas.length; i++) { reabrir(todas[i]); abrir(todas[i]); }

    function fallar() {
      if (terminado) { return; }
      terminado = true;
      completar(que, todas);
    }
    function pedir(desde) {
      var control = typeof window.AbortController === "function" ? new AbortController() : null;
      var reloj = window.setTimeout(function () {
        if (control) { control.abort(); }
        fallar();
      }, espera);
      var url = origen.getAttribute("data-pj") + "?que=" + encodeURIComponent(que);
      if (desde) { url += "&desde=" + desde; }
      fetch(url, { credentials: "same-origin", signal: control ? control.signal : undefined })
        .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.json(); })
        .then(function (datos) {
          if (terminado) { return; }
          window.clearTimeout(reloj);
          datos.grupos.forEach(function (g) {
            var zona = document.getElementById("pj-" + que + "-" + g.edicto);
            if (zona && g[que]) { recibida(zona, g, que); }
          });
          if (datos.siguiente) { pedir(datos.siguiente); } else { terminado = true; completar(que, todas); }
        })
        .catch(function () { window.clearTimeout(reloj); fallar(); });
    }
    /* Un edicto por pedido: cada zona dice de qué edicto y de
       qué publicación sale, y el servidor lee solo esa: pedir «todos» releería
       todas las publicaciones del aviso y chocaría con el corte de 60 s. El
       primero no lleva `sigue` y gasta la apertura; los demás no. Una zona sin
       esos datos se pide entera. */
    var gastada = false;
    function pedirUno(k) {
      if (k >= todas.length) { terminado = true; completar(que, todas); return; }
      var zona = todas[k], control = typeof window.AbortController === "function" ? new AbortController() : null;
      var reloj = window.setTimeout(function () {
        if (control) { control.abort(); }
        fallar();
      }, espera);
      var url = origen.getAttribute("data-pj") + "?que=" + encodeURIComponent(que) +
        "&edicto=" + encodeURIComponent(zona.getAttribute("data-pj-edicto")) +
        "&pub=" + encodeURIComponent(zona.getAttribute("data-pj-pub"));
      if (gastada) { url += "&sigue=1"; }
      /* El servidor nunca espera al Poder Judicial: si lo que se pide
         no estaba precalculado, arranca la consulta y contesta `pendiente`. Se
         repite el MISMO pedido con `sondeo=1` cada `data-entre` segundos, hasta
         `data-sondeo` segundos; pasado eso la zona dice «no pudimos consultar»,
         como con cualquier espera que no vuelve. `sondeo` no cambia `sigue`: el
         pedido que gasta la pregunta sigue siendo el primero. */
      var limite = new Date().getTime() +
        parseInt(origen.getAttribute("data-sondeo") || "30", 10) * 1000;
      function pedirEsta(sondeando) {
        fetch(sondeando ? url + "&sondeo=1" : url,
              { credentials: "same-origin", signal: control ? control.signal : undefined })
          .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.json(); })
          .then(function (datos) {
            if (terminado) { return; }
            if (datos.pendiente) {
              if (new Date().getTime() >= limite) { window.clearTimeout(reloj); fallar(); return; }
              window.setTimeout(function () { pedirEsta(true); },
                                parseInt(origen.getAttribute("data-entre") || "3", 10) * 1000);
              return;
            }
            window.clearTimeout(reloj);
            recibir(datos);
          })
          .catch(function () { window.clearTimeout(reloj); fallar(); });
      }
      function recibir(datos) {
          if (datos.grupos.length) { gastada = true; }
          datos.grupos.forEach(function (g) {
            var z = document.getElementById("pj-" + que + "-" + g.edicto);
            if (z && g[que]) { recibida(z, g, que); }
          });
          pedirUno(k + 1);
      }
      pedirEsta(false);
    }
    var porEdicto = todas.length > 0;
    for (i = 0; i < todas.length; i++) {
      if (!todas[i].getAttribute("data-pj-pub") || !todas[i].getAttribute("data-pj-edicto")) { porEdicto = false; }
    }
    if (porEdicto) { pedirUno(0); } else { pedir(0); }
  }

  /* El oyente va en cada botón y no delegado en el documento: `closest` no
     está en todos los navegadores que sí tienen `fetch`, y un botón que no hace
     nada no se distingue de uno que anda. Se llama otra vez cuando llega el
     cuerpo de la página: los botones no existían al cargar. */
  function enlazar() {
    var botones = document.querySelectorAll("[data-pj-que]"), j;
    for (j = 0; j < botones.length; j++) {
      (function (boton) {
        boton.addEventListener("click", function () {
          preguntar(boton.getAttribute("data-pj-que"));
        });
      })(botones[j]);
    }
  }

  /* La página se arma sola. El servidor contesta enseguida
     con las fechas y arranca la lectura de las publicaciones en segundo plano;
     acá se pregunta cada `data-entre` segundos, hasta `data-maximo`. Cada
     pregunta contesta al instante —nunca espera a la lectura—. Cuando llega el
     cuerpo se reemplaza la zona viva (`aria-busy` baja y el lector de pantalla
     lo lee); si no llega en el plazo, o contesta con error, la página lo dice
     con el texto ya dibujado. Nunca queda una espera colgada. */
  var buscar = origen.getAttribute("data-buscar");
  var cuerpo = document.getElementById("edicto-cuerpo");
  function sondear() {
    var entre = parseInt(origen.getAttribute("data-entre"), 10) * 1000;
    var maximo = parseInt(origen.getAttribute("data-maximo"), 10) * 1000;
    var inicio = new Date().getTime(), terminado = false;
    function perder() {
      if (terminado) { return; }
      terminado = true;
      var plantilla = document.getElementById("pj-busqueda-perdida");
      cuerpo.innerHTML = plantilla ? plantilla.innerHTML : "";
      cuerpo.setAttribute("aria-busy", "false");
    }
    function otra() {
      if (terminado) { return; }
      if (new Date().getTime() - inicio >= maximo) { perder(); return; }
      fetch(buscar, { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.json(); })
        .then(function (datos) {
          if (terminado) { return; }
          if (!datos.listo) { window.setTimeout(otra, entre); return; }
          terminado = true;
          cuerpo.innerHTML = datos.html;
          cuerpo.setAttribute("aria-busy", "false");
          enlazar();
          if (window.expeGlosario) { window.expeGlosario(); }
        })
        .catch(perder);
    }
    otra();
  }
  if (buscar && cuerpo) { sondear(); } else { enlazar(); }
})();
