INSERT INTO global_sources
    (name, source_type, feed_url, region, language, authority_level, update_frequency)
VALUES
    ('Federal Reserve Press Releases', 'official_rss', 'https://www.federalreserve.gov/feeds/press_all.xml', 'US', 'en', 100, 'hourly'),
    ('European Central Bank News', 'official_rss', 'https://www.ecb.europa.eu/rss/press.html', 'EU', 'en', 100, 'hourly'),
    ('EIA Today in Energy', 'official_rss', 'https://www.eia.gov/rss/todayinenergy.xml', 'US', 'en', 95, 'daily')
ON CONFLICT (name) DO NOTHING;

INSERT INTO data_capabilities (domain, capability_name, source_priority, update_frequency, quality_status)
VALUES
    ('global', 'official policy and central-bank events', '["Federal Reserve", "ECB"]', 'hourly', 'active'),
    ('global', 'energy and commodity intelligence', '["EIA"]', 'daily', 'active'),
    ('a_share_market', 'daily bars and quotes', '["mootdx", "Tencent", "Sina"]', 'daily', 'planned'),
    ('a_share_research', 'reports and earnings forecasts', '["THS", "iWencai", "Eastmoney unique-only"]', 'daily', 'planned'),
    ('a_share_signals', 'sector strength and event signals', '["THS", "Tencent", "Eastmoney unique-only"]', 'daily', 'planned'),
    ('a_share_capital', 'capital flow and chips', '["THS", "Tencent", "Eastmoney unique-only"]', 'daily', 'planned'),
    ('a_share_news', 'company and market news', '["Sina", "Tencent", "Eastmoney unique-only"]', 'hourly', 'planned'),
    ('a_share_fundamentals', 'company profile, financials and valuation', '["mootdx", "Tencent", "THS"]', 'daily', 'planned'),
    ('a_share_announcements', 'official announcements', '["CNInfo", "mootdx"]', 'hourly', 'planned')
ON CONFLICT (domain, capability_name) DO NOTHING;

INSERT INTO schema_migrations (version) VALUES ('002_sources_and_capabilities')
ON CONFLICT (version) DO NOTHING;
