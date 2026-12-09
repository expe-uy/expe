#!/usr/bin/env python3
"""Confirma qué menú quedó registrado en el bot de prueba.

.venv/bin/python despliegue/menu_del_banco.py [raiz_del_banco]

Por qué: `banco.sh` recarga el bot y **nadie verifica que el menú haya
quedado**, y un log que solo dice «publicado: 16» no distingue el menú viejo del
nuevo cuando los dos tienen 16 comandos (se cambió uno por otro). Es la
misma idea que preguntar por `/salud` en vez de dar por hecho
que la web quedó al día.

Compara contra el commit al que movió el banco, no contra el árbol de trabajo:
el banco corre el commit desplegado, así que su menú puede ser legítimamente
distinto del que uno tiene escrito en ese momento.

Con un reintento corto, y se dice por qué: la hipótesis de que `getMyCommands`
devuelva el valor anterior **no se reprodujo** —0 de 5 lecturas,
unos 800 ms cada una— así que el reintento no es lo que arregla nada; está
porque una lectura puede fallar por red y un solo intento convertiría eso en
«no coincide», que es otro hecho.

No toca nada: solo lee. Publicar es del arranque del bot.
"""
import hashlib
import os
import pathlib
import sys
import time

RAIZ = pathlib.Path(__file__).resolve().parent.parent
INTENTOS = 3
ESPERA = 2.0


def huella(comandos):
    crudo = "|".join(f"{c['command']}:{c.get('description', '')}" for c in comandos)
    return hashlib.sha256(crudo.encode()).hexdigest()[:8]


def veredicto(leido, esperado):
    """(ok, mensaje). Los TRES casos se dicen distinto.

    No poder preguntar y que no coincida son dos hechos, y el segundo es el que
    importa: el primero deja la pregunta abierta y el segundo la contesta mal.
    Un solo texto para los dos no los separa.
    """
    if leido is None:
        return False, "no pude leer el menú del bot de prueba; no sé si quedó bien"
    if huella(leido) == huella(esperado):
        return True, (f"menú del bot de prueba: {huella(esperado)}, el del commit "
                      f"del banco ({len(esperado)} comandos)")
    return False, (f"NO: el bot de prueba tiene el menú {huella(leido)} y el commit "
                   f"del banco publica {huella(esperado)}.\n"
                   f"   lo registrado: "
                   + ", ".join("/" + c["command"] for c in leido))


def entorno_del_bot(archivo):
    """Las variables de `prueba.env`, que son las que tiene el bot de prueba al arrancar.

    El menú depende de ellas: con `BOT_PUBLICO_PRUEBA=1` el menú publicado cambia, y calcularlo sin ese
    entorno daba otro menú que el del bot y un «NO» que no era un banco con otro menú sino una pregunta mal hecha.
    Solo `KEY=VALOR` en una línea; los comentarios y las líneas en blanco no cuentan."""
    variables = {}
    for linea in archivo.read_text().splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            variables[clave.strip()] = valor.strip()
    return variables


def menu_del_commit(raiz, entorno=None):
    """Los comandos que ESE árbol publica. Se importa de su copia, no de la mía."""
    import subprocess
    r = subprocess.run(
        [str(RAIZ / ".venv" / "bin" / "python"), "-c",
         "import sys, json; sys.path.insert(0, %r);"
         "from telegram import adaptador;"
         "print(json.dumps(adaptador.comandos_del_menu()))" % str(raiz)],
        capture_output=True, text=True, timeout=60, env={**os.environ, **(entorno or {})})
    if r.returncode != 0:
        return None
    import json
    return json.loads(r.stdout)


def main(argv):
    banco = pathlib.Path(argv[0] if argv else pathlib.Path.home() / "expe-banco")
    # La del banco (el enlace que dejó `banco.sh`, a la copia principal), no la del repo de trabajo, que puede no tenerla.
    entorno = banco / "local" / "prueba.env"
    if not entorno.exists():
        print("sin local/prueba.env: no hay bot de prueba que mirar")
        return 0
    for linea in entorno.read_text().splitlines():
        if linea.startswith("TELEGRAM_TOKEN="):
            os.environ["TELEGRAM_TOKEN"] = linea.split("=", 1)[1].strip()
    if not os.environ.get("TELEGRAM_TOKEN"):
        print("prueba.env sin TELEGRAM_TOKEN: no se puede preguntar")
        return 0

    esperado = menu_del_commit(banco, entorno_del_bot(entorno))
    if esperado is None:
        print(f"NO pude leer el menú del commit del banco ({banco})", file=sys.stderr)
        return 1

    sys.path.insert(0, str(RAIZ))
    from telegram.api import API
    api = API(token=os.environ["TELEGRAM_TOKEN"])
    for intento in range(INTENTOS):
        ok, mensaje = veredicto(api.leer_comandos(), esperado)
        if ok:
            print(mensaje)
            return 0
        if intento + 1 < INTENTOS:
            time.sleep(ESPERA)
    print(mensaje, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
