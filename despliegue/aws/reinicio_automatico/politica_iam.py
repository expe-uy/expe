"""La política IAM del rol de la función, como código porque `tests/test_garantias.py` no deja archivos de datos crudos. Permite
reiniciar esa instancia, leer y escribir un parámetro, publicar en un tema y escribir su log. Lo de la cuenta son variables:
  REGION=sa-east-1 CUENTA=... ID_INSTANCIA=... PARAMETRO_ESTADO=/expe/reinicio-automatico/estado NOMBRE_DEL_TEMA=... python3
  politica_iam.py
Falla si falta alguna.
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
