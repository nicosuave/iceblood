# Function index

<!-- Written by tests/docs/functions.py from the pages of docs/functions. -->

All functions with their aliases, by page. The pages have signatures, behavior for `NULL` and errors, and examples. iceblood has 573 functions of DuckDB 2.0.1, not counting collations, settings, and Postgres catalog functions; [Differences from DuckDB](functions.md) lists what is missing or works differently.

Table functions are described with their files: [`read_parquet`, `parquet_metadata`, `parquet_schema`, `glob`, `read_text`, `read_blob`](parquet.md), [`read_csv`, `sniff_csv`](csv.md), [`read_json`, `read_ndjson`, `read_json_objects`, `read_ndjson_objects`](json.md), [`read_xlsx`](xlsx.md), and [`read_xml`, `read_xml_objects`](xml.md). Tables have [metadata tables](tables.md) and [maintenance procedures](maintenance.md).

## Text functions

| Function | Description |
|---|---|
| [`concat`](functions/text.md#concat) | Concatenates the text of all arguments |
| [`concat_ws`](functions/text.md#concat_ws) | Concatenates the values with `separator` between them |
| [`repeat`](functions/text.md#repeat) | Repeats a string, blob or list `count` times |
| [`lpad`](functions/text.md#lpad) | Pads on the left with `pad`, repeated and cut as needed, to `length` characters |
| [`rpad`](functions/text.md#rpad) | Pads on the right with `pad` to `length` characters, and truncates longer strings to `length` |
| [`format`](functions/text.md#format) | Formats values with fmt replacement fields |
| [`printf`](functions/text.md#printf) | Formats values with C `printf` specifiers |
| [`bar`](functions/text.md#bar) | Draws a horizontal bar whose length is proportional to `x - min` and which is `width` characters long (80 by default) at `max` |
| [`upper`](functions/text.md#upper), [`ucase`](functions/text.md#upper) | Converts to upper case with Unicode's one-to-one mappings |
| [`lower`](functions/text.md#lower), [`lcase`](functions/text.md#lower) | Converts to lower case with Unicode's one-to-one mappings |
| [`trim`](functions/text.md#trim) | Removes characters from both ends: spaces, or any character of the set `characters` |
| [`ltrim`](functions/text.md#ltrim) | Removes spaces, or any character of the set `characters`, from the start |
| [`rtrim`](functions/text.md#rtrim) | Removes spaces, or any character of the set `characters`, from the end |
| [`substring`](functions/text.md#substring), [`substr`](functions/text.md#substring) | Returns `length` characters from position `start`, or everything from there on |
| [`left`](functions/text.md#left) | Returns the first `count` characters |
| [`right`](functions/text.md#right) | Returns the last `count` characters |
| [`split_part`](functions/text.md#split_part) | Splits at `separator` and returns the part at `index` |
| [`string_split`](functions/text.md#string_split), [`split`](functions/text.md#string_split), [`str_split`](functions/text.md#string_split), [`string_to_array`](functions/text.md#string_split) | Splits at every occurrence of `separator` |
| [`overlay`](functions/text.md#overlay) | Replaces `count` characters from position `start`, by default as many as `replacement` has |
| [`contains`](functions/text.md#contains) | Whether `search` occurs in the string |
| [`starts_with`](functions/text.md#starts_with), [`prefix`](functions/text.md#starts_with) | Whether the string starts with `search` |
| [`ends_with`](functions/text.md#ends_with), [`suffix`](functions/text.md#ends_with) | Whether the string ends with `search` |
| [`instr`](functions/text.md#instr), [`strpos`](functions/text.md#instr), [`position`](functions/text.md#instr) | Position of the first occurrence of `search`, or 0 if there is none |
| [`replace`](functions/text.md#replace) | Replaces every occurrence of `source` |
| [`translate`](functions/text.md#translate) | Replaces each character of `from` by the one at the same position in `to` |
| [`length`](functions/text.md#length), [`len`](functions/text.md#length), [`char_length`](functions/text.md#length), [`character_length`](functions/text.md#length) | Number of code points |
| [`strlen`](functions/text.md#strlen) | Number of bytes in UTF-8 |
| [`ascii`](functions/text.md#ascii) | Code point of the first character, 0 for an empty string |
| [`unicode`](functions/text.md#unicode), [`ord`](functions/text.md#unicode) | Code point of the first character, -1 for an empty string |
| [`chr`](functions/text.md#chr) | Returns the character with a code point |
| [`reverse`](functions/text.md#reverse) | Reverses the string by grapheme cluster, so that combining characters stay with their base |
| [`length_grapheme`](functions/text.md#grapheme-clusters) | Number of clusters |
| [`left_grapheme`](functions/text.md#grapheme-clusters) | First `count` clusters |
| [`right_grapheme`](functions/text.md#grapheme-clusters) | Last `count` clusters |
| [`substring_grapheme`](functions/text.md#grapheme-clusters) | `length` clusters from `start` |
| [`strip_accents`](functions/text.md#strip_accents) | Removes accents and other diacritics |
| [`nfc_normalize`](functions/text.md#nfc_normalize) | Converts to Unicode normalization form C, so that composed and decomposed forms of a character compare equal |
| [`icu_sort_key`](functions/text.md#icu_sort_key) | Returns the sort key of a string in hexadecimal digits |
| [`stem`](functions/text.md#stem) | Reduces a word to its stem with the Snowball stemmer of the language |
| [`levenshtein`](functions/text.md#levenshtein), [`editdist3`](functions/text.md#levenshtein) | Minimum number of single-character insertions, deletions and substitutions that turn `a` into `b` |
| [`damerau_levenshtein`](functions/text.md#damerau_levenshtein) | Like `levenshtein`, but swapping two adjacent characters counts as one edit |
| [`hamming`](functions/text.md#hamming), [`mismatches`](functions/text.md#hamming) | Number of positions at which the strings differ |
| [`jaccard`](functions/text.md#jaccard) | Jaccard similarity of the sets of characters, from 0 to 1 |
| [`jaro_similarity`](functions/text.md#jaro_similarity) | Jaro similarity, from 0 to 1 |
| [`jaro_winkler_similarity`](functions/text.md#jaro_winkler_similarity) | Jaro similarity with a bonus for a common prefix of up to four characters |
| [`format_bytes`](functions/text.md#format_bytes), [`formatReadableSize`](functions/text.md#format_bytes) | Formats a number of bytes with binary units (1 KiB = 1024 bytes) |
| [`formatReadableDecimalSize`](functions/text.md#formatreadabledecimalsize) | Formats a number of bytes with decimal units (1 kB = 1000 bytes) |
| [`parse_formatted_bytes`](functions/text.md#parse_formatted_bytes) | Parses a size with a decimal (`kB`, `MB`, `GB`, `TB`) or binary unit (`KiB` to `TiB`) into bytes |
| [`parse_filename`](functions/text.md#parse_filename) | Last component of a path, without its extension if `trim_extension` is true |
| [`parse_dirname`](functions/text.md#parse_dirname) | First component of a path, its top-level directory |
| [`parse_dirpath`](functions/text.md#parse_dirpath) | The path without its last component |
| [`parse_path`](functions/text.md#parse_path) | All components of a path |
| [`path_join`](functions/text.md#path_join) | Joins path components and resolves `.` and `..` |
| [`hive_partition_component`](functions/text.md#hive_partition_component) | Name of the Hive directory for a partition column and its value |

## Regular expressions

| Function | Description |
|---|---|
| [`regexp_matches`](functions/regex.md#regexp_matches) | Whether any part of the string matches |
| [`regexp_full_match`](functions/regex.md#regexp_full_match) | Whether the whole string matches |
| [`regexp_extract`](functions/regex.md#regexp_extract) | Returns the first match, or its capture group `group` (0 is the whole match) |
| [`regexp_extract_all`](functions/regex.md#regexp_extract_all) | Returns all non-overlapping matches, or capture group `group` of each |
| [`regexp_replace`](functions/regex.md#regexp_replace) | Replaces the first match, or every match with option `g` |
| [`string_split_regex`](functions/regex.md#string_split_regex), [`str_split_regex`](functions/regex.md#string_split_regex), [`regexp_split_to_array`](functions/regex.md#string_split_regex) | Splits at every match |
| [`regexp_split_to_table`](functions/regex.md#regexp_split_to_table) | Splits at every match and returns one row per part, like `unnest(string_split_regex(..))` |
| [`regexp_escape`](functions/regex.md#regexp_escape) | Escapes the characters that have a meaning in patterns, so that the result matches the string literally |
| [`like_escape`](functions/regex.md#like-with-an-escape-character) | `string LIKE pattern ESCAPE escape` |
| [`not_like_escape`](functions/regex.md#like-with-an-escape-character) | `string NOT LIKE pattern ESCAPE escape` |
| [`ilike_escape`](functions/regex.md#like-with-an-escape-character) | `string ILIKE pattern ESCAPE escape` |
| [`not_ilike_escape`](functions/regex.md#like-with-an-escape-character) | `string NOT ILIKE pattern ESCAPE escape` |

## Blobs, encodings and hashes

| Function | Description |
|---|---|
| [`encode`](functions/blob.md#encode) | The UTF-8 bytes of a string |
| [`decode`](functions/blob.md#decode) | Reads bytes as UTF-8 |
| [`octet_length`](functions/blob.md#octet_length) | Number of bytes of a blob or `BIT` value |
| [`bit_length`](functions/blob.md#bit_length) | Number of bits: 8 per byte of a string's UTF-8 form, or the length of a `BIT` value |
| [`to_base64`](functions/blob.md#to_base64), [`base64`](functions/blob.md#to_base64) | Encodes as Base64 with padding |
| [`from_base64`](functions/blob.md#from_base64) | Decodes Base64 |
| [`hex`](functions/blob.md#hex), [`to_hex`](functions/blob.md#hex) | Hexadecimal form of the bytes of a string or blob, or of an integer without leading zeros |
| [`unhex`](functions/blob.md#unhex), [`from_hex`](functions/blob.md#unhex) | Decodes hexadecimal digits of either case |
| [`bin`](functions/blob.md#bin), [`to_binary`](functions/blob.md#bin) | Binary form of the bytes of a string, or of an integer without leading zeros |
| [`unbin`](functions/blob.md#unbin), [`from_binary`](functions/blob.md#unbin) | Decodes binary digits |
| [`url_encode`](functions/blob.md#url_encode) | Percent-encodes everything but letters, digits and `-_.~` |
| [`url_decode`](functions/blob.md#url_decode) | Decodes percent-encoded text |
| [`from_big_endian_64`](functions/blob.md#from_big_endian_64) | Reads 8 bytes, highest first, as a signed integer |
| [`hash`](functions/blob.md#hash) | 64-bit non-cryptographic hash of one or more values, with DuckDB's algorithm |
| [`md5`](functions/blob.md#md5) | MD5 as 32 hexadecimal digits |
| [`md5_number`](functions/blob.md#md5_number) | MD5 as a 128-bit integer |
| [`md5_number_lower`](functions/blob.md#md5_number) | Lower 64 bits |
| [`md5_number_upper`](functions/blob.md#md5_number) | Upper 64 bits |
| [`sha1`](functions/blob.md#sha1) | SHA-1 as 40 hexadecimal digits |
| [`sha256`](functions/blob.md#sha256) | SHA-256 as 64 hexadecimal digits |
| [`xxhash64`](functions/blob.md#xxhash64) | XXH64 with seed 0 as 8 bytes, highest first |
| [`bitstring`](functions/blob.md#bitstring) | Pads with zeros on the left to `length` bits |
| [`get_bit`](functions/blob.md#get_bit) | The bit at `index`, from 0 at the left |
| [`set_bit`](functions/blob.md#set_bit) | Returns the bit string with the bit at `index` set to 0 or 1 |
| [`bit_position`](functions/blob.md#bit_position) | Position of the first occurrence of `search`, from 1, or 0 if there is none |
| [`bit_count`](functions/blob.md#bit_count) | Number of bits that are set, in a bit string or in the two's complement form of an integer at the width of its type |

## Numeric functions

| Function | Description |
|---|---|
| [`round`](functions/numeric.md#round) | Rounds to `digits` decimal places, 0 by default, with halves away from zero |
| [`round_even`](functions/numeric.md#round_even), [`roundbankers`](functions/numeric.md#round_even) | Rounds with halves to the nearest even digit |
| [`decimal_division`](functions/numeric.md#decimal_division) | The quotient as an exact decimal instead of a `DOUBLE`, with halves to the nearest even digit |
| [`trunc`](functions/numeric.md#trunc) | Drops the decimal places after `digits`, rounding towards zero |
| [`ceil`](functions/numeric.md#ceil), [`ceiling`](functions/numeric.md#ceil) | Smallest integer that isn't less than `x` |
| [`floor`](functions/numeric.md#floor) | Largest integer that isn't greater than `x` |
| [`even`](functions/numeric.md#even) | Rounds away from zero to the next even integer |
| [`abs`](functions/numeric.md#abs) | Absolute value |
| [`sign`](functions/numeric.md#sign) | -1, 0 or 1 by the sign of `x` |
| [`add`](functions/numeric.md#add) | Function form of `x + y` |
| [`subtract`](functions/numeric.md#subtract) | Function form of `x - y` |
| [`multiply`](functions/numeric.md#multiply) | Function form of `x * y` |
| [`divide`](functions/numeric.md#divide) | Integer division that truncates towards zero, the function form of `x // y` |
| [`fdiv`](functions/numeric.md#fdiv) | Floored division |
| [`mod`](functions/numeric.md#mod) | Remainder of the division that truncates towards zero, with the sign of `x` |
| [`fmod`](functions/numeric.md#fmod) | Floating-point remainder |
| [`greatest`](functions/numeric.md#greatest) | Largest argument |
| [`least`](functions/numeric.md#least) | Smallest argument |
| [`greatest_common_divisor`](functions/numeric.md#greatest_common_divisor), [`gcd`](functions/numeric.md#greatest_common_divisor) | Greatest common divisor |
| [`least_common_multiple`](functions/numeric.md#least_common_multiple), [`lcm`](functions/numeric.md#least_common_multiple) | Least common multiple |
| [`factorial`](functions/numeric.md#factorial) | The product of the integers from 1 to `n` |
| [`binom`](functions/numeric.md#binom) | Binomial coefficient: the number of ways to choose `k` of `n` items |
| [`sqrt`](functions/numeric.md#sqrt) | Square root, `NaN` for negative numbers |
| [`cbrt`](functions/numeric.md#cbrt) | Cube root |
| [`pow`](functions/numeric.md#pow), [`power`](functions/numeric.md#pow) | `x` to the power of `y` |
| [`exp`](functions/numeric.md#exp) | *e* to the power of `x` |
| [`ln`](functions/numeric.md#ln) | Natural logarithm |
| [`log`](functions/numeric.md#log) | Logarithm to base 10, or to `base` |
| [`log10`](functions/numeric.md#log10) | Logarithm to base 10 |
| [`log2`](functions/numeric.md#log2) | Logarithm to base 2 |
| [`gamma`](functions/numeric.md#gamma) | Gamma function: for a positive integer, the factorial of `x - 1` |
| [`lgamma`](functions/numeric.md#lgamma) | Natural logarithm of the absolute value of the gamma function, which doesn't overflow for large `x` |
| [`pi`](functions/numeric.md#trigonometry) | The constant π |
| [`degrees`](functions/numeric.md#trigonometry) | Radians to degrees |
| [`radians`](functions/numeric.md#trigonometry) | Degrees to radians |
| [`sin`](functions/numeric.md#trigonometry) | Sine |
| [`cos`](functions/numeric.md#trigonometry) | Cosine |
| [`tan`](functions/numeric.md#trigonometry) | Tangent |
| [`cot`](functions/numeric.md#trigonometry) | Cotangent |
| [`asin`](functions/numeric.md#trigonometry) | Arc sine |
| [`acos`](functions/numeric.md#trigonometry) | Arc cosine |
| [`atan`](functions/numeric.md#trigonometry) | Arc tangent |
| [`atan2`](functions/numeric.md#trigonometry) | Angle of the point (`x`, `y`), from -π to π |
| [`sinh`](functions/numeric.md#trigonometry) | Hyperbolic sine |
| [`cosh`](functions/numeric.md#trigonometry) | Hyperbolic cosine |
| [`tanh`](functions/numeric.md#trigonometry) | Hyperbolic tangent |
| [`asinh`](functions/numeric.md#trigonometry) | Inverse hyperbolic sine |
| [`acosh`](functions/numeric.md#trigonometry) | Inverse hyperbolic cosine |
| [`atanh`](functions/numeric.md#trigonometry) | Inverse hyperbolic tangent |
| [`xor`](functions/numeric.md#xor) | Bitwise exclusive or of integers or bit strings |
| [`isnan`](functions/numeric.md#isnan) | Whether `x` is `NaN` |
| [`isinf`](functions/numeric.md#isinf) | Whether `x` is positive or negative infinity |
| [`isfinite`](functions/numeric.md#isfinite) | Whether `x` is neither infinite nor `NaN` |
| [`signbit`](functions/numeric.md#signbit) | Whether the sign bit is set (true for negative values and `-0.0`, false for `0.0` and `NaN`) |
| [`nextafter`](functions/numeric.md#nextafter) | The next representable number after `x` in the direction of `y` |
| [`random`](functions/numeric.md#random) | A pseudorandom number from 0 (inclusive) to 1 (exclusive), drawn for each row |
| [`setseed`](functions/numeric.md#setseed) | Seeds `random` and `uuid`, with a number from -1 to 1 |
| [`equi_width_bins`](functions/numeric.md#equi_width_bins) | Upper bounds of `bin_count` bins of equal width between two numbers, dates or timestamps |
| [`to_base`](functions/numeric.md#to_base) | Writes a non-negative integer in a base from 2 to 36, padded with zeros to `min_length` (at most 64) |

## Date and time functions

| Function | Description |
|---|---|
| [`now`](functions/datetime.md#now), [`transaction_timestamp`](functions/datetime.md#now), [`get_current_timestamp`](functions/datetime.md#now), [`current_timestamp`](functions/datetime.md#now) | Current time |
| [`current_date`](functions/datetime.md#current_date), [`today`](functions/datetime.md#current_date) | Current date in the session time zone, written with or without parentheses |
| [`current_localtime`](functions/datetime.md#current_localtime), [`localtime`](functions/datetime.md#current_localtime) | Current local time in the session time zone |
| [`current_localtimestamp`](functions/datetime.md#current_localtimestamp), [`localtimestamp`](functions/datetime.md#current_localtimestamp) | Current local date and time in the session time zone |
| [`ago`](functions/datetime.md#ago) | Current time minus an interval |
| [`date_trunc`](functions/datetime.md#date_trunc), [`datetrunc`](functions/datetime.md#date_trunc) | Truncates to the start of `part` |
| [`time_bucket`](functions/datetime.md#time_bucket) | Start of the bucket of `width` that contains a `DATE`, `TIMESTAMP` or `TIMESTAMPTZ` |
| [`last_day`](functions/datetime.md#last_day) | Last day of the month |
| [`days_in_month`](functions/datetime.md#days_in_month) | Number of days in the month |
| [`date_diff`](functions/datetime.md#date_diff), [`datediff`](functions/datetime.md#date_diff) | Number of boundaries of `part` between two dates, times or timestamps |
| [`date_sub`](functions/datetime.md#date_sub), [`datesub`](functions/datetime.md#date_sub) | Number of complete `part`s between two dates, times or timestamps |
| [`date_add`](functions/datetime.md#date_add) | Function form of `value + i` |
| [`age`](functions/datetime.md#age) | Difference in years, months, days and time |
| [`date_part`](functions/datetime.md#date_part), [`datepart`](functions/datetime.md#date_part), [`extract`](functions/datetime.md#date_part) | Extracts one part, or a struct with several |
| [`year`](functions/datetime.md#extraction-functions) | Year |
| [`quarter`](functions/datetime.md#extraction-functions) | Quarter, 1 to 4 |
| [`month`](functions/datetime.md#extraction-functions) | Month, 1 to 12 |
| [`day`](functions/datetime.md#extraction-functions) | Day of the month |
| [`dayofmonth`](functions/datetime.md#extraction-functions) | Same as `day` |
| [`dayofyear`](functions/datetime.md#extraction-functions) | Day of the year, from 1 |
| [`dayofweek`](functions/datetime.md#extraction-functions) | Day of the week, 0 (Sunday) to 6 |
| [`weekday`](functions/datetime.md#extraction-functions) | Same as `dayofweek` |
| [`isodow`](functions/datetime.md#extraction-functions) | ISO day of the week, 1 (Monday) to 7 |
| [`week`](functions/datetime.md#extraction-functions) | ISO week number, 1 to 53 |
| [`weekofyear`](functions/datetime.md#extraction-functions) | Same as `week` |
| [`isoyear`](functions/datetime.md#extraction-functions) | Year that the ISO week belongs to |
| [`yearweek`](functions/datetime.md#extraction-functions) | `isoyear * 100 + week` |
| [`hour`](functions/datetime.md#extraction-functions) | Hour, 0 to 23 |
| [`minute`](functions/datetime.md#extraction-functions) | Minute |
| [`second`](functions/datetime.md#extraction-functions) | Second, without its fraction |
| [`millisecond`](functions/datetime.md#extraction-functions) | Milliseconds, seconds included |
| [`microsecond`](functions/datetime.md#extraction-functions) | Microseconds, seconds included |
| [`nanosecond`](functions/datetime.md#extraction-functions) | Nanoseconds, seconds included |
| [`decade`](functions/datetime.md#extraction-functions) | Year divided by 10 |
| [`century`](functions/datetime.md#extraction-functions) | Century |
| [`millennium`](functions/datetime.md#extraction-functions) | Millennium |
| [`era`](functions/datetime.md#extraction-functions) | 0 for BC, 1 for AD |
| [`julian`](functions/datetime.md#extraction-functions) | Julian day number |
| [`timezone_hour`](functions/datetime.md#extraction-functions) | Hours of the UTC offset |
| [`timezone_minute`](functions/datetime.md#extraction-functions) | Minutes of the UTC offset |
| [`dayname`](functions/datetime.md#dayname) | English name of the day of the week |
| [`monthname`](functions/datetime.md#monthname) | English name of the month |
| [`epoch`](functions/datetime.md#epoch) | Seconds, with fraction |
| [`epoch_ms`](functions/datetime.md#epoch_ms) | Milliseconds of a temporal value, or the `TIMESTAMP` of a number of milliseconds |
| [`epoch_us`](functions/datetime.md#epoch_ms) | Microseconds |
| [`epoch_ns`](functions/datetime.md#epoch_ms) | Nanoseconds |
| [`to_timestamp`](functions/datetime.md#to_timestamp) | The time a number of seconds after the epoch |
| [`make_date`](functions/datetime.md#make_date) | A date from its parts, or from the days since 1970-01-01 |
| [`make_time`](functions/datetime.md#make_time) | A time of day from its parts |
| [`make_timestamp`](functions/datetime.md#make_timestamp) | A timestamp from its parts, or from microseconds since the epoch |
| [`make_timestamp_ms`](functions/datetime.md#make_timestamp_ms) | A timestamp from milliseconds since the epoch |
| [`make_timestamp_ns`](functions/datetime.md#make_timestamp_ns) | A timestamp with nanoseconds from nanoseconds since the epoch |
| [`make_timestamptz`](functions/datetime.md#make_timestamptz) | A point in time from local parts in `zone` or else in the session time zone, or from microseconds since the epoch |
| [`to_millennia`](functions/datetime.md#interval-constructors) | `n` × 1000 years |
| [`to_centuries`](functions/datetime.md#interval-constructors) | `n` × 100 years |
| [`to_decades`](functions/datetime.md#interval-constructors) | `n` × 10 years |
| [`to_years`](functions/datetime.md#interval-constructors) | `n` years |
| [`to_quarters`](functions/datetime.md#interval-constructors) | `n` × 3 months |
| [`to_months`](functions/datetime.md#interval-constructors) | `n` months |
| [`to_weeks`](functions/datetime.md#interval-constructors) | `n` × 7 days |
| [`to_days`](functions/datetime.md#interval-constructors) | `n` days |
| [`to_hours`](functions/datetime.md#interval-constructors) | `n` hours |
| [`to_minutes`](functions/datetime.md#interval-constructors) | `n` minutes |
| [`to_seconds`](functions/datetime.md#interval-constructors) | `x` seconds, with fraction |
| [`to_milliseconds`](functions/datetime.md#interval-constructors) | `x` milliseconds, with fraction |
| [`to_microseconds`](functions/datetime.md#interval-constructors) | `n` microseconds |
| [`normalized_interval`](functions/datetime.md#normalized_interval) | Carries every 24 hours into days and every 30 days into months, which is how intervals compare |
| [`strftime`](functions/datetime.md#strftime) | Formats a date or time by the specifiers below |
| [`strptime`](functions/datetime.md#strptime) | Parses a string by a format, or by the first that fits of a list |
| [`try_strptime`](functions/datetime.md#try_strptime) | Like `strptime`, but gives `NULL` if the string doesn't match |
| [`timezone`](functions/datetime.md#timezone) | Function form of `value AT TIME ZONE zone` |

## Aggregate functions

| Function | Description |
|---|---|
| [`count`](functions/aggregate.md#count), [`count_star`](functions/aggregate.md#count) | Number of rows, or of values that aren't `NULL` |
| [`count_if`](functions/aggregate.md#count_if), [`countif`](functions/aggregate.md#count_if) | Number of rows for which the condition is true |
| [`approx_count_distinct`](functions/aggregate.md#approx_count_distinct) | Estimated number of distinct values by HyperLogLog |
| [`sum`](functions/aggregate.md#sum) | Sum |
| [`avg`](functions/aggregate.md#avg), [`mean`](functions/aggregate.md#avg) | Arithmetic mean |
| [`decimal_average`](functions/aggregate.md#decimal_average) | Arithmetic mean as an exact decimal with as many decimal places as `x`, with halves to the nearest even digit |
| [`fsum`](functions/aggregate.md#fsum), [`kahan_sum`](functions/aggregate.md#fsum), [`sumkahan`](functions/aggregate.md#fsum) | Sum with Kahan compensation, which bounds the rounding error independently of the number of rows |
| [`favg`](functions/aggregate.md#favg) | Mean with Kahan compensation |
| [`wavg`](functions/aggregate.md#wavg), [`weighted_avg`](functions/aggregate.md#wavg) | Weighted mean |
| [`product`](functions/aggregate.md#product) | Product of all values |
| [`geomean`](functions/aggregate.md#geomean), [`geometric_mean`](functions/aggregate.md#geomean) | Geometric mean: the exponential of the mean logarithm |
| [`min`](functions/aggregate.md#min) | Smallest value, or a list of the `n` smallest in ascending order |
| [`max`](functions/aggregate.md#max) | Largest value, or a list of the `n` largest in descending order |
| [`arg_max`](functions/aggregate.md#arg_max), [`argmax`](functions/aggregate.md#arg_max), [`max_by`](functions/aggregate.md#arg_max) | `arg` of the row with the largest `by`, or of the `n` rows with the largest |
| [`arg_min`](functions/aggregate.md#arg_min), [`argmin`](functions/aggregate.md#arg_min), [`min_by`](functions/aggregate.md#arg_min) | `arg` of the row with the smallest `by`, or of the `n` rows with the smallest |
| [`arg_max_null`](functions/aggregate.md#arg_max_null) | Like `arg_max`, but a `NULL` in `arg` can be the result |
| [`arg_min_null`](functions/aggregate.md#arg_min_null) | Like `arg_min`, but a `NULL` in `arg` can be the result |
| [`arg_max_nulls_last`](functions/aggregate.md#arg_max_nulls_last) | Like `arg_max_null`, but a row with a `NULL` in `by` is used if there are no others |
| [`arg_min_nulls_last`](functions/aggregate.md#arg_min_nulls_last) | Like `arg_min_null`, but a row with a `NULL` in `by` is used if there are no others |
| [`first`](functions/aggregate.md#first), [`arbitrary`](functions/aggregate.md#first) | Value of the first row, `NULL` included |
| [`last`](functions/aggregate.md#last) | Value of the last row, `NULL` included |
| [`any_value`](functions/aggregate.md#any_value) | The first value that isn't `NULL` |
| [`list`](functions/aggregate.md#list), [`array_agg`](functions/aggregate.md#list) | Collects the values into a list, `NULL` included |
| [`string_agg`](functions/aggregate.md#string_agg), [`group_concat`](functions/aggregate.md#string_agg), [`listagg`](functions/aggregate.md#string_agg) | Joins the values as text with `separator`, a comma by default |
| [`histogram`](functions/aggregate.md#histogram) | Count of each value, or of the values up to each of `bounds` and above the previous one |
| [`histogram_exact`](functions/aggregate.md#histogram_exact) | Counts only values that equal one of `bounds`, and the others under the largest value of the type |
| [`median`](functions/aggregate.md#median) | Median, interpolated between the middle two values |
| [`quantile_cont`](functions/aggregate.md#quantile_cont) | Quantile with linear interpolation |
| [`quantile_disc`](functions/aggregate.md#quantile_disc), [`quantile`](functions/aggregate.md#quantile_disc) | Quantile that is one of the values, without interpolation |
| [`approx_quantile`](functions/aggregate.md#approx_quantile) | Quantile from a sketch in bounded memory, with a rank error of about 0.1% |
| [`reservoir_quantile`](functions/aggregate.md#reservoir_quantile) | In DuckDB, the quantile of a random sample |
| [`mode`](functions/aggregate.md#mode) | Most frequent value |
| [`approx_top_k`](functions/aggregate.md#approx_top_k) | The `k` most frequent values, for a constant `k` |
| [`entropy`](functions/aggregate.md#entropy) | Entropy in bits of the distribution of values |
| [`mad`](functions/aggregate.md#mad) | Median absolute deviation: the median of `abs(x - median(x))` |
| [`var_samp`](functions/aggregate.md#variance-and-shape), [`variance`](functions/aggregate.md#variance-and-shape) | Sample variance, with divisor n - 1 |
| [`var_pop`](functions/aggregate.md#variance-and-shape) | Population variance, with divisor n |
| [`stddev_samp`](functions/aggregate.md#variance-and-shape), [`stddev`](functions/aggregate.md#variance-and-shape) | Square root of `var_samp` |
| [`stddev_pop`](functions/aggregate.md#variance-and-shape) | Square root of `var_pop` |
| [`sem`](functions/aggregate.md#variance-and-shape) | Standard error of the mean, `stddev_pop(x) / sqrt(count(x))` |
| [`skewness`](functions/aggregate.md#variance-and-shape) | Sample skewness |
| [`kurtosis`](functions/aggregate.md#variance-and-shape) | Excess kurtosis, bias-corrected |
| [`kurtosis_pop`](functions/aggregate.md#variance-and-shape) | Excess kurtosis without the correction |
| [`corr`](functions/aggregate.md#correlation-and-linear-regression) | Pearson correlation coefficient |
| [`covar_samp`](functions/aggregate.md#correlation-and-linear-regression) | Sample covariance |
| [`covar_pop`](functions/aggregate.md#correlation-and-linear-regression) | Population covariance |
| [`regr_slope`](functions/aggregate.md#correlation-and-linear-regression) | Slope of the least-squares line |
| [`regr_intercept`](functions/aggregate.md#correlation-and-linear-regression) | Intercept of the least-squares line |
| [`regr_r2`](functions/aggregate.md#correlation-and-linear-regression) | Coefficient of determination |
| [`regr_count`](functions/aggregate.md#correlation-and-linear-regression) | Number of rows used |
| [`regr_avgx`](functions/aggregate.md#correlation-and-linear-regression) | Mean of `x` over those rows |
| [`regr_avgy`](functions/aggregate.md#correlation-and-linear-regression) | Mean of `y` over those rows |
| [`regr_sxx`](functions/aggregate.md#correlation-and-linear-regression) | Sum of squared deviations of `x` |
| [`regr_syy`](functions/aggregate.md#correlation-and-linear-regression) | Sum of squared deviations of `y` |
| [`regr_sxy`](functions/aggregate.md#correlation-and-linear-regression) | Sum of products of the deviations |
| [`bool_and`](functions/aggregate.md#bool_and) | Whether the condition is true for all rows |
| [`bool_or`](functions/aggregate.md#bool_or) | Whether the condition is true for any row |
| [`bit_and`](functions/aggregate.md#bit_and) | Bitwise and of all values |
| [`bit_or`](functions/aggregate.md#bit_or) | Bitwise or of all values |
| [`bit_xor`](functions/aggregate.md#bit_xor) | Bitwise exclusive or of all values |
| [`bitstring_agg`](functions/aggregate.md#bitstring_agg) | A bit string with one position for each integer from `min` to `max`, set for those that occur |
| [`lttb`](functions/aggregate.md#lttb) | Reduces a series to `n` points that keep its visual shape, by the Largest-Triangle-Three-Buckets algorithm |

## Window functions

| Function | Description |
|---|---|
| [`row_number`](functions/window.md#row_number) | Number of the row in its partition, from 1 |
| [`rank`](functions/window.md#rank) | Rank with gaps: one more than the number of rows before the first of its peers |
| [`dense_rank`](functions/window.md#dense_rank), [`rank_dense`](functions/window.md#dense_rank) | Rank without gaps: the number of distinct sort keys up to the current row |
| [`percent_rank`](functions/window.md#percent_rank) | Relative rank from 0 to 1 |
| [`cume_dist`](functions/window.md#cume_dist) | Fraction of the rows of the partition that come before the current row or are its peers |
| [`ntile`](functions/window.md#ntile) | Splits the partition into `n` buckets whose sizes differ by at most one, and returns the number of the bucket from 1 |
| [`lag`](functions/window.md#lag) | Value of the row `offset` rows (1 by default) before the current one in the partition, or `default` (`NULL`) if there is none |
| [`lead`](functions/window.md#lead) | Value of the row `offset` rows after the current one, or `default` |
| [`first_value`](functions/window.md#first_value) | Value of the first row of the frame |
| [`last_value`](functions/window.md#last_value) | Value of the last row of the frame |
| [`nth_value`](functions/window.md#nth_value) | Value of the `n`th row of the frame, from 1, or `NULL` if the frame has fewer |
| [`fill`](functions/window.md#fill) | Replaces `NULL` by linear interpolation between the nearest values before and after, by distance in the `ORDER BY` key, which must be numeric or temporal |

## List functions

| Function | Description |
|---|---|
| [`list_value`](functions/list.md#list_value), [`list_pack`](functions/list.md#list_value) | Creates a list of its arguments, like `[a, b]` |
| [`array_value`](functions/list.md#array_value) | Creates a fixed-length list of its `N` arguments |
| [`range`](functions/list.md#range) | List of numbers or times from `start` (0 by default) up to but not including `stop` |
| [`generate_series`](functions/list.md#generate_series) | Like `range`, but includes `stop` |
| [`generate_subscripts`](functions/list.md#generate_subscripts) | One row for each index of the list |
| [`list_extract`](functions/list.md#list_extract), [`list_element`](functions/list.md#list_extract), [`array_extract`](functions/list.md#list_extract) | The element at `index`, or `NULL` out of range |
| [`list_slice`](functions/list.md#list_slice), [`array_slice`](functions/list.md#list_slice) | Elements `begin` to `end`, both inclusive |
| [`list_select`](functions/list.md#list_select), [`array_select`](functions/list.md#list_select) | The elements at `indexes`, in that order |
| [`list_where`](functions/list.md#list_where), [`array_where`](functions/list.md#list_where) | The elements whose entry in `mask` is true |
| [`list_first`](functions/list.md#list_where) | First element |
| [`list_last`](functions/list.md#list_where) | Last element |
| [`list_any_value`](functions/list.md#list_where) | First element that isn't `NULL` |
| [`list_append`](functions/list.md#list_append), [`array_append`](functions/list.md#list_append), [`array_push_back`](functions/list.md#list_append) | Adds an element at the end |
| [`list_prepend`](functions/list.md#list_prepend), [`array_prepend`](functions/list.md#list_prepend) | Adds an element at the start |
| [`array_push_front`](functions/list.md#array_push_front) | Adds an element at the start, with the list as the first argument |
| [`array_pop_back`](functions/list.md#array_pop_back) | The list without its last element |
| [`array_pop_front`](functions/list.md#array_pop_front) | The list without its first element |
| [`list_concat`](functions/list.md#list_concat), [`list_cat`](functions/list.md#list_concat), [`array_concat`](functions/list.md#list_concat), [`array_cat`](functions/list.md#list_concat) | Concatenates lists |
| [`list_resize`](functions/list.md#list_resize), [`array_resize`](functions/list.md#list_resize) | Truncates or extends the list to `size` elements, filling with `value` or `NULL` |
| [`flatten`](functions/list.md#flatten) | Concatenates the inner lists |
| [`list_zip`](functions/list.md#list_zip), [`array_zip`](functions/list.md#list_zip) | Combines lists into a list of structs, position by position |
| [`list_contains`](functions/list.md#list_contains), [`list_has`](functions/list.md#list_contains), [`array_contains`](functions/list.md#list_contains), [`array_has`](functions/list.md#list_contains) | Whether the list has the value |
| [`list_position`](functions/list.md#list_position), [`list_indexof`](functions/list.md#list_position), [`array_position`](functions/list.md#list_position), [`array_indexof`](functions/list.md#list_position) | Index of the first occurrence, or `NULL` if there is none |
| [`list_has_any`](functions/list.md#list_has_any), [`array_has_any`](functions/list.md#list_has_any) | Whether the lists have an element in common |
| [`list_has_all`](functions/list.md#list_has_all), [`array_has_all`](functions/list.md#list_has_all) | Whether every element of `b` that isn't `NULL` is in `a` |
| [`list_intersect`](functions/list.md#list_intersect), [`array_intersect`](functions/list.md#list_intersect) | Distinct elements that are in both lists, in the order of `a` |
| [`list_distinct`](functions/list.md#list_distinct), [`array_distinct`](functions/list.md#list_distinct) | Distinct elements without `NULL`, in the order of their first occurrence |
| [`list_unique`](functions/list.md#list_unique), [`array_unique`](functions/list.md#list_unique) | Number of distinct elements without `NULL` |
| [`array_length`](functions/list.md#array_length), [`list_length`](functions/list.md#array_length) | Number of elements, `NULL` elements included |
| [`list_sort`](functions/list.md#list_sort), [`array_sort`](functions/list.md#list_sort) | Sorts by `order` (`'ASC'` or `'DESC'`) and `nulls` (`'NULLS FIRST'` or `'NULLS LAST'`), which default to the session's settings |
| [`list_reverse_sort`](functions/list.md#list_reverse_sort), [`array_reverse_sort`](functions/list.md#list_reverse_sort) | Sorts in the reverse of the default order |
| [`list_grade_up`](functions/list.md#list_grade_up), [`array_grade_up`](functions/list.md#list_grade_up), [`grade_up`](functions/list.md#list_grade_up) | The indexes that would sort the list |
| [`list_reverse`](functions/list.md#list_reverse), [`array_reverse`](functions/list.md#list_reverse) | The elements in reverse order |
| [`list_transform`](functions/list.md#list_transform), [`list_apply`](functions/list.md#list_transform), [`apply`](functions/list.md#list_transform), [`array_transform`](functions/list.md#list_transform), [`array_apply`](functions/list.md#list_transform) | Applies `f` to every element |
| [`list_filter`](functions/list.md#list_filter), [`filter`](functions/list.md#list_filter), [`array_filter`](functions/list.md#list_filter) | Keeps the elements for which `f` is true |
| [`list_reduce`](functions/list.md#list_reduce), [`reduce`](functions/list.md#list_reduce), [`array_reduce`](functions/list.md#list_reduce) | Combines the elements from left to right with `f(accumulator, element)`, starting from `initial` or the first element |
| [`list_aggregate`](functions/list.md#list_aggregate), [`list_aggr`](functions/list.md#list_aggregate), [`aggregate`](functions/list.md#list_aggregate), [`array_aggregate`](functions/list.md#list_aggregate), [`array_aggr`](functions/list.md#list_aggregate) | Runs the aggregate function `name` over the elements |
| [`list_sum`](functions/list.md#shorthands) | Sum |
| [`list_product`](functions/list.md#shorthands) | Product |
| [`list_avg`](functions/list.md#shorthands) | Mean |
| [`list_count`](functions/list.md#shorthands) | Number of elements that aren't `NULL` |
| [`list_min`](functions/list.md#shorthands) | Smallest element |
| [`list_max`](functions/list.md#shorthands) | Largest element |
| [`list_median`](functions/list.md#shorthands) | Median |
| [`list_mode`](functions/list.md#shorthands) | Most frequent element |
| [`list_mad`](functions/list.md#shorthands) | Median absolute deviation |
| [`list_entropy`](functions/list.md#shorthands) | Entropy in bits |
| [`list_histogram`](functions/list.md#shorthands) | Count of each value |
| [`list_approx_count_distinct`](functions/list.md#shorthands) | Approximate number of distinct values |
| [`list_string_agg`](functions/list.md#shorthands) | Elements joined with commas |
| [`list_bool_and`](functions/list.md#shorthands) | Whether all are true |
| [`list_bool_or`](functions/list.md#shorthands) | Whether any is true |
| [`list_bit_and`](functions/list.md#shorthands) | Bitwise and |
| [`list_bit_or`](functions/list.md#shorthands) | Bitwise or |
| [`list_bit_xor`](functions/list.md#shorthands) | Bitwise exclusive or |
| [`list_stddev_samp`](functions/list.md#shorthands) | Sample standard deviation |
| [`list_stddev_pop`](functions/list.md#shorthands) | Population standard deviation |
| [`list_var_samp`](functions/list.md#shorthands) | Sample variance |
| [`list_var_pop`](functions/list.md#shorthands) | Population variance |
| [`list_sem`](functions/list.md#shorthands) | Standard error of the mean |
| [`list_skewness`](functions/list.md#shorthands) | Skewness |
| [`list_kurtosis`](functions/list.md#shorthands) | Excess kurtosis, bias-corrected |
| [`list_kurtosis_pop`](functions/list.md#shorthands) | Excess kurtosis |
| [`array_to_string`](functions/list.md#array_to_string) | Joins the elements into a string and skips `NULL` |
| [`unnest`](functions/list.md#unnest) | One row per element, in `SELECT` or `FROM` |
| [`array_distance`](functions/list.md#vectors), [`list_distance`](functions/list.md#vectors) | Euclidean distance |
| [`array_cosine_distance`](functions/list.md#vectors), [`list_cosine_distance`](functions/list.md#vectors) | 1 - cosine similarity |
| [`array_cosine_similarity`](functions/list.md#vectors), [`list_cosine_similarity`](functions/list.md#vectors) | Cosine of the angle |
| [`array_inner_product`](functions/list.md#vectors), [`array_dot_product`](functions/list.md#vectors), [`list_inner_product`](functions/list.md#vectors), [`list_dot_product`](functions/list.md#vectors) | Inner product |
| [`array_negative_inner_product`](functions/list.md#vectors), [`array_negative_dot_product`](functions/list.md#vectors), [`list_negative_inner_product`](functions/list.md#vectors), [`list_negative_dot_product`](functions/list.md#vectors) | Inner product times -1, for sorting in ascending order |
| [`array_cross_product`](functions/list.md#vectors) | Cross product of three-dimensional vectors |

## Struct, map, union and enum functions

| Function | Description |
|---|---|
| [`struct_pack`](functions/struct-map.md#struct_pack) | Creates a struct with named fields, like `{'x': 1, 'y': 'a'}` |
| [`row`](functions/struct-map.md#row) | Creates a struct with unnamed fields, like `(1, 'a')` |
| [`struct_extract`](functions/struct-map.md#struct_extract) | A field by name, or of a struct with unnamed fields by position from 1 |
| [`struct_extract_at`](functions/struct-map.md#struct_extract_at) | A field by position from 1, whether the fields have names or not |
| [`struct_insert`](functions/struct-map.md#struct_insert) | Adds fields at the end |
| [`struct_update`](functions/struct-map.md#struct_update) | Replaces the values of existing fields and adds new ones |
| [`struct_concat`](functions/struct-map.md#struct_concat) | Merges structs into one with the fields of all |
| [`struct_keys`](functions/struct-map.md#struct_keys) | Names of the fields |
| [`struct_values`](functions/struct-map.md#struct_values) | The values as a struct with unnamed fields |
| [`struct_contains`](functions/struct-map.md#struct_contains), [`struct_has`](functions/struct-map.md#struct_contains) | Whether a struct with unnamed fields has the value |
| [`struct_position`](functions/struct-map.md#struct_position), [`struct_indexof`](functions/struct-map.md#struct_position) | Position of the value in a struct with unnamed fields, from 1, or `NULL` |
| [`remap_struct`](functions/struct-map.md#remap_struct) | The value as the type of `target`, whose own value doesn't matter |
| [`map`](functions/struct-map.md#map) | Creates a map from a list of keys and one of values |
| [`map_from_entries`](functions/struct-map.md#map_from_entries) | Creates a map from a list of pairs |
| [`map_extract`](functions/struct-map.md#map_extract), [`element_at`](functions/struct-map.md#map_extract) | List with the value of the key, or an empty list if the map doesn't have it |
| [`map_extract_value`](functions/struct-map.md#map_extract_value) | The value of the key, or `NULL` |
| [`map_keys`](functions/struct-map.md#map_keys) | All keys |
| [`map_values`](functions/struct-map.md#map_values) | All values, in the order of the keys |
| [`map_entries`](functions/struct-map.md#map_entries) | List of key-value pairs |
| [`map_concat`](functions/struct-map.md#map_concat) | Merges maps |
| [`map_contains`](functions/struct-map.md#map_contains) | Whether the map has the key |
| [`map_contains_value`](functions/struct-map.md#map_contains_value) | Whether a key has the value |
| [`map_contains_entry`](functions/struct-map.md#map_contains_entry) | Whether the key has that value |
| [`cardinality`](functions/struct-map.md#cardinality) | Number of entries |
| [`switch`](functions/struct-map.md#switch) | The value of the key in `cases`, else `default` or `NULL` |
| [`union_value`](functions/struct-map.md#union_value) | Creates a union with one member |
| [`union_extract`](functions/struct-map.md#union_extract) | The value if the union holds that member, else `NULL` |
| [`union_tag`](functions/struct-map.md#union_tag) | Name of the member that the union holds, as an `ENUM` of the union's member names in their order |
| [`enum_first`](functions/struct-map.md#enums) | First value of the type |
| [`enum_last`](functions/struct-map.md#enums) | Last value of the type |
| [`enum_range`](functions/struct-map.md#enums) | All values |
| [`enum_range_boundary`](functions/struct-map.md#enums) | Values from `first` to `last`; `NULL` leaves that end open |
| [`enum_code`](functions/struct-map.md#enums) | Position in the type, from 0 |
| [`unpivot_list`](functions/struct-map.md#unpivot_list) | List of its arguments, cast to a common type |

## JSON and VARIANT functions

| Function | Description |
|---|---|
| [`json_extract`](functions/json.md#json_extract), [`json_extract_path`](functions/json.md#json_extract) | The value at a path as `JSON` |
| [`json_extract_string`](functions/json.md#json_extract_string), [`json_extract_path_text`](functions/json.md#json_extract_string) | The value at a path as text, strings without their quotes |
| [`json_value`](functions/json.md#json_value) | The value at a path in its JSON form if it is a scalar, or `NULL` for an object or array |
| [`json_exists`](functions/json.md#json_exists) | Whether the path exists |
| [`json_contains`](functions/json.md#json_contains) | Whether `value` occurs anywhere in `json` |
| [`json_type`](functions/json.md#json_type) | Type of the value |
| [`json_valid`](functions/json.md#json_valid) | Whether a string is well-formed JSON |
| [`json_keys`](functions/json.md#json_keys) | The keys of an object, or an empty list for other values |
| [`json_array_length`](functions/json.md#json_array_length) | Number of elements of an array, 0 for other values |
| [`json_structure`](functions/json.md#json_structure) | The structure of a value with the type of each field, in the form that `from_json` takes |
| [`json_each`](functions/json.md#json_each) | One row for each entry of an object or element of an array, for use in `FROM` |
| [`json_tree`](functions/json.md#json_tree) | Like `json_each`, but descends through all nested objects and arrays, starting with the value itself |
| [`to_json`](functions/json.md#to_json), [`json_quote`](functions/json.md#to_json) | Converts any value to JSON |
| [`array_to_json`](functions/json.md#array_to_json) | `to_json` for lists |
| [`row_to_json`](functions/json.md#row_to_json) | `to_json` for structs |
| [`json`](functions/json.md#json) | Parses and minifies a JSON text |
| [`from_json`](functions/json.md#from_json), [`json_transform`](functions/json.md#from_json) | Converts to the nested type that `structure` describes in JSON, such as `'{"a": "INTEGER", "b": ["VARCHAR"]}'` |
| [`from_json_strict`](functions/json.md#from_json_strict), [`json_transform_strict`](functions/json.md#from_json_strict) | Like `from_json`, but fails for missing fields and values that can't be cast |
| [`json_object`](functions/json.md#json_object) | Creates an object from keys and values in turn |
| [`json_array`](functions/json.md#json_array) | Creates an array |
| [`json_set`](functions/json.md#json_set) | Sets the value at a path, whether it exists or not |
| [`json_insert`](functions/json.md#json_insert) | Sets the value at a path only if nothing is there yet |
| [`json_replace`](functions/json.md#json_replace) | Sets the value at a path only if there is one already |
| [`json_remove`](functions/json.md#json_remove) | Removes the value at a path |
| [`json_merge_patch`](functions/json.md#json_merge_patch) | Applies merge patches (RFC 7396): objects are merged recursively, other values replaced, and `null` in the patch removes a key |
| [`json_merge_patch_diff`](functions/json.md#json_merge_patch_diff) | The merge patch that turns `old` into `new` |
| [`json_deep_merge`](functions/json.md#json_deep_merge) | Merges objects recursively |
| [`json_strip_nulls`](functions/json.md#json_strip_nulls) | Removes the object fields whose value is `null`, at every level |
| [`json_normalize`](functions/json.md#json_normalize) | A canonical form, for comparing documents: sorted keys, no whitespace |
| [`json_pretty`](functions/json.md#json_pretty) | Formats with line breaks and an indentation of four spaces |
| [`json_group_array`](functions/json.md#json_group_array) | Collects the values of a group into a JSON array, `NULL` included |
| [`json_group_object`](functions/json.md#json_group_object) | Collects keys and values into a JSON object |
| [`json_group_structure`](functions/json.md#json_group_structure) | The structure that fits all documents of a group, for use with `from_json` |
| [`parse_json`](functions/json.md#parse_json) | Parses JSON text into a `VARIANT` |
| [`variant_extract`](functions/json.md#variant_extract) | A field of an object by name, or an element of an array by position from 1 |
| [`variant_extract_string`](functions/json.md#variant_extract_string) | A field of an object as text |
| [`variant_exists`](functions/json.md#variant_exists) | Whether an object has the field |
| [`variant_contains`](functions/json.md#variant_contains) | Whether `value` occurs in `v` |
| [`variant_keys`](functions/json.md#variant_keys) | The keys of an object, or of the object in `field`, which the next functions take too |
| [`variant_array_length`](functions/json.md#variant_array_length) | Number of elements of an array |
| [`variant_type`](functions/json.md#variant_type) | Type of the value in JSON's terms |
| [`variant_typeof`](functions/json.md#variant_typeof) | The exact type of the value, with the keys of an object and the length of an array |
| [`variant_group_array`](functions/json.md#variant_group_array) | Collects the values of a group into an array, `NULL` included |
| [`variant_group_object`](functions/json.md#variant_group_object) | Collects keys and values into an object |
| [`variant_to_parquet_variant`](functions/json.md#variant_to_parquet_variant) | The value in the Variant encoding of Parquet |

## Geometry functions

| Function | Description |
|---|---|
| [`st_geomfromwkb`](functions/geometry.md#st_geomfromwkb) | Reads WKB |
| [`st_geomfromtext`](functions/geometry.md#st_geomfromtext) | Reads Well-Known Text |
| [`st_geomfromgeojson`](functions/geometry.md#st_geomfromgeojson) | Reads a GeoJSON geometry object |
| [`st_point`](functions/geometry.md#st_point) | A point |
| [`st_makeenvelope`](functions/geometry.md#st_makeenvelope) | A rectangle |
| [`st_astext`](functions/geometry.md#st_astext), [`st_aswkt`](functions/geometry.md#st_astext) | Writes Well-Known Text |
| [`st_aswkb`](functions/geometry.md#st_aswkb), [`st_asbinary`](functions/geometry.md#st_aswkb) | Writes WKB |
| [`st_asgeojson`](functions/geometry.md#st_asgeojson) | Writes a GeoJSON geometry object |
| [`st_geometrytype`](functions/geometry.md#st_geometrytype) | Kind of geometry |
| [`st_x`](functions/geometry.md#coordinates) | X coordinate of a point |
| [`st_y`](functions/geometry.md#coordinates) | Y coordinate of a point |
| [`st_z`](functions/geometry.md#coordinates), [`st_m`](functions/geometry.md#coordinates) | Z and M coordinate of a point |
| [`st_xmin`](functions/geometry.md#coordinates), [`st_ymin`](functions/geometry.md#coordinates), [`st_zmin`](functions/geometry.md#coordinates), [`st_mmin`](functions/geometry.md#coordinates) | Least coordinate |
| [`st_xmax`](functions/geometry.md#coordinates), [`st_ymax`](functions/geometry.md#coordinates), [`st_zmax`](functions/geometry.md#coordinates), [`st_mmax`](functions/geometry.md#coordinates) | Greatest coordinate |
| [`st_intersects_extent`](functions/geometry.md#st_intersects_extent) | Whether the bounding boxes intersect |
| [`st_intersects`](functions/geometry.md#st_intersects) | Whether the geometries have a place in common, boundaries included |
| [`st_contains`](functions/geometry.md#st_contains) | Whether no place of `b` is outside `a`, and one is inside both |
| [`st_within`](functions/geometry.md#st_within) | `st_contains(b, a)` |
| [`st_dwithin`](functions/geometry.md#st_dwithin) | Whether the shortest distance between the geometries is `distance` or less |
| [`st_crs`](functions/geometry.md#st_crs) | Coordinate reference system of the type, or `NULL` |
| [`st_setcrs`](functions/geometry.md#st_setcrs) | Sets the coordinate reference system without transforming coordinates |

## Conditional, session and other functions

| Function | Description |
|---|---|
| [`coalesce`](functions/utility.md#coalesce) | The first argument that isn't `NULL` |
| [`ifnull`](functions/utility.md#ifnull), [`nvl`](functions/utility.md#ifnull) | `coalesce` with two arguments |
| [`nullif`](functions/utility.md#nullif) | `NULL` if both are equal, else `value` |
| [`if`](functions/utility.md#if), [`iff`](functions/utility.md#if) | `then` if the condition is true, else `else`, also for a condition that is `NULL` |
| [`try`](functions/utility.md#try) | `NULL` if the expression fails for a row |
| [`error`](functions/utility.md#error) | Makes the query fail with a message when it is evaluated, for instance in a `CASE` |
| [`assert_true`](functions/utility.md#assert_true) | Makes the query fail if the condition isn't true, else returns `NULL` |
| [`alias`](functions/utility.md#alias) | Name of the column that the expression makes: its alias, the column's own name, or the expression as text |
| [`typeof`](functions/utility.md#typeof) | Name of the type of an expression |
| [`try_cast`](functions/utility.md#try_cast) | Like `CAST`, but `NULL` if the value can't be converted |
| [`cast_to_type`](functions/utility.md#cast_to_type) | `value` as the type of `other`, whose value doesn't matter |
| [`replace_type`](functions/utility.md#replace_type) | `value` with each part that has the type of `old` cast to the type of `new`, also inside lists, structs, maps and unions |
| [`constant_or_null`](functions/utility.md#constant_or_null) | `value`, or `NULL` if any of the others is `NULL` |
| [`uuid`](functions/utility.md#uuid), [`gen_random_uuid`](functions/utility.md#uuid), [`uuidv4`](functions/utility.md#uuid) | A random UUID (version 4), drawn for each row |
| [`uuidv7`](functions/utility.md#uuidv7) | A UUID of version 7, which starts with the time of the query and so sorts by it |
| [`uuid_extract_version`](functions/utility.md#uuid_extract_version) | The version of a UUID |
| [`uuid_extract_timestamp`](functions/utility.md#uuid_extract_timestamp) | The time in a UUID of version 7 |
| [`getvariable`](functions/utility.md#getvariable) | Value of a variable that `SET VARIABLE` has set, or `NULL` |
| [`current_setting`](functions/utility.md#current_setting) | Value of a setting |
| [`current_database`](functions/utility.md#current_database) | Name of the current catalog |
| [`current_schema`](functions/utility.md#current_schema) | Name of the current schema, as set by `USE`, `main` if none is set |
| [`nextval`](functions/utility.md#nextval) | Advances a sequence and returns its next value |
| [`currval`](functions/utility.md#currval) | The value that `nextval` returned last |
| [`version`](functions/utility.md#version) | Version of iceblood and the commit it was built from |
| [`hasToken`](functions/utility.md#full-text-search) | Whether the text has the token |
| [`hasAllTokens`](functions/utility.md#full-text-search) | Whether it has all tokens of the query |
| [`hasAnyTokens`](functions/utility.md#full-text-search) | Whether it has any token of the query |
| [`hasPhrase`](functions/utility.md#full-text-search) | Whether it has the tokens in that order, side by side |
| [`hasTokenPrefix`](functions/utility.md#full-text-search) | Whether a token starts with the prefix |
| [`hasTokenFuzzy`](functions/utility.md#full-text-search) | Whether a token is within an edit distance |
| [`bm25`](functions/utility.md#full-text-search) | BM25 score of the row |
| [`bm25f`](functions/utility.md#full-text-search) | BM25F score over several columns |
