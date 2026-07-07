CREATE INDEX IF NOT EXISTS securities_name_idx ON securities (name);
CREATE INDEX IF NOT EXISTS sectors_name_idx ON sectors (name);

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('a_share_fundamentals', 'A-share security master and industry mapping', '["Eastmoney quote classification", "future exchange/CNInfo verification"]', 'daily', 'active')
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('006_a_share_master_sync')
ON CONFLICT (version) DO NOTHING;
