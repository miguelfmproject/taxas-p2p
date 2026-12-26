import os
import json
import time

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import URLError
from telegram_bot.database import (
    testar_conexao,
    criar_estrutura_banco,
    salvar_cliente,
    obter_ou_criar_conversa,
    obter_dados_conversa,
    salvar_mensagem
)

from telegram_bot.bot import (
    processar_mensagem,
    processar_mensagem_manual,
    processar_comprovante,
    clientes,
    converter_entrada_decimal,
    eh_administrador,
    processar_comando_pendentes,
    processar_comando_recebimentos,
    processar_comando_entregas_recotacao_pendentes,
    processar_comando_analisar,
    processar_comando_classificacao,
    processar_comando_detalhar_recebimento,
    processar_comando_associar_recebimento,
    processar_comando_concluir_operacao,
    processar_comando_cancelar_operacao,
    enviar_painel_administrativo,
    processar_callback_admin,
    encaminhar_mensagem_admin,
    encaminhar_arquivo_admin,
    processar_entrada_valor_recotacao_admin,
    processar_motivo_cancelamento_admin
)

from decimal import Decimal, InvalidOperation

PORT = int(os.environ.get("PORT", "8080"))

def mensagem_pertence_ao_fluxo_cotacao(texto, chat_id, conversa):
    """
    Permite encaminhar ao bot somente mensagens pertencentes
    ao fluxo de cotação durante o atendimento manual.

    Mensagens comuns continuam sendo registradas como pendentes.
    """

    # Botões que precisam ser processados mesmo
    # quando o fluxo de cotação está inativo.

    if texto in (
        "💱 Nueva cotización",
        "🆕 Iniciar nueva cotización"
    ):
        return bool(
            conversa
            and conversa.get("status") == "manual"
        )

    if not conversa or not conversa.get("quote_flow_active"):
        return False

    comandos_cotacao = {
        "💱 Nueva cotización",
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

    if texto in comandos_cotacao:
        return True

    cliente = clientes.get(chat_id)

    # Recuperar o estado da calculadora após reinicialização do bot.
    if (
        not cliente
        and conversa.get("quote_flow_stage") == "awaiting_value"
    ):

        direcao = conversa.get("quote_flow_direction")
        calculadora = conversa.get("quote_flow_calculator")

        if (
            direcao in ("brasil_venezuela", "venezuela_brasil")
            and isinstance(calculadora, int)
            and not isinstance(calculadora, bool)
            and 1 <= calculadora <= 6
            and (
                (calculadora <= 3 and direcao == "brasil_venezuela")
                or
                (calculadora >= 4 and direcao == "venezuela_brasil")
            )
        ):

            clientes[chat_id] = {
                "etapa": "aguardando_valor",
                "direcao": direcao,
                "calculadora": calculadora
            }

            cliente = clientes[chat_id]

    if not cliente or cliente.get("etapa") != "aguardando_valor":
        return False

    try:

        valor = converter_entrada_decimal(texto)

        numero = Decimal(valor)

        return numero.is_finite() and numero > 0

    except (InvalidOperation, ValueError, TypeError):
        return False
        
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
WEBHOOK_URL = os.environ.get("TELEGRAM_WEBHOOK_URL")


class TelegramWebhookHandler(BaseHTTPRequestHandler):

    def do_GET(self):

        if self.path == "/health":

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/json"
            )
            self.end_headers()

            resposta = {
                "status": "ok",
                "service": "RemitFlow Telegram Webhook"
            }

            self.wfile.write(
                json.dumps(resposta).encode("utf-8")
            )

            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self):

        if self.path != "/telegram/webhook":

            self.send_response(404)
            self.end_headers()
            return

        if WEBHOOK_SECRET:

            secret_recebido = self.headers.get(
                "X-Telegram-Bot-Api-Secret-Token"
            )

            if secret_recebido != WEBHOOK_SECRET:

                self.send_response(403)
                self.end_headers()
                return

        try:

            tamanho = int(
                self.headers.get(
                    "Content-Length",
                    "0"
                )
            )

            corpo = self.rfile.read(tamanho)

            atualizacao = json.loads(
                corpo.decode("utf-8")
            )

            callback_query = atualizacao.get("callback_query")

            if callback_query:

                processar_callback_admin(callback_query)

                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")
                return

            mensagem = atualizacao.get("message")

            if mensagem:

                chat = mensagem.get("chat", {})
                chat_id = chat.get("id")

                usuario = mensagem.get("from", {})
                telegram_user_id = usuario.get("id")

                if chat_id and telegram_user_id:

                    # ----------------------------------------
                    # ACESSO EXCLUSIVO DO ADMINISTRADOR
                    # ----------------------------------------

                    if eh_administrador(mensagem):

                        texto_admin = (
                            mensagem.get("text") or ""
                        ).strip()

                        comando_admin = (
                            texto_admin.split()[0].split("@")[0]
                            if texto_admin
                            else ""
                        )

                        if (
                            mensagem.get("photo")
                            or mensagem.get("document")
                            or mensagem.get("voice")
                            or mensagem.get("audio")
                        ):

                            encaminhar_arquivo_admin(
                                chat_id,
                                mensagem,
                                telegram_user_id
                            )

                            self.send_response(200)
                            self.end_headers()
                            self.wfile.write(b"OK")
                            return
                            
                        if mensagem.get("text") is not None:

                            if processar_motivo_cancelamento_admin(
                                chat_id,
                                telegram_user_id,
                                texto_admin
                            ):

                                self.send_response(200)
                                self.end_headers()
                                self.wfile.write(b"OK")
                                return

                            if processar_entrada_valor_recotacao_admin(
                                chat_id,
                                texto_admin
                            ):

                                self.send_response(200)
                                self.end_headers()
                                self.wfile.write(b"OK")
                                return
                                
                        if comando_admin in ("/start", "/painel"):

                            enviar_painel_administrativo(chat_id)

                        elif texto_admin == "📥 Operações pendentes":

                            from telegram_bot.bot import processar_comando_operacoes_pendentes

                            processar_comando_operacoes_pendentes(chat_id)

                        elif texto_admin == "💳 Recebimentos":

                            processar_comando_recebimentos(chat_id)

                        elif texto_admin == "🏠 Painel administrativo":

                            enviar_painel_administrativo(chat_id)

                        elif comando_admin == "/pendentes":

                            processar_comando_pendentes(chat_id)

                        elif comando_admin == "/recebimentos":

                            processar_comando_recebimentos(chat_id)
                            
                        elif comando_admin == "/entregas_recotacao_pendentes":

                            processar_comando_entregas_recotacao_pendentes(
                                chat_id
                            )
                            
                        elif comando_admin == "/analisar":

                            processar_comando_analisar(
                                chat_id,
                                texto_admin
                            )

                        elif comando_admin == "/detalhar_recebimento":

                            processar_comando_detalhar_recebimento(
                                chat_id,
                                texto_admin
                            )

                        elif comando_admin == "/associar_recebimento":

                            processar_comando_associar_recebimento(
                                chat_id,
                                texto_admin
                            )

                        elif comando_admin == "/concluir_operacao":

                            processar_comando_concluir_operacao(
                                chat_id,
                                texto_admin,
                                telegram_user_id
                            )

                        elif comando_admin == "/cancelar_operacao":

                            processar_comando_cancelar_operacao(
                                chat_id,
                                texto_admin,
                                telegram_user_id
                            )

                        elif comando_admin in (
                            "/comprovante",
                            "/beneficiario",
                            "/conversa"
                        ):

                            processar_comando_classificacao(
                                chat_id,
                                texto_admin
                            )

                        elif texto_admin and not texto_admin.startswith("/"):

                            encaminhar_mensagem_admin(
                                chat_id,
                                texto_admin,
                                telegram_user_id
                            )
                            
                        # A conta administrativa nunca entra
                        # no fluxo de atendimento dos clientes.

                        self.send_response(200)
                        self.end_headers()
                        self.wfile.write(b"OK")
                        return

                    # ----------------------------------------
                    # CADASTRO E FLUXO DOS CLIENTES
                    # ----------------------------------------

                    cliente_id = salvar_cliente(
                        telegram_user_id=telegram_user_id,
                        username=usuario.get("username"),
                        first_name=usuario.get("first_name"),
                        last_name=usuario.get("last_name")
                    )

                    print(
                        f"Cliente {cliente_id} cadastrado/atualizado no PostgreSQL."
                    )

                    conversa_id = obter_ou_criar_conversa(
                        customer_id=cliente_id,
                        chat_id=chat_id
                    )

                    print(
                        f"Conversa {conversa_id} localizada/criada no PostgreSQL."
                    )

                    conversa = obter_dados_conversa(
                        conversa_id
                    )
                    
                            
                    # ----------------------------------------
                    # ATENDIMENTO MANUAL
                    # ----------------------------------------

                    if conversa and conversa["status"] == "manual":

                        texto = mensagem.get("text")

                        # Fotos e documentos permanecem
                        # no registro manual de mensagens.
                        if mensagem.get("photo") or mensagem.get("document"):

                            processar_mensagem_manual(mensagem)

                        elif texto is not None:

                            texto_fluxo = texto.strip()

                            if texto_fluxo == "/start":
                                texto_fluxo = "💱 Nueva cotización"
                                
                            if mensagem_pertence_ao_fluxo_cotacao(
                                texto_fluxo,
                                chat_id,
                                conversa
                            ):

                                # Registrar a mensagem recebida
                                # no histórico da conversa.

                                mensagem_id = salvar_mensagem(
                                    conversation_id=conversa_id,
                                    telegram_message_id=mensagem.get("message_id"),
                                    direction="incoming",
                                    message_type="text",
                                    content=texto,
                                    sender_type="customer",
                                    sender_telegram_user_id=telegram_user_id
                                )

                                print(
                                    f"Mensagem {mensagem_id} registrada "
                                    f"no histórico da cotação manual."
                                )

                                print(
                                    f"Mensagem encaminhada ao fluxo "
                                    f"de cotação manual: {chat_id}"
                                )

                                processar_mensagem(
                                    chat_id,
                                    texto_fluxo
                                )

                            else:

                                processar_mensagem_manual(mensagem)

                        else:

                            processar_mensagem_manual(mensagem)

                        self.send_response(200)
                        self.end_headers()
                        self.wfile.write(b"OK")
                        return

                    # ----------------------------------------
                    # MENSAGENS DE TEXTO NO MODO BOT
                    # ----------------------------------------

                    texto = mensagem.get("text")

                    if texto is not None:

                        mensagem_id = salvar_mensagem(
                            conversation_id=conversa_id,
                            telegram_message_id=mensagem.get("message_id"),
                            direction="incoming",
                            message_type="text",
                            content=texto,
                            sender_type="customer",
                            sender_telegram_user_id=telegram_user_id
                        )

                        print(
                            f"Mensagem {mensagem_id} registrada no PostgreSQL."
                        )

                        print(
                            f"Mensagem recebida de {chat_id}: {texto}"
                        )

                        processar_mensagem(
                            chat_id,
                            texto
                        )

                    # ----------------------------------------
                    # FOTOS E DOCUMENTOS NO MODO BOT
                    # ----------------------------------------

                    elif mensagem.get("photo") or mensagem.get("document"):

                        print(
                            f"Arquivo recebido de {chat_id}."
                        )

                        processar_comprovante(
                            mensagem
                        )

            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        except Exception as erro:

            print("\nERRO AO PROCESSAR WEBHOOK:")
            print(erro)

            self.send_response(500)
            self.end_headers()

    def log_message(self, formato, *args):

        print(
            f"[WEBHOOK] {formato % args}"
        )


def registrar_webhook():

    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN não configurado."
        )

    if not WEBHOOK_URL:
        raise RuntimeError(
            "TELEGRAM_WEBHOOK_URL não configurada."
        )

    if not WEBHOOK_SECRET:
        raise RuntimeError(
            "TELEGRAM_WEBHOOK_SECRET não configurado."
        )

    url = (
        f"https://api.telegram.org/"
        f"bot{TELEGRAM_BOT_TOKEN}/setWebhook"
    )

    dados = {
        "url": WEBHOOK_URL,
        "secret_token": WEBHOOK_SECRET
    }

    corpo = json.dumps(dados).encode("utf-8")

    intervalos = [2, 5, 10, 20]
    total_tentativas = len(intervalos) + 1

    for tentativa in range(1, total_tentativas + 1):

        print(
            f"\nRegistrando webhook no Telegram "
            f"(tentativa {tentativa}/{total_tentativas})..."
        )

        requisicao = Request(
            url,
            data=corpo,
            headers={
                "Content-Type": "application/json"
            },
            method="POST"
        )

        try:

            with urlopen(requisicao, timeout=30) as resposta:

                resultado = json.loads(
                    resposta.read().decode("utf-8")
                )

            if not resultado.get("ok"):

                raise RuntimeError(
                    f"Telegram recusou o webhook: {resultado}"
                )

            print(
                "\nWebhook do Telegram registrado com sucesso."
            )

            print(
                f"URL: {WEBHOOK_URL}"
            )

            return

        except (URLError, TimeoutError, ConnectionError, OSError) as erro:

            print(
                f"Falha na tentativa {tentativa}: {erro}"
            )

            if tentativa == total_tentativas:
                raise RuntimeError(
                    "Não foi possível registrar o webhook "
                    f"após {total_tentativas} tentativas."
                ) from erro

            espera = intervalos[tentativa - 1]

            print(
                f"Nova tentativa em {espera} segundos..."
            )

            time.sleep(espera)


def main():

    print(
        "Iniciando RemitFlow Telegram Webhook..."
    )

    print(
        "\nTestando conexão com PostgreSQL..."
    )

    try:

        if testar_conexao():
            print(
                "POSTGRESQL: conexão estabelecida com sucesso."
            )
        else:
            print(
                "POSTGRESQL: teste de conexão não confirmado."
            )

    except Exception as erro:

        print(
            f"ERRO NA CONEXÃO COM POSTGRESQL: {erro}"
        )
    print(
        "\nVerificando estrutura do banco de dados..."
    )

    try:

        if criar_estrutura_banco():
            print(
                "POSTGRESQL: tabelas criadas ou verificadas com sucesso."
            )

    except Exception as erro:

        print(
            f"ERRO AO CRIAR ESTRUTURA DO BANCO: {erro}"
        )

    registrar_webhook()

    servidor = ThreadingHTTPServer(
        ("0.0.0.0", PORT),
        TelegramWebhookHandler
    )

    print(
        f"Servidor iniciado na porta {PORT}"
    )

    servidor.serve_forever()


if __name__ == "__main__":
    main()
