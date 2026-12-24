"""
El directorio de asesoramiento jurídico gratuito y su vigencia por bloque (B42).

LO QUE ESTOS TESTS CUIDAN es que un nombre viejo no se sirva como fresco y que,
al vencer, **se caiga el bloque y no el recurso**: sin eso la única salida sería
ocultar el directorio entero, que es justo lo que la decisión del responsable
descartó.

Datos inventados enteros (R5).
"""

import pathlib
import json
from datetime import date, timedelta

import politicas
import recursos
from tests.taller_marca import solo_en_el_taller

HOY = date(2026, 9, 28)


def recurso(**cambios):
    base = {
        "id": "defensoria-inventada",
        "oficina": "Defensoría Pública Inventada",
        "direccion": "Calle Inventada 123",
        "telefono": "1907 int. 9999",
        "correos": ["definventada@poderjudicial.gub.uy"],
        "personas": [{"cargo": "Defensor Público", "nombre": "PEREZ ROSSI, Ana"}],
        "fuente_url": "https://ejemplo.invalido/directorio",
        "verificado_en": {"contacto": HOY.isoformat(), "personas": HOY.isoformat()},
    }
    return {**base, **cambios}


def _hace(dias):
    return (HOY - timedelta(days=dias)).isoformat()


# --- las dos fechas, que es el centro del módulo -------------------------------

def test_los_dos_bloques_vencen_por_separado():
    """CON UNA SOLA FECHA, O EXPIRA TODO O NO EXPIRA NADA, y el diseño pide lo
    contrario: un refresco que confirma la dirección y no mira los nombres deja
    la oficina fresca y las personas vencidas."""
    r = recurso(verificado_en={
        "contacto": _hace(politicas.DIAS_VIGENCIA_CONTACTO_RECURSO - 1),
        "personas": _hace(politicas.DIAS_VIGENCIA_PERSONAS_RECURSO + 1)})
    assert recursos.vigente(r, recursos.CONTACTO, HOY)
    assert not recursos.vigente(r, recursos.PERSONAS, HOY)


def test_el_periodo_de_personas_es_mas_corto_que_el_de_contacto():
    """Si fueran iguales, las dos fechas no servirían para nada: lo que las
    justifica es que las cosas envejecen distinto."""
    assert (politicas.DIAS_VIGENCIA_PERSONAS_RECURSO
            < politicas.DIAS_VIGENCIA_CONTACTO_RECURSO)


def test_el_borde_del_vencimiento_va_incluido():
    """Justo el día del tope todavía se muestra: un `<` dejaría un día sin
    decidir, y el lado que importa es no ocultar algo que sigue siendo válido."""
    r = recurso(verificado_en={
        "personas": _hace(politicas.DIAS_VIGENCIA_PERSONAS_RECURSO)})
    assert recursos.vigente(r, recursos.PERSONAS, HOY)
    r = recurso(verificado_en={
        "personas": _hace(politicas.DIAS_VIGENCIA_PERSONAS_RECURSO + 1)})
    assert not recursos.vigente(r, recursos.PERSONAS, HOY)


# --- `null` no es lo mismo que vencido ----------------------------------------

def test_sin_fecha_nuestra_el_bloque_se_muestra():
    """LA FECHA EXISTE SOLO CUANDO ALGUIEN NUESTRO COMPROBÓ (decisión del
    responsable), y ocultar lo no verificado dejaría el directorio vacío el día
    que se publica. Se muestra con su fuente al lado."""
    r = recurso(verificado_en=None)
    assert recursos.vigente(r, recursos.CONTACTO, HOY)
    assert recursos.vigente(r, recursos.PERSONAS, HOY)
    assert recursos.para_mostrar(r, HOY) == r


def test_una_fecha_que_no_se_puede_leer_cuenta_como_vencida():
    """`null` es un estado válido y una fecha rota es un error: son dos cosas
    distintas, y el lado seguro de la segunda es no mostrar el bloque."""
    r = recurso(verificado_en={"personas": "ayer a la tarde"})
    assert not recursos.vigente(r, recursos.PERSONAS, HOY)


def test_sin_verificar_se_cuenta_y_no_alerta():
    """NO ES UNA ALERTA, ES UN NÚMERO: si no baja nunca, la re-verificación no
    está corriendo (14.1, medir el efecto y no la actividad)."""
    sin = recurso(verificado_en=None)
    con = recurso()
    assert recursos.sin_verificar([sin, con]) == {"contacto": 1, "personas": 1}
    assert recursos.por_vencer([sin], HOY) == [], "sin fecha no vence"


# --- al vencer se cae el bloque, no el recurso --------------------------------

def test_vencidas_las_personas_queda_la_oficina():
    """LO ESTABLE ES LA OFICINA. Nunca la página entera, y nunca un nombre viejo
    servido como fresco."""
    r = recurso(verificado_en={
        "contacto": HOY.isoformat(),
        "personas": _hace(politicas.DIAS_VIGENCIA_PERSONAS_RECURSO + 1)})
    visible = recursos.para_mostrar(r, HOY)
    assert "personas" not in visible
    assert visible["direccion"] and visible["telefono"] and visible["oficina"]
    assert visible["bloques_vencidos"] == [recursos.PERSONAS]


def test_vencido_el_contacto_se_cae_la_direccion_y_el_telefono():
    r = recurso(verificado_en={
        "contacto": _hace(politicas.DIAS_VIGENCIA_CONTACTO_RECURSO + 1),
        "personas": HOY.isoformat()})
    visible = recursos.para_mostrar(r, HOY)
    assert "direccion" not in visible and "telefono" not in visible
    assert visible["personas"], "las personas siguen"
    assert visible["oficina"], "el nombre queda: es lo que se nombra"


def test_con_los_dos_bloques_vencidos_el_recurso_no_se_muestra():
    """Un nombre de oficina solo no le sirve a nadie, y ocuparía lugar como si
    fuera un lugar al que se puede ir."""
    r = recurso(verificado_en={"contacto": _hace(9999), "personas": _hace(9999)})
    assert recursos.para_mostrar(r, HOY) is None


def test_un_bloque_vacio_no_vence():
    """Un recurso sin personas —los servicios estatales por materia no las
    tienen— no puede quedar «con el bloque de personas vencido»: no hay bloque."""
    r = recurso(personas=[], verificado_en={"contacto": HOY.isoformat(),
                                            "personas": _hace(9999)})
    visible = recursos.para_mostrar(r, HOY)
    assert visible["oficina"] and visible["direccion"]
    # LA ASERCIÓN QUE DE VERDAD LO EJERCE, y faltaba: sin el chequeo, el recurso
    # sale diciendo que se le venció un bloque que nunca tuvo. Lo agarró la
    # mutación, no la lectura: las otras dos aserciones pasan igual con el bug
    # puesto, porque `por_vencer` tiene su propio chequeo y la oficina queda.
    assert "personas" not in visible.get("bloques_vencidos", [])
    assert recursos.por_vencer([r], HOY) == []


# --- el aviso -----------------------------------------------------------------

def test_avisa_antes_de_vencer_y_sigue_avisando_despues():
    """EL AVISO SALE TODOS LOS DÍAS desde que entra en la ventana: un mail que se
    puede perder no es una alerta, es una casualidad (`calendario.DIAS_DE_AVISO`).
    Y los días van negativos cuando ya venció, para que el resumen diga las dos
    cosas con una línea."""
    falta = politicas.DIAS_VIGENCIA_PERSONAS_RECURSO - politicas.DIAS_AVISO_VIGENCIA_RECURSO
    todavia_no = recurso(id="lejos", personas=recurso()["personas"],
                         verificado_en={"personas": _hace(falta - 1)})
    entrando = recurso(id="entrando", verificado_en={"personas": _hace(falta)})
    vencido = recurso(id="vencido", verificado_en={
        "personas": _hace(politicas.DIAS_VIGENCIA_PERSONAS_RECURSO + 5)})
    avisos = recursos.por_vencer([todavia_no, entrando, vencido], HOY)
    ids = [x[0] for x in avisos]
    assert "lejos" not in ids
    assert ids == ["vencido", "entrando"], "primero el que lleva más tiempo vencido"
    assert dict((i, d) for i, _, d in avisos)["vencido"] == -5


# --- la carga -----------------------------------------------------------------

def test_sin_archivo_no_hay_directorio_y_no_revienta(tmp_path):
    """Mientras no exista, lo que corresponde es no mostrarlo: un error acá
    tiraría la página del expediente, que no tiene nada que ver."""
    assert recursos.cargar(tmp_path / "no-existe.json") is None


def test_un_json_roto_tampoco_revienta(tmp_path):
    roto = tmp_path / "roto.json"
    roto.write_text("{esto no es json", encoding="utf-8")
    assert recursos.cargar(roto) is None


def test_se_leen_los_recursos_del_archivo(tmp_path):
    archivo = tmp_path / "recursos_legales.json"
    archivo.write_text(json.dumps({"recursos": [recurso()]}), encoding="utf-8")
    leidos = recursos.cargar(archivo)
    assert len(leidos) == 1 and leidos[0]["id"] == "defensoria-inventada"


def test_los_campos_de_cada_bloque_estan_declarados():
    """LOS CAMPOS QUE SE CAEN SON UNA LISTA DECLARADA, no una deducción: un campo
    de contacto que no esté acá seguiría mostrándose vencido, que es la falla
    silenciosa que este módulo existe para evitar.

    LO QUE ESTE TEST NO PUEDE: saber si un campo NUEVO del directorio es de
    contacto. Eso se mira al agregarlo, y por eso la lista está escrita al lado
    de su motivo (14.5, una lista a mano no tiene verificación).
    """
    todos = [c for b in recursos.BLOQUES for c in recursos.CAMPOS[b]]
    assert len(todos) == len(set(todos)), "un campo en los dos bloques no se sabe cuál lo tapa"
    assert recursos.CAMPOS[recursos.PERSONAS] == ("personas",)


# --- el archivo publicado (B42, 01/10/2026) --------------------------------

PUBLICADO = pathlib.Path(__file__).resolve().parent.parent / "datos" / "recursos_legales.json"


def test_el_directorio_publicado_lo_carga_el_mismo_lector_que_lo_usa():
    """Lo armó `scripts/publicar_recursos.py` desde el semilla de `local/`, y
    lo que se publica tiene que poder cargarse con el lector de producción."""
    assert PUBLICADO.exists(), "falta el directorio que publica el pie"
    cargados = recursos.cargar(PUBLICADO)
    assert cargados and len(cargados) >= 16
    # y lo que el resumen llama todos los días no puede reventar
    recursos.por_vencer(cargados)


def test_el_publicado_tiene_verificado_en_POR_BLOQUE_y_sin_fechas_inventadas():
    """LA REGLA DEL RESPONSABLE: «fechas de verificación solo donde alguien
    nuestro verificó».

    El semilla trae una sola fecha para todo el recurso —la del agente que lo
    armó leyendo las fuentes, y su propio `_meta` dice que hay que
    re-verificar—, así que **no es una comprobación nuestra y no se copia**. Una
    fecha dice hasta cuándo alguien VERIFICÓ, no hasta cuándo nos gustaría que
    valiera (sección 3, el corolario de R5).

    Y `null` no es un hueco: el bloque se muestra, y la línea del resumen
    cuenta los que no tienen fecha nuestra, que es el número que si no baja dice
    que la re-verificación no corre.
    """
    cargados = recursos.cargar(PUBLICADO)
    for r in cargados:
        ve = r.get("verificado_en")
        assert isinstance(ve, dict), f"{r.get('id')}: `verificado_en` no es por bloque"
        assert set(ve) == set(recursos.BLOQUES), f"{r.get('id')}: bloques raros: {sorted(ve)}"
        for bloque, fecha in ve.items():
            assert fecha is None, (
                f"{r.get('id')}/{bloque} trae la fecha {fecha!r}: ninguna "
                f"verificación nuestra la sostiene todavía")


def test_el_publicado_conserva_de_donde_sale_cada_recurso():
    """`fuente_url` es lo único que hace posible re-verificar: sin eso, la
    fecha de vigencia no tiene a dónde ir a mirar."""
    cargados = recursos.cargar(PUBLICADO)
    sin_fuente = [r.get("id") for r in cargados if not r.get("fuente_url")]
    assert not sin_fuente, f"recursos sin fuente para re-verificar: {sin_fuente}"


def test_el_publicado_no_trae_una_sola_iue_ni_un_nombre_de_persona():
    """LO QUE ACOTA LA EXCEPCIÓN DE R5, y es el motivo por el que ese archivo
    puede entrar al repo siendo un `.json`.

    El escaneo frena todo archivo de datos, y ampliar su lista es la puerta que
    desactiva un test de R5 sin que se note (14.3). Lo que sostiene la
    excepción no es la línea de `verificar.py`: es esto.

    LAS TRES FORMAS: ninguna IUE, ningún nombre con la forma de una carátula, y
    ningún correo cuya parte local parezca de una persona —un correo pertenece a
    una oficina **solo si su parte local lo dice**, nunca porque el dominio sea
    institucional (14.6)—.
    """
    import json
    import re
    crudo = PUBLICADO.read_text(encoding="utf-8")

    assert not re.search(r"\b\d{1,4}\s*-\s*\d{1,6}\s*/\s*\d{4}\b", crudo), (
        "el directorio trae algo con forma de IUE")

    # LAS PERSONAS ENTRARON EL 02/10/2026 (B42), Y ESTE TEST NO SE AFLOJA: SE
    # ACOTA LO NUEVO (14.3, «ampliar la lista de permitidos desactiva un test de
    # seguridad sin que se note»). La decisión del responsable del 28/09 publica
    # el directorio completo, personas incluidas, porque **son funcionarios en
    # ejercicio publicados por la fuente oficial para ser contactados**. Lo que
    # este test protege es otra cosa: que no entre el nombre de una PARTE de un
    # juicio. Así que lo nuevo entra con una aserción que lo acota —**cada
    # persona tiene un CARGO de la oficina**, y un nombre de una carátula no
    # puede traer uno— y la forma de carátula se sigue prohibiendo en TODO LO
    # DEMÁS del archivo.
    personas = [p for r in json.loads(crudo)["recursos"]
                for p in (r.get("personas") or [])]
    assert not personas, ("el directorio lleva nombres de personas: desde el 12/11/2026 se sirve y se publica sin ellos "
                          "(son datos de terceros; la copia completa está en `local/recursos_legales_con_personas.json`)")
    # LOS CARGOS CONCRETOS QUE TRAE LA FUENTE, REVISADOS UNO POR UNO, y no un
    # prefijo que suene a oficina: es el mismo criterio que la lista de correos
    # de abajo, y por el mismo motivo —un cargo nuevo frena el test y alguien lo
    # mira, en vez de entrar porque empieza con la letra correcta—.
    CARGOS_REVISADOS = {
        "Defensor Público del Int.",            # defensor de un departamento
        "Defensor Público de la Cap.",          # defensor de Montevideo
        "Defensor Público del Int. Proc.",      # con procuración
        "Director de Defensoría",               # dirige la oficina
        "Director Nacional de Defensorias Públi",   # DINADEF, cortado en la fuente
        "Secretario II Abogado de Def. Públicas",   # el escalafón de la oficina
    }
    sin_cargo = [p for p in personas
                 if str(p.get("cargo") or "") not in CARGOS_REVISADOS]
    assert not sin_cargo, (
        f"{len(sin_cargo)} personas con un cargo sin revisar: "
        f"{sorted({str(p.get('cargo')) for p in sin_cargo})}. Lo que autoriza "
        f"publicar un nombre acá es que sea un funcionario en ejercicio que la "
        f"fuente publica para ser contactado; miralo y, si es una función de la "
        f"oficina, agregalo arriba con su motivo al lado")

    # Y LA FORMA DE CARÁTULA, EN TODO LO QUE NO ES EL NOMBRE DE UN FUNCIONARIO:
    # «APELLIDO APELLIDO, Nombre», que es cómo escribe el Poder Judicial a las
    # personas de un expediente.
    sin_personas = json.loads(crudo)
    for r in sin_personas["recursos"]:
        r.pop("personas", None)
    caratulas = re.findall(
        r"[A-ZÁÉÍÓÚÑ]{3,}\s+[A-ZÁÉÍÓÚÑ]{3,},\s*[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+",
        json.dumps(sin_personas, ensure_ascii=False))
    assert not caratulas, f"forma de carátula en el directorio: {caratulas[:3]}"

    # Y LOS CORREOS: la lista es de las partes locales QUE HAY, revisadas una
    # por una, y no de palabras que suenen a oficina. La primera versión de este
    # test usaba una lista de palabras —«info», «consulta», «secretaria»…— y
    # marcó tres que son de oficina (`dinadef`, la Dirección Nacional de Defensa
    # Pública; `denuncias`; `agenda14`): **una lista de palabras envejece con
    # cada correo nuevo y entrena a ignorar el test** (14.3, la verificación que
    # grita por nada). Con las concretas, un correo nuevo frena el test y alguien
    # lo mira, que es el mismo criterio que la coincidencia por estructura de
    # `cargar_sedes.py`.
    DE_OFICINA_REVISADAS = {
        "agenda14",            # agendar, con el número del servicio
        "consultoriojuridico", # la función
        "defensoria",          # el organismo
        "defpublicatrabajo",   # Defensoría Pública de Trabajo
        "denuncias",           # la función
        "dinadef",             # Dirección Nacional de Defensa Pública
    }
    # LOS 57 QUE ENTRARON CON LAS OFICINAS (B42, 02/10/2026) SE REVISARON EN
    # GRUPO, Y SE DICE POR QUÉ: son **el mismo patrón repetido por lugar**
    # —`def<ciudad>`, `centrodemediacion<ciudad>`— así que listarlos uno por uno
    # no agrega ninguna revisión: agrega 57 líneas que nadie va a releer. Lo que
    # los acota es el prefijo, que nombra la oficina, y **lo que no lo tenga
    # sigue cayendo en la lista de arriba y frena el test**: `secdorismorales@`
    # no empieza con ninguno de éstos, que es exactamente el caso que esta
    # regla existe para agarrar (14.6).
    DE_OFICINA_POR_PREFIJO = re.compile(
        r"^(def|dinadef|defensoria|centrodemediacion|centromediacion"
        r"|c_mediacion|contactomediacion|int_def)", re.I)
    locales = {m.lower() for m in re.findall(r"([A-Za-z0-9._%-]+)@", crudo)}
    nuevas = {l for l in locales - DE_OFICINA_REVISADAS
              if not DE_OFICINA_POR_PREFIJO.match(l)}
    assert not nuevas, (
        f"partes locales de correo sin revisar: {sorted(nuevas)}. Un correo es "
        f"de una oficina solo si su parte local lo dice, nunca porque el "
        f"dominio sea institucional (14.6). Miralas una por una y, si nombran "
        f"una función, agregalas acá con su motivo al lado")


def test_una_forma_inesperada_de_verificado_en_no_revienta():
    """El contrato de este módulo es el del calendario vencido: no mostrar,
    nunca reventar, porque un error acá tiraría la página del expediente.

    EL CASO ES REAL Y SE MIDIÓ (01/10/2026): el directorio semilla trae
    `verificado_en` como **una cadena** y acá se hacía `.get(bloque)` sobre eso,
    o sea `AttributeError`. **`por_vencer` lo llama el resumen diario**, así que
    un archivo publicado con la forma vieja tiraba el resumen.

    Y LO QUE SE DEVUELVE ES `None` Y NO UNA FECHA: una forma que no entendemos
    es como si nadie hubiera verificado, que es el lado seguro.
    """
    for crudo in ("2026-09-27", 20260927, ["2026-09-27"], True):
        recurso = {"id": "x", "direccion": "Calle Inventada 123",
                   "verificado_en": crudo}
        assert recursos.vigente(recurso, recursos.CONTACTO) is True
        assert recursos.por_vencer([recurso]) == []


def test_el_publicador_no_copia_las_fechas_del_semilla():
    """LA OTRA MITAD, y faltaba (01/10/2026, lo encontró el harness).

    `test_el_publicado_tiene_verificado_en_POR_BLOQUE_y_sin_fechas_inventadas`
    mira **el archivo ya escrito**, así que una mutación sobre el publicador no
    lo pone rojo: son dos afirmaciones distintas —que lo publicado está bien, y
    que el generador no inventa— y la segunda no la ejercía nadie.

    SE EJERCE CON UN SEMILLA DE JUGUETE, no con el de `local/`: lo que se prueba
    es la conversión, y un test que dependa de un archivo de afuera prueba ese
    archivo.
    """
    import sys
    sys.path.insert(0, str(PUBLICADO.parent.parent))
    from scripts import publicar_recursos

    semilla = {"recursos": [
        {"id": "uno", "direccion": "Calle Inventada 123",
         "verificado_en": "2026-09-27", "fuente_url": "https://ejemplo.uy"},
        {"id": "dos", "verificado_en": {"contacto": "2026-09-27", "personas": None},
         "fuente_url": "https://ejemplo.uy"},
    ]}
    datos, cuantos, descartadas = publicar_recursos.convertir(semilla)
    assert cuantos == 2
    assert descartadas == 1, "no contó la fecha del semilla que dejó afuera"
    for r in datos["recursos"]:
        assert r["verificado_en"] == {"contacto": None, "personas": None}, (
            f"{r['id']}: el publicador copió una fecha que nadie nuestro "
            f"verificó")
        # y lo demás del recurso no se toca
        assert r.get("fuente_url"), "se perdió de dónde sale el recurso"


# --- B42: el directorio que se publica de verdad (02/10/2026) -----------------

def _ficha(titulo, dep="Artigas", correo=None, **extra):
    f = {"titulo": titulo, "departamento": dep, "localidad": dep,
         "direccion": "Calle Inventada 123", "telefono": "1907 interno 8821",
         "correo_electronico": [correo] if correo else []}
    f.update(extra)
    return f


def _oficina(nombre, lugar="Artigas", correo=None, personas=("Cargo: QUIEN SEA",)):
    return {"oficina": nombre, "lugar": lugar, "direccion": "Otra Calle 456",
            "telefono": "1907 Int. 9999",
            "correos": [correo] if correo else [], "personas": list(personas)}


def test_la_guia_manda_en_el_contacto_y_de_ADEPU_entran_las_personas():
    """B42, 02/10/2026: lo publicado era el semilla —16 entradas con 0 teléfonos,
    0 correos y 0 personas—, o sea la cáscara.

    LA GUÍA VA DE BASE Y ADEPU COMPLETA, y no al revés: la guía es del Poder
    Judicial, se bajó el 19/09/2026 y sus 42 defensorías tienen correo, teléfono
    y dirección; el PDF de ADEPU es de **abril de 2025** y lo único que tiene y
    la guía no son **las personas**. Es la forma de `completar_sedes.py`: se
    llena el campo vacío, no se pisa nada.
    """
    from scripts import publicar_recursos as pr
    ofs, apareadas = pr.defensorias(
        [_oficina("Defensoría Pública de Artigas", correo="defartigas@poderjudicial.gub.uy",
                  personas=["Defensor: INVENTADO, Ana"])],
        [_ficha("Defensoría Pública de Artigas", correo="defartigas@poderjudicial.gub.uy")])
    assert apareadas == 1 and len(ofs) == 1
    assert ofs[0]["direccion"] == "Calle Inventada 123", "el contacto sale de la guía"
    assert ofs[0]["personas"] == ["Defensor: INVENTADO, Ana"], "las personas, de ADEPU"
    assert ofs[0]["fuente_url"] == pr.FUENTE_GUIA


def test_una_oficina_que_la_guia_no_lista_entra_igual_con_su_fuente():
    """DINADEF y las especializadas de la capital no están en la guía como ficha
    propia. Dejarlas afuera sería publicar menos de lo que sabemos."""
    from scripts import publicar_recursos as pr
    ofs, apareadas = pr.defensorias([_oficina("DINADEF", lugar="Montevideo")], [])
    assert apareadas == 0 and len(ofs) == 1
    assert ofs[0]["nombre"] == "DINADEF" and ofs[0]["fuente_url"] == pr.FUENTE_ADEPU


def test_dos_oficinas_no_pueden_compartir_el_id():
    """UN ID REPETIDO NO FALLA, PISA: las dos se leen como una y la otra
    desaparece del directorio sin que nada lo diga (14.1)."""
    from scripts import publicar_recursos as pr
    salida = pr.sin_repetidos([{"id": "x", "nombre": "A"}, {"id": "x", "nombre": "B"},
                               {"id": "x", "nombre": "C"}])
    assert [o["id"] for o in salida] == ["x", "x-2", "x-3"]
    assert [o["nombre"] for o in salida] == ["A", "B", "C"], "no se perdió ninguna"


def test_las_oficinas_van_despues_de_los_servicios_y_el_paraguas_pierde_sus_sedes():
    """El orden no es cosmético: lo primero que alguien necesita leer es qué es
    cada servicio y quién puede usarlo, y recién después a dónde ir.

    Y `sedes_montevideo` se cae del paraguas cuando entran las oficinas: son las
    mismas de la capital escritas en otra forma, y el mismo hecho en dos lugares
    diverge solo (14.4).
    """
    from scripts import publicar_recursos as pr
    semilla = {"recursos": [
        {"id": "defensoria-publica", "nombre": "Defensoría Pública",
         "sedes_montevideo": [{"materia": "civil", "direccion": "25 de Mayo 521"}],
         "requisitos": "ingresos de hasta 5 BPC"},
        {"id": "otro-servicio", "nombre": "Otro"}]}
    oficina = {"id": "defensoria-publica-de-artigas", "nombre": "Defensoría de Artigas"}
    datos, cuantos, _ = pr.convertir(semilla, [oficina])
    ids = [r["id"] for r in datos["recursos"]]
    assert ids == ["defensoria-publica", "otro-servicio", "defensoria-publica-de-artigas"]
    paraguas = datos["recursos"][0]
    assert "sedes_montevideo" not in paraguas
    assert paraguas["requisitos"] == "ingresos de hasta 5 BPC", "lo demás no se toca"
    # y sin oficinas no se le saca nada a nadie
    sin, _, _ = pr.convertir(semilla)
    assert "sedes_montevideo" in sin["recursos"][0]


def test_el_directorio_publicado_tiene_contacto_de_verdad_y_ninguna_persona():
    """LA DIRECCIÓN QUE IMPORTA, sobre el archivo que se publica: un directorio con teléfonos y correos de las oficinas, y sin los nombres de
    las personas que atienden. Si esto vuelve a dar cero, volvió la cáscara."""
    import recursos as mod
    rs = mod.cargar(PUBLICADO)
    assert rs and len(rs) > 60, f"el directorio tiene {len(rs) if rs else 0} entradas"
    assert sum(1 for r in rs if r.get("telefono")) > 50
    assert sum(1 for r in rs if r.get("correos")) > 50
    assert not any(r.get("personas") for r in rs)
    cuenta = mod.sin_verificar(rs)
    assert cuenta["contacto"] > 50, cuenta


def test_los_centros_de_mediacion_dicen_lo_que_hacen_y_no_representacion_en_juicio():
    """B1239: «b1239 ok». Los 19 centros
    de mediación decían «asesoramiento y representación en juicio», que es lo de
    las defensorías: una persona podía ir a un centro de mediación a buscar quien
    la defienda. Dicen lo de la ficha resumen, sacada de la página del organismo.

    Lee el JSON publicado y el publicador: si el publicador volviera a escribir el
    texto viejo, la próxima publicación lo traería de vuelta sin que nada falle.
    """
    from scripts import publicar_recursos as pr
    mediacion = "mediación, información, asesoramiento y derivación"
    defensa = "asesoramiento y representación en juicio"
    rs = json.loads(PUBLICADO.read_text(encoding="utf-8"))["recursos"]
    centros = [r for r in rs if r["id"].startswith("centro-de-mediacion-")]
    assert len(centros) == 19
    assert [r["id"] for r in centros if r["servicio"] != mediacion] == []
    resumen = next(r for r in rs if r["id"] == "pj-centros-mediacion")
    assert resumen["servicio"] == mediacion, "la ficha resumen y los centros dicen lo mismo"
    defensorias = [r for r in rs if r["id"].startswith("defensoria-publica-de-")]
    assert defensorias
    assert [r["id"] for r in defensorias if r["servicio"] != defensa] == [], "las defensorías no cambian"

    generados = pr.centros_de_mediacion([_ficha("Centro de Mediación Inventado")])
    assert [g["servicio"] for g in generados] == [mediacion]
    ofs, _ = pr.defensorias([], [_ficha("Defensoría Pública de Artigas")])
    assert [o["servicio"] for o in ofs] == [defensa]


# --- Los nombres de los defensores: datos aparte, que la web muestra y la exportación no lleva ---------------------------

@solo_en_el_taller   # el archivo de nombres no se publica: en un clon no existe
def test_con_el_archivo_de_personas_la_defensoria_muestra_los_nombres():
    """La web de producción sigue mostrando a quienes atienden: el código publicado es el que corre, y los nombres son datos."""
    rs = recursos.cargar()
    con = [r for r in rs if r.get("personas")]
    assert len(con) > 30, len(con)
    assert all(p.get("nombre") and p.get("cargo") for r in con for p in r["personas"])
    r = next(r for r in con if r["id"] == "defensoria-publica-de-artigas")
    r = dict(r, verificado_en={"contacto": None, "personas": None})
    assert recursos.para_mostrar(r)["personas"], "sin fecha nuestra se muestra, y con los nombres"


def test_sin_el_archivo_de_personas_no_falla_y_no_hay_nombres(tmp_path):
    """Un clon del repo público no tiene el archivo: la defensoría sale sin nombres, sin error."""
    rs = recursos.cargar(PUBLICADO, ruta_personas=tmp_path / "no-existe.json")
    assert rs and not any(r.get("personas") for r in rs)
    roto = tmp_path / "roto.json"
    roto.write_text("{no es json", encoding="utf-8")
    assert not any(r.get("personas") for r in recursos.cargar(PUBLICADO, ruta_personas=roto))


@solo_en_el_taller   # el exportador no se publica
def test_el_archivo_de_personas_no_sale_en_la_exportacion():
    import sys
    sys.path.insert(0, str(PUBLICADO.parents[1] / "scripts"))
    import exportar_publico
    nombre = recursos.ARCHIVO_PERSONAS.relative_to(PUBLICADO.parents[1]).as_posix()
    assert nombre not in exportar_publico.leer_permitidos()
    assert not any(p.startswith("datos/defensorias") for p in exportar_publico.leer_permitidos())
