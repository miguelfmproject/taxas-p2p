import os
import json

from decimal import Decimal, ROUND_HALF_UP

import psycopg

from psycopg.types.json import Jsonb


# ============================================================
# CONEXÃO COM POSTGRESQL
# ============================================================

def obter_conexao():
    """
    Abre uma conexão com o PostgreSQL configurado no Railway.
    """

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError(
            "A variável DATABASE_URL não está configurada."
        )

    return psycopg.connect(
        database_url,
        connect_timeout=10
    )


def testar_conexao():
    """
    Testa a conexão com o PostgreSQL.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute("SELECT 1")
            resultado = cursor.fetchone()

    return resultado == (1,)


# ============================================================
# CONVERSÃO DE DADOS JSON
# ============================================================

def converter_jsonb(dados):
    """
    Converte objetos Python para JSONB.
    Também permite armazenar valores Decimal.
    """

    if dados is None:
        return None

    dados_serializados = json.loads(
        json.dumps(dados, default=str)
    )

    return Jsonb(dados_serializados)


# ============================================================
# ESTRUTURA DO BANCO
# ============================================================

def criar_estrutura_banco():
    """
    Executa o schema.sql e cria ou atualiza
    a estrutura do banco de dados.
    """

    from pathlib import Path

    caminho_schema = Path(__file__).with_name("schema.sql")

    if not caminho_schema.exists():
        raise FileNotFoundError(
            f"Arquivo SQL não encontrado: {caminho_schema}"
        )

    sql = caminho_schema.read_text(encoding="utf-8")

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql)

    return True


# ============================================================
# CLIENTES
# ============================================================

def salvar_cliente(
    telegram_user_id,
    username=None,
    first_name=None,
    last_name=None,
    phone=None
):
    """
    Cadastra um cliente ou atualiza seus dados existentes.
    Retorna o ID interno do cliente.
    """

    sql = """
        INSERT INTO customers (
            telegram_user_id,
            username,
            first_name,
            last_name,
            phone
        )
        VALUES (%s, %s, %s, %s, %s)

        ON CONFLICT (telegram_user_id)
        DO UPDATE SET
            username = COALESCE(EXCLUDED.username, customers.username),
            first_name = COALESCE(EXCLUDED.first_name, customers.first_name),
            last_name = COALESCE(EXCLUDED.last_name, customers.last_name),
            phone = COALESCE(EXCLUDED.phone, customers.phone),
            updated_at = NOW()

        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    telegram_user_id,
                    username,
                    first_name,
                    last_name,
                    phone
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


# ============================================================
# CONVERSAS
# ============================================================

def obter_ou_criar_conversa(customer_id, chat_id):
    """
    Localiza uma conversa existente ou cria uma nova.
    Retorna o ID interno da conversa.
    """

    sql = """
        INSERT INTO conversations (
            customer_id,
            chat_id
        )
        VALUES (%s, %s)

        ON CONFLICT (chat_id)
        DO UPDATE SET
            customer_id = EXCLUDED.customer_id,
            updated_at = NOW()

        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    customer_id,
                    chat_id
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def obter_conversa_por_chat_id(chat_id):
    """
    Busca uma conversa pelo identificador do Telegram.
    Retorna None se não existir.
    """

    sql = """
        SELECT id
        FROM conversations
        WHERE chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (chat_id,))
            resultado = cursor.fetchone()

    if resultado:
        return resultado[0]

    return None


def obter_dados_conversa(conversation_id):
    """
    Recupera informações da conversa e do cliente.
    """

    sql = """
        SELECT
            c.id,
            c.customer_id,
            c.chat_id,
            c.status,
            c.created_at,
            c.quote_flow_active,
            c.quote_flow_stage,
            c.quote_flow_direction,
            c.quote_flow_calculator,
            cu.telegram_user_id,
            cu.username,
            cu.first_name,
            cu.last_name,
            cu.phone
        FROM conversations c
        INNER JOIN customers cu
            ON cu.id = c.customer_id
        WHERE c.id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (conversation_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "customer_id": resultado[1],
        "chat_id": resultado[2],
        "status": resultado[3],
        "created_at": resultado[4],
        "quote_flow_active": resultado[5],
        "quote_flow_stage": resultado[6],
        "quote_flow_direction": resultado[7],
        "quote_flow_calculator": resultado[8],
        "telegram_user_id": resultado[9],
        "username": resultado[10],
        "first_name": resultado[11],
        "last_name": resultado[12],
        "phone": resultado[13]
    }


def atualizar_fluxo_cotacao(
    conversation_id,
    ativo
):
    """
    Ativa ou desativa o fluxo de nova cotação
    sem alterar o status do atendimento manual.
    """

    if not isinstance(ativo, bool):
        raise ValueError(
            "O estado do fluxo de cotação deve ser booleano."
        )

    sql = """
        UPDATE conversations
        SET
            quote_flow_active = %s,

            quote_flow_stage = CASE
                WHEN %s = FALSE THEN NULL
                ELSE quote_flow_stage
            END,

            quote_flow_direction = CASE
                WHEN %s = FALSE THEN NULL
                ELSE quote_flow_direction
            END,

            quote_flow_calculator = CASE
                WHEN %s = FALSE THEN NULL
                ELSE quote_flow_calculator
            END,

            updated_at = NOW()
        WHERE id = %s
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    ativo,
                    ativo,
                    ativo,
                    ativo,
                    conversation_id
                )
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError("Conversa não encontrada.")

    return resultado[0]


def atualizar_estado_fluxo_cotacao(
    conversation_id,
    stage,
    direction=None,
    calculator=None
):
    """
    Salva a etapa atual da cotação manual
    para permitir recuperar o fluxo após reinicializações.
    """

    etapas_validas = (
        "awaiting_direction",
        "awaiting_calculator",
        "awaiting_value",
        "quote_available"
    )

    direcoes_validas = (
        "brasil_venezuela",
        "venezuela_brasil"
    )

    if stage not in etapas_validas:
        raise ValueError("Etapa do fluxo de cotação inválida.")

    if direction is not None and direction not in direcoes_validas:
        raise ValueError("Direção da cotação inválida.")

    if calculator is not None:
        if (
            not isinstance(calculator, int)
            or isinstance(calculator, bool)
            or calculator not in (1, 2, 3, 4, 5, 6)
        ):
            raise ValueError("Calculadora inválida.")

    sql = """
        UPDATE conversations
        SET
            quote_flow_stage = %s,
            quote_flow_direction = %s,
            quote_flow_calculator = %s,
            updated_at = NOW()
        WHERE id = %s
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    stage,
                    direction,
                    calculator,
                    conversation_id
                )
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError("Conversa não encontrada.")

    return resultado[0]


def atualizar_status_conversa(
    conversation_id,
    status
):
    """
    Altera o modo de atendimento:
    bot, manual ou closed.
    """

    if status not in ("bot", "manual", "closed"):
        raise ValueError("Status de conversa inválido.")

    sql = """
        UPDATE conversations
        SET
            status = %s,

            manual_started_at = CASE
                WHEN %s = 'manual' AND status <> 'manual' THEN NOW()
                ELSE manual_started_at
            END,

            manual_ended_at = CASE
                WHEN %s = 'manual' THEN NULL
                WHEN status = 'manual' THEN NOW()
                ELSE manual_ended_at
            END,

            updated_at = NOW()

        WHERE id = %s

        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    status,
                    status,
                    status,
                    conversation_id
                )
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError("Conversa não encontrada.")

    return resultado[0]


# ============================================================
# MENSAGENS
# ============================================================

def salvar_mensagem(
    conversation_id,
    telegram_message_id=None,
    direction="incoming",
    message_type="text",
    content=None,
    file_id=None,
    sender_type=None,
    sender_telegram_user_id=None,
    file_unique_id=None,
    file_name=None,
    mime_type=None,
    file_size=None,
    operation_id=None,
    payment_record_id=None,
    message_classification=None
):
    """
    Registra uma mensagem no histórico.

    sender_type:
        customer
        admin
        bot

    message_classification:
        pending
        payment_proof
        beneficiary_data
        conversation

    Permite associar mensagens a operações,
    recebimentos específicos e classificações.
    """

    if direction not in ("incoming", "outgoing"):
        raise ValueError("Direção da mensagem inválida.")

    if sender_type is None:
        sender_type = (
            "customer" if direction == "incoming" else "bot"
        )

    if sender_type not in ("customer", "admin", "bot"):
        raise ValueError("Tipo de remetente inválido.")

    classificacoes_validas = (
        "pending",
        "payment_proof",
        "beneficiary_data",
        "conversation"
    )

    if (
        message_classification is not None
        and message_classification not in classificacoes_validas
    ):
        raise ValueError("Classificação da mensagem inválida.")

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            # Se houver recebimento, verifica a operação associada.
            if payment_record_id is not None:

                cursor.execute(
                    """
                    SELECT operation_id
                    FROM payment_records
                    WHERE id = %s;
                    """,
                    (payment_record_id,)
                )

                recebimento = cursor.fetchone()

                if not recebimento:
                    raise ValueError("Recebimento não encontrado.")

                operacao_recebimento = recebimento[0]

                cursor.execute(
                    """
                    SELECT id
                    FROM operations
                    WHERE
                        id = %s
                        AND conversation_id = %s;
                    """,
                    (
                        operacao_recebimento,
                        conversation_id
                    )
                )

                if not cursor.fetchone():
                    raise ValueError(
                        "O recebimento não pertence "
                        "à conversa informada."
                    )

                if (
                    operation_id is not None
                    and operation_id != operacao_recebimento
                ):
                    raise ValueError(
                        "A mensagem e o recebimento "
                        "pertencem a operações diferentes."
                    )

                operation_id = operacao_recebimento

            sql = """
                INSERT INTO messages (
                    conversation_id,
                    telegram_message_id,
                    direction,
                    message_type,
                    content,
                    file_id,
                    sender_type,
                    sender_telegram_user_id,
                    file_unique_id,
                    file_name,
                    mime_type,
                    file_size,
                    operation_id,
                    payment_record_id,
                    message_classification
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING id;
            """

            cursor.execute(
                sql,
                (
                    conversation_id,
                    telegram_message_id,
                    direction,
                    message_type,
                    content,
                    file_id,
                    sender_type,
                    sender_telegram_user_id,
                    file_unique_id,
                    file_name,
                    mime_type,
                    file_size,
                    operation_id,
                    payment_record_id,
                    message_classification
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def listar_mensagens_conversa(
    conversation_id,
    limite=100
):
    """
    Recupera as mensagens de uma conversa.
    """

    limite = max(1, min(int(limite), 500))

    sql = """
        SELECT
            id,
            telegram_message_id,
            direction,
            message_type,
            content,
            file_id,
            sender_type,
            sender_telegram_user_id,
            file_unique_id,
            file_name,
            mime_type,
            file_size,
            operation_id,
            payment_record_id,
            created_at
        FROM messages
        WHERE conversation_id = %s
        ORDER BY created_at DESC, id DESC
        LIMIT %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    conversation_id,
                    limite
                )
            )

            resultados = cursor.fetchall()

    return [
        {
            "id": r[0],
            "telegram_message_id": r[1],
            "direction": r[2],
            "message_type": r[3],
            "content": r[4],
            "file_id": r[5],
            "sender_type": r[6],
            "sender_telegram_user_id": r[7],
            "file_unique_id": r[8],
            "file_name": r[9],
            "mime_type": r[10],
            "file_size": r[11],
            "operation_id": r[12],
            "payment_record_id": r[13],
            "created_at": r[14]
        }
        for r in resultados
    ]


def listar_mensagens_pendentes(limite=20):
    """
    Lista mensagens recebidas de clientes que aguardam
    análise e classificação pelo administrador.
    """

    limite = max(1, min(int(limite), 100))

    sql = """
        SELECT
            m.id,
            m.conversation_id,
            m.telegram_message_id,
            m.message_type,
            m.content,
            m.file_id,
            m.file_name,
            m.mime_type,
            m.file_size,
            m.operation_id,
            m.sender_telegram_user_id,
            m.created_at,
            c.chat_id,
            cu.first_name,
            cu.last_name,
            cu.username

        FROM messages m

        INNER JOIN conversations c
            ON c.id = m.conversation_id

        INNER JOIN customers cu
            ON cu.id = c.customer_id

        INNER JOIN operations o
            ON o.id = m.operation_id

        WHERE
            m.direction = 'incoming'
            AND m.sender_type = 'customer'
            AND m.message_classification = 'pending'
            AND o.status IN (
                'created',
                'awaiting_payment',
                'proof_received',
                'payment_verification',
                'payment_received',
                'awaiting_payout',
                'payout_sent'
            )

        ORDER BY
            m.created_at ASC,
            m.id ASC

        LIMIT %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                sql,
                (limite,)
            )

            resultados = cursor.fetchall()

    return [
        {
            "id": r[0],
            "conversation_id": r[1],
            "telegram_message_id": r[2],
            "message_type": r[3],
            "content": r[4],
            "file_id": r[5],
            "file_name": r[6],
            "mime_type": r[7],
            "file_size": r[8],
            "operation_id": r[9],
            "sender_telegram_user_id": r[10],
            "created_at": r[11],
            "chat_id": r[12],
            "first_name": r[13],
            "last_name": r[14],
            "username": r[15]
        }
        for r in resultados
    ]


# ============================================================
# COTAÇÕES
# ============================================================

def salvar_cotacao(
    conversation_id,
    calculator_type,
    input_amount,
    result_data,
    rate_snapshot,
    quote_kind="customer",
    reference_quote_id=None
):
    """
    Registra uma cotação.

    quote_kind:
        customer
        admin_recalculation

    reference_quote_id:
        Cotação original usada como referência das taxas.
    """

    if quote_kind not in (
        "customer",
        "admin_recalculation"
    ):
        raise ValueError("Tipo de cotação inválido.")

    resultado_json = converter_jsonb(result_data)
    taxas_json = converter_jsonb(rate_snapshot)

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            if reference_quote_id is not None:

                cursor.execute(
                    """
                    SELECT id
                    FROM quotes
                    WHERE
                        id = %s
                        AND conversation_id = %s;
                    """,
                    (
                        reference_quote_id,
                        conversation_id
                    )
                )

                if not cursor.fetchone():
                    raise ValueError(
                        "Cotação de referência inexistente "
                        "ou pertencente a outra conversa."
                    )

            cursor.execute(
                """
                INSERT INTO quotes (
                    conversation_id,
                    calculator_type,
                    input_amount,
                    result_data,
                    rate_snapshot,
                    quote_kind,
                    reference_quote_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    conversation_id,
                    calculator_type,
                    input_amount,
                    resultado_json,
                    taxas_json,
                    quote_kind,
                    reference_quote_id
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def obter_cotacao_por_id(quote_id):
    """
    Recupera uma cotação específica.
    """

    sql = """
        SELECT
            id,
            conversation_id,
            calculator_type,
            input_amount,
            result_data,
            rate_snapshot,
            status,
            quote_kind,
            reference_quote_id,
            created_at
        FROM quotes
        WHERE id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (quote_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "conversation_id": resultado[1],
        "calculator_type": resultado[2],
        "input_amount": resultado[3],
        "result_data": resultado[4],
        "rate_snapshot": resultado[5],
        "status": resultado[6],
        "quote_kind": resultado[7],
        "reference_quote_id": resultado[8],
        "created_at": resultado[9]
    }


def listar_cotacoes_conversa(
    conversation_id,
    limite=5,
    antes_de_id=None,
    incluir_recalculos=False
):
    """
    Lista as cotações de uma conversa.

    Por padrão, mostra somente cotações solicitadas
    pelo cliente, sem misturar recálculos administrativos.

    Permite buscar registros anteriores usando antes_de_id.
    """

    limite = max(1, min(int(limite), 100))

    sql = """
        SELECT
            id,
            calculator_type,
            input_amount,
            result_data,
            rate_snapshot,
            status,
            quote_kind,
            reference_quote_id,
            created_at
        FROM quotes
        WHERE conversation_id = %s
    """

    parametros = [conversation_id]

    if not incluir_recalculos:
        sql += " AND quote_kind = 'customer'"

    if antes_de_id is not None:
        sql += " AND id < %s"
        parametros.append(antes_de_id)

    sql += """
        ORDER BY created_at DESC, id DESC
        LIMIT %s;
    """

    parametros.append(limite)

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, parametros)
            resultados = cursor.fetchall()

    return [
        {
            "id": r[0],
            "calculator_type": r[1],
            "input_amount": r[2],
            "result_data": r[3],
            "rate_snapshot": r[4],
            "status": r[5],
            "quote_kind": r[6],
            "reference_quote_id": r[7],
            "created_at": r[8]
        }
        for r in resultados
    ]


def obter_ultima_cotacao(conversation_id):
    """
    Busca a última cotação normal do cliente.

    Não considera recálculos administrativos como
    a última cotação solicitada pelo cliente.
    """

    sql = """
        SELECT
            id,
            calculator_type,
            input_amount,
            result_data,
            rate_snapshot,
            status,
            created_at,
            quote_kind,
            reference_quote_id
        FROM quotes
        WHERE
            conversation_id = %s
            AND quote_kind = 'customer'
        ORDER BY created_at DESC, id DESC
        LIMIT 1;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (conversation_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "calculator_type": resultado[1],
        "input_amount": resultado[2],
        "result_data": resultado[3],
        "rate_snapshot": resultado[4],
        "status": resultado[5],
        "created_at": resultado[6],
        "quote_kind": resultado[7],
        "reference_quote_id": resultado[8]
    }
    

def listar_cotacoes_recebimento(payment_record_id):
    """
    Lista as cotações de cliente vinculadas à operação
    do recebimento informado.

    Não inclui recálculos administrativos.
    """

    sql = """
        SELECT
            q.id,
            q.calculator_type,
            q.input_amount,
            q.result_data,
            q.rate_snapshot,
            q.status,
            q.created_at,
            q.reference_quote_id

        FROM payment_records p

        INNER JOIN operations o
            ON o.id = p.operation_id

        INNER JOIN operation_quotes oq
            ON oq.operation_id = o.id

        INNER JOIN quotes q
            ON q.id = oq.quote_id

        WHERE
            p.id = %s
            AND q.quote_kind = 'customer'

        ORDER BY q.created_at ASC, q.id ASC;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (payment_record_id,)
            )

            resultados = cursor.fetchall()

    return [
        {
            "id": resultado[0],
            "calculator_type": resultado[1],
            "input_amount": resultado[2],
            "result_data": resultado[3],
            "rate_snapshot": resultado[4],
            "status": resultado[5],
            "created_at": resultado[6],
            "reference_quote_id": resultado[7]
        }
        for resultado in resultados
    ]


# ============================================================
# OPERAÇÕES
# ============================================================

def criar_operacao(conversation_id):
    """
    Cria uma nova operação de remessa.
    """

    sql = """
        INSERT INTO operations (
            conversation_id
        )
        VALUES (%s)
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (conversation_id,))
            resultado = cursor.fetchone()

    return resultado[0]


def vincular_cotacao_operacao(operation_id, quote_id):
    """
    Vincula uma cotação a uma operação.

    Uma cotação só pode pertencer a uma operação.
    O vínculo permanece válido mesmo após o encerramento
    ou cancelamento da operação.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            # Confere se a operação e a cotação existem
            # e pertencem à mesma conversa.
            cursor.execute(
                """
                SELECT
                    o.conversation_id,
                    q.conversation_id
                FROM operations o
                CROSS JOIN quotes q
                WHERE
                    o.id = %s
                    AND q.id = %s
                    AND q.quote_kind = 'customer'
                FOR UPDATE OF q;
                """,
                (
                    operation_id,
                    quote_id
                )
            )

            dados = cursor.fetchone()

            if not dados or dados[0] != dados[1]:
                raise ValueError(
                    "Operação ou cotação inexistente, "
                    "ou pertencente a conversas diferentes."
                )

            # Verifica se a cotação já pertence
            # a alguma operação, independentemente do status.
            cursor.execute(
                """
                SELECT operation_id, id
                FROM operation_quotes
                WHERE quote_id = %s
                LIMIT 1;
                """,
                (quote_id,)
            )

            vinculo_existente = cursor.fetchone()

            if vinculo_existente:

                operacao_existente = vinculo_existente[0]
                vinculo_id = vinculo_existente[1]

                if operacao_existente == operation_id:
                    return vinculo_id

                raise ValueError(
                    f"A cotação #{quote_id} já pertence "
                    f"à operação #{operacao_existente} "
                    "e não pode ser reutilizada."
                )

            # Não existe vínculo anterior: tenta criar o vínculo.
            cursor.execute(
                """
                INSERT INTO operation_quotes (
                    operation_id,
                    quote_id
                )
                VALUES (%s, %s)
                ON CONFLICT (quote_id)
                DO NOTHING
                RETURNING id;
                """,
                (
                    operation_id,
                    quote_id
                )
            )

            resultado = cursor.fetchone()

            if not resultado:
                raise ValueError(
                    f"A cotação #{quote_id} já foi "
                    "vinculada a outra operação."
                )

    return resultado[0]


class OperacaoAbertaError(ValueError):
    """Indica que o cliente já possui uma operação em andamento."""
    pass


def criar_operacao_com_cotacao(
    conversation_id,
    quote_id
):
    """
    Cria uma operação e vincula a cotação.

    Permite somente uma operação aberta por conversa.
    Se a mesma cotação já estiver vinculada à operação
    aberta, reutiliza o vínculo existente.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            # Bloqueia a conversa durante a verificação e criação.
            cursor.execute(
                """
                SELECT id
                FROM conversations
                WHERE id = %s
                FOR UPDATE;
                """,
                (conversation_id,)
            )

            conversa = cursor.fetchone()

            if not conversa:
                raise ValueError("Conversa não encontrada.")

            # Confirma que a cotação pertence à conversa.
            cursor.execute(
                """
                SELECT id
                FROM quotes
                WHERE
                    id = %s
                    AND conversation_id = %s
                    AND quote_kind = 'customer'
                FOR UPDATE;
                """,
                (
                    quote_id,
                    conversation_id
                )
            )

            cotacao = cursor.fetchone()

            if not cotacao:
                raise ValueError(
                    "Cotação inexistente, não é uma cotação "
                    "normal ou pertence a outra conversa."
                )

            # Verifica se a cotação já pertence
            # a alguma operação, independentemente do status.
            cursor.execute(
                """
                SELECT
                    oq.operation_id,
                    oq.id,
                    o.status
                FROM operation_quotes oq
                INNER JOIN operations o
                    ON o.id = oq.operation_id
                WHERE oq.quote_id = %s
                ORDER BY oq.operation_id DESC;
                """,
                (quote_id,)
            )

            vinculos_existentes = cursor.fetchall()

            if vinculos_existentes:

                operacoes_vinculadas = {
                    vinculo[0]
                    for vinculo in vinculos_existentes
                }

                if len(operacoes_vinculadas) > 1:
                    raise ValueError(
                        f"A cotação #{quote_id} possui vínculos "
                        "com mais de uma operação. "
                        "Não é possível reutilizá-la."
                    )

                operation_id_existente = vinculos_existentes[0][0]
                vinculo_id = vinculos_existentes[0][1]
                status_existente = vinculos_existentes[0][2]

                if status_existente not in (
                    "completed",
                    "cancelled"
                ):
                    return operation_id_existente, vinculo_id

                raise ValueError(
                    f"A cotação #{quote_id} já pertence "
                    f"à operação #{operation_id_existente}, "
                    "que foi encerrada. Não pode ser reutilizada."
                )

            # Verifica se existe qualquer operação aberta.
            cursor.execute(
                """
                SELECT id
                FROM operations
                WHERE
                    conversation_id = %s
                    AND status NOT IN ('completed', 'cancelled')
                ORDER BY id DESC
                LIMIT 1;
                """,
                (conversation_id,)
            )

            operacao_aberta = cursor.fetchone()

            if operacao_aberta:

                operation_id = operacao_aberta[0]

                # Vincula a nova cotação à operação existente.
                cursor.execute(
                    """
                    INSERT INTO operation_quotes (
                        operation_id,
                        quote_id
                    )
                    VALUES (%s, %s)
                    ON CONFLICT (quote_id)
                    DO NOTHING
                    RETURNING id;
                    """,
                    (
                        operation_id,
                        quote_id
                    )
                )

                vinculo = cursor.fetchone()

                if not vinculo:
                    raise ValueError(
                        f"A cotação #{quote_id} já pertence "
                        "a outra operação. Não pode ser reutilizada."
                    )

                vinculo_id = vinculo[0]

                return operation_id, vinculo_id

            # Não existe operação aberta: pode criar uma nova.
            cursor.execute(
                """
                INSERT INTO operations (
                    conversation_id
                )
                VALUES (%s)
                RETURNING id;
                """,
                (conversation_id,)
            )

            operation_id = cursor.fetchone()[0]

            cursor.execute(
                """
                INSERT INTO operation_quotes (
                    operation_id,
                    quote_id
                )
                VALUES (%s, %s)
                ON CONFLICT (quote_id)
                DO NOTHING
                RETURNING id;
                """,
                (
                    operation_id,
                    quote_id
                )
            )

            vinculo = cursor.fetchone()

            if not vinculo:
                raise ValueError(
                    f"A cotação #{quote_id} já pertence "
                    "a outra operação. Não pode ser reutilizada."
                )

            vinculo_id = vinculo[0]

    return operation_id, vinculo_id


def criar_operacao_com_cotacoes_recentes(conversation_id):
    """
    Cria ou reutiliza uma operação e vincula
    todas as cotações normais dos últimos 24 horas.

    Retorna:
        operation_id, quote_ids
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            # Bloqueia a conversa durante a operação.
            cursor.execute(
                """
                SELECT id
                FROM conversations
                WHERE id = %s
                FOR UPDATE;
                """,
                (conversation_id,)
            )

            conversa = cursor.fetchone()

            if not conversa:
                raise ValueError("Conversa não encontrada.")

            # Busca todas as cotações normais
            # criadas nas últimas 24 horas.
            cursor.execute(
                """
                SELECT id
                FROM quotes q
                WHERE
                    q.conversation_id = %s
                    AND q.quote_kind = 'customer'
                    AND q.created_at >= NOW() - INTERVAL '24 hours'
                    AND NOT EXISTS (
                        SELECT 1
                        FROM operation_quotes oq
                        WHERE oq.quote_id = q.id
                    )
                ORDER BY q.created_at ASC, q.id ASC;
                """,
                (conversation_id,)
            )

            cotacoes = cursor.fetchall()

            if not cotacoes:
                raise ValueError(
                    "Não existem cotações normais "
                    "nas últimas 24 horas."
                )

            quote_ids = [r[0] for r in cotacoes]

            # Procura uma operação ainda aberta.
            cursor.execute(
                """
                SELECT id
                FROM operations
                WHERE
                    conversation_id = %s
                    AND status NOT IN ('completed', 'cancelled')
                ORDER BY id DESC
                LIMIT 1;
                """,
                (conversation_id,)
            )

            operacao = cursor.fetchone()

            if operacao:
                operation_id = operacao[0]

            else:
                # Cria uma operação se não existir
                # nenhuma operação aberta.
                cursor.execute(
                    """
                    INSERT INTO operations (
                        conversation_id
                    )
                    VALUES (%s)
                    RETURNING id;
                    """,
                    (conversation_id,)
                )

                operation_id = cursor.fetchone()[0]

            # Vincula somente cotações que ainda não
            # pertencem a nenhuma operação.
            for quote_id in quote_ids:

                cursor.execute(
                    """
                    INSERT INTO operation_quotes (
                        operation_id,
                        quote_id
                    )
                    VALUES (%s, %s)
                    ON CONFLICT (quote_id)
                    DO NOTHING
                    RETURNING id;
                    """,
                    (
                        operation_id,
                        quote_id
                    )
                )

                vinculo = cursor.fetchone()

                if not vinculo:
                    raise ValueError(
                        f"A cotação #{quote_id} já possui "
                        "vínculo com outra operação. "
                        "Não pode ser reutilizada."
                    )

    return operation_id, quote_ids


def atualizar_status_operacao(
    operation_id,
    status,
    cancel_reason=None
):
    """
    Atualiza o status de uma operação ainda ativa.

    Operações concluídas ou canceladas não podem
    receber novas atualizações por esta função.
    """

    status_validos = (
        "created",
        "awaiting_payment",
        "proof_received",
        "payment_verification",
        "payment_received",
        "awaiting_payout",
        "payout_sent"
    )

    if status not in status_validos:
        raise ValueError("Status de operação inválido.")

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            status_atual = operacao[0]

            if status_atual in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível atualizar uma operação "
                    "concluída ou cancelada."
                )

            cursor.execute(
                """
                UPDATE operations
                SET
                    status = %s,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id;
                """,
                (
                    status,
                    operation_id
                )
            )

            resultado = cursor.fetchone()

            if not resultado:
                raise ValueError("Não foi possível atualizar a operação.")

    return resultado[0]


def cancelar_operacao_com_historico(
    operation_id,
    cancel_reason,
    cancelled_by
):
    """
    Cancela uma operação e registra o evento
    dentro da mesma transação.
    """

    if (
        isinstance(operation_id, bool)
        or not isinstance(operation_id, int)
        or operation_id <= 0
    ):
        raise ValueError("ID de operação inválido.")

    if not cancel_reason or not cancel_reason.strip():
        raise ValueError("Informe o motivo do cancelamento.")

    if (
        isinstance(cancelled_by, bool)
        or not isinstance(cancelled_by, int)
        or cancelled_by <= 0
    ):
        raise ValueError("Administrador inválido.")

    motivo = cancel_reason.strip()

    metadata_json = converter_jsonb({
        "cancel_reason": motivo
    })

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT conversation_id, status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            conversation_id = operacao[0]
            status_atual = operacao[1]

            if status_atual == "completed":
                raise ValueError(
                    "Uma operação concluída não pode ser cancelada."
                )

            if status_atual == "cancelled":
                raise ValueError(
                    "Esta operação já está cancelada."
                )

            cursor.execute(
                """
                UPDATE operations
                SET
                    status = 'cancelled',
                    cancel_reason = %s,
                    cancelled_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s;
                """,
                (
                    motivo,
                    operation_id
                )
            )

            cursor.execute(
                """
                INSERT INTO operation_events (
                    conversation_id,
                    operation_id,
                    event_type,
                    description,
                    actor_type,
                    actor_telegram_user_id,
                    metadata
                )
                VALUES (
                    %s,
                    %s,
                    'operation_cancelled',
                    %s,
                    'admin',
                    %s,
                    %s
                );
                """,
                (
                    conversation_id,
                    operation_id,
                    f"Operação cancelada. Motivo: {motivo}",
                    cancelled_by,
                    metadata_json
                )
            )

    return {
        "operation_id": operation_id,
        "conversation_id": conversation_id,
        "cancel_reason": motivo,
        "status": "cancelled"
    }


def obter_operacao(operation_id):
    """
    Recupera os dados de uma operação.
    """

    sql = """
        SELECT
            id,
            conversation_id,
            status,
            cancel_reason,
            completed_at,
            cancelled_at,
            created_at,
            updated_at
        FROM operations
        WHERE id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (operation_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "conversation_id": resultado[1],
        "status": resultado[2],
        "cancel_reason": resultado[3],
        "completed_at": resultado[4],
        "cancelled_at": resultado[5],
        "created_at": resultado[6],
        "updated_at": resultado[7]
    }
    

def obter_operacao_ativa_conversa(conversation_id):
    """
    Recupera a operação ativa mais recente de uma conversa.

    Operações concluídas ou canceladas não são consideradas.
    """

    sql = """
        SELECT
            id,
            conversation_id,
            status
        FROM operations
        WHERE
            conversation_id = %s
            AND status IN (
                'created',
                'awaiting_payment',
                'proof_received',
                'payment_verification',
                'payment_received',
                'awaiting_payout',
                'payout_sent'
            )
        ORDER BY created_at DESC, id DESC
        LIMIT 1;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (conversation_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "conversation_id": resultado[1],
        "status": resultado[2]
    }


def listar_operacoes_pendentes(limite=20):
    """
    Lista operações ainda abertas para atendimento administrativo.
    """
    limite = max(1, min(int(limite), 100))

    sql = """
        SELECT
            o.id,
            o.status,
            o.created_at,
            cu.first_name,
            cu.last_name,

            BOOL_OR(
                q.calculator_type IN (
                    'brasil_venezuela_reais_enviar',
                    'brasil_venezuela_dolares_receber',
                    'brasil_venezuela_bolivares_receber'
                )
            ) AS brasil_venezuela,

            BOOL_OR(
                q.calculator_type IN (
                    'venezuela_brasil_dolares_converter',
                    'venezuela_brasil_bolivares_enviar',
                    'venezuela_brasil_reais_receber'
                )
            ) AS venezuela_brasil

        FROM operations o

        INNER JOIN conversations c
            ON c.id = o.conversation_id

        INNER JOIN customers cu
            ON cu.id = c.customer_id

        LEFT JOIN operation_quotes oq
            ON oq.operation_id = o.id

        LEFT JOIN quotes q
            ON q.id = oq.quote_id
            AND q.quote_kind = 'customer'

        WHERE o.status IN (
            'created',
            'awaiting_payment',
            'proof_received',
            'payment_verification',
            'payment_received',
            'awaiting_payout',
            'payout_sent'
        )

        GROUP BY
            o.id,
            o.status,
            o.created_at,
            cu.first_name,
            cu.last_name

        ORDER BY
            o.created_at ASC,
            o.id ASC

        LIMIT %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (limite,))
            resultados = cursor.fetchall()

    operacoes = []

    for r in resultados:
        brasil_venezuela = bool(r[5])
        venezuela_brasil = bool(r[6])

        if brasil_venezuela and venezuela_brasil:
            direcao = "mista"
        elif brasil_venezuela:
            direcao = "brasil_venezuela"
        elif venezuela_brasil:
            direcao = "venezuela_brasil"
        else:
            direcao = "nao_identificada"

        operacoes.append({
            "id": r[0],
            "status": r[1],
            "created_at": r[2],
            "first_name": r[3],
            "last_name": r[4],
            "direction": direcao
        })

    return operacoes


#============================================================
# RECEBIMENTOS
#============================================================

def criar_recebimento(
    operation_id,
    reference_type=None,
    reference_text=None
):
    """
    Cria um registro de recebimento.

    É utilizado quando chega um comprovante ou uma
    referência textual do cliente.

    O valor e a cotação podem ficar vazios inicialmente,
    pois serão preenchidos por Miguel no painel.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT id, status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[1] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível registrar comprovantes "
                    "em uma operação concluída ou cancelada."
                )

            cursor.execute(
                """
                INSERT INTO payment_records (
                    operation_id,
                    reference_type,
                    reference_text,
                    status
                )
                VALUES (%s, %s, %s, 'reported')
                RETURNING id;
                """,
                (
                    operation_id,
                    reference_type,
                    reference_text
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def registrar_mensagem_como_comprovante(message_id):
    """
    Classifica uma mensagem pendente como comprovante
    e cria seu registro de recebimento.

    As duas operações são realizadas na mesma transação.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT
                    id,
                    operation_id,
                    message_classification,
                    direction,
                    sender_type
                FROM messages
                WHERE id = %s
                FOR UPDATE;
                """,
                (message_id,)
            )

            mensagem = cursor.fetchone()

            if not mensagem:
                raise ValueError("Mensagem não encontrada.")

            (
                mensagem_id,
                operation_id,
                classificacao,
                direction,
                sender_type
            ) = mensagem

            if direction != "incoming" or sender_type != "customer":
                raise ValueError(
                    "A mensagem não foi enviada por um cliente."
                )

            if classificacao != "pending":
                raise ValueError(
                    "A mensagem não está aguardando classificação."
                )

            if not operation_id:
                raise ValueError(
                    "A mensagem não está vinculada a uma operação."
                )

            # Bloqueia a operação para sincronizar a criação
            # do comprovante com uma possível finalização.

            cursor.execute(
                """
                SELECT id, status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[1] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível registrar comprovantes "
                    "em uma operação concluída ou cancelada."
                )

            cursor.execute(
                """
                INSERT INTO payment_records (
                    operation_id,
                    status
                )
                VALUES (%s, 'reported')
                RETURNING id;
                """,
                (operation_id,)
            )

            payment_record_id = cursor.fetchone()[0]

            cursor.execute(
                """
                UPDATE messages
                SET
                    message_classification = 'payment_proof',
                    payment_record_id = %s
                WHERE id = %s;
                """,
                (
                    payment_record_id,
                    mensagem_id
                )
            )

    return payment_record_id


def classificar_mensagem_pendente(message_id, classification):
    """
    Classifica uma mensagem pendente como dados do beneficiário
    ou mensagem comum.

    Comprovantes devem utilizar a função
    registrar_mensagem_como_comprovante().
    """

    classificacoes_validas = (
        "beneficiary_data",
        "conversation"
    )

    if classification not in classificacoes_validas:
        raise ValueError(
            "Classificação administrativa inválida."
        )

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                UPDATE messages
                SET message_classification = %s
                WHERE
                    id = %s
                    AND direction = 'incoming'
                    AND sender_type = 'customer'
                    AND message_classification = 'pending'
                RETURNING id;
                """,
                (
                    classification,
                    message_id
                )
            )

            resultado = cursor.fetchone()

            if not resultado:
                raise ValueError(
                    "Mensagem não encontrada ou não está "
                    "aguardando classificação."
                )

    return resultado[0]


def atualizar_recebimento(
    payment_record_id,
    amount_received,
    currency,
    quote_ids=None,
    calculation_snapshot=None,
    reference_type=None,
    reference_text=None,
    notes=None,
    quote_id=None
):
    """
    Registra os dados analisados por Miguel.

    quote_ids:
        Lista de cotações associadas ao recebimento.

    quote_id:
        Parâmetro antigo, mantido temporariamente
        para compatibilidade com chamadas existentes.

    calculation_snapshot:
        Resultado do cálculo realizado para o recebimento.
    """

    if amount_received is None or amount_received <= 0:
        raise ValueError("O valor recebido deve ser maior que zero.")

    if not currency:
        raise ValueError("A moeda recebida deve ser informada.")

    if not calculation_snapshot:
        raise ValueError("O resultado do cálculo deve ser informado.")

    # Compatibilidade temporária com chamadas antigas.
    if quote_ids is None:
        if quote_id is not None:
            quote_ids = [quote_id]
        else:
            raise ValueError(
                "É necessário informar pelo menos uma cotação."
            )
    elif quote_id is not None:
        raise ValueError(
            "Informe quote_ids ou quote_id, não ambos."
        )

    if isinstance(quote_ids, (int, str)):
        quote_ids = [quote_ids]

    if not isinstance(quote_ids, (list, tuple, set)):
        raise ValueError("A lista de cotações é inválida.")

    cotacoes = list(quote_ids)

    if not cotacoes:
        raise ValueError(
            "É necessário informar pelo menos uma cotação."
        )

    if any(
        isinstance(cotacao_id, bool)
        or not isinstance(cotacao_id, int)
        or cotacao_id <= 0
        for cotacao_id in cotacoes
    ):
        raise ValueError("Um ou mais IDs de cotação são inválidos.")

    # Remove IDs repetidos, preservando a ordem.
    cotacoes = list(dict.fromkeys(cotacoes))

    snapshot_json = converter_jsonb(calculation_snapshot)

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[0] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível alterar recebimentos "
                    "de uma operação concluída ou cancelada."
                )

            cursor.execute(
                """
                SELECT status
                FROM payment_records
                WHERE id = %s
                FOR UPDATE;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            status_atual = recebimento[0]

            if status_atual == "confirmed":
                raise ValueError(
                    "Este recebimento já foi confirmado. "
                    "Não é permitido alterar seus dados."
                )

            # Confere se TODAS as cotações pertencem
            # à mesma operação e são cotações de cliente.
            cursor.execute(
                """
                SELECT oq.quote_id
                FROM operation_quotes oq
                INNER JOIN quotes q
                    ON q.id = oq.quote_id
                WHERE
                    oq.operation_id = %s
                    AND oq.quote_id = ANY(%s)
                    AND q.quote_kind = 'customer';
                """,
                (
                    operation_id,
                    cotacoes
                )
            )

            cotacoes_validas = {
                resultado[0]
                for resultado in cursor.fetchall()
            }

            if cotacoes_validas != set(cotacoes):
                raise ValueError(
                    "Uma ou mais cotações não estão vinculadas "
                    "à operação desse comprovante."
                )

            # Atualiza os dados do recebimento.
            # quote_id permanece temporariamente como referência
            # à primeira cotação, até removermos essa dependência
            # dos demais pontos do sistema.
            cursor.execute(
                """
                UPDATE payment_records
                SET
                    amount_received = %s,
                    currency = %s,
                    quote_id = %s,
                    calculation_snapshot = %s,
                    reference_type = COALESCE(%s, reference_type),
                    reference_text = COALESCE(%s, reference_text),
                    notes = COALESCE(%s, notes),
                    status = 'under_review',
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id;
                """,
                (
                    amount_received,
                    currency,
                    cotacoes[0],
                    snapshot_json,
                    reference_type,
                    reference_text,
                    notes,
                    payment_record_id
                )
            )

            resultado = cursor.fetchone()

            # Substitui os vínculos anteriores pelas cotações selecionadas.
            cursor.execute(
                """
                DELETE FROM payment_record_quotes
                WHERE payment_record_id = %s;
                """,
                (payment_record_id,)
            )

            # Registra novamente todas as cotações selecionadas.
            cursor.executemany(
                """
                INSERT INTO payment_record_quotes (
                    payment_record_id,
                    quote_id
                )
                VALUES (%s, %s);
                """,
                [
                    (payment_record_id, cotacao_id)
                    for cotacao_id in cotacoes
                ]
    )
    return resultado[0]


def vincular_cotacao_recebimento(
    payment_record_id,
    quote_id
):
    """
    Associa uma cotação a um comprovante.

    Permite:
    - Um comprovante associado a várias cotações.
    - Uma cotação associada a vários comprovantes.

    A cotação precisa estar vinculada à mesma operação
    do comprovante.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[0] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível associar cotações "
                    "a uma operação concluída ou cancelada."
                )

            cursor.execute(
                """
                SELECT id
                FROM payment_records
                WHERE id = %s
                FOR UPDATE;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            cursor.execute(
                """
                SELECT oq.quote_id
                FROM operation_quotes oq
                INNER JOIN quotes q
                    ON q.id = oq.quote_id
                WHERE
                    oq.operation_id = %s
                    AND oq.quote_id = %s
                    AND q.quote_kind = 'customer';
                """,
                (
                    operation_id,
                    quote_id
                )
            )

            cotacao = cursor.fetchone()

            if not cotacao:
                raise ValueError(
                    "A cotação não está vinculada "
                    "à operação desse comprovante."
                )

            cursor.execute(
                """
                INSERT INTO payment_record_quotes (
                    payment_record_id,
                    quote_id
                )
                VALUES (%s, %s)
                ON CONFLICT (
                    payment_record_id,
                    quote_id
                )
                DO NOTHING
                RETURNING id;
                """,
                (
                    payment_record_id,
                    quote_id
                )
            )

            resultado = cursor.fetchone()

            if resultado:
                return resultado[0]

            cursor.execute(
                """
                SELECT id
                FROM payment_record_quotes
                WHERE
                    payment_record_id = %s
                    AND quote_id = %s;
                """,
                (
                    payment_record_id,
                    quote_id
                )
            )

            existente = cursor.fetchone()

            return existente[0]


def associar_cotacoes_recebimento(
    payment_record_id,
    quote_ids,
    confirmed_by
):
    """
    Associa uma ou várias cotações de cliente
    a um comprovante.

    Permite:
    - Um comprovante associado a várias cotações.
    - Uma cotação associada a vários comprovantes.
    - Acrescentar associações sem apagar as anteriores.
    - Confirmar automaticamente o comprovante
      na primeira associação.
    """

    if (
        isinstance(payment_record_id, bool)
        or not isinstance(payment_record_id, int)
        or payment_record_id <= 0
    ):
        raise ValueError("ID de recebimento inválido.")

    if (
        isinstance(confirmed_by, bool)
        or not isinstance(confirmed_by, int)
        or confirmed_by <= 0
    ):
        raise ValueError("Administrador inválido.")

    if isinstance(quote_ids, int) and not isinstance(quote_ids, bool):
        quote_ids = [quote_ids]

    if not isinstance(quote_ids, (list, tuple, set)):
        raise ValueError("A lista de cotações é inválida.")

    cotacoes = list(quote_ids)

    if not cotacoes:
        raise ValueError("Informe pelo menos uma cotação.")

    if any(
        isinstance(quote_id, bool)
        or not isinstance(quote_id, int)
        or quote_id <= 0
        for quote_id in cotacoes
    ):
        raise ValueError("Um ou mais IDs de cotação são inválidos.")

    cotacoes = list(dict.fromkeys(cotacoes))

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[0] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível associar cotações "
                    "a uma operação concluída ou cancelada."
                )

            cursor.execute(
                """
                SELECT
                    status,
                    confirmed_by,
                    confirmed_at
                FROM payment_records
                WHERE id = %s
                FOR UPDATE;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            (
                status,
                existing_confirmed_by,
                existing_confirmed_at
            ) = recebimento

            if status not in (
                "reported",
                "under_review",
                "confirmed"
            ):
                raise ValueError(
                    "Este comprovante não está disponível "
                    "para associação."
                )

            cursor.execute(
                """
                SELECT oq.quote_id
                FROM operation_quotes oq
                INNER JOIN quotes q
                    ON q.id = oq.quote_id
                WHERE
                    oq.operation_id = %s
                    AND oq.quote_id = ANY(%s)
                    AND q.quote_kind = 'customer';
                """,
                (
                    operation_id,
                    cotacoes
                )
            )

            cotacoes_validas = {
                resultado[0]
                for resultado in cursor.fetchall()
            }

            if cotacoes_validas != set(cotacoes):
                raise ValueError(
                    "Uma ou mais cotações não pertencem "
                    "à operação desse comprovante "
                    "ou não são cotações de cliente."
                )

            cursor.executemany(
                """
                INSERT INTO payment_record_quotes (
                    payment_record_id,
                    quote_id
                )
                VALUES (%s, %s)
                ON CONFLICT (
                    payment_record_id,
                    quote_id
                )
                DO NOTHING;
                """,
                [
                    (payment_record_id, quote_id)
                    for quote_id in cotacoes
                ]
            )

            if status != "confirmed":

                cursor.execute(
                    """
                    UPDATE payment_records
                    SET
                        status = 'confirmed',
                        confirmed_by = %s,
                        confirmed_at = NOW(),
                        updated_at = NOW()
                    WHERE
                        id = %s
                        AND status IN (
                            'reported',
                            'under_review'
                        );
                    """,
                    (
                        confirmed_by,
                        payment_record_id
                    )
                )

    return {
        "payment_record_id": payment_record_id,
        "quote_ids": cotacoes,
        "status": "confirmed"
    }


def registrar_recotacao_recebimento(
    payment_record_id,
    reference_quote_id,
    input_amount,
    result_data,
    customer_message,
    admin_id
):
    """
    Registra definitivamente um recálculo administrativo.

    Valida o comprovante e a cotação de referência,
    reutiliza o snapshot original das taxas, cria a
    cotação administrativa e a vincula à operação
    e exclusivamente ao comprovante selecionado.

    Toda a operação ocorre em uma única transação.
    """

    if (
        not isinstance(customer_message, str)
        or not customer_message.strip()
    ):
        raise ValueError("Mensagem para o cliente inválida.")

    identificadores = (
        payment_record_id,
        reference_quote_id,
        admin_id
    )

    for identificador in identificadores:
        if (
            isinstance(identificador, bool)
            or not isinstance(identificador, int)
            or identificador <= 0
        ):
            raise ValueError("Identificador inválido.")

    if not isinstance(result_data, dict):
        raise ValueError("Resultado do cálculo inválido.")

    try:
        valor = Decimal(str(input_amount))
    except Exception:
        raise ValueError("Valor informado inválido.")

    if not valor.is_finite() or valor <= 0:
        raise ValueError("O valor deve ser maior que zero.")

    if valor.as_tuple().exponent < -2:
        raise ValueError(
            "O valor deve estar normalizado para duas casas decimais."
        )

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            # 1. Bloqueia o comprovante para impedir
            # confirmações simultâneas ou duplicadas.

            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Comprovante não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT conversation_id, status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            conversation_id = operacao[0]
            operation_status = operacao[1]

            if operation_status in ("completed", "cancelled"):
                raise ValueError(
                    "A operação já foi concluída ou cancelada."
                )

            cursor.execute(
                """
                SELECT
                    status,
                    recalculated_quote_id
                FROM payment_records
                WHERE id = %s
                FOR UPDATE;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Comprovante não encontrado.")

            payment_status = recebimento[0]
            existing_recalculation_id = recebimento[1]

            if payment_status not in (
                "reported",
                "under_review",
                "confirmed"
            ):
                raise ValueError(
                    "O comprovante não está disponível para recálculo."
                )

            if operation_status in (
                "completed",
                "cancelled"
            ):
                raise ValueError(
                    "A operação já foi concluída ou cancelada."
                )

            if existing_recalculation_id is not None:
                raise ValueError(
                    "Este comprovante já possui um recálculo registrado."
                )

            # 2. Confere se a referência é uma cotação
            # original do cliente vinculada à mesma operação.

            cursor.execute(
                """
                SELECT
                    q.calculator_type,
                    q.rate_snapshot

                FROM quotes q

                INNER JOIN operation_quotes oq
                    ON oq.quote_id = q.id

                WHERE
                    q.id = %s
                    AND oq.operation_id = %s
                    AND q.conversation_id = %s
                    AND q.quote_kind = 'customer'

                FOR SHARE OF q;
                """,
                (
                    reference_quote_id,
                    operation_id,
                    conversation_id
                )
            )

            referencia = cursor.fetchone()

            if not referencia:
                raise ValueError(
                    "A cotação de referência não pertence "
                    "à operação deste comprovante."
                )

            calculator_original = referencia[0]
            rate_snapshot = referencia[1]

            # 3. Determina a calculadora administrativa
            # conforme a direção da cotação de referência.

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

            if calculator_original in calculadoras_brasil_venezuela:
                calculator_type = "brasil_venezuela_reais_enviar"
                taxas_necessarias = (
                    "taxa_brl_ves",
                    "taxa_bcv"
                )

            elif calculator_original in calculadoras_venezuela_brasil:
                calculator_type = "venezuela_brasil_bolivares_enviar"
                taxas_necessarias = (
                    "taxa_bcv",
                    "taxa_ves_brl"
                )

            else:
                raise ValueError(
                    "Não foi possível identificar a direção "
                    "da cotação de referência."
                )

            # 4. Valida o snapshot original.
            # Não consulta taxas atuais.

            if not isinstance(rate_snapshot, dict):
                raise ValueError(
                    "A cotação de referência não possui "
                    "um snapshot de taxas válido."
                )

            for nome_taxa in taxas_necessarias:
                try:
                    taxa = Decimal(str(rate_snapshot[nome_taxa]))
                except Exception:
                    raise ValueError(
                        f"A taxa {nome_taxa} não está disponível "
                        "no snapshot da cotação."
                    )

                if not taxa.is_finite() or taxa <= 0:
                    raise ValueError(
                        f"A taxa {nome_taxa} possui valor inválido."
                    )

            # 5. Cria a cotação administrativa usando
            # o snapshot original da referência.

            cursor.execute(
                """
                INSERT INTO quotes (
                    conversation_id,
                    calculator_type,
                    input_amount,
                    result_data,
                    rate_snapshot,
                    quote_kind,
                    reference_quote_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)

                RETURNING id;
                """,
                (
                    conversation_id,
                    calculator_type,
                    valor,
                    converter_jsonb(result_data),
                    converter_jsonb(rate_snapshot),
                    "admin_recalculation",
                    reference_quote_id
                )
            )

            recalculated_quote_id = cursor.fetchone()[0]

            # 6. Vincula o recálculo à operação.
            # O vínculo específico com o comprovante
            # será feito pelo campo recalculated_quote_id.

            cursor.execute(
                """
                INSERT INTO operation_quotes (
                    operation_id,
                    quote_id
                )
                VALUES (%s, %s);
                """,
                (
                    operation_id,
                    recalculated_quote_id
                )
            )

            # 7. Vincula o recálculo ao comprovante
            # e confirma o recebimento na mesma transação.

            cursor.execute(
                """
                UPDATE payment_records
                SET
                    recalculated_quote_id = %s,
                    status = 'confirmed',

                    confirmed_by = CASE
                        WHEN status = 'confirmed'
                        THEN confirmed_by
                        ELSE %s
                    END,

                    confirmed_at = CASE
                        WHEN status = 'confirmed'
                        THEN confirmed_at
                        ELSE NOW()
                    END,

                    updated_at = NOW()

                WHERE
                    id = %s
                    AND recalculated_quote_id IS NULL
                    AND status IN (
                        'reported',
                        'under_review',
                        'confirmed'
                    )

                RETURNING id;
                """,
                (
                    recalculated_quote_id,
                    admin_id,
                    payment_record_id
                )
            )

            resultado = cursor.fetchone()

            if not resultado:
                raise ValueError(
                    "Não foi possível vincular e confirmar "
                    "o comprovante."
                )
                
            # 8. Registra a mensagem para entrega ao cliente
            # na mesma transação do recálculo.

            cursor.execute(
                """
                INSERT INTO admin_recalculation_deliveries (
                    payment_record_id,
                    quote_id,
                    conversation_id,
                    customer_message,
                    status
                )
                VALUES (%s, %s, %s, %s, 'pending');
                """,
                (
                    payment_record_id,
                    recalculated_quote_id,
                    conversation_id,
                    customer_message.strip()
                )
            )
            
    return {
        "quote_id": recalculated_quote_id,
        "payment_record_id": payment_record_id,
        "operation_id": operation_id,
        "conversation_id": conversation_id,
        "reference_quote_id": reference_quote_id,
        "calculator_type": calculator_type,
        "input_amount": valor,
        "result_data": result_data,
        "rate_snapshot": rate_snapshot
    }


def vincular_recotacao_recebimento(
    payment_record_id,
    recalculated_quote_id
):
    """
    Vincula a nova cotação administrativa ao recebimento.

    A nova cotação deve pertencer à mesma conversa
    e ter o tipo admin_recalculation.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            
            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[0] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível alterar recebimentos "
                    "de uma operação concluída ou cancelada."
                )

            cursor.execute(
                """
                SELECT id
                FROM payment_records
                WHERE id = %s
                FOR UPDATE;
                """,
                (payment_record_id,)
            )

            if not cursor.fetchone():
                raise ValueError("Recebimento não encontrado.")
                
            cursor.execute(
                """
                SELECT
                    o.conversation_id
                FROM payment_records p
                INNER JOIN operations o
                    ON o.id = p.operation_id
                WHERE p.id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            conversation_id = recebimento[0]

            cursor.execute(
                """
                SELECT id
                FROM quotes
                WHERE
                    id = %s
                    AND conversation_id = %s
                    AND quote_kind = 'admin_recalculation';
                """,
                (
                    recalculated_quote_id,
                    conversation_id
                )
            )

            if not cursor.fetchone():
                raise ValueError(
                    "A cotação recalculada não pertence "
                    "à conversa ou não é um recálculo administrativo."
                )

            cursor.execute(
                """
                UPDATE payment_records
                SET
                    recalculated_quote_id = %s,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id;
                """,
                (
                    recalculated_quote_id,
                    payment_record_id
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def confirmar_recebimento(
    payment_record_id,
    confirmed_by
):
    """
    Confirma manualmente um recebimento.

    A confirmação exige:
    - Valor recebido.
    - Moeda.
    - Pelo menos uma cotação associada.
    - Resultado do cálculo.
    - Identificação do administrador.
    """

    if not confirmed_by:
        raise ValueError(
            "É necessário identificar o administrador."
        )

    sql = """
        UPDATE payment_records p
        SET
            status = 'confirmed',
            confirmed_by = %s,
            confirmed_at = NOW(),
            updated_at = NOW()

        WHERE
            p.id = %s
            AND p.status <> 'confirmed'
            AND p.amount_received IS NOT NULL
            AND p.currency IS NOT NULL
            AND p.calculation_snapshot IS NOT NULL
            AND EXISTS (
                SELECT 1
                FROM payment_record_quotes prq
                WHERE prq.payment_record_id = p.id
            )

        RETURNING p.id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[0] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível confirmar recebimentos "
                    "de uma operação concluída ou cancelada."
                )

            cursor.execute(
                sql,
                (
                    confirmed_by,
                    payment_record_id
                )
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError(
            "Não foi possível confirmar o recebimento. "
            "Verifique se os dados estão preenchidos "
            "e se existe pelo menos uma cotação associada."
        )

    return resultado[0]


def obter_recebimento(payment_record_id):
    """
    Recupera um recebimento específico,
    incluindo todas as cotações associadas.
    """

    sql = """
        SELECT
            p.id,
            p.operation_id,
            p.quote_id,

            ARRAY(
                SELECT prq.quote_id
                FROM payment_record_quotes prq
                WHERE prq.payment_record_id = p.id
                ORDER BY prq.quote_id
            ) AS quote_ids,

            p.amount_received,
            p.currency,
            p.reference_type,
            p.reference_text,
            p.status,
            p.calculation_snapshot,
            p.recalculated_quote_id,
            p.confirmed_by,
            p.confirmed_at,
            p.notes,
            p.created_at,
            p.updated_at

        FROM payment_records p
        WHERE p.id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (payment_record_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "operation_id": resultado[1],
        "quote_id": resultado[2],
        "quote_ids": resultado[3],
        "amount_received": resultado[4],
        "currency": resultado[5],
        "reference_type": resultado[6],
        "reference_text": resultado[7],
        "status": resultado[8],
        "calculation_snapshot": resultado[9],
        "recalculated_quote_id": resultado[10],
        "confirmed_by": resultado[11],
        "confirmed_at": resultado[12],
        "notes": resultado[13],
        "created_at": resultado[14],
        "updated_at": resultado[15]
    }


def listar_recebimentos_operacao(operation_id):
    """
    Lista todos os recebimentos de uma operação,
    incluindo todas as cotações associadas.
    Permite múltiplos pagamentos parciais.
    """

    sql = """
        SELECT
            p.id,
            p.quote_id,

            ARRAY(
                SELECT prq.quote_id
                FROM payment_record_quotes prq
                WHERE prq.payment_record_id = p.id
                ORDER BY prq.quote_id
            ) AS quote_ids,

            p.amount_received,
            p.currency,
            p.reference_type,
            p.reference_text,
            p.status,
            p.calculation_snapshot,
            p.recalculated_quote_id,
            p.confirmed_by,
            p.confirmed_at,
            p.notes,
            p.created_at

        FROM payment_records p
        WHERE p.operation_id = %s
        ORDER BY p.created_at ASC, p.id ASC;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (operation_id,))
            resultados = cursor.fetchall()

    return [
        {
            "id": r[0],
            "quote_id": r[1],
            "quote_ids": r[2],
            "amount_received": r[3],
            "currency": r[4],
            "reference_type": r[5],
            "reference_text": r[6],
            "status": r[7],
            "calculation_snapshot": r[8],
            "recalculated_quote_id": r[9],
            "confirmed_by": r[10],
            "confirmed_at": r[11],
            "notes": r[12],
            "created_at": r[13]
        }
        for r in resultados
    ]


def calcular_total_cotacoes_recebimento(operation_id):
    """
    Calcula o total consolidado das cotações de cliente
    associadas aos comprovantes de uma operação.

    Regras:
    - Cada cotação é contabilizada somente uma vez.
    - Uma cotação associada a vários comprovantes não duplica o total.
    - Comprovantes rejeitados não entram no cálculo.
    - Calculadoras 1, 2 e 3: soma o campo "reais" (BRL).
    - Calculadoras 4, 5 e 6: soma o campo "bolivares" (VES).

    Não altera nenhum registro do banco.
    """

    if (
        isinstance(operation_id, bool)
        or not isinstance(operation_id, int)
        or operation_id <= 0
    ):
        raise ValueError("ID de operação inválido.")

    campos_calculadoras = {
        "brasil_venezuela_reais_enviar": ("reais", "BRL"),
        "brasil_venezuela_dolares_receber": ("reais", "BRL"),
        "brasil_venezuela_bolivares_receber": ("reais", "BRL"),
        "venezuela_brasil_dolares_converter": ("bolivares", "VES"),
        "venezuela_brasil_bolivares_enviar": ("bolivares", "VES"),
        "venezuela_brasil_reais_receber": ("bolivares", "VES")
    }

    sql = """
        SELECT
            q.id,
            q.calculator_type,
            q.result_data

        FROM payment_records p

        INNER JOIN quotes q
            ON q.id = p.recalculated_quote_id

        WHERE
            p.operation_id = %s
            AND p.status <> 'rejected'
            AND p.recalculated_quote_id IS NOT NULL
            AND q.quote_kind = 'admin_recalculation'

        UNION

        SELECT
            q.id,
            q.calculator_type,
            q.result_data

        FROM payment_records p

        INNER JOIN payment_record_quotes prq
            ON prq.payment_record_id = p.id

        INNER JOIN quotes q
            ON q.id = prq.quote_id

        WHERE
            p.operation_id = %s
            AND p.status <> 'rejected'
            AND p.recalculated_quote_id IS NULL
            AND q.quote_kind = 'customer'

        ORDER BY id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                "SELECT id FROM operations WHERE id = %s;",
                (operation_id,)
            )

            if not cursor.fetchone():
                raise ValueError("Operação não encontrada.")

            cursor.execute(
                sql,
                (
                    operation_id,
                    operation_id
                )
            )
            resultados = cursor.fetchall()

    total = Decimal("0")
    moeda = None
    cotacoes_consideradas = []

    for quote_id, calculator_type, result_data in resultados:

        configuracao = campos_calculadoras.get(calculator_type)

        if not configuracao:
            raise ValueError(
                f"Tipo de calculadora não reconhecido "
                f"na cotação {quote_id}: {calculator_type}"
            )

        campo_valor, moeda_cotacao = configuracao

        if not isinstance(result_data, dict):
            raise ValueError(
                f"Resultado inválido na cotação {quote_id}."
            )

        valor = result_data.get(campo_valor)

        if valor is None:
            raise ValueError(
                f"Campo '{campo_valor}' ausente "
                f"na cotação {quote_id}."
            )

        try:
            valor_decimal = Decimal(str(valor))
        except Exception as erro:
            raise ValueError(
                f"Valor inválido na cotação {quote_id}."
            ) from erro

        if not valor_decimal.is_finite() or valor_decimal <= 0:
            raise ValueError(
                f"Valor inválido na cotação {quote_id}."
            )

        if moeda is None:
            moeda = moeda_cotacao

        elif moeda != moeda_cotacao:
            raise ValueError(
                "A operação contém cotações em moedas "
                "de recebimento diferentes. "
                "O total não pode ser consolidado."
            )

        total += valor_decimal
        cotacoes_consideradas.append(quote_id)

    return {
        "operation_id": operation_id,
        "currency": moeda,
        "total": total,
        "quote_ids": cotacoes_consideradas,
        "quotes_count": len(cotacoes_consideradas)
    }


def registrar_confirmacao_recebimento_operacao(
    operation_id,
    confirmed_by
):
    """
    Registra a confirmação consolidada do recebimento
    de uma operação.

    O total é calculado automaticamente a partir das
    cotações associadas aos comprovantes.

    Não solicita nem recebe valor manual.
    """

    if (
        isinstance(confirmed_by, bool)
        or not isinstance(confirmed_by, int)
        or confirmed_by <= 0
    ):
        raise ValueError(
            "É necessário identificar o administrador."
        )

    calculo = calcular_total_cotacoes_recebimento(
        operation_id
    )
    
    sql_comprovantes_sem_cotacao = """
        SELECT p.id
        FROM payment_records p
        WHERE
            p.operation_id = %s
            AND p.status <> 'rejected'
            AND NOT EXISTS (
                SELECT 1
                FROM payment_record_quotes prq
                WHERE prq.payment_record_id = p.id
            )
        ORDER BY p.id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql_comprovantes_sem_cotacao,
                (operation_id,)
            )
            comprovantes_sem_cotacao = cursor.fetchall()

    if comprovantes_sem_cotacao:
        ids = [
            str(resultado[0])
            for resultado in comprovantes_sem_cotacao
        ]

        raise ValueError(
            "Não é possível concluir a operação. "
            "Existem comprovantes sem cotação associada: "
            + ", ".join(ids)
            + "."
        )
        
    if calculo["total"] <= 0 or not calculo["currency"]:
        raise ValueError(
            "Não existem cotações válidas associadas "
            "aos comprovantes desta operação."
        )

    snapshot = {
        "operation_id": calculo["operation_id"],
        "currency": calculo["currency"],
        "total": str(calculo["total"]),
        "quote_ids": calculo["quote_ids"],
        "quotes_count": calculo["quotes_count"]
    }

    snapshot_json = converter_jsonb(snapshot)

    sql = """
        INSERT INTO operation_payment_confirmations (
            operation_id,
            total_amount,
            currency,
            calculation_snapshot,
            confirmed_by
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (operation_id) DO NOTHING
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                sql,
                (
                    operation_id,
                    calculo["total"],
                    calculo["currency"],
                    snapshot_json,
                    confirmed_by
                )
            )

            resultado = cursor.fetchone()

    if not resultado:

        confirmacao = obter_confirmacao_recebimento_operacao(
            operation_id
        )

        if not confirmacao:
            raise RuntimeError(
                "Não foi possível recuperar a confirmação da operação."
            )

        snapshot_existente = (
            confirmacao.get("calculation_snapshot") or {}
        )

        return {
            "confirmation_id": confirmacao["confirmation_id"],
            "operation_id": confirmacao["operation_id"],
            "total_amount": confirmacao["total_amount"],
            "currency": confirmacao["currency"],
            "quote_ids": snapshot_existente.get("quote_ids", []),
            "quotes_count": snapshot_existente.get("quotes_count", 0)
        }

    return {
        "confirmation_id": resultado[0],
        "operation_id": operation_id,
        "total_amount": calculo["total"],
        "currency": calculo["currency"],
        "quote_ids": calculo["quote_ids"],
        "quotes_count": calculo["quotes_count"]
            }


def obter_confirmacao_recebimento_operacao(operation_id):
    """
    Recupera a confirmação consolidada de uma operação.
    Retorna None quando ainda não existe confirmação.
    """

    if (
        isinstance(operation_id, bool)
        or not isinstance(operation_id, int)
        or operation_id <= 0
    ):
        raise ValueError("ID de operação inválido.")

    sql = """
        SELECT
            id,
            operation_id,
            total_amount,
            currency,
            calculation_snapshot,
            confirmed_by,
            confirmed_at,
            created_at
        FROM operation_payment_confirmations
        WHERE operation_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (operation_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "confirmation_id": resultado[0],
        "operation_id": resultado[1],
        "total_amount": resultado[2],
        "currency": resultado[3],
        "calculation_snapshot": resultado[4],
        "confirmed_by": resultado[5],
        "confirmed_at": resultado[6],
        "created_at": resultado[7]
    }


def listar_recebimentos_pendentes(limite=20):

    """
    Lista comprovantes que aguardam análise administrativa
    ou que estão em análise.
    """

    limite = max(1, min(int(limite), 100))

    sql = """
        SELECT
            p.id,
            p.operation_id,
            p.status,
            p.created_at,

            c.chat_id,

            cu.first_name,
            cu.last_name,
            cu.username,

            m.id AS message_id,
            m.message_type,
            m.file_id,
            m.file_name,
            m.mime_type,
            m.content

        FROM payment_records p

        INNER JOIN operations o
            ON o.id = p.operation_id

        INNER JOIN conversations c
            ON c.id = o.conversation_id

        INNER JOIN customers cu
            ON cu.id = c.customer_id

        LEFT JOIN messages m
            ON m.payment_record_id = p.id

        WHERE
            p.status IN ('reported', 'under_review')
            AND o.status IN (
                'created',
                'awaiting_payment',
                'proof_received',
                'payment_verification',
                'payment_received',
                'awaiting_payout',
                'payout_sent'
            )

        ORDER BY
            p.created_at ASC,
            p.id ASC

        LIMIT %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                sql,
                (limite,)
            )

            resultados = cursor.fetchall()

    return [
        {
            "id": r[0],
            "operation_id": r[1],
            "status": r[2],
            "created_at": r[3],
            "chat_id": r[4],
            "first_name": r[5],
            "last_name": r[6],
            "username": r[7],
            "message_id": r[8],
            "message_type": r[9],
            "file_id": r[10],
            "file_name": r[11],
            "mime_type": r[12],
            "content": r[13]
        }
        for r in resultados
        ]


def iniciar_analise_recebimento(payment_record_id):
    """
    Altera o status de um recebimento de reported
    para under_review.

    Não confirma o pagamento nem altera seus valores.
    """

    if (
        not isinstance(payment_record_id, int)
        or isinstance(payment_record_id, bool)
        or payment_record_id <= 0
    ):
        raise ValueError("ID de recebimento inválido.")

    sql = """
        UPDATE payment_records
        SET
            status = 'under_review',
            updated_at = NOW()
        WHERE
            id = %s
            AND status = 'reported'
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT operation_id
                FROM payment_records
                WHERE id = %s;
                """,
                (payment_record_id,)
            )

            recebimento = cursor.fetchone()

            if not recebimento:
                raise ValueError("Recebimento não encontrado.")

            operation_id = recebimento[0]

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            if operacao[0] in ("completed", "cancelled"):
                raise ValueError(
                    "Não é possível iniciar a análise de "
                    "recebimentos de uma operação concluída "
                    "ou cancelada."
                )

            cursor.execute(
                """
                SELECT id
                FROM payment_records
                WHERE id = %s
                FOR UPDATE;
                """,
                (payment_record_id,)
            )

            if not cursor.fetchone():
                raise ValueError("Recebimento não encontrado.")

            cursor.execute(
                sql,
                (payment_record_id,)
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError(
            "Recebimento não encontrado ou não está "
            "aguardando análise."
        )

    return resultado[0]


# ============================================================
# EVENTOS
# ============================================================

def criar_evento_operacao(
    conversation_id,
    event_type,
    operation_id=None,
    description=None,
    actor_type="system",
    actor_telegram_user_id=None,
    metadata=None
):
    """
    Registra acontecimentos da conversa ou operação.

    Exemplos:
    - operation_created
    - proof_received
    - payment_confirmed
    - operation_cancelled
    - conversation_manual
    - conversation_returned_to_bot
    """

    if actor_type not in (
        "customer",
        "admin",
        "bot",
        "system"
    ):
        raise ValueError("Tipo de responsável pelo evento inválido.")

    metadata_json = converter_jsonb(metadata)

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            if operation_id is not None:

                cursor.execute(
                    """
                    SELECT id
                    FROM operations
                    WHERE
                        id = %s
                        AND conversation_id = %s;
                    """,
                    (
                        operation_id,
                        conversation_id
                    )
                )

                if not cursor.fetchone():
                    raise ValueError(
                        "A operação não pertence à conversa informada."
                    )

            cursor.execute(
                """
                INSERT INTO operation_events (
                    conversation_id,
                    operation_id,
                    event_type,
                    description,
                    actor_type,
                    actor_telegram_user_id,
                    metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    conversation_id,
                    operation_id,
                    event_type,
                    description,
                    actor_type,
                    actor_telegram_user_id,
                    metadata_json
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def listar_eventos_operacao(operation_id):
    """
    Recupera o histórico de eventos de uma operação.
    """

    sql = """
        SELECT
            id,
            conversation_id,
            event_type,
            description,
            actor_type,
            actor_telegram_user_id,
            metadata,
            created_at
        FROM operation_events
        WHERE operation_id = %s
        ORDER BY created_at ASC, id ASC;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (operation_id,))
            resultados = cursor.fetchall()

    return [
        {
            "id": r[0],
            "conversation_id": r[1],
            "event_type": r[2],
            "description": r[3],
            "actor_type": r[4],
            "actor_telegram_user_id": r[5],
            "metadata": r[6],
            "created_at": r[7]
        }
        for r in resultados
    ]


# ============================================================
# HISTÓRICO COMPLETO DE OPERAÇÃO
# ============================================================

def obter_historico_operacao(operation_id):
    """
    Recupera operação, recebimentos, mensagens e eventos.

    Retorna tudo organizado em um único dicionário.
    """

    operacao = obter_operacao(operation_id)

    if not operacao:
        return None

    conversation_id = operacao["conversation_id"]


    sql_mensagens = """
        SELECT
            id,
            telegram_message_id,
            direction,
            message_type,
            content,
            file_id,
            sender_type,
            sender_telegram_user_id,
            file_unique_id,
            file_name,
            mime_type,
            file_size,
            operation_id,
            payment_record_id,
            message_classification,
            created_at
        FROM messages
        WHERE
            conversation_id = %s
            AND operation_id = %s
        ORDER BY created_at ASC, id ASC;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql_mensagens,
                (conversation_id, operation_id)
            )

            resultados_mensagens = cursor.fetchall()

    mensagens_operacao = [
        {
            "id": r[0],
            "telegram_message_id": r[1],
            "direction": r[2],
            "message_type": r[3],
            "content": r[4],
            "file_id": r[5],
            "sender_type": r[6],
            "sender_telegram_user_id": r[7],
            "file_unique_id": r[8],
            "file_name": r[9],
            "mime_type": r[10],
            "file_size": r[11],
            "operation_id": r[12],
            "payment_record_id": r[13],
            "message_classification": r[14],
            "created_at": r[15]
        }
        for r in resultados_mensagens
    ]

    return {
        "operacao": operacao,
        "recebimentos": listar_recebimentos_operacao(
            operation_id
        ),
        "mensagens": mensagens_operacao,
        "eventos": listar_eventos_operacao(
            operation_id
        )
    }
    

def salvar_painel_operacao_admin(
    admin_chat_id,
    operation_id,
    telegram_message_id
):
    """
    Registra a operação atualmente aberta no painel administrativo.
    Mantém somente uma seleção ativa por chat administrativo.
    """

    identificadores = (
        admin_chat_id,
        operation_id,
        telegram_message_id
    )

    for identificador in identificadores:

        if (
            isinstance(identificador, bool)
            or not isinstance(identificador, int)
            or identificador <= 0
        ):
            raise ValueError(
                "Identificador do painel administrativo inválido."
            )

    sql = """
        INSERT INTO admin_operation_panels (
            admin_chat_id,
            operation_id,
            telegram_message_id
        )
        VALUES (%s, %s, %s)

        ON CONFLICT (admin_chat_id)
        DO UPDATE SET
            operation_id = EXCLUDED.operation_id,
            telegram_message_id = EXCLUDED.telegram_message_id,
            updated_at = NOW();
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                identificadores
            )


def obter_painel_operacao_admin(admin_chat_id):
    """
    Recupera a operação e a mensagem atualmente selecionadas.
    """

    sql = """
        SELECT
            admin_chat_id,
            operation_id,
            telegram_message_id
        FROM admin_operation_panels
        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )

            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "admin_chat_id": resultado[0],
        "operation_id": resultado[1],
        "telegram_message_id": resultado[2]
    }


def limpar_painel_operacao_admin(admin_chat_id):
    """
    Remove a seleção ativa do painel administrativo.
    """

    sql = """
        DELETE FROM admin_operation_panels
        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )


def salvar_painel_recebimento_admin(
    admin_chat_id,
    payment_record_id,
    telegram_message_id
):
    """
    Registra o recebimento atualmente aberto
    na tela de associação do painel administrativo.
    """

    identificadores = (
        admin_chat_id,
        payment_record_id,
        telegram_message_id
    )

    for identificador in identificadores:

        if (
            isinstance(identificador, bool)
            or not isinstance(identificador, int)
            or identificador <= 0
        ):
            raise ValueError(
                "Identificador do painel de recebimento inválido."
            )

    sql = """
        INSERT INTO admin_payment_panels (
            admin_chat_id,
            payment_record_id,
            telegram_message_id
        )
        VALUES (%s, %s, %s)

        ON CONFLICT (admin_chat_id)
        DO UPDATE SET
            payment_record_id = EXCLUDED.payment_record_id,
            telegram_message_id = EXCLUDED.telegram_message_id,
            updated_at = NOW();
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                identificadores
            )


def obter_painel_recebimento_admin(admin_chat_id):
    """
    Recupera o recebimento e a mensagem
    atualmente selecionados no painel administrativo.
    """

    sql = """
        SELECT
            admin_chat_id,
            payment_record_id,
            telegram_message_id
        FROM admin_payment_panels
        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )

            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "admin_chat_id": resultado[0],
        "payment_record_id": resultado[1],
        "telegram_message_id": resultado[2]
    }


def limpar_painel_recebimento_admin(admin_chat_id):
    """
    Remove a seleção ativa da tela de associação.
    """

    sql = """
        DELETE FROM admin_payment_panels
        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )


def salvar_sessao_recotacao_admin(
    admin_chat_id,
    payment_record_id,
    telegram_message_id,
    stage,
    reference_quote_id=None,
    input_raw=None,
    normalized_input=None
):
    """
    Cria ou atualiza a sessão de recálculo administrativo.

    Mantém somente uma sessão ativa por chat administrativo.
    """

    identificadores = (
        admin_chat_id,
        payment_record_id,
        telegram_message_id
    )

    for identificador in identificadores:
        if (
            isinstance(identificador, bool)
            or not isinstance(identificador, int)
            or identificador <= 0
        ):
            raise ValueError(
                "Identificador da sessão inválido."
            )

    etapas_validas = (
        "selecting_reference",
        "awaiting_value",
        "confirming"
    )

    if stage not in etapas_validas:
        raise ValueError("Etapa da sessão inválida.")

    if reference_quote_id is not None:
        if (
            isinstance(reference_quote_id, bool)
            or not isinstance(reference_quote_id, int)
            or reference_quote_id <= 0
        ):
            raise ValueError("Cotação de referência inválida.")

    if stage in ("awaiting_value", "confirming"):
        if reference_quote_id is None:
            raise ValueError(
                "É necessário selecionar uma cotação de referência."
            )

    if stage == "confirming":
        if normalized_input is None:
            raise ValueError(
                "É necessário informar o valor normalizado."
            )

    if normalized_input is not None:
        try:
            normalized_input = Decimal(str(normalized_input))
        except Exception:
            raise ValueError("Valor normalizado inválido.")

        if (
            not normalized_input.is_finite()
            or normalized_input <= 0
            or normalized_input.as_tuple().exponent < -2
        ):
            raise ValueError(
                "O valor normalizado deve ser positivo "
                "e possuir no máximo duas casas decimais."
            )

    sql = """
        INSERT INTO admin_recalculation_sessions (
            admin_chat_id,
            payment_record_id,
            telegram_message_id,
            stage,
            reference_quote_id,
            input_raw,
            normalized_input
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)

        ON CONFLICT (admin_chat_id)
        DO UPDATE SET
            payment_record_id = EXCLUDED.payment_record_id,
            telegram_message_id = EXCLUDED.telegram_message_id,
            stage = EXCLUDED.stage,
            reference_quote_id = EXCLUDED.reference_quote_id,
            input_raw = EXCLUDED.input_raw,
            normalized_input = EXCLUDED.normalized_input,
            updated_at = NOW()

        RETURNING admin_chat_id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    admin_chat_id,
                    payment_record_id,
                    telegram_message_id,
                    stage,
                    reference_quote_id,
                    input_raw,
                    normalized_input
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def obter_sessao_recotacao_admin(admin_chat_id):
    """
    Recupera a sessão de recálculo administrativo.
    Retorna None se não existir.
    """

    sql = """
        SELECT
            admin_chat_id,
            payment_record_id,
            telegram_message_id,
            stage,
            reference_quote_id,
            input_raw,
            normalized_input,
            created_at,
            updated_at

        FROM admin_recalculation_sessions

        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )

            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "admin_chat_id": resultado[0],
        "payment_record_id": resultado[1],
        "telegram_message_id": resultado[2],
        "stage": resultado[3],
        "reference_quote_id": resultado[4],
        "input_raw": resultado[5],
        "normalized_input": resultado[6],
        "created_at": resultado[7],
        "updated_at": resultado[8]
    }


def limpar_sessao_recotacao_admin(admin_chat_id):
    """
    Encerra a sessão de recálculo administrativo.
    Não apaga cotações nem comprovantes.
    """

    if (
        isinstance(admin_chat_id, bool)
        or not isinstance(admin_chat_id, int)
        or admin_chat_id <= 0
    ):
        raise ValueError(
            "Identificador do administrador inválido."
        )

    sql = """
        DELETE FROM admin_recalculation_sessions
        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )


def salvar_sessao_cancelamento_operacao(
    admin_chat_id,
    operation_id,
    requested_by,
    stage,
    telegram_message_id=None,
    cancel_reason=None
):
    """
    Cria ou atualiza uma sessão de cancelamento.

    Mantém somente uma sessão ativa por chat administrativo.
    """

    identificadores = (
        admin_chat_id,
        operation_id,
        requested_by
    )

    for identificador in identificadores:
        if (
            isinstance(identificador, bool)
            or not isinstance(identificador, int)
            or identificador <= 0
        ):
            raise ValueError(
                "Identificador da sessão inválido."
            )

    if telegram_message_id is not None:
        if (
            isinstance(telegram_message_id, bool)
            or not isinstance(telegram_message_id, int)
            or telegram_message_id <= 0
        ):
            raise ValueError(
                "Identificador da mensagem inválido."
            )

    if stage not in ("awaiting_reason", "confirming"):
        raise ValueError("Etapa da sessão inválida.")

    if stage == "awaiting_reason":
        if cancel_reason is not None:
            raise ValueError(
                "A sessão ainda não deve possuir motivo."
            )

    if stage == "confirming":
        if (
            not isinstance(cancel_reason, str)
            or not cancel_reason.strip()
        ):
            raise ValueError(
                "Informe o motivo do cancelamento."
            )

        cancel_reason = cancel_reason.strip()

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                SELECT status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            status = operacao[0]

            if status in ("completed", "cancelled"):
                raise ValueError(
                    "Esta operação já está encerrada."
                )

            cursor.execute(
                """
                INSERT INTO admin_operation_cancellation_sessions (
                    admin_chat_id,
                    operation_id,
                    requested_by,
                    stage,
                    cancel_reason,
                    telegram_message_id
                )
                VALUES (%s, %s, %s, %s, %s, %s)

                ON CONFLICT (admin_chat_id)
                DO UPDATE SET
                    operation_id = EXCLUDED.operation_id,
                    requested_by = EXCLUDED.requested_by,
                    stage = EXCLUDED.stage,
                    cancel_reason = EXCLUDED.cancel_reason,
                    telegram_message_id = EXCLUDED.telegram_message_id,
                    updated_at = NOW()

                RETURNING admin_chat_id;
                """,
                (
                    admin_chat_id,
                    operation_id,
                    requested_by,
                    stage,
                    cancel_reason,
                    telegram_message_id
                )
            )

            resultado = cursor.fetchone()

    return resultado[0]


def obter_sessao_cancelamento_operacao(admin_chat_id):
    """
    Recupera a sessão de cancelamento do administrador.
    Retorna None se não existir.
    """

    if (
        isinstance(admin_chat_id, bool)
        or not isinstance(admin_chat_id, int)
        or admin_chat_id <= 0
    ):
        raise ValueError(
            "Identificador do administrador inválido."
        )

    sql = """
        SELECT
            admin_chat_id,
            operation_id,
            requested_by,
            stage,
            cancel_reason,
            telegram_message_id,
            created_at,
            updated_at

        FROM admin_operation_cancellation_sessions

        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )

            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "admin_chat_id": resultado[0],
        "operation_id": resultado[1],
        "requested_by": resultado[2],
        "stage": resultado[3],
        "cancel_reason": resultado[4],
        "telegram_message_id": resultado[5],
        "created_at": resultado[6],
        "updated_at": resultado[7]
    }


def limpar_sessao_cancelamento_operacao(admin_chat_id):
    """
    Encerra a sessão de cancelamento.
    Não altera a operação nem seu histórico.
    """

    if (
        isinstance(admin_chat_id, bool)
        or not isinstance(admin_chat_id, int)
        or admin_chat_id <= 0
    ):
        raise ValueError(
            "Identificador do administrador inválido."
        )

    sql = """
        DELETE FROM admin_operation_cancellation_sessions
        WHERE admin_chat_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (admin_chat_id,)
            )


def obter_entrega_recotacao_admin(payment_record_id):
    """
    Recupera os dados da entrega de um recálculo.
    """

    sql = """
        SELECT
            id,
            payment_record_id,
            quote_id,
            conversation_id,
            customer_message,
            status,
            attempts,
            telegram_message_id,
            last_error
        FROM admin_recalculation_deliveries
        WHERE payment_record_id = %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (payment_record_id,))
            resultado = cursor.fetchone()

    if not resultado:
        return None

    return {
        "id": resultado[0],
        "payment_record_id": resultado[1],
        "quote_id": resultado[2],
        "conversation_id": resultado[3],
        "customer_message": resultado[4],
        "status": resultado[5],
        "attempts": resultado[6],
        "telegram_message_id": resultado[7],
        "last_error": resultado[8]
    }


def marcar_entrega_recotacao_enviando(delivery_id):
    """
    Reserva uma entrega pendente para tentativa de envio.
    Não permite iniciar duas tentativas simultâneas.
    """

    sql = """
        UPDATE admin_recalculation_deliveries
        SET
            status = 'sending',
            attempts = attempts + 1,
            last_error = NULL,
            updated_at = NOW()
        WHERE
            id = %s
            AND status = 'pending'
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(sql, (delivery_id,))
            resultado = cursor.fetchone()

    return resultado is not None


def marcar_entrega_recotacao_enviada(
    delivery_id,
    telegram_message_id
):
    """
    Registra a confirmação de envio pelo Telegram.
    """

    sql = """
        UPDATE admin_recalculation_deliveries
        SET
            status = 'sent',
            telegram_message_id = %s,
            sent_at = NOW(),
            updated_at = NOW(),
            last_error = NULL
        WHERE
            id = %s
            AND status = 'sending'
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (telegram_message_id, delivery_id)
            )
            resultado = cursor.fetchone()

    return resultado is not None


def marcar_entrega_recotacao_falha(
    delivery_id,
    erro
):
    """
    Registra uma falha na tentativa de entrega.
    Não inicia uma nova tentativa automaticamente.
    """

    sql = """
        UPDATE admin_recalculation_deliveries
        SET
            status = 'failed',
            last_error = %s,
            updated_at = NOW()
        WHERE
            id = %s
            AND status = 'sending'
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (str(erro)[:4000], delivery_id)
            )
            resultado = cursor.fetchone()

    return resultado is not None


def reativar_entrega_recotacao_admin(delivery_id):
    """
    Reativa somente entregas cuja falha foi confirmada.
    Nunca reativa entregas com resultado de envio incerto.
    """

    sql = """
        UPDATE admin_recalculation_deliveries
        SET
            status = 'pending',
            last_error = NULL,
            updated_at = NOW()
        WHERE
            id = %s
            AND status = 'failed'
        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (delivery_id,)
            )
            resultado = cursor.fetchone()

    return resultado is not None


def listar_entregas_recotacao_pendentes(limite=20):
    """
    Lista entregas de recálculo ainda não iniciadas.

    Somente registros com status pending são retornados.
    Entregas sending nunca devem ser reenviadas automaticamente.
    """

    if (
        isinstance(limite, bool)
        or not isinstance(limite, int)
        or limite <= 0
    ):
        raise ValueError("Limite inválido.")

    sql = """
        SELECT
            id,
            payment_record_id,
            quote_id,
            conversation_id,
            created_at
        FROM admin_recalculation_deliveries
        WHERE status = 'pending'
        ORDER BY created_at ASC
        LIMIT %s;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (limite,)
            )

            resultados = cursor.fetchall()

    return [
        {
            "id": item[0],
            "payment_record_id": item[1],
            "quote_id": item[2],
            "conversation_id": item[3],
            "created_at": item[4]
        }
        for item in resultados
    ]


def finalizar_operacao_com_historico_financeiro(
    operation_id,
    completed_by
):
    """
    Finaliza uma operação e registra seu resultado financeiro.

    Cada direção é consolidada separadamente.
    Operações mistas geram dois lançamentos financeiros.

    A conclusão, os lançamentos financeiros e o evento
    são gravados na mesma transação.

    Operações sem cotações válidas podem ser concluídas
    sem gerar lançamento financeiro.
    """

    identificadores = (
        operation_id,
        completed_by
    )

    for identificador in identificadores:
        if (
            isinstance(identificador, bool)
            or not isinstance(identificador, int)
            or identificador <= 0
        ):
            raise ValueError("Identificador inválido.")

    calculadoras_brasil_venezuela = {
        "brasil_venezuela_reais_enviar",
        "brasil_venezuela_dolares_receber",
        "brasil_venezuela_bolivares_receber"
    }

    calculadoras_venezuela_brasil = {
        "venezuela_brasil_dolares_converter",
        "venezuela_brasil_bolivares_enviar",
        "venezuela_brasil_reais_receber"
    }

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            # 1. Bloqueia a operação.

            cursor.execute(
                """
                SELECT
                    id,
                    conversation_id,
                    status
                FROM operations
                WHERE id = %s
                FOR UPDATE;
                """,
                (operation_id,)
            )

            operacao = cursor.fetchone()

            if not operacao:
                raise ValueError("Operação não encontrada.")

            (
                operation_id,
                conversation_id,
                status_atual
            ) = operacao

            if status_atual in ("completed", "cancelled"):
                raise ValueError(
                    "Esta operação já foi concluída ou cancelada."
                )

            # 2. Bloqueia os recebimentos da operação.

            cursor.execute(
                """
                SELECT id
                FROM payment_records
                WHERE operation_id = %s
                ORDER BY id
                FOR UPDATE;
                """,
                (operation_id,)
            )

            cursor.fetchall()

            # 3. Busca as cotações válidas.
            # Recotações substituem as cotações originais
            # de seus respectivos comprovantes.

            cursor.execute(
                """
                SELECT
                    q.id,
                    q.calculator_type,
                    q.result_data,
                    p.id AS payment_record_id

                FROM payment_records p

                INNER JOIN quotes q
                    ON q.id = p.recalculated_quote_id

                INNER JOIN operation_quotes oq
                    ON oq.operation_id = p.operation_id
                    AND oq.quote_id = q.id

                WHERE
                    p.operation_id = %s
                    AND p.status = 'confirmed'
                    AND p.recalculated_quote_id IS NOT NULL
                    AND q.quote_kind = 'admin_recalculation'

                UNION

                SELECT
                    q.id,
                    q.calculator_type,
                    q.result_data,
                    p.id AS payment_record_id

                FROM payment_records p

                INNER JOIN payment_record_quotes prq
                    ON prq.payment_record_id = p.id

                INNER JOIN quotes q
                    ON q.id = prq.quote_id

                INNER JOIN operation_quotes oq
                    ON oq.operation_id = p.operation_id
                    AND oq.quote_id = q.id

                WHERE
                    p.operation_id = %s
                    AND p.status = 'confirmed'
                    AND p.recalculated_quote_id IS NULL
                    AND q.quote_kind = 'customer'

                ORDER BY id;
                """,
                (
                    operation_id,
                    operation_id
                )
            )

            resultados = cursor.fetchall()

            # 4. Elimina duplicações de cotação.

            cotacoes_unicas = {}

            for resultado in resultados:

                quote_id = resultado[0]
                calculator_type = resultado[1]
                result_data = resultado[2]
                payment_record_id = resultado[3]

                if not isinstance(result_data, dict):
                    raise ValueError(
                        f"Resultado inválido na cotação #{quote_id}."
                    )

                if quote_id not in cotacoes_unicas:
                    cotacoes_unicas[quote_id] = {
                        "calculator_type": calculator_type,
                        "result_data": result_data,
                        "payment_record_ids": []
                    }

                elif (
                    cotacoes_unicas[quote_id]["calculator_type"]
                    != calculator_type
                    or cotacoes_unicas[quote_id]["result_data"]
                    != result_data
                ):
                    raise ValueError(
                        f"Dados inconsistentes na cotação #{quote_id}."
                    )

                if payment_record_id not in (
                    cotacoes_unicas[quote_id]["payment_record_ids"]
                ):
                    cotacoes_unicas[quote_id][
                        "payment_record_ids"
                    ].append(payment_record_id)

            # 5. Separa os valores por direção.

            consolidados = {
                "brasil_venezuela": {
                    "received_total": Decimal("0"),
                    "base_amount_brl": Decimal("0"),
                    "received_currency": "BRL",
                    "profit_percentage": Decimal("0.05"),
                    "quote_ids": []
                },
                "venezuela_brasil": {
                    "received_total": Decimal("0"),
                    "base_amount_brl": Decimal("0"),
                    "received_currency": "VES",
                    "profit_percentage": Decimal("0.06"),
                    "quote_ids": []
                }
            }

            for quote_id, dados in cotacoes_unicas.items():

                calculator_type = dados["calculator_type"]
                result_data = dados["result_data"]

                if calculator_type in calculadoras_brasil_venezuela:

                    direction = "brasil_venezuela"
                    campo_recebido = "reais"

                elif calculator_type in calculadoras_venezuela_brasil:

                    direction = "venezuela_brasil"
                    campo_recebido = "bolivares"

                else:
                    raise ValueError(
                        f"Calculadora desconhecida na "
                        f"cotação #{quote_id}: {calculator_type}."
                    )

                try:
                    valor_recebido = Decimal(
                        str(result_data[campo_recebido])
                    )

                    valor_base_brl = Decimal(
                        str(result_data["reais"])
                    )

                except Exception:
                    raise ValueError(
                        f"Valores inválidos na cotação #{quote_id}."
                    )

                if (
                    not valor_recebido.is_finite()
                    or not valor_base_brl.is_finite()
                    or valor_recebido <= 0
                    or valor_base_brl <= 0
                ):
                    raise ValueError(
                        f"Valores inválidos na cotação #{quote_id}."
                    )

                consolidados[direction]["received_total"] += (
                    valor_recebido
                )

                consolidados[direction]["base_amount_brl"] += (
                    valor_base_brl
                )

                consolidados[direction]["quote_ids"].append(
                    quote_id
                )

            # 6. Registra um lançamento por direção existente.

            lancamentos = []

            for direction, dados in consolidados.items():

                quote_ids = sorted(dados["quote_ids"])

                if not quote_ids:
                    continue

                received_total = dados["received_total"]
                base_amount_brl = dados["base_amount_brl"]
                profit_percentage = dados["profit_percentage"]

                financial_result_brl = (
                    base_amount_brl * profit_percentage
                ).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP
                )

                snapshot = {
                    "operation_id": operation_id,
                    "direction": direction,
                    "received_total": str(received_total),
                    "received_currency": dados["received_currency"],
                    "base_amount_brl": str(base_amount_brl),
                    "profit_percentage": str(profit_percentage),
                    "financial_result_brl": str(
                        financial_result_brl
                    ),
                    "quote_ids": quote_ids,
                    "quotes_count": len(quote_ids),
                    "quotes": [
                        {
                            "quote_id": quote_id,
                            "calculator_type": (
                                cotacoes_unicas[quote_id][
                                    "calculator_type"
                                ]
                            ),
                            "payment_record_ids": sorted(
                                cotacoes_unicas[quote_id][
                                    "payment_record_ids"
                                ]
                            )
                        }
                        for quote_id in quote_ids
                    ]
                }

                cursor.execute(
                    """
                    INSERT INTO operation_financial_ledger (
                        operation_id,
                        direction,
                        received_total,
                        received_currency,
                        base_amount_brl,
                        profit_percentage,
                        financial_result_brl,
                        calculation_snapshot
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id;
                    """,
                    (
                        operation_id,
                        direction,
                        received_total,
                        dados["received_currency"],
                        base_amount_brl,
                        profit_percentage,
                        financial_result_brl,
                        converter_jsonb(snapshot)
                    )
                )

                ledger_id = cursor.fetchone()[0]

                lancamentos.append({
                    "ledger_id": ledger_id,
                    "direction": direction,
                    "received_total": received_total,
                    "received_currency": dados["received_currency"],
                    "base_amount_brl": base_amount_brl,
                    "profit_percentage": profit_percentage,
                    "financial_result_brl": financial_result_brl,
                    "quote_ids": quote_ids,
                    "quotes_count": len(quote_ids)
                })

            # 7. Conclui a operação.

            cursor.execute(
                """
                UPDATE operations
                SET
                    status = 'completed',
                    completed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                RETURNING id;
                """,
                (operation_id,)
            )

            if not cursor.fetchone():
                raise ValueError(
                    "Não foi possível concluir a operação."
                )

            # 8. Registra o evento na mesma transação.

            total_base_brl = sum(
                (
                    item["base_amount_brl"]
                    for item in lancamentos
                ),
                Decimal("0")
            )

            total_resultado_brl = sum(
                (
                    item["financial_result_brl"]
                    for item in lancamentos
                ),
                Decimal("0")
            )

            metadata = {
                "operation_id": operation_id,
                "financial_entries": lancamentos,
                "financial_entries_count": len(lancamentos),
                "base_amount_brl_total": str(total_base_brl),
                "financial_result_brl_total": str(
                    total_resultado_brl
                ),
                "quote_ids": sorted(cotacoes_unicas.keys()),
                "quotes_count": len(cotacoes_unicas)
            }

            if lancamentos:
                descricao = (
                    "Operação concluída com histórico financeiro."
                )
            else:
                descricao = (
                    "Operação concluída sem lançamento financeiro, "
                    "pois não havia cotações associadas válidas."
                )

            cursor.execute(
                """
                INSERT INTO operation_events (
                    conversation_id,
                    operation_id,
                    event_type,
                    description,
                    actor_type,
                    actor_telegram_user_id,
                    metadata
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
                """,
                (
                    conversation_id,
                    operation_id,
                    "operation_completed",
                    descricao,
                    "admin",
                    completed_by,
                    converter_jsonb(metadata)
                )
            )

            event_id = cursor.fetchone()[0]

    return {
        "operation_id": operation_id,
        "status": "completed",
        "event_id": event_id,
        "financial_entries": lancamentos,
        "financial_entries_count": len(lancamentos),
        "base_amount_brl_total": total_base_brl,
        "financial_result_brl_total": total_resultado_brl,
        "quote_ids": sorted(cotacoes_unicas.keys()),
        "quotes_count": len(cotacoes_unicas)
    }


def obter_estatisticas_financeiras():
    """
    Retorna estatísticas financeiras consolidadas
    nos períodos definidos, usando o histórico de
    operações concluídas.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

            cursor.execute(
                """
                WITH periodos AS (

                    SELECT
                        'hoje' AS periodo,
                        'Hoje' AS descricao,
                        (
                            date_trunc(
                                'day',
                                NOW() AT TIME ZONE 'America/Sao_Paulo'
                            ) AT TIME ZONE 'America/Sao_Paulo'
                        ) AS inicio,
                        NOW() AS fim

                    UNION ALL

                    SELECT
                        'ultimos_7_dias',
                        'Últimos 7 dias',
                        NOW() - INTERVAL '7 days',
                        NOW()

                    UNION ALL

                    SELECT
                        'ultimos_30_dias',
                        'Últimos 30 dias',
                        NOW() - INTERVAL '30 days',
                        NOW()

                    UNION ALL

                    SELECT
                        'mes_atual',
                        'Mês atual',
                        (
                            date_trunc(
                                'month',
                                NOW() AT TIME ZONE 'America/Sao_Paulo'
                            ) AT TIME ZONE 'America/Sao_Paulo'
                        ),
                        NOW()

                    UNION ALL

                    SELECT
                        'mes_anterior',
                        'Mês anterior',
                        (
                            date_trunc(
                                'month',
                                NOW() AT TIME ZONE 'America/Sao_Paulo'
                            ) - INTERVAL '1 month'
                        ) AT TIME ZONE 'America/Sao_Paulo',
                        (
                            date_trunc(
                                'month',
                                NOW() AT TIME ZONE 'America/Sao_Paulo'
                            ) AT TIME ZONE 'America/Sao_Paulo'
                        )
                )

                SELECT
                    p.periodo,
                    p.descricao,

                    COUNT(DISTINCT l.operation_id),

                    COUNT(DISTINCT l.operation_id)
                        FILTER (
                            WHERE l.direction = 'brasil_venezuela'
                        ),

                    COUNT(DISTINCT l.operation_id)
                        FILTER (
                            WHERE l.direction = 'venezuela_brasil'
                        ),

                    COALESCE(
                        SUM(l.base_amount_brl),
                        0
                    ),

                    COALESCE(
                        SUM(l.base_amount_brl)
                            FILTER (
                                WHERE l.direction = 'brasil_venezuela'
                            ),
                        0
                    ),

                    COALESCE(
                        SUM(l.base_amount_brl)
                            FILTER (
                                WHERE l.direction = 'venezuela_brasil'
                            ),
                        0
                    ),

                    COALESCE(
                        SUM(l.financial_result_brl),
                        0
                    ),

                    COALESCE(
                        SUM(l.financial_result_brl)
                            FILTER (
                                WHERE l.direction = 'brasil_venezuela'
                            ),
                        0
                    ),

                    COALESCE(
                        SUM(l.financial_result_brl)
                            FILTER (
                                WHERE l.direction = 'venezuela_brasil'
                            ),
                        0
                    )

                FROM periodos p

                LEFT JOIN operation_financial_ledger l
                    ON l.created_at >= p.inicio
                    AND l.created_at < p.fim

                GROUP BY
                    p.periodo,
                    p.descricao,
                    p.inicio

                ORDER BY
                    CASE p.periodo
                        WHEN 'hoje' THEN 1
                        WHEN 'ultimos_7_dias' THEN 2
                        WHEN 'ultimos_30_dias' THEN 3
                        WHEN 'mes_atual' THEN 4
                        WHEN 'mes_anterior' THEN 5
                    END;
                """
            )

            resultados = cursor.fetchall()

    estatisticas = []

    for linha in resultados:

        estatisticas.append({
            "periodo": linha[0],
            "descricao": linha[1],

            "operacoes": linha[2],
            "operacoes_brasil_venezuela": linha[3],
            "operacoes_venezuela_brasil": linha[4],

            "volume_brl": linha[5],
            "volume_brasil_venezuela": linha[6],
            "volume_venezuela_brasil": linha[7],

            "lucro_brl": linha[8],
            "lucro_brasil_venezuela": linha[9],
            "lucro_venezuela_brasil": linha[10]
        })

    return estatisticas
    
