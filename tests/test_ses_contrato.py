"""La llamada a SES, cruzada contra el contrato real de boto3 (BACKLOG, B60).

QUÉ CUBRE Y QUÉ NO, dicho acá porque es la mitad de B60 y no B60 entero.

**No cubre** que un correo llegue: eso pide las credenciales del usuario del
sistema, que viven en `/etc/expe/env` del servidor, y es la prueba con el
simulador de casillas que el ítem pide correr desde allá.

**Cubre lo que un doble no puede**: que el método exista y que los parámetros se
llamen como los llamamos. `tests/test_dobles_fieles.py` compara la firma de
nuestros dobles contra la del real, y acá la comparación es contra **la
biblioteca**, que es donde vive el contrato.

POR QUÉ IMPORTA (14.3): **un parámetro con el nombre equivocado no falla, se
ignora**, y el servicio devuelve algo plausible. Ya pasó con `nroDecreto` contra
el web service del Poder Judicial, y ahí el modo de falla era mostrar la
resolución equivocada. Acá sería un correo que sale sin lo que le pusimos.

Y esto NO llama a AWS: `boto3.client()` no valida nada y el modelo del servicio
es un archivo de la propia biblioteca, así que el test corre sin red y sin
credenciales.
"""

import pytest

boto3 = pytest.importorskip("boto3", reason="boto3 no está instalado")

import politicas


def _modelo(servicio, operacion):
    cliente = boto3.client(servicio, region_name="sa-east-1",
                           aws_access_key_id="inventada",
                           aws_secret_access_key="inventada")
    return cliente, cliente.meta.service_model.operation_model(operacion)


def test_send_raw_email_existe_y_toma_rawmessage():
    """Es la llamada de `TransporteSES.enviar`. `send_raw_email` y no
    `send_email` porque es la única que deja poner las cabeceras de baja
    (`List-Unsubscribe`), que son requisito de hecho de Gmail (sección 7)."""
    cliente, modelo = _modelo("ses", "SendRawEmail")
    assert hasattr(cliente, "send_raw_email")
    assert "RawMessage" in modelo.input_shape.members


def test_rawmessage_lleva_data_y_no_otro_nombre():
    """El parámetro de adentro. Escrito distinto, boto3 lo rechaza al validar,
    pero el que se equivoca en el de AFUERA no se entera."""
    _, modelo = _modelo("ses", "SendRawEmail")
    forma = modelo.input_shape.members["RawMessage"]
    assert "Data" in forma.members


def test_la_region_que_usamos_existe_para_ses():
    """sa-east-1 (São Paulo), elegida por costo y porque los rebotes llegan por
    SNS (sección 7). Si la región no ofreciera SES, el cliente se construye
    igual: `boto3.client()` no valida nada."""
    assert "sa-east-1" in boto3.session.Session().get_available_regions("ses")


def test_las_dos_lecturas_del_resumen_existen_con_ese_nombre():
    """El resumen diario lee la cuenta de SES y la suscripción de SNS, y sin
    permiso dice que no pudo en vez de omitir la línea. Que el método no exista
    se vería igual que la falta de permiso."""
    cliente, _ = _modelo("sesv2", "GetAccount")
    assert hasattr(cliente, "get_account")
    sns, _ = _modelo("sns", "ListSubscriptionsByTopic")
    assert hasattr(sns, "list_subscriptions_by_topic")


def test_lightsail_tiene_las_tres_lecturas_del_respaldo():
    """`resumen.job.leer_respaldo` (B104): las instantáneas automáticas, las
    manuales y los complementos de la instancia, que es de donde sale si las
    automáticas están activadas."""
    cliente, _ = _modelo("lightsail", "GetAutoSnapshots")
    for metodo in ("get_instances", "get_instance", "get_auto_snapshots",
                   "get_instance_snapshots"):
        assert hasattr(cliente, metodo), metodo
