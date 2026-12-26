"""Qué migraciones tiene la base, y qué hace el arranque cuando falta alguna.

B143, 20/09/2026. Los tres que pide el ítem: que toda migración del directorio
tenga su consulta, que con una base a la que le falta una el arranque de prueba
no arranque y diga cuál, y que con todas arranque.
"""

import pathlib
import re

import psycopg
import pytest

import bases
import esquema


def test_toda_migracion_declara_como_se_verifica():
    """Una migración nueva sin consulta pone esto en rojo.

    LAS DOS SALIDAS VALEN Y LA TERCERA NO (14.8): o declara `APLICADA`, o
    declara en `SIN_VERIFICACION` por qué no se puede. Lo que no vale es el
    silencio, porque una ausencia muda y un olvido se leen igual.
    """
    sin_declarar = [n for n in esquema.nombres()
                    if not esquema.consulta(n) and not esquema.sin_verificacion(n)]
    assert not sin_declarar, (
        f"Estas migraciones no dicen cómo se verifica que estén aplicadas: "
        f"{sin_declarar}. Declará `APLICADA` con la consulta que prueba que "
        f"está aplicada, o `SIN_VERIFICACION` con el motivo por el que no se "
        f"puede.")


def test_las_migraciones_salen_del_directorio_y_no_de_una_lista():
    """La lista sale de la fuente (14.5), así que no puede quedar una afuera."""
    en_disco = sorted(p.stem for p in esquema.DIRECTORIO.glob("*.py")
                      if p.stem[:3].isdigit())
    assert esquema.nombres() == en_disco
    assert len(en_disco) >= 13


def test_la_001_dice_por_que_no_se_puede_verificar():
    """No deja nada en el esquema, y eso está escrito donde se lee."""
    assert not esquema.consulta("001_hash_normalizado")
    assert "función pura" in esquema.sin_verificacion("001_hash_normalizado")


# --- contra Postgres ------------------------------------------------------

BASE = bases.propia_de_la_carpeta("esquema")
DSN = f"postgresql:///{BASE}"


@pytest.fixture
def base():
    """Una base de prueba con el esquema entero, que se borra al terminar.

    Se niega a correr contra una que no sea de prueba, con el mismo criterio
    que el resto del proyecto (R6, `bases.es_base_de_prueba`).
    """
    assert bases.es_base_de_prueba(DSN)
    try:
        admin = psycopg.connect("postgresql:///postgres", autocommit=True)
    except psycopg.Error:
        pytest.skip("sin Postgres: no se puede verificar el esquema de verdad")
    with admin:
        admin.execute(f'drop database if exists "{BASE}"')
        admin.execute(f'create database "{BASE}"')
        try:
            with psycopg.connect(DSN) as conn:
                with open("db/schema.sql") as f:
                    conn.execute(f.read())
                conn.commit()
                yield conn
        finally:
            admin.execute(f'drop database if exists "{BASE}"')


def test_con_todas_las_migraciones_arranca(base):
    """El esquema al día trae todo lo que las migraciones dejan."""
    assert esquema.faltan(base) == []
    # La última VERIFICABLE: una migración de datos (la 036) no deja nada en el esquema que `ultima_aplicada` pueda ver.
    assert esquema.ultima_aplicada(base) == [n for n in esquema.nombres() if esquema.consulta(n)][-1]
    assert esquema.revisar(base, DSN) is None


def test_sin_la_columna_de_la_009_el_arranque_de_prueba_no_arranca_y_dice_cual(base):
    """El caso del 19/09/2026: el bot dejó de contestar y el síntoma era el bot.

    Se saca del esquema exactamente lo que deja la 009, que es lo que faltaba
    ese día, y el motivo tiene que nombrarla.
    """
    base.execute("alter table expedientes drop column ultimo_fallo_at")
    base.commit()

    assert esquema.faltan(base) == ["009_ultimo_fallo"]

    motivo = esquema.revisar(base, DSN)
    assert motivo, "con una migración que falta, una base de prueba no arranca"
    assert "009_ultimo_fallo" in motivo


def test_en_produccion_avisa_y_arranca(base, caplog):
    """Ahí las aplica el despliegue, y negarse a arrancar apagaría todo.

    LO QUE NO PUEDE ES PASAR EN SILENCIO: el aviso queda en el log en WARNING.
    """
    base.execute("alter table expedientes drop column ultimo_fallo_at")
    base.commit()

    with caplog.at_level("WARNING"):
        assert esquema.revisar(base, "postgresql:///expe") is None
    assert "009_ultimo_fallo" in caplog.text


def test_cada_consulta_mira_lo_que_su_migracion_deja(base):
    """Que la consulta diga que sí sobre un esquema al día no prueba nada.

    Una consulta que mira la cosa equivocada da verde con el esquema entero
    puesto, que es el caso de todos los días. Lo que la ejerce es la dirección
    negativa: borrado lo que la migración deja, su consulta y NINGUNA OTRA
    tiene que dar que falta.
    """
    borrados = {
        "002_topes_por_hora": "drop table topes_por_hora",
        # Borrar la tabla se lleva la columna de la 010, que vive adentro:
        # ahí faltan las dos, y eso es lo correcto, no un falso positivo.
        "003_sedes": "drop table sedes cascade",
        "004_conversaciones_intentos": "alter table conversaciones drop column intentos",
        "005_historial_cargado": "alter table expedientes drop column historial_cargado_at",
        "006_edictos_avisos": "alter table edictos_avisos drop column publicaciones_leidas",
        "007_bienvenida": "alter table envios drop constraint envios_motivo_check",
        "008_paginas_de_la_coincidencia": "alter table edictos_avisos drop column paginas_desde",
        "009_ultimo_fallo": "alter table expedientes drop column ultimo_fallo_at",
        "010_sedes_suprimidas": "alter table sedes drop column suprimida",
        "011_posicion_en_el_dia": "alter table movimientos drop column ocurrencia",
        "012_aviso_de_demora": "alter table edictos_avisos drop constraint edictos_avisos_demora_check",
        "013_busqueda_sin_seguimiento": "alter table edictos_seguimientos drop column solo_busqueda",
        "014_borrar_desde_el_correo": "alter table tokens drop constraint tokens_tipo_check",
        "016_reenviar_el_enlace": "alter table edictos_avisos drop column reenvios",
        "017_aviso_de_tope":
            "alter table edictos_avisos drop constraint edictos_avisos_motivo_check",
        # La 019 deja dos columnas: alcanza con una para que la consulta de
        # `APLICADA`, que exige las dos, deje de dar verdadero.
        "019_edictos_por_expediente":
            "alter table edictos_avisos drop column suscripcion_id",
        # La 020 deja dos cosas y `APLICADA` exige las dos: alcanza con sacar
        # la columna de `usuarios`.
        "020_varios_nombres_por_cuenta":
            "alter table usuarios drop column edictos_demora_avisada_at",
        "021_busquedas_de_edictos": "drop table edictos_busquedas cascade",
        # La 023 deja tres cosas y `APLICADA` las cuenta: alcanza con
        # devolverle a `iue` el `not null` para que la cuenta baje de 3.
        "023_altas_pendientes_de_edictos":
            "update altas_pendientes set iue = 'x' where iue is null;"
            "alter table altas_pendientes alter column iue set not null",
        # La 024 deja dos columnas y su check, y `APLICADA` pide las tres:
        # LA 022 ES LA ÚNICA QUE BORRA: su `APLICADA` pregunta si la tabla NO
        # está, así que su caso negativo es volver a crearla, que es exactamente
        # lo que hace la 018 —por eso no se borró del repo sino del directorio
        # que el guardia mira—.
        "022_descartar_edictos_iues":
            "create table if not exists edictos_iues (id bigserial primary key, usuario_id bigint not null references usuarios(id) on delete cascade, iue text not null, iue_original text not null)",
        # La 025 deja DOS cosas y `APLICADA` exige las dos: alcanza con
        # devolver el índice sin el motivo nuevo.
        "025_el_mensaje_a_quien_ya_estaba":
            "drop index envios_uno_por_dia_idx; create unique index envios_uno_por_dia_idx on envios (suscripcion_id, destino_id, fecha_lote) where motivo not in ('renovacion', 'bienvenida', 'borrar')",
        # alcanza con sacar una columna, que el `cascade` del check se lleva.
        "024_lineas_de_la_coincidencia":
            "alter table edictos_avisos drop column lineas",
        # LA 027 DEJA CUATRO COSAS Y `APLICADA` LAS EXIGE LAS CUATRO: alcanza
        # con sacar el alias, que se lleva su unique por el `cascade` implícito
        # de la columna. **Son las mismas sentencias con que se revierte en
        # producción**, probadas el 13/10/2026 sobre una copia restaurada de
        # producción con sus datos: las cuatro corren sin perder una fila, que
        # es lo que hace que esta migración no sea irreversible.
        "027_alias_de_cada_nombre_vigilado":
            "alter table edictos_seguimientos drop column alias",
        # LA 028 DEJA CUATRO COSAS —dos funciones calificadas y sus dos
        # `search_path`— y `APLICADA` exige las cuatro: alcanza con sacarle el
        # search_path a una, que es además **la mitad que no se ve leyendo** la
        # función. `reset` y no `set ... to default`: lo deja sin configuración,
        # que es el estado de antes de la migración.
        "028_calificar_el_esquema_en_los_triggers":
            "alter function chequear_tope_suscripciones() reset search_path",
        # LA 026 ES LA SEGUNDA QUE BORRA, como la 022: su `APLICADA` pregunta si
        # la tabla NO está, así que el caso negativo es volver a crearla —que es
        # exactamente la vuelta atrás escrita en su cabecera, la 006 más la 015—.
        # **Y LA 015 SALIÓ DE ESTA LISTA EL 16/10/2026**: su `APLICADA`
        # preguntaba por la columna `intentos` DE ESTA TABLA, así que con la 026
        # aplicada figuraría eternamente como faltante. Se fue a
        # `db/migraciones/espera/`, que es de donde `esquema.nombres()` no la
        # toma, y el repo la conserva porque ahí se lee la regla vieja.
        # Y LA SENTENCIA SALE DE LA MIGRACIÓN, NO DE UNA COPIA ACÁ (14.4): es
        # su `REVERTIR`, la misma que se corre para volver atrás en producción,
        # así que este test ejercita el camino de vuelta de verdad.
        # La 029 deja una tabla: borrarla es lo que su `APLICADA` mira.
        "029_precalculo_pj_de_edictos": "drop table edictos_pj",
        "030_estado_de_las_fuentes_del_pj":
            "drop table pj_episodios; drop table pj_fuentes",
        "031_tokens_de_cuenta": "drop table tokens_cuenta",
        "032_audiencias_del_decreto": "drop table recordatorios_audiencia; drop table audiencias",
        "033_registro_de_ataques": "drop table ataques_pedidos; drop table ataques_conexiones",
        "034_registro_de_busquedas": esquema._modulo("034_registro_de_busquedas").REVERTIR,
        "035_alta_usada": esquema._modulo("035_alta_usada").REVERTIR,
        "037_lenguaje": esquema._modulo("037_lenguaje").REVERTIR,
        "038_bajas_de_nombre": esquema._modulo("038_bajas_de_nombre").REVERTIR,
        "039_actividad_del_dia": esquema._modulo("039_actividad_del_dia").REVERTIR,
        "041_codigos_inicio": esquema._modulo("041_codigos_inicio").REVERTIR,
        "045_confirmar_nombre_cada_anio": esquema._modulo("045_confirmar_nombre_cada_anio").REVERTIR,
        "046_ultima_busqueda_de_un_nombre": esquema._modulo("046_ultima_busqueda_de_un_nombre").REVERTIR,
        "042_edictos_erroneos": esquema._modulo("042_edictos_erroneos").REVERTIR,
        "043_hora_de_los_envios": esquema._modulo("043_hora_de_los_envios").REVERTIR,
        "044_recordatorio_por_destino": esquema._modulo("044_recordatorio_por_destino").REVERTIR,
        "026_descartar_edictos_rastreos_usados":
            esquema._modulo("026_descartar_edictos_rastreos_usados").REVERTIR,
    }
    verificables = [n for n in esquema.nombres() if esquema.consulta(n)]
    assert sorted(borrados) == verificables, (
        "hay una migración verificable sin su caso negativo acá")

    # El `check` de motivos lo reescribieron la 007 y la 014, y las dos lo
    # miran: sin él faltan las dos, que es cierto (B148).
    ARRASTRA = {"003_sedes": ["003_sedes", "010_sedes_suprimidas"],
                # LAS TRES TOCAN EL MISMO `check` de `envios.motivo`, así que
                # devolver el de la 007 se lleva puestas a las dos que vinieron
                # después. No es un problema: es lo que pasa con un `check` que
                # enumera valores, y el mapa existe para decirlo.
                "007_bienvenida": ["007_bienvenida", "014_borrar_desde_el_correo",
                                   "025_el_mensaje_a_quien_ya_estaba"],
                # La 044 le suma una columna a la tabla que deja la 032: sin la
                # tabla falta también la columna (B1291).
                "032_audiencias_del_decreto": ["032_audiencias_del_decreto",
                                               "044_recordatorio_por_destino"]}

    for nombre, sentencia in borrados.items():
        with base.transaction(force_rollback=True):
            base.execute(sentencia)
            assert esquema.faltan(base) == ARRASTRA.get(nombre, [nombre]), (
                f"borrando lo que deja {nombre}, la única que tiene que faltar "
                f"es ella")


def test_el_guardia_no_exige_las_migraciones_que_esperan_una_decision():
    """B269 etapa 2, 01/10/2026, y sale de medirlo.

    `esquema.nombres()` sale del `glob` del directorio, que es lo correcto (14.5:
    una lista a mano deja una afuera). La consecuencia, medida: **una migración
    escrita y SIN APLICAR hace que el banco no arranque** —contra una base de
    prueba `revisar` devuelve motivo— **y que el despliegue siguiente frene**.

    Por eso las que esperan una decisión del responsable viven en
    `db/migraciones/espera/`, que el `glob` no alcanza porque no es recursivo.
    Este test lo sostiene en las dos direcciones: que el subdirectorio no se
    cuele, y que lo que SÍ está en el directorio se siga exigiendo.
    """
    import pathlib
    import esquema
    nombres = esquema.nombres()
    espera = pathlib.Path("db/migraciones/espera")
    assert espera.is_dir(), "falta el lugar de las que esperan una decisión"
    guardadas = sorted(p.stem for p in espera.glob("[0-9][0-9][0-9]_*.py"))
    assert guardadas, "el directorio está vacío: o se movió algo, o sobra"
    for g in guardadas:
        assert g not in nombres, (
            f"{g} está en `espera/` y el guardia la exige igual: el banco no "
            f"va a arrancar hasta que alguien la aplique, y nadie decidió eso")
    # y lo que está en el directorio sí se exige, para que esto no sea una
    # puerta para esconder migraciones
    assert len(nombres) >= 21 and nombres[0].startswith("001_")


# LAS EXENTAS, CON SU MOTIVO, Y UN TEST QUE CIERRA LA LISTA (07/10/2026). Las dos
# declaran una restricción adentro de un `add column if not exists`, y las dos
# YA ESTÁN APLICADAS en producción (el esquema de allá coincide con
# el de `db/schema.sql`, medido el 07/10/2026 con 71 restricciones de cada lado). El daño
# del patrón es sobre una base que ya tiene la columna, y eso no le pasa a una
# migración que corrió una sola vez sobre una base que no la tenía.
EXENTAS_DEL_PATRON = {
    "019_edictos_por_expediente.py":
        "aplicada en producción: la columna no existía y la sentencia corrió entera",
    "020_varios_nombres_por_cuenta.py":
        "aplicada en producción: lo que dejó mal el banco lo repara la 027, que abre "
        "por la clave si falta",
}


def test_ninguna_migracion_declara_una_restriccion_adentro_de_un_add_column():
    """B269 etapa 5, 07/10/2026, y sale de un bug que estuvo vivo once días.

    **`alter table T add column if not exists C ... primary key` no agrega la
    clave cuando la columna ya está: el `if not exists` saltea la sentencia
    ENTERA.** Y no falla: la columna queda bien, nada la necesita, y `APLICADA`
    —que pregunta por otra cosa— dice que la migración está aplicada (14.1).

    LO QUE PASÓ, medido el 07/10/2026: la 020 hacía
    `drop constraint if exists ..._pkey` y después ese `add column`, así que
    **sobre una base creada desde `db/schema.sql` dejaba `edictos_seguimientos`
    sin clave primaria en su PRIMERA corrida**. El banco quedó así; producción
    no, porque allá la columna no existía y la sentencia sí corrió. Lo destapó
    una `references` nueva, que pide un unique del otro lado.

    POR QUÉ ESTO Y NO «CORRÉ LAS MIGRACIONES DOS VECES EN UN TEST»: correrlas
    todas contra una base de verdad cuesta y hay que tener Postgres; esto es una
    propiedad del TEXTO de la migración, se lee en milisegundos y vale para la
    que alguien escriba mañana. **Lo que no cubre, y se dice** (14.3): una
    restricción que se saltea por otro camino —un `do $$` con la guarda mal
    escrita, o un `create index if not exists` sobre una definición que cambió—.
    """
    import ast
    import pathlib
    import re
    patron = re.compile(r"add\s+column\s+if\s+not\s+exists\b.*?"
                        r"\b(primary\s+key|unique|references|check)\b",
                        re.I | re.S)
    miradas = sentencias = 0
    for ruta in sorted(pathlib.Path("db/migraciones").rglob("[0-9][0-9][0-9]_*.py")):
        miradas += 1
        # LAS DOS YA APLICADAS SE EXIMEN POR NOMBRE Y NO SE REESCRIBEN (decisión
        # del responsable, 07/10/2026): una migración que ya corrió en
        # producción es historia, y tocarla no cambia nada allá y sí agrega una
        # versión del texto que nunca se probó contra una base real.
        if ruta.name in EXENTAS_DEL_PATRON:
            continue
        # SE MIRA `SENTENCIAS` Y NO EL TEXTO DEL ARCHIVO, y eso es la lista de
        # lo que pasa en vez de la de lo que se tapa (14.6): lo que puede
        # saltear una restricción es **lo que se ejecuta**. Buscar sobre el
        # texto marcaba el comentario de la 020 que CITA el patrón viejo para
        # explicarlo, que es el caso del catálogo de mutaciones citando su
        # propia ancla (14.3).
        arbol = ast.parse(ruta.read_text())
        for nodo in ast.walk(arbol):
            if not (isinstance(nodo, ast.Assign)
                    and any(getattr(d, "id", None) == "SENTENCIAS" for d in nodo.targets)):
                continue
            for pieza in ast.walk(nodo.value):
                if not (isinstance(pieza, ast.Constant) and isinstance(pieza.value, str)):
                    continue
                sentencias += 1
                hallado = patron.search(pieza.value)
                assert hallado is None, (
                    f"{ruta.name}: «{' '.join(hallado.group(0).split())[:70]}…» — con "
                    f"la columna ya puesta, el `if not exists` saltea la restricción "
                    f"y nada lo dice. Van en dos sentencias, con la guarda en SQL")
    # El recorrido incluye `espera/`: una migración que todavía no se aplicó es
    # justamente donde el bug sobrevive sin que nadie lo vea.
    assert miradas >= 25, f"el recorrido encontró solo {miradas} migraciones"
    # Y QUE DE VERDAD HAYA LEÍDO SENTENCIAS: si el nombre de la lista cambiara,
    # el recorrido de arriba no encontraría ninguna y el test pasaría en verde
    # sin haber mirado nada (14.3, el ámbito que desactiva la regla).
    assert sentencias >= 40, f"solo encontró {sentencias} sentencias que mirar"


def test_la_lista_de_exentas_del_patron_no_crece_sola():
    """Una lista de permitidos sobre una regla de seguridad la desactiva si crece.

    LA LISTA ESTÁ CERRADA EN ESTAS DOS, y agregarle un nombre pone esto en rojo:
    la regla vale para toda migración que alguien escriba de acá en adelante, y
    la única forma legítima de eximir es que ya esté aplicada en producción, que
    es un hecho que se verifica contra el despliegue y no contra el apuro.

    Y CADA EXENTA TIENE QUE SEGUIR TENIENDO EL PATRÓN: una exención sobre un
    archivo que ya no lo tiene es una excepción muerta, y esconde que el
    arreglo ya se hizo.
    """
    import pathlib
    import re
    assert sorted(EXENTAS_DEL_PATRON) == [
        "019_edictos_por_expediente.py", "020_varios_nombres_por_cuenta.py"], (
        "la lista de exentas se cerró el 07/10/2026 con estas dos")
    patron = re.compile(r"add\s+column\s+if\s+not\s+exists\b.*?"
                        r"\b(primary\s+key|unique|references|check)\b",
                        re.I | re.S)
    for nombre, motivo in EXENTAS_DEL_PATRON.items():
        assert motivo.strip(), f"{nombre} se exime sin decir por qué"
        texto = (pathlib.Path("db/migraciones") / nombre).read_text()
        assert patron.search(texto), (
            f"{nombre} ya no tiene el patrón: sacala de la lista, que es una "
            f"excepción muerta")


def test_el_esquema_califica_su_tabla_en_las_funciones():
    """B358, 14/10/2026: una función que referencia su tabla sin calificar
    **impide restaurar un `pg_dump`**, porque `pg_dump` fija `search_path = \'\'`
    desde PG 10. El INSERT de `suscripciones` falla y arrastra a las cuatro
    tablas que la referencian: 6 errores, medido.

    **ERAN DOS Y UNA NUNCA DIO SÍNTOMA**: la de renovaciones solo corre con un
    envío de motivo `renovacion`, y la restauración moría antes de llegar ahí.
    Por eso esto recorre **todas** las funciones del esquema y no las dos que
    hay hoy: la próxima entra con la misma trampa.

    BUSCA EL HECHO Y NO UNA FORMA (14.4): los nombres de tabla **del propio
    esquema** mencionados sin `public.`, en vez de parsear el SQL buscando
    `from`. La primera versión hacía eso y marcó `is distinct from new.id`,
    que es un operador: una verificación que grita por nada se deja de escuchar
    (14.3), y taparlo con una lista de operadores habría sido una lista de lo
    que se oculta en vez de la de lo que pasa (14.6).

    Y MIRA LAS DOS COSAS, porque cada una cubre lo que la otra no (migración
    028): la calificación, y que la función fije su `search_path`, que es lo que
    ataja la referencia nueva que alguien agregue sin calificar.
    """
    texto = (pathlib.Path("db") / "schema.sql").read_text(encoding="utf-8")
    tablas = set(re.findall(r"create table (?:if not exists )?(\w+)", texto))
    assert len(tablas) > 20, f"se encontraron pocas tablas: {len(tablas)}"
    cuerpos = re.findall(
        r"create (?:or replace )?function\s+(\w+)\s*\(.*?language plpgsql(.*?)\$\$;",
        texto, re.S)
    assert cuerpos, "no se encontró ninguna función en el esquema"
    sin_calificar, sin_search_path = [], []
    for nombre, cuerpo in cuerpos:
        cabeza, _, resto = cuerpo.partition("$$")
        if "search_path" not in cabeza:
            sin_search_path.append(nombre)
        for linea_n, linea in enumerate(resto.split("\n"), start=1):
            # Fuera el comentario Y LAS CADENAS: el mensaje de la excepción dice
            # «tope de 3 expedientes activos», y `expedientes` es una tabla pero
            # ahí es texto. Tercer afinado de este test, y los tres por lo mismo:
            # un falso positivo desactiva la regla (14.3).
            limpia = re.sub(r"'[^']*'", "''", linea.split("--")[0])
            for tabla in tablas:
                # Sin `public.` delante y como palabra entera: `suscripciones`
                # no matchea dentro de `chequear_tope_suscripciones`.
                for m in re.finditer(rf"\b{tabla}\b", limpia):
                    if limpia[max(0, m.start() - 7):m.start()].endswith("public."):
                        continue
                    sin_calificar.append(f"{nombre}:{linea_n}: {limpia.strip()[:55]}")
    assert not sin_calificar, (
        "una referencia sin calificar impide restaurar un pg_dump (B358):\n  "
        + "\n  ".join(sin_calificar))
    assert not sin_search_path, (
        "estas funciones no fijan search_path, así que una referencia nueva sin "
        f"calificar vuelve a romper la restauración: {sin_search_path}")


def test_la_027_trae_una_base_sin_clave_al_esquema_de_hoy_y_se_puede_repetir(base):
    """B269 etapa 5, 07/10/2026. **PASÓ A `db/migraciones/` EL 13/10/2026**, con
    el código que la necesita y en el mismo commit, así que ahora el guardia la
    ve y el diccionario de más arriba le exige su reversión. Este sigue siendo
    el único lugar donde algo la ejecuta de verdad contra una base.

    SE ARMA LA BASE «DE ANTES» sacándole al esquema exactamente lo que la 027
    pone —el alias, `seguimiento_id`— **y la clave primaria de
    `edictos_seguimientos`**, que es el estado en que la 020 dejó al banco
    sobre una base creada desde `db/schema.sql`. Sin esa tercera pieza el test
    pasaría con la 027 sin su primera sentencia, y es justo la que hace falta:
    la `references` de `edictos_avisos` pide un unique del otro lado.

    QUÉ EXIGE, en cuatro cosas: que `APLICADA` dé verdadero; que la clave
    vuelva a estar; que el relleno ponga `nombre N` en orden de `id` por cuenta
    y le asigne el nombre a un aviso SOLO donde la cuenta tiene exactamente un
    nombre (con dos, queda nulo, que es inventar menos); y que una segunda
    corrida no cambie nada, que es lo que la hace repetible.
    """
    import importlib.util
    import pathlib
    ruta = pathlib.Path("db/migraciones/027_alias_de_cada_nombre_vigilado.py")
    spec = importlib.util.spec_from_file_location("migracion_027", ruta)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def aplicada():
        return base.execute(m.APLICADA).fetchone()[0]

    def clave():
        return base.execute(
            "select count(*) from pg_constraint where contype = 'p' "
            "and conrelid = 'edictos_seguimientos'::regclass").fetchone()[0]

    # Las dos de la 042 (B1055) cuelgan de esta clave y no existían en la base de antes de la 027.
    base.execute("drop table edictos_descartados")
    base.execute("alter table edictos_avisos drop column seguimiento_id")
    base.execute("alter table edictos_seguimientos drop column alias")
    base.execute("alter table edictos_seguimientos "
                 "drop constraint edictos_seguimientos_pkey")
    base.commit()
    assert not aplicada() and clave() == 0, "la base de antes quedó mal armada"

    def usuario(tg):
        uid = base.execute("insert into usuarios default values returning id"
                           ).fetchone()[0]
        did = base.execute(
            "insert into destinos (usuario_id, tipo, valor) "
            "values (%s, 'telegram', %s) returning id", (uid, tg)).fetchone()[0]
        return uid, did

    def nombre(uid, apellidos):
        base.execute("insert into edictos_seguimientos "
                     "(usuario_id, apellidos, nombres) values (%s, %s, 'x')",
                     (uid, apellidos))

    def aviso(uid, did, suscripcion=None):
        return base.execute(
            "insert into edictos_avisos (usuario_id, destino_id, motivo, "
            "publicaciones, suscripcion_id) values (%s, %s, 'demora', '{}', %s) "
            "returning id", (uid, did, suscripcion)).fetchone()[0]

    una, d_una = usuario("1")
    dos, d_dos = usuario("2")
    nombre(una, "a1")
    nombre(dos, "b1")
    nombre(dos, "b2")
    exp = base.execute("insert into expedientes (iue, iue_original) "
                       "values ('x-1/2099', 'x-1/2099') returning id").fetchone()[0]
    susc = base.execute(
        "insert into suscripciones (usuario_id, expediente_id, alias, optin_texto) "
        "values (%s, %s, 'e', 't') returning id", (una, exp)).fetchone()[0]
    a_una = aviso(una, d_una)
    a_dos = aviso(dos, d_dos)
    a_iue = aviso(una, d_una, suscripcion=susc)
    base.commit()

    def correr():
        for sentencia in m.SENTENCIAS:
            base.execute(sentencia)
        base.commit()

    correr()
    assert aplicada(), "después de correrla, su propia consulta tiene que dar sí"
    assert clave() == 1, "la clave primaria vuelve: la `references` la necesita"

    def estado():
        alias = base.execute(
            "select usuario_id, apellidos, alias from edictos_seguimientos "
            "order by id").fetchall()
        avisos = base.execute(
            "select id, seguimiento_id is not null from edictos_avisos "
            "order by id").fetchall()
        return alias, avisos

    alias, avisos = estado()
    assert alias == [(una, "a1", "nombre 1"), (dos, "b1", "nombre 1"),
                     (dos, "b2", "nombre 2")]
    assert avisos == [(a_una, True), (a_dos, False), (a_iue, False)], (
        "un aviso por nombre toma su nombre solo si la cuenta tiene uno; con "
        "dos queda nulo, y uno por IUE no es de ningún nombre")

    correr()
    assert estado() == (alias, avisos), "una segunda corrida no cambia nada"
    assert clave() == 1
