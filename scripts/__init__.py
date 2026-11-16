"""Herramientas de apoyo: carga de datos de referencia (sedes, calendario, diccionario de movimientos), generación de
capturas y reportes, y chequeos que se corren a mano. Cuatro sí son parte del servicio que corre en producción, y
los importa el código de afuera de `scripts/`: `consulta_expedientes.py` (el cliente del Poder Judicial),
`movimientos.py` (clasifica los movimientos), `audiencias.py` (si un decreto convoca a una audiencia) y `sedes_pj.py`
(normaliza y clasifica el nombre de una sede). Las demás no las importa el código del servicio; algunas las corren el
despliegue (`desplegar.sh`) o un timer (`volcado_diario.sh`).
"""
