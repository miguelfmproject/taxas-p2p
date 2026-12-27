-- ============================================================
-- REMITFLOW
-- Estrutura inicial do banco de dados
--
-- Seguro para execução repetida:
-- - Não apaga tabelas.
-- - Não apaga registros.
-- - Atualiza a estrutura existente com novas colunas.
-- ============================================================


-- ============================================================
-- 1. CLIENTES
-- ============================================================

CREATE TABLE IF NOT EXISTS customers (
    id BIGSERIAL PRIMARY KEY,
    telegram_user_id BIGINT NOT NULL UNIQUE,
    username VARCHAR(255),
    first_name VARCHAR(255),
    last_name VARCHAR(255),
    phone VARCHAR(50),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- 2. CONVERSAS
-- ============================================================

CREATE TABLE IF NOT EXISTS conversations (
    id BIGSERIAL PRIMARY KEY,
    customer_id BIGINT NOT NULL REFERENCES customers(id),
    chat_id BIGINT NOT NULL UNIQUE,
    status VARCHAR(30) NOT NULL DEFAULT 'bot',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT conversations_status_check
        CHECK (status IN ('bot', 'manual', 'closed'))
);

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS manual_started_at TIMESTAMPTZ;

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS manual_ended_at TIMESTAMPTZ;

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS quote_flow_active BOOLEAN
    NOT NULL DEFAULT FALSE;

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS quote_flow_stage VARCHAR(40);

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS quote_flow_direction VARCHAR(30);

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS quote_flow_calculator INTEGER;


-- ============================================================
-- 3. OPERAÇÕES
-- ============================================================

CREATE TABLE IF NOT EXISTS operations (
    id BIGSERIAL PRIMARY KEY,
    conversation_id BIGINT NOT NULL REFERENCES conversations(id),
    status VARCHAR(30) NOT NULL DEFAULT 'created',
    cancel_reason TEXT,
    completed_at TIMESTAMPTZ,
    cancelled_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT operations_status_check
        CHECK (
            status IN (
                'created',
                'awaiting_payment',
                'proof_received',
                'payment_verification',
                'payment_received',
                'awaiting_payout',
                'payout_sent',
                'completed',
                'cancelled'
            )
        ),

    CONSTRAINT operations_cancel_check
        CHECK (
            status <> 'cancelled'
            OR (
                cancel_reason IS NOT NULL
                AND LENGTH(TRIM(cancel_reason)) > 0
                AND cancelled_at IS NOT NULL
            )
        )
);

ALTER TABLE operations
    ADD COLUMN IF NOT EXISTS cancel_reason TEXT;

ALTER TABLE operations
    ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

ALTER TABLE operations
    ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ;


-- ============================================================
-- 4. COTAÇÕES
-- ============================================================

CREATE TABLE IF NOT EXISTS quotes (
    id BIGSERIAL PRIMARY KEY,
    conversation_id BIGINT NOT NULL REFERENCES conversations(id),
    calculator_type VARCHAR(100) NOT NULL,
    input_amount NUMERIC(20,8) NOT NULL,
    result_data JSONB NOT NULL,
    rate_snapshot JSONB NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'created',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- customer: cotação solicitada pelo cliente.
-- admin_recalculation: recálculo iniciado por Miguel.

ALTER TABLE quotes
    ADD COLUMN IF NOT EXISTS quote_kind VARCHAR(30)
    NOT NULL DEFAULT 'customer';

-- Cotação original usada como referência das taxas
-- em um recálculo administrativo.

ALTER TABLE quotes
    ADD COLUMN IF NOT EXISTS reference_quote_id BIGINT;


-- ============================================================
-- 5. RELAÇÃO ENTRE OPERAÇÕES E COTAÇÕES
-- ============================================================

CREATE TABLE IF NOT EXISTS operation_quotes (
    id BIGSERIAL PRIMARY KEY,
    operation_id BIGINT NOT NULL REFERENCES operations(id),
    quote_id BIGINT NOT NULL REFERENCES quotes(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT operation_quotes_unique
        UNIQUE (operation_id, quote_id)
);

-- Uma cotação só pode pertencer a uma operação.
-- Impede vínculos duplicados mesmo quando
-- uma função Python não fizer a validação.

CREATE UNIQUE INDEX IF NOT EXISTS
    idx_operation_quotes_quote_id_unique
ON operation_quotes (quote_id);


-- ============================================================
-- 6. RECEBIMENTOS
-- ============================================================

CREATE TABLE IF NOT EXISTS payment_records (
    id BIGSERIAL PRIMARY KEY,

    operation_id BIGINT NOT NULL REFERENCES operations(id),

    -- Cotação escolhida por Miguel como referência das taxas.
    quote_id BIGINT REFERENCES quotes(id),

    -- Valor efetivamente recebido, digitado por Miguel.
    -- O cliente não informa esse valor ao bot.
    amount_received NUMERIC(20,8),

    -- Moeda recebida: BRL, VES etc.
    currency VARCHAR(10),

    -- Meio de pagamento: pix, bank_transfer, pago_movil etc.
    reference_type VARCHAR(50),

    -- Referência textual ou informação do pagamento.
    reference_text TEXT,

    -- reported: comprovante recebido.
    -- under_review: em análise por Miguel.
    -- confirmed: recebimento confirmado.
    -- rejected: recebimento rejeitado.
    status VARCHAR(30) NOT NULL DEFAULT 'reported',

    -- Resultado e taxas utilizados no cálculo desse recebimento.
    calculation_snapshot JSONB,

    -- Cotação nova criada quando há recálculo administrativo.
    -- Fica NULL quando não é necessário criar uma nova cotação.
    recalculated_quote_id BIGINT REFERENCES quotes(id),

    -- Telegram ID do administrador que confirmou.
    confirmed_by BIGINT,

    confirmed_at TIMESTAMPTZ,

    notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT payment_records_status_check
        CHECK (
            status IN (
                'reported',
                'under_review',
                'confirmed',
                'rejected'
            )
        ),

    CONSTRAINT payment_records_amount_check
        CHECK (
            amount_received IS NULL
            OR amount_received > 0
        ),

    CONSTRAINT payment_records_confirmed_check
        CHECK (
            status <> 'confirmed'
            OR (
                amount_received IS NOT NULL
                AND currency IS NOT NULL
                AND confirmed_at IS NOT NULL
                AND confirmed_by IS NOT NULL
                AND calculation_snapshot IS NOT NULL
            )
        )
);


-- Atualiza a restrição em bancos já existentes.
-- A coluna quote_id deixa de ser obrigatória
-- para recebimentos confirmados.

ALTER TABLE payment_records
    DROP CONSTRAINT IF EXISTS payment_records_confirmed_check;

ALTER TABLE payment_records
    ADD CONSTRAINT payment_records_confirmed_check
    CHECK (
        status <> 'confirmed'
        OR (
            amount_received IS NOT NULL
            AND currency IS NOT NULL
            AND confirmed_at IS NOT NULL
            AND confirmed_by IS NOT NULL
            AND calculation_snapshot IS NOT NULL
        )
    );


-- ============================================================
-- ASSOCIAÇÃO ENTRE RECEBIMENTOS E COTAÇÕES
-- ============================================================

CREATE TABLE IF NOT EXISTS payment_record_quotes (
    id BIGSERIAL PRIMARY KEY,

    payment_record_id BIGINT NOT NULL
        REFERENCES payment_records(id)
        ON DELETE CASCADE,

    quote_id BIGINT NOT NULL
        REFERENCES quotes(id),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT payment_record_quotes_unique
        UNIQUE (payment_record_id, quote_id)
);

CREATE INDEX IF NOT EXISTS idx_payment_record_quotes_quote_id
    ON payment_record_quotes(quote_id);


-- ============================================================
-- CONFIRMAÇÃO CONSOLIDADA DO RECEBIMENTO DA OPERAÇÃO
-- ============================================================

CREATE TABLE IF NOT EXISTS operation_payment_confirmations (
    id BIGSERIAL PRIMARY KEY,

    -- Uma confirmação consolidada por operação.
    operation_id BIGINT NOT NULL UNIQUE
        REFERENCES operations(id),

    -- Total calculado a partir das cotações associadas.
    total_amount NUMERIC(20,8) NOT NULL,

    -- BRL para Brasil → Venezuela.
    -- VES para Venezuela → Brasil.
    currency VARCHAR(10) NOT NULL,

    -- Snapshot do cálculo e das cotações consideradas.
    calculation_snapshot JSONB NOT NULL,

    -- Administrador responsável pela confirmação.
    confirmed_by BIGINT NOT NULL,

    confirmed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT operation_payment_confirmations_amount_check
        CHECK (total_amount > 0),

    CONSTRAINT operation_payment_confirmations_currency_check
        CHECK (currency IN ('BRL', 'VES'))
);

CREATE INDEX IF NOT EXISTS idx_operation_payment_confirmations_operation
    ON operation_payment_confirmations(operation_id);


-- ============================================================
-- HISTÓRICO FINANCEIRO CONSOLIDADO DAS OPERAÇÕES
-- ============================================================

CREATE TABLE IF NOT EXISTS operation_financial_ledger (
    id BIGSERIAL PRIMARY KEY,

    operation_id BIGINT NOT NULL
        REFERENCES operations(id),

    direction VARCHAR(30) NOT NULL,

    received_total NUMERIC(20,8) NOT NULL,

    received_currency VARCHAR(10) NOT NULL,

    base_amount_brl NUMERIC(20,8) NOT NULL,

    profit_percentage NUMERIC(5,4) NOT NULL,

    financial_result_brl NUMERIC(20,8) NOT NULL,

    calculation_snapshot JSONB NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT operation_financial_direction_check
        CHECK (
            direction IN (
                'brasil_venezuela',
                'venezuela_brasil'
            )
        ),

    CONSTRAINT operation_financial_received_check
        CHECK (received_total > 0),

    CONSTRAINT operation_financial_currency_check
        CHECK (received_currency IN ('BRL', 'VES')),

    CONSTRAINT operation_financial_base_check
        CHECK (base_amount_brl > 0),

    CONSTRAINT operation_financial_percentage_check
        CHECK (
            (direction = 'brasil_venezuela'
                AND profit_percentage = 0.05)
            OR
            (direction = 'venezuela_brasil'
                AND profit_percentage = 0.06)
        ),

    CONSTRAINT operation_financial_operation_direction_unique
        UNIQUE (operation_id, direction)
);


-- Permite dois lançamentos financeiros por operação,
-- um para cada direção de remessa.

ALTER TABLE operation_financial_ledger
    DROP CONSTRAINT IF EXISTS
    operation_financial_ledger_operation_id_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'operation_financial_ledger'::regclass
          AND conname =
              'operation_financial_operation_direction_unique'
    ) THEN
        ALTER TABLE operation_financial_ledger
            ADD CONSTRAINT
                operation_financial_operation_direction_unique
            UNIQUE (operation_id, direction);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_operation_financial_ledger_created_at
    ON operation_financial_ledger(created_at);

CREATE INDEX IF NOT EXISTS idx_operation_financial_ledger_direction
    ON operation_financial_ledger(direction);


-- ============================================================
-- 7. MENSAGENS
-- ============================================================

CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY,
    conversation_id BIGINT NOT NULL REFERENCES conversations(id),
    telegram_message_id BIGINT,
    direction VARCHAR(20) NOT NULL,
    message_type VARCHAR(30) NOT NULL DEFAULT 'text',
    content TEXT,
    file_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT messages_direction_check
        CHECK (direction IN ('incoming', 'outgoing')),

    CONSTRAINT messages_telegram_unique
        UNIQUE (conversation_id, telegram_message_id)
);

-- Identifica quem enviou a mensagem:
-- customer, admin ou bot.

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS sender_type VARCHAR(20)
    NOT NULL DEFAULT 'customer';

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS sender_telegram_user_id BIGINT;

-- Metadados de arquivos recebidos pelo Telegram.

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS file_unique_id TEXT;

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS file_name TEXT;

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS mime_type TEXT;

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS file_size BIGINT;

-- Vínculo opcional com uma operação.

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS operation_id BIGINT;

-- Vínculo opcional com um recebimento específico.

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS payment_record_id BIGINT;

-- Classificação administrativa das mensagens recebidas.
-- pending: aguardando classificação por Miguel.
-- payment_proof: comprovante de pagamento.
-- beneficiary_data: dados do beneficiário.
-- conversation: conversa normal.

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS message_classification VARCHAR(30);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'messages'::regclass
          AND conname = 'messages_classification_check'
    ) THEN
        ALTER TABLE messages
            ADD CONSTRAINT messages_classification_check
            CHECK (
                message_classification IS NULL
                OR message_classification IN (
                    'pending',
                    'payment_proof',
                    'beneficiary_data',
                    'conversation'
                )
            );
    END IF;
END $$;

-- As mensagens outgoing já existentes foram enviadas pelo bot.

UPDATE messages
SET sender_type = 'bot'
WHERE direction = 'outgoing'
  AND sender_type = 'customer';


-- ============================================================
-- 8. EVENTOS
-- ============================================================

CREATE TABLE IF NOT EXISTS operation_events (
    id BIGSERIAL PRIMARY KEY,

    conversation_id BIGINT NOT NULL REFERENCES conversations(id),

    -- Pode ser NULL se o evento ocorrer antes da operação.
    operation_id BIGINT REFERENCES operations(id),

    event_type VARCHAR(100) NOT NULL,

    description TEXT,

    -- customer, admin, bot ou system.
    actor_type VARCHAR(20) NOT NULL DEFAULT 'system',

    actor_telegram_user_id BIGINT,

    metadata JSONB,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT operation_events_actor_check
        CHECK (
            actor_type IN (
                'customer',
                'admin',
                'bot',
                'system'
            )
        )
);


-- ============================================================
-- 9. RELACIONAMENTOS ADICIONAIS
-- ============================================================

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'quotes'::regclass
          AND conname = 'quotes_reference_quote_fk'
    ) THEN
        ALTER TABLE quotes
            ADD CONSTRAINT quotes_reference_quote_fk
            FOREIGN KEY (reference_quote_id)
            REFERENCES quotes(id);
    END IF;
END $$;


DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'messages'::regclass
          AND conname = 'messages_operation_fk'
    ) THEN
        ALTER TABLE messages
            ADD CONSTRAINT messages_operation_fk
            FOREIGN KEY (operation_id)
            REFERENCES operations(id);
    END IF;
END $$;


DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'messages'::regclass
          AND conname = 'messages_payment_record_fk'
    ) THEN
        ALTER TABLE messages
            ADD CONSTRAINT messages_payment_record_fk
            FOREIGN KEY (payment_record_id)
            REFERENCES payment_records(id);
    END IF;
END $$;


-- ============================================================
-- 10. RESTRIÇÕES PARA TABELAS EXISTENTES
-- ============================================================

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'conversations'::regclass
          AND conname = 'conversations_status_check'
    ) THEN
        ALTER TABLE conversations
            ADD CONSTRAINT conversations_status_check
            CHECK (status IN ('bot', 'manual', 'closed'));
    END IF;
END $$;


DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'operations'::regclass
          AND conname = 'operations_status_check'
    ) THEN
        ALTER TABLE operations
            ADD CONSTRAINT operations_status_check
            CHECK (
                status IN (
                    'created',
                    'awaiting_payment',
                    'proof_received',
                    'payment_verification',
                    'payment_received',
                    'awaiting_payout',
                    'payout_sent',
                    'completed',
                    'cancelled'
                )
            );
    END IF;
END $$;


DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'operations'::regclass
          AND conname = 'operations_cancel_check'
    ) THEN
        ALTER TABLE operations
            ADD CONSTRAINT operations_cancel_check
            CHECK (
                status <> 'cancelled'
                OR (
                    cancel_reason IS NOT NULL
                    AND LENGTH(TRIM(cancel_reason)) > 0
                    AND cancelled_at IS NOT NULL
                )
            );
    END IF;
END $$;


DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'quotes'::regclass
          AND conname = 'quotes_quote_kind_check'
    ) THEN
        ALTER TABLE quotes
            ADD CONSTRAINT quotes_quote_kind_check
            CHECK (
                quote_kind IN (
                    'customer',
                    'admin_recalculation'
                )
            );
    END IF;
END $$;


DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'messages'::regclass
          AND conname = 'messages_sender_type_check'
    ) THEN
        ALTER TABLE messages
            ADD CONSTRAINT messages_sender_type_check
            CHECK (
                sender_type IN (
                    'customer',
                    'admin',
                    'bot'
                )
            );
    END IF;
END $$;


-- ============================================================
-- 11. ÍNDICES
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_conversations_customer
    ON conversations(customer_id);

CREATE INDEX IF NOT EXISTS idx_conversations_status
    ON conversations(status);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
    ON messages(conversation_id, created_at);

CREATE INDEX IF NOT EXISTS idx_messages_operation_created
    ON messages(operation_id, created_at);

CREATE INDEX IF NOT EXISTS idx_messages_payment_record
    ON messages(payment_record_id);

CREATE INDEX IF NOT EXISTS idx_quotes_conversation_created
    ON quotes(conversation_id, created_at);

CREATE INDEX IF NOT EXISTS idx_quotes_reference
    ON quotes(reference_quote_id);

CREATE INDEX IF NOT EXISTS idx_operations_conversation
    ON operations(conversation_id);

CREATE INDEX IF NOT EXISTS idx_operations_status
    ON operations(status);

CREATE INDEX IF NOT EXISTS idx_operation_quotes_operation
    ON operation_quotes(operation_id);

CREATE INDEX IF NOT EXISTS idx_operation_quotes_quote
    ON operation_quotes(quote_id);

CREATE INDEX IF NOT EXISTS idx_payment_records_operation
    ON payment_records(operation_id);

CREATE INDEX IF NOT EXISTS idx_payment_records_status
    ON payment_records(status);

CREATE INDEX IF NOT EXISTS idx_payment_records_quote
    ON payment_records(quote_id);

CREATE INDEX IF NOT EXISTS idx_payment_records_recalculated_quote
    ON payment_records(recalculated_quote_id);

CREATE INDEX IF NOT EXISTS idx_operation_events_conversation_created
    ON operation_events(conversation_id, created_at);

CREATE INDEX IF NOT EXISTS idx_operation_events_operation_created
    ON operation_events(operation_id, created_at);


-- ============================================================
-- PAINEL ADMINISTRATIVO: OPERAÇÃO SELECIONADA
-- ============================================================

CREATE TABLE IF NOT EXISTS admin_operation_panels (
    admin_chat_id BIGINT PRIMARY KEY,
    operation_id BIGINT NOT NULL
        REFERENCES operations(id) ON DELETE CASCADE,
    telegram_message_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- PAINEL ADMINISTRATIVO: RECEBIMENTO SELECIONADO
-- ============================================================

CREATE TABLE IF NOT EXISTS admin_payment_panels (
    admin_chat_id BIGINT PRIMARY KEY,
    payment_record_id BIGINT NOT NULL
        REFERENCES payment_records(id) ON DELETE CASCADE,
    telegram_message_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- SESSÕES DE RECÁLCULO ADMINISTRATIVO
-- ============================================================

CREATE TABLE IF NOT EXISTS admin_recalculation_sessions (
    admin_chat_id BIGINT PRIMARY KEY,

    payment_record_id BIGINT NOT NULL
        REFERENCES payment_records(id),

    telegram_message_id BIGINT NOT NULL,

    stage VARCHAR(30) NOT NULL,

    reference_quote_id BIGINT
        REFERENCES quotes(id),

    input_raw TEXT,

    normalized_input NUMERIC(20,2),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT admin_recalculation_stage_check
        CHECK (
            stage IN (
                'selecting_reference',
                'awaiting_value',
                'confirming'
            )
        )
);


-- ============================================================
-- SESSÕES DE CANCELAMENTO DE OPERAÇÕES
-- ============================================================

CREATE TABLE IF NOT EXISTS admin_operation_cancellation_sessions (
    admin_chat_id BIGINT PRIMARY KEY,

    operation_id BIGINT NOT NULL
        REFERENCES operations(id),

    requested_by BIGINT NOT NULL,

    stage VARCHAR(30) NOT NULL,

    cancel_reason TEXT,

    telegram_message_id BIGINT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT admin_operation_cancellation_stage_check
        CHECK (
            stage IN (
                'awaiting_reason',
                'confirming'
            )
        ),

    CONSTRAINT admin_operation_cancellation_reason_check
        CHECK (
            (
                stage = 'awaiting_reason'
                AND cancel_reason IS NULL
            )
            OR
            (
                stage = 'confirming'
                AND cancel_reason IS NOT NULL
                AND LENGTH(TRIM(cancel_reason)) > 0
            )
        )
);

CREATE INDEX IF NOT EXISTS
    idx_admin_operation_cancellation_operation
ON admin_operation_cancellation_sessions(operation_id);


-- ============================================================
-- CONTROLE DE ENTREGA DOS RECÁLCULOS ADMINISTRATIVOS
-- ============================================================

CREATE TABLE IF NOT EXISTS admin_recalculation_deliveries (
    id BIGSERIAL PRIMARY KEY,

    payment_record_id BIGINT NOT NULL UNIQUE
        REFERENCES payment_records(id),

    quote_id BIGINT NOT NULL
        REFERENCES quotes(id),

    conversation_id BIGINT NOT NULL
        REFERENCES conversations(id),

    customer_message TEXT NOT NULL,

    status VARCHAR(20) NOT NULL DEFAULT 'pending',

    attempts INTEGER NOT NULL DEFAULT 0,

    telegram_message_id BIGINT,

    last_error TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    sent_at TIMESTAMPTZ,

    CONSTRAINT admin_recalculation_delivery_status_check
        CHECK (
            status IN (
                'pending',
                'sending',
                'sent',
                'failed'
            )
        )
);

CREATE INDEX IF NOT EXISTS
    idx_admin_recalculation_deliveries_status
ON admin_recalculation_deliveries(status);

-- ============================================================
-- FIM DO SCHEMA REMITFLOW
-- ============================================================
    
