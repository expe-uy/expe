"""
El comando /edictos en el núcleo del bot (R8).

Nombres inventados (R5). El seguimiento se prende con monkeypatch: en producción
`politicas.EDICTOS_ACTIVO` sigue apagado hasta que el feature esté completo.
"""

from datetime import datetime, timedelta

import pytest

import fechas
import marcado
import politicas
import textos
from bot import comandos, sesion
from tests import dobles
from tests.test_bot import RepoFalso, sus


class RepoEdictos(RepoFalso):
    """El repositorio falso del bot, con el seguimiento de edictos en memoria."""

    def __init__(self, seguimiento=None, busquedas=(), cambios=(), cubierta=True,
                 trabados=(), seguimientos=None, **kw):
        super().__init__(**kw)
        self._trabados = list(trabados)
        # CUÁNDO HIZO CADA BÚSQUEDA HACIA ATRÁS (B284), que es lo que guarda
        # `edictos_busquedas`. Reemplaza al flag `usado` de «una sola por cuenta».
        self._busquedas = list(busquedas)
        # LAS FILAS DE NOMBRE, VARIAS DESDE LA ETAPA 5 (B269). `seguimiento=` es
        # la forma de siempre —una sola, con id 11— y `seguimientos=` la lista
        # para los casos de dos nombres; cada fila completa lo que la base
        # completa sola, igual que el real (14.3).
        filas = list(seguimientos) if seguimientos else (
            [seguimiento] if seguimiento else [])
        self._segs = [self._completar(f, i) for i, f in enumerate(filas)]
        self._cambios = list(cambios)
        self._cubierta = cubierta
        self.ids = []   # (operación, seg_id): a qué fila le llegó cada una

    @staticmethod
    def _completar(fila, indice):
        return {"solo_busqueda": False, "id": 11 + indice,
                "alias": "mamá" if indice == 0 else f"alias {indice + 1}", **fila}

    @property
    def _seg(self):
        """La primera fila, para los casos de siempre que tienen una sola."""
        return self._segs[0] if self._segs else None

    @_seg.setter
    def _seg(self, valor):
        if valor is None:
            self._segs = []
        elif self._segs:
            self._segs[0] = self._completar(valor, 0) if "id" not in valor else valor
        else:
            self._segs = [self._completar(valor, 0)]

    def ventana_edictos_cubierta(self, conn, hoy):
        return self._cubierta

    def seguimiento_edictos(self, conn, usuario_id):
        # COMO EL REAL: la única fila, o None con varias (elegir una al azar no
        # se vería, 14.1).
        return dict(self._segs[0]) if len(self._segs) == 1 else None

    # LOS TRES DE LA ETAPA 5 (B269). El real no devuelve el nombre en la lista
    # —eso es R8— así que el doble tampoco: si lo trajera, un test podría
    # pasar en verde sobre una pantalla que muestra el nombre.
    def nombres_vigilados(self, conn, usuario_id):
        claves = ("id", "alias", "rastreo_pedido_at", "rastreo_hecho_at",
                  "solo_busqueda")
        return [{k: s.get(k) for k in claves} for s in self._segs]

    def nombre_vigilado(self, conn, usuario_id, seg_id):
        return next((dict(s) for s in self._segs if s["id"] == seg_id), None)

    # B370: LA MISMA PREGUNTA QUE EL REAL, NORMALIZADA Y SIN DEVOLVER NOMBRES.
    # El real compara con `reglas.normalizar`; el doble usa la misma función, que
    # es la única definición de «¿es el mismo texto?» (14.4). Si el doble
    # comparara exacto, el caso del mismo nombre con otra tilde pasaría en verde
    # acá y fallaría en producción.
    def ya_vigila_el_nombre(self, conn, usuario_id, apellidos, nombres,
                            excepto=None):
        from worker import reglas
        clave = (reglas.normalizar(apellidos), reglas.normalizar(nombres))
        return any(
            (reglas.normalizar(s.get("apellidos") or ""),
             reglas.normalizar(s.get("nombres") or "")) == clave
            for s in self._segs if s["id"] != excepto)

    def cuantos_nombres_vigilados(self, conn, usuario_id):
        return len(self._segs)

    def busquedas_edictos(self, conn, usuario_id):
        return sorted(self._busquedas)

    # SIN NINGÚN RESULTADO ENTREGADO, que es el caso por defecto (B266): el real
    # siempre tiene estas dos, así que el doble las trae y no las inventa cada
    # caso (14.3). `tests/test_edictos_reenviar.py` las sobrescribe.
    def ultimo_resultado_edictos(self, conn, usuario_id):
        return None

    # SIN NINGUNA BÚSQUEDA TRABADA, que es el caso por defecto (B206). El real
    # devuelve filas (usuario_id, rastreo_pedido_at), así que el doble devuelve
    # una lista vacía y no None (14.3).
    def rastreos_trabados(self, conn, ahora):
        return list(self._trabados)

    def reenviar_resultado_edictos(self, conn, usuario_id, tope):
        return False

    def cambios_nombre_edictos(self, conn, usuario_id, desde):
        return sorted(c for c in self._cambios if c >= desde)

    def activar_edictos(self, conn, usuario_id, apellidos, nombres, con_rastreo,
                        solo_busqueda=False, alias=None):
        self.hecho.append(("activar", apellidos, nombres, con_rastreo, solo_busqueda))
        self.alias_activado = alias
        nuevo_id = max([s["id"] for s in self._segs] + [10]) + 1
        self._segs.append({"id": nuevo_id, "alias": alias or f"nombre {len(self._segs) + 1}",
                           "apellidos": apellidos, "nombres": nombres,
                           "rastreo_pedido_at": None, "rastreo_hecho_at": None,
                           "nombre_desde": None, "solo_busqueda": solo_busqueda})
        if con_rastreo:
            self._busquedas.append(datetime.now(politicas.TZ))
        return nuevo_id

    def _fila(self, seg_id):
        return next(i for i, s in enumerate(self._segs) if s["id"] == seg_id)

    def seguir_ademas_de_buscar(self, conn, seg_id):
        self.hecho.append(("seguir_ademas_de_buscar",))
        self.ids.append(("seguir_ademas_de_buscar", seg_id))
        i = self._fila(seg_id)
        self._segs[i] = {**self._segs[i], "solo_busqueda": False}

    # LAS TRES VAN POR `seg_id` DESDE LA ETAPA 5 (B269): la unidad es la fila.
    def cambiar_nombre_edictos(self, conn, seg_id, apellidos, nombres, solo_nuevas):
        self.hecho.append(("cambiar", apellidos, nombres, solo_nuevas))
        self.ids.append(("cambiar", seg_id))

    def nueva_busqueda_edictos(self, conn, seg_id, apellidos, nombres):
        self.hecho.append(("otra_busqueda", apellidos, nombres))
        self.ids.append(("otra_busqueda", seg_id))
        ahora = datetime.now(politicas.TZ)
        i = self._fila(seg_id)
        self._segs[i] = {**self._segs[i], "apellidos": apellidos, "nombres": nombres,
                         "rastreo_pedido_at": ahora, "rastreo_hecho_at": None}
        self._busquedas.append(ahora)

    def cambiar_alias_vigilado(self, conn, usuario_id, seg_id, alias):
        # IMITA AL REAL: escribe el alias y NADA MÁS. No cuenta un cambio de
        # nombre ni toca `nombre_desde`, que es la distinción de B269 (h).
        self.hecho.append(("alias", alias))
        self.ids.append(("alias", seg_id))
        i = self._fila(seg_id)
        self._segs[i] = {**self._segs[i], "alias": alias}

    def apagar_edictos(self, conn, usuario_id, seg_id):
        self.hecho.append(("apagar",))
        self.ids.append(("apagar", seg_id))
        self._segs = [s for s in self._segs if s["id"] != seg_id]


def hablar(repo, texto, explicito=False):
    """Como llega del adaptador: la barra ya viene sacada, y `explicito` dice
    si la tenía."""
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, texto, lambda iue: {},
                         explicito=explicito)
    return marcado.sin_marcas(r)


@pytest.fixture
def activo(monkeypatch):
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)


SEGUIMIENTO = {"apellidos": "Inventado Ejemplo", "nombres": "Nombre",
               "rastreo_pedido_at": None, "rastreo_hecho_at": None, "nombre_desde": None}


def _hace(dias):
    return datetime.now(politicas.TZ) - timedelta(days=dias)


# UNA BÚSQUEDA HECHA, CON CUPO DE SOBRA: es el estado normal de quien ya buscó.
UNA_BUSQUEDA = (_hace(2),)
# EL TECHO DEL PRIMER TRAMO, en días distintos para que lo que frene sea el tramo
# y no el tope del día: con esto no le quedan búsquedas, y la fecha de liberación
# sale de la más vieja (`politicas.TRAMOS_BUSQUEDAS_EDICTOS`).
SIN_CUPO = tuple(_hace(d) for d in
                 range(politicas.TRAMOS_BUSQUEDAS_EDICTOS[0][1], 0, -1))


def test_con_el_seguimiento_apagado_es_un_comando_que_no_existe():
    assert hablar(RepoEdictos(), "edictos", explicito=True) == textos.BOT_NO_ENTENDI


def test_activar_de_punta_a_punta(activo):
    repo = RepoEdictos()
    assert hablar(repo, "vigilar", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    assert hablar(repo, "Rodríguez Silva") == textos.EDICTOS_PREGUNTA_NOMBRES
    # EL ALIAS SE PIDE ANTES DE CONFIRMAR (etapa 5, decisión 5): es con lo que
    # el aviso va a nombrar el nombre, y el nombre no viaja (R1).
    assert hablar(repo, "María Fernanda") == textos.EDICTOS_PREGUNTA_ALIAS
    r = hablar(repo, "mamá")
    assert "María Fernanda Rodríguez Silva" in r, "nombres y después apellidos"
    assert textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS) in r
    assert r.rstrip().endswith("¿Lo vigilamos?")
    # B345: LA SALIDA SE FUE DE LA CONFIRMACIÓN Y ESTÁ EN EL MENSAJE DE DESPUÉS DEL
    # SÍ, con el comando que es. Este test exigía la frase en la confirmación, y
    # decía `/edictos`, que ya no existe: se invierte a propósito y se cruza con el
    # lugar nuevo, para que la salida no quede en ningún lado.
    assert "dejemos de vigilarlo" not in r and "/edictos" not in r
    assert "Rastrearemos" not in r
    activado = hablar(repo, "si")
    assert activado == textos.EDICTOS_ACTIVADO
    assert "Para dejar de vigilarlo: /vigilar." in activado
    assert ("activar", "Rodríguez Silva", "María Fernanda", True, False) in repo.hecho
    assert repo.alias_activado == "mamá", "el alias que escribió es el que se guarda"


def test_un_apellido_que_se_lee_como_comando_es_el_apellido(activo):
    """Sin barra, con la pregunta abierta, "Juzgado" es un apellido."""
    repo = RepoEdictos()
    hablar(repo, "vigilar", explicito=True)
    assert hablar(repo, "Juzgado") == textos.EDICTOS_PREGUNTA_NOMBRES


def test_un_comando_con_barra_descarta_la_pregunta(activo):
    repo = RepoEdictos()
    hablar(repo, "vigilar", explicito=True)
    assert hablar(repo, "ayuda", explicito=True) != textos.EDICTOS_PREGUNTA_NOMBRES
    assert repo.estado(None, 1)["eligiendo"] == sesion.AYUDA_MENU, "la pregunta se suelta y queda el menú de la ayuda (B909)"


def test_sin_letras_se_vuelve_a_pedir_y_a_la_segunda_se_deja_de_preguntar(activo, monkeypatch):
    monkeypatch.setattr(politicas, "INTENTOS_PREGUNTA", 2)  # el camino de repetir, con la política de antes
    repo = RepoEdictos()
    hablar(repo, "vigilar", explicito=True)
    assert hablar(repo, "1234") == textos.EDICTOS_SIN_APELLIDOS
    assert "edictos" in hablar(repo, "----")
    assert repo.estado(None, 1)["eligiendo"] is None


def test_con_un_solo_apellido_se_advierte_antes_de_confirmar(activo):
    repo = RepoEdictos()
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "de la Fuente")
    hablar(repo, "Juan")
    # EL ALIAS VA EN EL MEDIO desde la etapa 5 (decisión 5): la advertencia sale
    # en la confirmación, que ahora llega después de él.
    # 13/10/2026: UN SOLO PÁRRAFO de homónimos, con la variante de un apellido.
    r = hablar(repo, "papá")
    assert textos.EDICTOS_HOMONIMOS_UN_APELLIDO in r
    assert textos.EDICTOS_HOMONIMOS not in r, "no salen los dos párrafos seguidos"


def test_con_dos_apellidos_no_sale_la_advertencia_del_apellido_unico(activo):
    """La otra dirección (B345): la línea es de quien escribió UN apellido. Con dos
    sería ruido en un mensaje que se pidió que fuera corto."""
    repo = RepoEdictos()
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    r = hablar(repo, "mamá")  # el alias, desde la etapa 5
    assert textos.EDICTOS_HOMONIMOS_UN_APELLIDO not in r
    assert textos.EDICTOS_HOMONIMOS in r, "la salvedad de R8 sale siempre"


def test_sin_cupo_se_dice_que_el_seguimiento_solo_mira_lo_nuevo(activo):
    """Sin búsquedas disponibles, activar el seguimiento no hace ninguna hacia
    atrás, y la confirmación lo dice antes del «sí» (B284)."""
    repo = RepoEdictos(busquedas=SIN_CUPO)
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    r = hablar(repo, "mamá")
    # B624 M17: ya no dice «ya hicimos la búsqueda» (podía ser falso: el cupo agotado no implica que ESE nombre se haya buscado).
    assert "Por ahora no te quedan búsquedas hacia atrás, así que miramos solo las publicaciones desde hoy." in " ".join(r.split())
    assert "Como ya hicimos" not in r and "ya hicimos la búsqueda" not in r
    assert textos.de_la_ventana(politicas.MESES_NOMBRE_EDICTOS) not in r
    assert hablar(repo, "si") == textos.EDICTOS_ACTIVADO_SOLO_NUEVAS
    assert ("activar", "Rodríguez Silva", "María", False, False) in repo.hecho


def test_con_el_archivo_sin_cubrir_la_ventana_se_dice_en_el_momento(activo):
    """B180 (c): la búsqueda hacia atrás no arranca hasta que el archivo esté
    completo, y quien activa se entera ahí y no esperando un aviso que no llega.
    """
    repo = RepoEdictos(cubierta=False)
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    hablar(repo, "mamá")
    r = hablar(repo, "si")
    assert r == marcado.sin_marcas(textos.EDICTOS_ACTIVADO_SIN_ARCHIVO)
    # POR EL TEXTO COLAPSADO, no por el literal (B203): la frase la parte el ancho
    # del correo, así que buscarla tal cual da un rojo que no es del sistema.
    assert "Todavía no tenemos las publicaciones" in " ".join(r.split())
    assert "todavía no la podemos hacer" not in " ".join(r.split()).lower()
    assert ("activar", "Rodríguez Silva", "María", True, False) in repo.hecho


def test_sin_cupo_el_archivo_no_cambia_lo_que_se_dice(activo):
    """No hay búsqueda hacia atrás que esperar, así que el archivo no viene al
    caso: decir que falta sería hablar de algo que no le va a pasar."""
    repo = RepoEdictos(busquedas=SIN_CUPO, cubierta=False)
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    hablar(repo, "mamá")
    assert hablar(repo, "si") == textos.EDICTOS_ACTIVADO_SOLO_NUEVAS


def test_el_nombre_escrito_sale_escapado():
    """Va dentro de un mensaje HTML de Telegram."""
    datos = {"modo": "activar", "apellidos": "<b>Inventado</b>", "nombres": "Ana"}
    r = str(sesion._edictos_confirmacion(None, RepoEdictos(), 1, datos))
    assert "<b>Inventado" not in r and "&lt;b&gt;" in r


def test_activo_muestra_el_nombre_y_apagar_pide_confirmacion(activo):
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    # LA ENTRADA ES LA LISTA, con el alias y sin el nombre (R8); el nombre está
    # en la ficha, que la persona abre a propósito.
    lista = hablar(repo, "edictos", explicito=True)
    assert "mamá" in lista and "Nombre Inventado Ejemplo" not in lista
    assert repo.estado(None, 1)["eligiendo"] == sesion.NOMBRES_MENU
    assert "Nombre Inventado Ejemplo" in hablar(repo, "VER_NOMBRE 11", explicito=True)
    assert hablar(repo, "VIGILAR APAGAR 11", explicito=True).startswith(
        "Borraremos este nombre")
    assert hablar(repo, "si") == textos.EDICTOS_APAGADO
    assert ("apagar",) in repo.hecho
    assert repo.ids == [("apagar", 11)]


def test_no_apagar_deja_todo_como_estaba(activo):
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "EDICTOS APAGAR", explicito=True)
    assert hablar(repo, "no") == textos.EDICTOS_APAGAR_CANCELADO
    assert ("apagar",) not in repo.hecho


def test_el_tope_de_cambios_dice_desde_cuando(activo):
    ahora = datetime.now(politicas.TZ)
    viejo, nuevo = ahora - timedelta(days=80), ahora - timedelta(days=10)
    repo = RepoEdictos(seguimiento=SEGUIMIENTO, cambios=[viejo, nuevo])
    r = hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    libre = viejo + timedelta(days=politicas.DIAS_VENTANA_CAMBIOS_NOMBRE)
    assert libre.strftime("%d/%m/%Y") in r
    assert repo.estado(None, 1)["eligiendo"] is None


def test_cambiar_con_la_busqueda_hecha_mira_solo_lo_nuevo(activo):
    seg = dict(SEGUIMIENTO, rastreo_hecho_at=datetime.now(politicas.TZ))
    repo = RepoEdictos(seguimiento=seg)
    hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    hablar(repo, "Rodríguez Silva")
    assert "Como ya revisamos el historial con el nombre anterior" in hablar(repo, "María")
    assert hablar(repo, "si") == textos.EDICTOS_CAMBIADO
    assert ("cambiar", "Rodríguez Silva", "María", True) in repo.hecho


def test_sin_busqueda_el_cambio_dice_que_mira_desde_hoy(activo):
    """B227: un seguimiento activado con la búsqueda ya usada no tiene búsqueda
    con este nombre. Decía «aprovecharemos para hacer esa primera búsqueda», que
    no se iba a hacer; ahora dice lo que pasa, y el nombre nuevo mira desde hoy."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    hablar(repo, "Rodríguez Silva")
    r = hablar(repo, "María")
    assert "solo estaremos atentos a las publicaciones que salgan a partir" in " ".join(r.split())
    assert "primera búsqueda" not in r
    assert "ya revisamos el historial" not in r, "no hubo historial con el nombre anterior"
    hablar(repo, "si")
    assert ("cambiar", "Rodríguez Silva", "María", True) in repo.hecho


@pytest.mark.parametrize("cubierta, minutos", [(True, True), (False, False)])
def test_con_la_busqueda_pendiente_no_se_puede_cambiar_el_nombre(activo, cubierta, minutos):
    """B227: «Usar otro nombre» con la búsqueda en curso contesta que se puede
    cambiar cuando termine, y no abre el cambio. «Unos minutos» solo con el
    archivo completo."""
    for seg in (BUSQUEDA_PEDIDA, dict(SEGUIMIENTO, rastreo_pedido_at=datetime.now(politicas.TZ))):
        repo = RepoEdictos(seguimiento=seg, busquedas=UNA_BUSQUEDA, cubierta=cubierta)
        r = hablar(repo, "vigilar cambiar", explicito=True)
        assert r.startswith("Tenés una búsqueda en curso con este nombre: Nombre Inventado Ejemplo.")
        # B261 (24/09/2026): «menos de un minuto», que es lo que ahora tarda de
        # punta a punta. Con el archivo a medias no se promete ningún plazo.
        assert ("menos de un minuto" in r) is minutos
        assert repo.estado(None, 1)["eligiendo"] is None, "no queda el cambio abierto"
        assert not any(h[0] == "cambiar" for h in repo.hecho)


def test_al_si_se_vuelve_a_mirar_el_estado(activo):
    """B227, la red: si la búsqueda cambió de estado entre la confirmación y el
    «sí», no se aplica y se muestra la pantalla del estado real."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    # Entre la confirmación y el «sí», la búsqueda pasó a hecha.
    repo._seg = dict(repo._seg, rastreo_pedido_at=datetime.now(politicas.TZ),
                     rastreo_hecho_at=datetime.now(politicas.TZ))
    r = hablar(repo, "si")
    assert "Como ya revisamos el historial" in r, "la confirmación del estado real"
    assert not any(h[0] == "cambiar" for h in repo.hecho)
    hablar(repo, "si")
    assert ("cambiar", "Rodríguez Silva", "María", True) in repo.hecho
    # Y si pasó a pendiente, no se puede.
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    repo._seg = dict(repo._seg, rastreo_pedido_at=datetime.now(politicas.TZ))
    assert hablar(repo, "si").startswith("Tenés una búsqueda en curso")
    assert not any(h[0] == "cambiar" for h in repo.hecho)


def test_el_menu_no_queda_colgado_de_otra_respuesta(activo):
    """Con un texto cualquiera y no un comando: un comando ya descarta la
    pregunta por la regla común, y el menú no es una pregunta que se contesta."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "vigilar", explicito=True)
    assert hablar(repo, "hola") == textos.BOT_NO_ENTENDI
    assert repo.estado(None, 1)["eligiendo"] is None


@pytest.mark.parametrize("paso, modo, busqueda, etiquetas", [
    (sesion.EDICTOS_CONFIRMAR, "activar", False, [textos.BOTON_EDICTOS_ACTIVAR, textos.BOTON_EDICTOS_NO]),
    (sesion.EDICTOS_CONFIRMAR, "cambiar", False, [textos.BOTON_EDICTOS_CAMBIAR_SI, textos.BOTON_EDICTOS_NO]),
    # LA LISTA DE NOMBRES (etapa 5): un botón por alias y, con lugar, «Vigilar
    # otro nombre». El menú viejo de un solo nombre cae en la misma lista.
    (sesion.NOMBRES_MENU, None, False, ["mamá", textos.BOTON_EDICTOS_VIGILAR_OTRO]),
    (sesion.EDICTOS_MENU, None, False, ["mamá", textos.BOTON_EDICTOS_VIGILAR_OTRO]),
    # LA FICHA: sin la búsqueda resuelta se puede corregir; resuelta, no. **El
    # nombre corto se cambia siempre** (B269 (h)): es otra cosa que corregir el
    # nombre, y no toca ningún límite de R8.
    (sesion.NOMBRE_FICHA, None, False, [textos.BOTON_EDICTOS_CORREGIR,
                                        textos.BOTON_EDICTOS_ALIAS,
                                        textos.BOTON_EDICTOS_DEJAR]),
    # B224: borrar el nombre, igual con seguimiento o con búsqueda.
    (sesion.EDICTOS_APAGAR, None, False, [textos.BOTON_BORRAR_NOMBRE_SI, textos.BOTON_BORRAR_NOMBRE_NO]),
    (sesion.EDICTOS_APAGAR, None, True, [textos.BOTON_BORRAR_NOMBRE_SI, textos.BOTON_BORRAR_NOMBRE_NO]),
    (sesion.EDICTOS_CONFIRMAR, "buscar", False, [textos.BOTON_BUSCAR_EDICTOS_SI,
                                                 textos.BOTON_EDICTOS_NO,
                                                 textos.BOTON_EDICTOS_CORREGIR]),
    # B223: Activar y Usar otro nombre; y desde la etapa 5 también «Borrar el
    # nombre», porque una búsqueda suelta ocupa uno de los dos lugares.
    (sesion.EDICTOS_SOBRE_BUSQUEDA, None, True, [textos.BOTON_EDICTOS_SEGUIR_ACTIVAR,
                                                 textos.BOTON_EDICTOS_USAR_OTRO,
                                                 textos.BOTON_EDICTOS_BORRAR_NOMBRE]),
    (sesion.EDICTOS_APELLIDOS, "activar", False, [textos.BOTON_PASO_CANCELAR]),
    # B624 M13: los pasos que se escriben llevan UN botón, «Cancelar», y nunca la
    # lista de expedientes con el estado como comando.
    (sesion.EDICTOS_APELLIDOS, "buscar", False, [textos.BOTON_PASO_CANCELAR]),
    (sesion.EDICTOS_NOMBRES, "activar", False, [textos.BOTON_PASO_CANCELAR]),
    (sesion.EDICTOS_ALIAS, "activar", False, [textos.BOTON_PASO_CANCELAR]),
])
def test_los_botones_de_cada_paso(monkeypatch, paso, modo, busqueda, etiquetas):
    import json
    import telegram.adaptador as ad

    class Repo:
        def estado(self, conn, usuario_id):
            return {"eligiendo": paso,
                    "eligiendo_id": 11 if paso in (sesion.NOMBRE_FICHA,
                                                   sesion.EDICTOS_SOBRE_BUSQUEDA) else None,
                    "confirmacion": None,
                    "confirmacion_id": None, "confirmacion_at": None,
                    "iue_pendiente": None, "actualizado_at": datetime.now(politicas.TZ),
                    "eligiendo_arg": json.dumps({"modo": modo}) if modo else None}

        def seguimiento_edictos(self, conn, usuario_id):
            return {**SEGUIMIENTO, "solo_busqueda": busqueda}

        def nombres_vigilados(self, conn, usuario_id):
            return [{"id": 11, "alias": "mamá", "solo_busqueda": busqueda,
                     "rastreo_pedido_at": None, "rastreo_hecho_at": None}]

        def nombre_vigilado(self, conn, usuario_id, seg_id):
            return {"id": 11, "alias": "mamá", **SEGUIMIENTO, "solo_busqueda": busqueda}

        def suscripciones(self, conn, usuario_id):
            return [{"id": 9, "alias": "expediente 1"}]

    monkeypatch.setattr(ad, "bot_repo", Repo())
    botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    if etiquetas is None:
        assert botones is None, "la lista de expedientes no contesta los apellidos"
        return
    if paso in (sesion.EDICTOS_APELLIDOS, sesion.EDICTOS_NOMBRES, sesion.EDICTOS_ALIAS):
        assert botones[0][0]["callback_data"].startswith("NO@")
    assert [b["text"] for fila in botones for b in fila] == etiquetas
    if paso == sesion.EDICTOS_SOBRE_BUSQUEDA:
        # B223: «Vigilar» y «Usar otro nombre» van en una fila, y borrar aparte
        # porque es destructivo; «Usar otro nombre» manda el comando CON SU FILA,
        # no un Sí (un botón es un mensaje congelado, 14.6).
        assert len(botones) == 2
        assert botones[0][1]["callback_data"] == "VIGILAR CAMBIAR 11"
        assert botones[1][0]["callback_data"] == "VIGILAR APAGAR 11"


# --- /buscar_edictos: la búsqueda sola (B179, 20/09/2026) ---------------------

BUSQUEDA_PEDIDA = {"apellidos": "Inventado Ejemplo", "nombres": "Nombre",
                   "rastreo_pedido_at": datetime.now(politicas.TZ),
                   "rastreo_hecho_at": None, "nombre_desde": None,
                   "solo_busqueda": True}


def test_buscar_con_el_seguimiento_apagado_es_un_comando_que_no_existe():
    assert hablar(RepoEdictos(), "buscar_edictos",
                  explicito=True) == textos.BOT_NO_ENTENDI


def test_buscar_de_punta_a_punta_no_deja_seguimiento(activo):
    """LO QUE DISTINGUE A ESTE COMANDO: pide el rastreo y no prende nada.

    El "Sí" tiene que llamar a `activar_edictos` con `solo_busqueda=True`; sin
    eso la persona queda suscripta a los avisos nuevos sin haberlos pedido, que
    es justo lo que este comando existe para que no pase.
    """
    repo = RepoEdictos()
    assert hablar(repo, "buscar_edictos",
                  explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    assert hablar(repo, "Rodríguez Silva") == textos.EDICTOS_PREGUNTA_NOMBRES
    r = hablar(repo, "María Fernanda")
    assert "María Fernanda Rodríguez Silva" in r
    # B907: la pregunta del documento de los 21, que es la de buscar y no la de vigilar.
    assert r.rstrip().endswith("¿Está bien escrito?") and r.startswith("Vamos a buscar"), "es una búsqueda, no una activación"
    # B215/B219 (21/09/2026): la confirmación YA NO dice que es una sola por
    # cuenta, por decisión del responsable (se sacó la frase sin reemplazo). Es
    # un hueco anotado en B219, no un olvido: lo dicen `EDICTOS_CUAL` y, tarde,
    # `BUSCAR_EDICTOS_YA_USADA`.
    #
    # Y EL 17/10/2026 SALIÓ TAMBIÉN EL PÁRRAFO DE «UN SOLO APELLIDO», decidido
    # por el responsable. Acá decía `assert "cédula de identidad" in r`, y la
    # aserción **se invierte en vez de borrarse**: así el párrafo no puede
    # volver en silencio, que es lo que un test borrado deja pasar (14.3,
    # «ajustar un test para que pase puede dejar sin cubrir el caso»).
    assert "cédula de identidad" not in r, "el párrafo que se sacó volvió"
    # Y LO QUE QUEDA EN ESTA PANTALLA ES SOLO EL HECHO: qué nombre, dónde y en
    # qué ventana. **La confirmación de buscar ya no advierte nada**, y eso es la
    # decisión: la salvedad del homónimo vive en la confirmación de VIGILAR
    # (`EDICTOS_CONFIRMAR`, con `homonimos`) y en el aviso que va CON los
    # resultados, que son las dos que R8 no deja sacar y que no se tocaron.
    # Desde B907 (documento de los 21, n.º 14) es un solo párrafo: «Vamos a buscar … ¿Está bien escrito?».
    assert r.count("\n\n") == 0, "quedó un párrafo de más en la confirmación"
    assert hablar(repo, "si") == textos.BUSCAR_EDICTOS_PEDIDA
    assert ("activar", "Rodríguez Silva", "María Fernanda", True, True) in repo.hecho


def test_buscar_con_el_archivo_a_medias_lo_dice_en_el_momento(activo):
    repo = RepoEdictos(cubierta=False)
    hablar(repo, "buscar_edictos", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María Fernanda")
    assert hablar(repo, "si") == textos.BUSCAR_EDICTOS_PEDIDA_SIN_ARCHIVO


def test_el_texto_de_la_espera_es_el_del_responsable_en_los_dos_caminos(activo):
    """B930 (bandeja 26/11/2026 14:00) reemplaza el de B270 («Todavía no tenemos esas publicaciones. Te avisamos
    cuando las tengamos.»): la usuaria externa no supo si aparecía ni si había gastado la búsqueda. Escrito acá a mano,
    no leído de la constante (14.3). Sigue valiendo lo de B270: que sirva cuando falta la del día y cuando faltan días
    anteriores, así que no dice «de hoy». El otro camino lo adapta nombrando el período."""
    repo = RepoEdictos(cubierta=False)
    hablar(repo, "buscar_edictos", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María Fernanda")
    r = " ".join(hablar(repo, "si").split())
    assert r == ("Anotamos tu búsqueda, pero todavía no la pudimos hacer: nos faltan las publicaciones de algunos "
                 "días. Ya cuenta como una de tus búsquedas, pero no se pierde: la hacemos sola. Apenas tengamos las "
                 "publicaciones, te escribimos por acá con el resultado, aparezca tu nombre o no.")
    assert "de hoy" not in r, "el responsable lo sacó: no vale cuando faltan días anteriores"


def test_buscar_que_no_se_confirma_no_guarda_nada(activo):
    repo = RepoEdictos()
    hablar(repo, "buscar_edictos", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María Fernanda")
    assert hablar(repo, "no") == textos.BUSCAR_EDICTOS_NO_PEDIDA
    assert not [h for h in repo.hecho if h[0] == "activar"], "no se activó nada"


def test_sin_cupo_no_hay_otra_busqueda_y_se_dice_cuando_vuelve(activo):
    """B284: el texto dice cuántas le quedan y cuándo se libera la próxima, que
    es lo único que puede hacer con esta pantalla. NUNCA «ya la usaste»."""
    repo = RepoEdictos(busquedas=SIN_CUPO)
    r = hablar(repo, "buscar_edictos", explicito=True)
    libre = (min(SIN_CUPO) + timedelta(days=politicas.TRAMOS_BUSQUEDAS_EDICTOS[0][2]))
    assert r == textos.BUSCAR_EDICTOS_SIN_CUPO.format(
        fecha=fechas.corta(libre.astimezone(politicas.TZ)))
    assert "una sola" not in r


def test_sin_cupo_y_con_el_seguimiento_activo_se_dice_que_eso_no_cambia(activo):
    """LA LÍNEA DEL SEGUIMIENTO VA SOLO SI ESTÁ PRENDIDO: sin él no hay ningún
    nombre que estemos mirando, y decirlo sería falso."""
    seg = dict(SEGUIMIENTO, rastreo_pedido_at=_hace(1), rastreo_hecho_at=_hace(1))
    con = hablar(RepoEdictos(seguimiento=seg, busquedas=SIN_CUPO), "buscar_edictos",
                 explicito=True)
    assert textos.BUSCAR_EDICTOS_SIN_CUPO_SIGUE not in con, "acá manda BUSCAR_EDICTOS_YA_SIGUE"
    solo = dict(seg, solo_busqueda=True)
    r = hablar(RepoEdictos(seguimiento=solo, busquedas=SIN_CUPO), "buscar_edictos",
               explicito=True)
    assert textos.BUSCAR_EDICTOS_SIN_CUPO_SIGUE not in r, "sin seguimiento no hay nada que seguir"


def test_pedida_y_sin_resolver_no_es_lo_mismo_que_gastada(activo):
    """DOS ESTADOS, DOS TEXTOS (14.5). Con la búsqueda pendiente todavía va a
    llegar algo; sin cupo ya llegó y no queda nada que esperar."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    r = hablar(repo, "buscar_edictos", explicito=True)
    assert "Nombre Inventado Ejemplo" in r
    assert "se libera" not in r
    hecha = dict(BUSQUEDA_PEDIDA, rastreo_hecho_at=datetime.now(politicas.TZ))
    assert "se libera" in hablar(RepoEdictos(seguimiento=hecha, busquedas=SIN_CUPO),
                                 "buscar_edictos", explicito=True)


def test_buscar_con_el_seguimiento_activo_no_ofrece_prenderlo(activo):
    """B223: ya está prendido, así que ofrecerlo sería preguntar lo que el
    estado contesta."""
    activo_hecho = dict(SEGUIMIENTO, rastreo_pedido_at=datetime.now(politicas.TZ),
                        rastreo_hecho_at=datetime.now(politicas.TZ))
    r = hablar(RepoEdictos(seguimiento=activo_hecho, busquedas=SIN_CUPO),
               "buscar_edictos", explicito=True)
    assert "Nombre Inventado Ejemplo" in r and "/vigilar" not in r


def test_seguir_sobre_una_busqueda_ofrece_como_pregunta_y_no_afirma_que_ya_vigila(activo):
    """B624 A1: el ofrecimiento es una PREGUNTA con el botón «Vigilar este
    nombre». Antes decía «A partir de hoy te avisaremos…», que se lee como una
    vigilancia ya activa y no lo está hasta tocar el botón. No dice «tenés una
    búsqueda pedida» ni nombra el detalle interno de no gastar otra búsqueda."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    r = hablar(repo, "vigilar", explicito=True)
    assert r == marcado.sin_marcas(marcado.armar(textos.EDICTOS_SEGUIR_OFRECER,
                                                 nombre="Nombre Inventado Ejemplo"))
    assert r.startswith("¿Querés que te avisemos cuando este nombre aparezca")
    assert "A partir de hoy" not in r and "te avisaremos" not in r
    assert textos.BOTON_EDICTOS_SEGUIR_ACTIVAR == "Vigilar este nombre"
    for frase in ("Tenés una búsqueda", "no gastás", "Si querés"):
        assert frase not in r, frase
    assert hablar(repo, "si").startswith(textos.EDICTOS_SOBRE_BUSQUEDA_ACTIVADO)
    assert ("seguir_ademas_de_buscar",) in repo.hecho
    assert ("activar", "Inventado Ejemplo", "Nombre", True, True) not in repo.hecho


@pytest.mark.parametrize("hecha, aparte", [(False, True), (True, False)])
def test_al_activar_el_resultado_llega_aparte_solo_si_la_busqueda_sigue_pendiente(
        activo, hecha, aparte):
    """B223: dos estados, dos textos. Con la búsqueda terminada, «te llega
    aparte» sería hablar de algo que ya pasó."""
    seg = BUSQUEDA_HECHA if hecha else BUSQUEDA_PEDIDA
    repo = RepoEdictos(seguimiento=seg, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar", explicito=True)
    assert (textos.EDICTOS_SOBRE_BUSQUEDA_APARTE in hablar(repo, "si")) is aparte


def test_usar_otro_nombre_cambia_y_prende_el_seguimiento(activo):
    """B223: «Usar otro nombre» lleva al cambio de nombre con sus límites, y al
    confirmar prende lo que la persona vino a pedir."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_HECHA, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar", explicito=True)
    assert hablar(repo, "vigilar cambiar", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    hablar(repo, "Otro Apellido")
    r = hablar(repo, "Otra")
    assert "Como ya revisamos el historial" in r, "el costo se dice en esa pantalla"
    assert hablar(repo, "si") == textos.EDICTOS_SOBRE_BUSQUEDA_ACTIVADO
    assert ("cambiar", "Otro Apellido", "Otra", True) in repo.hecho
    assert ("seguir_ademas_de_buscar",) in repo.hecho


def test_cancelar_otro_nombre_desde_una_busqueda_no_habla_de_seguimiento(activo):
    repo = RepoEdictos(seguimiento=BUSQUEDA_HECHA, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar cambiar", explicito=True)
    hablar(repo, "Otro Apellido")
    hablar(repo, "Otra")
    assert hablar(repo, "no") == textos.EDICTOS_CAMBIO_CANCELADO_SIN_SEGUIMIENTO


def test_convertida_la_busqueda_edictos_vuelve_a_ser_el_menu(activo):
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    hablar(repo, "edictos", explicito=True)
    hablar(repo, "si")
    hablar(repo, "edictos", explicito=True)
    assert repo.estado(None, 1)["eligiendo"] == sesion.NOMBRES_MENU
    assert "Nombre Inventado Ejemplo" in hablar(repo, "VER_NOMBRE 11", explicito=True)


def test_cancelar_una_busqueda_manda_al_comando_de_buscar(activo):
    """Y NO A /edictos, que es el que NO estaba usando."""
    repo = RepoEdictos()
    hablar(repo, "buscar_edictos", explicito=True)
    for _ in range(politicas.INTENTOS_PREGUNTA):
        r = hablar(repo, "???")
    assert "/buscar_edictos" in r
    assert "/edictos" not in r


# --- /edictos pregunta cuál de los dos (B179, 20/09/2026) --------------------

def test_edictos_a_secas_pregunta_cual_de_los_dos(activo):
    """EL PAR ES SIMÉTRICO Y `/edictos` DESAMBIGUA. Quien lo escribe puede
    querer cualquiera de las dos cosas, y elegir por ella es justo lo que el
    bot no hace (sección 8)."""
    repo = RepoEdictos()
    r = hablar(repo, "edictos", explicito=True)
    assert r == textos.EDICTOS_CUAL
    assert r != textos.EDICTOS_PREGUNTA_APELLIDOS, "ya no activa nada solo"
    assert repo.estado(None, 1)["eligiendo"] == sesion.EDICTOS_CUAL


def test_los_dos_botones_de_esa_pregunta_mandan_el_comando(monkeypatch):
    """Elegir de la lista ES la elección: el botón entra por el mismo camino
    que el comando escrito, y no por un Sí que no dice a qué contesta."""
    import json
    import telegram.adaptador as ad

    class Repo:
        def estado(self, conn, usuario_id):
            return {"eligiendo": sesion.EDICTOS_CUAL, "eligiendo_id": None,
                    "confirmacion": None, "confirmacion_id": None,
                    "confirmacion_at": None, "iue_pendiente": None,
                    "actualizado_at": datetime.now(politicas.TZ),
                    "eligiendo_arg": None}

        def suscripciones(self, conn, usuario_id):
            return []

    monkeypatch.setattr(ad, "bot_repo", Repo())
    botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    datos = [b["callback_data"] for fila in botones for b in fila]
    # Llevan la marca de la pregunta, para que un toque viejo no la reabra.
    marcas = {d.partition("@")[2] for d in datos}
    assert len(marcas) == 1 and marcas.pop().isdigit()
    assert [d.partition("@")[0] for d in datos] == ["BUSCAR_EDICTOS", "VIGILAR"]
    for d in datos:
        comando = d.partition("@")[0]
        assert comandos.parsear(comando).nombre == comando, "el botón tiene que parsear"


def test_no_pregunta_cuando_no_hay_nada_que_elegir(activo):
    """CON EL SEGUIMIENTO ACTIVO, o sin cupo para buscar, no quedan dos caminos:
    preguntar sería un paso vacío sobre algo que el estado contesta."""
    activa = RepoEdictos(seguimiento=SEGUIMIENTO)
    assert "mamá" in hablar(activa, "edictos", explicito=True)
    assert activa.estado(None, 1)["eligiendo"] == sesion.NOMBRES_MENU

    gastado = RepoEdictos(busquedas=SIN_CUPO)
    assert hablar(gastado, "edictos",
                  explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS


def test_los_botones_del_menu_siguen_valiendo_con_la_forma_vieja(activo):
    """UN BOTÓN ES UN MENSAJE CONGELADO EN EL TIEMPO (14.6): el que quedó en la
    pantalla de alguien antes de partir el comando manda `EDICTOS APAGAR`, y
    tiene que seguir haciendo lo que decía."""
    esperado = hablar(RepoEdictos(seguimiento=SEGUIMIENTO), "borrar_nombre", explicito=True)
    assert esperado.startswith("Borraremos este nombre")
    assert hablar(RepoEdictos(seguimiento=SEGUIMIENTO), "edictos apagar",
                  explicito=True) == esperado
    assert hablar(RepoEdictos(seguimiento=SEGUIMIENTO), "vigilar apagar",
                  explicito=True) == esperado
    # Y CON UNA BÚSQUEDA PEDIDA TAMBIÉN (B202): el botón viejo de borrar tiene
    # que seguir llegando a la confirmación, no al ofrecimiento de seguir.
    r = hablar(RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA),
               "vigilar apagar", explicito=True)
    assert r.startswith("Borraremos este nombre")


def test_el_nombre_viejo_del_comando_ya_no_se_reconoce_y_no_activa_nada(activo):
    """B314 (11/10/2026, decisión del responsable): `/avisarme_edictos` pasó a
    `/vigilar` y **no se conserva como alias**, porque el único usuario es él. El
    viejo no empieza la pregunta de los apellidos ni toca el seguimiento: es un
    texto que el bot no entiende. Un botón viejo con ese nombre deja de servir, y
    es lo decidido."""
    for viejo in ("avisarme_edictos", "avisarme edictos", "avisarme_edictos cambiar",
                  "avisarme_edictos apagar"):
        repo = RepoEdictos(seguimiento=SEGUIMIENTO)
        r = hablar(repo, viejo, explicito=True)
        assert r != textos.EDICTOS_PREGUNTA_APELLIDOS, viejo
        assert not r.startswith("Borraremos este nombre"), viejo
        assert repo.hecho == [], viejo
        assert comandos.parsear(viejo).nombre != comandos.VIGILAR, viejo


def test_el_boton_de_cambiar_el_nombre_manda_el_comando_nuevo():
    """El `callback_data` es el mismo identificador que el comando escrito: el
    botón del menú de lo ya activo tiene que llegar al mismo lugar."""
    cmd = comandos.parsear("VIGILAR CAMBIAR")
    assert (cmd.nombre, cmd.argumento) == (comandos.VIGILAR, "CAMBIAR")
    cmd = comandos.parsear("vigilar")
    assert (cmd.nombre, cmd.argumento) == (comandos.VIGILAR, "")


# --- B202: borrar el nombre sin haber activado nada (20/09/2026) --------------

BUSQUEDA_HECHA = {**BUSQUEDA_PEDIDA,
                  "rastreo_hecho_at": datetime.now(politicas.TZ)}


def test_quien_pidio_una_busqueda_puede_borrar_su_nombre(activo):
    """B202, ahora por /borrar_nombre (B224): quien pidió una búsqueda no tenía
    qué apagar, y lo único que le quedaba era BORRAR TODO."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    r = hablar(repo, "borrar_nombre", explicito=True)
    assert r.startswith("Borraremos este nombre: Nombre Inventado Ejemplo.")
    assert hablar(repo, "si") == textos.BUSCAR_EDICTOS_BORRADO
    assert ("apagar",) in repo.hecho
    assert repo.seguimiento_edictos(None, 1) is None, "el nombre se fue"


def test_borrar_nombre_dice_lo_que_se_pierde_solo_cuando_se_pierde(activo):
    """B224 sobre R8 y B202: el texto del responsable siempre; los enlaces solo
    si mandamos resultados, y la búsqueda solo si sigue pendiente."""
    def confirmar(seg):
        return hablar(RepoEdictos(seguimiento=seg, busquedas=UNA_BUSQUEDA), "borrar_nombre", explicito=True)

    base = " ".join(marcado.sin_marcas(marcado.armar(
        textos.BORRAR_NOMBRE_CONFIRMAR, nombre="Nombre Inventado Ejemplo")).split())
    enlaces = " ".join(textos.BORRAR_NOMBRE_ENLACES.split())
    pendiente_linea = " ".join(textos.BUSCAR_EDICTOS_BORRAR_PENDIENTE.split())
    for seg, con_enlaces, con_pendiente in ((SEGUIMIENTO, True, False),
                                            (BUSQUEDA_PEDIDA, False, True),
                                            (BUSQUEDA_HECHA, True, False)):
        r = " ".join(confirmar(seg).split())
        assert r.startswith(base)
        assert (enlaces in r) is con_enlaces
        assert (pendiente_linea in r) is con_pendiente
        assert "Tus expedientes no se tocan" in r
        # B224: «no te devuelve la búsqueda» cuando ya se hizo, y solo ahí (la
        # pendiente ya lo dice en su propia línea).
        assert (textos.BORRAR_NOMBRE_NO_DEVUELVE in r) is (seg is BUSQUEDA_HECHA)


def test_borrar_nombre_con_busqueda_pendiente_no_dice_que_es_una_sola_por_cuenta(activo):
    """B624 A4: desde B284 hay un cupo de búsquedas, así que «es una sola por
    cuenta» era falso (14.5). Lo que sí es cierto: borrar no la devuelve."""
    r = " ".join(hablar(RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA),
                        "borrar_nombre", explicito=True).split())
    assert "todavía no terminó, y no la haremos. Borrar el nombre no te la devuelve." in r
    assert "una sola" not in r and "por cuenta" not in r


def test_borrar_nombre_sin_nombre_y_sin_tocar_los_expedientes(activo):
    assert hablar(RepoEdictos(), "borrar_nombre", explicito=True) == textos.BORRAR_NOMBRE_SIN
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "borrar nombre", explicito=True)
    hablar(repo, "si")
    assert [h for h in repo.hecho if h[0] != "estado"] == [("apagar",)], \
        "solo el nombre: nada de expedientes"


def test_el_menu_de_la_busqueda_no_ofrece_borrar(activo):
    """B223: los botones eran activar, no activar y borrar; borrar va aparte."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    r = hablar(repo, "vigilar", explicito=True)
    assert "¿Lo vigilamos?" not in r and "borrar" not in r.lower()


def test_borrar_no_dice_que_se_desactivo_lo_que_nunca_se_activo(activo):
    """«Quedó desactivado» sería falso para quien pidió una búsqueda: no activó
    nada. Es la 14.5 en una línea."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar apagar", explicito=True)
    assert hablar(repo, "si") != textos.EDICTOS_APAGADO

    activa = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(activa, "vigilar apagar", explicito=True)
    assert hablar(activa, "si") == textos.EDICTOS_APAGADO


def test_el_no_del_borrado_tampoco_habla_de_activo(activo):
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    hablar(repo, "borrar_nombre", explicito=True)
    r = hablar(repo, "no")
    assert r == textos.BUSCAR_EDICTOS_BORRAR_CANCELADO
    assert "activo" not in r
    assert ("apagar",) not in repo.hecho



# OTRA BÚSQUEDA CON OTRO NOMBRE (B284, y antes los intentos de B236). Lo que
# cambió es qué la acota: el cupo de la tabla B y no un contador con ventana de
# 24 horas. Nombres inventados (R5).
def _hecha(solo_busqueda=True, busquedas=UNA_BUSQUEDA):
    ahora = datetime.now(politicas.TZ)
    seg = {**SEGUIMIENTO, "rastreo_pedido_at": ahora - timedelta(hours=1),
           "rastreo_hecho_at": ahora - timedelta(hours=1),
           "solo_busqueda": solo_busqueda}
    return RepoEdictos(seguimiento=seg, busquedas=busquedas)


def test_con_cupo_el_comando_pide_otra_busqueda_y_el_si_la_lanza(activo, monkeypatch):
    """Con una búsqueda terminada y cupo, escribir el comando es pedir otra."""
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    repo = _hecha()
    assert hablar(repo, "buscar_edictos", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    hablar(repo, "Otro Inventado")
    r = hablar(repo, "Ana")
    assert textos.EDICTOS_OTRA_ENLACE_ANTERIOR in r, "lo que se pierde, antes del sí"
    assert textos.EDICTOS_OTRA_PASA_SEGUIMIENTO not in r, "sin seguimiento no pasa nada"
    assert hablar(repo, "si") == textos.EDICTOS_OTRA_PEDIDA
    assert ("otra_busqueda", "Otro Inventado", "Ana") in repo.hecho
    assert not [h for h in repo.hecho if h[0] == "cambiar"], "no es un cambio de nombre"
    assert not [h for h in repo.hecho if h[0] == "activar"], "la fila ya existe"


def test_con_el_seguimiento_prendido_el_nombre_nuevo_pasa_a_seguirse(activo, monkeypatch):
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    repo = _hecha(solo_busqueda=False)
    hablar(repo, "buscar_edictos", explicito=True)
    hablar(repo, "Otro Inventado")
    assert textos.EDICTOS_OTRA_PASA_SEGUIMIENTO.split("\n")[0] in hablar(repo, "Ana")


def test_sin_cupo_no_se_ofrece_otra_busqueda(activo, monkeypatch):
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    repo = _hecha(busquedas=SIN_CUPO)
    r = hablar(repo, "buscar_edictos", explicito=True)
    assert r != textos.EDICTOS_PREGUNTA_APELLIDOS
    assert "se libera" in r


def test_el_tope_del_dia_frena_aunque_el_tramo_tenga_cupo(activo, monkeypatch):
    """EL TRAMO FIJA EL PROMEDIO Y EL DÍA FIJA LA RÁFAGA, y la fecha que se dice
    es la del límite que frena: mañana, no la del tramo (14.5).

    LAS BÚSQUEDAS SE REPARTEN DENTRO DEL DÍA DE HOY Y NO «HACE 10 MINUTOS»
    (01/10/2026). Restaba 10 minutos por búsqueda, así que **entre las 00:00 y
    la hora del tope las primeras caían en el día anterior** y el tope de hoy no
    las contaba: el test fallaba en la primera hora del día y pasaba el resto.
    Lo agarró un `cerrar.py` a las 00:08. El código hacía lo correcto —una
    búsqueda de ayer no cuenta para el tope de hoy— y era el caso del test el
    que a esa hora no era el que se quería probar.
    """
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    ahora = datetime.now(politicas.TZ)
    inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    paso = (ahora - inicio) / (politicas.MAX_BUSQUEDAS_EDICTOS_DIA + 1)
    hoy = tuple(ahora - paso * (n + 1)
                for n in range(politicas.MAX_BUSQUEDAS_EDICTOS_DIA))
    assert all(b.date() == ahora.date() for b in hoy), (
        "el caso se armó con búsquedas de otro día: entonces no prueba el tope "
        "del día")
    repo = _hecha(busquedas=hoy)
    r = hablar(repo, "buscar_edictos", explicito=True)
    assert r == textos.BUSCAR_EDICTOS_SIN_CUPO.format(
        fecha=fechas.corta((ahora + timedelta(days=1)).astimezone(politicas.TZ)))


def test_con_la_busqueda_pendiente_no_se_ofrece_otra(activo, monkeypatch):
    """De a una por vez (B227): el nombre nuevo descartaría en silencio el
    resultado del anterior."""
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    repo = _hecha()
    repo._seg = {**repo._seg, "rastreo_hecho_at": None}
    assert hablar(repo, "buscar_edictos", explicito=True) != textos.EDICTOS_PREGUNTA_APELLIDOS


def test_un_boton_de_los_intentos_ya_mandado_no_hace_nada(activo, monkeypatch):
    """UN BOTÓN ES UN MENSAJE CONGELADO EN EL TIEMPO (14.6): los intentos se
    fueron con B284, y el botón que quedó en una pantalla dice qué pasó."""
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    repo = _hecha()
    for boton in ("BUSCAR_EDICTOS OTRO 1", "BUSCAR_EDICTOS ENCONTRADO 1"):
        assert hablar(repo, boton, explicito=True) == textos.BUSCAR_EDICTOS_BOTON_VIEJO
    assert not [h for h in repo.hecho if h[0] != "estado"], \
        "un botón viejo no escribe nada de edictos; solo limpia la pregunta abierta"


def test_al_si_se_vuelve_a_mirar_el_cupo(activo, monkeypatch):
    """B227, la red: si el cupo se gastó entre la confirmación y el «sí», no se
    aplica."""
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    repo = _hecha()
    hablar(repo, "buscar_edictos", explicito=True)
    hablar(repo, "Otro Inventado")
    hablar(repo, "Ana")
    repo._busquedas = list(SIN_CUPO)   # otra búsqueda, mientras tanto
    assert hablar(repo, "si") != textos.EDICTOS_OTRA_PEDIDA
    assert not [h for h in repo.hecho if h[0] == "otra_busqueda"]


def test_el_parser_reconoce_el_argumento_de_los_botones_viejos():
    """Sin esto, el botón viejo no llegaría al comando y contestaría «no
    entendí», que no dice qué pasó."""
    c = comandos.parsear("BUSCAR_EDICTOS OTRO 2")
    assert (c.nombre, c.argumento) == (comandos.BUSCAR_EDICTOS, "OTRO 2")
    assert comandos.parsear("BUSCAR_EDICTOS OTRO dos").nombre != comandos.BUSCAR_EDICTOS


# DE TODAS LAS PREGUNTAS SE SALE (22/09/2026, pedido del responsable: «no me deja
# salir del comando... tipeando otros caracteres... probar que uno se pueda
# escapar de todos los comandos»). La lista sale de `sesion._PARA_VOLVER`, que es
# la tabla de las preguntas abiertas, más el menú de edictos: un estado nuevo
# entra solo. En los pasos que piden un nombre, cualquier palabra ES la respuesta,
# y de ahí se sale con un comando con barra.
# LOS PASOS DONDE UN TEXTO CUALQUIERA **ES** LA RESPUESTA, así que no se sale
# de ellos escribiendo otra cosa: lo escrito se toma y la pregunta se cierra.
# `NOMBRE_ALIAS` entró con B269 (h) y es de esta familia: «Jj» es un alias
# válido, así que se aplica y vuelve a la ficha.
PIDEN_NOMBRE = {sesion.EDICTOS_APELLIDOS, sesion.EDICTOS_NOMBRES,
                sesion.EDICTOS_ALIAS, sesion.NOMBRE_ALIAS}
ESTADOS_ABIERTOS = sorted(set(sesion._PARA_VOLVER) | {
    sesion.EDICTOS_MENU, sesion.NOMBRES_MENU, sesion.NOMBRE_FICHA})


def _con_la_pregunta(estado_abierto):
    ahora = datetime.now(politicas.TZ)
    seg = {**SEGUIMIENTO, "rastreo_pedido_at": ahora, "rastreo_hecho_at": ahora,
           "solo_busqueda": estado_abierto == sesion.EDICTOS_SOBRE_BUSQUEDA}
    from tests.test_bot import sus
    repo = RepoEdictos(seguimiento=seg, busquedas=UNA_BUSQUEDA, activas=[sus(1, "a"), sus(2, "b")])
    if estado_abierto in ("baja", "borrar"):
        estado = {"confirmacion": estado_abierto, "confirmacion_id": 1}
    elif estado_abierto == "alta":
        estado = {"iue_pendiente": "999-99999/2099"}
    elif estado_abierto == sesion.RECONOCE:
        estado = {"iue_pendiente": "999-99999/2099", "eligiendo": estado_abierto}
    elif estado_abierto == sesion.EDICTOS_CONFIRMAR:
        estado = {"eligiendo": estado_abierto, "eligiendo_arg":
                  '{"modo": "activar", "apellidos": "Inventado", "nombres": "Ana"}'}
    elif estado_abierto in (sesion.NOMBRE_FICHA, sesion.EDICTOS_APAGAR):
        # La ficha y la confirmación de borrar guardan SU fila.
        estado = {"eligiendo": estado_abierto, "eligiendo_id": 11}
    else:
        estado = {"eligiendo": estado_abierto}
    repo.guardar_estado(None, 1, **estado)
    return repo


def _nada_abierto(repo):
    e = repo.estado(None, 1)
    # El menú de la ayuda (B909, n.º 17) no es una pregunta: «/ayuda» suelta la pregunta y deja ese menú.
    eligiendo = e.get("eligiendo") if e.get("eligiendo") != sesion.AYUDA_MENU else None
    return not (eligiendo or e.get("confirmacion") or e.get("iue_pendiente"))


@pytest.mark.parametrize("estado_abierto", ESTADOS_ABIERTOS)
def test_de_toda_pregunta_se_sale_con_un_comando(activo, estado_abierto):
    repo = _con_la_pregunta(estado_abierto)
    hablar(repo, "ayuda", explicito=True)
    assert _nada_abierto(repo), f"con {estado_abierto}, /ayuda no suelta la pregunta"


@pytest.mark.parametrize("estado_abierto", [e for e in ESTADOS_ABIERTOS
                                            if e not in PIDEN_NOMBRE and e != sesion.PIDIENDO_IUE])
def test_de_toda_pregunta_se_sale_escribiendo_otra_cosa(activo, estado_abierto):
    repo = _con_la_pregunta(estado_abierto)
    r = hablar(repo, "Jj")
    assert _nada_abierto(repo), f"con {estado_abierto}, «Jj» deja la pregunta abierta: {r[:80]!r}"


def test_al_pedir_la_busqueda_arranca_en_el_momento(activo, monkeypatch):
    """B259 (24/09/2026): el timer corre cada minuto y la búsqueda ya tarda 18
    s, así que esperarlo era la mitad de lo que espera la persona. Se dispara al
    pedirla, en otro proceso —el bot atiende de a un mensaje—, y si no sale, el
    timer la hace igual: la respuesta no depende de eso."""
    import tanda_edictos
    disparos = []
    monkeypatch.setattr(tanda_edictos, "disparar_busqueda",
                        lambda: disparos.append(True))
    repo = RepoEdictos()
    _buscar_hasta_confirmar(repo)
    assert disparos == [True], "la búsqueda no arrancó al pedirla"

    # Y SI FALLA, la persona recibe su respuesta igual.
    def revienta():
        raise RuntimeError("no se pudo")

    monkeypatch.setattr(tanda_edictos, "disparar_busqueda", revienta)
    repo2 = RepoEdictos()
    assert _buscar_hasta_confirmar(repo2) == textos.BUSCAR_EDICTOS_PEDIDA


def _buscar_hasta_confirmar(repo):
    """El camino real: /buscar_edictos, apellidos, nombres y el «Sí»."""
    hablar(repo, "buscar_edictos", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María Fernanda")
    return hablar(repo, "si")


# --- B206: el que promete verifica ------------------------------------------
#
# EL CASO: en la Mac no había ningún proceso de edictos cargado, el rastreo
# quedó pendiente para siempre, y el bot había prometido «te escribimos acá».
# Es 14.1 en su forma más incómoda: no hay actividad degradada que medir, no hay
# actividad. La decisión del responsable (21/09/2026) fue la (a) con la (c): que
# el bot mire, al guardar un pedido, si hay pedidos viejos sin resolver.

TRABADO = (99, datetime(2026, 9, 24, 10, 0))


def test_al_pedir_la_busqueda_con_otras_trabadas_no_promete_cuando(activo):
    """Con el archivo completo y las búsquedas quietas, el texto dice el hecho y
    no promete cuándo."""
    repo = RepoEdictos(trabados=[TRABADO])
    assert _buscar_hasta_confirmar(repo) == textos.BUSCAR_EDICTOS_PEDIDA_DEMORADA


def test_al_activar_con_otras_trabadas_tampoco(activo):
    repo = RepoEdictos(trabados=[TRABADO])
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María Fernanda")
    hablar(repo, "mamá")
    assert hablar(repo, "si") == textos.EDICTOS_ACTIVADO_DEMORADO


def test_sin_nada_trabado_promete_como_siempre(activo):
    """La dirección que falta: el caso normal no cambió."""
    assert _buscar_hasta_confirmar(RepoEdictos()) == textos.BUSCAR_EDICTOS_PEDIDA


def test_el_pedido_propio_no_se_cuenta_a_si_mismo(activo):
    """Sin esto, el primer pedido después de horas se avisaría a sí mismo como
    demorado: su fila ya está guardada cuando el texto se elige."""
    repo = RepoEdictos(trabados=[(1, datetime(2026, 9, 24, 10, 0))])
    assert _buscar_hasta_confirmar(repo) == textos.BUSCAR_EDICTOS_PEDIDA


def test_las_busquedas_de_AYER_no_cuentan_para_el_tope_de_hoy(activo, monkeypatch):
    """EL COMPORTAMIENTO CORRECTO QUE NADIE TESTEABA, y apareció porque un test
    hermano fallaba a las 00:08 por depender del reloj (01/10/2026).

    El tope del día acota la RÁFAGA —cuántas en un día— y el del tramo el
    promedio. Una persona que agotó el tope ayer a las 23:50 y pide otra hoy a
    las 00:10 tiene que poder: es otro día, y lo que la acota entonces es el
    tramo. Si el tope contara una ventana de 24 horas sería otro límite y habría
    que decirlo así, porque «por día» y «en las últimas 24 horas» no son lo
    mismo (14.5).
    """
    monkeypatch.setattr(politicas, "LIMITES_EDICTOS", True)
    # EL RELOJ ESTÁ FIJO (08/10/2026): con la hora de verdad, a partir de las 23:30 las
    # búsquedas de «ayer a las 23:50» caen a más de 24 horas, y entonces una ventana
    # de 24 horas TAMPOCO las cuenta: la mutación que cambia el tope por día por una
    # ventana de 24 horas no se distinguía y salía «NO EJERCIDA» sobre un test sano
    # (pasó a las 22:10 y a las 23:58). Es el test que depende del reloj (14.3).
    ahora = datetime(2026, 10, 7, 10, 0, tzinfo=politicas.TZ)

    class _Reloj(datetime):
        @classmethod
        def now(cls, tz=None):
            return ahora if tz is None else ahora.astimezone(tz)

    monkeypatch.setattr(sesion, "datetime", _Reloj)
    ayer = ahora.replace(hour=23, minute=50) - timedelta(days=1)
    agotado_ayer = tuple(ayer - timedelta(minutes=n)
                         for n in range(politicas.MAX_BUSQUEDAS_EDICTOS_DIA))
    # Y EL CASO DECLARA QUE DISCRIMINA: todas caen dentro de las últimas 24 horas,
    # que es lo que una ventana de 24 horas contaría y el tope por día no.
    assert all(ahora - h < timedelta(hours=24) for h in agotado_ayer), (
        "el caso no quedó dentro de las 24 horas: no distingue día de ventana")
    repo = _hecha(busquedas=agotado_ayer)
    assert hablar(repo, "buscar_edictos", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS, (
        "el tope del DÍA frenó por búsquedas de ayer: eso sería una ventana de "
        "24 horas, que es otro límite")


# --- los edictos de UN expediente (B269, etapa 4) ---------------------------
# ES OTRA COSA QUE EL SEGUIMIENTO POR NOMBRE de todo este archivo: acá la IUE la
# declaró la propia persona al dar de alta, así que no hay homónimos, no hay
# nombre que borrar y no hay tope. El interruptor es por expediente.

def _repo_con(*activas):
    return RepoEdictos(activas=activas)


def _sobre(repo, texto, suscripcion_id):
    """Como llega un botón: el comando con su suscripción, que es lo que lo
    convierte en una elección y no en una inferencia."""
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, texto, lambda iue: {},
                         suscripcion_id=suscripcion_id)
    return marcado.sin_marcas(r)


def test_la_lista_LLEGA_A_TELEGRAM_CON_UNA_LINEA_POR_EXPEDIENTE(monkeypatch):
    """EL BUG QUE EL RESPONSABLE VIO EN PRODUCCIÓN (B311 (1), 05/10/2026): los
    tres expedientes salieron en un solo párrafo.

    **LO HACE `reflow`, EN EL BORDE DEL CANAL**, que junta una línea con la
    siguiente cuando la primera viene «llena» —60 caracteres—. El renglón medía
    42 **y B309 le sumó el estado de edictos: pasó a 62**.

    **POR ESO EL TEST VA SOBRE EL MENSAJE QUE LLEGA A TELEGRAM Y NO SOBRE LA
    CONSTANTE** (pedido del responsable): en `textos.py` los saltos están, y el
    que los deshace es el canal. Un test sobre la constante habría pasado en
    verde con la lista rota en la pantalla.

    Y ES LA TERCERA VEZ EL MISMO CASO —`/borrar_todo` (B185) y la ayuda
    (14/09)—, así que la salida es la de siempre: la marca dice que empieza un
    ítem mejor que el largo.
    """
    from telegram.api import reflow
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    # UN ALIAS LARGO, Y NO ES UN CAPRICHO DEL TEST (05/10/2026). El caso que lo
    # motivó cruzaba los 60 por el estado de edictos, y **B313 lo sacó del
    # renglón**: con alias cortos el renglón volvió a 42 y la regla dejaba de
    # ejercitarse. **Lo avisó la aserción del final de este test**, que existe
    # justo para eso. El alias lo escribe la persona y llega a
    # `politicas.MAX_ALIAS`, así que este es el caso real de hoy.
    largo = "pensión alimenticia de los nen"[:politicas.MAX_ALIAS]
    repo = _repo_con(sus(5, largo), sus(6, "divorcio"), sus(7, "laboral"))
    crudo = sesion.responder(dobles.ConexionFalsa(), repo, 1, "EXPEDIENTES",
                             lambda iue: {})
    plano = marcado.sin_marcas(reflow(str(crudo)))
    renglones = [l for l in plano.splitlines() if l.strip()]
    assert sum(1 for l in renglones if largo in l) == 1
    for alias in (largo, "divorcio", "laboral"):
        iguales = [l for l in renglones if alias in l]
        assert len(iguales) == 1 and iguales[0].count("último movimiento") == 1, iguales
    # Y EL LARGO ES EL QUE LO DISPARA: si el renglón no pasara el umbral, este
    # test pasaría sin que la regla exista. Que lo pase es lo que lo hace valer.
    mide = max(len(l) for l in renglones if largo in l)
    assert mide >= 60, f"el renglón mide {mide}: el caso dejó de ser el real"


def test_edictos_expediente_contesta_LO_MISMO_QUE_expedientes(monkeypatch):
    """B309 (3): el comando salió del menú y ya no pregunta sobre cuál. La
    lista es la respuesta, porque dice el estado de cada uno y trae los botones.

    SIGUE ATENDIÉNDOSE porque un botón es un mensaje congelado en el tiempo
    (14.6): el que quedó en una pantalla de ayer tiene que seguir andando.
    """
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = _repo_con(sus(5, "divorcio"))
    r = hablar(repo, "EDICTOS EXPEDIENTE")
    assert r == hablar(repo, "EXPEDIENTES"), "una sola pantalla para el mismo hecho"
    assert "divorcio" in r
    assert repo.estado(None, 1)["eligiendo"] == sesion.EXPEDIENTES_MENU


# TRES TESTS DEL INTERRUPTOR DE EDICTOS POR EXPEDIENTE SE BORRARON EL
# 05/10/2026 (B313 (1)), y NO porque fallaran: **la regla que medían dejó de
# existir**. Eran el recibo de desactivar, el estado en el renglón de la lista y
# el «ofrece solo el que falta» de la ficha. Seguir un expediente es todo, así
# que no hay interruptor, ni recibo, ni dos estados que distinguir.
#
# Es el tercer caso de 14.3, el que no tiene chequeo posible: el ancla seguiría
# encontrando algo y lo que la mutación cree romper ya no está. Por eso se
# escribe qué se fue y por qué, en vez de que desaparezca sin rastro.


def test_con_varios_expedientes_YA_NO_PREGUNTA_CUAL_Y_SIGUE_SIN_INFERIR(monkeypatch):
    """B309 (3) da vuelta la mitad de este caso y deja la otra intacta.

    **YA NO PREGUNTA**: con la lista delante, preguntar sobre cuál era un paso
    vacío sobre algo que la lista ya contesta, que es la misma regla de `BAJA` y
    `ALIAS` (sección 8) leída al revés —se pregunta exactamente cuando
    habríamos elegido por la persona, y acá no elegimos: mostramos—.

    **Y SIGUE SIN ADIVINAR**, que es lo que no se afloja: mostrar la lista no
    toca ningún expediente. Apagarle los edictos al equivocado no se nota, y por
    eso ninguna de las dos pantallas actúa sin que un botón diga sobre cuál.
    """
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = _repo_con(sus(5, "divorcio"), sus(6, "laboral"))
    r = marcado.sin_marcas(hablar(repo, "EDICTOS EXPEDIENTE"))
    assert r != textos.BOT_CUAL_EXPEDIENTE
    assert "divorcio" in r and "laboral" in r
    assert repo.estado(None, 1)["eligiendo"] == sesion.EXPEDIENTES_MENU
    assert not [h for h in repo.hecho if h[0] == "edictos_expediente"], (
        "mostrar no es actuar")


def test_el_estado_y_el_recibo_nunca_llevan_la_iue(monkeypatch):
    """R1: el mensaje aparece en la pantalla bloqueada de alguien que puede
    estar conviviendo con la contraparte. Desde B901 el
    número va en el cuerpo, como en `/expedientes`, y nunca en la primera línea."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = _repo_con(sus(5, "divorcio"))
    for texto in ("EDICTOS EXPEDIENTE", "EDICTOS_EXPEDIENTE_DESACTIVAR"):
        r = _sobre(repo, texto, 5)
        primera = r.split("\n", 1)[0]
        assert "999-99999" not in primera and "99999" not in primera


def test_con_el_interruptor_apagado_el_comando_no_existe():
    """Apagado, /edictos_expediente contesta lo mismo que cualquier texto que
    no es un comando: la ayuda no lo nombra y el alta no lo promete."""
    assert not politicas.EDICTOS_ACTIVO
    assert hablar(_repo_con(sus(5, "divorcio")), "EDICTOS EXPEDIENTE") == (
        textos.BOT_NO_ENTENDI)


def test_el_alta_dice_que_tambien_miramos_los_edictos(monkeypatch):
    """B269 etapa 4: el alta dice qué hacemos con el expediente.

    SE PRUEBA EL CAMINO, no la constante: lo que importa es que salga pegado a
    «ya lo estamos siguiendo» y no en otro mensaje que puede no llegar.

    YA NO NOMBRA `/expedientes` (B313 (1), 05/10/2026): decía cómo desactivar
    los edictos, y el interruptor no existe. Seguir un expediente es todo.
    """
    from tests.test_bot import ws
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = RepoEdictos(iue_pendiente="999-99999/2099")
    r = sesion.responder(dobles.ConexionFalsa(), repo, 1, "SI", ws())
    plano = marcado.sin_marcas(r)
    assert textos.BOT_ALTA_HECHA.split("{")[0][:20] in plano
    assert "edicto" in plano
    assert "desactiv" not in plano.lower(), "ofrece un interruptor que ya no existe"


def test_apagado_el_alta_no_nombra_los_edictos():
    """Un texto que enseña un comando que el propio bot va a rechazar es la
    falla de 14.5, y acá el comando contesta «no entendí» con el interruptor
    apagado."""
    from tests.test_bot import ws
    assert not politicas.EDICTOS_ACTIVO
    repo = RepoEdictos(iue_pendiente="999-99999/2099")
    plano = marcado.sin_marcas(
        sesion.responder(dobles.ConexionFalsa(), repo, 1, "SI", ws()))
    assert "edicto" not in plano.lower()


# ───────────────────────────────────────────────────────────────────────────────
# B309: /expedientes absorbe a /edictos_expediente. Estado primero, acciones
# después (04/10/2026, decisión del responsable).
# ───────────────────────────────────────────────────────────────────────────────

def _botones_de_la_lista(monkeypatch, *suscripciones, eligiendo=None,
                         eligiendo_id=None):
    """Los botones que el adaptador arma para la lista de expedientes."""
    import telegram.adaptador as ad
    estado_guardado = {"eligiendo": eligiendo or sesion.EXPEDIENTES_MENU,
                       "eligiendo_id": eligiendo_id, "confirmacion": None,
                       "confirmacion_id": None, "confirmacion_at": None,
                       "iue_pendiente": None, "eligiendo_arg": None,
                       "actualizado_at": datetime.now(politicas.TZ)}

    class Repo:
        def estado(self, conn, usuario_id):
            return estado_guardado

        def suscripciones(self, conn, usuario_id):
            return list(suscripciones)

    monkeypatch.setattr(ad, "bot_repo", Repo())
    return ad.botones_pendientes(dobles.ConexionFalsa(), 1)


def test_apagado_el_interruptor_la_lista_NO_NOMBRA_LOS_EDICTOS(monkeypatch):
    """Es la otra dirección, y la que importa: con `EDICTOS_ACTIVO` apagado la
    lista anunciaría algo que el bot no hace (14.5), y el renglón es la primera
    cosa que lee quien escribe /expedientes."""
    assert not politicas.EDICTOS_ACTIVO
    repo = _repo_con(sus(5, "divorcio"))
    r = marcado.sin_marcas(hablar(repo, "EXPEDIENTES"))
    assert "edictos" not in r.lower()


def test_la_lista_es_UN_BOTON_POR_EXPEDIENTE_CON_EL_ALIAS_SOLO(monkeypatch):
    """B311 (2): la lista hace una sola cosa, elegir uno.

    **ANTES TRAÍA LAS ACCIONES DE TODOS** (B309): el interruptor de cada
    expediente más «Dejar de seguir uno», o sea siete botones con tres
    expedientes, y cada uno tenía que explicar sobre cuál actuaba. El
    responsable lo vio en producción: «Muy muy confuso».

    Y R1: va el alias, nunca la IUE.
    """
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    botones = _botones_de_la_lista(
        monkeypatch,
        {"id": 5, "alias": "divorcio", "edictos_avisar": True},
        {"id": 6, "alias": "laboral", "edictos_avisar": False})
    etiquetas = [b["text"] for fila in botones for b in fila]
    assert etiquetas[:2] == ["divorcio", "laboral"]
    assert all("999-99999" not in e for e in etiquetas)
    datos = [b["callback_data"] for fila in botones for b in fila]
    assert datos[:2] == ["VER_EXPEDIENTE:5", "VER_EXPEDIENTE:6"]
    # Y NINGUNA ACCIÓN EN ESTA PANTALLA: ni el interruptor ni la baja.
    assert not any("EDICTOS_EXPEDIENTE" in d or d.startswith("BAJA") for d in datos)


def test_el_unico_del_final_DISPARA_EL_FLUJO_QUE_YA_EXISTE(monkeypatch):
    """B311 (2): queda «Seguir otro expediente», que manda `ALTA`. **Un solo
    flujo por hecho** (14.4). «Dejar de seguir uno» se fue: es una acción sobre
    UN expediente y acá hay varios, así que volvía a preguntar cuál."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    botones = _botones_de_la_lista(
        monkeypatch, {"id": 5, "alias": "divorcio", "edictos_avisar": True})
    assert [b["callback_data"] for b in botones[-1]] == ["ALTA"]


def test_el_boton_viejo_del_menu_de_un_expediente_CAE_EN_LA_LISTA(monkeypatch):
    """Un botón es un mensaje congelado en el tiempo (14.6): una conversación
    puede tener `EDICTOS_EXPEDIENTE_MENU` escrito de antes del despliegue, y sin
    esto ese estado quedaría sin ningún botón."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    botones = _botones_de_la_lista(
        monkeypatch, {"id": 5, "alias": "divorcio", "edictos_avisar": True},
        eligiendo=sesion.EDICTOS_EXPEDIENTE_MENU)
    datos = [b["callback_data"] for fila in botones for b in fila]
    assert "VER_EXPEDIENTE:5" in datos


def test_la_ficha_de_un_expediente_trae_SUS_acciones_y_SIN_el_alias(monkeypatch):
    """B311 (2): en la ficha el contexto es un solo expediente, que además es el
    título, así que los botones no lo repiten.

    **ESO ACOTA LA REGLA DE B309 (4) EN VEZ DE DARLA VUELTA:** un botón nombra
    sobre cuál actúa cuando en la misma pantalla hay VARIOS.
    """
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    botones = _botones_de_la_lista(
        monkeypatch,
        {"id": 5, "alias": "divorcio", "edictos_avisar": True},
        {"id": 6, "alias": "laboral", "edictos_avisar": False},
        eligiendo=sesion.EXPEDIENTE_FICHA, eligiendo_id=5)
    etiquetas = [b["text"] for fila in botones for b in fila]
    datos = [b["callback_data"] for fila in botones for b in fila]
    assert all("divorcio" not in e for e in etiquetas), etiquetas
    # LAS ACCIONES QUE QUEDAN (B313 (1)): el interruptor de edictos se fue,
    # porque seguir un expediente es todo. Y desde B907 («/menos pasa a la ficha»), «Menos
    # avisos» mientras recibe todos, antes del que deja de seguir.
    assert datos == ["ULTIMOS:5", "MENOS:5", "BAJA:5"]
    assert not any("EDICTOS" in d for d in datos)
    # Con menos avisos ya puestos, no se ofrece otra vez.
    botones = _botones_de_la_lista(
        monkeypatch, {"id": 5, "alias": "divorcio", "edictos_avisar": True, "nivel": "MENOS"},
        eligiendo=sesion.EXPEDIENTE_FICHA, eligiendo_id=5)
    assert [b["callback_data"] for fila in botones for b in fila] == ["ULTIMOS:5", "BAJA:5"]


def test_apagado_el_interruptor_la_ficha_NO_OFRECE_EDICTOS(monkeypatch):
    """Los botones de la ficha no dependen de `EDICTOS_ACTIVO` desde B313 (1):
    son las dos acciones del expediente, y ninguna es de edictos. Se verifica
    con el interruptor global apagado, que es donde un botón de edictos
    ofrecería lo que el bot no hace (14.5)."""
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", False)
    botones = _botones_de_la_lista(
        monkeypatch, {"id": 5, "alias": "divorcio", "edictos_avisar": True},
        eligiendo=sesion.EXPEDIENTE_FICHA, eligiendo_id=5)
    datos = [b["callback_data"] for fila in botones for b in fila]
    assert not any("EDICTOS" in d for d in datos)
    assert datos == ["ULTIMOS:5", "MENOS:5", "BAJA:5"]


def test_la_lista_vacia_no_deja_ningun_boton_armado(monkeypatch):
    """Sin expedientes el texto pide el número, y un botón «Seguir uno» abriría
    el mismo flujo que ese número ya abre. Y el estado queda limpio: si no, los
    botones de la lista anterior siguen colgados de un mensaje que no la tiene.
    """
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = _repo_con()
    assert hablar(repo, "EXPEDIENTES") == textos.BOT_LISTA_VACIA
    assert repo.estado(None, 1)["eligiendo"] is None


def test_con_la_lista_abierta_un_texto_cualquiera_NO_REVIENTA(monkeypatch):
    """La lista es un menú de botones, no una pregunta: lo que la persona
    escriba con ella abierta no la contesta, así que se descarta.

    **SIN ESTO EL BOT MORÍA CON UN `KeyError`** (04/10/2026): `_PARA_VOLVER` no
    tiene este estado —un menú no se repite— y al segundo texto cualquiera
    `_respuesta_invalida` lo buscaba ahí. Es 14.2: la pieza nueva dejó un estado
    abierto donde antes no quedaba, y lo que la otra asume es que todo lo que
    llega ahí se puede repetir.

    **Lo encontró volcar la pantalla, no un test**: los de la lista le hablan al
    bot con comandos, y la persona escribe cualquier cosa.
    """
    monkeypatch.setattr(politicas, "EDICTOS_ACTIVO", True)
    repo = _repo_con(sus(5, "cautelar"))
    hablar(repo, "EXPEDIENTES")
    assert repo.estado(None, 1)["eligiendo"] == sesion.EXPEDIENTES_MENU
    for _ in range(politicas.INTENTOS_PREGUNTA + 1):
        r = marcado.sin_marcas(hablar(repo, "hola"))
    assert r == textos.BOT_NO_ENTENDI
    assert repo.estado(None, 1)["eligiendo"] is None, "y el menú no queda colgado"


def test_ultimos_trae_los_edictos_del_expediente_con_su_enlace():
    """B313 (5): en `/ultimos` un edicto del expediente también es algo que
    pasó, y la persona está pidiendo ver.

    **EL NIVEL NO LO FILTRA:** un edicto puede valer como notificación (artículo
    89), así que es de lo que no se puede perder quien pidió menos avisos. Y
    `/ultimos` va en MAS a propósito: el nivel gobierna lo que empujamos.

    **EL ENLACE LO ARMA EL ADAPTADOR**, igual que el de la página: acá se le
    pasa el armador y se verifica que el núcleo no invente ninguna URL.
    """
    from datetime import date, datetime
    from tests.test_bot import RepoFalso

    repo = RepoFalso(movs=[{"fecha": date(2026, 9, 8), "tipo": "Mesa De Giro",
                            "decreto": None}])
    repo.edictos = [{"fecha": date(2026, 9, 30), "hasta": date(2026, 10, 13),
                     "publicaciones": 10, "token": "tok-edicto"}]
    repo.visto = datetime.now(politicas.TZ)
    r = sesion.listar_ultimos_dias(
        dobles.ConexionFalsa(), repo,
        {"id": 1, "alias": "divorcio", "expediente_id": 7},
        # EL ARMADOR RECIBE TOKEN Y ANCLA (B317): varios edictos comparten el
        # token del aviso, y el ancla es lo que los separa.
        enlace_edicto=lambda tk, ancla=None: f"https://ej.uy/e/{tk}")
    plano = marcado.sin_marcas(r)
    # **LA FORMA CAMBIÓ EL 07/10/2026** (B317 (3)): el edicto ya no tiene bloque
    # propio con el conteo de publicaciones —eso vive en la página— sino un
    # renglón en la lista cronológica, con su fecha y su enlace. Lo que este
    # test sostiene no cambió: que el edicto SALGA en `/ultimos` y se pueda
    # abrir, porque el nivel no lo filtra y la persona está pidiendo ver.
    # B333 (08/10/2026): «Edicto → ver», sin viñeta. Mismo caso, expectativa nueva.
    assert "30/09: Edicto, ver el edicto" in plano, plano
    assert "https://ej.uy/e/tok-edicto" in r, "con su enlace"
    assert textos.BOT_VER_EDICTO in plano
    # SIN LA IUE NI NINGÚN NOMBRE (R1): lo que identifica vive detrás del token.
    assert "999-99999" not in plano


def _armar_la_confirmacion(repo):
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "Rodríguez Silva")
    hablar(repo, "María")
    # EL CUARTO PASO ES EL ALIAS (etapa 5, decisión 5): el alta pide apellidos,
    # nombres y con qué nombre corto nombrarlo, y recién ahí confirma.
    hablar(repo, "mamá")
    assert repo._estado["eligiendo"] == sesion.EDICTOS_CONFIRMAR


def test_el_si_a_los_84_minutos_activa_el_seguimiento(activo):
    """B345, EL CASO LITERAL: el responsable mandó `/vigilar` a las 21:46 y tocó «Sí,
    vigilalo» a las 23:10, o sea 84 minutos después. Con el plazo de diez
    minutos el bot respondía «ya no está abierta». Una confirmación de alta vale
    24 horas, y a los 84 minutos activa."""
    repo = RepoEdictos()
    _armar_la_confirmacion(repo)
    repo._estado["actualizado_at"] = datetime.now(politicas.TZ) - timedelta(minutes=84)
    assert hablar(repo, "si") == textos.EDICTOS_ACTIVADO
    assert ("activar", "Rodríguez Silva", "María", True, False) in repo.hecho


def test_el_si_pasadas_las_24_horas_no_activa_nada(activo):
    """La otra dirección: el plazo largo sigue siendo un plazo. Pasado, el «sí»
    no activa, y lo que hace en su lugar lo dice el adaptador con el botón."""
    repo = RepoEdictos()
    _armar_la_confirmacion(repo)
    repo._estado["actualizado_at"] = datetime.now(politicas.TZ) - timedelta(
        minutes=politicas.MINUTOS_CONFIRMACION_ALTA + 5)
    hablar(repo, "si")
    assert not [h for h in repo.hecho if h and h[0] == "activar"], repo.hecho


def test_los_mensajes_de_despues_del_si_dicen_como_dejar_de_vigilar():
    """B345. La salida se fue de la confirmación, así que TODO mensaje que
    confirma el seguimiento tiene que traerla; si no, quien cae en una variante
    se queda sin saber cómo parar. Cuatro variantes, una constante."""
    for nombre in ("EDICTOS_ACTIVADO", "EDICTOS_ACTIVADO_SIN_ARCHIVO",
                   "EDICTOS_ACTIVADO_DEMORADO", "EDICTOS_ACTIVADO_SOLO_NUEVAS"):
        texto = getattr(textos, nombre)
        assert textos.EDICTOS_PARA_DEJAR in texto, nombre
        assert "/edictos" not in texto.replace("/edictos_", ""), (
            f"{nombre} manda a un comando que ya no existe")
    assert textos.EDICTOS_PARA_DEJAR == "Para dejar de vigilarlo: /vigilar."


def test_ningun_texto_de_edictos_llega_cortado_a_mitad_de_frase():
    """B345 / B311. EL CORTE DURO QUE EL REFLOW NO PUEDE ARREGLAR.

    El reflow del bot junta una línea con la siguiente solo si la primera viene
    LLENA (60 caracteres o más). Un renglón de 55 o 58 —«…del Poder Judicial»— se
    deja como está y en la pantalla la frase queda partida. El responsable lo vio en
    `/vigilar` ('Poder Judicial / de los últimos', 'atentos a las / nuevas'), y al
    medir aparecieron tres más con el mismo defecto.

    **EL CRITERIO ES EL EFECTO, no la forma**: pasado por `reflow`, ningún renglón
    seguido de otro puede terminar sin un cierre de frase. Cubre TODAS las
    constantes de edictos, que es donde se midió, y no una lista a mano (14.5).
    Lo que NO cubre: un texto fuera de edictos con el mismo defecto.
    """
    import re

    from telegram.api import reflow

    class Relleno(dict):
        def __missing__(self, k):
            return "Ejemplo."

    malos = {}
    nombres = [n for n in dir(textos) if re.match(r"(BUSCAR_)?EDICTOS_", n)]
    nombres.append("BOT_PREGUNTA_VENCIDA")
    assert len(nombres) > 100, "el recorrido tiene que encontrar las constantes"
    for nombre in nombres:
        v = getattr(textos, nombre)
        if not isinstance(v, str):
            continue
        try:
            v = v.format_map(Relleno())
        except (KeyError, ValueError, IndexError):
            pass
        lineas = reflow(v).split("\n")
        cortes = [a for a, b in zip(lineas, lineas[1:])
                  if a.strip() and b.strip() and not re.search(r"[.:?!»)]$", a.strip())]
        if cortes:
            malos[nombre] = cortes[0][:60]
    assert not malos, f"textos que llegan cortados a mitad de frase: {malos}"


def test_con_el_archivo_completo_el_si_promete_una_sola_cosa(activo):
    """13/10/2026, texto del responsable: en producción (archivo completo) el
    mensaje de después del sí dice una promesa —que avisamos cuando termine la
    primera búsqueda, aunque no encontremos nada— y la salida."""
    repo = RepoEdictos()
    _armar_la_confirmacion(repo)
    r = hablar(repo, "si")
    assert r == textos.EDICTOS_ACTIVADO
    assert "aunque no encontremos nada" in r
    assert "Todavía no tenemos" not in r, "esa es la variante sin archivo"
    assert r.count("Te avisamos") == 1, "una promesa sola"


def test_cambiar_el_nombre_con_un_solo_apellido_advierte(activo):
    """La advertencia del apellido único sigue en el flujo de CAMBIAR (donde no
    hay párrafo de homónimos), con la redacción nueva del 13/10/2026."""
    seg = dict(SEGUIMIENTO, rastreo_hecho_at=datetime.now(politicas.TZ))
    repo = RepoEdictos(seguimiento=seg)
    hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    hablar(repo, "Fuente")
    assert textos.EDICTOS_UN_SOLO_APELLIDO.strip() in hablar(repo, "Juan")
    assert "se llamen igual o similar" in textos.EDICTOS_UN_SOLO_APELLIDO


def test_cambiar_el_nombre_con_dos_apellidos_no_advierte(activo):
    seg = dict(SEGUIMIENTO, rastreo_hecho_at=datetime.now(politicas.TZ))
    repo = RepoEdictos(seguimiento=seg)
    hablar(repo, "EDICTOS CAMBIAR", explicito=True)
    hablar(repo, "Rodríguez Silva")
    assert textos.EDICTOS_UN_SOLO_APELLIDO.strip() not in hablar(repo, "María")

# === ETAPA 5 DE B269 (07/10/2026): VARIOS NOMBRES POR CUENTA ====================
#
# LAS SEIS DECISIONES DEL RESPONSABLE, cada una con su test: (1) lista →
# ficha, con el alias y nunca el nombre; (2) «Dejar de vigilar» por nombre;
# (3) «Corregir el nombre» solo antes del rastreo; (4) tope de dos a la vez;
# (5) alias por nombre, pedido en el alta; (6) el mismo texto al quitar uno.

DOS_NOMBRES = [
    {"apellidos": "Inventado Uno", "nombres": "Ana", "alias": "mamá",
     "rastreo_pedido_at": None, "rastreo_hecho_at": datetime.now(politicas.TZ),
     "nombre_desde": None},
    {"apellidos": "Inventado Dos", "nombres": "Beto", "alias": "yo",
     "rastreo_pedido_at": None, "rastreo_hecho_at": None, "nombre_desde": None},
]


def _repo_con_dos():
    return RepoEdictos(seguimientos=DOS_NOMBRES, busquedas=UNA_BUSQUEDA)


def test_la_lista_muestra_el_alias_de_cada_nombre_y_NUNCA_el_nombre(activo):
    """Decisión 1 y R8: la pantalla puede quedar en el chat, y la lista no
    recibe el nombre ni siquiera para ocultarlo."""
    repo = _repo_con_dos()
    r = hablar(repo, "vigilar", explicito=True)
    assert textos.EDICTOS_LISTA in r
    assert "mamá" in r and "yo" in r
    for prohibido in ("Inventado", "Ana", "Beto"):
        assert prohibido not in r, f"la lista dijo «{prohibido}»"
    assert repo.estado(None, 1)["eligiendo"] == sesion.NOMBRES_MENU


def test_con_uno_solo_tambien_es_la_lista_porque_ahi_esta_vigilar_otro(activo):
    """Un atajo a la ficha dejaba la cuenta con un nombre SIN CÓMO agregar el
    segundo: el tope es de dos a la vez, no de uno."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "vigilar", explicito=True)
    assert repo.estado(None, 1)["eligiendo"] == sesion.NOMBRES_MENU


def test_tocar_un_nombre_abre_su_ficha_con_el_alias_de_titulo_y_el_nombre(activo):
    repo = _repo_con_dos()
    r = hablar(repo, "VER_NOMBRE 12", explicito=True)
    assert r.startswith("yo"), "el alias es el título"
    assert "Beto Inventado Dos" in r, "y el nombre va en la ficha, que abrió a propósito"
    assert "Ana" not in r, "no es la ficha del otro"
    e = repo.estado(None, 1)
    assert (e["eligiendo"], e["eligiendo_id"]) == (sesion.NOMBRE_FICHA, 12)


def test_la_ficha_no_deja_renglones_en_blanco_de_mas(activo):
    """LO ENCONTRÓ VOLCAR LA PANTALLA, no leer el código (07/10/2026): entre el
    alias y el texto salían tres renglones en blanco, porque `unir("\\n\\n", ...)`
    ya pone uno y la lista llevaba además un elemento vacío. Lo visual no se
    aprueba leyendo (14.3)."""
    repo = _repo_con_dos()
    r = hablar(repo, "VER_NOMBRE 12", explicito=True)
    assert "\n\n\n" not in r, repr(r[:80])
    assert r.split("\n\n")[0] == "yo", "el alias, un renglón en blanco y el texto"


def test_la_ficha_de_un_nombre_con_la_busqueda_pendiente_dice_que_llega_aparte(activo):
    pendiente = dict(DOS_NOMBRES[1], rastreo_pedido_at=datetime.now(politicas.TZ))
    repo = RepoEdictos(seguimientos=[DOS_NOMBRES[0], pendiente])
    assert "te llega aparte" in hablar(repo, "VER_NOMBRE 12", explicito=True)
    repo = RepoEdictos(seguimientos=DOS_NOMBRES)
    assert "te llega aparte" not in hablar(repo, "VER_NOMBRE 11", explicito=True), (
        "con la búsqueda ya resuelta sería contar como futuro algo que pasó")


def test_un_boton_de_un_nombre_ajeno_o_que_ya_no_esta_lleva_a_la_lista(activo):
    """Un botón es un mensaje congelado en el tiempo (14.6): el `callback_data`
    viene del cliente y no se adivina. Y no abre el nombre de otro."""
    repo = _repo_con_dos()
    r = hablar(repo, "VER_NOMBRE 999", explicito=True)
    assert textos.EDICTOS_LISTA in r and "Beto" not in r and "Ana" not in r
    for boton in ("VIGILAR APAGAR 999", "VIGILAR CAMBIAR 999"):
        r = hablar(repo, boton, explicito=True)
        assert textos.EDICTOS_LISTA in r, boton
        assert repo.ids == [], "no actuó sobre ninguna fila"


def test_los_botones_de_la_lista_llevan_la_fila_y_el_otro_nombre_solo_con_lugar(monkeypatch):
    import telegram.adaptador as ad

    def botones(filas):
        repo = RepoEdictos(seguimientos=filas)
        repo.guardar_estado(None, 1, eligiendo=sesion.NOMBRES_MENU)
        monkeypatch.setattr(ad, "bot_repo", repo)
        return ad.botones_pendientes(dobles.ConexionFalsa(), 1)

    uno = botones(DOS_NOMBRES[:1])
    assert [b["callback_data"] for f in uno for b in f] == [
        "VER_NOMBRE 11", "VIGILAR OTRO"]
    dos = botones(DOS_NOMBRES)
    assert [b["callback_data"] for f in dos for b in f] == ["VER_NOMBRE 11", "VER_NOMBRE 12"], (
        "con el cupo lleno no se ofrece un botón que va a decir que no (14.5)")
    for d in ("VER_NOMBRE 11", "VIGILAR OTRO", "VIGILAR CAMBIAR 12",
              "VIGILAR APAGAR 12"):
        assert comandos.parsear(d).nombre in (comandos.VER_NOMBRE, comandos.VIGILAR), d


def test_los_botones_de_la_ficha_llevan_la_fila_y_corregir_es_solo_antes_del_rastreo(
        monkeypatch):
    import telegram.adaptador as ad

    def botones(fila_id):
        repo = RepoEdictos(seguimientos=DOS_NOMBRES)
        repo.guardar_estado(None, 1, eligiendo=sesion.NOMBRE_FICHA, eligiendo_id=fila_id)
        monkeypatch.setattr(ad, "bot_repo", repo)
        return [(b["text"], b["callback_data"])
                for f in ad.botones_pendientes(dobles.ConexionFalsa(), 1) for b in f]

    # el 12 todavía no corrió: se puede corregir sin gastar búsqueda
    assert botones(12) == [(textos.BOTON_EDICTOS_CORREGIR, "VIGILAR CAMBIAR 12"),
                           (textos.BOTON_EDICTOS_ALIAS, "VIGILAR ALIAS 12"),
                           (textos.BOTON_EDICTOS_DEJAR, "VIGILAR APAGAR 12")]
    # el 11 ya corrió (decisión 3): corregirlo ya no es gratis y el botón no sale
    # —**pero el del nombre corto sí** (B269 (h)): cambiar cómo lo llamamos no
    # gasta ninguna búsqueda ni cambia a quién se busca—.
    assert botones(11) == [(textos.BOTON_EDICTOS_ALIAS, "VIGILAR ALIAS 11"),
                           (textos.BOTON_EDICTOS_DEJAR, "VIGILAR APAGAR 11")]


def test_el_argumento_de_una_accion_con_fila_se_lee_como_accion_y_fila():
    """`CAMBIAR:7` y no `CAMBIAR 7`: el adaptador lee `<COMANDO>:<id>` como una
    suscripción y la valida contra las del dueño del chat, y una fila de nombre
    no lo es. Por eso el botón lleva un espacio y el parser lo traduce."""
    c = comandos.parsear("VIGILAR CAMBIAR 7")
    assert (c.nombre, c.argumento) == (comandos.VIGILAR, "CAMBIAR:7")
    c = comandos.parsear("VIGILAR APAGAR 7")
    assert c.argumento == "APAGAR:7"
    c = comandos.parsear("VER_NOMBRE 7")
    assert (c.nombre, c.argumento) == (comandos.VER_NOMBRE, "7")
    # y las formas de siempre siguen valiendo (14.6)
    assert comandos.parsear("VIGILAR CAMBIAR").argumento == "CAMBIAR"
    assert comandos.parsear("VIGILAR").argumento == ""


def test_dejar_de_vigilar_quita_ESE_nombre_y_el_otro_queda(activo):
    """Decisión 2 y 6. Antes borraba por cuenta, o sea los dos."""
    repo = _repo_con_dos()
    r = hablar(repo, "VIGILAR APAGAR 12", explicito=True)
    assert r.startswith("Borraremos este nombre") and "Beto Inventado Dos" in r
    assert "Ana" not in r, "la confirmación nombra el que se quita"
    assert hablar(repo, "si") == textos.EDICTOS_APAGADO
    assert repo.ids == [("apagar", 12)]
    assert [s["id"] for s in repo._segs] == [11], "el otro nombre sigue ahí"


def test_cancelar_el_borrado_no_quita_nada_y_la_fila_se_lee_antes_de_limpiar(activo):
    repo = _repo_con_dos()
    hablar(repo, "VIGILAR APAGAR 12", explicito=True)
    assert hablar(repo, "no") == textos.EDICTOS_APAGAR_CANCELADO
    assert repo.ids == []


def test_quitar_el_ultimo_deja_la_lista_vacia_que_vuelve_a_pedir_el_primero(activo):
    """Decisión 2: no hay «prendido sin nombre»."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO)
    hablar(repo, "VIGILAR APAGAR 11", explicito=True)
    hablar(repo, "si")
    assert hablar(repo, "vigilar", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS


def test_borrar_nombre_con_varios_muestra_la_lista_y_no_elige_por_ella(activo):
    """Borrar es lo irreversible: elegir cuál sería elegir por la persona."""
    repo = _repo_con_dos()
    r = hablar(repo, "borrar_nombre", explicito=True)
    assert textos.EDICTOS_LISTA in r
    assert repo.ids == []
    # con uno solo no hay nada que elegir y confirma ese
    solo = RepoEdictos(seguimiento=SEGUIMIENTO)
    assert hablar(solo, "borrar_nombre", explicito=True).startswith("Borraremos este nombre")


def test_vigilar_otro_nombre_pide_el_alias_y_crea_la_segunda_fila(activo):
    """Decisiones 1, 4 y 5 juntas, de punta a punta."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO, busquedas=UNA_BUSQUEDA)
    assert hablar(repo, "VIGILAR OTRO", explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    assert hablar(repo, "Ramos Inventado") == textos.EDICTOS_PREGUNTA_NOMBRES
    assert hablar(repo, "Pedro") == textos.EDICTOS_PREGUNTA_ALIAS
    assert "Pedro Ramos Inventado" in hablar(repo, "papá")
    hablar(repo, "si")
    assert len(repo._segs) == 2
    assert repo._segs[1]["alias"] == "papá"
    assert repo._segs[0]["apellidos"] == "Inventado Ejemplo", "el primero no se tocó"


def test_el_tercero_dice_el_tope_con_el_texto_del_responsable(activo):
    """Decisión 4. El texto sale de la constante en palabras, así que si el tope
    cambia, cambia el texto."""
    repo = _repo_con_dos()
    esperado = textos.EDICTOS_TOPE_NOMBRES.format(
        n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS))
    assert hablar(repo, "VIGILAR OTRO", explicito=True) == esperado
    assert "dos nombres a la vez" in esperado
    assert repo.estado(None, 1)["eligiendo"] is None, "no queda una pregunta colgada"


def test_el_tope_se_vuelve_a_mirar_al_si_y_no_crea_el_tercero(activo):
    """Un «Sí» de un alta abierta antes de que la cuenta se llenara (14.6)."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO, busquedas=UNA_BUSQUEDA)
    hablar(repo, "VIGILAR OTRO", explicito=True)
    hablar(repo, "Ramos Inventado")
    hablar(repo, "Pedro")
    hablar(repo, "papá")
    # mientras tanto se llenó
    repo._segs.append(RepoEdictos._completar(
        {"apellidos": "Otro", "nombres": "Uno", "rastreo_pedido_at": None,
         "rastreo_hecho_at": None, "nombre_desde": None}, 1))
    esperado = textos.EDICTOS_TOPE_NOMBRES.format(
        n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS))
    assert hablar(repo, "si") == esperado
    assert not any(h[0] == "activar" for h in repo.hecho)


def test_el_alias_repetido_se_vuelve_a_pedir_y_no_revienta_el_unique(activo):
    repo = RepoEdictos(seguimiento=SEGUIMIENTO, busquedas=UNA_BUSQUEDA)
    hablar(repo, "VIGILAR OTRO", explicito=True)
    hablar(repo, "Ramos Inventado")
    hablar(repo, "Pedro")
    assert hablar(repo, "mamá") == textos.EDICTOS_ALIAS_REPETIDO
    assert repo.estado(None, 1)["eligiendo"] == sesion.EDICTOS_ALIAS
    assert not any(h[0] == "activar" for h in repo.hecho)


@pytest.mark.parametrize("alias, texto", [
    ("2", textos.BOT_ALIAS_PARECE_NUMERO),
    ("999-99999/2099", textos.BOT_ALIAS_PARECE_IUE)])
def test_el_alias_no_puede_ser_un_numero_ni_una_iue(activo, alias, texto):
    """Con los mismos textos que el alias de un expediente: es el mismo hecho
    (14.4), y si «2» pudiera ser un alias el número de la lista tendría dos
    lecturas."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO, busquedas=UNA_BUSQUEDA)
    hablar(repo, "VIGILAR OTRO", explicito=True)
    hablar(repo, "Ramos Inventado")
    hablar(repo, "Pedro")
    assert hablar(repo, alias) == texto


def test_corregir_el_nombre_reemplaza_ESA_fila_sin_tocar_la_otra(activo):
    """Decisión 3: la corrección gratuita de B236, en su único caso legítimo."""
    repo = _repo_con_dos()
    assert hablar(repo, "VIGILAR CAMBIAR 12",
                  explicito=True) == textos.EDICTOS_PREGUNTA_APELLIDOS
    hablar(repo, "Ramos Corregido")
    r = hablar(repo, "Pedro")
    assert "Pedro Ramos Corregido" in r
    hablar(repo, "si")
    assert repo.ids == [("cambiar", 12)]


def test_B676_corregir_la_tilde_del_propio_nombre_no_choca_consigo_mismo(activo):
    """Corregir una fila con el mismo nombre escrito de otra forma no es «ya lo vigilás»:
    la fila que se edita se excluye de la comparación. Con otra fila sí choca."""
    repo = _repo_con_dos()
    hablar(repo, "VIGILAR CAMBIAR 12", explicito=True)
    hablar(repo, "inventado dós")
    assert hablar(repo, "beto") != textos.EDICTOS_YA_VIGILADO
    repo = _repo_con_dos()
    hablar(repo, "VIGILAR CAMBIAR 12", explicito=True)
    hablar(repo, "Inventado Uno")
    assert hablar(repo, "Ana") == textos.EDICTOS_YA_VIGILADO


def test_la_confirmacion_de_corregir_habla_de_ESA_fila_y_no_de_la_unica(activo):
    """Con dos filas `seguimiento_edictos` devuelve None: leer de ahí daba una
    confirmación sin el estado de la búsqueda (14.1)."""
    repo = _repo_con_dos()
    hablar(repo, "VIGILAR CAMBIAR 11", explicito=True)
    hablar(repo, "Ramos Corregido")
    r = hablar(repo, "Pedro")
    assert "Como ya revisamos el historial con el nombre anterior" in r, (
        "el 11 tiene la búsqueda resuelta y la confirmación lo dice")


def test_buscar_edictos_con_dos_nombres_dice_el_tope(activo):
    """Una búsqueda suelta es una fila más. Con el cupo lleno no se elige cuál
    reemplazar (14.1): se dice el tope."""
    repo = _repo_con_dos()
    esperado = textos.EDICTOS_TOPE_NOMBRES.format(
        n=textos.nombres_en_palabras(politicas.MAX_NOMBRES_VIGILADOS))
    assert hablar(repo, "buscar_edictos", explicito=True) == esperado
    assert repo.estado(None, 1)["eligiendo"] is None


def test_edictos_a_secas_con_nombres_es_la_lista_y_no_pregunta_cual(activo):
    repo = _repo_con_dos()
    r = hablar(repo, "edictos", explicito=True)
    assert textos.EDICTOS_LISTA in r and r != textos.EDICTOS_CUAL


def test_borrar_todo_en_el_bot_nombra_los_dos_nombres(activo):
    repo = _repo_con_dos()
    r = hablar(repo, "borrar todo", explicito=True)
    assert "Ana Inventado Uno" in r and "Beto Inventado Dos" in r


def test_B624_M1_un_si_con_punto_confirma_la_vigilancia_y_no_pierde_lo_escrito(activo):
    """La confirmación de /vigilar pasaba lo mismo que el alta: «Sí.» cancelaba y
    se perdían los apellidos, los nombres y el alias."""
    repo = RepoEdictos(seguimiento=BUSQUEDA_PEDIDA, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar", explicito=True)
    r = hablar(repo, "Sí.")
    assert "dejamos de preguntar" not in r
    assert r.startswith(textos.EDICTOS_SOBRE_BUSQUEDA_ACTIVADO)
    assert ("seguir_ademas_de_buscar",) in repo.hecho


@pytest.mark.parametrize("paso_escrito, mensajes, esperado", [
    ("apellidos", [], textos.EDICTOS_NO_ACTIVADO),
    ("nombres", ["Ramos Inventado"], textos.EDICTOS_NO_ACTIVADO),
    ("alias", ["Ramos Inventado", "Pedro"], textos.EDICTOS_NO_ACTIVADO),
])
def test_B624_M13_el_boton_cancelar_sale_de_los_pasos_escritos_de_edictos(activo, paso_escrito, mensajes, esperado):
    """Durante diez minutos cualquier texto sin barra se tomaba como apellido o
    nombre («hola» pasa porque tiene letras) y no había forma visible de salir.
    El botón manda NO con la marca: limpia el estado y contesta lo que contesta
    un «No» en la confirmación, no «no tenés nada pendiente»."""
    repo = RepoEdictos(seguimiento=None, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar", explicito=True)
    for m in mensajes:
        hablar(repo, m)
    assert repo.estado(None, 1)["eligiendo"] in (sesion.EDICTOS_APELLIDOS, sesion.EDICTOS_NOMBRES,
                                                  sesion.EDICTOS_ALIAS)
    r = hablar(repo, "NO", explicito=True)
    assert r == esperado and r != textos.BOT_NADA_QUE_CONFIRMAR
    assert repo.estado(None, 1)["eligiendo"] is None
    assert not [h for h in repo.hecho if h[0] == "activar"], "no guarda el nombre"


def test_B624_M13_un_no_escrito_en_un_paso_de_edictos_sigue_siendo_texto(activo):
    """Solo el botón cancela: «No» escrito en el paso de los apellidos podría ser
    parte de un apellido."""
    repo = RepoEdictos(seguimiento=None, busquedas=UNA_BUSQUEDA)
    hablar(repo, "vigilar", explicito=True)
    hablar(repo, "No")
    assert repo.estado(None, 1)["eligiendo"] == sesion.EDICTOS_NOMBRES


def test_B624_M2_la_pregunta_del_nombre_del_expediente_lleva_el_boton_dejarlo_como(monkeypatch):
    import telegram.adaptador as ad

    class Repo:
        def estado(self, conn, usuario_id):
            return {"eligiendo": "ALIAS", "eligiendo_id": 9, "confirmacion": None,
                    "confirmacion_id": None, "confirmacion_at": None, "iue_pendiente": None,
                    "actualizado_at": datetime.now(politicas.TZ), "eligiendo_arg": None}

        def suscripciones(self, conn, usuario_id):
            return [{"id": 9, "alias": "expediente 1"}]

    monkeypatch.setattr(ad, "bot_repo", Repo())
    botones = ad.botones_pendientes(dobles.ConexionFalsa(), 1)
    assert [[b["text"] for b in fila] for fila in botones] == [['Dejarlo como «expediente 1»']]
    assert botones[0][0]["callback_data"].startswith("NO@")


def test_borrar_todo_manda_a_borrar_nombre_y_no_a_edictos(activo):
    """B624 A3: la salida más chica para quien tiene nombres es /borrar_nombre.
    Mandarlo a /edictos para «cambiar el nombre» era una opción que la ficha
    no tiene (solo cambia el alias y deja de vigilar)."""
    repo = _repo_con_dos()
    r = hablar(repo, "borrar todo", explicito=True)
    assert ("Si solo querés que dejemos de buscar un nombre en los edictos, usá /borrar_nombre."
            in " ".join(str(r).split()))  # B933: sin «vigilar»
    assert "/edictos" not in r and "cambiar el nombre" not in r


def test_la_pregunta_del_alias_se_repite_con_el_mismo_texto_ante_un_comando_mal_puesto(activo):
    """Con la pregunta abierta, un texto que no la contesta no la tira: el alias
    es texto libre, y de ahí se sale con un comando con barra."""
    repo = RepoEdictos(seguimiento=SEGUIMIENTO, busquedas=UNA_BUSQUEDA)
    hablar(repo, "VIGILAR OTRO", explicito=True)
    hablar(repo, "Ramos Inventado")
    hablar(repo, "Pedro")
    assert repo.estado(None, 1)["eligiendo"] == sesion.EDICTOS_ALIAS
    hablar(repo, "ayuda", explicito=True)
    assert repo.estado(None, 1)["eligiendo"] == sesion.AYUDA_MENU, "la pregunta se suelta y queda el menú de la ayuda (B909)"

# === B269 (h): CAMBIAR EL NOMBRE CORTO (14/10/2026) ============================
#
# Decisión del responsable: «en la ficha de un nombre, botón "Cambiar el alias",
# mismo flujo que /alias para expedientes, sin tocar el nombre vigilado ni la
# búsqueda». Sale de que el alias se pedía en el alta y **no había forma de
# cambiarlo**: la ficha ofrecía «Corregir el nombre» —solo antes del rastreo— y
# «Dejar de vigilar».


def _cambiando_el_alias(repo, fila=12):
    hablar(repo, f"VER_NOMBRE {fila}", explicito=True)
    return hablar(repo, f"VIGILAR ALIAS {fila}", explicito=True)


def test_cambiar_el_nombre_corto_dice_el_de_ahora_y_guarda_el_nuevo(activo):
    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES], busquedas=UNA_BUSQUEDA)
    pregunta = _cambiando_el_alias(repo)
    assert "yo" in pregunta, "la pregunta dice el alias de ahora, que el alta no puede decir"
    r = hablar(repo, "papá")
    assert "papá" in r, "el recibo dice el nuevo, que es lo que va a leer en los avisos"
    assert ("alias", "papá") in repo.hecho
    assert ("alias", 12) in repo.ids, "escribió en LA FILA que se abrió"
    # VUELVE A LA FICHA, no a la lista (B311), y con el alias nuevo.
    assert repo.estado(None, 1)["eligiendo"] == sesion.NOMBRE_FICHA
    assert "Beto Inventado Dos" in r, "la ficha de ese nombre, no la del otro"


def test_cambiar_el_alias_NO_cuenta_un_cambio_de_nombre_ni_gasta_busqueda(activo):
    """La distinción entera de B269 (h): el tope de R8 frena rotar nombres
    BUSCADOS, y el alias no cambia qué se busca."""
    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES], busquedas=UNA_BUSQUEDA)
    _cambiando_el_alias(repo)
    antes = list(repo._busquedas)
    hablar(repo, "papá")
    hechos = [h[0] for h in repo.hecho]
    assert "cambiar" not in hechos, "no es un cambio de nombre"
    assert "otra_busqueda" not in hechos, "no pide ninguna búsqueda"
    assert repo._busquedas == antes, "no gasta ninguna búsqueda"


def test_el_nombre_corto_se_puede_cambiar_DESPUES_de_la_busqueda(activo):
    """Es cuando «Corregir el nombre» ya no está: si el alias tampoco se pudiera
    cambiar ahí, la ficha quedaría con una sola acción y el alias asignado por el
    sistema sería para siempre."""
    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES], busquedas=UNA_BUSQUEDA)
    r = _cambiando_el_alias(repo, fila=11)     # el 11 ya tiene el rastreo hecho
    assert "mamá" in r
    assert "papá" in hablar(repo, "papá")
    assert ("alias", 11) in repo.ids


def test_el_nombre_corto_no_puede_ser_un_numero_ni_una_iue(activo):
    """Con los MISMOS textos que el alias de un expediente: es el mismo hecho y
    dos redacciones serían dos (14.4)."""
    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES], busquedas=UNA_BUSQUEDA)
    _cambiando_el_alias(repo)
    assert hablar(repo, "2") == textos.BOT_ALIAS_PARECE_NUMERO
    assert hablar(repo, "999-99999/2099") == textos.BOT_ALIAS_PARECE_IUE
    assert not [h for h in repo.hecho if h[0] == "alias"], "no guardó ninguno"
    # Y LA PREGUNTA SIGUE ABIERTA: rechazar no es cancelar.
    assert repo.estado(None, 1)["eligiendo"] == sesion.NOMBRE_ALIAS


def test_el_nombre_corto_repetido_se_rechaza_pero_EL_PROPIO_no(activo):
    """`excluir` es la fila que se está renombrando: sin eso, dejar el alias
    igual contestaría «ya estás usando ese nombre corto», que es cierto y
    describe otra cosa (14.5)."""
    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES], busquedas=UNA_BUSQUEDA)
    _cambiando_el_alias(repo)                   # la fila 12, alias «yo»
    assert hablar(repo, "mamá") == textos.EDICTOS_ALIAS_REPETIDO, "el del otro, no"
    assert "yo" in hablar(repo, "yo"), "el propio sí: no cambia nada y no es un error"


def test_un_nombre_que_dejo_de_estar_entre_la_pregunta_y_la_respuesta_cae_en_la_lista(activo):
    """Un botón es un mensaje congelado en el tiempo (14.6), y entre que se pidió
    el alias y se contestó, el nombre pudo apagarse desde otro lado."""
    repo = RepoEdictos(seguimientos=[dict(s) for s in DOS_NOMBRES], busquedas=UNA_BUSQUEDA)
    _cambiando_el_alias(repo)
    repo._segs = [s for s in repo._segs if s["id"] != 12]
    r = hablar(repo, "papá")
    assert textos.EDICTOS_LISTA in r, "la lista es la respuesta, porque es donde se elige"
    assert not [h for h in repo.hecho if h[0] == "alias"]
