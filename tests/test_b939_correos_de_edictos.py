"""B939 (auditoría de los correos con una usuaria externa, bandeja 26/11/2026 15:10): un correo que nombra un edicto
dice qué es y qué hacer si es para ella.

- 14 y 15 (por nombre) y 17 (expediente seguido): después de qué es un edicto, «Si puede ser para vos, consultá en el
  juzgado cuanto antes.»; el de un nombre sigue con la advertencia del homónimo y sin ficha (R8); el de un expediente
  seguido lleva la ficha del juzgado (dirección y teléfono, `juzgados.bloque_aviso`, como el recordatorio).
- 3 (varios días): el día de una sola oficina cuya línea se vuelve título conserva su detalle en el correo, así que
  «Entró al casillero de edictos» dice qué es un edicto.
- 13: una línea de qué es un edicto. 19: «buscar tu nombre (o el que escribiste) en los edictos».
"""
from datetime import date

import dias
import marcado
import sedes
import textos
from sender import edictos
from tests.test_b617_correos import RepoConBaja
from tests.test_integracion import IUE, base  # noqa: F401
from tests.test_sender_edictos import TransporteCorreo, _aviso_correo

QUE_HACER = textos.EDICTOS_CORREO_SI_ES_PARA_VOS
FICHA = "Juzgado Letrado de Ejemplo de 2º Turno\nCalle Inventada 123, Villa Inventada\nTel: 1907"


def _cuerpo(mp, ficha=(FICHA, textos.expediente_del_aviso("1-12345/2025")), **kw):
    llamadas = []

    def ficha_falsa(conn, sid, hoy):
        llamadas.append(sid)
        return ficha
    mp.setattr(edictos, "ficha_del_expediente", ficha_falsa)
    t = TransporteCorreo()
    RepoConBaja.tokens, RepoConBaja.fallos = 0, []
    assert edictos.procesar(None, None, _aviso_correo(**kw), "https://ej.uy", repo=RepoConBaja,
                            transporte_correo=t, remitente="avisos@ej.uy") == "enviado"
    (m,) = t.mandados
    return m.get_content(), llamadas   # `transporte.Mensaje`: la parte de texto, que es la fuente


def test_por_nombre_dice_que_hacer_despues_de_que_es_y_no_lleva_ficha(monkeypatch):
    for kw in (dict(seguimiento_id=9, motivo="nuevo", publicaciones=[1]),          # 14
               dict(seguimiento_id=9, motivo="rastreo", publicaciones=[1133])):    # 15
        cuerpo, llamadas = _cuerpo(monkeypatch, **kw)
        qh = textos.EDICTOS_CORREO_SI_ES_PARA_VOS_NOMBRE   # 23/12/2026: no manda al juzgado sin decir cuál; manda al enlace
        assert cuerpo.count(qh) == 1 and QUE_HACER not in cuerpo, kw
        assert cuerpo.index(textos.EDICTOS_CORREO_QUE_ES) < cuerpo.index(qh) < cuerpo.index(textos.EDICTOS_CORREO_ENLACE)
        assert cuerpo.count(textos.EDICTOS_CORREO_ENCONTRADO_HOMONIMO) == 1, kw
        # R8: el aviso por nombre no pide la ficha de ningún expediente ni lleva juzgado ni número.
        assert llamadas == [] and "Calle Inventada" not in cuerpo and "1-12345/2025" not in cuerpo, kw


def test_expediente_seguido_lleva_que_hacer_y_la_ficha_del_juzgado(monkeypatch):
    cuerpo, llamadas = _cuerpo(monkeypatch, suscripcion_id=5, motivo="nuevo", publicaciones=[1])   # 17
    assert llamadas == [5]
    assert cuerpo.count(QUE_HACER) == 1
    assert cuerpo.index(textos.EDICTOS_CORREO_QUE_ES) < cuerpo.index(QUE_HACER) < cuerpo.index(FICHA.splitlines()[1])
    assert cuerpo.index(FICHA.splitlines()[1]) < cuerpo.index(textos.EDICTOS_CORREO_ENLACE)
    # Con ficha, el número va sin el renglón del juzgado: la ficha ya lo nombra (como el recordatorio).
    assert "Número de expediente: 1-12345/2025" in cuerpo and "Juzgado: " not in cuerpo


def test_expediente_seguido_sin_ficha_sale_igual_con_el_juzgado_en_su_renglon(monkeypatch):
    cuerpo, _ = _cuerpo(monkeypatch, ficha=("", None), suscripcion_id=5, motivo="nuevo", publicaciones=[1])
    assert cuerpo.count(QUE_HACER) == 1
    assert "Juzgado: Juzgado Letrado de Rocha de 2.º Turno" in cuerpo


def test_sin_edicto_no_dice_que_hacer(monkeypatch):
    for kw in (dict(seguimiento_id=9, motivo="tope", publicaciones=[]),
               dict(seguimiento_id=9, motivo="demora", publicaciones=[]),
               dict(seguimiento_id=9, motivo="rastreo", publicaciones=[])):
        cuerpo, llamadas = _cuerpo(monkeypatch, **kw)
        assert QUE_HACER not in cuerpo and llamadas == [], kw


class _ConexionQueFalla:
    def transaction(self):
        raise RuntimeError("la base no contesta")


def test_la_ficha_que_falla_no_frena_el_aviso():
    """La consulta real: si la base falla, ("", None), y `procesar` manda el aviso sin la ficha."""
    assert edictos.ficha_del_expediente(_ConexionQueFalla(), 5, date(2026, 11, 26)) == ("", None)


def test_ficha_del_expediente_con_la_base(base):  # noqa: F811
    """Con la base: de la sede del expediente sale la ficha de la tabla de sedes; sin sede, nada."""
    import juzgados
    from bot import repositorio as bot_repo
    uid = base.execute("insert into usuarios default values returning id").fetchone()[0]
    sus = bot_repo.alta(base, uid, IUE, IUE, None, "si")
    base.execute("update expedientes set sede = null where id = (select expediente_id from suscripciones where id = %s)",
                 (sus["id"],))
    assert edictos.ficha_del_expediente(base, sus["id"], date(2026, 11, 26)) == ("", None)
    base.execute("update expedientes set sede = 'Jdo.Ldo. Ejemplo 2ºT' where id = "
                 "(select expediente_id from suscripciones where id = %s)", (sus["id"],))
    # Sin fila en la tabla de sedes, la ficha no tiene a dónde ir: nada (un dato de contacto que no tenemos no se anuncia).
    base.execute("delete from sedes where clave = %s", (sedes.clave("Jdo.Ldo. Ejemplo 2ºT"),))
    assert edictos.ficha_del_expediente(base, sus["id"], date(2026, 11, 26)) == ("", None)
    carga = base.execute("insert into cargas_sedes (fuente, pdf_sha256, sedes, filas_sha256)"
                         " values ('inventada', 'x', 1, 'y') returning id").fetchone()[0]
    base.execute("insert into sedes (clave, nombre, direccion, localidad, telefono, carga_id) values (%s, %s, %s, %s, %s, %s)",
                 (sedes.clave("Jdo.Ldo. Ejemplo 2ºT"), "Jdo.Ldo. Ejemplo 2ºT", "Calle Inventada 123", "Villa Inventada",
                  "1907 Int. 9901", carga))
    ficha, renglon = edictos.ficha_del_expediente(base, sus["id"], date(2026, 11, 26))
    assert "Calle Inventada 123, Villa Inventada" in ficha and "Tel: 1907" in ficha
    assert ficha == juzgados.bloque_aviso(juzgados.ficha(base, date(2026, 11, 26), sede="Jdo.Ldo. Ejemplo 2ºT"), textos,
                                          "email")
    assert renglon == textos.expediente_del_aviso(IUE) and "Juzgado:" not in renglon


def _mov(fecha, tipo):
    return {"fecha": fecha, "tipo": tipo, "decreto": None}


def test_el_dia_del_casillero_de_edictos_dice_que_es_un_edicto_en_el_correo():
    """El 3 de la galería: un día viejo con una sola oficina, el casillero de edictos, cuya línea es el título."""
    dia = dias.agrupar([_mov(date(2026, 8, 30), "Casillero De Edictos")], "MAS")[0]
    correo = dias.render_mail(dia)
    assert "Entró al casillero de edictos." in correo
    assert " ".join(correo.split()).count(textos.EDICTO_QUE_ES) == 1
    assert "casillero de edictos" in dias.claves_explicadas_en_el_correo(dia)
    # Sin título (lo dice la línea de ubicación), el detalle ya salía debajo de su renglón: no se duplica.
    assert " ".join(dias.render_mail(dia, sin_titulo=True).split()).count(textos.EDICTO_QUE_ES) == 1
    # El bot no escribe esos detalles.
    assert textos.EDICTO_QUE_ES not in marcado.sin_marcas(dias.render_bot(dia))


def test_un_dia_de_una_oficina_sin_detalle_urgente_sale_como_antes():
    dia = dias.agrupar([_mov(date(2026, 8, 31), "Mesa De Giro")], "MAS")[0]
    assert dias.render_mail(dia).splitlines() == [dias.render_mail(dia).splitlines()[0]]
    assert dias.claves_explicadas_en_el_correo(dia) == set()


def test_el_13_y_el_19():
    assert textos.EDICTO_QUE_ES in textos.CUERPO_EDICTOS_YA_ESTABAS
    assert "buscar tu nombre (o el que escribiste) en los edictos" in textos.CUERPO_VERIFICACION_EDICTOS
    assert "buscar nombres" not in textos.CUERPO_VERIFICACION_EDICTOS
