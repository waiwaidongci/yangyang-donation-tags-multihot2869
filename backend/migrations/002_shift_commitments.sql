-- 两站同班联合来货承诺与共用应急衣物台账（Solo-BingwuYear-11 / s24）
-- 幂等与并发约束在数据库层兜底：同一单最多核销一次、同一件应急衣
-- 最多发出一次、同一幂等键只产生一条结果；并发确认在事务内对
-- sc_cases 行加 FOR UPDATE 串行化，后确认者按余货余单重算。

CREATE TABLE IF NOT EXISTS sc_cases (
    id            text PRIMARY KEY,
    title         text NOT NULL,
    threshold     numeric(5,4) NOT NULL DEFAULT 0.9000,
    seed          integer,
    next_shift_date date,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sc_shift_scenarios (
    case_id   text NOT NULL REFERENCES sc_cases(id) ON DELETE CASCADE,
    shift_id  text NOT NULL,
    shift_date date,
    weight    numeric(12,6) NOT NULL DEFAULT 1,
    payload   jsonb NOT NULL,
    PRIMARY KEY (case_id, shift_id)
);

CREATE TABLE IF NOT EXISTS sc_orders (
    case_id          text NOT NULL REFERENCES sc_cases(id) ON DELETE CASCADE,
    order_id         text NOT NULL,
    station          text NOT NULL,
    size_band        text NOT NULL,
    required_tags    text[] NOT NULL,
    source           text NOT NULL CHECK (source IN ('old','new')),
    status           text NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('old','pending','accepted','rejected','written_off')),
    confirmed_seq    integer,
    decision         jsonb,
    issuance         jsonb,
    decided_at       timestamptz,
    updated_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, order_id)
);

CREATE TABLE IF NOT EXISTS sc_emergency_garments (
    case_id     text NOT NULL REFERENCES sc_cases(id) ON DELETE CASCADE,
    garment_id  text NOT NULL,
    size_band   text NOT NULL,
    tags        text[] NOT NULL,
    status      text NOT NULL DEFAULT 'available'
                CHECK (status IN ('available','issued')),
    issued_to   text,
    issued_seq  integer,
    issued_at   timestamptz,
    PRIMARY KEY (case_id, garment_id)
);

CREATE TABLE IF NOT EXISTS sc_issuances (
    case_id         text NOT NULL REFERENCES sc_cases(id) ON DELETE CASCADE,
    order_id        text NOT NULL,
    garment_id      text NOT NULL,
    idempotency_key text NOT NULL,
    post_coverage   jsonb NOT NULL,
    basis           jsonb NOT NULL,
    actor           text NOT NULL DEFAULT 'duty-officer',
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, order_id),
    UNIQUE (case_id, garment_id),
    UNIQUE (case_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS sc_idempotency (
    case_id    text NOT NULL REFERENCES sc_cases(id) ON DELETE CASCADE,
    key        text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('accept','issue')),
    fingerprint text NOT NULL,
    response   jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, key)
);

CREATE TABLE IF NOT EXISTS sc_journal (
    case_id    text NOT NULL REFERENCES sc_cases(id) ON DELETE CASCADE,
    seq        integer NOT NULL,
    kind       text NOT NULL,
    order_id   text,
    detail     jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (case_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_sc_journal_order ON sc_journal(case_id, order_id);
CREATE INDEX IF NOT EXISTS idx_sc_orders_status ON sc_orders(case_id, status);

-- 并发接单/发衣的串行化入口：事务内先锁定案例行，再读余货余单。
-- 应用服务在每个确认事务开头执行：
--   SELECT id FROM sc_cases WHERE id = %s FOR UPDATE;
