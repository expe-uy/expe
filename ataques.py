"""El registro de ataques a la búsqueda por nombre. EXCEPCIÓN A R8, decidida a propósito y escrita acá.

Una conexión queda MARCADA cuando choca contra un tope de la búsqueda sin cuenta (`MOTIVOS_DE_TOPE`) o manda pruebas de trabajo inválidas de forma repetida; desde entonces,
y por `politicas.ATAQUES_MARCA_HORAS` después de su último choque, cada pedido suyo se guarda: IP completa, hora, User-Agent, resultado y un SOBRE SELLADO con las cabeceras y los
nombres que intentó buscar. **Lo anterior al choque no existe**: antes de marcarla no se guarda nada, y quien no choca nunca no deja fila.

Los resguardos, y dónde está cada uno:
  - **El servidor no puede leer los nombres**: van en un sobre cifrado con una clave pública (`sobre_sellado`). SIN esa clave no se guarda nada y se cuenta (`ATAQUE_SIN_CLAVE`):
    guardar en claro "mientras tanto" sería la falla silenciosa que esta excepción existe para no tener.
  - Dos tablas aparte (migración 033), sin referencias a cuentas, suscripciones ni nombres vigilados.
  - Se borra a los 90 días (`borrar_vencidos`, en mantenimiento), salvo lo marcado «denuncia».
  - Nunca falla el pedido: cualquier error se loguea por su clase y la búsqueda sigue.
"""
import hashlib
import ipaddress
import json
import logging
from datetime import timedelta

import metricas
import politicas
import sobre_sellado
import topes

log = logging.getLogger("ataques")

MOTIVO_TOPE_IP_DIA = "tope_ip_dia"
MOTIVO_TOPE_CUPO = "tope_cupo"
MOTIVO_TOPE_GLOBAL = "tope_global"
MOTIVO_PRUEBA = "prueba_invalida"
MOTIVO_DENTRO_DE_MARCA = "conexion_marcada"
_SUBRED_DIA = "busqueda_nombre_subred:"
# Los que marcan a una conexión por sí solos. El global está aparte: ver `politicas.ATAQUES_MARCA_POR_TOPE_GLOBAL`.
MOTIVOS_DE_TOPE = (MOTIVO_TOPE_IP_DIA,)
# El cupo por HORA de la búsqueda por nombre tampoco marca ni guarda el nombre sellado: es del sistema entero, no de quien lo gasta, por el mismo motivo por el que el tope global del día no marca. Ver `politicas.ATAQUES_MARCA_POR_CUPO_HORA`.
# Los pedidos que chocaron contra algo: los únicos de una red marcada de los que se guarda el nombre (cifrado).
# NO incluye el tope GLOBAL: con el día agotado cada persona honesta choca contra él, y su nombre no se guarda.
MOTIVOS_CON_NOMBRE = (MOTIVO_TOPE_IP_DIA, MOTIVO_PRUEBA)
CABECERAS_EXCLUIDAS = ("cookie", "authorization", "proxy-authorization", "set-cookie")


def clave_publica(ruta=None):
    """La clave pública en base64, o None si no está (y entonces no se guarda nada)."""
    try:
        with open(ruta or politicas.ATAQUES_CLAVE_PUBLICA, encoding="ascii") as f:
            return f.read().strip() or None
    except OSError:
        return None


def _red(ip):
    return topes._red_de_la_conexion(ip or "?")


def _completa(ip):
    """La IP tal como llegó (la completa, no el bloque), normalizada si es una dirección."""
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return ip or "?"


def _subred(ip):
    import registro_busquedas
    return registro_busquedas.subred(ip)


def esta_marcada(conn, ip, ahora):
    """True si la conexión (su bloque) o su SUBRED están marcadas ahora."""
    return conn.execute("select 1 from ataques_conexiones where red in (%s, %s) and hasta > %s",
                        (_red(ip), _subred(ip), ahora)).fetchone() is not None


def _marcar(conn, red, ahora, ip=None):
    """Marca una conexión o una subred por `ATAQUES_MARCA_HORAS`. Devuelve True si NO estaba marcada. `ip` es la que la hizo pasar el umbral (la «última IP» del registro)."""
    hasta = ahora + timedelta(hours=politicas.ATAQUES_MARCA_HORAS)
    previa = conn.execute("select hasta from ataques_conexiones where red = %s", (red,)).fetchone()
    # «Nueva» = no estaba marcada ahora. La fila puede existir sin estarlo (el camino de las pruebas inválidas la crea con `hasta = ahora`): por eso no se mira si la fila existía.
    nueva = previa is None or previa[0] <= ahora
    conn.execute(
        """insert into ataques_conexiones (red, marcada_at, hasta, ultima_ip) values (%s, %s, %s, %s)
           on conflict (red) do update set hasta = excluded.hasta,
             marcada_at = case when ataques_conexiones.hasta > %s then ataques_conexiones.marcada_at else excluded.marcada_at end,
             ultima_ip = case when ataques_conexiones.hasta > %s then ataques_conexiones.ultima_ip else excluded.ultima_ip end""",
        (red, ahora, hasta, _completa(ip) if ip else None, ahora, ahora))
    if nueva:
        metricas.contar(conn, ahora.date(), metricas.ATAQUE_CONEXION_MARCADA)
    return nueva


def _prueba_invalida(conn, ip, ahora):
    """Cuenta una prueba de trabajo inválida; True si la conexión ya llegó al umbral dentro de la ventana."""
    ventana = timedelta(minutes=politicas.ATAQUES_PRUEBAS_VENTANA_MINUTOS)
    conn.execute(
        """insert into ataques_conexiones (red, marcada_at, hasta, pruebas_invalidas, ventana_desde) values (%s, %s, %s, 1, %s)
           on conflict (red) do update set
             pruebas_invalidas = case when ataques_conexiones.ventana_desde > %s then ataques_conexiones.pruebas_invalidas + 1 else 1 end,
             ventana_desde = case when ataques_conexiones.ventana_desde > %s then ataques_conexiones.ventana_desde else %s end""",
        (_red(ip), ahora, ahora, ahora, ahora - ventana, ahora - ventana, ahora))
    n = conn.execute("select pruebas_invalidas from ataques_conexiones where red = %s", (_red(ip),)).fetchone()[0]
    return n >= politicas.ATAQUES_PRUEBAS_INVALIDAS_UMBRAL


def observar(conn, ahora, ip, resultado, motivo=None, formulario=None, cabeceras=None, user_agent=None, prueba_resuelta=None, clave=None, avisar=None):
    """Registra este pedido si su conexión está (o queda) marcada. Nunca levanta; devuelve True si guardó una fila.

    `motivo`: uno de los `MOTIVO_*` si el pedido chocó contra algo, o None si pasó. `formulario`: los campos buscados (apellidos, nombres), que SOLO viajan cifrados.
    """
    try:
        with conn.transaction():  # Un punto de guardado: si algo falla acá, no arrastra la transacción del pedido
            return _observar(conn, ahora, ip, resultado, motivo, formulario, cabeceras, user_agent, prueba_resuelta, clave, avisar)
    except Exception as e:  # Solo la clase: la excepción de la base puede traer los valores
        log.warning("registro de ataques falló: %s", type(e).__name__)
        try:  # Una inserción que falla no puede ser silenciosa: se cuenta, y el resumen alerta
            metricas.contar(conn, ahora.date(), metricas.ATAQUE_NO_GRABADO)
        except Exception:
            pass
        return False


def _contenido(formulario, cabeceras):
    """Lo que se sella, con TECHO (`ATAQUES_MAX_BYTES_SOBRE`): primero se acortan los valores, y si todavía no entra se sueltan las cabeceras.

    Un atacante controla las cabeceras: sin techo, una de megabytes llenaría la tabla de un solo pedido."""
    nombres = [[k, str(v)[:120]] for k, v in (formulario or {}).items()]
    cab = {k: v for k, v in (cabeceras or {}).items() if k.lower() not in CABECERAS_EXCLUIDAS}
    for largo in (None, 200, 60):
        c = {k: (v if largo is None else str(v)[:largo]) for k, v in cab.items()}
        dato = json.dumps({"nombres": nombres, "cabeceras": c}, ensure_ascii=False).encode("utf-8")
        if len(dato) <= politicas.ATAQUES_MAX_BYTES_SOBRE:
            return dato
    return json.dumps({"nombres": nombres, "cabeceras": {"(recortadas)": "superaban el techo"}}, ensure_ascii=False).encode("utf-8")


def _filas_de_la_marca(conn, ip, ahora):
    """Cuántos pedidos ya se guardaron de esta conexión o de su subred dentro de la ventana de marca."""
    return conn.execute(
        "select count(*) from ataques_pedidos where (red = %s or subred = %s) and momento > %s",
        (_red(ip), _subred(ip), ahora - timedelta(hours=politicas.ATAQUES_MARCA_HORAS))).fetchone()[0]


def _huella_subred(subred, ahora):
    """La subred con el día adentro, como `topes.huella_ip`: no se puede seguir a la misma subred de un día al otro."""
    return hashlib.sha256(f"{topes._dia(ahora).toordinal()}|{subred}".encode()).hexdigest()[:20]


def _marcar_subred(conn, ip, ahora, avisar=None):
    """Cuenta la búsqueda en su subred del día; al llegar al umbral la marca. NO corta nada: solo registra desde ahí."""
    import registro_busquedas
    sub = _subred(ip)
    n = topes._sumar_del_dia(conn, f"{_SUBRED_DIA}{_huella_subred(sub, ahora)}", ahora)
    if n < politicas.MAX_BUSQUEDAS_NOMBRE_SUBRED_DIA:
        return False
    if _marcar(conn, sub, ahora, ip):
        metricas.contar(conn, ahora.date(), metricas.ATAQUE_SUBRED_MARCADA)
        registro_busquedas.alertar(conn, ahora, registro_busquedas.ALERTA_SUBRED, avisar)
        (avisar or registro_busquedas._avisar)(
            "Búsquedas sin cuenta: una subred pasó el umbral del día y quedó marcada. Desde ahora se registra cada pedido de esa red, con la IP, y se conserva por "
            f"{politicas.ATAQUES_DIAS_DE_VIDA} días. Sin cortar nada. Se lee con scripts/leer_ataques.py.")
    return True


def _observar(conn, ahora, ip, resultado, motivo, formulario, cabeceras, user_agent, prueba_resuelta, clave, avisar=None):
    import registro_busquedas
    conexion_nueva = False
    if (motivo in MOTIVOS_DE_TOPE or (motivo == MOTIVO_TOPE_GLOBAL and politicas.ATAQUES_MARCA_POR_TOPE_GLOBAL)
            or (motivo == MOTIVO_TOPE_CUPO and politicas.ATAQUES_MARCA_POR_CUPO_HORA)):
        conexion_nueva = _marcar(conn, _red(ip), ahora, ip)
    elif motivo == MOTIVO_PRUEBA and _prueba_invalida(conn, ip, ahora):
        conexion_nueva = _marcar(conn, _red(ip), ahora, ip)
    if conexion_nueva:
        registro_busquedas.alertar(conn, ahora, registro_busquedas.ALERTA_CONEXION, avisar)
    if prueba_resuelta and motivo != MOTIVO_TOPE_GLOBAL:
        _marcar_subred(conn, ip, ahora, avisar)  # La «última IP» queda en `ataques_conexiones.ultima_ip` y, con la alerta, en el registro corto 90 días
    if not esta_marcada(conn, ip, ahora):
        return False
    # Dentro de una red marcada el sobre con el nombre se guarda SOLO si el pedido chocó contra algo. El vecino honesto de una red compartida que pasa no
    # deja su nombre: queda su fila del registro corto (IP, hora, cadencia, sin nombre).
    if motivo not in MOTIVOS_CON_NOMBRE:
        return False
    clave = clave if clave is not None else clave_publica()
    if not clave:
        metricas.contar(conn, ahora.date(), metricas.ATAQUE_SIN_CLAVE)
        log.warning("ataque sin registrar: no hay clave pública en %s", politicas.ATAQUES_CLAVE_PUBLICA)
        return False
    if _filas_de_la_marca(conn, ip, ahora) >= politicas.ATAQUES_MAX_FILAS_MARCA:
        metricas.contar(conn, ahora.date(), metricas.ATAQUE_NO_GRABADO)  # El tope de filas: una conexión marcada no puede llenar la tabla
        return False
    sobre = sobre_sellado.sellar(clave, _contenido(formulario, cabeceras))
    conn.execute(
        """insert into ataques_pedidos (red, subred, ip, momento, user_agent, resultado, motivo, prueba_resuelta, sobre)
           values (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (_red(ip), _subred(ip), _completa(ip), ahora, (user_agent or "")[:300] or None, resultado, motivo or MOTIVO_DENTRO_DE_MARCA, prueba_resuelta, sobre))
    metricas.contar(conn, ahora.date(), metricas.ATAQUE_REGISTRADO)
    return True


def borrar_vencidos(conn, ahora):
    """Mantenimiento: lo de más de `ATAQUES_DIAS_DE_VIDA` días, salvo lo marcado «denuncia»; y las marcas ya vencidas. Devuelve cuántos pedidos."""
    corte = ahora - timedelta(days=politicas.ATAQUES_DIAS_DE_VIDA)
    n = conn.execute("delete from ataques_pedidos where momento < %s and not denuncia", (corte,)).rowcount
    # Una marca con un pedido «denuncia» no vence: su `ultima_ip` es parte de la prueba.
    conn.execute("""delete from ataques_conexiones c where c.hasta < %s and not exists (
                       select 1 from ataques_pedidos p where p.denuncia and (p.red = c.red or p.subred = c.red))""", (corte,))
    return n
