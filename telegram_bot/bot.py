import requests
import json

from zoneinfo import ZoneInfo

from telegram_bot.remitflow_engine import (
    calcular_brasil_venezuela_dolar_final,
    calcular_brasil_venezuela_dolar_a_receber,
    calcular_brasil_venezuela_valor_bolivares_a_receber,
    calcular_venezuela_brasil_dolar_bcv_a_reais,
    calcular_venezuela_brasil_monto_en_bolivares,
    calcular_venezuela_brasil_valor_a_receber_em_reais,
    gerar_mensagem_brasil_venezuela_dolar_final,
    gerar_mensagem_brasil_venezuela_dolar_a_receber,
    gerar_mensagem_brasil_venezuela_valor_bolivares_a_receber,
    gerar_mensagem_venezuela_brasil_dolar_bcv_a_reais,
    gerar_mensagem_venezuela_brasil_monto_en_bolivares,
    gerar_mensagem_venezuela_brasil_valor_a_receber_em_reais,
    formatar_valor,
)

from sheets import ler_taxas_remitflow

from telegram_bot.database import (
    salvar_cliente,
    obter_ou_criar_conversa,
    obter_conversa_por_chat_id,
    obter_dados_conversa,
    atualizar_status_conversa,
    atualizar_fluxo_cotacao,
    atualizar_estado_fluxo_cotacao,
    salvar_mensagem,
    salvar_cotacao,
    criar_operacao,
    vincular_cotacao_operacao,
    obter_ultima_cotacao,
    criar_operacao_com_cotacoes_recentes,
    OperacaoAbertaError,
    obter_operacao_ativa_conversa,
    listar_operacoes_pendentes,
    obter_operacao,
    obter_historico_operacao,
    atualizar_status_operacao,
    criar_evento_operacao,
    finalizar_operacao_com_historico_financeiro,
    obter_estatisticas_financeiras,
    cancelar_operacao_com_historico,
    listar_mensagens_pendentes,
    listar_recebimentos_pendentes,
    registrar_mensagem_como_comprovante,
    classificar_mensagem_pendente,
    iniciar_analise_recebimento,
    associar_cotacoes_recebimento,
    listar_cotacoes_recebimento,
    obter_recebimento,
    registrar_confirmacao_recebimento_operacao,
    registrar_recotacao_recebimento,
    obter_entrega_recotacao_admin,
    marcar_entrega_recotacao_enviando,
    marcar_entrega_recotacao_enviada,
    marcar_entrega_recotacao_falha,
    reativar_entrega_recotacao_admin,
    listar_entregas_recotacao_pendentes,
    salvar_painel_operacao_admin,
    obter_painel_operacao_admin,
    limpar_painel_operacao_admin,
    salvar_painel_recebimento_admin,
    obter_painel_recebimento_admin,
    limpar_painel_recebimento_admin,
    salvar_sessao_recotacao_admin,
    obter_sessao_recotacao_admin,
    limpar_sessao_recotacao_admin,
    salvar_sessao_cancelamento_operacao,
    obter_sessao_cancelamento_operacao,
    limpar_sessao_cancelamento_operacao
)

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation


TOKEN = __import__("os").getenv("TELEGRAM_BOT_TOKEN")
BASE_URL = f"https://api.telegram.org/bot{TOKEN}"

ADMIN_TELEGRAM_USER_ID = __import__("os").getenv(
    "ADMIN_TELEGRAM_USER_ID"
)


def eh_administrador(mensagem):
    """
    Verifica se a mensagem foi enviada pelo administrador
    configurado no Railway, em conversa privada.
    """

    if mensagem.get("chat", {}).get("type") != "private":
        return False

    usuario = mensagem.get("from", {})
    telegram_user_id = usuario.get("id")

    if not ADMIN_TELEGRAM_USER_ID or not telegram_user_id:
        return False

    try:
        admin_id = int(ADMIN_TELEGRAM_USER_ID)
    except (TypeError, ValueError):
        return False

    return telegram_user_id == admin_id


# ============================================================
# ESTADO TEMPORÁRIO DOS CLIENTES
# ============================================================

clientes = {}


# ============================================================
# FUNÇÕES AUXILIARES
# ============================================================


def enviar_mensagem(
    chat_id,
    texto,
    teclado=None,
    parse_mode="Markdown",
    retornar_message_id=False
):
    dados = {
        "chat_id": chat_id,
        "text": texto
    }

    if parse_mode:
        dados["parse_mode"] = parse_mode

    if teclado:
        dados["reply_markup"] = json.dumps(teclado)

    try:

        resposta = requests.post(
            f"{BASE_URL}/sendMessage",
            data=dados,
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):
            print(
                f"ERRO AO ENVIAR MENSAGEM PELO TELEGRAM: {resultado}"
            )
            return False

        mensagem_enviada = resultado.get("result", {})
        telegram_message_id = mensagem_enviada.get("message_id")

        try:

            conversa_id = obter_conversa_por_chat_id(chat_id)

            if conversa_id:

                mensagem_id = salvar_mensagem(
                    conversation_id=conversa_id,
                    telegram_message_id=telegram_message_id,
                    direction="outgoing",
                    message_type="text",
                    content=texto
                )

                print(
                    f"Resposta {mensagem_id} registrada no PostgreSQL."
                )

            else:

                print(
                    f"AVISO: conversa não encontrada para o chat {chat_id}."
                )

        except Exception as erro:

            print(
                f"ERRO AO REGISTRAR RESPOSTA NO POSTGRESQL: {erro}"
            )

        return (
            telegram_message_id
            if retornar_message_id
            else True
        )

    except Exception as erro:

        print(
            f"ERRO AO ENVIAR MENSAGEM PELO TELEGRAM: {erro}"
        )

        return False


def processar_motivo_cancelamento_admin(
    chat_id,
    admin_id,
    motivo
):
    sessao = obter_sessao_cancelamento_operacao(
        chat_id
    )

    if not sessao:
        return False

    if sessao["requested_by"] != admin_id:

        enviar_mensagem(
            chat_id,
            "⚠️ Esta solicitação pertence a outro administrador.",
            parse_mode=None
        )

        return True

    if sessao["stage"] == "confirming":

        enviar_mensagem(
            chat_id,
            "⚠️ Já existe uma confirmação de cancelamento "
            "aguardando sua decisão. Utilize os botões exibidos.",
            parse_mode=None
        )

        return True

    if sessao["stage"] != "awaiting_reason":
        return False

    motivo = (motivo or "").strip()

    if not motivo:

        enviar_mensagem(
            chat_id,
            "⚠️ O motivo não pode ficar vazio. "
            "Envie novamente o motivo do cancelamento.",
            parse_mode=None
        )

        return True

    operation_id = sessao["operation_id"]
    telegram_message_id = sessao["telegram_message_id"]

    if not telegram_message_id:

        enviar_mensagem(
            chat_id,
            "❌ Não foi possível localizar a mensagem "
            "da solicitação. Inicie o cancelamento novamente.",
            parse_mode=None
        )

        return True

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "❌ Confirmar cancelamento",
                    "callback_data": (
                        f"admin:cancelar_confirmar:{operation_id}"
                    )
                }
            ],
            [
                {
                    "text": "↩️ Voltar sem cancelar",
                    "callback_data": (
                        f"admin:cancelar_voltar:{operation_id}"
                    )
                }
            ]
        ]
    }

    texto_confirmacao = (
        "⚠️ CONFIRMAR CANCELAMENTO\n\n"
        f"Operação: #{operation_id}\n\n"
        "Motivo informado:\n"
        f"{motivo}\n\n"
        "A operação ainda NÃO foi cancelada.\n\n"
        "Confirme somente se deseja realmente "
        "cancelar esta operação."
    )

    try:

        salvar_sessao_cancelamento_operacao(
            admin_chat_id=chat_id,
            operation_id=operation_id,
            requested_by=admin_id,
            stage="confirming",
            telegram_message_id=telegram_message_id,
            cancel_reason=motivo
        )

        resposta = requests.post(
            f"{BASE_URL}/editMessageText",
            data={
                "chat_id": chat_id,
                "message_id": telegram_message_id,
                "text": texto_confirmacao,
                "reply_markup": json.dumps(teclado)
            },
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):
            raise RuntimeError(
                f"Telegram recusou a atualização: {resultado}"
            )

        return True

    except Exception as erro:

        print(
            f"ERRO AO PREPARAR CONFIRMAÇÃO DE CANCELAMENTO: {erro}"
        )

        try:

            salvar_sessao_cancelamento_operacao(
                admin_chat_id=chat_id,
                operation_id=operation_id,
                requested_by=admin_id,
                stage="awaiting_reason",
                telegram_message_id=telegram_message_id
            )

        except Exception as erro_sessao:

            print(
                f"ERRO AO RESTAURAR SESSÃO DE CANCELAMENTO: "
                f"{erro_sessao}"
            )

        enviar_mensagem(
            chat_id,
            "❌ Não foi possível preparar a confirmação. "
            "Envie novamente o motivo.",
            parse_mode=None
        )

        return True


def encaminhar_mensagem_admin(chat_id_admin, texto, admin_id):

    painel = obter_painel_operacao_admin(
        chat_id_admin
    )

    if not painel:

        enviar_mensagem(
            chat_id_admin,
            "⚠️ Nenhuma operação está selecionada.\n\n"
            "Abra uma operação no painel antes de enviar mensagens.",
            parse_mode=None
        )

        return False

    operation_id = painel["operation_id"]

    operacao = obter_operacao(
        operation_id
    )

    if not operacao:

        enviar_mensagem(
            chat_id_admin,
            "⚠️ A operação selecionada não foi encontrada.",
            parse_mode=None
        )

        return False

    status_ativos = (
        "created",
        "awaiting_payment",
        "proof_received",
        "payment_verification",
        "payment_received",
        "awaiting_payout",
        "payout_sent"
    )

    if operacao["status"] not in status_ativos:

        enviar_mensagem(
            chat_id_admin,
            "⚠️ Esta operação não está mais ativa.",
            parse_mode=None
        )

        return False

    conversation_id = operacao["conversation_id"]

    conversa = obter_dados_conversa(
        conversation_id
    )

    if not conversa or conversa["status"] != "manual":

        enviar_mensagem(
            chat_id_admin,
            "⚠️ A conversa não está em atendimento manual.",
            parse_mode=None
        )

        return False

    chat_id_cliente = conversa["chat_id"]

    try:

        resposta = requests.post(
            f"{BASE_URL}/sendMessage",
            data={
                "chat_id": chat_id_cliente,
                "text": texto
            },
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):

            raise RuntimeError(
                f"Telegram recusou a mensagem: {resultado}"
            )

        telegram_message_id = (
            resultado.get("result", {}).get("message_id")
        )

        mensagem_id = salvar_mensagem(
            conversation_id=conversation_id,
            telegram_message_id=telegram_message_id,
            direction="outgoing",
            message_type="text",
            content=texto,
            sender_type="admin",
            sender_telegram_user_id=admin_id,
            operation_id=operation_id,
            message_classification="conversation"
        )

        print(
            f"Mensagem administrativa encaminhada. "
            f"Mensagem ID: {mensagem_id} | "
            f"Operação: {operation_id}"
        )

        return True

    except Exception as erro:

        print(
            f"ERRO AO ENCAMINHAR MENSAGEM ADMINISTRATIVA: {erro}"
        )

        enviar_mensagem(
            chat_id_admin,
            "❌ Não foi possível encaminhar a mensagem ao cliente.",
            parse_mode=None
        )

        return False


def encaminhar_arquivo_admin(chat_id_admin, mensagem, admin_id):

    painel = obter_painel_operacao_admin(
        chat_id_admin
    )

    if not painel:

        enviar_mensagem(
            chat_id_admin,
            "⚠️ Nenhuma operação está selecionada.",
            parse_mode=None
        )

        return False

    operation_id = painel["operation_id"]

    operacao = obter_operacao(
        operation_id
    )

    status_ativos = (
        "created",
        "awaiting_payment",
        "proof_received",
        "payment_verification",
        "payment_received",
        "awaiting_payout",
        "payout_sent"
    )

    if not operacao or operacao["status"] not in status_ativos:

        enviar_mensagem(
            chat_id_admin,
            "⚠️ A operação selecionada não está ativa.",
            parse_mode=None
        )

        return False

    conversation_id = operacao["conversation_id"]

    conversa = obter_dados_conversa(
        conversation_id
    )

    if not conversa or conversa["status"] != "manual":

        enviar_mensagem(
            chat_id_admin,
            "⚠️ A conversa não está em atendimento manual.",
            parse_mode=None
        )

        return False

    if mensagem.get("photo"):

        arquivo = mensagem["photo"][-1]
        message_type = "photo"
        metodo = "sendPhoto"
        campo_arquivo = "photo"
        file_name = None
        mime_type = None

    elif mensagem.get("document"):

        arquivo = mensagem["document"]
        message_type = "document"
        metodo = "sendDocument"
        campo_arquivo = "document"
        file_name = mensagem["document"].get("file_name")
        mime_type = mensagem["document"].get("mime_type")

    elif mensagem.get("voice"):

        arquivo = mensagem["voice"]
        message_type = "voice"
        metodo = "sendVoice"
        campo_arquivo = "voice"
        file_name = None
        mime_type = mensagem["voice"].get("mime_type")

    elif mensagem.get("audio"):

        arquivo = mensagem["audio"]
        message_type = "audio"
        metodo = "sendAudio"
        campo_arquivo = "audio"
        file_name = mensagem["audio"].get("file_name")
        mime_type = mensagem["audio"].get("mime_type")

    else:

        return False

    file_id = arquivo.get("file_id")

    if not file_id:

        enviar_mensagem(
            chat_id_admin,
            "⚠️ Não foi possível identificar o arquivo enviado.",
            parse_mode=None
        )

        return False

    legenda = mensagem.get("caption")

    dados = {
        "chat_id": conversa["chat_id"],
        campo_arquivo: file_id
    }

    if legenda:
        dados["caption"] = legenda

    try:

        resposta = requests.post(
            f"{BASE_URL}/{metodo}",
            data=dados,
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):

            raise RuntimeError(
                f"Telegram recusou o arquivo: {resultado}"
            )

        mensagem_enviada = resultado.get("result", {})

        telegram_message_id = mensagem_enviada.get("message_id")

        mensagem_id = salvar_mensagem(
            conversation_id=conversation_id,
            telegram_message_id=telegram_message_id,
            direction="outgoing",
            message_type=message_type,
            content=legenda,
            file_id=file_id,
            sender_type="admin",
            sender_telegram_user_id=admin_id,
            file_unique_id=arquivo.get("file_unique_id"),
            file_name=file_name,
            mime_type=mime_type,
            file_size=arquivo.get("file_size"),
            operation_id=operation_id,
            message_classification="conversation"
        )

        print(
            f"Arquivo administrativo encaminhado. "
            f"Mensagem ID: {mensagem_id} | "
            f"Operação: {operation_id} | "
            f"Tipo: {message_type}"
        )

        return True

    except Exception as erro:

        print(
            f"ERRO AO ENCAMINHAR ARQUIVO ADMINISTRATIVO: {erro}"
        )

        enviar_mensagem(
            chat_id_admin,
            "❌ Não foi possível encaminhar o arquivo ao cliente.",
            parse_mode=None
        )

        return False


def enviar_arquivo_pendente(chat_id, mensagem, teclado=None):

    message_type = mensagem.get("message_type")
    file_id = mensagem.get("file_id")

    if not file_id:
        return False

    if message_type == "photo":
        metodo = "sendPhoto"
        campo_arquivo = "photo"

    elif message_type == "document":
        metodo = "sendDocument"
        campo_arquivo = "document"

    elif message_type == "voice":
        metodo = "sendVoice"
        campo_arquivo = "voice"

    elif message_type == "audio":
        metodo = "sendAudio"
        campo_arquivo = "audio"

    else:
        return False

    nome = " ".join(
        parte
        for parte in (
            mensagem.get("first_name"),
            mensagem.get("last_name")
        )
        if parte
    ) or "Cliente sem nome"

    legenda = (
        f"Mensagem ID: {mensagem['id']}\n"
        f"Cliente: {nome}\n"
        f"Operação: {mensagem.get('operation_id') or 'Sem operação'}"
    )

    dados = {
        "chat_id": chat_id,
        campo_arquivo: file_id,
        "caption": legenda
    }

    if teclado:
        dados["reply_markup"] = json.dumps(teclado)

    resposta = requests.post(
        f"{BASE_URL}/{metodo}",
        data=dados,
        timeout=40
    )

    resposta.raise_for_status()

    resultado = resposta.json()

    if not resultado.get("ok"):
        print(
            f"ERRO AO ENVIAR ARQUIVO PENDENTE: {resultado}"
        )
        return False

    return True


def ler_taxas():
    taxas = ler_taxas_remitflow()

    return (
        taxas["taxa_brl_ves"],
        taxas["taxa_ves_brl"],
        taxas["taxa_bcv"]
    )


def converter_entrada_decimal(texto):
    """
    Aceita formatos como:
    310
    310,00
    310.00
    53.072,00
    50.000,00
    """

    texto = texto.strip().replace(" ", "")

    if "," in texto and "." in texto:
        # Exemplo: 53.072,00
        texto = texto.replace(".", "").replace(",", ".")

    elif "," in texto:
        # Exemplo: 310,00
        texto = texto.replace(",", ".")

    return texto


def recuperar_ultima_cotacao_cliente(chat_id):
    """
    Recupera a última cotação do cliente no PostgreSQL
    e restaura o estado necessário no bot.
    """

    conversa_id = obter_conversa_por_chat_id(chat_id)

    if not conversa_id:
        return None

    conversa = obter_dados_conversa(conversa_id)

    if not conversa:
        return None

    # No atendimento manual, só recuperar uma cotação
    # quando o fluxo estiver marcado como cotação disponível.
    if conversa.get("status") == "manual":

        if (
            not conversa.get("quote_flow_active")
            or conversa.get("quote_flow_stage") != "quote_available"
        ):
            return None

    cotacao = obter_ultima_cotacao(conversa_id)

    if not cotacao:
        return None

    calculator_type = cotacao["calculator_type"]

    if calculator_type.startswith("brasil_venezuela"):
        direcao = "brasil_venezuela"

    elif calculator_type.startswith("venezuela_brasil"):
        direcao = "venezuela_brasil"

    else:
        return None

    clientes[chat_id] = {
        "etapa": "cotacao_disponivel",
        "direcao": direcao,
        "ultima_cotacao_id": cotacao["id"]
    }

    print(
        f"Cotação {cotacao['id']} recuperada do PostgreSQL "
        f"para o chat {chat_id}."
    )

    return cotacao


def mensagem_taxas_publicadas():
    taxas = ler_taxas_remitflow()

    taxa_brl_ves = taxas["taxa_brl_ves"]
    taxa_ves_brl = taxas["taxa_ves_brl"]

    taxa_brl_ves_formatada = (
        f"{taxa_brl_ves:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )

    taxa_ves_brl_formatada = (
        f"{taxa_ves_brl:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )

    return (
        "📊 *Tasas actuales:*\n\n"
        "Enviando dinero\n"
        "➖➖➖➖➖➖➖➖\n"
        "🇧🇷 Tasa de *Brasil hacia Venezuela* 🇻🇪\n"
        f"1 Real = *{taxa_brl_ves_formatada} Bolívares*\n"
        "➖➖➖➖➖➖➖➖\n"
        "🇻🇪 Tasa de *Venezuela hacia Brasil* 🇧🇷\n"
        f"*{taxa_ves_brl_formatada} Bolívares* = 1 Real\n"
        "➖➖➖➖➖➖➖➖\n"
        "📲 Contactos: (45)984182194 / (45)988371328\n"
    )


def teclado_inicio():
    return {
        "keyboard": [
            [{"text": "🇧🇷➡️🇻🇪 Cotización Brasil → Venezuela"}],
            [{"text": "🇻🇪➡️🇧🇷 Cotización Venezuela → Brasil"}],
            [{"text": "👤 Hablar directamente con Miguel"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_cotizacion():
    return {
        "keyboard": [
            [{"text": "🇧🇷➡️🇻🇪 Cotización Brasil → Venezuela"}],
            [{"text": "🇻🇪➡️🇧🇷 Cotización Venezuela → Brasil"}],
            [{"text": "🔙 Volver"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_brasil_venezuela():
    return {
        "keyboard": [
            [{"text": "💵 Reais a enviar para VZLA"}],
            [{"text": "💵 Dólar BCV a recibir en VZLA"}],
            [{"text": "🇻🇪 Bolívares a recibir en VZLA"}],
            [{"text": "🔙 Volver"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_venezuela_brasil():
    return {
        "keyboard": [
            [{"text": "💵 Equivalente en Dólares BCV a convertir en Reais"}],
            [{"text": "🇻🇪 Bolívares a enviar desde Vzla"}],
            [{"text": "🇧🇷 Reais a recibir en Brasil"}],
            [{"text": "🔙 Volver"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_cotacao_disponivel(direcao):

    if direcao == "brasil_venezuela":

        opcoes = [
            [{"text": "💵 Reais a enviar para VZLA"}],
            [{"text": "💵 Dólar BCV a recibir en VZLA"}],
            [{"text": "🇻🇪 Bolívares a recibir en VZLA"}]
        ]

    else:

        opcoes = [
            [{"text": "💵 Equivalente en Dólares BCV a convertir en Reais"}],
            [{"text": "🇻🇪 Bolívares a enviar desde Vzla"}],
            [{"text": "🇧🇷 Reais a recibir en Brasil"}]
        ]

    opcoes.append(
        [{"text": "💳 Ver datos para pagar"}]
    )

    opcoes.append(
        [{"text": "🔙 Volver"}]
    )

    return {
        "keyboard": opcoes,
        "resize_keyboard": True,
        "one_time_keyboard": False
    }
    

def teclado_atendimento_manual():
    """
    Teclado principal durante o atendimento manual.
    """

    return {
        "keyboard": [
            [{"text": "💱 Nueva cotización"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_pos_operacao():
    return {
        "keyboard": [
            [{"text": "🆕 Iniciar nueva cotización"}],
            [{"text": "💬 Hablar con un asesor"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def cotacao_manual_ativa(chat_id):
    """
    Verifica se a conversa está em atendimento manual
    e se o fluxo de cotação está ativo.
    """

    conversa_id = obter_conversa_por_chat_id(chat_id)

    if not conversa_id:
        return False

    conversa = obter_dados_conversa(conversa_id)

    return bool(
        conversa
        and conversa["status"] == "manual"
        and conversa["quote_flow_active"]
    )


def teclado_direcao_cotacao_manual():
    """
    Menu para escolher a direção da cotação
    sem sair do atendimento manual.
    """

    return {
        "keyboard": [
            [{"text": "🇧🇷➡️🇻🇪 Cotización Brasil → Venezuela"}],
            [{"text": "🇻🇪➡️🇧🇷 Cotización Venezuela → Brasil"}],
            [{"text": "🔙 Volver a la atención"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_brasil_venezuela_manual():
    """
    Menu de calculadoras Brasil → Venezuela
    durante o atendimento manual.
    """

    return {
        "keyboard": [
            [{"text": "💵 Reais a enviar para VZLA"}],
            [{"text": "💵 Dólar BCV a recibir en VZLA"}],
            [{"text": "🇻🇪 Bolívares a recibir en VZLA"}],
            [{"text": "🔙 Volver a la atención"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_venezuela_brasil_manual():
    """
    Menu de calculadoras Venezuela → Brasil
    durante o atendimento manual.
    """

    return {
        "keyboard": [
            [{"text": "💵 Equivalente en Dólares BCV a convertir en Reais"}],
            [{"text": "🇻🇪 Bolívares a enviar desde Vzla"}],
            [{"text": "🇧🇷 Reais a recibir en Brasil"}],
            [{"text": "🔙 Volver a la atención"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


def teclado_cotacao_manual(direcao):
    """
    Teclado apresentado após uma cotação
    durante o atendimento manual.
    """

    if direcao == "brasil_venezuela":

        opcoes = [
            [{"text": "💵 Reais a enviar para VZLA"}],
            [{"text": "💵 Dólar BCV a recibir en VZLA"}],
            [{"text": "🇻🇪 Bolívares a recibir en VZLA"}]
        ]

    else:

        opcoes = [
            [{"text": "💵 Equivalente en Dólares BCV a convertir en Reais"}],
            [{"text": "🇻🇪 Bolívares a enviar desde Vzla"}],
            [{"text": "🇧🇷 Reais a recibir en Brasil"}]
        ]

    opcoes.append(
        [{"text": "💳 Ver datos para pagar"}]
    )

    opcoes.append(
        [{"text": "🔙 Volver a la atención"}]
    )

    return {
        "keyboard": opcoes,
        "resize_keyboard": True,
        "one_time_keyboard": False
    }


# ============================================================
# MENSAGENS DE ORIENTAÇÃO
# ============================================================

def pedir_valor(chat_id, calculadora):

    if calculadora <= 3:
        direcao = "brasil_venezuela"
    else:
        direcao = "venezuela_brasil"

    clientes[chat_id] = {
        "etapa": "aguardando_valor",
        "calculadora": calculadora,
        "direcao": direcao
    }

    if cotacao_manual_ativa(chat_id):

        conversa_id = obter_conversa_por_chat_id(chat_id)

        atualizar_estado_fluxo_cotacao(
            conversa_id,
            stage="awaiting_value",
            direction=direcao,
            calculator=calculadora
        )
        
    if calculadora == 1:
        texto = (
            "💵 *Brasil » Venezuela Reais a enviar*\n\n"
            "Escribe ÚNICAMENTE el monto en *Reais* que deseas enviar para Venezuela."
        )

    elif calculadora == 2:
        texto = (
            "💵 *Brasil » Venezuela Dólares BCV a recibir*\n\n"
            "Escribe ÚNICAMENTE el monto en *Dólares BCV* que deseas recibir en Venezuela."
        )

    elif calculadora == 3:
        texto = (
            "🇻🇪 *Brasil » Venezuela Bolívares a recibir*\n\n"
            "Escribe ÚNICAMENTE el monto en *Bolívares* que deseas que llegue a Venezuela."
        )

    elif calculadora == 4:
        texto = (
            "💵 *Venezuela » Brasil Dólares BCV a Reais*\n\n"
            "Escribe ÚNICAMENTE el monto en *Dólares BCV* que deseas convertir a Reais."
        )

    elif calculadora == 5:
        texto = (
            "🇻🇪 *Venezuela » Brasil Bolívares a enviar*\n\n"
            "Escribe ÚNICAMENTE el monto en *Bolívares* que deseas enviar desde Venezuela."
        )

    elif calculadora == 6:
        texto = (
            "🇧🇷 *Venezuela » Brasil Reais a recibir*\n\n"
            "Escribe ÚNICAMENTE el monto en *Reais* que deseas recibir en Brasil."
        )

    else:
        clientes.pop(chat_id, None)
        return

    enviar_mensagem(chat_id, texto)


# ============================================================
# PROCESSAMENTO DAS CALCULADORAS
# ============================================================

def processar_calculo(chat_id, texto):
    cliente = clientes.get(chat_id)

    if not cliente:
        return False

    calculadora = cliente["calculadora"]

    try:
        valor = converter_entrada_decimal(texto)

        # ----------------------------------------------------
        # LER AS TAXAS ATUAIS DO GOOGLE SHEETS
        # ----------------------------------------------------

        taxa_brl_ves, taxa_ves_brl, taxa_bcv = ler_taxas()

        # ----------------------------------------------------
        # BRASIL → VENEZUELA
        # ----------------------------------------------------

        if calculadora == 1:

            resultado = calcular_brasil_venezuela_dolar_final(
                reais=valor,
                taxa_brl_ves=taxa_brl_ves,
                taxa_bcv=taxa_bcv
            )

            mensagem = gerar_mensagem_brasil_venezuela_dolar_final(
                resultado
            )

        elif calculadora == 2:

            resultado = calcular_brasil_venezuela_dolar_a_receber(
                dolares_bcv=valor,
                taxa_brl_ves=taxa_brl_ves,
                taxa_bcv=taxa_bcv
            )

            mensagem = gerar_mensagem_brasil_venezuela_dolar_a_receber(
                resultado
            )

        elif calculadora == 3:

            resultado = calcular_brasil_venezuela_valor_bolivares_a_receber(
                bolivares=valor,
                taxa_brl_ves=taxa_brl_ves,
                taxa_bcv=taxa_bcv
            )

            mensagem = (
                gerar_mensagem_brasil_venezuela_valor_bolivares_a_receber(
                    resultado
                )
            )

        # ----------------------------------------------------
        # VENEZUELA → BRASIL
        # ----------------------------------------------------

        elif calculadora == 4:

            resultado = calcular_venezuela_brasil_dolar_bcv_a_reais(
                dolares_bcv=valor,
                taxa_bcv=taxa_bcv,
                taxa_ves_brl=taxa_ves_brl
            )

            mensagem = gerar_mensagem_venezuela_brasil_dolar_bcv_a_reais(
                resultado
            )

        elif calculadora == 5:

            resultado = calcular_venezuela_brasil_monto_en_bolivares(
                bolivares=valor,
                taxa_bcv=taxa_bcv,
                taxa_ves_brl=taxa_ves_brl
            )

            mensagem = gerar_mensagem_venezuela_brasil_monto_en_bolivares(
                resultado
            )

        elif calculadora == 6:

            resultado = calcular_venezuela_brasil_valor_a_receber_em_reais(
                reais=valor,
                taxa_ves_brl=taxa_ves_brl,
                taxa_bcv=taxa_bcv
            )

            mensagem = gerar_mensagem_venezuela_brasil_valor_a_receber_em_reais(
                resultado
            )

        else:
            return False

        # ----------------------------------------------------
        # REGISTRAR COTAÇÃO NO POSTGRESQL
        # ----------------------------------------------------

        cliente["ultima_cotacao_id"] = None

        tipos_calculadora = {
            1: "brasil_venezuela_reais_enviar",
            2: "brasil_venezuela_dolares_receber",
            3: "brasil_venezuela_bolivares_receber",
            4: "venezuela_brasil_dolares_converter",
            5: "venezuela_brasil_bolivares_enviar",
            6: "venezuela_brasil_reais_receber"
        }

        try:

            conversa_id = obter_conversa_por_chat_id(chat_id)

            if conversa_id:

                cotacao_id = salvar_cotacao(
                    conversation_id=conversa_id,
                    calculator_type=tipos_calculadora[calculadora],
                    input_amount=Decimal(valor),
                    result_data=resultado,
                    rate_snapshot={
                        "taxa_brl_ves": taxa_brl_ves,
                        "taxa_ves_brl": taxa_ves_brl,
                        "taxa_bcv": taxa_bcv
                    }
                )

                print(
                    f"Cotação {cotacao_id} registrada no PostgreSQL."
                )
                cliente["ultima_cotacao_id"] = cotacao_id
                
                if cotacao_manual_ativa(chat_id):

                    atualizar_estado_fluxo_cotacao(
                        conversa_id,
                        stage="quote_available",
                        direction=cliente["direcao"],
                        calculator=calculadora
                    )

                    operacao_ativa = obter_operacao_ativa_conversa(
                        conversa_id
                    )

                    if operacao_ativa:

                        operation_id = operacao_ativa["id"]

                        vincular_cotacao_operacao(
                            operation_id,
                            cotacao_id
                        )

                        atualizar_painel_operacao_selecionada(
                            operation_id
                        )
                        
                        atualizar_painel_recebimento_selecionado(
                            operation_id
                        )
                        
            else:

                print(
                    f"ERRO: conversa não encontrada para o chat {chat_id}."
                )

        except Exception as erro:

            print(
                f"ERRO AO REGISTRAR COTAÇÃO NO POSTGRESQL: {erro}"
            )
        
        # ----------------------------------------------------
        # ENVIAR RESULTADO
        # ----------------------------------------------------

        if cliente.get("ultima_cotacao_id"):

            if cotacao_manual_ativa(chat_id):

                teclado = teclado_cotacao_manual(
                    cliente["direcao"]
                )

            else:

                teclado = teclado_cotacao_disponivel(
                    cliente["direcao"]
                )

        else:

            if calculadora <= 3:
                teclado = teclado_brasil_venezuela()
            else:
                teclado = teclado_venezuela_brasil()

        enviar_mensagem(
            chat_id,
            mensagem,
            teclado
        )

        clientes[chat_id] = {
            "etapa": "cotacao_disponivel",
            "direcao": cliente["direcao"],
            "ultima_cotacao_id": cliente.get("ultima_cotacao_id")
        }

        return True

    except Exception as erro:

        print("\nERRO AO CALCULAR:")
        print(erro)

        enviar_mensagem(
            chat_id,
            "❌ No conseguí realizar el cálculo.\n\n"
            "Por favor escribe únicamente en números el valor solicitado; o selecciona en las opciones de abajo ⬇️⬇️ o en el menú lateral ↖️↖️ alguna otra opción."
        )

        return True


# ============================================================
# PROCESSAMENTO DAS MENSAGENS
# ============================================================

def iniciar_novo_fluxo(chat_id):

    try:

        conversa_id = obter_conversa_por_chat_id(chat_id)

        if not conversa_id:
            raise ValueError("Conversa não encontrada.")

        operacao_ativa = obter_operacao_ativa_conversa(
            conversa_id
        )

        if operacao_ativa:

            enviar_mensagem(
                chat_id,
                "⚠️ Tu operación actual todavía está en proceso. "
                "No es posible iniciar una nueva cotización "
                "hasta que la operación sea finalizada o cancelada."
            )

            return False

        atualizar_status_conversa(
            conversa_id,
            "bot"
)

        atualizar_fluxo_cotacao(
            conversa_id,
            False
        )

        clientes.pop(chat_id, None)

        enviar_mensagem(
            chat_id,
            "¡Hola! 👋 Bienvenido al bot secuencial automatizado de 🔰MiguelFM Remesas."
        )

        enviar_mensagem(
            chat_id,
            mensagem_taxas_publicadas()
        )

        enviar_mensagem(
            chat_id,
            "Por favor selecciona en las opciones abajo ⬇️⬇️⬇️ lo que deseas hacer.",
            teclado_inicio()
        )

        return True

    except Exception as erro:

        print(f"ERRO AO INICIAR NOVO FLUXO: {erro}")

        enviar_mensagem(
            chat_id,
            "❌ No fue posible iniciar una nueva cotización. Por favor, intenta nuevamente."
        )

        return False


def processar_mensagem(chat_id, texto):

    # Normaliza espaços acidentais enviados pelo Telegram.
    texto = texto.strip()
    
    if texto == "🆕 Iniciar nueva cotización":
        iniciar_novo_fluxo(chat_id)
        return True

    if texto == "💬 Hablar con un asesor":

        try:

            conversa_id = obter_conversa_por_chat_id(chat_id)

            if not conversa_id:
                raise ValueError("Conversa não encontrada.")

            atualizar_status_conversa(
                conversa_id,
                "manual"
            )

            atualizar_fluxo_cotacao(
                conversa_id,
                False
            )

            clientes.pop(chat_id, None)

            enviar_mensagem(
                chat_id,
                "👤 Has solicitado atención personal. "
                "Puedes enviar tu mensaje aquí y Miguel te atenderá. "
                "También puedes contactarlo directamente: "
                "https://wa.me/qr/BYH3M7JCHI7DA1",
                teclado_pos_operacao()
            )

        except Exception as erro:

            print(f"ERRO AO SOLICITAR ATENDIMENTO: {erro}")

            enviar_mensagem(
                chat_id,
                "❌ No fue posible solicitar atención. Intenta nuevamente."
            )

        return True
        
    # ========================================================
    # FLUXO DE COTAÇÃO DENTRO DO ATENDIMENTO MANUAL
    # ========================================================

    if texto == "💱 Nueva cotización":

        try:

            conversa_id = obter_conversa_por_chat_id(chat_id)

            if not conversa_id:
                raise ValueError("Conversa não encontrada.")

            conversa = obter_dados_conversa(conversa_id)

            if not conversa or conversa["status"] != "manual":
                return False

            atualizar_fluxo_cotacao(
                conversa_id,
                True
            )

            
            atualizar_estado_fluxo_cotacao(
                conversa_id,
                stage="awaiting_direction"
            )
            
            clientes.pop(chat_id, None)

            enviar_mensagem(
                chat_id,
                "💱 *Nueva cotización*\n\n"
                "Selecciona la dirección de la remesa:",
                teclado_direcao_cotacao_manual()
            )

        except Exception as erro:

            print(
                f"ERRO AO INICIAR COTAÇÃO MANUAL: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ No fue posible iniciar una nueva cotización. "
                "Por favor, intenta nuevamente."
            )

        return True

    # --------------------------------------------------------
    # SAIR DO FLUXO DE COTAÇÃO E VOLTAR À ATENÇÃO MANUAL
    # --------------------------------------------------------

    if texto == "🔙 Volver a la atención":

        try:

            conversa_id = obter_conversa_por_chat_id(chat_id)

            if conversa_id:

                atualizar_fluxo_cotacao(
                    conversa_id,
                    False
                )

            clientes.pop(chat_id, None)

            enviar_mensagem(
                chat_id,
                "Volviste a la atención manual. "
                "Puedes enviar la información pendiente por este chat.",
                teclado_atendimento_manual()
            )

        except Exception as erro:

            print(
                f"ERRO AO ENCERRAR FLUXO DE COTAÇÃO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ No fue posible volver a la atención manual. "
                "Por favor, intenta nuevamente."
            )

        return True

    # ========================================================
    # PRIORIDADE ABSOLUTA — FALAR COM MIGUEL
    #
    # Deve funcionar independentemente do estado atual:
    # menu principal, menu de cotização ou aguardando valor.
    #
    # O startswith() evita que pequenas diferenças posteriores
    # no texto do botão façam a mensagem cair no calculador.
    # ========================================================

    if texto.startswith("👤 Hablar directamente con Miguel"):

        clientes.pop(chat_id, None)

        enviar_mensagem(
            chat_id,
            "👤 Para hablar directamente con Miguel, "
            "toca en el siguiente enlace: https://wa.me/qr/BYH3M7JCHI7DA1"
        )

        return True

    # --------------------------------------------------------
    # START — PRIORIDADE MÁXIMA
    # Cancela qualquer operação em andamento.
    # --------------------------------------------------------

    if texto == "/start":
        iniciar_novo_fluxo(chat_id)
        return True
    
    # --------------------------------------------------------
    # COTIZACIÓN — PRIORIDADE MÁXIMA
    # Cancela qualquer operação em andamento.
    # Vai diretamente para escolha da direção.
    # --------------------------------------------------------

    if texto == "/cotizacion":

        clientes.pop(chat_id, None)

        enviar_mensagem(
            chat_id,
            "Selecciona el tipo de cotización:",
            teclado_cotizacion()
        )

        return True

    # --------------------------------------------------------
    # ATENDENTE — PRIORIDADE MÁXIMA
    # Cancela qualquer operação em andamento.
    # --------------------------------------------------------

    if texto == "/atendiente":

        clientes.pop(chat_id, None)

        enviar_mensagem(
            chat_id,
            "👤 Para hablar directamente con Miguel, "
            "toca en el siguiente enlace: https://wa.me/qr/BYH3M7JCHI7DA1"
        )

        return True

    # --------------------------------------------------------
    # AYUDA — PRIORIDADE MÁXIMA
    # Cancela qualquer operação em andamento.
    # --------------------------------------------------------

    if texto == "/ayuda":

        clientes.pop(chat_id, None)

        enviar_mensagem(
            chat_id,
            "ℹ️ *Ayuda e información*\n\n"
            "Selecciona una opción del menú para solicitar una cotización "
            "o hablar directamente con Miguel."
        )

        return True

    # --------------------------------------------------------
    # INICIAR OPERAÇÃO — VER DADOS PARA PAGAR
    # --------------------------------------------------------

    if texto == "💳 Ver datos para pagar":

        try:

            cliente = clientes.get(chat_id)

            if not cliente or not cliente.get("ultima_cotacao_id"):

                cotacao = recuperar_ultima_cotacao_cliente(
                    chat_id
                )

                if not cotacao:

                    enviar_mensagem(
                        chat_id,
                        "❌ No encontré una cotización disponible. "
                        "Por favor, realiza una nueva cotización."
                    )

                    return True

                cliente = clientes.get(chat_id)

            direcao = cliente.get("direcao")

            if direcao not in (
                "brasil_venezuela",
                "venezuela_brasil"
            ):
                raise ValueError(
                    "No fue posible identificar la dirección de la remesa."
                )

            # ------------------------------------------------
            # RECUPERAR DADOS DE PAGAMENTO DO RAILWAY
            # ------------------------------------------------

            if direcao == "brasil_venezuela":

                mensagem_pagamento = __import__("os").getenv(
                    "REMITFLOW_PIX_MESSAGE"
                )

                if not mensagem_pagamento:
                    raise ValueError(
                        "Variable REMITFLOW_PIX_MESSAGE no configurada."
                    )

                mensagens_pagamento = [
                    mensagem_pagamento
                ]

            else:

                mensagem_bancaria = __import__("os").getenv(
                    "REMITFLOW_VE_BANK_MESSAGE"
                )

                mensagem_pago_movil = __import__("os").getenv(
                    "REMITFLOW_VE_PAGO_MOVIL_MESSAGE"
                )

                if not mensagem_bancaria or not mensagem_pago_movil:
                    raise ValueError(
                        "Faltan variables de pago para Venezuela → Brasil."
                    )

                mensagens_pagamento = [
                    mensagem_bancaria,
                    mensagem_pago_movil
                ]

            # ------------------------------------------------
            # LOCALIZAR CONVERSA
            # ------------------------------------------------

            conversa_id = obter_conversa_por_chat_id(
                chat_id
            )

            if not conversa_id:
                raise ValueError(
                    "Conversa não encontrada."
                )

            # ------------------------------------------------
            # CRIAR OU REUTILIZAR OPERAÇÃO
            # ------------------------------------------------

            operation_id, quote_ids = criar_operacao_com_cotacoes_recentes(
                conversa_id
            )

            # ------------------------------------------------
            # ATUALIZAR STATUS DA OPERAÇÃO
            # SOMENTE SE AINDA ESTIVER CREATED
            # ------------------------------------------------

            operacao = obter_operacao_ativa_conversa(
                conversa_id
            )

            if operacao and operacao["id"] == operation_id:

                if operacao["status"] == "created":

                    atualizar_status_operacao(
                        operation_id,
                        "awaiting_payment"
                    )

            # ------------------------------------------------
            # ORIENTAÇÕES GERAIS AO CLIENTE
            # ------------------------------------------------

            mensagem_orientacao = (
                "✅ *Tu solicitud de remesa ha sido registrada.*\n\n"
                "Para continuar, envía por este chat:\n\n"
                "1️⃣ El comprobante del pago realizado.\n"
                "2️⃣ Los datos de la persona que recibirá el dinero.\n\n"
                "Puedes enviar la información en varios mensajes. "
                "Aceptamos texto, fotografías y documentos.\n\n"
                "Después de enviar la información, espera la revisión "
                "y confirmación de Miguel.\n\n"
                "Si necesitas aclarar algo, puedes escribir directamente "
                "por este mismo chat."
            )

            if not enviar_mensagem(
                chat_id,
                mensagem_orientacao,
                parse_mode="Markdown"
            ):
                raise RuntimeError(
                    "No fue posible enviar las instrucciones generales."
                )

            # ------------------------------------------------
            # ENVIAR DADOS DE PAGAMENTO
            # CADA DADO EN UN MENSAJE INDEPENDIENTE
            # SIN MARKDOWN
            # ------------------------------------------------

            for mensagem_pagamento in mensagens_pagamento:

                if not enviar_mensagem(
                    chat_id,
                    mensagem_pagamento,
                    parse_mode=None
                ):
                    raise RuntimeError(
                        "No fue posible enviar los datos de pago."
                    )

            print(
                f"Instruções e dados de pagamento enviados "
                f"para a operação {operation_id}."
            )

            # ------------------------------------------------
            # TRANSFERIR CONVERSA PARA ATENDIMENTO MANUAL
            # SOMENTE APÓS ENVIAR TODAS AS INSTRUÇÕES
            # ------------------------------------------------

            atualizar_status_conversa(
                conversa_id,
                "manual"
            )

            criar_evento_operacao(
                conversation_id=conversa_id,
                operation_id=operation_id,
                event_type="conversation_manual",
                description="La conversación pasó a atención manual.",
                actor_type="bot"
            )

            # ------------------------------------------------
            # ENCERRAR FLUXO DE COTAÇÃO
            # E RESTAURAR O TECLADO DE ATENDIMENTO MANUAL
            # ------------------------------------------------

            atualizar_fluxo_cotacao(
                conversa_id,
                False
            )

            clientes.pop(chat_id, None)

            enviar_mensagem(
                chat_id,
                "✅ Los datos de pago fueron enviados. "
                "Ahora puedes enviar el comprobante y los datos "
                "de la persona que recibirá el dinero.",
                teclado_atendimento_manual()
            )

            print(
                f"Conversa {conversa_id} permanece em "
                f"atendimento manual. Fluxo de cotação encerrado."
            )

        except OperacaoAbertaError as erro:

            print(
                f"OPERAÇÃO NÃO INICIADA: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "⚠️ Ya tienes una operación en curso.\n\n"
                "Para iniciar una nueva operación, "
                "primero debemos finalizar o cancelar "
                "la solicitud anterior.\n\n"
                "Por favor, comunícate directamente con Miguel."
            )

        except Exception as erro:

            print(
                f"ERRO AO INICIAR OPERAÇÃO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ No fue posible completar el envío de las instrucciones "
                "en este momento.\n\n"
                "Por favor, comunícate directamente con Miguel."
            )

        return True
        
    # --------------------------------------------------------
    # VOLVER
    # Se estiver dentro de uma direção, retorna ao menu
    # daquela direção.
    # Caso contrário, retorna ao menu principal.
    # --------------------------------------------------------

    if texto == "🔙 Volver":

        cliente = clientes.get(chat_id)

        if cliente and cliente.get("direcao") == "brasil_venezuela":

            enviar_mensagem(
                chat_id,
                "🇧🇷➡️🇻🇪 *Brasil → Venezuela*\n\n"
                "Selecciona el tipo de cotización:",
                teclado_brasil_venezuela()
            )

        elif cliente and cliente.get("direcao") == "venezuela_brasil":

            enviar_mensagem(
                chat_id,
                "🇻🇪➡️🇧🇷 *Venezuela → Brasil*\n\n"
                "Selecciona el tipo de cotización:",
                teclado_venezuela_brasil()
            )

        else:

            enviar_mensagem(
                chat_id,
                "Volviendo al menú principal...",
                teclado_inicio()
            )

        clientes.pop(chat_id, None)

        return True

    # --------------------------------------------------------
    # CLIENTE JÁ ESTÁ EM UMA CALCULADORA
    # --------------------------------------------------------

    if chat_id in clientes:

        if clientes[chat_id]["etapa"] == "aguardando_valor":
            return processar_calculo(chat_id, texto)

    # --------------------------------------------------------
    # BRASIL → VENEZUELA
    # --------------------------------------------------------

    if texto == "🇧🇷➡️🇻🇪 Cotización Brasil → Venezuela":

        clientes[chat_id] = {
            "etapa": "menu",
            "direcao": "brasil_venezuela"
        }
        
        if cotacao_manual_ativa(chat_id):

            conversa_id = obter_conversa_por_chat_id(chat_id)

            atualizar_estado_fluxo_cotacao(
                conversa_id,
                stage="awaiting_calculator",
                direction="brasil_venezuela"
    )
            
        if cotacao_manual_ativa(chat_id):

            teclado = teclado_brasil_venezuela_manual()

        else:

            teclado = teclado_brasil_venezuela()

        enviar_mensagem(
            chat_id,
            "🇧🇷➡️🇻🇪 *Brasil → Venezuela*\n\n"
            "Selecciona el tipo de cotización:",
            teclado
        )

        return True

    if texto == "💵 Reais a enviar para VZLA":

        pedir_valor(chat_id, 1)

        return True

    if texto == "💵 Dólar BCV a recibir en VZLA":

        pedir_valor(chat_id, 2)

        return True

    if texto == "🇻🇪 Bolívares a recibir en VZLA":

        pedir_valor(chat_id, 3)

        return True

    # --------------------------------------------------------
    # VENEZUELA → BRASIL
    # --------------------------------------------------------

    if texto == "🇻🇪➡️🇧🇷 Cotización Venezuela → Brasil":

        clientes[chat_id] = {
            "etapa": "menu",
            "direcao": "venezuela_brasil"
        }
        
        if cotacao_manual_ativa(chat_id):

            conversa_id = obter_conversa_por_chat_id(chat_id)

            atualizar_estado_fluxo_cotacao(
                conversa_id,
                stage="awaiting_calculator",
                direction="venezuela_brasil"
                )
            
        if cotacao_manual_ativa(chat_id):

            teclado = teclado_venezuela_brasil_manual()

        else:

            teclado = teclado_venezuela_brasil()

        enviar_mensagem(
            chat_id,
            "🇻🇪➡️🇧🇷 *Venezuela → Brasil*\n\n"
            "Selecciona el tipo de cotización:",
            teclado
        )

        return True

    if texto == "💵 Equivalente en Dólares BCV a convertir en Reais":
        pedir_valor(chat_id, 4)

        return True

    if texto == "🇻🇪 Bolívares a enviar desde Vzla":

        pedir_valor(chat_id, 5)

        return True

    if texto == "🇧🇷 Reais a recibir en Brasil":

        pedir_valor(chat_id, 6)

        return True

    
    # --------------------------------------------------------
    # MENSAGEM NÃO RECONHECIDA
    # --------------------------------------------------------

    cliente = clientes.get(chat_id)

    if cliente and cliente.get("direcao") == "brasil_venezuela":

        teclado = teclado_brasil_venezuela()

    elif cliente and cliente.get("direcao") == "venezuela_brasil":

        teclado = teclado_venezuela_brasil()

    else:

        teclado = teclado_inicio()

    enviar_mensagem(
        chat_id,
        "🤖 No conseguí identificar tu mensaje.\n\n"
        "Por favor, selecciona una de las opciones disponibles "
        "en el menú de abajo ⬇️ para continuar con tu atención.",
        teclado
    )

    return True


def processar_mensagem_manual(mensagem):
    """
    Registra mensagens recebidas durante o atendimento manual.

    Não interpreta o conteúdo nem presume que arquivos
    sejam comprovantes.

    Mensagens vinculadas a uma operação ativa começam
    com a classificação pending.
    """

    chat_id = mensagem["chat"]["id"]
    usuario = mensagem.get("from", {})

    telegram_user_id = usuario.get("id")

    if not telegram_user_id:
        print("ERRO: mensagem sem identificador do usuário.")
        return False

    # --------------------------------------------------------
    # IDENTIFICAR O TIPO DE MENSAGEM
    # --------------------------------------------------------

    message_type = None
    content = mensagem.get("text")
    arquivo = None

    if mensagem.get("photo"):

        arquivo = mensagem["photo"][-1]
        message_type = "photo"
        content = mensagem.get("caption")

    elif mensagem.get("document"):

        arquivo = mensagem["document"]
        message_type = "document"
        content = mensagem.get("caption")

    elif mensagem.get("voice"):

        arquivo = mensagem["voice"]
        message_type = "voice"
        content = mensagem.get("caption")

    elif mensagem.get("audio"):

        arquivo = mensagem["audio"]
        message_type = "audio"
        content = mensagem.get("caption")
        
    elif mensagem.get("text") is not None:

        message_type = "text"

    else:

        print(
            f"Mensagem não suportada no atendimento manual: {chat_id}"
        )

        return False

    # --------------------------------------------------------
    # CADASTRAR CLIENTE E CONVERSA
    # --------------------------------------------------------

    customer_id = salvar_cliente(
        telegram_user_id=telegram_user_id,
        username=usuario.get("username"),
        first_name=usuario.get("first_name"),
        last_name=usuario.get("last_name")
    )

    conversation_id = obter_ou_criar_conversa(
        customer_id,
        chat_id
    )

    conversa = obter_dados_conversa(conversation_id)

    if not conversa or conversa["status"] != "manual":
        return False

    # --------------------------------------------------------
    # LOCALIZAR OPERAÇÃO ATIVA
    # --------------------------------------------------------

    operacao = obter_operacao_ativa_conversa(
        conversation_id
    )

    operation_id = None
    message_classification = None

    if operacao:

        operation_id = operacao["id"]
        message_classification = "pending"

    # --------------------------------------------------------
    # METADADOS DO ARQUIVO
    # --------------------------------------------------------

    file_id = None
    file_unique_id = None
    file_name = None
    mime_type = None
    file_size = None

    if arquivo:

        file_id = arquivo.get("file_id")
        file_unique_id = arquivo.get("file_unique_id")
        file_size = arquivo.get("file_size")

        if message_type in ("document", "audio"):

            file_name = arquivo.get("file_name")
            mime_type = arquivo.get("mime_type")

        elif message_type == "voice":

            mime_type = arquivo.get("mime_type")

        if not file_id:

            print(
                "ERRO: arquivo recebido sem file_id."
            )

            return False

    # --------------------------------------------------------
    # REGISTRAR MENSAGEM
    # --------------------------------------------------------

    mensagem_id = salvar_mensagem(
        conversation_id=conversation_id,
        telegram_message_id=mensagem.get("message_id"),
        direction="incoming",
        message_type=message_type,
        content=content,
        file_id=file_id,
        sender_type="customer",
        sender_telegram_user_id=telegram_user_id,
        file_unique_id=file_unique_id,
        file_name=file_name,
        mime_type=mime_type,
        file_size=file_size,
        operation_id=operation_id,
        message_classification=message_classification
    )

    print(
        f"Mensagem recebida no atendimento manual. "
        f"Mensagem ID: {mensagem_id} | "
        f"Operação ID: {operation_id} | "
        f"Tipo: {message_type} | "
        f"Classificação: {message_classification}"
    )
    
    if operation_id is not None:

        atualizar_painel_operacao_selecionada(
            operation_id
        )

        if message_type in ("photo", "document", "voice", "audio"):

            teclado = None

            if message_type in ("photo", "document"):

                teclado = {
                    "inline_keyboard": [
                        [
                            {
                                "text": "📎 Selecionar como comprovante",
                                "callback_data": (
                                    f"admin:comprovante:{mensagem_id}"
                                )
                            }
                        ]
                    ]
                }
                
            try:

                enviar_arquivo_pendente(
                    int(ADMIN_TELEGRAM_USER_ID),
                    {
                        "id": mensagem_id,
                        "message_type": message_type,
                        "file_id": file_id,
                        "first_name": usuario.get("first_name"),
                        "last_name": usuario.get("last_name"),
                        "operation_id": operation_id
                    },
                    teclado=teclado
                )

            except Exception as erro:

                print(
                    f"ERRO AO ENVIAR NOVO ARQUIVO "
                    f"DA OPERAÇÃO {operation_id}: {erro}"
                )

    return True


def processar_comprovante(mensagem):

    chat_id = mensagem["chat"]["id"]
    usuario = mensagem.get("from", {})

    telegram_user_id = usuario.get("id")

    if not telegram_user_id:
        print("ERRO: mensagem sem identificador do usuário.")
        return

    # --------------------------------------------------------
    # IDENTIFICAR O ARQUIVO RECEBIDO
    # --------------------------------------------------------

    arquivo = None
    message_type = None
    file_name = None
    mime_type = None

    if mensagem.get("photo"):

        arquivo = mensagem["photo"][-1]
        message_type = "photo"

    elif mensagem.get("document"):

        arquivo = mensagem["document"]
        message_type = "document"

        file_name = arquivo.get("file_name")
        mime_type = arquivo.get("mime_type")

    else:
        return

    file_id = arquivo.get("file_id")
    file_unique_id = arquivo.get("file_unique_id")
    file_size = arquivo.get("file_size")

    if not file_id:
        print("ERRO: arquivo recebido sem file_id.")
        return

    # --------------------------------------------------------
    # CADASTRAR CLIENTE E CONVERSA
    # --------------------------------------------------------

    customer_id = salvar_cliente(
        telegram_user_id=telegram_user_id,
        username=usuario.get("username"),
        first_name=usuario.get("first_name"),
        last_name=usuario.get("last_name")
    )

    conversation_id = obter_ou_criar_conversa(
        customer_id,
        chat_id
    )

    # --------------------------------------------------------
    # LOCALIZAR OPERAÇÃO ATIVA
    # --------------------------------------------------------

    operacao = obter_operacao_ativa_conversa(
        conversation_id
    )

    if not operacao:

        enviar_mensagem(
            chat_id,
            "⚠️ Recibimos tu archivo, pero no encontramos "
            "una operación de remesa pendiente asociada.\n\n"
            "Por favor, comunícate directamente con Miguel "
            "para continuar con la atención."
        )

        print(
            f"AVISO: comprovante recebido sem operação ativa. "
            f"Conversa ID: {conversation_id}"
        )

        return

    operation_id = operacao["id"]

    # --------------------------------------------------------
    # REGISTRAR COMPROVANTE VINCULADO À OPERAÇÃO
    # --------------------------------------------------------

    mensagem_id = salvar_mensagem(
        conversation_id=conversation_id,
        telegram_message_id=mensagem.get("message_id"),
        direction="incoming",
        message_type=message_type,
        content=mensagem.get("caption"),
        file_id=file_id,
        sender_type="customer",
        sender_telegram_user_id=telegram_user_id,
        file_unique_id=file_unique_id,
        file_name=file_name,
        mime_type=mime_type,
        file_size=file_size,
        message_classification="pending",
        operation_id=operation_id
    )

    # --------------------------------------------------------
    # ATUALIZAR STATUS DA OPERAÇÃO
    # --------------------------------------------------------

    if operacao["status"] in ("created", "awaiting_payment"):

        atualizar_status_operacao(
            operation_id,
            "proof_received"
        )

    # --------------------------------------------------------
    # REGISTRAR EVENTO NO HISTÓRICO
    # --------------------------------------------------------

    criar_evento_operacao(
        conversation_id=conversation_id,
        operation_id=operation_id,
        event_type="proof_received",
        description="El cliente envió un comprobante.",
        actor_type="customer",
        actor_telegram_user_id=telegram_user_id,
        metadata={
            "message_id": mensagem_id,
            "message_type": message_type,
            "file_name": file_name,
            "mime_type": mime_type,
            "file_size": file_size
        }
    )

    print(
        f"Comprovante vinculado à operação. "
        f"Mensagem ID: {mensagem_id} | "
        f"Operação ID: {operation_id} | "
        f"Tipo: {message_type}"
    )
    
    atualizar_painel_operacao_selecionada(
        operation_id
    )

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "📎 Selecionar como comprovante",
                    "callback_data": (
                        f"admin:comprovante:{mensagem_id}"
                    )
                }
            ]
        ]
    }

    try:

        enviar_arquivo_pendente(
            int(ADMIN_TELEGRAM_USER_ID),
            {
                "id": mensagem_id,
                "message_type": message_type,
                "file_id": file_id,
                "first_name": usuario.get("first_name"),
                "last_name": usuario.get("last_name"),
                "operation_id": operation_id
            },
            teclado=teclado
        )

    except Exception as erro:

        print(
            f"ERRO AO ENVIAR COMPROVANTE "
            f"DA OPERAÇÃO {operation_id}: {erro}"
        )

    # --------------------------------------------------------
    # CONFIRMAR RECEBIMENTO AO CLIENTE
    # --------------------------------------------------------

    enviar_mensagem(
        chat_id,
        "✅ Hemos recibido tu archivo correctamente.\n\n"
        "Tu comprobante será revisado. "
        "En breve continuaremos con tu atención."
    )


def teclado_navegacao_admin():
    return {
        "keyboard": [
            [{"text": "📥 Operações pendentes"}],
            [{"text": "💳 Recebimentos"}],
            [{"text": "🏠 Painel administrativo"}]
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False,
        "is_persistent": True
    }


def enviar_navegacao_admin(chat_id):

    enviar_mensagem(
        chat_id,
        "🧭 Navegação administrativa disponível abaixo.",
        teclado=teclado_navegacao_admin(),
        parse_mode=None
    )


def formatar_data_hora_local(data):

    if not data:
        return "Data não disponível"

    fuso_brasil = ZoneInfo("America/Sao_Paulo")

    if data.tzinfo is None:
        data = data.replace(
            tzinfo=ZoneInfo("UTC")
        )

    return data.astimezone(
        fuso_brasil
    ).strftime("%d/%m/%Y às %H:%M")


def enviar_painel_administrativo(chat_id):

    limpar_painel_operacao_admin(chat_id)
    limpar_painel_recebimento_admin(chat_id)

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "📥 Operações pendentes",
                    "callback_data": "admin:operacoes"
                }
            ],
            [
                {
                    "text": "💳 Recebimentos",
                    "callback_data": "admin:recebimentos"
                }
            ],
            [
                {
                    "text": "📊 Estatísticas financeiras",
                    "callback_data": "admin:estatisticas"
                }
            ]
        ]
    }

    enviar_mensagem(
        chat_id,
        "🛠️ PAINEL ADMINISTRATIVO\n\n"
        "Selecione abaixo o que deseja consultar:",
        teclado=teclado,
        parse_mode=None
    )
    
    enviar_navegacao_admin(chat_id)


def formatar_valor_estatistica(valor):
    valor = float(valor or 0)

    return (
        f"R$ {valor:,.2f}"
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )


def enviar_estatisticas_financeiras(chat_id):

    estatisticas = obter_estatisticas_financeiras()

    partes = [
        "📊 ESTATÍSTICAS FINANCEIRAS",
        "",
        "Resumo dos períodos:",
        ""
    ]

    periodos = []

    for item in estatisticas:

        partes.append(
            f"📅 {item['descricao']}"
        )

        partes.append(
            f"Operações: {item['operacoes']}"
        )

        partes.append(
            f"Volume: {formatar_valor_estatistica(item['volume_brl'])}"
        )

        partes.append(
            f"Lucro: {formatar_valor_estatistica(item['lucro_brl'])}"
        )

        partes.append("")

        periodos.append({
            "text": item["descricao"],
            "callback_data": (
                f"admin:estatisticas_periodo:{item['periodo']}"
            )
        })

    teclado = {
        "inline_keyboard": [
            [botao]
            for botao in periodos
        ] + [
            [
                {
                    "text": "🏠 Voltar ao painel",
                    "callback_data": "admin:inicio"
                }
            ]
        ]
    }

    enviar_mensagem(
        chat_id,
        "\n".join(partes),
        teclado=teclado,
        parse_mode=None
    )


def enviar_detalhamento_estatistica(chat_id, periodo):

    estatisticas = obter_estatisticas_financeiras()

    item = next(
        (
            registro
            for registro in estatisticas
            if registro["periodo"] == periodo
        ),
        None
    )

    if not item:
        enviar_mensagem(
            chat_id,
            "⚠️ Período estatístico não encontrado.",
            parse_mode=None
        )
        return

    partes = [
        f"📊 DETALHAMENTO — {item['descricao'].upper()}",
        "",
        f"Operações: {item['operacoes']}",
        f"Volume total: {formatar_valor_estatistica(item['volume_brl'])}",
        f"Lucro total: {formatar_valor_estatistica(item['lucro_brl'])}",
        "",
        "🇧🇷 Brasil → Venezuela",
        f"Operações: {item['operacoes_brasil_venezuela']}",
        f"Volume: {formatar_valor_estatistica(item['volume_brasil_venezuela'])}",
        f"Lucro: {formatar_valor_estatistica(item['lucro_brasil_venezuela'])}",
        "",
        "🇻🇪 Venezuela → Brasil",
        f"Operações: {item['operacoes_venezuela_brasil']}",
        f"Volume: {formatar_valor_estatistica(item['volume_venezuela_brasil'])}",
        f"Lucro: {formatar_valor_estatistica(item['lucro_venezuela_brasil'])}"
    ]

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "⬅️ Voltar às estatísticas",
                    "callback_data": "admin:estatisticas"
                }
            ],
            [
                {
                    "text": "🏠 Voltar ao painel",
                    "callback_data": "admin:inicio"
                }
            ]
        ]
    }

    enviar_mensagem(
        chat_id,
        "\n".join(partes),
        teclado=teclado,
        parse_mode=None
    )


def processar_callback_admin(callback_query):

    mensagem = callback_query.get("message", {})
    usuario = callback_query.get("from", {})

    mensagem_admin = {
        "chat": mensagem.get("chat", {}),
        "from": usuario
    }

    if not eh_administrador(mensagem_admin):
        return False

    chat_id = mensagem.get("chat", {}).get("id")
    callback_id = callback_query.get("id")
    callback_data = callback_query.get("data")

    if not chat_id or not callback_id:
        return False

    try:

        requests.post(
            f"{BASE_URL}/answerCallbackQuery",
            data={
                "callback_query_id": callback_id
            },
            timeout=20
        )

    except Exception as erro:

        print(
            f"ERRO AO RESPONDER CLIQUE ADMINISTRATIVO: {erro}"
        )
        
    if callback_data and callback_data.startswith(
        "admin:concluir_iniciar:"
    ):

        try:

            operation_id = int(callback_data.split(":")[-1])
            message_id = mensagem.get("message_id")
            admin_id = usuario.get("id")

            if (
                operation_id <= 0
                or not message_id
                or not admin_id
            ):
                raise ValueError("Dados da solicitação inválidos.")

            painel = obter_painel_operacao_admin(chat_id)

            if (
                not painel
                or painel["operation_id"] != operation_id
                or painel["telegram_message_id"] != message_id
            ):
                raise ValueError(
                    "Este painel não corresponde à operação selecionada."
                )

            operacao = obter_operacao(operation_id)

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao["status"] in ("completed", "cancelled"):
                raise ValueError("Esta operação já está encerrada.")

            teclado = {
                "inline_keyboard": [
                    [
                        {
                            "text": "✅ Confirmar conclusão",
                            "callback_data": (
                                f"admin:concluir_confirmar:{operation_id}"
                            )
                        }
                    ],
                    [
                        {
                            "text": "↩️ Voltar sem concluir",
                            "callback_data": (
                                f"admin:concluir_voltar:{operation_id}"
                            )
                        }
                    ]
                ]
            }

            resposta = requests.post(
                f"{BASE_URL}/editMessageText",
                data={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": (
                        "⚠️ CONFIRMAR CONCLUSÃO DA OPERAÇÃO\n\n"
                        f"Operação: #{operation_id}\n\n"
                        "Ao confirmar:\n"
                        "• A operação será encerrada definitivamente.\n"
                        "• Os lançamentos financeiros serão registrados "
                        "conforme as cotações válidas.\n"
                        "• Será criado um evento no histórico.\n\n"
                        "Essa ação não poderá ser desfeita pelo painel.\n\n"
                        "Deseja realmente concluir?"
                    ),
                    "reply_markup": json.dumps(teclado)
                },
                timeout=40
            )

            resposta.raise_for_status()

            resultado = resposta.json()

            if not resultado.get("ok"):
                raise RuntimeError(
                    f"Telegram recusou a atualização: {resultado}"
                )

        except Exception as erro:

            print(
                f"ERRO AO INICIAR CONCLUSÃO DA OPERAÇÃO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível iniciar a conclusão: {erro}",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith(
        "admin:concluir_voltar:"
    ):

        try:

            operation_id = int(callback_data.split(":")[-1])
            message_id = mensagem.get("message_id")

            if operation_id <= 0 or not message_id:
                raise ValueError("Dados inválidos.")

            painel = obter_painel_operacao_admin(chat_id)

            if (
                not painel
                or painel["operation_id"] != operation_id
                or painel["telegram_message_id"] != message_id
            ):
                raise ValueError(
                    "Este painel não corresponde à operação selecionada."
                )

            processar_selecao_operacao(
                chat_id,
                operation_id,
                message_id_painel=message_id,
                enviar_navegacao=False
            )

        except Exception as erro:

            print(
                f"ERRO AO VOLTAR DA CONFIRMAÇÃO DE CONCLUSÃO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível voltar ao painel: {erro}",
                parse_mode=None
            )

    elif callback_data and callback_data.startswith(
        "admin:concluir_confirmar:"
    ):

        try:

            operation_id = int(callback_data.split(":")[-1])
            message_id = mensagem.get("message_id")
            admin_id = usuario.get("id")

            if (
                operation_id <= 0
                or not message_id
                or not admin_id
            ):
                raise ValueError("Dados de confirmação inválidos.")

            painel = obter_painel_operacao_admin(chat_id)

            if (
                not painel
                or painel["operation_id"] != operation_id
                or painel["telegram_message_id"] != message_id
            ):
                raise ValueError(
                    "Este painel não corresponde à operação selecionada."
                )

            resultado = finalizar_operacao_com_historico_financeiro(
                operation_id=operation_id,
                completed_by=admin_id
            )

        except Exception as erro:

            print(
                f"ERRO AO CONCLUIR OPERAÇÃO NO BANCO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                f"❌ Não foi possível concluir a operação: {erro}",
                parse_mode=None
            )

            return False

        partes = [
            "✅ OPERAÇÃO CONCLUÍDA",
            "",
            f"Operação: #{operation_id}",
            "",
            (
                "Lançamentos financeiros: "
                f"{resultado['financial_entries_count']}"
            ),
            ""
        ]

        if resultado["financial_entries"]:

            direcoes = {
                "brasil_venezuela": "Brasil → Venezuela",
                "venezuela_brasil": "Venezuela → Brasil"
            }

            for lancamento in resultado["financial_entries"]:

                partes.extend([
                    direcoes.get(
                        lancamento["direction"],
                        lancamento["direction"]
                    ),
                    (
                        "Resultado financeiro: R$ "
                        f"{lancamento['financial_result_brl']}"
                    ),
                    (
                        "Base em reais: R$ "
                        f"{lancamento['base_amount_brl']}"
                    ),
                    ""
                ])

            partes.append(
                "Resultado financeiro total: R$ "
                f"{resultado['financial_result_brl_total']}"
            )

        else:

            partes.append(
                "Nenhuma cotação válida foi encontrada. "
                "A operação foi concluída sem lançamento financeiro."
            )

        teclado = {
            "inline_keyboard": [
                [
                    {
                        "text": "📥 Operações pendentes",
                        "callback_data": "admin:operacoes"
                    }
                ],
                [
                    {
                        "text": "🏠 Voltar ao painel",
                        "callback_data": "admin:inicio"
                    }
                ]
            ]
        }

        try:

            resposta = requests.post(
                f"{BASE_URL}/editMessageText",
                data={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": "\n".join(partes),
                    "reply_markup": json.dumps(teclado)
                },
                timeout=40
            )

            resposta.raise_for_status()

            resposta_telegram = resposta.json()

            if not resposta_telegram.get("ok"):
                raise RuntimeError(
                    f"Telegram recusou a atualização: "
                    f"{resposta_telegram}"
                )

        except Exception as erro:

            print(
                "OPERAÇÃO CONCLUÍDA NO BANCO, "
                f"MAS HOUVE FALHA AO ATUALIZAR O TELEGRAM: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "\n".join(partes),
                teclado=teclado,
                parse_mode=None
            )

        finally:

            try:
                limpar_painel_operacao_admin(chat_id)

            except Exception as erro:

                print(
                    "ERRO AO LIMPAR PAINEL APÓS CONCLUSÃO: "
                    f"{erro}"
                )
            
    if callback_data == "admin:inicio":

        enviar_painel_administrativo(chat_id)

    elif callback_data == "admin:estatisticas":

        enviar_estatisticas_financeiras(chat_id)

    elif callback_data and callback_data.startswith(
        "admin:estatisticas_periodo:"
    ):

        periodo = callback_data.split(":")[-1]

        enviar_detalhamento_estatistica(
            chat_id,
            periodo
        )

    elif callback_data == "admin:operacoes":

        processar_comando_operacoes_pendentes(chat_id)
        
    elif callback_data and callback_data.startswith(
        "admin:cancelar_iniciar:"
    ):

        identificador = callback_data.split(":")[-1]

        try:

            operation_id = int(identificador)

            if operation_id <= 0:
                raise ValueError("Identificador de operação inválido.")

            operacao = obter_operacao(operation_id)

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao["status"] in ("completed", "cancelled"):
                raise ValueError(
                    "Esta operação já está encerrada."
                )

            telegram_message_id = enviar_mensagem(
                chat_id,
                "❌ SOLICITAÇÃO DE CANCELAMENTO\n\n"
                f"Operação: #{operation_id}\n\n"
                "Informe agora o motivo do cancelamento "
                "em uma única mensagem.\n\n"
                "⚠️ A operação ainda NÃO será cancelada. "
                "Você poderá revisar o motivo antes de confirmar.",
                parse_mode=None,
                retornar_message_id=True
            )

            if not telegram_message_id:
                raise RuntimeError(
                    "Não foi possível enviar a solicitação."
                )

            salvar_sessao_cancelamento_operacao(
                admin_chat_id=chat_id,
                operation_id=operation_id,
                requested_by=usuario.get("id"),
                stage="awaiting_reason",
                telegram_message_id=telegram_message_id
            )

        except Exception as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível iniciar o cancelamento: {erro}",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith(
        "admin:cancelar_confirmar:"
    ):

        try:

            operation_id = int(callback_data.split(":")[-1])
            admin_id = usuario.get("id")
            message_id = mensagem.get("message_id")

            if operation_id <= 0 or not admin_id or not message_id:
                raise ValueError("Dados de confirmação inválidos.")

            sessao = obter_sessao_cancelamento_operacao(
                chat_id
            )

            if not sessao:
                raise ValueError(
                    "A solicitação de cancelamento não está mais ativa."
                )

            if (
                sessao["requested_by"] != admin_id
                or sessao["operation_id"] != operation_id
                or sessao["stage"] != "confirming"
                or sessao["telegram_message_id"] != message_id
            ):
                raise ValueError(
                    "Esta confirmação não corresponde à solicitação ativa."
                )

            motivo = sessao["cancel_reason"]

            cancelamento_concluido = processar_comando_cancelar_operacao(
                chat_id,
                f"/cancelar_operacao {operation_id} {motivo}",
                admin_id
            )

            if cancelamento_concluido:

                limpar_sessao_cancelamento_operacao(
                    chat_id
                )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível confirmar o cancelamento: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO CONFIRMAR CANCELAMENTO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao confirmar o cancelamento.",
                parse_mode=None
            )

    elif callback_data and callback_data.startswith(
        "admin:cancelar_voltar:"
    ):

        try:

            operation_id = int(callback_data.split(":")[-1])
            admin_id = usuario.get("id")
            message_id = mensagem.get("message_id")

            if operation_id <= 0 or not admin_id or not message_id:
                raise ValueError("Dados da solicitação inválidos.")

            sessao = obter_sessao_cancelamento_operacao(
                chat_id
            )

            if not sessao:
                raise ValueError(
                    "A solicitação de cancelamento não está mais ativa."
                )

            if (
                sessao["requested_by"] != admin_id
                or sessao["operation_id"] != operation_id
                or sessao["stage"] != "confirming"
                or sessao["telegram_message_id"] != message_id
            ):
                raise ValueError(
                    "Esta solicitação não corresponde à confirmação ativa."
                )

            teclado = {
                "inline_keyboard": [
                    [
                        {
                            "text": "📋 Abrir operação",
                            "callback_data": (
                                f"admin:operacao:{operation_id}"
                            )
                        }
                    ],
                    [
                        {
                            "text": "📥 Operações pendentes",
                            "callback_data": "admin:operacoes"
                        }
                    ]
                ]
            }

            resposta = requests.post(
                f"{BASE_URL}/editMessageText",
                data={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": (
                        "↩️ CANCELAMENTO INTERROMPIDO\n\n"
                        f"Operação: #{operation_id}\n\n"
                        "A operação NÃO foi cancelada. "
                        "Nenhuma alteração foi realizada."
                    ),
                    "reply_markup": json.dumps(teclado)
                },
                timeout=40
            )

            resposta.raise_for_status()

            resultado = resposta.json()

            if not resultado.get("ok"):
                raise RuntimeError(
                    f"Telegram recusou a atualização: {resultado}"
                )
                
            limpar_sessao_cancelamento_operacao(
                chat_id
            )
            
        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível voltar: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO INTERROMPER CANCELAMENTO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao interromper o cancelamento.",
                parse_mode=None
            )

    elif callback_data and callback_data.startswith("admin:operacao:"):

        identificador = callback_data.split(":")[-1]

        try:
            operation_id = int(identificador)

            if operation_id <= 0:
                raise ValueError

            processar_selecao_operacao(chat_id, operation_id)

        except ValueError:

            enviar_mensagem(
                chat_id,
                "⚠️ Identificador de operação inválido.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:comprovante:"):

        identificador = callback_data.split(":")[-1]

        try:

            message_id = int(identificador)

            if message_id <= 0:
                raise ValueError

            processar_selecao_comprovante(
                chat_id,
                message_id
            )

        except ValueError:

            enviar_mensagem(
                chat_id,
                "⚠️ Identificador de mensagem inválido.",
                parse_mode=None
            )

    elif callback_data and callback_data.startswith("admin:abrir_recebimento:"):

        identificador = callback_data.split(":")[-1]

        try:

            payment_record_id = int(identificador)

            if payment_record_id <= 0:
                raise ValueError

            processar_reabertura_recebimento(
                chat_id,
                payment_record_id
            )

        except ValueError:

            enviar_mensagem(
                chat_id,
                "⚠️ Identificador de recebimento inválido.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar:"):

        identificador = callback_data.split(":")[-1]

        try:

            payment_record_id = int(identificador)
            message_id = mensagem.get("message_id")

            if payment_record_id <= 0 or not message_id:
                raise ValueError

            processar_inicio_recotacao_admin(
                chat_id,
                payment_record_id,
                message_id
            )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível iniciar o recálculo: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO INICIAR RECÁLCULO ADMINISTRATIVO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao iniciar o recálculo.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar_ref:"):

        identificadores = callback_data.split(":")

        try:

            if len(identificadores) != 4:
                raise ValueError("Identificadores inválidos.")

            payment_record_id = int(identificadores[2])
            quote_id = int(identificadores[3])
            message_id = mensagem.get("message_id")

            if (
                payment_record_id <= 0
                or quote_id <= 0
                or not message_id
            ):
                raise ValueError("Identificadores inválidos.")

            processar_selecao_referencia_recotacao(
                chat_id,
                payment_record_id,
                quote_id,
                message_id
            )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível selecionar a referência: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO SELECIONAR REFERÊNCIA DO RECÁLCULO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao selecionar a referência.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar_corrigir:"):

        try:

            payment_record_id = int(callback_data.split(":")[-1])
            message_id = mensagem.get("message_id")

            if payment_record_id <= 0 or not message_id:
                raise ValueError("Identificadores inválidos.")

            processar_corrigir_valor_recotacao_admin(
                chat_id,
                payment_record_id,
                message_id
            )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível corrigir o valor: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO VOLTAR PARA CORREÇÃO DO RECÁLCULO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao voltar para a correção.",
                parse_mode=None
            )

    elif callback_data and callback_data.startswith("admin:recotar_trocar_ref:"):

        try:

            payment_record_id = int(callback_data.split(":")[-1])
            message_id = mensagem.get("message_id")

            if payment_record_id <= 0 or not message_id:
                raise ValueError("Identificadores inválidos.")

            processar_trocar_referencia_recotacao_admin(
                chat_id,
                payment_record_id,
                message_id
            )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível trocar a referência: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO TROCAR REFERÊNCIA DO RECÁLCULO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao trocar a referência.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar_confirmar:"):

        try:

            payment_record_id = int(callback_data.split(":")[-1])
            message_id = mensagem.get("message_id")

            if payment_record_id <= 0 or not message_id:
                raise ValueError("Identificadores inválidos.")

            processar_confirmacao_recotacao_admin(
                chat_id,
                payment_record_id,
                message_id,
                usuario.get("id")
            )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível confirmar o recálculo: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO CONFIRMAR RECÁLCULO ADMINISTRATIVO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro durante a confirmação. "
                "Verifique o banco antes de tentar novamente.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar_enviar_pendente:"):

        try:

            payment_record_id = int(callback_data.split(":")[-1])

            if payment_record_id <= 0:
                raise ValueError("Identificador inválido.")

            processar_envio_entrega_pendente_admin(
                chat_id,
                payment_record_id
            )

        except Exception as erro:

            print(
                f"ERRO AO ENVIAR ENTREGA PENDENTE: {erro}"
            )

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível enviar a entrega: {erro}",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar_reenviar:"):

        try:

            payment_record_id = int(callback_data.split(":")[-1])

            if payment_record_id <= 0:
                raise ValueError("Identificador inválido.")

            reenviar_entrega_recotacao_admin(
                chat_id,
                payment_record_id
            )

            enviar_mensagem(
                chat_id,
                "✅ Nova tentativa de envio realizada.",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO REENVIAR RECÁLCULO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível reenviar: {erro}",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:recotar_cancelar:"):

        identificador = callback_data.split(":")[-1]

        try:

            payment_record_id = int(identificador)
            message_id = mensagem.get("message_id")

            if payment_record_id <= 0 or not message_id:
                raise ValueError("Identificadores inválidos.")

            processar_cancelamento_recotacao_admin(
                chat_id,
                payment_record_id,
                message_id
            )

        except ValueError as erro:

            enviar_mensagem(
                chat_id,
                f"⚠️ Não foi possível cancelar: {erro}",
                parse_mode=None
            )

        except Exception as erro:

            print(
                f"ERRO AO CANCELAR RECÁLCULO ADMINISTRATIVO: {erro}"
            )

            enviar_mensagem(
                chat_id,
                "❌ Ocorreu um erro ao cancelar o recálculo.",
                parse_mode=None
            )
            
    elif callback_data and callback_data.startswith("admin:vincular:"):

        identificadores = callback_data.split(":")

        try:

            if len(identificadores) != 4:
                raise ValueError

            payment_record_id = int(identificadores[2])
            quote_id = int(identificadores[3])

            message_id = mensagem.get("message_id")

            if (
                payment_record_id <= 0
                or quote_id <= 0
                or not message_id
            ):
                raise ValueError

            processar_associacao_cotacao(
                chat_id,
                payment_record_id,
                quote_id,
                message_id,
                usuario.get("id")
            )

        except ValueError:

            enviar_mensagem(
                chat_id,
                "⚠️ Identificadores de associação inválidos.",
                parse_mode=None
            )

    elif callback_data == "admin:recebimentos":

        processar_comando_recebimentos(chat_id)

    return True


def processar_comando_operacoes_pendentes(chat_id):

    limpar_painel_operacao_admin(chat_id)
    limpar_painel_recebimento_admin(chat_id)

    operacoes = listar_operacoes_pendentes(limite=20)
    
    enviar_navegacao_admin(chat_id)
    
    if not operacoes:

        teclado = {
            "inline_keyboard": [
                [
                    {
                        "text": "⬅️ Voltar ao painel",
                        "callback_data": "admin:inicio"
                    }
                ]
            ]
        }

        enviar_mensagem(
            chat_id,
            "📥 Não existem operações pendentes.",
            teclado=teclado,
            parse_mode=None
        )

        return

    partes = [
        f"📥 OPERAÇÕES PENDENTES: {len(operacoes)}",
        "",
        "Selecione uma operação para abrir o atendimento:"
    ]

    teclado = {
        "inline_keyboard": []
    }

    for operacao in operacoes:

        nome = " ".join(
            parte
            for parte in (
                operacao.get("first_name"),
                operacao.get("last_name")
            )
            if parte
        ) or "Cliente sem nome"

        direcoes = {
            "brasil_venezuela": "🇧🇷 Brasil → Venezuela",
            "venezuela_brasil": "🇻🇪 Venezuela → Brasil",
            "mista": "🔄 Operação mista",
            "nao_identificada": "❔ Direção não identificada"
        }

        direcao = direcoes.get(
            operacao.get("direction"),
            "❔ Direção não identificada"
        )

        data = operacao.get("created_at")

        data_formatada = formatar_data_hora_local(data)

        partes.append(
            f"👤 Cliente: {nome}"
        )

        partes.append(
            f"🧭 Sentido: {direcao}"
        )

        partes.append(
            f"🕒 Criação: {data_formatada}"
        )

        partes.append(
            f"Operação: #{operacao['id']}"
        )

        partes.append("------------------------")

        teclado["inline_keyboard"].append([
            {
                "text": f"#{operacao['id']} — {nome[:35]}",
                "callback_data": f"admin:operacao:{operacao['id']}"
            }
        ])

    teclado["inline_keyboard"].append([
        {
            "text": "⬅️ Voltar ao painel",
            "callback_data": "admin:inicio"
        }
    ])

    enviar_mensagem(
        chat_id,
        "\n".join(partes),
        teclado=teclado,
        parse_mode=None
    )


def atualizar_painel_operacao_selecionada(
    operation_id
):
    """
    Atualiza o painel administrativo somente quando
    a operação recebida corresponde à operação selecionada.
    """

    if (
        isinstance(operation_id, bool)
        or not isinstance(operation_id, int)
        or operation_id <= 0
    ):
        return False

    try:

        painel = obter_painel_operacao_admin(
            int(ADMIN_TELEGRAM_USER_ID)
        )

        if not painel:
            return False

        if painel["operation_id"] != operation_id:
            return False

        processar_selecao_operacao(
            chat_id=painel["admin_chat_id"],
            operation_id=operation_id,
            message_id_painel=painel["telegram_message_id"],
            enviar_navegacao=False
        )

        return True

    except Exception as erro:

        print(
            f"ERRO AO ATUALIZAR PAINEL DA OPERAÇÃO "
            f"{operation_id}: {erro}"
        )

        return False


def atualizar_painel_recebimento_selecionado(
    operation_id
):
    """
    Atualiza a tela de associação de cotações somente quando
    o recebimento selecionado pertence à operação informada.
    """

    if (
        isinstance(operation_id, bool)
        or not isinstance(operation_id, int)
        or operation_id <= 0
    ):
        return False

    try:

        painel = obter_painel_recebimento_admin(
            int(ADMIN_TELEGRAM_USER_ID)
        )

        if not painel:
            return False

        payment_record_id = painel["payment_record_id"]

        recebimento = obter_recebimento(
            payment_record_id
        )

        if not recebimento:
            return False

        if recebimento["operation_id"] != operation_id:
            return False

        exibir_cotacoes_recebimento(
            chat_id=painel["admin_chat_id"],
            payment_record_id=payment_record_id,
            message_id=painel["telegram_message_id"]
        )

        return True

    except Exception as erro:

        print(
            f"ERRO AO ATUALIZAR PAINEL DO RECEBIMENTO "
            f"DA OPERAÇÃO {operation_id}: {erro}"
        )

        return False


def processar_selecao_operacao(
    chat_id,
    operation_id,
    message_id_painel=None,
    enviar_navegacao=True
):

    historico = obter_historico_operacao(operation_id)
    
    if enviar_navegacao:
        enviar_navegacao_admin(chat_id)
    
    if not historico:

        enviar_mensagem(
            chat_id,
            "⚠️ Operação não encontrada.",
            parse_mode=None
        )

        return

    operacao = historico["operacao"]

    status_ativos = (
        "created",
        "awaiting_payment",
        "proof_received",
        "payment_verification",
        "payment_received",
        "awaiting_payout",
        "payout_sent"
    )

    if operacao.get("status") not in status_ativos:

        enviar_mensagem(
            chat_id,
            "⚠️ Esta operação não está mais pendente.",
            parse_mode=None
        )

        return

    mensagens = historico.get("mensagens") or []
    recebimentos = historico.get("recebimentos") or []

    status_operacao = {
        "created": "Criada",
        "awaiting_payment": "Aguardando pagamento",
        "proof_received": "Comprovante recebido",
        "payment_verification": "Pagamento em verificação",
        "payment_received": "Pagamento recebido",
        "awaiting_payout": "Aguardando pagamento ao beneficiário",
        "payout_sent": "Pagamento ao beneficiário registrado"
    }

    partes = [
        f"📂 OPERAÇÃO #{operation_id}",
        "",
        f"Status: {status_operacao.get(operacao.get('status'), operacao.get('status'))}",
        f"Mensagens vinculadas: {len(mensagens)}",
        f"Registros de recebimento: {len(recebimentos)}",
        "",
        "📨 HISTÓRICO DE MENSAGENS",
        ""
    ]

    if not mensagens:

        partes.append(
            "Nenhuma mensagem está vinculada diretamente a esta operação."
        )

    for mensagem in mensagens:

        remetentes = {
            "customer": "Cliente",
            "admin": "Administrador",
            "bot": "Bot"
        }

        direcoes = {
            "incoming": "Recebida",
            "outgoing": "Enviada"
        }

        remetente = remetentes.get(
            mensagem.get("sender_type"),
            "Desconhecido"
        )

        direcao = direcoes.get(
            mensagem.get("direction"),
            ""
        )

        data = mensagem.get("created_at")

        data_formatada = formatar_data_hora_local(data)

        partes.append(
            f"Mensagem #{mensagem['id']} — {remetente}"
        )

        partes.append(
            f"{direcao} | {data_formatada}"
        )

        if mensagem.get("content"):
            partes.append(
                mensagem["content"][:500]
            )

        if mensagem.get("file_name"):
            partes.append(
                f"Arquivo: {mensagem['file_name']}"
            )

        partes.append("------------------------")

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "✅ Concluir operação",
                    "callback_data": (
                        f"admin:concluir_iniciar:{operation_id}"
                    )
                }
            ],
            [
                {
                    "text": "❌ Cancelar operação",
                    "callback_data": f"admin:cancelar_iniciar:{operation_id}"
                }
            ],
            [
                {
                    "text": "⬅️ Voltar às operações",
                    "callback_data": "admin:operacoes"
                }
            ],
            [
                {
                    "text": "🏠 Voltar ao painel",
                    "callback_data": "admin:inicio"
                }
            ]
        ]
    }

    texto_painel = "\n".join(partes)

    if message_id_painel:

        dados = {
            "chat_id": chat_id,
            "message_id": message_id_painel,
            "text": texto_painel,
            "reply_markup": json.dumps(teclado)
        }

        resposta = requests.post(
            f"{BASE_URL}/editMessageText",
            data=dados,
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):
            raise RuntimeError(
                f"Erro ao atualizar painel administrativo: {resultado}"
            )

        telegram_message_id = message_id_painel

        print(
            f"Painel administrativo atualizado: "
            f"Operação {operation_id} | "
            f"Mensagem Telegram {telegram_message_id}"
        )

    else:

        telegram_message_id = enviar_mensagem(
            chat_id,
            texto_painel,
            teclado=teclado,
            parse_mode=None,
            retornar_message_id=True
        )

        if telegram_message_id:

            try:

                salvar_painel_operacao_admin(
                    admin_chat_id=chat_id,
                    operation_id=operation_id,
                    telegram_message_id=telegram_message_id
                )

                print(
                    f"Painel administrativo registrado: "
                    f"Operação {operation_id} | "
                    f"Mensagem Telegram {telegram_message_id}"
                )

            except Exception as erro:

                print(
                    f"ERRO AO REGISTRAR PAINEL DA OPERAÇÃO "
                    f"{operation_id}: {erro}"
                )

    if message_id_painel:
        return True

    for mensagem in mensagens:

        if mensagem.get("message_type") not in (
            "photo",
            "document"
        ):
            continue

        if not mensagem.get("file_id"):
            continue
            
        teclado = None

        if (
            mensagem.get("direction") == "incoming"
            and mensagem.get("sender_type") == "customer"
            and mensagem.get("message_classification") == "pending"
        ):

            teclado = {
                "inline_keyboard": [
                    [
                        {
                            "text": "📎 Selecionar como comprovante",
                            "callback_data": (
                                f"admin:comprovante:{mensagem['id']}"
                            )
                        }
                    ]
                ]
            }

        elif (
            mensagem.get("direction") == "incoming"
            and mensagem.get("sender_type") == "customer"
            and mensagem.get("message_classification") == "payment_proof"
            and mensagem.get("payment_record_id")
        ):

            teclado = {
                "inline_keyboard": [
                    [
                        {
                            "text": "🔗 Continuar associações",
                            "callback_data": (
                                f"admin:abrir_recebimento:"
                                f"{mensagem['payment_record_id']}"
                            )
                        }
                    ]
                ]
            }
            
        try:

            enviar_arquivo_pendente(
                chat_id,
                {
                    "id": mensagem["id"],
                    "message_type": mensagem["message_type"],
                    "file_id": mensagem["file_id"],
                    "first_name": "Histórico da operação",
                    "last_name": "",
                    "operation_id": operation_id
                },
                teclado=teclado
            )

        except Exception as erro:

            print(
                f"ERRO AO ENVIAR ARQUIVO DA OPERAÇÃO "
                f"{operation_id}, MENSAGEM {mensagem['id']}: {erro}"
            )


def exibir_cotacoes_recebimento(
    chat_id,
    payment_record_id,
    mensagem_status=None,
    message_id=None
):

    recebimento = obter_recebimento(
        payment_record_id
    )

    if not recebimento:
        raise ValueError("Recebimento não encontrado.")

    cotacoes = listar_cotacoes_recebimento(
        payment_record_id
    )

    cotacoes_associadas = set(
        recebimento.get("quote_ids") or []
    )

    partes = [
        "📎 ASSOCIAÇÃO DE COTAÇÕES",
        "",
        f"Recebimento: #{payment_record_id}",
        f"Operação: #{recebimento['operation_id']}",
        ""
    ]

    if mensagem_status:
        partes.append(mensagem_status)
        partes.append("")

    partes.append(
        f"Cotações disponíveis: {len(cotacoes)}"
    )

    partes.append(
        f"Cotações associadas: {len(cotacoes_associadas)}"
    )

    partes.append("")
    partes.append(
        "Selecione cada cotação que corresponde a este comprovante:"
    )
    partes.append("")

    teclado = {
        "inline_keyboard": []
    }

    for cotacao in cotacoes:

        quote_id = cotacao["id"]

        partes.append(
            f"Cotação #{quote_id}"
        )

        partes.append(
            f"Calculadora: {cotacao['calculator_type']}"
        )

        partes.append(
            f"Valor de entrada: {cotacao['input_amount']}"
        )

        if quote_id in cotacoes_associadas:

            partes.append("✅ Já associada")

        else:

            teclado["inline_keyboard"].append([
                {
                    "text": f"➕ Associar cotação #{quote_id}",
                    "callback_data": (
                        f"admin:vincular:{payment_record_id}:{quote_id}"
                    )
                }
            ])

        partes.append("------------------------")

    if not cotacoes:

        partes.append(
            "Não existem cotações de cliente vinculadas a esta operação."
        )
        
    if cotacoes:

        teclado["inline_keyboard"].append([
            {
                "text": "🧮 Recálculo manual",
                "callback_data": (
                    f"admin:recotar:{payment_record_id}"
                )
            }
        ])
        
    if cotacoes and len(cotacoes_associadas) == len(cotacoes):

        partes.append(
            "✅ Todas as cotações disponíveis já estão associadas."
        )

    texto = "\n".join(partes)

    if message_id:

        dados = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": texto,
            "reply_markup": json.dumps(
                teclado if teclado["inline_keyboard"]
                else {"inline_keyboard": []}
            )
        }

        resposta = requests.post(
            f"{BASE_URL}/editMessageText",
            data=dados,
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):
            raise RuntimeError(
                f"Erro ao atualizar mensagem: {resultado}"
            )

        telegram_message_id = message_id

    else:

        telegram_message_id = enviar_mensagem(
            chat_id,
            texto,
            teclado=teclado if teclado["inline_keyboard"] else None,
            parse_mode=None,
            retornar_message_id=True
        )

        if not telegram_message_id:
            raise RuntimeError(
                "Não foi possível enviar a tela de associação."
            )

    salvar_painel_recebimento_admin(
        chat_id,
        payment_record_id,
        telegram_message_id
    )


def processar_inicio_recotacao_admin(
    chat_id,
    payment_record_id,
    message_id
):
    recebimento = obter_recebimento(
        payment_record_id
    )

    if not recebimento:
        raise ValueError("Recebimento não encontrado.")

    cotacoes = listar_cotacoes_recebimento(
        payment_record_id
    )

    if not cotacoes:
        raise ValueError(
            "Não existem cotações de cliente para usar como referência."
        )

    partes = [
        "🧮 RECÁLCULO MANUAL",
        "",
        f"Comprovante: #{payment_record_id}",
        f"Operação: #{recebimento['operation_id']}",
        "",
        "Selecione a cotação que será usada como referência:",
        ""
    ]

    teclado = {
        "inline_keyboard": []
    }

    for cotacao in cotacoes:

        quote_id = cotacao["id"]

        partes.append(
            f"Cotação #{quote_id}"
        )

        partes.append(
            f"Calculadora: {cotacao['calculator_type']}"
        )

        partes.append(
            f"Valor original: {cotacao['input_amount']}"
        )

        partes.append("------------------------")

        teclado["inline_keyboard"].append([
            {
                "text": f"Usar cotação #{quote_id}",
                "callback_data": (
                    f"admin:recotar_ref:{payment_record_id}:{quote_id}"
                )
            }
        ])

    teclado["inline_keyboard"].append([
        {
            "text": "❌ Cancelar",
            "callback_data": (
                f"admin:recotar_cancelar:{payment_record_id}"
            )
        }
    ])

    salvar_sessao_recotacao_admin(
        admin_chat_id=chat_id,
        payment_record_id=payment_record_id,
        telegram_message_id=message_id,
        stage="selecting_reference"
    )

    resposta = requests.post(
        f"{BASE_URL}/editMessageText",
        data={
            "chat_id": chat_id,
            "message_id": message_id,
            "text": "\n".join(partes),
            "reply_markup": json.dumps(teclado)
        },
        timeout=40
    )

    resposta.raise_for_status()

    resultado = resposta.json()

    if not resultado.get("ok"):
        raise RuntimeError(
            f"Erro ao abrir seleção de referência: {resultado}"
        )


def processar_selecao_referencia_recotacao(
    chat_id,
    payment_record_id,
    quote_id,
    message_id
):
    sessao = obter_sessao_recotacao_admin(chat_id)

    if not sessao:
        raise ValueError("Sessão de recálculo não encontrada.")

    if sessao["payment_record_id"] != payment_record_id:
        raise ValueError("O comprovante não corresponde à sessão ativa.")

    if sessao["stage"] != "selecting_reference":
        raise ValueError("A sessão não está aguardando uma referência.")

    if sessao["telegram_message_id"] != message_id:
        raise ValueError("A mensagem do painel não corresponde à sessão.")

    cotacoes = listar_cotacoes_recebimento(
        payment_record_id
    )

    cotacao = next(
        (
            item
            for item in cotacoes
            if item["id"] == quote_id
        ),
        None
    )

    if not cotacao:
        raise ValueError(
            "A cotação selecionada não pertence à operação do comprovante."
        )

    salvar_sessao_recotacao_admin(
        admin_chat_id=chat_id,
        payment_record_id=payment_record_id,
        telegram_message_id=message_id,
        stage="awaiting_value",
        reference_quote_id=quote_id
    )

    texto = (
        "🧮 RECÁLCULO MANUAL\n\n"
        f"Comprovante: #{payment_record_id}\n"
        f"Cotação de referência: #{quote_id}\n"
        f"Calculadora original: {cotacao['calculator_type']}\n"
        f"Valor original: {cotacao['input_amount']}\n\n"
        "Referência selecionada com sucesso.\n\n"
        "A próxima etapa será informar o valor manual."
    )

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "❌ Cancelar",
                    "callback_data": (
                        f"admin:recotar_cancelar:{payment_record_id}"
                    )
                }
            ]
        ]
    }

    resposta = requests.post(
        f"{BASE_URL}/editMessageText",
        data={
            "chat_id": chat_id,
            "message_id": message_id,
            "text": texto,
            "reply_markup": json.dumps(teclado)
        },
        timeout=40
    )

    resposta.raise_for_status()

    resultado = resposta.json()

    if not resultado.get("ok"):
        raise RuntimeError(
            f"Erro ao atualizar seleção de referência: {resultado}"
        )


def processar_entrada_valor_recotacao_admin(
    chat_id,
    texto
):
    sessao = obter_sessao_recotacao_admin(chat_id)

    if not sessao or sessao["stage"] != "awaiting_value":
        return False

    try:

        texto_original = texto.strip()
        valor_convertido = converter_entrada_decimal(texto_original)

        valor_decimal = Decimal(valor_convertido)

        if not valor_decimal.is_finite() or valor_decimal <= 0:
            raise ValueError("Informe um valor numérico positivo.")

        valor_normalizado = valor_decimal.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        cotacoes = listar_cotacoes_recebimento(
            sessao["payment_record_id"]
        )

        cotacao = next(
            (
                item
                for item in cotacoes
                if item["id"] == sessao["reference_quote_id"]
            ),
            None
        )

        if not cotacao:
            raise ValueError("Cotação de referência não encontrada.")

        calculadoras_brasil_venezuela = (
            "brasil_venezuela_reais_enviar",
            "brasil_venezuela_dolares_receber",
            "brasil_venezuela_bolivares_receber"
        )

        calculadoras_venezuela_brasil = (
            "venezuela_brasil_dolares_converter",
            "venezuela_brasil_bolivares_enviar",
            "venezuela_brasil_reais_receber"
        )

        calculator_type = cotacao["calculator_type"]

        if calculator_type in calculadoras_brasil_venezuela:

            direcao = "Brasil → Venezuela"
            moeda = "BRL"
            calculadora_manual = "Calculadora #1"

        elif calculator_type in calculadoras_venezuela_brasil:

            direcao = "Venezuela → Brasil"
            moeda = "VES"
            calculadora_manual = "Calculadora #5"

        else:

            raise ValueError(
                "Não foi possível identificar a direção da cotação."
            )
            
        rate_snapshot = cotacao.get("rate_snapshot")

        if not isinstance(rate_snapshot, dict):
            raise ValueError(
                "A cotação de referência não possui "
                "um snapshot de taxas válido."
            )

        try:

            if direcao == "Brasil → Venezuela":

                taxa_brl_ves = Decimal(
                    str(rate_snapshot["taxa_brl_ves"])
                )

                taxa_bcv = Decimal(
                    str(rate_snapshot["taxa_bcv"])
                )

                if (
                    not taxa_brl_ves.is_finite()
                    or not taxa_bcv.is_finite()
                    or taxa_brl_ves <= 0
                    or taxa_bcv <= 0
                ):
                    raise ValueError("Taxas inválidas.")

                resultado_calculo = (
                    calcular_brasil_venezuela_dolar_final(
                        reais=valor_normalizado,
                        taxa_brl_ves=taxa_brl_ves,
                        taxa_bcv=taxa_bcv
                    )
                )

            else:

                taxa_bcv = Decimal(
                    str(rate_snapshot["taxa_bcv"])
                )

                taxa_ves_brl = Decimal(
                    str(rate_snapshot["taxa_ves_brl"])
                )

                if (
                    not taxa_bcv.is_finite()
                    or not taxa_ves_brl.is_finite()
                    or taxa_bcv <= 0
                    or taxa_ves_brl <= 0
                ):
                    raise ValueError("Taxas inválidas.")

                resultado_calculo = (
                    calcular_venezuela_brasil_monto_en_bolivares(
                        bolivares=valor_normalizado,
                        taxa_bcv=taxa_bcv,
                        taxa_ves_brl=taxa_ves_brl
                    )
                )

        except KeyError as erro:

            raise ValueError(
                f"Taxa necessária ausente no snapshot: {erro}"
            )
            
        salvar_sessao_recotacao_admin(
            admin_chat_id=chat_id,
            payment_record_id=sessao["payment_record_id"],
            telegram_message_id=sessao["telegram_message_id"],
            stage="confirming",
            reference_quote_id=sessao["reference_quote_id"],
            input_raw=texto_original,
            normalized_input=valor_normalizado
        )

        texto_tela = (
            "🧮 RECÁLCULO MANUAL\n\n"
            f"Comprovante: #{sessao['payment_record_id']}\n"
            f"Cotação de referência: #{cotacao['id']}\n"
            f"Direção: {direcao}\n"
            f"Calculadora: {calculadora_manual}\n"
            f"Moeda do valor manual: {moeda}\n\n"
            f"Valor digitado: {texto_original}\n"
            f"Valor normalizado: {formatar_valor(valor_normalizado)}\n\n"
            "📊 RESULTADO DO CÁLCULO\n\n"
        )

        if direcao == "Brasil → Venezuela":

            texto_tela += (
                f"Reais: {formatar_valor(resultado_calculo['reais'])}\n"
                f"Bolívares: {formatar_valor(resultado_calculo['bolivares'])}\n"
                f"Dólares BCV: {formatar_valor(resultado_calculo['dolar_bcv'])}\n\n"
            )

        else:

            texto_tela += (
                f"Bolívares: {formatar_valor(resultado_calculo['bolivares'])}\n"
                f"Dólares BCV: {formatar_valor(resultado_calculo['dolar_bcv'])}\n"
                f"Reais: {formatar_valor(resultado_calculo['reais'])}\n\n"
            )

        texto_tela += (
            "Confira os valores antes de confirmar o recálculo."
        )

        teclado = {
            "inline_keyboard": [
                [
                    {
                        "text": "✅ Confirmar recálculo",
                        "callback_data": (
                            f"admin:recotar_confirmar:"
                            f"{sessao['payment_record_id']}"
                        )
                    }
                ],
                [
                    {
                        "text": "✏️ Corrigir valor",
                        "callback_data": (
                            f"admin:recotar_corrigir:"
                            f"{sessao['payment_record_id']}"
                        )
                    }
                ],
                [
                    {
                        "text": "🔄 Trocar referência",
                        "callback_data": (
                            f"admin:recotar_trocar_ref:"
                            f"{sessao['payment_record_id']}"
                        )
                    }
                ],
                [
                    {
                        "text": "❌ Cancelar",
                        "callback_data": (
                            f"admin:recotar_cancelar:"
                            f"{sessao['payment_record_id']}"
                        )
                    }
                ]
            ]
        }

        resposta = requests.post(
            f"{BASE_URL}/editMessageText",
            data={
                "chat_id": chat_id,
                "message_id": sessao["telegram_message_id"],
                "text": texto_tela,
                "reply_markup": json.dumps(teclado)
            },
            timeout=40
        )

        resposta.raise_for_status()

        resultado = resposta.json()

        if not resultado.get("ok"):
            raise RuntimeError(
                f"Erro ao exibir valor normalizado: {resultado}"
            )

        return True

    except (InvalidOperation, ValueError) as erro:

        texto_erro = (
            f"⚠️ Valor inválido: {erro}\n\n"
            "Envie somente um número positivo."
        )

        enviar_mensagem(
            chat_id,
            texto_erro,
            parse_mode=None
        )

        return True


def processar_corrigir_valor_recotacao_admin(
    chat_id,
    payment_record_id,
    message_id
):
    sessao = obter_sessao_recotacao_admin(chat_id)

    if not sessao:
        raise ValueError("Sessão de recálculo não encontrada.")

    if sessao["payment_record_id"] != payment_record_id:
        raise ValueError("O comprovante não corresponde à sessão ativa.")

    if sessao["telegram_message_id"] != message_id:
        raise ValueError("A mensagem não corresponde à sessão ativa.")

    if sessao["stage"] != "confirming":
        raise ValueError("A sessão não está aguardando confirmação.")

    salvar_sessao_recotacao_admin(
        admin_chat_id=chat_id,
        payment_record_id=payment_record_id,
        telegram_message_id=message_id,
        stage="awaiting_value",
        reference_quote_id=sessao["reference_quote_id"]
    )

    texto = (
        "🧮 RECÁLCULO MANUAL\n\n"
        f"Comprovante: #{payment_record_id}\n"
        f"Cotação de referência: #{sessao['reference_quote_id']}\n\n"
        "✏️ Informe novamente o valor manual.\n\n"
        "Envie somente o número, podendo utilizar vírgula "
        "ou ponto decimal."
    )

    teclado = {
        "inline_keyboard": [
            [
                {
                    "text": "❌ Cancelar",
                    "callback_data": (
                        f"admin:recotar_cancelar:{payment_record_id}"
                    )
                }
            ]
        ]
    }

    resposta = requests.post(
        f"{BASE_URL}/editMessageText",
        data={
            "chat_id": chat_id,
            "message_id": message_id,
            "text": texto,
            "reply_markup": json.dumps(teclado)
        },
        timeout=40
    )

    resposta.raise_for_status()

    resultado = resposta.json()

    if not resultado.get("ok"):
        raise RuntimeError(
            f"Erro ao voltar para correção do valor: {resultado}"
        )


def processar_trocar_referencia_recotacao_admin(
    chat_id,
    payment_record_id,
    message_id
):
    sessao = obter_sessao_recotacao_admin(chat_id)

    if not sessao:
        raise ValueError("Sessão de recálculo não encontrada.")

    if sessao["payment_record_id"] != payment_record_id:
        raise ValueError("O comprovante não corresponde à sessão ativa.")

    if sessao["telegram_message_id"] != message_id:
        raise ValueError("A mensagem não corresponde à sessão ativa.")

    if sessao["stage"] != "confirming":
        raise ValueError("A sessão não está aguardando confirmação.")

    processar_inicio_recotacao_admin(
        chat_id,
        payment_record_id,
        message_id
    )


def enviar_entrega_recotacao_admin(
    payment_record_id,
    operation_id,
    conversation_id,
    chat_id
):
    """
    Envia ao cliente a mensagem de recálculo registrada na outbox.

    A entrega é marcada como enviada assim que o Telegram
    confirma o recebimento da mensagem.
    """

    entrega = obter_entrega_recotacao_admin(
        payment_record_id
    )

    if not entrega:
        raise ValueError(
            "Entrega do recálculo não encontrada."
        )

    if entrega["status"] != "pending":
        raise ValueError(
            f"Entrega não está pendente. Status: {entrega['status']}"
        )

    reservada = marcar_entrega_recotacao_enviando(
        entrega["id"]
    )

    if not reservada:
        raise RuntimeError(
            "Não foi possível reservar a entrega. "
            "Ela pode já estar sendo processada."
        )

    try:

        resposta = requests.post(
            f"{BASE_URL}/sendMessage",
            data={
                "chat_id": chat_id,
                "text": entrega["customer_message"],
                "parse_mode": "Markdown"
            },
            timeout=40
        )

        resposta.raise_for_status()

        resultado_telegram = resposta.json()

    except requests.exceptions.RequestException as erro:

        print(
            "ERRO OU RESPOSTA INCERTA NO ENVIO DO RECÁLCULO. "
            "A entrega permanecerá como sending para revisão: "
            f"{erro}"
        )

        raise RuntimeError(
            "Não foi possível confirmar se o Telegram enviou "
            "a mensagem. A entrega precisa de revisão manual."
        )

    if not resultado_telegram.get("ok"):

        erro = resultado_telegram.get(
            "description",
            "Telegram não confirmou o envio."
        )

        marcar_entrega_recotacao_falha(
            entrega["id"],
            erro
        )

        raise RuntimeError(
            f"Falha confirmada no envio ao cliente: {erro}"
        )

    telegram_message_id = (
        resultado_telegram.get("result", {}).get("message_id")
    )

    if not telegram_message_id:
        raise RuntimeError(
            "Telegram confirmou o envio, mas não retornou "
            "o identificador da mensagem."
        )

    marcada = marcar_entrega_recotacao_enviada(
        entrega["id"],
        telegram_message_id
    )

    if not marcada:
        raise RuntimeError(
            "Mensagem enviada, mas não foi possível atualizar "
            "o status da entrega no banco."
        )

    try:

        salvar_mensagem(
            conversation_id=conversation_id,
            telegram_message_id=telegram_message_id,
            direction="outgoing",
            message_type="text",
            content=entrega["customer_message"],
            sender_type="admin",
            sender_telegram_user_id=int(ADMIN_TELEGRAM_USER_ID),
            operation_id=operation_id,
            payment_record_id=payment_record_id
        )

    except Exception as erro:

        print(
            "ATENÇÃO: Telegram confirmou a entrega ao cliente, "
            "mas houve falha ao registrar a mensagem no histórico: "
            f"{erro}"
        )

    return telegram_message_id


def reenviar_entrega_recotacao_admin(
    chat_id,
    payment_record_id
):
    """
    Reenvia uma mensagem de recálculo somente quando
    a entrega anterior teve falha confirmada.
    """

    entrega = obter_entrega_recotacao_admin(
        payment_record_id
    )

    if not entrega:
        raise ValueError(
            "Entrega do recálculo não encontrada."
        )

    if entrega["status"] != "failed":
        raise ValueError(
            "Só é possível tentar novamente uma entrega "
            "com falha confirmada."
        )

    recebimento = obter_recebimento(
        payment_record_id
    )

    if not recebimento:
        raise RuntimeError(
            "Recebimento vinculado à entrega não encontrado."
        )

    operacao = obter_operacao(
        recebimento["operation_id"]
    )

    if not operacao:
        raise RuntimeError(
            "Operação vinculada ao recebimento não encontrada."
        )

    conversa = obter_dados_conversa(
        operacao["conversation_id"]
    )

    if not conversa:
        raise RuntimeError(
            "Conversa do cliente não encontrada."
        )

    if entrega["conversation_id"] != operacao["conversation_id"]:
        raise RuntimeError(
            "A entrega não corresponde à conversa da operação."
        )

    reativada = reativar_entrega_recotacao_admin(
        entrega["id"]
    )

    if not reativada:
        raise RuntimeError(
            "Não foi possível reativar a entrega. "
            "O status pode ter sido alterado."
        )

    return enviar_entrega_recotacao_admin(
        payment_record_id=payment_record_id,
        operation_id=operacao["id"],
        conversation_id=operacao["conversation_id"],
        chat_id=conversa["chat_id"]
    )


def processar_confirmacao_recotacao_admin(
    chat_id,
    payment_record_id,
    message_id,
    admin_id
):
    sessao = obter_sessao_recotacao_admin(chat_id)

    if not sessao:
        raise ValueError("Sessão de recálculo não encontrada.")

    if sessao["payment_record_id"] != payment_record_id:
        raise ValueError("O comprovante não corresponde à sessão ativa.")

    if sessao["telegram_message_id"] != message_id:
        raise ValueError("A mensagem não corresponde à sessão ativa.")

    if sessao["stage"] != "confirming":
        raise ValueError("A sessão não está aguardando confirmação.")

    if (
        not sessao.get("reference_quote_id")
        or not sessao.get("normalized_input")
    ):
        raise ValueError("Dados do recálculo incompletos.")

    cotacoes = listar_cotacoes_recebimento(
        payment_record_id
    )

    cotacao = next(
        (
            item
            for item in cotacoes
            if item["id"] == sessao["reference_quote_id"]
        ),
        None
    )

    if not cotacao:
        raise ValueError("Cotação de referência não encontrada.")

    snapshot = cotacao.get("rate_snapshot")

    if not isinstance(snapshot, dict):
        raise ValueError("Snapshot de taxas inválido.")

    calculator_type = cotacao["calculator_type"]

    calculadoras_brasil_venezuela = (
        "brasil_venezuela_reais_enviar",
        "brasil_venezuela_dolares_receber",
        "brasil_venezuela_bolivares_receber"
    )

    calculadoras_venezuela_brasil = (
        "venezuela_brasil_dolares_converter",
        "venezuela_brasil_bolivares_enviar",
        "venezuela_brasil_reais_receber"
    )

    valor = Decimal(str(sessao["normalized_input"]))

    if calculator_type in calculadoras_brasil_venezuela:

        resultado = calcular_brasil_venezuela_dolar_final(
            reais=valor,
            taxa_brl_ves=Decimal(str(snapshot["taxa_brl_ves"])),
            taxa_bcv=Decimal(str(snapshot["taxa_bcv"]))
        )

        mensagem_cliente = (
            gerar_mensagem_brasil_venezuela_dolar_final(resultado)
        )

    elif calculator_type in calculadoras_venezuela_brasil:

        resultado = calcular_venezuela_brasil_monto_en_bolivares(
            bolivares=valor,
            taxa_bcv=Decimal(str(snapshot["taxa_bcv"])),
            taxa_ves_brl=Decimal(str(snapshot["taxa_ves_brl"]))
        )

        mensagem_cliente = (
            gerar_mensagem_venezuela_brasil_monto_en_bolivares(
                resultado
            )
        )

    else:
        raise ValueError("Direção da cotação inválida.")

    recebimento = obter_recebimento(
        payment_record_id
    )

    if not recebimento:
        raise RuntimeError(
            "Comprovante não encontrado antes de registrar o recálculo."
        )

    operacao = obter_operacao(
        recebimento["operation_id"]
    )

    if not operacao:
        raise RuntimeError(
            "Operação não encontrada. O recálculo não foi registrado."
        )

    conversa = obter_dados_conversa(
        operacao["conversation_id"]
    )

    if not conversa:
        raise RuntimeError(
            "Conversa não encontrada. O recálculo não foi registrado."
        )

    dados_recotacao = registrar_recotacao_recebimento(
        payment_record_id=payment_record_id,
        reference_quote_id=sessao["reference_quote_id"],
        input_amount=valor,
        result_data=resultado,
        customer_message=mensagem_cliente,
        admin_id=admin_id
    )

    limpar_sessao_recotacao_admin(chat_id)

    erro_entrega = None

    try:

        enviar_entrega_recotacao_admin(
            payment_record_id=payment_record_id,
            operation_id=dados_recotacao["operation_id"],
            conversation_id=operacao["conversation_id"],
            chat_id=conversa["chat_id"]
        )

    except Exception as erro:

        erro_entrega = str(erro)

        print(
            "RECÁLCULO REGISTRADO, MAS HOUVE "
            f"PROBLEMA NA ENTREGA AO CLIENTE: {erro}"
        )

    entrega_atual = obter_entrega_recotacao_admin(
        payment_record_id
    )

    status_entrega = (
        entrega_atual["status"]
        if entrega_atual
        else "não encontrada"
    )
    
    resumo_admin = (
        "✅ RECÁLCULO REGISTRADO\n\n"
        f"Entrega ao cliente: {status_entrega}\n"
        + (
            f"⚠️ Detalhe da entrega: {erro_entrega}\n"
            if erro_entrega
            else ""
        )
        + "\n"
        f"Operação: #{dados_recotacao['operation_id']}\n"
        f"Comprovante: #{payment_record_id}\n"
        f"Cotação de referência: #{sessao['reference_quote_id']}\n"
        f"Nova cotação: #{dados_recotacao['quote_id']}\n\n"
        f"Valor manual: {formatar_valor(valor)}\n\n"
        "RESULTADO:\n"
    )

    if calculator_type in calculadoras_brasil_venezuela:

        resumo_admin += (
            f"Reais: {formatar_valor(resultado['reais'])}\n"
            f"Bolívares: {formatar_valor(resultado['bolivares'])}\n"
            f"Dólares BCV: {formatar_valor(resultado['dolar_bcv'])}\n\n"
            f"Valor a pagar: {formatar_valor(resultado['bolivares'])} VES"
        )

    else:

        resumo_admin += (
            f"Bolívares: {formatar_valor(resultado['bolivares'])}\n"
            f"Dólares BCV: {formatar_valor(resultado['dolar_bcv'])}\n"
            f"Reais: {formatar_valor(resultado['reais'])}\n\n"
            f"Valor a pagar: {formatar_valor(resultado['reais'])} BRL"
        )

    teclado = None

    if status_entrega == "failed":

        teclado = {
            "inline_keyboard": [
                [
                    {
                        "text": "🔁 Tentar enviar novamente",
                        "callback_data": (
                            f"admin:recotar_reenviar:{payment_record_id}"
                        )
                    }
                ]
            ]
        }

    enviar_mensagem(
        chat_id,
        resumo_admin,
        teclado=teclado,
        parse_mode=None
    )


def processar_cancelamento_recotacao_admin(
    chat_id,
    payment_record_id,
    message_id
):
    sessao = obter_sessao_recotacao_admin(chat_id)

    if not sessao:
        raise ValueError("Não existe sessão de recálculo ativa.")

    if sessao["payment_record_id"] != payment_record_id:
        raise ValueError("O comprovante não corresponde à sessão ativa.")

    if sessao["telegram_message_id"] != message_id:
        raise ValueError("A mensagem não corresponde à sessão ativa.")

    limpar_sessao_recotacao_admin(chat_id)

    exibir_cotacoes_recebimento(
        chat_id,
        payment_record_id,
        mensagem_status="↩️ Recálculo manual cancelado.",
        message_id=message_id
    )


def processar_selecao_comprovante(chat_id, message_id):

    try:

        payment_record_id = registrar_mensagem_como_comprovante(
            message_id
        )

        exibir_cotacoes_recebimento(
            chat_id,
            payment_record_id,
            "✅ Comprovante registrado com sucesso."
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível selecionar o comprovante: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO SELECIONAR COMPROVANTE "
            f"{message_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao registrar o comprovante.",
            parse_mode=None
        )


def processar_reabertura_recebimento(
    chat_id,
    payment_record_id
):

    try:

        recebimento = obter_recebimento(
            payment_record_id
        )

        if not recebimento:
            raise ValueError("Recebimento não encontrado.")

        exibir_cotacoes_recebimento(
            chat_id,
            payment_record_id,
            "↩️ Comprovante já registrado. "
            "Você pode continuar associando cotações."
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível abrir o recebimento: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO REABRIR RECEBIMENTO "
            f"{payment_record_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao abrir o recebimento.",
            parse_mode=None
        )


def processar_associacao_cotacao(
    chat_id,
    payment_record_id,
    quote_id,
    message_id,
    admin_id
):

    try:

        recebimento = obter_recebimento(
            payment_record_id
        )

        if not recebimento:
            raise ValueError("Recebimento não encontrado.")

        cotacoes = listar_cotacoes_recebimento(
            payment_record_id
        )

        cotacoes_validas = {
            cotacao["id"]
            for cotacao in cotacoes
        }

        if quote_id not in cotacoes_validas:
            raise ValueError(
                "Esta cotação não pertence à operação do comprovante."
            )

        associar_cotacoes_recebimento(
            payment_record_id,
            [quote_id],
            admin_id
        )

        exibir_cotacoes_recebimento(
            chat_id,
            payment_record_id,
            message_id=message_id
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível associar a cotação: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO ASSOCIAR COTAÇÃO {quote_id} "
            f"AO RECEBIMENTO {payment_record_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao associar a cotação.",
            parse_mode=None
        )


def processar_comando_pendentes(chat_id):

    mensagens = listar_mensagens_pendentes(limite=10)

    if not mensagens:

        enviar_mensagem(
            chat_id,
            "Não existem mensagens pendentes de classificação.",
            parse_mode=None
        )

        return

    partes = [
        f"📥 MENSAGENS PENDENTES: {len(mensagens)}",
        ""
    ]

    for mensagem in mensagens:

        nome = " ".join(
            parte
            for parte in (
                mensagem.get("first_name"),
                mensagem.get("last_name")
            )
            if parte
        )

        if not nome:
            nome = "Cliente sem nome"

        partes.append(
            f"Mensagem ID: {mensagem['id']}"
        )

        partes.append(
            f"Cliente: {nome}"
        )

        if mensagem.get("username"):
            partes.append(
                f"Usuário: @{mensagem['username']}"
            )

        partes.append(
            f"Operação: {mensagem.get('operation_id') or 'Sem operação'}"
        )

        partes.append(
            f"Tipo: {mensagem.get('message_type')}"
        )

        if mensagem.get("content"):
            partes.append(
                f"Conteúdo: {mensagem['content'][:500]}"
            )

        if mensagem.get("file_name"):
            partes.append(
                f"Arquivo: {mensagem['file_name']}"
            )

        if mensagem.get("mime_type"):
            partes.append(
                f"Formato: {mensagem['mime_type']}"
            )

        partes.append("------------------------")

    enviar_mensagem(
        chat_id,
        "\n".join(partes),
        parse_mode=None
    )

    # Enviar fotos e documentos para análise administrativa.

    for mensagem in mensagens:

        if mensagem.get("message_type") not in (
            "photo",
            "document"
        ):
            continue

        try:

            enviar_arquivo_pendente(
                chat_id,
                mensagem
            )

        except Exception as erro:

            print(
                f"ERRO AO ENVIAR ARQUIVO DA MENSAGEM "
                f"{mensagem['id']}: {erro}"
)


def processar_comando_entregas_recotacao_pendentes(chat_id):

    try:

        entregas = listar_entregas_recotacao_pendentes(
            limite=20
        )

        if not entregas:

            enviar_mensagem(
                chat_id,
                "✅ Não existem entregas de recálculo pendentes.",
                parse_mode=None
            )

            return

        partes = [
            f"📤 ENTREGAS DE RECÁLCULO PENDENTES: {len(entregas)}",
            ""
        ]

        teclado = {
            "inline_keyboard": []
        }

        for entrega in entregas:

            partes.append(
                f"Recebimento: #{entrega['payment_record_id']}"
            )

            partes.append(
                f"Nova cotação: #{entrega['quote_id']}"
            )

            partes.append(
                f"Conversa: #{entrega['conversation_id']}"
            )

            partes.append(
                f"Entrega ID: {entrega['id']}"
            )

            partes.append("------------------------")

            teclado["inline_keyboard"].append([
                {
                    "text": (
                        f"📤 Enviar recebimento "
                        f"#{entrega['payment_record_id']}"
                    ),
                    "callback_data": (
                        f"admin:recotar_enviar_pendente:"
                        f"{entrega['payment_record_id']}"
                    )
                }
            ])

        enviar_mensagem(
            chat_id,
            "\n".join(partes),
            teclado=teclado,
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO LISTAR ENTREGAS PENDENTES: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Não foi possível consultar as entregas pendentes.",
            parse_mode=None
        )


def processar_envio_entrega_pendente_admin(
    chat_id,
    payment_record_id
):

    entrega = obter_entrega_recotacao_admin(
        payment_record_id
    )

    if not entrega:
        raise ValueError("Entrega não encontrada.")

    if entrega["status"] != "pending":
        raise ValueError(
            f"Entrega não está pendente. Status atual: "
            f"{entrega['status']}"
        )

    recebimento = obter_recebimento(
        payment_record_id
    )

    if not recebimento:
        raise ValueError("Recebimento não encontrado.")

    operacao = obter_operacao(
        recebimento["operation_id"]
    )

    if not operacao:
        raise ValueError("Operação não encontrada.")

    conversa = obter_dados_conversa(
        operacao["conversation_id"]
    )

    if not conversa:
        raise ValueError("Conversa do cliente não encontrada.")

    if entrega["conversation_id"] != operacao["conversation_id"]:
        raise ValueError(
            "A entrega não corresponde à conversa da operação."
        )

    enviar_entrega_recotacao_admin(
        payment_record_id=payment_record_id,
        operation_id=operacao["id"],
        conversation_id=operacao["conversation_id"],
        chat_id=conversa["chat_id"]
    )

    enviar_mensagem(
        chat_id,
        "✅ ENTREGA REALIZADA\n\n"
        f"Recebimento: #{payment_record_id}\n"
        f"Operação: #{operacao['id']}\n"
        "O Telegram confirmou o envio ao cliente.",
        parse_mode=None
    )


def processar_comando_recebimentos(chat_id):

    limpar_painel_operacao_admin(chat_id)
    limpar_painel_recebimento_admin(chat_id)

    recebimentos = listar_recebimentos_pendentes(limite=10)

    if not recebimentos:

        enviar_mensagem(
            chat_id,
            "Não existem recebimentos aguardando análise.",
            parse_mode=None
        )

        return

    partes = [
        f"💳 RECEBIMENTOS PENDENTES: {len(recebimentos)}",
        ""
    ]

    for recebimento in recebimentos:

        nome = " ".join(
            parte
            for parte in (
                recebimento.get("first_name"),
                recebimento.get("last_name")
            )
            if parte
        ) or "Cliente sem nome"

        status = recebimento.get("status")

        if status == "reported":
            status_texto = "Aguardando análise"

        elif status == "under_review":
            status_texto = "Em análise"

        else:
            status_texto = status

        partes.append(
            f"Recebimento ID: {recebimento['id']}"
        )

        partes.append(
            f"Cliente: {nome}"
        )

        if recebimento.get("username"):
            partes.append(
                f"Usuário: @{recebimento['username']}"
            )

        partes.append(
            f"Operação: {recebimento['operation_id']}"
        )

        partes.append(
            f"Status: {status_texto}"
        )

        partes.append(
            f"Mensagem ID: {recebimento.get('message_id') or 'Não vinculada'}"
        )

        if recebimento.get("file_name"):
            partes.append(
                f"Arquivo: {recebimento['file_name']}"
            )

        if recebimento.get("mime_type"):
            partes.append(
                f"Formato: {recebimento['mime_type']}"
            )

        if recebimento.get("content"):
            partes.append(
                f"Conteúdo: {recebimento['content'][:300]}"
            )

        partes.append("------------------------")

    enviar_mensagem(
        chat_id,
        "\n".join(partes),
        parse_mode=None
    )

    # Envia os comprovantes anexados para análise.

    for recebimento in recebimentos:

        if recebimento.get("message_type") not in (
            "photo",
            "document"
        ):
            continue

        if not recebimento.get("file_id"):
            continue

        mensagem = {
            "id": recebimento.get("message_id"),
            "message_type": recebimento.get("message_type"),
            "file_id": recebimento.get("file_id"),
            "first_name": recebimento.get("first_name"),
            "last_name": recebimento.get("last_name"),
            "operation_id": recebimento.get("operation_id")
        }

        try:

            enviar_arquivo_pendente(
                chat_id,
                mensagem
            )

        except Exception as erro:

            print(
                f"ERRO AO ENVIAR COMPROVANTE "
                f"{recebimento['id']}: {erro}"
)


def processar_comando_analisar(chat_id, texto):

    partes = texto.strip().split()

    if len(partes) != 2:

        enviar_mensagem(
            chat_id,
            "Formato incorreto.\n\n"
            "Utilize:\n"
            "/analisar ID",
            parse_mode=None
        )

        return

    identificador = partes[1]

    try:

        payment_record_id = int(identificador)

        if payment_record_id <= 0:
            raise ValueError

    except ValueError:

        enviar_mensagem(
            chat_id,
            "O ID do recebimento deve ser um número inteiro positivo.",
            parse_mode=None
        )

        return

    try:

        iniciar_analise_recebimento(
            payment_record_id
        )

        enviar_mensagem(
            chat_id,
            f"✅ Recebimento {payment_record_id} colocado em análise.",
            parse_mode=None
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível iniciar a análise: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO INICIAR ANÁLISE DO RECEBIMENTO "
            f"{payment_record_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao iniciar a análise.",
            parse_mode=None
    )


def processar_comando_detalhar_recebimento(chat_id, texto):

    partes = texto.strip().split()

    if len(partes) != 2:

        enviar_mensagem(
            chat_id,
            "Formato incorreto.\n\n"
            "Utilize:\n"
            "/detalhar_recebimento ID",
            parse_mode=None
        )

        return

    try:

        payment_record_id = int(partes[1])

        if payment_record_id <= 0:
            raise ValueError

    except ValueError:

        enviar_mensagem(
            chat_id,
            "O ID do recebimento deve ser um número inteiro positivo.",
            parse_mode=None
        )

        return

    try:

        recebimento = obter_recebimento(
            payment_record_id
        )

        if not recebimento:

            enviar_mensagem(
                chat_id,
                f"⚠️ Recebimento {payment_record_id} não encontrado.",
                parse_mode=None
            )

            return

        cotacoes = listar_cotacoes_recebimento(
            payment_record_id
        )

        cotacoes_associadas = set(
            recebimento.get("quote_ids") or []
        )

        cotacoes_vinculadas = [
            cotacao
            for cotacao in cotacoes
            if cotacao["id"] in cotacoes_associadas
        ]

        cotacoes_disponiveis = [
            cotacao
            for cotacao in cotacoes
            if cotacao["id"] not in cotacoes_associadas
        ]

        partes_mensagem = [
            f"💳 RECEBIMENTO {payment_record_id}",
            "",
            f"Operação: {recebimento['operation_id']}",
            f"Status: {recebimento['status']}",
            "",
            f"✅ COTAÇÕES ASSOCIADAS: {len(cotacoes_vinculadas)}",
            ""
        ]

        if cotacoes_vinculadas:

            for cotacao in cotacoes_vinculadas:

                partes_mensagem.append(
                    f"Cotação ID: {cotacao['id']}"
                )

                partes_mensagem.append(
                    f"Calculadora: {cotacao['calculator_type']}"
                )

                partes_mensagem.append(
                    f"Valor de entrada: {cotacao['input_amount']}"
                )

                partes_mensagem.append(
                    f"Resultado: {cotacao['result_data']}"
                )

                partes_mensagem.append("------------------------")

        else:

            partes_mensagem.append(
                "Nenhuma cotação associada a este comprovante."
            )

        partes_mensagem.extend([
            "",
            f"📋 COTAÇÕES DISPONÍVEIS NA OPERAÇÃO: {len(cotacoes_disponiveis)}",
            ""
        ])

        if cotacoes_disponiveis:

            for cotacao in cotacoes_disponiveis:

                partes_mensagem.append(
                    f"Cotação ID: {cotacao['id']}"
                )

                partes_mensagem.append(
                    f"Calculadora: {cotacao['calculator_type']}"
                )

                partes_mensagem.append(
                    f"Valor de entrada: {cotacao['input_amount']}"
                )

                partes_mensagem.append(
                    f"Resultado: {cotacao['result_data']}"
                )

                partes_mensagem.append("------------------------")

        else:

            partes_mensagem.append(
                "Todas as cotações da operação já estão associadas a este comprovante."
            )

        enviar_mensagem(
            chat_id,
            "\n".join(partes_mensagem),
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO DETALHAR RECEBIMENTO "
            f"{payment_record_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao consultar o recebimento.",
            parse_mode=None
        )
        

def processar_comando_associar_recebimento(
    chat_id,
    texto,
    admin_id
):

    partes = texto.strip().split()

    if len(partes) != 3:

        enviar_mensagem(
            chat_id,
            "Formato incorreto.\n\n"
            "Utilize:\n"
            "/associar_recebimento ID_RECEBIMENTO ID_COTACAO,ID_COTACAO\n\n"
            "Exemplo:\n"
            "/associar_recebimento 15 101,102",
            parse_mode=None
        )

        return

    try:

        payment_record_id = int(partes[1])

        if payment_record_id <= 0:
            raise ValueError

        quote_ids = [
            int(identificador)
            for identificador in partes[2].split(",")
        ]

        if any(quote_id <= 0 for quote_id in quote_ids):
            raise ValueError

    except ValueError:

        enviar_mensagem(
            chat_id,
            "Informe IDs numéricos positivos para o recebimento e as cotações.",
            parse_mode=None
        )

        return

    try:

        resultado = associar_cotacoes_recebimento(
            payment_record_id,
            quote_ids,
            admin_id
        )

        cotacoes_texto = ", ".join(
            str(quote_id)
            for quote_id in resultado["quote_ids"]
        )

        enviar_mensagem(
            chat_id,
            f"✅ Cotações associadas ao recebimento {payment_record_id}.\n\n"
            f"Cotações: {cotacoes_texto}",
            parse_mode=None
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível associar as cotações: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO ASSOCIAR COTAÇÕES AO RECEBIMENTO "
            f"{payment_record_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao associar as cotações.",
            parse_mode=None
    )


def processar_comando_concluir_operacao(
    chat_id,
    texto,
    admin_id
):

    partes = texto.strip().split()

    if len(partes) != 2:

        enviar_mensagem(
            chat_id,
            "Formato incorreto.\n\n"
            "Utilize:\n"
            "/concluir_operacao ID_OPERACAO\n\n"
            "Exemplo:\n"
            "/concluir_operacao 15",
            parse_mode=None
        )

        return

    try:

        operation_id = int(partes[1])

        if operation_id <= 0:
            raise ValueError

    except ValueError:

        enviar_mensagem(
            chat_id,
            "O ID da operação deve ser um número inteiro positivo.",
            parse_mode=None
        )

        return

    try:

        resultado = registrar_confirmacao_recebimento_operacao(
            operation_id,
            admin_id
        )

        total = Decimal(
            str(resultado["total_amount"])
        )

        total_formatado = (
            f"{total:,.2f}"
            .replace(",", "X")
            .replace(".", ",")
            .replace("X", ".")
        )

        cotacoes_texto = ", ".join(
            str(quote_id)
            for quote_id in resultado["quote_ids"]
        )

        enviar_mensagem(
            chat_id,
            "✅ OPERAÇÃO CONCLUÍDA PARA INICIAR O PAGAMENTO\n\n"
            f"Operação: {operation_id}\n"
            f"Confirmação: {resultado['confirmation_id']}\n"
            f"Total consolidado: {total_formatado} "
            f"{resultado['currency']}\n"
            f"Quantidade de cotações: {resultado['quotes_count']}\n"
            f"Cotações: {cotacoes_texto}\n\n"
            "As associações foram consolidadas. "
            "O pagamento ainda não foi registrado como realizado.",
            parse_mode=None
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível concluir a operação: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO CONCLUIR OPERAÇÃO {operation_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao concluir a operação.",
            parse_mode=None
)


def processar_comando_cancelar_operacao(
    chat_id,
    texto,
    admin_id
):

    partes = texto.strip().split(maxsplit=2)

    if len(partes) != 3:

        enviar_mensagem(
            chat_id,
            "Formato incorreto.\n\n"
            "Utilize:\n"
            "/cancelar_operacao ID_OPERACAO MOTIVO\n\n"
            "Exemplo:\n"
            "/cancelar_operacao 15 Operação de teste encerrada.",
            parse_mode=None
        )

        return False

    try:

        operation_id = int(partes[1])

        if operation_id <= 0:
            raise ValueError

    except ValueError:

        enviar_mensagem(
            chat_id,
            "O ID da operação deve ser um número inteiro positivo.",
            parse_mode=None
        )

        return False

    motivo = partes[2].strip()

    if not motivo:

        enviar_mensagem(
            chat_id,
            "É obrigatório informar o motivo do cancelamento.",
            parse_mode=None
        )

        return False

    try:

        operacao = obter_operacao(operation_id)

        if not operacao:

            enviar_mensagem(
                chat_id,
                f"⚠️ Operação {operation_id} não encontrada.",
                parse_mode=None
            )

            return False

        if operacao["status"] == "cancelled":

            enviar_mensagem(
                chat_id,
                f"⚠️ A operação {operation_id} já está cancelada.",
                parse_mode=None
            )

            return False

        if operacao["status"] == "completed":

            enviar_mensagem(
                chat_id,
                f"⚠️ A operação {operation_id} já está concluída "
                "e não pode ser cancelada por este comando.",
                parse_mode=None
            )

            return False

        cancelamento = cancelar_operacao_com_historico(
            operation_id=operation_id,
            cancel_reason=motivo,
            cancelled_by=admin_id
        )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível cancelar a operação: {erro}",
            parse_mode=None
        )

        return False

    except Exception as erro:

        print(
            f"ERRO AO CANCELAR OPERAÇÃO {operation_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Não foi possível confirmar o cancelamento no banco de dados.",
            parse_mode=None
        )

        return False

    # --------------------------------------------------------
    # CANCELAMENTO CONFIRMADO NO BANCO DE DADOS
    # A partir daqui, o resultado definitivo é sucesso.
    # Falhas nas etapas seguintes não desfazem o cancelamento.
    # --------------------------------------------------------

    conversation_id = cancelamento["conversation_id"]

    try:

        conversa_cliente = obter_dados_conversa(
            conversation_id
        )

    except Exception as erro:

        print(
            f"ERRO AO RECUPERAR CONVERSA DA OPERAÇÃO "
            f"{operation_id}: {erro}"
        )

        conversa_cliente = None

    if conversa_cliente:

        chat_cliente = conversa_cliente["chat_id"]

        try:

            atualizar_status_conversa(
                conversation_id,
                "bot"
            )

        except Exception as erro:

            print(
                f"ERRO AO ATUALIZAR STATUS DA CONVERSA "
                f"DA OPERAÇÃO {operation_id}: {erro}"
            )

        try:

            atualizar_fluxo_cotacao(
                conversation_id,
                False
            )

        except Exception as erro:

            print(
                f"ERRO AO DESATIVAR FLUXO DE COTAÇÃO "
                f"DA OPERAÇÃO {operation_id}: {erro}"
            )

        clientes.pop(chat_cliente, None)

        try:

            resultado_cliente = enviar_mensagem(
                chat_cliente,
                "⚠️ Tu operación ha sido cancelada.\n\n"
                "Si tienes alguna duda, puedes comunicarte "
                "con nuestro asesor Miguel.\n\n"
                "¿Qué deseas hacer ahora?",
                teclado_pos_operacao(),
                parse_mode=None
            )

            if not resultado_cliente:

                print(
                    f"AVISO: NÃO FOI POSSÍVEL NOTIFICAR O CLIENTE "
                    f"DA OPERAÇÃO {operation_id}."
                )

        except Exception as erro:

            print(
                f"ERRO AO NOTIFICAR CLIENTE DA OPERAÇÃO "
                f"{operation_id}: {erro}"
            )

    else:

        print(
            f"AVISO: CONVERSA NÃO LOCALIZADA APÓS O CANCELAMENTO "
            f"DA OPERAÇÃO {operation_id}."
        )

    try:

        resultado_admin = enviar_mensagem(
            chat_id,
            "✅ OPERAÇÃO CANCELADA\n\n"
            f"Operação: {operation_id}\n"
            f"Motivo: {motivo}\n\n"
            "O histórico e os registros relacionados foram preservados.",
            parse_mode=None
        )

        if not resultado_admin:

            print(
                f"AVISO: NÃO FOI POSSÍVEL ENVIAR A CONFIRMAÇÃO "
                f"AO ADMINISTRADOR DA OPERAÇÃO {operation_id}."
            )

    except Exception as erro:

        print(
            f"ERRO AO NOTIFICAR ADMINISTRADOR SOBRE "
            f"O CANCELAMENTO DA OPERAÇÃO {operation_id}: {erro}"
        )

    return True
       

def processar_comando_classificacao(chat_id, texto):

    partes = texto.strip().split()

    if len(partes) != 2:

        enviar_mensagem(
            chat_id,
            "Formato incorreto.\n\n"
            "Utilize:\n"
            "/comprovante ID\n"
            "/beneficiario ID\n"
            "/conversa ID",
            parse_mode=None
        )

        return

    comando = partes[0].split("@")[0]
    identificador = partes[1]

    try:
        message_id = int(identificador)

        if message_id <= 0:
            raise ValueError

    except ValueError:

        enviar_mensagem(
            chat_id,
            "O ID da mensagem deve ser um número inteiro positivo.",
            parse_mode=None
        )

        return

    try:

        if comando == "/comprovante":

            payment_record_id = registrar_mensagem_como_comprovante(
                message_id
            )

            enviar_mensagem(
                chat_id,
                f"✅ Mensagem {message_id} registrada como comprovante.\n\n"
                f"Recebimento criado: {payment_record_id}\n"
                "Status: aguardando análise.",
                parse_mode=None
            )

        elif comando == "/beneficiario":

            classificar_mensagem_pendente(
                message_id,
                "beneficiary_data"
            )

            enviar_mensagem(
                chat_id,
                f"✅ Mensagem {message_id} classificada como dados do beneficiário.",
                parse_mode=None
            )

        elif comando == "/conversa":

            classificar_mensagem_pendente(
                message_id,
                "conversation"
            )

            enviar_mensagem(
                chat_id,
                f"✅ Mensagem {message_id} classificada como conversa.",
                parse_mode=None
            )

    except ValueError as erro:

        enviar_mensagem(
            chat_id,
            f"⚠️ Não foi possível classificar a mensagem: {erro}",
            parse_mode=None
        )

    except Exception as erro:

        print(
            f"ERRO AO CLASSIFICAR MENSAGEM {message_id}: {erro}"
        )

        enviar_mensagem(
            chat_id,
            "❌ Ocorreu um erro ao processar a classificação.",
            parse_mode=None
)


# ============================================================
# LOOP PRINCIPAL DO BOT
# ============================================================

def main():

    offset = None

    print("MiguelFM iniciado. Aguardando mensajes...")

    while True:

        try:

            resposta = requests.get(
                f"{BASE_URL}/getUpdates",
                params={
                    "offset": offset,
                    "timeout": 30
                },
                timeout=40
            )

            dados = resposta.json()

            for atualizacao in dados.get("result", []):

                offset = atualizacao["update_id"] + 1

                mensagem = atualizacao.get("message")

                if not mensagem:
                    continue

                chat_id = mensagem["chat"]["id"]
                texto = mensagem.get("text", "")
                
                # --------------------------------------------------------
                # COMANDOS ADMINISTRATIVOS
                # --------------------------------------------------------

                comando = texto.strip().split()[0] if texto.strip() else ""

                if comando.split("@")[0] == "/pendentes":

                    if eh_administrador(mensagem):

                        processar_comando_pendentes(chat_id)

                    continue

                if comando.split("@")[0] == "/recebimentos":

                    if eh_administrador(mensagem):

                        processar_comando_recebimentos(chat_id)

                    continue
                    
                if comando.split("@")[0] == "/detalhar_recebimento":

                    if eh_administrador(mensagem):

                        processar_comando_detalhar_recebimento(
                            chat_id,
                            texto
                        )

                    continue
                    
                if comando.split("@")[0] == "/associar_recebimento":

                    if eh_administrador(mensagem):

                        processar_comando_associar_recebimento(
                            chat_id,
                            texto,
                            mensagem["from"]["id"]
                        )

                    continue

                if comando.split("@")[0] == "/concluir_operacao":

                    if eh_administrador(mensagem):

                        processar_comando_concluir_operacao(
                            chat_id,
                            texto,
                            mensagem["from"]["id"]
                        )

                    continue
                    
                if comando.split("@")[0] == "/analisar":

                    if eh_administrador(mensagem):

                        processar_comando_analisar(
                            chat_id,
                            texto
                        )

                    continue
                    
                if comando.split("@")[0] in (
                    "/comprovante",
                    "/beneficiario",
                    "/conversa"
                ):

                    if eh_administrador(mensagem):

                        processar_comando_classificacao(
                            chat_id,
                            texto
                        )

                    continue
                    
                # --------------------------------------------------------
                # ATENDIMENTO MANUAL
                # --------------------------------------------------------

                try:

                    customer_id = salvar_cliente(
                        telegram_user_id=mensagem["from"]["id"],
                        username=mensagem["from"].get("username"),
                        first_name=mensagem["from"].get("first_name"),
                        last_name=mensagem["from"].get("last_name")
                    )

                    conversation_id = obter_ou_criar_conversa(
                        customer_id,
                        chat_id
                    )

                    conversa = obter_dados_conversa(
                        conversation_id
                    )

                    if conversa and conversa["status"] == "manual":

                        # Fotos e documentos permanecem no atendimento manual.
                        if mensagem.get("photo") or mensagem.get("document"):

                            processar_mensagem_manual(mensagem)

                            continue

                        # O botão de nova cotação e o comando /start
                        # devem iniciar o fluxo de cotação dentro do atendimento manual.
                        if texto in (
                            "💱 Nueva cotización",
                            "/start"
                        ):

                            processar_mensagem(
                                chat_id,
                                "💱 Nueva cotización"
                            )

                            continue

                        # Verifica se o fluxo de cotação está ativo.
                        if conversa.get("quote_flow_active"):

                            etapa_cotacao = conversa.get("quote_flow_stage")

                            comandos_cotacao = {
                                "🇧🇷➡️🇻🇪 Cotización Brasil → Venezuela",
                                "🇻🇪➡️🇧🇷 Cotización Venezuela → Brasil",
                                "💵 Reais a enviar para VZLA",
                                "💵 Dólar BCV a recibir en VZLA",
                                "🇻🇪 Bolívares a recibir en VZLA",
                                "💵 Equivalente en Dólares BCV a convertir en Reais",
                                "🇻🇪 Bolívares a enviar desde Vzla",
                                "🇧🇷 Reais a recibir en Brasil",
                                "💳 Ver datos para pagar",
                                "🔙 Volver a la atención"
                            }

                            # Comandos reconhecidos ou valor solicitado
                            # pela calculadora seguem para o processamento do bot.
                            if (
                                texto in comandos_cotacao
                                or etapa_cotacao == "awaiting_value"
                            ):

                                processar_mensagem(chat_id, texto)

                                continue

                        # Mensagens comuns continuam no atendimento manual.
                        processar_mensagem_manual(mensagem)

                        continue
                        
                except Exception as erro:

                    print(
                        f"ERRO AO VERIFICAR ATENDIMENTO MANUAL: {erro}"
                    )

                    # Se não for possível consultar o status,
                    # não processa a mensagem automaticamente.
                    continue
    
                # --------------------------------------------------------
                # RECEBIMENTO DE FOTOS E DOCUMENTOS
                # --------------------------------------------------------

                if mensagem.get("photo") or mensagem.get("document"):

                    print(
                        f"Comprovante recebido de {chat_id}."
                    )

                    try:
                        processar_comprovante(mensagem)

                    except Exception as erro:
                        print(
                            f"ERRO AO PROCESSAR COMPROVANTE: {erro}"
                        )

                        enviar_mensagem(
                            chat_id,
                            "❌ No fue posible registrar tu archivo. "
                            "Por favor, intenta enviarlo nuevamente."
                        )

                    continue

                # --------------------------------------------------------
                # MENSAGENS DE TEXTO
                # --------------------------------------------------------

                if not texto:
                    continue

                print(
                    f"Mensagem recebida de {chat_id}: {texto}"
                )

                processar_mensagem(chat_id, texto)

        except Exception as erro:

            print("\nERRO NO BOT:")
            print(erro)

            # Evita que um erro isolado encerre o bot.
            import time
            time.sleep(3)


if __name__ == "__main__":
    main()
