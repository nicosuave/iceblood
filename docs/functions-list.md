# The list of functions

Which of DuckDB 2.0.1's functions iceblood has: 561 of 569 names, aliases included. Left out are collations, DuckDB's settings, files and
extensions, and Postgres catalog functions. [`list.py`](../tests/functions/list.py) writes this page by calling each name, so a
function counts as built when some form of it is. Don't edit it, and leave it out of a pull request that adds functions: it is
written again from main after those have merged.

### Lists, maps and structs

Built: `apply`, `array_agg`, `array_aggr`, `array_aggregate`, `array_append`, `array_apply`, `array_cat`, `array_concat`, `array_contains`, `array_cosine_distance`, `array_cosine_similarity`, `array_cross_product`, `array_distance`, `array_distinct`, `array_dot_product`, `array_extract`, `array_filter`, `array_grade_up`, `array_has`, `array_has_all`, `array_has_any`, `array_indexof`, `array_inner_product`, `array_intersect`, `array_length`, `array_negative_dot_product`, `array_negative_inner_product`, `array_pop_back`, `array_pop_front`, `array_position`, `array_prepend`, `array_push_back`, `array_push_front`, `array_reduce`, `array_resize`, `array_reverse`, `array_reverse_sort`, `array_select`, `array_slice`, `array_sort`, `array_to_json`, `array_to_string`, `array_transform`, `array_unique`, `array_value`, `array_where`, `array_zip`, `cardinality`, `contains`, `element_at`, `enum_code`, `enum_first`, `enum_last`, `enum_range`, `enum_range_boundary`, `filter`, `flatten`, `generate_series`, `generate_subscripts`, `grade_up`, `histogram`, `histogram_exact`, `len`, `list`, `list_aggr`, `list_aggregate`, `list_any_value`, `list_append`, `list_apply`, `list_approx_count_distinct`, `list_avg`, `list_bit_and`, `list_bit_or`, `list_bit_xor`, `list_bool_and`, `list_bool_or`, `list_cat`, `list_concat`, `list_contains`, `list_cosine_distance`, `list_cosine_similarity`, `list_count`, `list_distance`, `list_distinct`, `list_dot_product`, `list_element`, `list_entropy`, `list_extract`, `list_filter`, `list_first`, `list_grade_up`, `list_has`, `list_has_all`, `list_has_any`, `list_histogram`, `list_indexof`, `list_inner_product`, `list_intersect`, `list_kurtosis`, `list_kurtosis_pop`, `list_last`, `list_mad`, `list_max`, `list_median`, `list_min`, `list_mode`, `list_negative_dot_product`, `list_negative_inner_product`, `list_pack`, `list_position`, `list_prepend`, `list_product`, `list_reduce`, `list_resize`, `list_reverse`, `list_reverse_sort`, `list_select`, `list_sem`, `list_skewness`, `list_slice`, `list_sort`, `list_stddev_pop`, `list_stddev_samp`, `list_string_agg`, `list_sum`, `list_transform`, `list_unique`, `list_value`, `list_var_pop`, `list_var_samp`, `list_where`, `list_zip`, `listagg`, `map`, `map_concat`, `map_contains`, `map_contains_entry`, `map_contains_value`, `map_entries`, `map_extract`, `map_extract_value`, `map_from_entries`, `map_keys`, `map_values`, `range`, `reduce`, `row`, `row_to_json`, `struct_concat`, `struct_contains`, `struct_extract`, `struct_extract_at`, `struct_has`, `struct_indexof`, `struct_insert`, `struct_keys`, `struct_pack`, `struct_position`, `struct_update`, `struct_values`, `union_extract`, `union_tag`, `union_value`, `unnest`, `unpivot_list`.

### JSON and variants

Built: `from_json`, `from_json_strict`, `json`, `json_array`, `json_array_length`, `json_contains`, `json_deep_merge`, `json_each`, `json_exists`, `json_extract`, `json_extract_path`, `json_extract_path_text`, `json_extract_string`, `json_group_array`, `json_group_object`, `json_group_structure`, `json_insert`, `json_keys`, `json_merge_patch`, `json_merge_patch_diff`, `json_normalize`, `json_object`, `json_pretty`, `json_quote`, `json_remove`, `json_replace`, `json_set`, `json_strip_nulls`, `json_structure`, `json_transform`, `json_transform_strict`, `json_tree`, `json_type`, `json_valid`, `json_value`, `to_json`, `variant_array_length`, `variant_contains`, `variant_exists`, `variant_extract`, `variant_extract_string`, `variant_group_array`, `variant_group_object`, `variant_keys`, `variant_to_parquet_variant`, `variant_type`.

### Regular expressions

Built: `ilike_escape`, `like_escape`, `not_ilike_escape`, `not_like_escape`, `regexp_escape`, `regexp_extract`, `regexp_extract_all`, `regexp_full_match`, `regexp_matches`, `regexp_replace`, `regexp_split_to_array`, `regexp_split_to_table`, `str_split_regex`, `string_split_regex`.

### Dates and times

Built: `century`, `current_date`, `current_localtime`, `current_localtimestamp`, `date_add`, `date_diff`, `date_part`, `date_sub`, `date_trunc`, `datediff`, `datepart`, `datesub`, `datetrunc`, `day`, `dayname`, `dayofmonth`, `dayofweek`, `dayofyear`, `days_in_month`, `decade`, `epoch`, `epoch_ms`, `epoch_ns`, `epoch_us`, `era`, `hour`, `isodow`, `isoyear`, `julian`, `last_day`, `make_date`, `make_time`, `make_timestamp`, `make_timestamp_ms`, `make_timestamp_ns`, `make_timestamptz`, `microsecond`, `millennium`, `millisecond`, `minute`, `month`, `monthname`, `nanosecond`, `now`, `quarter`, `second`, `strftime`, `strptime`, `time_bucket`, `timezone`, `timezone_hour`, `timezone_minute`, `to_centuries`, `to_days`, `to_decades`, `to_hours`, `to_microseconds`, `to_millennia`, `to_milliseconds`, `to_minutes`, `to_months`, `to_quarters`, `to_seconds`, `to_timestamp`, `to_weeks`, `to_years`, `today`, `transaction_timestamp`, `try_strptime`, `week`, `weekday`, `weekofyear`, `year`, `yearweek`.

Missing: `age`, `normalized_interval`.

### Aggregates and windows

Built: `any_value`, `approx_count_distinct`, `approx_quantile`, `approx_top_k`, `arbitrary`, `arg_max`, `arg_min`, `argmax`, `argmin`, `avg`, `bit_and`, `bit_or`, `bit_xor`, `bitstring_agg`, `bool_and`, `bool_or`, `corr`, `count`, `count_if`, `count_star`, `countif`, `covar_pop`, `covar_samp`, `cume_dist`, `dense_rank`, `entropy`, `favg`, `fill`, `first`, `first_value`, `fsum`, `geomean`, `geometric_mean`, `group_concat`, `kahan_sum`, `kurtosis`, `kurtosis_pop`, `lag`, `last`, `last_value`, `lead`, `mad`, `max`, `max_by`, `mean`, `median`, `min`, `min_by`, `mode`, `nth_value`, `ntile`, `percent_rank`, `product`, `quantile`, `quantile_cont`, `quantile_disc`, `rank`, `rank_dense`, `regr_avgx`, `regr_avgy`, `regr_count`, `regr_intercept`, `regr_r2`, `regr_slope`, `regr_sxx`, `regr_sxy`, `regr_syy`, `reservoir_quantile`, `row_number`, `sem`, `skewness`, `stddev`, `stddev_pop`, `stddev_samp`, `string_agg`, `sum`, `sumkahan`, `var_pop`, `var_samp`, `variance`, `wavg`, `weighted_avg`.

Missing: `arg_max_null`, `arg_max_nulls_last`, `arg_min_null`, `arg_min_nulls_last`.

### Numbers

Built: `abs`, `acos`, `acosh`, `add`, `asin`, `asinh`, `atan`, `atan2`, `atanh`, `binom`, `bit_count`, `bit_length`, `bit_position`, `bitstring`, `cbrt`, `ceil`, `ceiling`, `cos`, `cosh`, `cot`, `degrees`, `divide`, `equi_width_bins`, `even`, `exp`, `factorial`, `fdiv`, `floor`, `fmod`, `gamma`, `gcd`, `get_bit`, `greatest`, `greatest_common_divisor`, `isfinite`, `isinf`, `isnan`, `lcm`, `least`, `least_common_multiple`, `lgamma`, `log`, `log10`, `log2`, `mod`, `multiply`, `nextafter`, `pi`, `pow`, `power`, `radians`, `random`, `round`, `round_even`, `roundbankers`, `set_bit`, `setseed`, `sign`, `signbit`, `sin`, `sinh`, `sqrt`, `subtract`, `tan`, `tanh`, `to_base`, `trunc`, `xor`.

### Text and bytes

Built: `ascii`, `bar`, `base64`, `bin`, `char_length`, `character_length`, `concat`, `concat_ws`, `damerau_levenshtein`, `decode`, `editdist3`, `encode`, `ends_with`, `format`, `formatReadableDecimalSize`, `formatReadableSize`, `format_bytes`, `from_base64`, `from_binary`, `from_hex`, `hamming`, `hash`, `hex`, `instr`, `jaccard`, `jaro_similarity`, `jaro_winkler_similarity`, `lcase`, `left`, `left_grapheme`, `length`, `length_grapheme`, `levenshtein`, `lower`, `lpad`, `ltrim`, `md5`, `md5_number_lower`, `md5_number_upper`, `mismatches`, `nfc_normalize`, `octet_length`, `ord`, `overlay`, `parse_dirname`, `parse_dirpath`, `parse_filename`, `parse_formatted_bytes`, `parse_path`, `position`, `prefix`, `printf`, `repeat`, `replace`, `reverse`, `right`, `right_grapheme`, `rpad`, `rtrim`, `sha1`, `sha256`, `split`, `split_part`, `starts_with`, `str_split`, `string_split`, `string_to_array`, `strip_accents`, `strlen`, `strpos`, `substr`, `substring`, `substring_grapheme`, `suffix`, `to_base64`, `to_binary`, `to_hex`, `translate`, `trim`, `ucase`, `unbin`, `unhex`, `unicode`, `upper`, `url_decode`, `url_encode`.

Missing: `md5_number`.

### Other

Built: `ago`, `assert_true`, `error`, `gen_random_uuid`, `if`, `lttb`, `nullif`, `path_join`, `st_asbinary`, `st_asgeojson`, `st_astext`, `st_aswkb`, `st_aswkt`, `st_crs`, `st_geomfromgeojson`, `st_geomfromwkb`, `st_intersects_extent`, `st_setcrs`, `switch`, `typeof`, `uuid`, `uuid_extract_timestamp`, `uuid_extract_version`, `uuidv4`, `uuidv7`, `version`.

Missing: `aggregate`.
