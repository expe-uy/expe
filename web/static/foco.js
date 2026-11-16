/* Llevar el foco a lo que la persona tiene que oír.
   Una página que se dibuja de nuevo después de mandar un formulario (el error del alta, el resultado de la búsqueda de edictos) no mueve el foco por sí sola, y un
   `role="alert"` que ya estaba en el HTML de la carga muchos lectores no lo leen, o lo leen muchos elementos después. El servidor marca con
   `data-foco` lo que hay que anunciar (el campo que falló, el aviso de un error sin campo, o la respuesta del resultado) y esto le pone el foco.
   Sin JavaScript queda el `autofocus` del campo. Nada de afuera, nada que se guarde, ningún pedido. */
(function () {
  var destino = document.querySelector("[data-foco]");
  if (!destino) { return; }
  /* `preventScroll: false` a propósito: el foco tiene que llevar la vista hasta el campo, que puede estar fuera de la pantalla. */
  try { destino.focus({ preventScroll: false }); } catch (e) { destino.focus(); }
})();
