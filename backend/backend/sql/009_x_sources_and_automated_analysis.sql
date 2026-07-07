ALTER TABLE global_sources
    ADD COLUMN IF NOT EXISTS source_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS last_cursor TEXT;

UPDATE event_clusters ec
SET title = t.title,
    summary = t.summary,
    updated_at = NOW()
FROM trend_events t
WHERE ec.trend_id = t.id
  AND ec.status = 'analyzed';

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('global', 'configured X account intelligence', '["X API v2 configured accounts"]', 'every 30 minutes', 'ready'),
    ('global', 'automatic Chinese event title and summary', '["DeepSeek structured impact analysis"]', 'continuous', 'active')
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('009_x_sources_and_automated_analysis')
ON CONFLICT (version) DO NOTHING;
