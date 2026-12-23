# Functions

Which of DuckDB 2.0.1's functions iceblood has: 568 of 569 names, aliases included. Left out are collations, DuckDB's
settings, files and extensions, and Postgres catalog functions. The list is made by [calling each name](../tests/functions), so a function
counts as built when some form of it is. Answers follow DuckDB's to the last digit, nulls and errors included,
and are [compared with it on random calls](../tests/functions).

## Adding one

- A function of one row whose types are fixed is a line in [`pkg/engine/functions.blood`](../pkg/engine/functions.blood): its names, a
  letter per argument, its result and what runs it.
- If it works on strings it is a `Word` in [`pkg/exec/functions.blood`](../pkg/exec/functions.blood), with a case in `word_call`.
  Calls with one varying string run once per distinct string.
- `Func.traits` says whether it is null for a null, whether it can fail, and whether it is a few instructions on numbers or a call
  of a routine. The planner asks it before it moves a filter past a join, since a function that fails must not see rows that
  the query would have dropped. The rest is there so that compiled code can use the same table later ([X1](research.md)).
- A function that is a mix of others becomes that mix in `bind_call`.
- An aggregate that is arithmetic on others is a line of SQL in [`pkg/engine/mixes.blood`](../pkg/engine/mixes.blood). One that needs
  something of its own per group is an `AggKind`, with what it keeps in [`pkg/exec/state.blood`](../pkg/exec/state.blood) and the
  same for windows in `Running`. Merging two states must give what one pass gives.
- One on JSON is a `JsonOp` in [`pkg/exec/json.blood`](../pkg/exec/json.blood), with its names in [`pkg/engine/json.blood`](../pkg/engine/json.blood).
  Reading, paths and writing are in [`pkg/json`](../pkg/json).
- One that is arithmetic on up to three numbers is a [`Maths`](../pkg/exec/numbers.blood), which runs a batch at a time, with its names in
  [`pkg/engine/numbers.blood`](../pkg/engine/numbers.blood). Sines, logarithms and the like are in [`pkg/reals`](../pkg/reals), whose tables
  [`real_tables.py`](../tests/functions/real_tables.py) writes.
- One of dates and times that is arithmetic on up to three numbers is a [`Moment`](../pkg/exec/moments.blood), which runs a batch at a time.

- One that gives something else each time is a [`Draw`](../pkg/exec/chance.blood). Two calls are never taken for one, and the planner keeps their
  column where it is ([`chance.blood`](../pkg/engine/chance.blood)), so that everything that reads it sees the same values.
- One that takes any number of arguments of any type, as `format` does, is a `Word` for which `gathers` is true.

## Where we differ on purpose

- Whole numbers are BIGINT throughout, so functions that take an INTEGER in DuckDB (`chr`, `lpad`, `to_base`) take a BIGINT column too, and
  `typeof(1)` is `BIGINT`. Results that need more than 64 bits have up to 128, so `<<`, `lcm`, `gcd`, `@` and `round_even` give the number where
  DuckDB reports that it doesn't fit a BIGINT. `bit_count` of a negative number counts 64 bits, whatever its size.
- `sin`, `ln`, `exp`, `pow` and their kin give the double nearest to the true answer (all but `lgamma` and, about once in 5,000 times, `pow`, which
  can be the one next to it). DuckDB gives what the system's C library does. With glibc that is the same for nearly all `sin`, `cos`,
  `exp` and `ln`, and 3 to 5 units off in the last place for some `sinh`, `cbrt`, `gamma` and others.
- There is one zero and one NaN: `-0.0` shows as `0.0`, `signbit(-0.0)` is false, and NaN never has a sign.
- `trunc` and `round_even` of a decimal need a constant number of places.
- `left`, `right` and `substring` take lengths past 4,294,967,295, which DuckDB refuses. They can't fail, so filters with them can
  be moved freely.
- A bare `x::ENUM(..)` is refused, since no table has enums; functions of enums take it. `union_tag` gives text.
- Text is cast to a list, a struct or a map as DuckDB reads it, quotes, backslashes and `(1, 'a')` for a struct included. Text in a list of
  unions has to have a member that is text.
- `element_at` takes lists as well as maps, and a cast to a STRUCT gives the fields the case that the type has them in.
- `list_distinct` and `list_intersect` keep the order of the list, where DuckDB has that of its hash table.
- `bit_and`, `bit_or` and `bit_xor` take numbers of up to 64 bits and refuse longer ones. `geomean`, `wavg` and the `regr_` aggregates
  also take `FILTER`, and `wavg` works over windows.
- A BIT value made from an INTEGER column has the 64 digits of a BIGINT, and one made from a FLOAT those of a DOUBLE. A BIT of 32 digits becomes a number
  from 0 up, as it does for DuckDB's `::BIGINT`. BIT values have up to 100,000,000 digits, and are only for queries: tables, lists and structs
  can't hold them, and `COPY` writes them as text. `bitstring_agg` needs the least and the greatest number, which DuckDB can also take from statistics.
- `fill` of whole numbers gives the number where DuckDB leaves a null because it leaves the column's type. `lttb` always gives DOUBLE for y.
- Moments that leave the range of a TIMESTAMP in `date_trunc`, `date_diff`, `date_sub` or `time_bucket` stay at its end, where DuckDB
  gives an error. That is past the year 294,000. It leaves these unable to fail.
- [Intervals](../pkg/exec/intervals.blood) are months, days and microseconds, and equal when they are as long with months of 30 days, as in
  DuckDB. Of equal ones in a group, or for `min` and `greatest`, any may be shown. `avg` of them is right to the microsecond,
  where DuckDB can be off by as many as there are values, and `greatest` and `least` are right where DuckDB compares months before days. They
  can't be written to tables or Parquet files, and in JSON and variants they are text. `hash` doesn't take them. In Arrow they are `month_day_nano`.
- `strptime` can't read names of time zones. The session's time zone is always UTC.
- JSON follows DuckDB's own extension, its order of keys, its repeated keys and its error messages included. Where we differ:
  `json_pretty` indents numbers past 64 bits like the rest, a list with nulls becomes `[null]` where DuckDB writes `[NULL]` and can't read it
  back, `json_group_array` and its kin take `ORDER BY`, `DISTINCT` and `FILTER`, a wrong constant path is an error even when no row
  is read, functions that look at a whole document refuse one that is over 1,000 levels deep, and unsigned and 128-bit types in a structure given to
  `from_json` are decimals. FLOAT is a double here and so has fewer digits,
  and `json_each` has no `rowid`. `read_json` and its kin are described in [JSON files](json.md).
- `j -> 'a' = 1` means `j -> ('a' = 1)`, as in DuckDB, since `->` was once its sign for lambdas. `->>` binds closer.
- Regular expressions are [our own](../pkg/regex), written after RE2, which DuckDB uses, and find the same matches. `\C` isn't there.
  A pattern that is wrong always fails, and `(?:)` before a text in a pattern changes nothing, where DuckDB then only finds it at the start.
- `median`, `quantile` and `mad` over groups gather a group's values and work on [the list](../pkg/exec/statistics.blood). `mode`, `entropy`,
  `histogram` and `approx_top_k` [count each value first](../pkg/engine/counts.blood) where the other aggregates of the query allow it, and are
  slower beside `avg`, `stddev` or a DISTINCT. Shares have to be constants. Of values with equal counts `mode` gives any, as DuckDB does, or the
  first if the rows are in order. `entropy` can differ in its last digit, since it adds up in the order of a hash table.
- `is_histogram_other_bin(2147483647)` is false, as INTEGERs are BIGINTs here.
- `histogram` with bins counts what is above them under 9223372036854775807 for an INTEGER too.
- [`approx_count_distinct` and `approx_quantile`](../pkg/exec/sketch.blood) are nearer to the truth than DuckDB's: exact up to 512 different
  values and then off by about 1.6% (DuckDB: 13%), and within about 0.1% of the rows. `approx_top_k` and `reservoir_quantile` are exact.
- `TRY_CAST` knows how much an INTEGER, SMALLINT or TINYINT holds, though what it gives is a BIGINT as everywhere. `CAST` doesn't check it.
- `range` and `generate_series` give lists of up to 400 million elements, and tables of up to a trillion rows. A step of 0 gives no rows,
  where DuckDB refuses it for a table. Steps in time are constant intervals.
- `hash` gives DuckDB's numbers, but a column of INTEGER is hashed as the BIGINT it is here, which is another number below 0. Lists, structs,
  maps and intervals can't be hashed. `md5_number` needs 128 bits without a sign, so there are only its two halves.
- `random`, `uuid` and `uuidv7` draw from the same generator as DuckDB, each worker a sequence of its own. `setseed` holds for the calls after it in
  its own statement, as in `select setseed(0.5), random()`, since a statement is all there is here. With one worker the numbers are then those that
  DuckDB gives with one thread after a statement with `setseed`. With more, which rows get which numbers depends on timing. Without `setseed`
  the seed comes from the operating system. The time in a `uuidv7` is when the query began.
- `format` and `printf` write the digits that a number has. DuckDB's `{:f}` can make up those after about the 20th from 1e45 up, and with `#` it
  writes the point twice when there is nothing after it. Dates, lists and the like are written as text.
- `switch` takes maps whose values are columns too. `equi_width_bins` takes constant numbers, not dates or times.

## The list

### Lists, maps and structs

Built: `apply`, `array_agg`, `array_aggr`, `array_aggregate`, `array_append`, `array_apply`, `array_cat`, `array_concat`, `array_contains`, `array_cosine_distance`, `array_cosine_similarity`, `array_cross_product`, `array_distance`, `array_distinct`, `array_dot_product`, `array_extract`, `array_filter`, `array_grade_up`, `array_has`, `array_has_all`, `array_has_any`, `array_indexof`, `array_inner_product`, `array_intersect`, `array_length`, `array_negative_dot_product`, `array_negative_inner_product`, `array_pop_back`, `array_pop_front`, `array_position`, `array_prepend`, `array_push_back`, `array_push_front`, `array_reduce`, `array_resize`, `array_reverse`, `array_reverse_sort`, `array_select`, `array_slice`, `array_sort`, `array_to_json`, `array_to_string`, `array_transform`, `array_unique`, `array_value`, `array_where`, `array_zip`, `cardinality`, `contains`, `element_at`, `enum_code`, `enum_first`, `enum_last`, `enum_range`, `enum_range_boundary`, `filter`, `flatten`, `generate_series`, `generate_subscripts`, `grade_up`, `histogram`, `histogram_exact`, `len`, `list`, `list_aggr`, `list_aggregate`, `list_any_value`, `list_append`, `list_apply`, `list_approx_count_distinct`, `list_avg`, `list_bit_and`, `list_bit_or`, `list_bit_xor`, `list_bool_and`, `list_bool_or`, `list_cat`, `list_concat`, `list_contains`, `list_cosine_distance`, `list_cosine_similarity`, `list_count`, `list_distance`, `list_distinct`, `list_dot_product`, `list_element`, `list_entropy`, `list_extract`, `list_filter`, `list_first`, `list_grade_up`, `list_has`, `list_has_all`, `list_has_any`, `list_histogram`, `list_indexof`, `list_inner_product`, `list_intersect`, `list_kurtosis`, `list_kurtosis_pop`, `list_last`, `list_mad`, `list_max`, `list_median`, `list_min`, `list_mode`, `list_negative_dot_product`, `list_negative_inner_product`, `list_pack`, `list_position`, `list_prepend`, `list_product`, `list_reduce`, `list_resize`, `list_reverse`, `list_reverse_sort`, `list_select`, `list_sem`, `list_skewness`, `list_slice`, `list_sort`, `list_stddev_pop`, `list_stddev_samp`, `list_string_agg`, `list_sum`, `list_transform`, `list_unique`, `list_value`, `list_var_pop`, `list_var_samp`, `list_where`, `list_zip`, `listagg`, `map`, `map_concat`, `map_contains`, `map_contains_entry`, `map_contains_value`, `map_entries`, `map_extract`, `map_extract_value`, `map_from_entries`, `map_keys`, `map_values`, `range`, `reduce`, `row`, `row_to_json`, `struct_concat`, `struct_contains`, `struct_extract`, `struct_extract_at`, `struct_has`, `struct_indexof`, `struct_insert`, `struct_keys`, `struct_pack`, `struct_position`, `struct_update`, `struct_values`, `union_extract`, `union_tag`, `union_value`, `unnest`, `unpivot_list`.

### JSON and variants

Built: `from_json`, `from_json_strict`, `json`, `json_array`, `json_array_length`, `json_contains`, `json_deep_merge`, `json_each`, `json_exists`, `json_extract`, `json_extract_path`, `json_extract_path_text`, `json_extract_string`, `json_group_array`, `json_group_object`, `json_group_structure`, `json_insert`, `json_keys`, `json_merge_patch`, `json_merge_patch_diff`, `json_normalize`, `json_object`, `json_pretty`, `json_quote`, `json_remove`, `json_replace`, `json_set`, `json_strip_nulls`, `json_structure`, `json_transform`, `json_transform_strict`, `json_tree`, `json_type`, `json_valid`, `json_value`, `to_json`, `variant_array_length`, `variant_contains`, `variant_exists`, `variant_extract`, `variant_extract_string`, `variant_group_array`, `variant_group_object`, `variant_keys`, `variant_to_parquet_variant`, `variant_type`.

### Regular expressions

Built: `ilike_escape`, `like_escape`, `not_ilike_escape`, `not_like_escape`, `regexp_escape`, `regexp_extract`, `regexp_extract_all`, `regexp_full_match`, `regexp_matches`, `regexp_replace`, `regexp_split_to_array`, `regexp_split_to_table`, `str_split_regex`, `string_split_regex`.

### Dates and times

Built: `age`, `century`, `current_date`, `current_localtime`, `current_localtimestamp`, `date_add`, `date_diff`, `date_part`, `date_sub`, `date_trunc`, `datediff`, `datepart`, `datesub`, `datetrunc`, `day`, `dayname`, `dayofmonth`, `dayofweek`, `dayofyear`, `days_in_month`, `decade`, `epoch`, `epoch_ms`, `epoch_ns`, `epoch_us`, `era`, `hour`, `isodow`, `isoyear`, `julian`, `last_day`, `make_date`, `make_time`, `make_timestamp`, `make_timestamp_ms`, `make_timestamp_ns`, `make_timestamptz`, `microsecond`, `millennium`, `millisecond`, `minute`, `month`, `monthname`, `nanosecond`, `normalized_interval`, `now`, `quarter`, `second`, `strftime`, `strptime`, `time_bucket`, `timezone`, `timezone_hour`, `timezone_minute`, `to_centuries`, `to_days`, `to_decades`, `to_hours`, `to_microseconds`, `to_millennia`, `to_milliseconds`, `to_minutes`, `to_months`, `to_quarters`, `to_seconds`, `to_timestamp`, `to_weeks`, `to_years`, `today`, `transaction_timestamp`, `try_strptime`, `week`, `weekday`, `weekofyear`, `year`, `yearweek`.

### Aggregates and windows

Built: `any_value`, `approx_count_distinct`, `approx_quantile`, `approx_top_k`, `arbitrary`, `arg_max`, `arg_max_null`, `arg_max_nulls_last`, `arg_min`, `arg_min_null`, `arg_min_nulls_last`, `argmax`, `argmin`, `avg`, `bit_and`, `bit_or`, `bit_xor`, `bitstring_agg`, `bool_and`, `bool_or`, `corr`, `count`, `count_if`, `count_star`, `countif`, `covar_pop`, `covar_samp`, `cume_dist`, `dense_rank`, `entropy`, `favg`, `fill`, `first`, `first_value`, `fsum`, `geomean`, `geometric_mean`, `group_concat`, `kahan_sum`, `kurtosis`, `kurtosis_pop`, `lag`, `last`, `last_value`, `lead`, `lttb`, `mad`, `max`, `max_by`, `mean`, `median`, `min`, `min_by`, `mode`, `nth_value`, `ntile`, `percent_rank`, `product`, `quantile`, `quantile_cont`, `quantile_disc`, `rank`, `rank_dense`, `regr_avgx`, `regr_avgy`, `regr_count`, `regr_intercept`, `regr_r2`, `regr_slope`, `regr_sxx`, `regr_sxy`, `regr_syy`, `reservoir_quantile`, `row_number`, `sem`, `skewness`, `stddev`, `stddev_pop`, `stddev_samp`, `string_agg`, `sum`, `sumkahan`, `var_pop`, `var_samp`, `variance`, `wavg`, `weighted_avg`.

### Numbers

Built: `abs`, `acos`, `acosh`, `add`, `asin`, `asinh`, `atan`, `atan2`, `atanh`, `binom`, `bit_count`, `bit_length`, `bit_position`, `bitstring`, `cbrt`, `ceil`, `ceiling`, `cos`, `cosh`, `cot`, `degrees`, `divide`, `equi_width_bins`, `even`, `exp`, `factorial`, `fdiv`, `floor`, `fmod`, `gamma`, `gcd`, `get_bit`, `greatest`, `greatest_common_divisor`, `isfinite`, `isinf`, `isnan`, `lcm`, `least`, `least_common_multiple`, `lgamma`, `log`, `log10`, `log2`, `mod`, `multiply`, `nextafter`, `pi`, `pow`, `power`, `radians`, `random`, `round`, `round_even`, `roundbankers`, `set_bit`, `setseed`, `sign`, `signbit`, `sin`, `sinh`, `sqrt`, `subtract`, `tan`, `tanh`, `to_base`, `trunc`, `xor`.

### Text and bytes

Built: `ascii`, `bar`, `base64`, `bin`, `char_length`, `character_length`, `concat`, `concat_ws`, `damerau_levenshtein`, `decode`, `editdist3`, `encode`, `ends_with`, `format`, `formatReadableDecimalSize`, `formatReadableSize`, `format_bytes`, `from_base64`, `from_binary`, `from_hex`, `hamming`, `hash`, `hex`, `instr`, `jaccard`, `jaro_similarity`, `jaro_winkler_similarity`, `lcase`, `left`, `left_grapheme`, `length`, `length_grapheme`, `levenshtein`, `lower`, `lpad`, `ltrim`, `md5`, `md5_number_lower`, `md5_number_upper`, `mismatches`, `nfc_normalize`, `octet_length`, `ord`, `overlay`, `parse_dirname`, `parse_dirpath`, `parse_filename`, `parse_formatted_bytes`, `parse_path`, `position`, `prefix`, `printf`, `repeat`, `replace`, `reverse`, `right`, `right_grapheme`, `rpad`, `rtrim`, `sha1`, `sha256`, `split`, `split_part`, `starts_with`, `str_split`, `string_split`, `string_to_array`, `strip_accents`, `strlen`, `strpos`, `substr`, `substring`, `substring_grapheme`, `suffix`, `to_base64`, `to_binary`, `to_hex`, `translate`, `trim`, `ucase`, `unbin`, `unhex`, `unicode`, `upper`, `url_decode`, `url_encode`.

Missing: `md5_number`.

### Other

Built: `aggregate`, `ago`, `assert_true`, `error`, `gen_random_uuid`, `if`, `nullif`, `path_join`, `st_asbinary`, `st_asgeojson`, `st_astext`, `st_aswkb`, `st_aswkt`, `st_crs`, `st_geomfromgeojson`, `st_geomfromwkb`, `st_intersects_extent`, `st_setcrs`, `switch`, `typeof`, `uuid`, `uuid_extract_timestamp`, `uuid_extract_version`, `uuidv4`, `uuidv7`, `version`.
