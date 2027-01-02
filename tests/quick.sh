#!/bin/bash
# quick.sh ICEBLOOD: the random checks that need nothing but the binary, with fixed seeds, one for each core.
# The slowest are first, so that none of them runs alone at the end.
b=$(realpath "${1:-./iceblood}"); cd "$(dirname "$0")" || exit 2
export ICEBLOOD_TESTS=$(mktemp -d "${TMPDIR:-/tmp}/iceblood-quick-XXXXXX") B=$b
for m in mk text_mk late_mk deletes_mk; do python3 sql-compare/$m.py || exit 2; done
one(){ s=$SECONDS; o=$ICEBLOOD_TESTS/$(basename $1).$3.out; if python3 $1 "$B" $2 > "$o" 2>&1; then r=ok; else r=FAILED; fi
echo "$r $1 $2, $((SECONDS-s)) s: $(tail -1 "$o" | cut -c1-150)"; [ $r = ok ] || { grep -E '^(BAD|FAIL)' "$o" | head -10 | cut -c1-600; echo ...; tail -20 "$o" | cut -c1-600; false; }; }
export -f one
# By itself, as it uses all cores for its few seconds.
one rewrites/rewrites.py ""; first=$?
# This one measures memory, which others would take.
one server/crowded.py "" || first=1
one server/keeps.py "" || first=1
one server/shared_cache_limit.py "" || first=1
xargs -P"$(getconf _NPROCESSORS_ONLN)" -I{} bash -c 'set -- {}; one $1 "${*:2}" $2' <<X && [ $first = 0 ] && echo "all passed" || { echo "some failed; their output is in $ICEBLOOD_TESTS"; exit 1; }
remote/trips.py
server/descriptor_table.py
server/crashed.py
server/query_limits.py
plain-parquet/closed_pipe.py
server/full.py
server/shared_pages.py
server/held_texts.py 1 24
server/overlaps.py
server/states.py 12 12 4 6
server/states.py --folder 2 6 4 6
server/defaults_race.py 1 3
server/defaults_race.py 2 3
sql-compare/words.py
sql-compare/useful_rows.py 1 150
sql-compare/iceberg_functions.py
sql-compare/every_type.py
sql-compare/logs.py
sql-compare/fuzz.py 1 600
sql-compare/distinct_counts.py 1 300
sql-compare/uneven.py 1 60
sql-compare/top_texts.py 1 15
sql-compare/top_ints.py 1 15
sql-compare/text_ends.py 1 6
sql-compare/dict_groups.py 1 10
sql-compare/pair_keys.py 1 15
sql-compare/narrow_parts.py 1 3
sql-compare/repeated_rows.py 1 40
sql-compare/held_phrases.py 1 6
sql-compare/equal_names.py 1 1500
security/places.py
security/lockdown.py
logic/suite.py
sql-compare/layouts.py 1 6
sql-compare/settings.py 2 2
shell/check.py
extensions/check.py
row-sources/check.py --quick
logic/selftest.py
notebook/check.py
mcp/check.py
mcp/oauth.py
server/auth.py
attach-server/run.py
attach-server/shapes.py
attach-server/writes.py
adbc-attach/attach.py --quick
adbc-attach/typed.py 3 400
server/flight.py
server/three_ways.py 1 2
server/access.py
server/same_without_rights.py 1 15
server/hidden_tables.py
mcp/hostile.py 1 12 6
ducklake/compare.py --rounds 6
ducklake/codecs.py
ducklake/encrypted.py 1 15
ducklake/crashes.py
ducklake/hostile.py
ducklake/writes.py 1 25
ducklake/writes.py 3 25 --mixed
ducklake/writers.py 1 10
ducklake/transactions.py
ducklake/races.py
mcp/pipe.py 1 8 2
pgwire/run.py
pgwire/differential.py
pgwire/drivers.py
server/streamed.py 1 15
server/uploads.py
server/numbered.py
server/wakeups.py 400
python/check.py
security/files.py
plain-parquet/large_pages.py
plain-parquet/null_columns.py 1 40
plain-parquet/not_equal_pruning.py
plain-parquet/mixed_sources.py 1 12
plain-parquet/pieces.py 1 8
plain-parquet/replaced_files.py 1 80
plain-parquet/open_files.py 1 2
plain-parquet/file_bounds.py 1 200
plain-parquet/footers.py 1 4
plain-parquet/symlinks.py 1 5
plain-parquet/symlink_mix.py 1 100
sql-compare/csv_pruned.py 1 25
sql-compare/xlsx_files.py 1 12
sql-compare/xlsx_random.py 1 150
sql-compare/xml_files.py 1 15
sql-compare/xml_random.py 1 300
sql-compare/sets.py 1 150
sql-compare/multi_table_eq_joins.py 1 100
sql-compare/roll.py 1 100
sql-compare/leftg.py 2 100
sql-compare/anymatch.py 1 150
sql-compare/fulltop.py 1 150
sql-compare/toprank.py 1 150
sql-compare/sliding.py 1 80
sql-compare/plain_keys.py 1 100
sql-compare/window_limit.py 1 80
sql-compare/windows.py 1 100
sql-compare/frames.py 1 100
sql-compare/edge_shapes.py 1 3000
sql-compare/window_keys.py 1 100
sql-compare/wanted_partitions.py 1 40
sql-compare/stacked_windows.py 1 40
sql-compare/laid_windows.py 1 40
sql-compare/split_windows.py 1 8
sql-compare/branches.py 1 150
sql-compare/distinct_recursion.py 1 200
sql-compare/wholes.py 1 150
sql-compare/joined_totals.py 1 200
sql-compare/late_texts.py 1 300
sql-compare/recursion.py 1 200
sql-compare/recursive_joins.py 1 200
sql-compare/recursive_steps.py 1 200
sql-compare/recursive_readers.py 1 200
sql-compare/outer_ctes.py 1 200
sql-compare/nested_recursion.py 1 200
sql-compare/twins.py 1 150
sql-compare/alike_joins.py 1 100
sql-compare/empty_unions.py 1 200
sql-compare/passed_bounds.py 1 150
sql-compare/regrouped.py 1 200
sql-compare/two_exists.py 1 200
sql-compare/one_scan.py 1 150
sql-compare/unique_keys.py 1 100
sql-compare/hashed_joins.py 1 20
sql-compare/uuid_tables.py 1 40
sql-compare/uuid_casts.py 1
sql-compare/word_joins.py 1 24
sql-compare/nearly_whole.py 1 150
sql-compare/repeated.py 1 200
sql-compare/fuse.py 1 150
sql-compare/groups_fused.py 1 60
sql-compare/mark_screen.py 1 80
sql-compare/spilled_groups.py 1 60
sql-compare/spilled_lists.py 1 20
sql-compare/unnest_shapes.py 1 8
sql-compare/unnest_joins.py 1 60
sql-compare/repeated_args.py 1 150
sql-compare/file_mix.py 1 300
sql-compare/in_line.py 2 60
sql-compare/struct_keys.py 1 200
sql-compare/inequality_joins.py 1 100
sql-compare/few_spans.py 1 60
sql-compare/cte_tags.py 1 200
sql-compare/code_mix.py 1 150
sql-compare/star_joins.py 1 300
sql-compare/code_runs.py 1 60
sql-compare/rare_tops.py 1 12 600000
sql-compare/run_rows.py 1 150
sql-compare/shared_unnests.py 2 20 200000
sql-compare/text_extremes.py 1 100
sql-compare/ranked_texts.py 1 40
sql-compare/by_several.py 1 60
sql-compare/huge_partitions.py 1 30
sql-compare/window_carries.py 1 8
sql-compare/shared_starts.py 1 12
sql-compare/spilled_keys.py 1 15
sql-compare/range_ends.py 1 100
sql-compare/month_frames.py 1 80
sql-compare/kept_values.py 1 60
sql-compare/computed_prefixes.py 1 60
sql-compare/whole_quantiles.py 1 100
sql-compare/counted_quantiles.py 1 60
sql-compare/sorted_builds.py 6 40
sql-compare/ceded_texts.py 1 60
sql-compare/quantile_digits.py 1 80
sql-compare/near_shares.py 1 60
sql-compare/rows_counted.py 1 100
sql-compare/few_valid.py 1 100
sql-compare/delta_pages.py 1 100
page-cache/kept_deltas.py 1 40
sql-compare/lists_apart.py 1 100
nested/short_lists.py 1 150
nested/struct_keys.py 1 200
sql-compare/linear_sums.py 1 100
sql-compare/sum_joins.py 1 120
sql-compare/stored_rows.py 5 4
sql-compare/early_unnest.py 1 100
sql-compare/early_ranges.py 1 100
sql-compare/early_distinct.py 1 20
sql-compare/lateral_limits.py 1 100
sql-compare/fewer_keys.py 1 100
sql-compare/determined.py 2 150
sql-compare/made_texts.py 1 200
sql-compare/made_arguments.py 1 200
sql-compare/called_texts.py 1 100
sql-compare/latest.py 1 100
sql-compare/approx_counts.py 1 60
sql-compare/any_texts.py 1 100
sql-compare/far_keys.py 1 100
sql-compare/far_join_keys.py 1 1000
sql-compare/bignum.py 1 1000
types/large_enums.py 1
sql-compare/id_keys.py 1 80
sql-compare/deleted_limits.py 11 200
sql-compare/groupings_joined.py 31 700
sql-compare/in_nulls.py 1 300
sql-compare/hashes.py 1 100
sql-compare/text_bars.py 1 100
sql-compare/view_plans.py
sql-compare/made_extremes.py 1 100
sql-compare/gaps.py 1 100
sql-compare/witness.py 1 100
sql-compare/pair_texts.py 1 80
sql-compare/extremes.py 1 60
sql-compare/most_texts.py 5 40
sql-compare/tied_texts.py 11 12
sql-compare/large_lists.py 5 40
sql-compare/kept_sides.py 1 100
sql-compare/either_keys.py 1 100
sql-compare/dimensions.py 1 150
sql-compare/planning.py 1
sql-compare/turned.py 1 100
sql-compare/best_groups.py 1 100
sql-compare/heavy_keys.py 1 12 2200000
sql-compare/heavy_buckets.py 1 12 2200000
sql-compare/complete_groups.py 1 100
sql-compare/stray_rows.py 1 30
sql-compare/nested_complete.py 1 60
sql-compare/listed_once.py 1 100
sql-compare/sorted_groups.py 1 150
sql-compare/shared_groups.py 1 12
sql-compare/wide_order.py 1 40
sql-compare/wide_rows.py 1 4
sql-compare/ordered_texts.py 1 25
sql-compare/left_out.py 1 150
sql-compare/totals.py 5 200
sql-compare/pivoted.py 1 80
scan-random/extremes.py 1 60
sql-compare/unused_joins.py 1 200
sql-compare/joins.py 1 400
sql-compare/outer.py 1 200
syntax/queries.py 1 400
syntax/samples.py
syntax/session.py
syntax/dynamic.py 1 20
syntax/do_blocks.py 1 20
syntax/lambda_syntax.py
syntax/macro_names.py 1 40
syntax/macro_lambdas.py 1 30
syntax/expressions.py
syntax/collate.py 1 300
zones/clocks.py 1 100
zones/session.py 1 25
zones/date_sub.py
syntax/frames.py 1 200
syntax/frames.py 2 60 3000
sql-compare/unions.py 1 200
sql-compare/ordered_unions.py 1 100
sql-compare/sides_fused.py 1 100
sql-compare/sides.py 1 100
sql-compare/empties.py 1 150
sql-compare/empty_runs.py 1 100
sql-compare/range_joins.py 1 100
sql-compare/computed_keys.py 1 100
sql-compare/shared_keys.py 1 80
sql-compare/some_groups.py 1 60
sql-compare/first_joined.py 1 100
sql-compare/leading_keys.py 1 100
sql-compare/in_values.py 1 300
expressions/ranges.py 1 300
sql-compare/apart.py 1 100
sql-compare/scattered.py 1 100
sql-compare/asof.py 1 200
sql-compare/chains.py 1 12
sql-compare/positional.py 1 150
sql-compare/texts.py 1 150
sql-compare/new_texts.py 1 100
sql-compare/held_texts.py 1 60
sql-compare/unread_texts.py 1 120
sql-compare/carried_texts.py 1 1
sql-compare/groups_of_groups.py 1 6
sql-compare/near_unique.py 1 30
sql-compare/seen.py 1 100
sql-compare/unnests.py 1 100
sql-compare/long_lists.py 1 40
sql-compare/real_keys.py 1 100
sql-compare/truths.py 1 100
sql-compare/argmax.py 1 120
sql-compare/extracts.py 1 120
sql-compare/firstgroups.py 1 150
sql-compare/late_cmp.py 1 60
sql-compare/rounding.py 1 200
sql-compare/text_cmp.py 1 300
sql-compare/parts_cmp.py 1 300
sql-compare/deletes_cmp.py 1 300
sql-compare/repeats.py 1 150
sql-compare/kept_builds.py 1 150
sql-compare/relisted.py 1 100
oracles/check.py 1 12
reals/check.py 1 60
reals/signed_zero.py 1 40
functions/column_parts.py 1 12
functions/copy_arrow.py 1 24
functions/type_pairs.py 10
functions/in_between.py 3 300
functions/nested_calls.py 1 1000
functions/remap_struct.py 1 300
functions/nested_text.py 1 300
functions/geometry_nan.py 1 100
functions/geoparquet.py 1 60
functions/geo_boxes.py 1 5
functions/small_differences.py 1
functions/variant_hash_json_rowid.py 1 200
types/fixed_lists.py 1 10
types/nested_mix.py 2 100
match/compare.py 1 1500
writes/dml_random.py 1 350
writes/dml_random.py 2 350
writes/writers_race.py 20
writes/writers_random.py 1
writes/writers_random.py 2
writes/by_type.py
writes/constraints_random.py 1
writes/trigger_chains.py 1 12
writes/merge_sources.py 1 100
functions/csv_parts.py 1 20
writes/text_order.py 1 12
writes/text_order.py 1 4 first
sql-compare/unordered_deep.py 1 150
sql-compare/frozen_groups.py 1 25
sql-compare/nearly_sorted.py 4 8
sql-compare/fixed_keys.py 6 30
sql-compare/filtered_joins.py 1 200
sql-compare/fixed_keys.py 61 150 --fused
sql-compare/type_ends.py 1 200
sql-compare/outer_chains.py 1 500
sql-compare/unnest_filters.py 1 200
writes/constraints_random.py 2
writes/generated_random.py 1
writes/generated_random.py 2
writes/turns_random.py 1 400
writes/turns_random.py 5 400
writes/view_names.py 1
writes/sequences_race.py --rounds 12
writes/renames.py 1 6
writes/stopped_drops.py 2
writes/partition_paths.py --rounds 60
writes/writes_within.py 1 60
range-joins/wide_limits.py 3 40
writes/triggers_random.py 1 20
writes/union_order.py 8 150
remote/dead_files.py --rows 300000
remote/unlisted.py
parquet-decoding/alp.py
scan-random/no_nulls.py 1 150
scan-random/proven_texts.py 1 150
scan-random/plainly.py 1 150
scan-random/few_groups.py 7 25
scan-random/dictionaries.py 1 60
scan-random/text_lists.py 1 150
history/past.py
history/metadata.py
history/listed_counts.py
history/branches.py 1 30
history/changes.py 1 30
history/schema_changes.py 1 6 30
fts/twins.py 1 20
writes/overwrites.py 1 8
writes/small_copies.py 1 6
writes/waiting_texts.py 1 12
writes/incremental_queries.py 10000 5
X
