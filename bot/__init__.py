"""El núcleo del bot: qué responde a cada mensaje y qué guarda en la base. No habla con ningún canal en particular:
`telegram/` es quien lo conecta con Telegram.
`sesion.py` lleva la conversación, `comandos.py` reconoce lo que escribe la persona y `repositorio.py` es el acceso a la base.
"""
