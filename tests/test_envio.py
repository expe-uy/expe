"""
Orquestación del sender, con repositorio y transporte falsos.

Verifica lo que no puede fallar en silencio: que el pie vaya siempre, que el
nivel filtre el contenido y no solo el envío, que un rebote duro bloquee el
destino y uno blando no, y que el token de baja se reuse.
"""

import pathlib
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

import dias
import dobles
import politicas
from sender import envio, transporte
import textos  # noqa: F401

BASE = "https://ej.uy"
REMITENTE = "avisos@ej.uy"
LOTE = date(2026, 9, 8)


def mov(fecha, tipo, decreto=None):
    return {"fecha": fecha, "tipo": tipo, "decreto": decreto}


class RepoFalso:
    def __init__(self, datos, movimientos=(), tipos_ultimo_dia=()):
        self._datos = datos
        self._movs = list(movimientos)
        self.tipos_ultimo_dia = list(tipos_ultimo_dia)
        self.tokens = []
        self.baja_creada = 0
        self.enviados = []
        self.fallidos = []
        self.reintentos = []
        self.descartados = []
        self.bloqueados = []
        self.sellados = []

    def datos(self, conn, envio_id):
        return dict(self._datos, id=envio_id)

    def movimientos_del_lote(self, conn, expediente_id, fecha_lote, tz, optin_at=None):
        return list(self._movs)

    def tipos_del_ultimo_dia(self, conn, expediente_id):
        # La firma copiada del real (14.3): devuelve LA LISTA DE TIPOS del
        # último día, no un movimiento ni un booleano.
        return list(self.tipos_ultimo_dia)

    def primer_aviso_de_inactividad(self, conn, suscripcion_id, fecha_lote):
        """El real mira la vuelta en `envios`; `primer_aviso` en los datos arma el segundo aviso."""
        return self._datos.get("primer_aviso")

    def hubo_aviso_del_lote(self, conn, suscripcion_id, fecha_lote):
        """El real mira `envios`; los envíos de los tests son de un aviso."""
        return True

    def crear_token(self, conn, suscripcion_id, tipo, vence_at, envio_id=None):
        self.tokens.append((tipo, vence_at, envio_id))
        return f"tok-{tipo}-{len(self.tokens)}"

    def token_de_cuenta(self, conn, usuario_id, vence_at, minimo_dias):
        # El real reusa uno que dure más de `minimo_dias` o emite uno nuevo; acá se anota con qué se lo pidió.
        self.cuentas = getattr(self, "cuentas", []) + [(usuario_id, minimo_dias)]
        return "tok-cuenta"

    def token_de_baja(self, conn, suscripcion_id):
        # el real hace get-or-create; acá se simula que ya existe siempre
        self.baja_creada += 1
        return "tok-baja-fijo"

    def marcar_enviado(self, conn, envio_id, proveedor_id, tabla="envios"):
        self.enviados.append((envio_id, proveedor_id))

    def marcar_fallido(self, conn, envio_id, error, tabla="envios"):
        self.fallidos.append((envio_id, error))

    def marcar_reintento(self, conn, envio_id, error, espera, tabla="envios"):
        self.reintentos.append((envio_id, error, espera))

    def marcar_descartado(self, conn, envio_id, detalle):
        self.descartados.append((envio_id, detalle))

    def bloquear_destino(self, conn, destino_id):
        self.bloqueados.append(destino_id)

    def marcar_ultimo_mensaje(self, conn, destino_id):
        self.sellados.append(destino_id)


DATOS_BASE = dict(
    fecha_lote=LOTE, motivo=textos.MOVIMIENTO, suscripcion_id=1,
    alias="divorcio", nivel="CLAVE", expediente_id=7,
    ultimo_mov_at=date(2026, 1, 8), destino_id=10,
    destino_tipo="email", destino_valor="persona@ejemplo.uy",
    ultimo_msg_at=None, bloqueado_at=None,
    # La persona y si ya le dijimos lo del límite estructural. `None` es
    # "todavía no se lo dijimos", que es el caso del usuario nuevo.
    usuario_id=5,
)


def correr(monkeypatch, datos=None, movimientos=(), transp=None, intentos=0,
           tipos_ultimo_dia=()):
    repo = RepoFalso(dict(DATOS_BASE, **(datos or {})), movimientos, tipos_ultimo_dia)
    monkeypatch.setattr(envio, "repo", repo)
    transp = transp or transporte.TransporteFalso()
    # Conexión falsa y no `None`: el cuerpo del aviso ahora consulta la
    # anomalía del calendario para decidir si puede afirmar los días hábiles,
    # igual que el bot y la página. Con `None` el doble no imitaba al real.
    resultado = envio.procesar(dobles.ConexionFalsa(),
                               {"email": transp, "telegram": transp},
                               {"id": 99, "intentos": intentos},
                               BASE, REMITENTE)
    return repo, transp, resultado


# --- el límite de 1 mensaje por segundo por chat -----------------------------
#
# Sección 7. `destinos.ultimo_msg_at` existía desde el primer día con un
# comentario que decía que sostenía este límite, y no lo leía ni lo escribía
# nadie: la columna prometía algo que el código no hacía (sección 14).

def test_telegram_espera_su_turno_si_el_chat_recibio_recien():
    dormido = []
    hace_poco = datetime.now(politicas.TZ) - timedelta(milliseconds=200)

    envio.esperar_turno("telegram", hace_poco, dormir=dormido.append)

    assert len(dormido) == 1
    assert 0 < dormido[0] <= 1.0


def test_telegram_no_espera_si_ya_paso_el_segundo():
    dormido = []
    hace_rato = datetime.now(politicas.TZ) - timedelta(seconds=30)

    assert envio.esperar_turno("telegram", hace_rato, dormir=dormido.append) == 0.0
    assert dormido == []


def test_el_primer_mensaje_a_un_chat_no_espera():
    dormido = []
    assert envio.esperar_turno("telegram", None, dormir=dormido.append) == 0.0
    assert dormido == []


def test_el_mail_no_tiene_limite_por_destino():
    """No hay entrada para `email` en politicas: mandar dos mails seguidos a
    la misma casilla no es un problema de nadie."""
    dormido = []
    hace_poco = datetime.now(politicas.TZ) - timedelta(milliseconds=10)

    assert envio.esperar_turno("email", hace_poco, dormir=dormido.append) == 0.0
    assert dormido == []


def test_todo_envio_sella_el_ultimo_mensaje(monkeypatch):
    """Sin sellar, `ultimo_msg_at` queda en el valor viejo y el límite no
    frena nada: la columna vuelve a ser decorativa."""
    repo, _, _ = correr(monkeypatch, {},
                        [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    assert repo.sellados == [10]


def test_un_envio_fallido_tambien_sella(monkeypatch):
    """El intento consumió el turno del chat igual. Si además falló por rate
    limit, reintentar en el acto lo empeora."""
    blando = transporte.TransporteFalso(
        falla_con=transporte.Resultado(ok=False, error="452 casilla llena"))
    repo, _, _ = correr(monkeypatch, {},
                        [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                        transp=blando)
    assert repo.sellados == [10]


# --- el pie, en los tres motivos -------------------------------------------

@pytest.mark.parametrize("motivo, extra, movs", [
    (textos.MOVIMIENTO, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")]),
    (textos.DESAPARICION, {}, []),
    (textos.INACTIVIDAD, {}, []),
])
def test_el_pie_va_en_los_tres_motivos(monkeypatch, motivo, extra, movs):
    _, transp, res = correr(monkeypatch, dict(motivo=motivo, **extra), movs)
    assert res == "enviado"
    cuerpo = transp.enviados[0].get_content()
    assert "no reemplaza las notificaciones del juzgado" in " ".join(cuerpo.split())


@pytest.mark.parametrize("motivo, movs", [
    (textos.MOVIMIENTO, [mov(date(2026, 9, 3), "Decreto", "5/2026")]),
    (textos.DESAPARICION, []),
    (textos.INACTIVIDAD, []),
])
def test_cabeceras_de_baja_en_un_clic(monkeypatch, motivo, movs):
    _, transp, _ = correr(monkeypatch, {"motivo": motivo}, movs)
    m = transp.enviados[0]
    assert m["List-Unsubscribe"] == "<https://ej.uy/b/tok-baja-fijo>"
    assert m["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_ningun_mail_lleva_algo_con_forma_de_iue(monkeypatch):
    import re
    _, transp, _ = correr(monkeypatch, {},
                          [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    m = transp.enviados[0]
    assert not re.search(r"\d+-\d+/\d{4}", m.get_content() + m["Subject"])


# --- el nivel filtra el contenido ------------------------------------------

def test_un_dia_es_una_linea_no_una_por_oficina(monkeypatch):
    """`tipo` registra por dónde pasó el expediente. Cinco movimientos en un
    día son un día de tránsito, no cinco novedades."""
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"}, [
        mov(date(2026, 9, 3), "Mesa De Giro"),
        mov(date(2026, 9, 3), "Oficina Actuaria"),
        mov(date(2026, 9, 3), "Casillero Término"),
        mov(date(2026, 9, 3), "Decreto", "5/2026"),
    ])
    cuerpo = transp.enviados[0].get_content()
    assert cuerpo.count(textos.DIA_RESOLVIO) == 1
    # LA LÍNEA DEL DÍA no enumera oficinas: eso vive en la página. Desde la
    # opción (a) (14/09/2026) las nombra UNA vez la línea de ubicación, porque
    # con varias el último día no se afirma dónde está. Mismo caso, expectativa
    # nueva: cada oficina una sola vez, y en esa línea.
    plano = " ".join(cuerpo.split())
    # B323 (07/10/2026): con tres, «pasó de A a B y por último a C», sin artículo
    # ni «en ese orden». Antes (B228) era «pasó por A, B y C, en ese orden».
    # (B1306): la explicación de cada oficina va entre paréntesis en la frase y cada oficina se
    # nombra UNA vez. Antes (B758, 25/11/2026) iba «pasó de Mesa de giro a Oficina actuaria y por último a Casillero
    # término.» y debajo una línea por oficina («Oficina actuaria: es la oficina administrativa del juzgado»), con
    # cada oficina nombrada dos veces. La que habla de un plazo (Casillero Término) sigue sin explicarse en el aviso.
    assert ("El 03/09/2026 pasó de Mesa de giro (por donde pasa el expediente cuando va de una oficina a otra dentro del juzgado) a Oficina actuaria (la oficina administrativa del juzgado) y por último a "
            "Casillero término.") in plano
    assert plano.count("Oficina actuaria") == 1
    assert plano.count("Mesa de giro") == 1
    assert plano.count("Casillero término") == 1


def test_el_nivel_decide_que_dias_se_muestran(monkeypatch):
    """Con la vista por día el nivel ya no filtra movimientos dentro de un
    día: filtra días enteros."""
    movs = [mov(date(2026, 9, 3), "Mesa De Giro"),
            mov(date(2026, 9, 1), "Decreto", "5/2026")]
    _, con_mas, _ = correr(monkeypatch, {"nivel": "MAS"}, movs)
    _, con_menos, _ = correr(monkeypatch, {"nivel": "MENOS"}, movs)
    assert "03/09/2026" in con_mas.enviados[0].get_content()
    assert "03/09/2026" not in con_menos.enviados[0].get_content()
    assert "01/09/2026" in con_menos.enviados[0].get_content()


def test_una_audiencia_no_queda_tapada_por_la_resolucion(monkeypatch):
    """El peor caso del sistema: un día con decreto y audiencia. La audiencia
    va con línea propia y con su detalle, también al mail."""
    _, transp, _ = correr(monkeypatch, {"nivel": "MENOS"}, [
        mov(date(2026, 9, 3), "Decreto", "5/2026"),
        mov(date(2026, 9, 3), "Casillero De Audiencias"),
    ])
    cuerpo = transp.enviados[0].get_content()
    plano = " ".join(cuerpo.split())     # el detalle va con ajuste de línea
    assert textos.DIA_RESOLVIO in cuerpo
    # Con un decreto el mismo día, el orden no consta y no se afirma que siga
    # ahí (opción (a), 14/09/2026): va en pasado. Antes iba en presente por
    # ser el último de la lista.
    # B228, 21/09/2026: la dirección del orden está confirmada (decisión del
    # responsable), así que dice dónde está aunque el día tenga varias oficinas.
    # El caso es el mismo y la expectativa es la nueva (14.3).
    # La audiencia es la última del día: su línea propia va en presente.
    assert "Está en el casillero de audiencias" in cuerpo
    # Lo que importa es que la audiencia tenga LÍNEA PROPIA y no quede como
    # coletilla de la resolución. El detalle de este tipo se sacó a propósito:
    # explicaba que no sabemos qué significa, que es un párrafo para dejar a
    # la persona donde ya estaba.
    assert plano.index("Resolución del juzgado") < plano.index("casillero de audiencias")


def test_el_mail_no_explica_lo_que_puede_esperar(monkeypatch):
    """El detalle de un día de trámite vive en la página, no en el mail."""
    _, transp, _ = correr(monkeypatch, {"nivel": "CLAVE"},
                          [mov(date(2026, 9, 3), "Casillero Término")])
    cuerpo = transp.enviados[0].get_content()
    assert "Está en el casillero de término" in cuerpo
    assert "puede ser para vos, para la otra parte" not in cuerpo


def test_sin_movimientos_visibles_no_manda(monkeypatch):
    """La persona bajó el nivel entre que el worker encoló y el sender mandó."""
    repo, transp, res = correr(monkeypatch, {"nivel": "MENOS"},
                               [mov(date(2026, 9, 3), "Mesa De Giro")])
    assert res == "descartado"
    assert transp.enviados == []
    # descartado va aparte de fallido: contarlo como rebote arruina la única
    # métrica que dice si el mail está llegando
    assert repo.descartados == [(99, envio.SIN_VISIBLES)]
    assert repo.fallidos == []


# --- la invitación cambia según haya decreto -------------------------------

def test_cta_con_decreto(monkeypatch):
    _, transp, _ = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    assert textos.CTA_CON_DECRETO in transp.enviados[0].get_content()


def test_cta_sin_decreto(monkeypatch):
    _, transp, _ = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Notificaciones")])
    assert textos.CTA_SIN_DECRETO in transp.enviados[0].get_content()


def test_el_decreto_detecta_por_campo_no_por_tipo(monkeypatch):
    """Vocabulario viejo del manual: el decreto cuelga de BAJO DE DESPACHO."""
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"},
                          [mov(date(2026, 9, 3), "BAJO DE DESPACHO", "5/2010")])
    assert textos.CTA_CON_DECRETO in transp.enviados[0].get_content()


# --- rebotes ----------------------------------------------------------------

def test_rebote_duro_bloquea_el_destino(monkeypatch):
    duro = transporte.TransporteFalso(
        falla_con=transporte.Resultado(ok=False, error="550 no existe",
                                       permanente=True, bloquea=True))
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=duro)
    assert res == "fallido"
    assert repo.bloqueados == [10]


def test_rebote_blando_no_bloquea(monkeypatch):
    """La casilla llena de hoy se vacía mañana."""
    blando = transporte.TransporteFalso(
        falla_con=transporte.Resultado(ok=False, error="452 casilla llena"))
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=blando)
    assert res == "reintentar"
    assert repo.bloqueados == []
    assert repo.fallidos == []
    assert repo.reintentos == [(99, "452 casilla llena", timedelta(hours=1))]


def test_envio_ok_guarda_el_id_del_proveedor(monkeypatch):
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    assert res == "enviado"
    assert repo.enviados == [(99, "falso-1")]


# --- tokens -----------------------------------------------------------------

def test_movimiento_genera_token_de_vista(monkeypatch):
    repo, _, _ = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    assert [t for t, _, _ in repo.tokens] == ["vista"]
    # atado al envío: el link abre el lote de SU aviso, no lo último
    assert repo.tokens[0][2] == 99


def test_inactividad_genera_token_seguir_que_vence_con_la_fecha_limite(monkeypatch):
    repo, transp, _ = correr(monkeypatch, {"motivo": textos.INACTIVIDAD})
    tipo, vence, _ = repo.tokens[0]
    assert tipo == "seguir"
    # El primer aviso: fecha_lote + 60 días, porque antes de la baja sale un segundo aviso (bandeja 25/11/2026
    # 13:17, B767). Es lo que el propio mail anuncia.
    assert vence.date() == date(2026, 11, 7)
    assert "07/11/2026" in transp.enviados[0].get_content()


def test_el_segundo_aviso_dice_que_es_el_segundo_y_la_misma_fecha(monkeypatch):
    """B767: el segundo, 30 días después del primero, anuncia la misma fecha de baja y su token vence con ella."""
    repo, transp, _ = correr(monkeypatch, {"motivo": textos.INACTIVIDAD, "fecha_lote": date(2026, 10, 8),
                                           "primer_aviso": LOTE})
    assert repo.tokens[0][1].date() == date(2026, 11, 7)
    assert transp.enviados[0].get_content().startswith(
        "Es el segundo aviso que te enviamos. Hace 9 meses que no hay movimientos en el expediente «divorcio». "
        "El último que registramos es del 08/01/2026. Si no hacés nada, el 07/11/2026 dejamos de seguirlo.\n\n")


def test_el_segundo_aviso_que_sale_tarde_corre_la_fecha_y_no_la_adelanta(monkeypatch):
    """Si el segundo sale 40 días después del primero, la baja es 30 días después del segundo, no la del primero."""
    repo, transp, _ = correr(monkeypatch, {"motivo": textos.INACTIVIDAD, "fecha_lote": date(2026, 10, 18),
                                           "primer_aviso": LOTE})
    assert repo.tokens[0][1].date() == date(2026, 11, 17)
    assert "el 17/11/2026 dejamos de seguirlo" in transp.enviados[0].get_content()


def test_inactividad_cuenta_los_meses_quieto(monkeypatch):
    _, transp, _ = correr(monkeypatch, {"motivo": textos.INACTIVIDAD,
                                        "ultimo_mov_at": date(2026, 1, 8)})
    assert "Hace 8 meses" in transp.enviados[0].get_content()


def test_con_el_expediente_en_archivo_el_aviso_de_inactividad_lo_dice(monkeypatch):
    """ARCHIVADO NO ES LO MISMO QUE INACTIVO (BACKLOG B91, sección 5).

    "No registra movimientos" es cierto y engañoso cuando el último día que
    guardamos es un pase por Archivo: el expediente no está quieto, y el
    sistema del Poder Judicial lo dice con un movimiento que nosotros tenemos
    guardado. La persona lee "ya nadie lo mira" sobre otra cosa.

    B1237: «Decir solo qie pasó por la oficina de
    Archivo , ninguna otra explicacion». La salvedad de antes sale.
    """
    _, transp, _ = correr(monkeypatch,
                          {"motivo": textos.INACTIVIDAD,
                           "ultimo_mov_at": date(2026, 1, 8)},
                          tipos_ultimo_dia=["Mesa De Giro", "ARCHIVO"])
    cuerpo = transp.enviados[0].get_content()
    assert "oficina de Archivo" in cuerpo
    assert "El 08/01/2026, el último día que registramos, pasó por la oficina de Archivo.\n\n" in cuerpo
    assert "terminado" not in cuerpo
    # sigue siendo el aviso de inactividad: la pregunta y la salida no cambian
    assert "Hace 8 meses" in cuerpo and "dejamos de seguirlo" in cuerpo


def test_sin_archivo_el_aviso_de_inactividad_no_lo_nombra(monkeypatch):
    """La otra dirección, que es la que evita que el texto nuevo se coma al
    viejo: un expediente quieto en cualquier otra oficina recibe el de
    siempre."""
    _, transp, _ = correr(monkeypatch,
                          {"motivo": textos.INACTIVIDAD,
                           "ultimo_mov_at": date(2026, 1, 8)},
                          tipos_ultimo_dia=["Casillero Para Archivar", "Mesa De Giro"])
    cuerpo = transp.enviados[0].get_content()
    assert "Archivo" not in cuerpo
    assert "Hace 8 meses" in cuerpo


def test_motivo_desconocido_es_error(monkeypatch):
    repo = RepoFalso(dict(DATOS_BASE, motivo="cualquiera"))
    monkeypatch.setattr(envio, "repo", repo)
    with pytest.raises(ValueError):
        envio.armar(None, repo.datos(None, 1), BASE)


# --- escalera de reintentos (sección 7) -------------------------------------

BLANDO = transporte.Resultado(ok=False, error="452 casilla llena")


@pytest.mark.parametrize("intentos_previos, espera", [
    (0, timedelta(hours=1)),
    (1, timedelta(hours=6)),
    (2, timedelta(hours=24)),
])
def test_la_espera_crece_con_cada_intento(monkeypatch, intentos_previos, espera):
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=transporte.TransporteFalso(falla_con=BLANDO),
                          intentos=intentos_previos)
    assert res == "reintentar"
    assert repo.reintentos[0][2] == espera


def test_al_cuarto_fallo_blando_queda_fallido(monkeypatch):
    """Si falla blando cuatro veces, el problema no es transitorio: seguir
    reintentando es un mail que igual no llega y una IP que se degrada."""
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=transporte.TransporteFalso(falla_con=BLANDO),
                          intentos=3)
    assert res == "fallido"
    assert repo.reintentos == []
    assert repo.fallidos == [(99, "452 casilla llena")]


def test_el_rebote_duro_no_reintenta_nunca(monkeypatch):
    duro = transporte.Resultado(ok=False, error="550 no existe", permanente=True,
                                bloquea=True)
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=transporte.TransporteFalso(falla_con=duro))
    assert res == "fallido"
    assert repo.reintentos == []
    assert repo.bloqueados == [10]


# --- el límite estructural --------------------------------------------------

def test_el_aviso_no_lleva_la_advertencia_de_la_citacion_en_ningun_canal(monkeypatch):
    """El aviso no repite que una citación está en el texto de la resolución: eso se lee al abrirla, y expe tiene que ser
    entendible sin tratar a la gente como si no lo supiera. Ni el correo ni Telegram la llevan."""
    for datos in ({}, {"destino_tipo": "telegram"}):
        _, transp, _ = correr(monkeypatch, datos, [mov(date(2026, 9, 3), "Decreto", "5/2026")])
        enviado = transp.enviados[0]
        cuerpo = enviado.get_content() if hasattr(enviado, "get_content") else enviado[1]
        assert "te cita a una audiencia" not in " ".join(str(cuerpo).split()), datos


def test_sin_decreto_no_dice_nada_de_citaciones(monkeypatch):
    """Sin resolución que leer no hay texto donde pueda esconderse una
    citación, así que la advertencia sería ruido."""
    _, transp, _ = correr(monkeypatch, {"nivel": "CLAVE"},
                          [mov(date(2026, 9, 3), "Casillero Término")])
    cuerpo = transp.enviados[0].get_content()
    assert "te cita a una audiencia" not in cuerpo


# --- credenciales: el bug insignia de la sección 14, una capa más abajo -----

def test_ses_sin_credenciales_no_se_construye(monkeypatch):
    """`boto3.client()` NO valida nada.

    Construye igual sin credenciales y revienta recién al mandar, con
    `NoCredentialsError`, que no estaba en la lista de permanentes: o sea que
    cada envío se comía los cuatro reintentos, en silencio. Es exactamente el
    bug que el constructor decía haber arreglado, y el comentario al lado
    afirmaba que no podía pasar.
    """
    import types

    falso = types.SimpleNamespace(
        Session=lambda: types.SimpleNamespace(
            get_credentials=lambda: None,
            client=lambda *a, **k: pytest.fail("no tendría que llegar acá")))
    monkeypatch.setitem(__import__("sys").modules, "boto3", falso)

    with pytest.raises(RuntimeError, match="sin credenciales"):
        transporte.TransporteSES()


def test_un_error_de_credenciales_al_mandar_es_permanente():
    """La red de atrás: si aparece a mitad de una corrida —una sesión que
    expira, un rol revocado— no se reintenta cuatro veces."""
    class ClienteRoto:
        def send_raw_email(self, **_):
            raise type("NoCredentialsError", (Exception,), {})()

    t = transporte.TransporteSES(cliente=ClienteRoto())
    r = t.enviar(transporte.armar_mensaje_simple("a@ej.uy", "b@ej.uy", "x", "y"))
    assert not r.ok
    assert r.permanente, "un problema de credenciales no es un rebote blando"


# --- el pie no va en el chat, y la advertencia va una sola vez --------------

def test_el_aviso_de_telegram_no_lleva_el_pie(monkeypatch):
    """EN UN CHAT LA PERSONA YA SABE QUIÉN LE ESCRIBE.

    El nombre y la foto están arriba, le escribió ella, y el bot le contestó
    antes. Repetir "lo manda expe" y "no somos el Poder Judicial" en cada
    aviso es ruido, y el ruido en un aviso corto se come lo que sí hay que
    leer.
    """
    _, transp, _ = correr(monkeypatch,
                          datos={"destino_tipo": "telegram"},
                          movimientos=[mov(date(2026, 9, 3), "Decreto", "5/2026")])
    cuerpo = transp.enviados[0][1]
    assert "aviso es automático" not in cuerpo
    assert "notificación judicial" not in cuerpo
    assert "Poder Judicial" not in cuerpo
    # Y no queda terminado en saltos de línea sueltos donde estaba el pie.
    assert cuerpo == cuerpo.strip()


def test_el_mail_SI_lleva_el_pie_entero(monkeypatch):
    """Y ACÁ NO CAMBIA NADA, a propósito.

    Un mail sobre un expediente judicial sin origen claro se parece a uno
    oficial: la dirección del remitente puede ser cualquier cosa y no hay
    ninguna conversación alrededor que diga quién escribe. Unificar los dos
    canales sería sacarle al mail lo único que lo desmarca del juzgado.
    """
    _, transp, _ = correr(monkeypatch, movimientos=[mov(date(2026, 9, 3), "Decreto", "5/2026")])
    cuerpo = transp.enviados[0].get_content()
    assert "aviso es automático" in cuerpo
    assert "no reemplaza las notificaciones del juzgado" in " ".join(cuerpo.split())


def test_un_canal_sin_pie_definido_revienta_al_armar():
    """Agregar un canal obliga a decidir qué pie lleva.

    Con un default silencioso, el canal nuevo se quedaría con el pie del mail
    o sin ninguno, y en los dos casos sin que nadie lo haya decidido.
    """
    import pytest
    with pytest.raises(ValueError, match="canal sin pie"):
        textos.armar(textos.RESERVA, None, canal="whatsapp", alias="x")


# --- dónde está ahora, también en el mail -----------------------------------

def test_el_mail_dice_donde_esta_ahora(monkeypatch):
    """LA SECCIÓN 7 LLAMA A ESTO "el dato más importante que tenemos".

    Estaba en el bot y en la página, y el mail listaba los días sin decirlo en
    ningún lado. No era una decisión: era un hueco.

    (B1306): la oficina lleva su explicación entre paréntesis en la frase. Antes decía «Desde el
    08/09/2026 está en Oficina actuaria.» y la explicación iba en un renglón aparte.
    """
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"},
                          [mov(date(2026, 9, 8), "Oficina Actuaria")])
    cuerpo = transp.enviados[0].get_content()
    assert "Desde el 08/09/2026 está en Oficina actuaria (la oficina administrativa del juzgado)." in cuerpo


def test_es_la_misma_linea_que_el_bot_y_la_pagina(monkeypatch):
    """Una segunda redacción sería una segunda idea de lo mismo."""
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"},
                          [mov(date(2026, 9, 8), "Oficina Actuaria")])
    cuerpo = transp.enviados[0].get_content()
    assert textos.BOT_DONDE_ESTA.split("{")[0] in cuerpo


def test_con_un_decreto_al_final_no_hay_linea_de_ubicacion(monkeypatch):
    """Ahí no hay un lugar, hay una resolución, y la línea del día ya lo dice."""
    _, transp, _ = correr(monkeypatch,
                          movimientos=[mov(date(2026, 9, 8), "Decreto", "5/2026")])
    assert not re.search(r"Desde el \S+ está en", transp.enviados[0].get_content())


def test_con_un_decreto_al_final_igual_dice_cuando_consultamos(monkeypatch):
    """Sin línea de ubicación, la marca va sola (15/09/2026): sin ella el aviso
    no decía cuándo consultamos."""
    from datetime import timezone
    ahora = datetime.now(timezone.utc)
    local = ahora.astimezone(politicas.TZ)
    esperado = f"Última consulta: {local:%d/%m/%Y} {local:%H:%M}."
    movs = [mov(date(2026, 9, 8), "Decreto", "5/2026")]
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS", "ultimo_chequeo_at": ahora}, movs)
    plano = " ".join(transp.enviados[0].get_content().split())
    assert esperado in plano and not re.search(r"Desde el \S+ está en", plano)
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS", "ultimo_chequeo_at": ahora,
                                        "destino_tipo": "telegram"}, movs)
    assert f"<i>{esperado}</i>" in transp.enviados[0][1]


def test_el_aviso_lleva_cuando_consultamos_con_fecha_escrita(monkeypatch):
    """Sin "es lo último que vimos", la atribución la sostiene la marca. Con
    la fecha escrita aunque sea hoy: el aviso se lee días después.

    Y PEGADA A LA LÍNEA QUE AFIRMA, EN UN SOLO RENGLÓN, desde el 20/09/2026
    (B166, decisión del responsable del 19/09). Iba en su propio renglón y se
    leía como un movimiento más. La regla cambió, no el test para que pase: el
    caso es el mismo y lo que se verifica es la forma nueva, incluido que la
    línea pierda su punto final, que con el guion de continuación pegado sería
    un final y un "sigue" al mismo tiempo.

    (B1306, «El texto del mail trae información confusa y redundante»): con la explicación de
    la oficina entre paréntesis en la frase, la marca pegada armaba un párrafo sin punto. Vuelve a su renglón propio,
    debajo y más tenue (cursiva en Telegram): «Consultamos el listado del juzgado el … a las ….» (chat, 15:20). Antes
    decía «Desde el 08/09/2026 está en Mesa de giro, consultado el 12/12/2026 15:18», en un solo renglón.
    """
    from datetime import timezone
    ahora = datetime.now(timezone.utc)
    local = ahora.astimezone(politicas.TZ)
    esperado = f"Consultamos el listado del juzgado el {local:%d/%m/%Y} a las {local:%H:%M}."
    movs = [mov(date(2026, 9, 8), "Mesa De Giro")]
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS", "ultimo_chequeo_at": ahora}, movs)
    plano = " ".join(transp.enviados[0].get_content().split())
    assert esperado in plano and "hoy" not in plano
    assert "vimos" not in plano
    # EN SU PROPIO RENGLÓN, justo debajo de la línea que afirma, que termina en punto.
    renglones = transp.enviados[0].get_content().splitlines()
    i = renglones.index(esperado)
    assert renglones[i - 1] == "Desde el 08/09/2026 está en Mesa de giro (por donde pasa el expediente cuando va de una oficina a otra dentro del juzgado).", renglones[i - 1]

    _, transp, _ = correr(monkeypatch, {"nivel": "MAS", "ultimo_chequeo_at": ahora,
                                        "destino_tipo": "telegram"}, movs)
    assert f"\n<i>{esperado}</i>" in transp.enviados[0][1]


def test_en_telegram_la_oficina_de_la_lista_no_repite_su_linea_propia(monkeypatch):
    """Forma A, probada contra la B el 14/09/2026. En Telegram la línea propia
    repetía el dato de la lista. En el correo se queda: lleva la explicación."""
    movs = [mov(date(2026, 9, 11), "Mesa De Giro"),
            mov(date(2026, 9, 11), "Decreto", "5/2026"),
            mov(date(2026, 9, 11), "Alguacil")]
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS", "destino_tipo": "telegram"}, movs)
    cuerpo = transp.enviados[0][1]
    assert "<b>Alguacil</b>" in cuerpo
    assert "Estuvo con el alguacil" not in cuerpo

    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"}, movs)
    # B228, 21/09/2026: la dirección del orden está confirmada (decisión del
    # responsable), así que dice dónde está aunque el día tenga varias oficinas.
    # El caso es el mismo y la expectativa es la nueva (14.3).
    assert "Está con el alguacil" in transp.enviados[0].get_content()


def test_con_varias_oficinas_el_aviso_las_nombra_a_todas(monkeypatch):
    """B228: con dos oficinas, «pasó de A a B», con palabras y sin flechas. En
    el correo y en Telegram, la misma regla que la página y el bot.

    (B1306): cada oficina con su explicación entre paréntesis en la frase. Antes decía «El
    08/09/2026 pasó de Notificaciones a Mesa de giro.» y en Telegram «pasó de <b>Notificaciones</b> a <b>Mesa de
    giro</b>», con las explicaciones en renglones aparte."""
    movs = [mov(date(2026, 9, 8), "Notificaciones"), mov(date(2026, 9, 8), "Mesa De Giro")]
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"}, movs)
    plano = " ".join(transp.enviados[0].get_content().split())
    assert "El 08/09/2026 pasó de Notificaciones (la oficina del juzgado que se encarga de las notificaciones) a Mesa de giro (por donde pasa el expediente cuando va de una oficina a otra dentro del juzgado)." in plano
    assert "→" not in plano
    assert not re.search(r"Desde el \S+ está en", plano)

    _, transp, _ = correr(monkeypatch, {"nivel": "MAS", "destino_tipo": "telegram"}, movs)
    cuerpo = transp.enviados[0][1]
    assert ("pasó de <b>Notificaciones</b> (la oficina del juzgado que se encarga de las notificaciones) a "
            "<b>Mesa de giro</b> (por donde pasa el expediente cuando va de una oficina a otra dentro del juzgado)") in cuerpo
    assert not re.search(r"Desde el \S+ está en", cuerpo)


def test_la_ubicacion_no_nombra_un_dia_que_el_nivel_filtro(monkeypatch):
    """LO ENCONTRÓ UN TEST, y era un aviso contradiciéndose solo.

    Calculada sobre el lote crudo, un aviso en MENOS decía "ahora está en Mesa
    De Giro" con la fecha de un día que el nivel acababa de filtrar: empujaba
    justo lo que la persona pidió no recibir.
    """
    movs = [mov(date(2026, 9, 3), "Mesa De Giro"),
            mov(date(2026, 9, 1), "Decreto", "5/2026")]
    _, transp, _ = correr(monkeypatch, {"nivel": "MENOS"}, movs)
    cuerpo = transp.enviados[0].get_content()
    assert "03/09/2026" not in cuerpo
    assert "Mesa De Giro" not in cuerpo


def test_una_corrida_que_reclama_todo_lo_que_puede_se_cuenta_con_cola(monkeypatch):
    """Si reclamó el máximo, quedaron envíos esperando y los últimos avisos
    salen tarde (sección 13, "Capacidad")."""
    import metricas
    from sender import envio as mod_envio
    monkeypatch.setattr(mod_envio, "procesar", lambda *a, **k: "enviado")
    # (reclamados, quedan en la base, se cuenta cola): reclamar justo el tope
    # no prueba que sobre algo, así que se pregunta.
    for reclamados, quedan, con_cola in ((3, True, True), (3, False, False),
                                         (2, True, False)):
        conn = dobles.ConexionFalsa()
        monkeypatch.setattr(mod_envio.repo, "reclamar",
                            lambda conn, limite, n=reclamados: [{"id": i} for i in range(n)])
        monkeypatch.setattr(mod_envio.repo, "hay_envios_esperando",
                            lambda conn, q=quedan: q)
        mod_envio.correr(conn, {}, "https://ej.uy", "avisos@ej.uy", 3)
        assert (metricas.SENDER_CORRIDAS_CON_COLA in dobles.contadas(conn)) == con_cola


# --- las marcas del aviso de Telegram (sección 15) --------------------------

def test_el_aviso_de_telegram_marca_titulo_oficina_y_dia_con_resolucion(monkeypatch):
    """Tres niveles: el alias en negrita, la oficina donde está y el día con
    resolución en negrita. La advertencia del límite va sin marca.

    SIN SUBRAYADO DESDE B294 (01/10/2026): el alias salió de la primera línea
    —R1, la vista previa no lo muestra— así que dejó de ser el título del
    aviso, y el subrayado está reservado para los títulos (sección 15). El caso
    es el mismo y la expectativa es la nueva (14.3).
    """
    import marcado
    _, transp, _ = correr(
        monkeypatch, datos={"destino_tipo": "telegram", "nivel": "MAS"},
        movimientos=[mov(date(2026, 9, 3), "Decreto", "5/2026"),
                     mov(date(2026, 9, 4), "Mesa De Giro", None)])
    cuerpo = transp.enviados[0][1]
    assert isinstance(cuerpo, marcado.Marcado)
    assert "<u>" not in cuerpo          # ya no es el título
    assert marcado.negrita("divorcio") in cuerpo
    assert "<b>Mesa de giro</b>" in cuerpo
    assert "<b>03/09/2026" in cuerpo
    assert "<b>04/09/2026" not in cuerpo
    assert "te cita a una audiencia" not in cuerpo


def test_el_aviso_de_telegram_escapa_el_alias(monkeypatch):
    _, transp, _ = correr(
        monkeypatch,
        datos={"destino_tipo": "telegram", "nivel": "MAS", "alias": "a<i>&b"},
        movimientos=[mov(date(2026, 9, 8), "Mesa De Giro", None)])
    cuerpo = transp.enviados[0][1]
    assert "a&lt;i&gt;&amp;b" in cuerpo
    assert "<i>" not in cuerpo


def test_el_mail_no_lleva_marcas(monkeypatch):
    _, transp, _ = correr(
        monkeypatch, datos={"nivel": "MAS"},
        movimientos=[mov(date(2026, 9, 3), "Decreto", "5/2026"),
                     mov(date(2026, 9, 4), "Mesa De Giro", None)])
    cuerpo = transp.enviados[0].get_content()
    assert "<b>" not in cuerpo and "<u>" not in cuerpo


# --- B92: el aviso dice cuántas veces resolvió el juez ---------------------

def _dia_con(decretos):
    movs = [mov(date(2026, 9, 3), "Mesa De Giro")] + [
        mov(date(2026, 9, 3), "Decreto", f"{n}/2026") for n in range(5, 5 + decretos)]
    return dias.agrupar(movs, "MAS")[0]


def test_con_dos_decretos_el_aviso_dice_cuantos():
    """B92 (sí del responsable, 17/09/2026). El aviso decía "El juez decretó."
    una vez con uno o con dos, y la página muestra los dos: el aviso decía una
    cosa y la página otra. EN LA PÁGINA NO SE CUENTA, y es a propósito: ahí los
    textos van justo abajo (14/09/2026). En el aviso no van, así que el número
    es lo único que dice que hay más de uno. Mira los dos canales."""
    dia = _dia_con(2)
    for render in (dias.render_mail, dias.render_bot):
        texto = render(dia)
        assert textos.DIA_RESOLVIO_VECES.format(veces="Dos") in texto, render.__name__
        assert textos.DIA_RESOLVIO not in texto, render.__name__


def test_con_un_decreto_el_aviso_no_cuenta():
    dia = _dia_con(1)
    for render in (dias.render_mail, dias.render_bot):
        assert textos.DIA_RESOLVIO in render(dia), render.__name__


def test_el_correo_de_un_dia_con_dos_decretos_lo_dice(monkeypatch):
    """El mismo caso, por el despacho entero y no por el renderizador suelto:
    que el número llegue al cuerpo que sale."""
    _, transp, _ = correr(monkeypatch, {"nivel": "MAS"}, [
        mov(date(2026, 9, 3), "Decreto", "5/2026"),
        mov(date(2026, 9, 3), "Decreto", "6/2026")])
    assert "Dos resoluciones del juzgado." in transp.enviados[0].get_content()


# --- B126: "no reintentar" no es "bloquear a la persona" ---------------------

def test_un_error_permanente_nuestro_no_bloquea_a_la_persona(monkeypatch):
    """B126 (18/09/2026). `permanente` quería decir a la vez "no reintentar" y
    "la persona no puede recibir", y lo marcaban errores NUESTROS: un 400 de
    Telegram por un mensaje mal armado, un canal sin configurar, credenciales de
    SES. Con cualquiera, cada destino que pasaba quedaba bloqueado para siempre y
    la persona dejaba de recibir avisos sin que nadie se enterara (14.1)."""
    nuestro = transporte.Resultado(ok=False, error="400 Bad Request", permanente=True)
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=transporte.TransporteFalso(falla_con=nuestro))
    assert res == "fallido", "no se reintenta: fallaría igual"
    assert repo.bloqueados == [], "la persona no hizo nada"


def test_un_canal_sin_configurar_no_bloquea_a_nadie(monkeypatch):
    sin = transporte.TransporteSinConfigurar("sin credenciales de SES")
    repo, _, res = correr(monkeypatch, {}, [mov(date(2026, 9, 3), "Decreto", "5/2026")],
                          transp=sin)
    assert res == "fallido"
    assert repo.bloqueados == []


def test_el_aviso_no_cuenta_dias_habiles(monkeypatch):
    """B294, 01/10/2026, decisión del responsable: la línea de ubicación tenía
    tres tiempos encima —la fecha del movimiento, los días hábiles desde
    entonces y la fecha en que consultamos— y hay que leerla dos veces para
    saber cuál es cuál. El del medio es una cuenta nuestra, no un hecho del
    expediente, y el aviso llega sin que nadie lo pida.

    **Y NO SE CUENTA, no es que se calcule y se descarte**: el aviso ya no
    consulta el calendario ni la anomalía, que eran dos consultas por envío.
    """
    import calendario
    llamadas = []
    monkeypatch.setattr(calendario, "dias_habiles",
                        lambda *a, **k: llamadas.append(a) or 3)
    _, transp, _ = correr(monkeypatch, {"sede": "Jdo.Ldo. Ejemplo 2ºT", "nivel": "MAS"},
                          [mov(date(2026, 9, 3), "Mesa De Giro")])
    cuerpo = transp.enviados[0].get_content()
    assert "hábil" not in cuerpo and "habil" not in cuerpo
    assert llamadas == []


# EL TEST DEL AVISO SE FUE CON B294 (01/10/2026). Verificaba que el aviso le
# pasara la sede a la cuenta de días hábiles (B48), y **el aviso ya no cuenta
# días hábiles**: la decisión y su motivo están en `_linea_ubicacion`. No es un
# test que haya que ajustar para que pase —eso dejaría una aserción sobre algo
# que no ocurre— sino una regla que dejó de haber en este canal (14.3,
# tercera variante del ancla vencida). **B48 sigue sostenido donde sí aplica**,
# que es el único lugar que muestra el número:
# `tests/test_web.py::test_la_cuenta_de_dias_habiles_de_la_pagina_recibe_la_sede`,
# con su mutación.


# --- todo motivo que una fila puede tener se puede despachar ------------------

def _motivos_de_envios():
    """Los motivos que el `check` de `envios` admite, leídos del esquema.

    LA FUENTE ES EL ESQUEMA Y NO `textos.CUERPOS`, y la diferencia la encontró
    este test al escribirse: `CUERPOS` mezcla DOS CLASES de cosas. Están los
    motivos que una fila puede tener, y está `inactividad_archivo`, que **no es
    un motivo de fila** —no figura en el `check`— sino el cuerpo alternativo que
    el sender elige adentro de la rama de `inactividad` cuando el último día es
    un pase por Archivo (B91). Recorrer `CUERPOS` pedía una rama para un motivo
    que ninguna fila puede llevar.

    Es la forma de 14.5: un mismo diccionario para dos hechos distintos, y el
    nombre no los separa. El `check` sí: dice exactamente qué filas existen.
    """
    sql = pathlib.Path("db/schema.sql").read_text()
    i = sql.index("motivo         text not null default 'movimiento'")
    bloque = sql[i:sql.index("))", i)]
    return sorted(re.findall(r"'([a-z_]+)'", bloque[bloque.index("motivo in"):]))


@pytest.mark.parametrize("motivo", _motivos_de_envios())
def test_el_sender_sabe_armar_TODOS_los_motivos_de_envios(monkeypatch, motivo):
    """B305, 07/10/2026. La lista sale del esquema, no escrita a mano.

    ES EL CASO QUE ESTE ARCHIVO YA TENÍA DOS VECES AL REVÉS: los dos tests
    parametrizados «en los tres motivos» recorren una lista escrita a mano, y
    hay ocho. Una lista a mano no tiene verificación (14.5), así que un motivo
    nuevo no aparece como hueco: aparece como nada.

    Y ES LO QUE FALTABA DE B305. El motivo `edictos_ya_estabas` existía en el
    `check` de `envios`, en el esquema, en `CUERPOS`, en el script que lo
    encola y en su test de integración contra Postgres, **y el sender no lo
    sabía armar**: `armar` terminaba en el `raise` del final. O sea que correr
    el disparador encolaba filas que nadie podía despachar, y lo único que lo
    delataba era que el aviso no saliera nunca. Es el quinto caso de 14.3 dado
    vuelta: ahí el doble inventaba un método que el real no tenía, acá hay
    productor y no había consumidor.

    LO QUE ESTE TEST NO CUBRE: que el cuerpo diga lo que corresponde. Eso lo
    miran los tests de cada motivo. Acá lo único que se exige es que el sender
    no reviente y que el aviso salga.
    """
    _, transp, res = correr(monkeypatch, {"motivo": motivo},
                            [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    assert res == "enviado", f"el sender no sabe despachar {motivo!r}"
    assert transp.enviados, f"{motivo!r} no mandó nada"


@pytest.mark.parametrize("motivo", _motivos_de_envios())
def test_todo_correo_lleva_tus_expedientes_salvo_el_de_borrar_todo(monkeypatch, motivo):
    """B702 (17/11/2026): todo correo de expe lleva al pie «Tus expedientes», la entrada a la página de la cuenta; la lista
    de motivos sale del esquema, así que un motivo nuevo sin el enlace hace fallar esto. La excepción es el correo que
    confirma borrar todo, que no deja nada a qué entrar."""
    repo, transp, res = correr(monkeypatch, {"motivo": motivo}, [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    assert res == "enviado"
    msg = transp.enviados[-1]
    plano = msg.get_body(preferencelist=("plain",)).get_content() if hasattr(msg, "get_body") else str(msg)
    if motivo == textos.BORRAR:
        assert "/m/" not in plano and not getattr(repo, "cuentas", [])
    else:
        assert f"{textos.CUENTA_PIE.split('{')[0]}{BASE}/m/tok-cuenta" in plano, motivo
        assert repo.cuentas == [(DATOS_BASE["usuario_id"], politicas.DIAS_MINIMOS_ENLACE_CUENTA)]


# --- B624 M9: en Telegram la dirección con token va en un botón de URL, no escrita ------

@pytest.mark.parametrize("motivo, texto_boton, con_acciones", [
    (textos.DESAPARICION, textos.BOTON_VER_ULTIMO_REGISTRO, True),
    (textos.INACTIVIDAD, textos.BOTON_SEGUIR_EXPEDIENTE, False),
    (textos.RENOVACION, textos.BOTON_ABRIR_EXPEDIENTE, False),
])
def test_B624_M9_en_telegram_la_direccion_va_en_un_boton_y_no_escrita(monkeypatch, motivo, texto_boton, con_acciones):
    """El lector de pantalla deletrea la dirección y unos 40 caracteres aleatorios del token. Y «Menos avisos» y «Dejar de seguir» no
    corresponden en una renovación ni en un aviso de inactividad. El correo, que no tiene botones, sigue escribiendo la dirección."""
    _, transp, res = correr(monkeypatch, {"motivo": motivo, "destino_tipo": "telegram", "destino_valor": "12345"})
    assert res == "enviado"
    chat, cuerpo, botones = transp.enviados[0]
    assert "http" not in str(cuerpo) and BASE not in str(cuerpo), cuerpo
    urls = [b for fila in botones for b in fila if "url" in b]
    assert [b["text"] for b in urls] == [texto_boton] and urls[0]["url"].startswith(BASE)
    acciones = [b["text"] for fila in botones for b in fila if "callback_data" in b]
    assert bool(acciones) is con_acciones
    if con_acciones:
        assert textos.BOTON_BAJA in acciones
    # el correo conserva la dirección escrita
    _, transp_mail, _ = correr(monkeypatch, {"motivo": motivo})
    assert BASE in transp_mail.enviados[0].get_content()


@pytest.mark.parametrize("motivo", _motivos_de_envios())
def test_el_aviso_y_la_bienvenida_llevan_menos_avisos_a_la_pagina_de_la_cuenta(monkeypatch, motivo):
    """B702: en Telegram «Menos avisos» es un botón del aviso y un comando que nombra la bienvenida; por correo es un enlace a la página de la cuenta, donde se
    elige, y el HTML lo dibuja con ese rótulo y no con «Tus expedientes»."""
    _, transp, _ = correr(monkeypatch, {"motivo": motivo}, [mov(date(2026, 9, 3), "Decreto", "5/2026")])
    msg = transp.enviados[-1]
    plano = msg.get_body(preferencelist=("plain",)).get_content()
    lleva = f"{textos.CORREO_MENOS_AVISOS.split('{')[0]}{BASE}/m/tok-cuenta{textos.ANCLA_MENOS_AVISOS}" in plano
    assert lleva == (motivo in (textos.MOVIMIENTO, textos.BIENVENIDA)), motivo
    if lleva:
        html = msg.get_body(preferencelist=("html",)).get_content()
        assert f">{textos.CUENTA_BOTON_MENOS}</a>" in html
