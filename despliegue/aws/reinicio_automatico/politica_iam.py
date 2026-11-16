"""La política IAM del rol de la función, como código (y no como `.json`: la garantía de `tests/test_garantias.py` no deja archivos de datos crudos en el repo).

Solo permite: reiniciar ESA instancia, leer y escribir UN parámetro de SSM, publicar en UN tema de SNS y escribir su propio log. **Todo lo de la cuenta es una `${VARIABLE}`** (ningún identificador real
en el repo). Para obtener el JSON que se pega en la consola de IAM, con tus valores:

    REGION=sa-east-1 CUENTA=... ID_INSTANCIA=... PARAMETRO_ESTADO=/expe/reinicio-automatico/estado NOMBRE_DEL_TEMA=... python3 politica_iam.py

Falla si falta una variable (no imprime una política a medias).
"""
import json
import os
import re
import sys

VARIABLES = ("REGION", "CUENTA", "ID_INSTANCIA", "PARAMETRO_ESTADO", "NOMBRE_DEL_TEMA")

POLITICA = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "ReiniciarSoloEstaInstancia",
            "Effect": "Allow",
            "Action": "lightsail:RebootInstance",
            "Resource": "arn:aws:lightsail:${REGION}:${CUENTA}:Instance/${ID_INSTANCIA}"
        },
        {
            "Sid": "GuardarSoloElEstado",
            "Effect": "Allow",
            "Action": [
                "ssm:GetParameter",
                "ssm:PutParameter"
            ],
            "Resource": "arn:aws:ssm:${REGION}:${CUENTA}:parameter${PARAMETRO_ESTADO}"
        },
        {
            "Sid": "AvisarSoloEnEsteTema",
            "Effect": "Allow",
            "Action": "sns:Publish",
            "Resource": "arn:aws:sns:${REGION}:${CUENTA}:${NOMBRE_DEL_TEMA}"
        },
        {
            "Sid": "EscribirSuPropioLog",
            "Effect": "Allow",
            "Action": [
                "logs:CreateLogGroup",
                "logs:CreateLogStream",
                "logs:PutLogEvents"
            ],
            "Resource": "arn:aws:logs:${REGION}:${CUENTA}:log-group:/aws/lambda/expe-reinicio-automatico*"
        }
    ]
}


def armar(valores):
    """La política con cada `${VARIABLE}` reemplazada. Levanta `KeyError` si falta una."""
    texto = json.dumps(POLITICA, indent=2, ensure_ascii=False)
    return re.sub(r"\$\{(\w+)\}", lambda m: valores[m.group(1)], texto) + "\n"


if __name__ == "__main__":
    try:
        sys.stdout.write(armar(os.environ))
    except KeyError as falta:
        sys.exit("falta la variable de entorno %s" % falta)
