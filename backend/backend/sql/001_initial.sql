CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS global_sources (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL,
    feed_url TEXT NOT NULL UNIQUE,
    region TEXT NOT NULL,
    language TEXT NOT NULL,
    authority_level INTEGER NOT NULL DEFAULT 50,
    update_frequency TEXT NOT NULL DEFAULT 'hourly',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    health_status TEXT NOT NULL DEFAULT 'unknown',
    last_success_at TIMESTAMPTZ,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS documents (
    id BIGSERIAL PRIMARY KEY,
    document_type TEXT NOT NULL,
    source_id BIGINT REFERENCES global_sources(id),
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL UNIQUE,
    source_url TEXT NOT NULL,
    published_at TIMESTAMPTZ,
    fetched_at TIMESTAMPTZ NOT NULL,
    known_at TIMESTAMPTZ NOT NULL,
    language TEXT NOT NULL DEFAULT 'unknown',
    translated_title TEXT,
    translated_summary TEXT,
    region TEXT NOT NULL DEFAULT 'global',
    entities JSONB NOT NULL DEFAULT '[]'::jsonb,
    quality_status TEXT NOT NULL DEFAULT 'valid'
);
CREATE INDEX IF NOT EXISTS documents_known_at_idx ON documents (known_at DESC);

CREATE TABLE IF NOT EXISTS trend_events (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'uncertain',
    importance_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    confidence_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    expected_horizon TEXT NOT NULL DEFAULT 'unknown',
    market_expectation TEXT NOT NULL DEFAULT 'unknown',
    status TEXT NOT NULL DEFAULT 'pending',
    first_detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    invalidation_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,
    ai_model TEXT,
    prompt_version TEXT,
    origin_regions JSONB NOT NULL DEFAULT '[]'::jsonb,
    event_category TEXT NOT NULL DEFAULT 'unknown',
    china_relevance_score NUMERIC(5,2) NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS trend_documents (
    trend_id BIGINT NOT NULL REFERENCES trend_events(id) ON DELETE CASCADE,
    document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL DEFAULT 'supporting',
    relevance_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    PRIMARY KEY (trend_id, document_id)
);

CREATE TABLE IF NOT EXISTS sectors (
    id BIGSERIAL PRIMARY KEY,
    code TEXT,
    name TEXT NOT NULL,
    sector_type TEXT NOT NULL,
    classification_source TEXT NOT NULL,
    parent_id BIGINT REFERENCES sectors(id),
    description TEXT,
    UNIQUE (name, sector_type, classification_source)
);

CREATE TABLE IF NOT EXISTS securities (
    id BIGSERIAL PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    exchange TEXT NOT NULL,
    name TEXT NOT NULL,
    list_date DATE,
    status TEXT NOT NULL DEFAULT 'active',
    is_st BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS company_profiles (
    id BIGSERIAL PRIMARY KEY,
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    company_summary TEXT,
    main_business TEXT,
    main_products JSONB NOT NULL DEFAULT '[]'::jsonb,
    revenue_breakdown JSONB NOT NULL DEFAULT '[]'::jsonb,
    profit_breakdown JSONB NOT NULL DEFAULT '[]'::jsonb,
    industry_position TEXT,
    capacity_and_orders TEXT,
    customers_and_suppliers TEXT,
    controllers_and_management TEXT,
    reporting_period TEXT,
    known_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'valid'
);

CREATE TABLE IF NOT EXISTS security_sector_relations (
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    sector_id BIGINT NOT NULL REFERENCES sectors(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    relation_strength NUMERIC(5,2) NOT NULL DEFAULT 0,
    business_evidence_document_id BIGINT REFERENCES documents(id),
    verification_status TEXT NOT NULL DEFAULT 'pending',
    known_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (security_id, sector_id, relation_type)
);

CREATE TABLE IF NOT EXISTS impact_hypotheses (
    id BIGSERIAL PRIMARY KEY,
    trend_id BIGINT NOT NULL REFERENCES trend_events(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_name TEXT NOT NULL,
    impact_direction TEXT NOT NULL,
    transmission_channel TEXT NOT NULL,
    time_horizon TEXT NOT NULL,
    ai_impact_score NUMERIC(5,2) NOT NULL,
    confidence_score NUMERIC(5,2) NOT NULL,
    reasoning_summary TEXT NOT NULL,
    supporting_evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    counter_evidence_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    verification_status TEXT NOT NULL DEFAULT 'pending',
    invalidation_conditions JSONB NOT NULL DEFAULT '[]'::jsonb
);
CREATE INDEX IF NOT EXISTS impact_hypotheses_trend_idx
    ON impact_hypotheses (trend_id, ai_impact_score DESC);

CREATE TABLE IF NOT EXISTS trend_security_relations (
    trend_id BIGINT NOT NULL REFERENCES trend_events(id) ON DELETE CASCADE,
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    transmission_channel TEXT NOT NULL,
    ai_impact_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    relation_strength NUMERIC(5,2) NOT NULL DEFAULT 0,
    business_relevance_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    market_validation_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    crowding_score NUMERIC(5,2) NOT NULL DEFAULT 0,
    verification_status TEXT NOT NULL DEFAULT 'pending',
    evidence_document_id BIGINT REFERENCES documents(id),
    invalidation_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (trend_id, security_id, relation_type)
);

CREATE TABLE IF NOT EXISTS data_capabilities (
    id BIGSERIAL PRIMARY KEY,
    domain TEXT NOT NULL,
    capability_name TEXT NOT NULL,
    source_priority JSONB NOT NULL DEFAULT '[]'::jsonb,
    update_frequency TEXT NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'planned',
    last_success_at TIMESTAMPTZ,
    UNIQUE (domain, capability_name)
);

CREATE TABLE IF NOT EXISTS job_runs (
    id BIGSERIAL PRIMARY KEY,
    job_name TEXT NOT NULL,
    scheduled_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'running',
    attempt INTEGER NOT NULL DEFAULT 1,
    rows_processed INTEGER NOT NULL DEFAULT 0,
    error_summary TEXT,
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb
);

INSERT INTO schema_migrations (version) VALUES ('001_initial')
ON CONFLICT (version) DO NOTHING;
