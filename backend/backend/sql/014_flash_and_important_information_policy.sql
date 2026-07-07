UPDATE global_sources
SET source_config = source_config || jsonb_build_object(
    'max_items', CASE
        WHEN source_type = 'eastmoney_fast_news' THEN 25
        WHEN source_type = 'eastmoney_announcement' THEN 50
        WHEN source_type = 'x_account' THEN 10
        ELSE 50
    END,
    'page_size', CASE
        WHEN source_type = 'eastmoney_fast_news' THEN 25
        WHEN source_type = 'eastmoney_announcement' THEN 50
        ELSE COALESCE((source_config ->> 'page_size')::INTEGER, 50)
    END,
    'source_section', CASE
        WHEN source_type = 'eastmoney_fast_news' THEN 'domestic_policy_market_industry'
        WHEN source_type = 'eastmoney_announcement' THEN 'a_share_material_announcements'
        WHEN source_type = 'x_account' THEN 'configured_opinion_source'
        WHEN name IN (
            'Federal Reserve Press Releases',
            'European Central Bank News',
            'Bank of England News',
            'BIS Press Releases',
            'Bank of Japan News',
            'Reserve Bank of Australia Media Releases'
        ) THEN 'monetary_policy_and_financial_stability'
        WHEN name = 'SEC Press Releases' THEN 'market_regulation'
        WHEN name = 'EIA Today in Energy' THEN 'energy_supply_and_demand'
        WHEN name = 'IAEA Top News' THEN 'nuclear_energy_and_geopolitics'
        ELSE 'global_official_information'
    END,
    'analysis_policy', 'source-section-value-filter-then-flash'
);

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES (
    'information_governance',
    'source-section information value filtering',
    '["source section prior", "material content signals", "A-share linkage", "noise penalty"]',
    'every collection cycle',
    'active'
)
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('014_flash_and_important_information_policy')
ON CONFLICT (version) DO NOTHING;
