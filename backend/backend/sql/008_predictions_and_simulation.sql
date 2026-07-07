CREATE TABLE IF NOT EXISTS prediction_runs (
    id BIGSERIAL PRIMARY KEY,
    prediction_date DATE NOT NULL,
    frozen_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    model_version TEXT NOT NULL,
    universe_type TEXT NOT NULL DEFAULT 'event_driven_verified',
    candidate_count INTEGER NOT NULL DEFAULT 0,
    source_trend_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    UNIQUE (prediction_date, model_version)
);

CREATE TABLE IF NOT EXISTS candidate_predictions (
    id BIGSERIAL PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES prediction_runs(id) ON DELETE CASCADE,
    rank INTEGER NOT NULL,
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    primary_trend_id BIGINT REFERENCES trend_events(id) ON DELETE SET NULL,
    final_score NUMERIC(7,3) NOT NULL,
    event_score NUMERIC(7,3) NOT NULL,
    business_relevance_score NUMERIC(7,3) NOT NULL,
    market_validation_score NUMERIC(7,3) NOT NULL,
    financial_quality_score NUMERIC(7,3) NOT NULL,
    risk_penalty NUMERIC(7,3) NOT NULL,
    upside_probability NUMERIC(7,3) NOT NULL,
    expected_excess_return NUMERIC(9,4) NOT NULL,
    price NUMERIC(20,6) NOT NULL,
    previous_close NUMERIC(20,6),
    industry TEXT,
    transmission_channel TEXT NOT NULL,
    thesis TEXT NOT NULL,
    risk_summary TEXT NOT NULL,
    evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    invalidation_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,
    known_at TIMESTAMPTZ NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'valid',
    UNIQUE (run_id, security_id),
    UNIQUE (run_id, rank)
);
CREATE INDEX IF NOT EXISTS candidate_predictions_run_rank_idx
    ON candidate_predictions (run_id, rank);

CREATE TABLE IF NOT EXISTS security_quote_snapshots (
    id BIGSERIAL PRIMARY KEY,
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    session_date DATE NOT NULL,
    snapshot_type TEXT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    price NUMERIC(20,6) NOT NULL,
    previous_close NUMERIC(20,6),
    change_percent NUMERIC(12,6),
    amount NUMERIC(24,4),
    turnover_rate NUMERIC(12,6),
    market_cap NUMERIC(24,4),
    pe NUMERIC(16,6),
    pb NUMERIC(16,6),
    roe NUMERIC(16,6),
    source TEXT NOT NULL,
    known_at TIMESTAMPTZ NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'valid',
    UNIQUE (security_id, session_date, snapshot_type)
);
CREATE INDEX IF NOT EXISTS security_quote_snapshots_security_date_idx
    ON security_quote_snapshots (security_id, session_date DESC);

CREATE TABLE IF NOT EXISTS simulation_cohorts (
    id BIGSERIAL PRIMARY KEY,
    run_id BIGINT NOT NULL UNIQUE REFERENCES prediction_runs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    initial_capital NUMERIC(20,4) NOT NULL DEFAULT 1000000,
    target_sessions INTEGER NOT NULL DEFAULT 5,
    started_at TIMESTAMPTZ NOT NULL,
    closed_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'active',
    final_return NUMERIC(12,6),
    final_excess_return NUMERIC(12,6)
);

CREATE TABLE IF NOT EXISTS simulation_positions (
    id BIGSERIAL PRIMARY KEY,
    cohort_id BIGINT NOT NULL REFERENCES simulation_cohorts(id) ON DELETE CASCADE,
    prediction_id BIGINT NOT NULL REFERENCES candidate_predictions(id) ON DELETE CASCADE,
    security_id BIGINT NOT NULL REFERENCES securities(id) ON DELETE CASCADE,
    entry_date DATE NOT NULL,
    entry_price NUMERIC(20,6) NOT NULL,
    allocation NUMERIC(20,4) NOT NULL,
    shares NUMERIC(20,6) NOT NULL,
    held_sessions INTEGER NOT NULL DEFAULT 0,
    last_session_date DATE,
    last_price NUMERIC(20,6) NOT NULL,
    exit_date DATE,
    exit_price NUMERIC(20,6),
    status TEXT NOT NULL DEFAULT 'active',
    return_pct NUMERIC(12,6) NOT NULL DEFAULT 0,
    UNIQUE (cohort_id, security_id)
);
CREATE INDEX IF NOT EXISTS simulation_positions_status_idx
    ON simulation_positions (status, cohort_id);

CREATE TABLE IF NOT EXISTS simulation_valuations (
    id BIGSERIAL PRIMARY KEY,
    cohort_id BIGINT NOT NULL REFERENCES simulation_cohorts(id) ON DELETE CASCADE,
    session_date DATE NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    market_value NUMERIC(20,4) NOT NULL,
    return_pct NUMERIC(12,6) NOT NULL,
    benchmark_return NUMERIC(12,6),
    excess_return NUMERIC(12,6),
    active_positions INTEGER NOT NULL,
    UNIQUE (cohort_id, session_date)
);

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('a_share_predictions', 'event-driven candidate ranking and frozen snapshots', '["verified global impact relations", "A-share quote and company evidence"]', 'daily', 'active'),
    ('a_share_simulation', 'five-session Top-10 cohort simulation', '["frozen candidate predictions", "daily A-share quote snapshots"]', 'daily', 'active')
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('008_predictions_and_simulation')
ON CONFLICT (version) DO NOTHING;
