INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    (
        'a_share_research',
        'on-demand DeepSeek stock outlook',
        '["global market snapshots", "stock base information", "stock price trend"]',
        'user initiated',
        'active'
    )
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('012_on_demand_stock_outlook')
ON CONFLICT (version) DO NOTHING;
