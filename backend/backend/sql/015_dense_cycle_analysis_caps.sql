UPDATE global_sources
SET source_config = source_config || jsonb_build_object(
    'analysis_max_items', CASE
        WHEN source_type = 'eastmoney_fast_news' THEN 18
        WHEN source_type = 'eastmoney_announcement' THEN 35
        WHEN source_type = 'x_account' THEN 7
        ELSE 35
    END,
    'dense_cycle_policy', 'rank-important-items-and-reduce-analysis-volume-by-30-percent'
);

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES (
    'information_governance',
    'dense-cycle ranked analysis caps',
    '["analysis_max_items", "information value ranking", "30 percent dense-cycle reduction"]',
    'every collection cycle',
    'active'
)
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('015_dense_cycle_analysis_caps')
ON CONFLICT (version) DO NOTHING;
