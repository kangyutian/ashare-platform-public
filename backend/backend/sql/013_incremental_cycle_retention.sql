CREATE INDEX IF NOT EXISTS documents_retention_idx
    ON documents (COALESCE(published_at, fetched_at));

CREATE INDEX IF NOT EXISTS trend_events_retention_idx
    ON trend_events (last_updated_at);

CREATE INDEX IF NOT EXISTS market_snapshots_retention_idx
    ON market_snapshots (fetched_at);

INSERT INTO schema_migrations (version) VALUES ('013_incremental_cycle_retention')
ON CONFLICT (version) DO NOTHING;
