CREATE TABLE IF NOT EXISTS event_clusters (
    id BIGSERIAL PRIMARY KEY,
    cluster_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending_ai',
    document_count INTEGER NOT NULL DEFAULT 0,
    regions JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_names JSONB NOT NULL DEFAULT '[]'::jsonb,
    first_published_at TIMESTAMPTZ,
    last_published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    trend_id BIGINT REFERENCES trend_events(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS event_clusters_status_updated_idx
    ON event_clusters (status, updated_at DESC);

CREATE TABLE IF NOT EXISTS event_cluster_documents (
    cluster_id BIGINT NOT NULL REFERENCES event_clusters(id) ON DELETE CASCADE,
    document_id BIGINT NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    similarity_score NUMERIC(5,4) NOT NULL DEFAULT 1,
    relation_type TEXT NOT NULL DEFAULT 'supporting',
    PRIMARY KEY (cluster_id, document_id)
);

CREATE TABLE IF NOT EXISTS ai_runs (
    id BIGSERIAL PRIMARY KEY,
    task_type TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_document_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    cluster_id BIGINT REFERENCES event_clusters(id) ON DELETE SET NULL,
    trend_id BIGINT REFERENCES trend_events(id) ON DELETE SET NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'running',
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    total_tokens INTEGER,
    estimated_cost NUMERIC(12,6),
    error_summary TEXT,
    output_json JSONB
);
CREATE INDEX IF NOT EXISTS ai_runs_started_idx ON ai_runs (started_at DESC);

CREATE TABLE IF NOT EXISTS ai_model_health (
    model TEXT PRIMARY KEY,
    available BOOLEAN NOT NULL DEFAULT FALSE,
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    error_summary TEXT
);

INSERT INTO global_sources
    (name, source_type, feed_url, region, language, authority_level, update_frequency)
VALUES
    ('Bank of England News', 'official_rss', 'https://www.bankofengland.co.uk/rss/news', 'UK', 'en', 100, 'hourly'),
    ('BIS Press Releases', 'official_rss', 'https://www.bis.org/doclist/all_pressrels.rss', 'global', 'en', 100, 'hourly'),
    ('SEC Press Releases', 'official_rss', 'https://www.sec.gov/news/pressreleases.rss', 'US', 'en', 100, 'hourly'),
    ('UN News', 'official_rss', 'https://news.un.org/feed/subscribe/en/news/all/rss.xml', 'global', 'en', 90, 'hourly')
ON CONFLICT (name) DO NOTHING;

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('global', 'central-bank and financial stability intelligence', '["Federal Reserve", "ECB", "Bank of England", "BIS"]', 'hourly', 'active'),
    ('global', 'global regulation and geopolitical intelligence', '["SEC", "UN News"]', 'hourly', 'active'),
    ('global', 'cross-source event aggregation', '["deterministic title similarity", "DeepSeek semantic review"]', 'continuous', 'active'),
    ('ai_governance', 'DeepSeek model health and call audit', '["DeepSeek /models", "ai_runs"]', 'daily', 'active')
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('003_event_aggregation_and_ai_audit')
ON CONFLICT (version) DO NOTHING;
