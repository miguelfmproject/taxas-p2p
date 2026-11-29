
import os
import json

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
        "telegram_user_id": resultado[5],
        "username": resultado[6],
        "first_name": resultado[7],
        "last_name": resultado[8],
        "phone": resultado[9]
    }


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
                WHEN %s = 'manual' THEN COALESCE(
                    manual_started_at,
                    NOW()
                )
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
    payment_record_id=None
):
    """
    Registra uma mensagem no histórico.

    sender_type:
        customer
        admin
        bot

    Permite associar mensagens a operações
    e recebimentos específicos.
    """

    if direction not in ("incoming", "outgoing"):
        raise ValueError("Direção da mensagem inválida.")

    if sender_type is None:
        sender_type = (
            "customer" if direction == "incoming" else "bot"
        )

    if sender_type not in ("customer", "admin", "bot"):
        raise ValueError("Tipo de remetente inválido.")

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
                    payment_record_id
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s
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
                    payment_record_id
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

    Verifica se ambas pertencem à mesma conversa.
    Impede duplicidade.
    """

    sql = """
        INSERT INTO operation_quotes (
            operation_id,
            quote_id
        )
        SELECT
            o.id,
            q.id
        FROM operations o
        INNER JOIN quotes q
            ON q.conversation_id = o.conversation_id
        WHERE
            o.id = %s
            AND q.id = %s

        ON CONFLICT (operation_id, quote_id)
        DO UPDATE SET
            operation_id = EXCLUDED.operation_id

        RETURNING id;
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(
                sql,
                (
                    operation_id,
                    quote_id
                )
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError(
            "Operação ou cotação inexistente, "
            "ou pertencente a conversas diferentes."
        )

    return resultado[0]


def criar_operacao_com_cotacao(
    conversation_id,
    quote_id
):
    """
    Cria uma operação e vincula a cotação.

    Se já existir uma operação criada para essa cotação,
    reutiliza a operação existente.
    """

    with obter_conexao() as conexao:
        with conexao.cursor() as cursor:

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

            cursor.execute(
                """
                SELECT id
                FROM quotes
                WHERE
                    id = %s
                    AND conversation_id = %s
                    AND quote_kind = 'customer';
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

            cursor.execute(
                """
                SELECT
                    o.id,
                    oq.id
                FROM operations o
                INNER JOIN operation_quotes oq
                    ON oq.operation_id = o.id
                WHERE
                    o.conversation_id = %s
                    AND oq.quote_id = %s
                    AND o.status = 'created'
                ORDER BY o.id DESC
                LIMIT 1;
                """,
                (
                    conversation_id,
                    quote_id
                )
            )

            existente = cursor.fetchone()

            if existente:
                return existente[0], existente[1]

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
                RETURNING id;
                """,
                (
                    operation_id,
                    quote_id
                )
            )

            vinculo_id = cursor.fetchone()[0]

    return operation_id, vinculo_id


def atualizar_status_operacao(
    operation_id,
    status,
    cancel_reason=None
):
    """
    Atualiza o status de uma operação.

    Para cancelamento, exige justificativa.
    """

    status_validos = (
        "created",
        "awaiting_payment",
        "proof_received",
        "payment_verification",
        "payment_received",
        "awaiting_payout",
        "payout_sent",
        "completed",
        "cancelled"
    )

    if status not in status_validos:
        raise ValueError("Status de operação inválido.")

    if status == "cancelled":
        if not cancel_reason or not cancel_reason.strip():
            raise ValueError(
                "É obrigatório informar o motivo do cancelamento."
            )

    sql = """
        UPDATE operations
        SET
            status = %s,

            cancel_reason = CASE
                WHEN %s = 'cancelled' THEN %s
                ELSE cancel_reason
            END,

            cancelled_at = CASE
                WHEN %s = 'cancelled' THEN NOW()
                ELSE cancelled_at
            END,

            completed_at = CASE
                WHEN %s = 'completed' THEN NOW()
                ELSE completed_at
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
                    cancel_reason,
                    status,
                    status,
                    operation_id
                )
            )

            resultado = cursor.fetchone()

    if not resultado:
        raise ValueError("Operação não encontrada.")

    return resultado[0]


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
    
