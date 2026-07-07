UPDATE global_sources
SET source_config = source_config || jsonb_build_object(
    'content_category', CASE
        WHEN source_type = 'eastmoney_fast_news' THEN 'domestic_market_news'
        WHEN source_type = 'eastmoney_announcement' THEN 'a_share_material_announcement'
        WHEN source_type = 'x_account' THEN 'configured_opinion_source'
        ELSE 'global_official_information'
    END,
    'max_items', CASE
        WHEN source_type = 'eastmoney_fast_news' THEN 50
        WHEN source_type = 'eastmoney_announcement' THEN 100
        WHEN source_type = 'x_account' THEN 20
        ELSE 100
    END,
    'analysis_policy', CASE
        WHEN source_type = 'eastmoney_announcement' THEN 'material-title-filter-then-ai'
        ELSE 'deduplicate-cluster-then-ai'
    END
);

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    (
        'information_governance',
        'source category frequency and quantity policy',
        '["source_config content_category", "max_items", "analysis_policy"]',
        'continuous',
        'active'
    ),
    (
        'ai_governance',
        'compact retry and operator alert for oversized analysis',
        '["DeepSeek concise prompt", "compact retry", "system health alerts"]',
        'continuous',
        'active'
    )
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('011_information_collection_policy')
ON CONFLICT (version) DO NOTHING;
