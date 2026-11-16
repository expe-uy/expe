/* Service worker mínimo. Existe para que la web se pueda instalar, y
   no hace nada más: sin manejador de `fetch`, sin caché y sin avisos push.
   Los enlaces de la web son credenciales y cada pedido va a la red. Un
   test prohíbe que este archivo nombre un caché o un manejador de pedidos. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
