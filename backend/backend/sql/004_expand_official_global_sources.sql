UPDATE global_sources
SET enabled = FALSE,
    health_status = 'unavailable_from_server',
    last_error = 'Feed is not reachable from the Singapore server network'
WHERE name = 'UN News';

INSERT INTO global_sources
    (name, source_type, feed_url, region, language, authority_level, update_frequency)
VALUES
    ('IAEA Top News', 'official_rss', 'https://www.iaea.org/feeds/topnews', 'global', 'en', 100, 'hourly'),
    ('Bank of Japan News', 'official_rss', 'https://www.boj.or.jp/en/rss/whatsnew.xml', 'JP', 'en', 100, 'hourly'),
    ('Reserve Bank of Australia Media Releases', 'official_rss', 'https://www.rba.gov.au/rss/rss-cb-media-releases.xml', 'AU', 'en', 100, 'hourly')
ON CONFLICT (name) DO NOTHING;

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('global', 'Asia-Pacific central-bank intelligence', '["Bank of Japan", "Reserve Bank of Australia"]', 'hourly', 'active'),
    ('global', 'nuclear energy and safety intelligence', '["IAEA", "EIA"]', 'hourly', 'active')
ON CONFLICT (domain, capability_name) DO UPDATE SET
    source_priority = EXCLUDED.source_priority,
    update_frequency = EXCLUDED.update_frequency,
    quality_status = EXCLUDED.quality_status;

INSERT INTO schema_migrations (version) VALUES ('004_expand_official_global_sources')
ON CONFLICT (version) DO NOTHING;
