DELETE FROM security_sector_relations
WHERE sector_id IN (
    SELECT id
    FROM sectors
    WHERE name IN ('-', '--')
      AND classification_source = 'eastmoney_quote'
);

DELETE FROM sectors
WHERE name IN ('-', '--')
  AND classification_source = 'eastmoney_quote';

INSERT INTO schema_migrations (version) VALUES ('007_clean_unknown_industry')
ON CONFLICT (version) DO NOTHING;
