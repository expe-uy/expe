"""Herramienta de quien opera expe, para su propia máquina: genera la clave del registro de ataques y lee el registro descifrado.

    python3 scripts/leer_ataques.py generar-clave DIRECTORIO crea ataques.key (PRIVADA: se queda en tu máquina, jamás en el servidor ni en el repo) y ataques.pub
    python3 scripts/leer_ataques.py leer ataques.key volcado.csv muestra cada pedido con las cabeceras y los nombres que intentó buscar
    python3 scripts/leer_ataques.py cadencia registro.csv muestra el REGISTRO CORTO: pedidos, ritmo por IP y por subred, y qué se conservó

El volcado sale del servidor, ya cifrado (el servidor no puede leerlo):

    sudo -u postgres psql expe -c "\\copy (select id, ip, momento, user_agent, resultado, motivo, prueba_resuelta, denuncia, encode(sobre, 'hex') from ataques_pedidos order by id) to stdout csv" > volcado.csv

El registro corto (la IP de toda búsqueda, sin nombres) sale así:

    sudo -u postgres psql expe -c "\\copy (select id, tipo, ip, subred, momento, intervalo_s, resultado, prueba_resuelta, conservar_hasta, denuncia from registro_busquedas order by momento) to stdout csv" > registro.csv

Para marcar una fila como «denuncia» y que no se borre a los 90 días: `update ataques_pedidos set denuncia = true where id = N` en el servidor.
"""
import csv
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import sobre_sellado  # noqa: E402


def generar(directorio):
    d = pathlib.Path(directorio)
    d.mkdir(parents=True, exist_ok=True)
    priv, pub = sobre_sellado.generar_par()
    ruta_priv, ruta_pub = d / "ataques.key", d / "ataques.pub"
    if ruta_priv.exists() or ruta_pub.exists():
        print(f"NO: ya hay una clave en {d}; si la pisás, el registro viejo queda ilegible.", file=sys.stderr)
        return 1
    fd = os.open(ruta_priv, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(priv + "\n")
    ruta_pub.write_text(pub + "\n", encoding="ascii")
    print(f"privada (solo tuya): {ruta_priv}\npública (va al servidor): {ruta_pub}")
    return 0


def leer(ruta_clave, ruta_csv, salida=sys.stdout):
    clave = pathlib.Path(ruta_clave).read_text(encoding="ascii").strip()
    with open(ruta_csv, newline="", encoding="utf-8") as f:
        for fila in csv.reader(f):
            id_, ip, momento, ua, resultado, motivo, prueba, denuncia, sobre_hex = fila
            try:
                c = json.loads(sobre_sellado.abrir(clave, bytes.fromhex(sobre_hex.removeprefix("\\x"))))
            except ValueError:
                c = {"nombres": "(ilegible con esta clave)", "cabeceras": {}}
            print(f"#{id_} {momento} ip={ip} resultado={resultado} motivo={motivo} prueba_resuelta={prueba or '-'} denuncia={denuncia} ua={ua!r}", file=salida)
            print(f"   buscó: {c['nombres']}", file=salida)
            for k, v in sorted(c["cabeceras"].items()):
                print(f"   {k}: {v}", file=salida)
    return 0


def cadencia(ruta_csv, salida=sys.stdout):
    """El registro corto, leído: por IP (cuántos pedidos, ritmo mediano, códigos) y por subred (cuántas IP distintas), y qué se conservó. Sin nombres: no los tiene."""
    from collections import defaultdict
    from statistics import median
    por_ip, por_subred, conservadas = defaultdict(list), defaultdict(set), 0
    with open(ruta_csv, newline="", encoding="utf-8") as f:
        for fila in csv.reader(f):
            id_, tipo, ip, subred, momento, intervalo, resultado, prueba, conservar, denuncia = fila
            por_ip[ip].append((momento, float(intervalo) if intervalo else None, resultado))
            por_subred[subred].add(ip)
            conservadas += bool(conservar) or denuncia == "t"
    print(f"{sum(len(v) for v in por_ip.values())} pedidos de {len(por_ip)} IP en {len(por_subred)} subredes; {conservadas} conservados por una alerta o una denuncia", file=salida)
    for ip, pedidos in sorted(por_ip.items(), key=lambda kv: -len(kv[1])):
        ritmos = [i for _, i, _ in pedidos if i is not None]
        codigos = sorted({r for *_, r in pedidos})
        print(f"{ip}: {len(pedidos)} pedidos, intervalo mediano {median(ritmos):.1f} s, códigos {','.join(codigos)}" if ritmos else f"{ip}: {len(pedidos)} pedido, códigos {','.join(codigos)}", file=salida)
    for subred, ips in sorted(por_subred.items(), key=lambda kv: -len(kv[1])):
        if len(ips) > 1:
            print(f"subred {subred}: {len(ips)} IP distintas", file=salida)
    return 0


def main(argv):
    if len(argv) == 2 and argv[0] == "generar-clave":
        return generar(argv[1])
    if len(argv) == 3 and argv[0] == "leer":
        return leer(argv[1], argv[2])
    if len(argv) == 2 and argv[0] == "cadencia":
        return cadencia(argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
