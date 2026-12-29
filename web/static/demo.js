/* La demo de la portada: un teléfono que recibe un aviso, abre el expediente, recibe el aviso de un edicto y lo abre, y
   vuelve a empezar. Las pantallas son las de la app, en marcos; acá se elige cuál se ve, se baja y se mueve el puntero.
   Todo sale de un reloj propio, así «Pausar» frena lo que sea que esté pasando. Sin JavaScript queda el expediente
   quieto. No habla con nadie ni guarda nada. */
(function () {
  var demo = document.querySelector(".px-demo");
  var vidrio = demo && demo.querySelector(".px-cel__vidrio");
  if (!vidrio) { return; }
  var cursor = vidrio.querySelector(".px-cel__cursor");
  var pausar = demo.querySelector("[data-pausar]");
  var siguiente = demo.querySelector("[data-siguiente]");
  var pantalla = function (nombre) { return vidrio.querySelector('[data-pantalla="' + nombre + '"]'); };
  var pagina = function (nombre) { return pantalla(nombre).contentDocument; };
  var buscar = function (nombre, selector) {
    return selector === null ? pantalla(nombre).querySelector(".px-cel__boton") : pagina(nombre).querySelector(selector);
  };
  var rodillo = function (nombre) { var d = pagina(nombre); return d.scrollingElement || d.documentElement; };

  var mostrar = function (nombre) {
    var todas = vidrio.querySelectorAll("[data-pantalla]");
    for (var i = 0; i < todas.length; i++) { todas[i].classList.toggle("ve", todas[i].getAttribute("data-pantalla") === nombre); }
    cursor.style.opacity = 0;
  };
  // Los estados de una pantalla (antes y después de tocar un botón): se ve uno por vez.
  var estado = function (nombre, n) {
    var partes = pagina(nombre).querySelectorAll("[data-estado]");
    for (var i = 0; i < partes.length; i++) { partes[i].hidden = partes[i].getAttribute("data-estado") !== String(n); }
  };

  // --- Los pasos: cada uno dura `ms`, hace algo al empezar y, si quiere, algo en cada cuadro. ---
  var pasos = [];
  var paso = function (ms, empezar, cuadro) { pasos.push({ ms: ms, empezar: empezar, cuadro: cuadro }); };
  var ver = function (nombre, ms, n) {
    paso(ms, function () {
      if (nombre.indexOf("aviso") !== 0) { rodillo(nombre).scrollTop = 0; if (n !== undefined) { estado(nombre, n); } }
      mostrar(nombre);
    });
  };
  // Baja hasta que lo buscado quede a `a` píxeles del borde de arriba (sin `selector`, hasta el final).
  var bajar = function (nombre, selector, a) {
    var desde, hasta;
    var p = { ms: 0, empezar: function () {
      var r = rodillo(nombre);
      var tope = r.scrollHeight - r.clientHeight;
      desde = r.scrollTop;
      var destino = selector ? desde + buscar(nombre, selector).getBoundingClientRect().top - a : tope;
      hasta = Math.max(0, Math.min(tope, destino));
      p.ms = Math.max(500, Math.min(3000, Math.abs(hasta - desde) * 2.6));
    }, cuadro: function (x) { rodillo(nombre).scrollTop = desde + (hasta - desde) * (x < .5 ? 2 * x * x : 1 - 2 * (1 - x) * (1 - x)); } };
    pasos.push(p);
  };
  // El puntero llega hasta el botón y lo toca.
  var tocar = function (nombre, selector) {
    var x, y, boton;
    paso(900, function () {
      boton = buscar(nombre, selector);
      var r = boton.getBoundingClientRect();
      var caja = vidrio.getBoundingClientRect();
      var k = selector === null ? 1 : caja.width / 375;
      var origen = selector === null ? caja : { left: 0, top: 0 };
      x = (r.left - origen.left + r.width * .6) * k;
      y = (r.top - origen.top + r.height * .55) * k;
    }, function (t) {
      var q = 1 - Math.pow(1 - Math.min(1, t / .8), 3);
      cursor.style.opacity = Math.min(1, t * 4);
      cursor.style.transform = "translate(" + (x + 60 * (1 - q)) + "px," + (y + 90 * (1 - q)) + "px)";
    });
    paso(300, function () { boton.classList.add("demo-toque"); });
    paso(0, function () { boton.classList.remove("demo-toque"); });
  };

  ver("aviso", 1800); tocar("aviso", null);
  ver("panel", 1400); bajar("panel", "a.pie-ver", 640); tocar("panel", "a.pie-ver");
  ver("expediente", 1600, 0);
  bajar("expediente", '[data-estado="0"] .audiencia__avisos button', 430); paso(1400);
  tocar("expediente", '[data-estado="0"] .audiencia__avisos button');
  paso(2000, function () { estado("expediente", 1); cursor.style.opacity = 0; });
  bajar("expediente", '[data-estado="1"] .llano button[type="submit"]', 200); paso(900);
  tocar("expediente", '[data-estado="1"] .llano button[type="submit"]');
  paso(300, function () { estado("expediente", 2); cursor.style.opacity = 0; });
  bajar("expediente", '[data-estado="2"] .llano', 90); paso(5000);
  bajar("expediente", null); paso(1800);
  ver("aviso-edicto", 1800); tocar("aviso-edicto", null);
  ver("edicto", 1200, 0);
  bajar("edicto", '[data-estado="0"] .llano button[type="submit"]', 150); paso(3200);
  tocar("edicto", '[data-estado="0"] .llano button[type="submit"]');
  paso(300, function () { estado("edicto", 1); cursor.style.opacity = 0; });
  bajar("edicto", '[data-estado="1"] .llano', 90); paso(5000);
  bajar("edicto", null); paso(2000);

  var actual = 0, corrido = 0, antes = null, parado = false;
  var empezar = function () { if (pasos[actual].empezar) { pasos[actual].empezar(); } };
  var avanzar = function (ms) {
    corrido += ms;
    while (corrido >= pasos[actual].ms) {
      if (pasos[actual].cuadro) { pasos[actual].cuadro(1); }
      corrido -= pasos[actual].ms;
      actual = (actual + 1) % pasos.length;
      empezar();
    }
    if (pasos[actual].cuadro) { pasos[actual].cuadro(corrido / pasos[actual].ms); }
  };
  var latir = function (ahora) {
    // Con la pestaña escondida el navegador deja de latir: al volver no se saltea nada.
    if (antes !== null && !parado) { avanzar(Math.min(100, ahora - antes)); }
    antes = ahora;
    window.requestAnimationFrame(latir);
  };

  // Con menos movimiento no corre sola: se pasa de pantalla con un botón.
  var aMano = function () {
    var orden = ["aviso", "panel", "expediente", "aviso-edicto", "edicto"], i = 2;
    siguiente.hidden = false;
    siguiente.addEventListener("click", function () {
      i = (i + 1) % orden.length;
      if (orden[i] === "expediente") { estado("expediente", 2); }
      if (orden[i] === "edicto") { estado("edicto", 1); }
      mostrar(orden[i]);
    });
  };

  window.addEventListener("load", function () {
    if (!window.requestAnimationFrame || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) {
      aMano();
      return;
    }
    pausar.hidden = false;
    pausar.addEventListener("click", function () {
      parado = !parado;
      pausar.textContent = pausar.getAttribute(parado ? "data-seguir" : "data-pausar");
    });
    empezar();
    window.requestAnimationFrame(latir);
  });
})();
