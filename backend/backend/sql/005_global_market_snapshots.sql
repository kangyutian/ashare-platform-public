CREATE TABLE IF NOT EXISTS market_instruments (
    id BIGSERIAL PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    asset_class TEXT NOT NULL,
    region TEXT NOT NULL,
    currency TEXT,
    source TEXT NOT NULL,
    source_key TEXT NOT NULL UNIQUE,
    price_divisor NUMERIC(16,6) NOT NULL DEFAULT 100,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    health_status TEXT NOT NULL DEFAULT 'unknown',
    last_success_at TIMESTAMPTZ,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS market_snapshots (
    id BIGSERIAL PRIMARY KEY,
    instrument_id BIGINT NOT NULL REFERENCES market_instruments(id) ON DELETE CASCADE,
    observed_at TIMESTAMPTZ NOT NULL,
    price NUMERIC(20,6) NOT NULL,
    open NUMERIC(20,6),
    high NUMERIC(20,6),
    low NUMERIC(20,6),
    previous_close NUMERIC(20,6),
    change_percent NUMERIC(12,6),
    fetched_at TIMESTAMPTZ NOT NULL,
    known_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'valid',
    UNIQUE (instrument_id, observed_at)
);
CREATE INDEX IF NOT EXISTS market_snapshots_instrument_time_idx
    ON market_snapshots (instrument_id, observed_at DESC);

INSERT INTO market_instruments
    (code, name, asset_class, region, currency, source, source_key, price_divisor)
VALUES
    ('DJIA', '道琼斯工业指数', 'equity_index', 'US', 'USD', 'eastmoney_global', '100.DJIA', 100),
    ('NDX', '纳斯达克100', 'equity_index', 'US', 'USD', 'eastmoney_global', '100.NDX', 100),
    ('SPX', '标普500', 'equity_index', 'US', 'USD', 'eastmoney_global', '100.SPX', 100),
    ('HSI', '恒生指数', 'equity_index', 'HK', 'HKD', 'eastmoney_global', '100.HSI', 100),
    ('N225', '日经225', 'equity_index', 'JP', 'JPY', 'eastmoney_global', '100.N225', 100),
    ('FTSE', '英国富时100', 'equity_index', 'UK', 'GBP', 'eastmoney_global', '100.FTSE', 100),
    ('KS11', '韩国KOSPI', 'equity_index', 'KR', 'KRW', 'eastmoney_global', '100.KS11', 100),
    ('SENSEX', '印度孟买SENSEX', 'equity_index', 'IN', 'INR', 'eastmoney_global', '100.SENSEX', 100),
    ('CL00Y', 'NYMEX原油', 'commodity', 'global', 'USD', 'eastmoney_global', '102.CL00Y', 100),
    ('GC00Y', 'COMEX黄金', 'commodity', 'global', 'USD', 'eastmoney_global', '101.GC00Y', 10),
    ('HG00Y', 'COMEX铜', 'commodity', 'global', 'USD', 'eastmoney_global', '101.HG00Y', 10000),
    ('USDCNH', '美元兑离岸人民币', 'fx', 'CN', 'CNH', 'eastmoney_global', '133.USDCNH', 10000),
    ('EURUSD', '欧元兑美元', 'fx', 'EU', 'USD', 'eastmoney_global', '119.EURUSD', 10000),
    ('USDJPY', '美元兑日元', 'fx', 'JP', 'JPY', 'eastmoney_global', '119.USDJPY', 10000)
ON CONFLICT (code) DO NOTHING;

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('global', 'global cross-market snapshot', '["Eastmoney global delayed quote", "future official-source adapters"]', 'hourly', 'active')
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('005_global_market_snapshots')
ON CONFLICT (version) DO NOTHING;
