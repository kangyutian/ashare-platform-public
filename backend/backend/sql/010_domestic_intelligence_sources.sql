INSERT INTO global_sources
    (name, source_type, feed_url, region, language, authority_level, update_frequency, source_config)
VALUES
    (
        '东方财富 7x24 快讯',
        'eastmoney_fast_news',
        'https://np-listapi.eastmoney.com/comm/web/getFastNewsList',
        'China',
        'zh-CN',
        75,
        'every 10 minutes',
        '{"page_size": 50}'::jsonb
    ),
    (
        '东方财富 A股重大公告',
        'eastmoney_announcement',
        'https://np-anotice-stock.eastmoney.com/api/security/ann',
        'China',
        'zh-CN',
        85,
        'every 30 minutes',
        '{"page_size": 100, "material_only": true}'::jsonb
    )
ON CONFLICT (name) DO UPDATE SET
    source_type = EXCLUDED.source_type,
    feed_url = EXCLUDED.feed_url,
    region = EXCLUDED.region,
    language = EXCLUDED.language,
    authority_level = EXCLUDED.authority_level,
    update_frequency = EXCLUDED.update_frequency,
    source_config = EXCLUDED.source_config,
    enabled = TRUE;

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    (
        'a_share_news',
        'domestic market fast-news event ingestion',
        '["Eastmoney 7x24", "THS hot topics planned", "official policy sources planned"]',
        'every 10 minutes',
        'active'
    ),
    (
        'a_share_announcements',
        'material A-share announcement event ingestion',
        '["Eastmoney announcement mirror", "CNInfo direct planned"]',
        'every 30 minutes',
        'active'
    )
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('010_domestic_intelligence_sources')
ON CONFLICT (version) DO NOTHING;
