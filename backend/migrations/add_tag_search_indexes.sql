-- Run outside a transaction (CONCURRENTLY). Additive and safe to rerun.
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_identifiers_lower_pattern
ON animal_identifiers (lower(id_value) text_pattern_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_identifiers_reverse_pattern
ON animal_identifiers (reverse(id_value) text_pattern_ops);

-- Search normalizes stored values as well as input. These expressions mirror
-- services.tag_search.normalized_tag_sql, including common whitespace.
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_identifiers_normalized_pattern
ON animal_identifiers (replace(replace(replace(replace(replace(upper(id_value), ' ', ''), '-', ''), E'\t', ''), E'\r', ''), E'\n', '') text_pattern_ops)
WHERE is_active;
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_identifiers_normalized_reverse
ON animal_identifiers (reverse(replace(replace(replace(replace(replace(upper(id_value), ' ', ''), '-', ''), E'\t', ''), E'\r', ''), E'\n', '')) text_pattern_ops)
WHERE is_active;
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_animals_normalized_tag_pattern
ON animals (replace(replace(replace(replace(replace(upper(tag_number), ' ', ''), '-', ''), E'\t', ''), E'\r', ''), E'\n', '') text_pattern_ops);
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_animals_normalized_tag_reverse
ON animals (reverse(replace(replace(replace(replace(replace(upper(tag_number), ' ', ''), '-', ''), E'\t', ''), E'\r', ''), E'\n', '')) text_pattern_ops);
