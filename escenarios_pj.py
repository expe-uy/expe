"""Los escenarios del Poder Judicial inventado (`pj_inventado.py`). Inventados enteros (R5): IUE con año 2099, nombres,
sede y textos que no son de nadie. Van en un módulo y no en `.json` porque el escaneo de R5 frena todo archivo de datos.

Cada escenario: la IUE, la carátula, la sede, sus PASOS (el 0 es lo que se ve al darlo de alta; cada uno siguiente suma
movimientos, con `python3 pj_inventado.py avanzar <nombre>`), el texto de cada resolución por su número y, si hace falta,
`estados`: lo que contesta el Poder Judicial en cada paso en vez de los datos (None es contestarlos). Las marcas de
fecha ({barra-1d}, {larga+8d}, {hora+65m}) se llenan relativas al momento en que el escenario llegó a ese paso.
"""

SEDE = "Juzgado Letrado de Primera Instancia Inventado de 1er Turno"
# Lo que la tabla de sedes del banco trae de SEDE, inventado entero. Sin una fila, la caja de la audiencia nombra el
# juzgado y no da la dirección, y el recorrido del banco no puede ver lo que vería una persona con un juzgado real.
SEDE_DATOS = {"direccion": "Calle Inventada 123", "localidad": "Villa Inventada", "telefono": "1907 Int. 9901",
              "mail": "jinventado@poderjudicial.gub.uy", "tipo_juzgado": "Juzgado Letrado de Primera Instancia"}
CARATULA = "INVENTADA EJEMPLO, ANA C/ PRUEBA MODELO, LUIS - DAÑOS Y PERJUICIOS"

# El primer movimiento es un tipo real que tiene explicación: con uno inventado, el banco mostraría «Todavía no tenemos
# la explicación de esta oficina», que no es lo que ve una persona.
_INICIO = [{"fecha": "{barra-20d}", "tipo": "Mesa De Entrada", "decreto": ""},
           {"fecha": "{barra-15d}", "tipo": "Decreto", "decreto": "9001/2099"}]
_TEXTO_INICIO = "Montevideo, {larga-15d}. Téngase por presentada la demanda. Confiérese traslado por el término legal."

ESCENARIOS = {
    "quieto": {
        "iue": "1-10001/2099", "descripcion": "un expediente quieto: no se mueve nunca",
        "pasos": [_INICIO],
        "decretos": {"9001/2099": _TEXTO_INICIO},
    },
    "movimiento_nuevo": {
        "iue": "1-10002/2099", "descripcion": "al avanzar, una resolución nueva sin audiencia",
        "pasos": [_INICIO, [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9002/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9002/2099": "Montevideo, {larga+0d}. Agréguese el escrito presentado y téngase presente."},
    },
    "audiencia": {
        "iue": "1-10003/2099", "descripcion": "al avanzar, una resolución que cita a audiencia dentro de 8 días a las 10.30",
        "pasos": [_INICIO, [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9003/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9003/2099": "Montevideo, {larga+0d}. Señálase audiencia preliminar para el día {larga+8d} a la "
                                  "hora 10.30, a la que deberán comparecer las partes personalmente."},
    },
    "audiencia_prorrogada": {
        "iue": "1-10004/2099", "descripcion": "paso 1 cita a audiencia; paso 2 la prorroga a una nueva fecha",
        "pasos": [_INICIO,
                  [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9004/2099"}],
                  [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9005/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9004/2099": "Montevideo, {larga+0d}. Señálase audiencia preliminar para el día {larga+8d} a la "
                                  "hora 10.30.",
                     "9005/2099": "Montevideo, {larga+0d}. Atento a lo solicitado, prorrógase la audiencia y fíjase "
                                  "nueva fecha para el día {larga+15d} a la hora 11.00."},
    },
    "dos_fechas": {
        "iue": "1-10005/2099", "descripcion": "al avanzar, una resolución con dos fechas: no se ofrece nada",
        "pasos": [_INICIO, [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9006/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9006/2099": "Montevideo, {larga+0d}. Señálase audiencia para el día {larga+8d} a la hora 10.30, "
                                  "o en su defecto para el día {larga+10d} a la hora 9.00."},
    },
    "sin_hora": {
        "iue": "1-10006/2099", "descripcion": "al avanzar, una audiencia con fecha y sin hora",
        "pasos": [_INICIO, [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9007/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9007/2099": "Montevideo, {larga+0d}. Señálase audiencia preliminar para el día {larga+8d}."},
    },
    "recordatorio_ya": {
        "iue": "1-10007/2099", "descripcion": "al avanzar, una audiencia dentro de una hora y cinco minutos (el recordatorio)",
        "pasos": [_INICIO, [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9008/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9008/2099": "Montevideo, {larga+0d}. Señálase audiencia preliminar para el día {larga+65m} a la "
                                  "hora {hora+65m}."},
    },
    "desaparece": {
        "iue": "1-10008/2099", "descripcion": "al avanzar, el Poder Judicial deja de encontrarlo (el aviso de desaparición)",
        "pasos": [_INICIO, []], "estados": [None, "NO SE ENCUENTRA EL EXPEDIENTE EN EL SISTEMA"],
        "decretos": {"9001/2099": _TEXTO_INICIO},
    },
    "pasa_a_reserva": {
        "iue": "1-10009/2099", "descripcion": "al avanzar, el expediente pasa a reserva (el aviso de reserva)",
        "pasos": [_INICIO, []], "estados": [None, "EL EXPEDIENTE MANTIENE RESERVA"],
        "decretos": {"9001/2099": _TEXTO_INICIO},
    },
    # Las siglas y oficinas con su explicación aprobada, para verlas en el banco. TIMP y «Casillero
    # Tributos Impagos» son la misma oficina con dos grafías.
    "oficinas_b957": {
        "iue": "1-10010/2099", "descripcion": "las siglas y oficinas de B957, cada una con su explicación",
        "pasos": [_INICIO + [{"fecha": "{barra-%dd}" % (14 - i), "tipo": t, "decreto": ""} for i, t in enumerate((
            "ALDE", "BADE", "CEPA", "NOTI", "OFAC", "PRES", "REMI", "TIMP", "Casillero Tributos Impagos",
            "Servicios Inspectivos", "Mesa Pasaje a Estudio"))]],
        "decretos": {"9001/2099": _TEXTO_INICIO},
    },
    # Una resolución con las fojas inventadas. «Téngase presente lo informado»
    # no es «lo manifestado», y «vista» y «fs.» son del glosario.
    "lo_informado_b958": {
        "iue": "1-10011/2099", "descripcion": "al avanzar, «téngase presente lo informado» con vista y fojas (B958)",
        "pasos": [_INICIO, [{"fecha": "{barra+0d}", "tipo": "Decreto", "decreto": "9009/2099"}]],
        "decretos": {"9001/2099": _TEXTO_INICIO,
                     "9009/2099": "Montevideo, {larga+0d}. Téngase presente lo informado con vista personal a las "
                                  "partes. Desglósase las fs. 103 y 104 y agréguense al expediente que corresponde."},
    },
}

for _e in ESCENARIOS.values():
    _e.setdefault("caratula", CARATULA)
    _e.setdefault("sede", SEDE)
    _e.setdefault("origen", SEDE)
