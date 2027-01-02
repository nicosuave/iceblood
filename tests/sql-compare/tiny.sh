#!/bin/sh
# tiny.sh OUT: builds iceblood from the working tree with small limits, so that small tables take the ways of large ones.
set -e
out=$(realpath "$1"); cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"; tree=$(mktemp -d)
trap 'git worktree remove --force "$tree"' EXIT
git worktree add -q --detach "$tree" HEAD
for f in $(git diff --name-only --diff-filter=d HEAD; git ls-files -o --exclude-standard pkg); do mkdir -p "$tree/$(dirname $f)"; cp $f "$tree/$f"; done
cd "$tree"
sed -i 's/^\(priv const LOCAL_GROUPS: u64 = \).*/\164/; s/^\(priv const MIN_BARE_CHECK: u64 = \).*/\116/; s/^\(priv const LOCAL_TEXTS: u64 = \).*/\132/; s/^\(priv const MIN_LOCAL_TEXTS: u64 = \).*/\18/; s/^\(priv const LOOSE_ROWS: u64 = \).*/\13000/; s/^\(priv const NARROW_PARTS: u64 = \).*/\10/; s/^\(priv const NARROW_BYTES: u64 = \).*/\10/' pkg/exec/worker.blood
sed -i 's/^\(priv const LEAST_COUNTED_ROWS: u64 = \).*/\1100/' pkg/engine/sets_counted.blood
sed -i 's/^\(priv const LEFT_APART: u64 = \).*/\1200/' pkg/exec/pieces.blood
sed -i 's/^\(priv const RECENT_KEYS: u64 = \).*/\132/; s/^\(priv const DENSE_TRIED: u64 = \).*/\164/' pkg/exec/groups.blood
sed -i 's/^\(priv const SPLIT_GROUPS: u64 = \).*/\164/; s/^\(priv const PIECE_GROUPS: u64 = \).*/\164/; s/^\(priv const WIDE_PIECES_FROM: u64 = \).*/\1256/; s/^\(priv const COPIED: u64 = \).*/\1128/' pkg/exec/merge.blood
sed -i 's/^\(priv const SPLIT_PAIRS: u64 = \).*/\164/' pkg/exec/merge.blood
sed -i 's/^\(priv const WINNER_ROWS: u64 = \).*/\164/' pkg/exec/winners.blood
sed -i 's/^\(priv const LEAST_STRETCH: u64 = \).*/\14/' pkg/exec/merge.blood
sed -i 's/^\(priv const PARTITION_PAIRS: u64 = \).*/\164/; s/^\(priv const FEW_GROUPS: u64 = \).*/\12/' pkg/exec/pair_split.blood
sed -i 's/^\(priv const HEAVY_PAIRS: u64 = \).*/\1200/; s/^\(priv const SHARED_PAIRS: u64 = \).*/\1300/; s/^\(priv const SCANNED_TEXTS: u64 = \).*/\164/; s|shared.cx.disk.memory / shared.cx.workers / 16|0|' pkg/exec/worker.blood
sed -i 's/^\(priv const UNIQUE_FROM: u64 = \).*/\164/; s/^\(priv const PROBE_SAMPLE: u64 = \).*/\12/; s/^\(priv const NEAR_TRIED: u64 = \).*/\1256/' pkg/exec/state.blood
sed -i 's/^\(priv const WIDE_BUILD: u64 = \).*/\1100/; s/^\(priv const HASHED: u64 = \).*/\1256/' pkg/exec/build.blood
sed -i 's/^\(priv const NEAR_SLOTS: u64 = \).*/\13/; s/^\(priv const LEAST_BUILT: u64 = \).*/\116/' pkg/exec/hash_build.blood
sed -i 's/^\(priv const RANK_WORDS: u64 = \).*/\12/; s/^\(priv const NEAR_DIRECT: u64 = \).*/\164/' pkg/exec/ranks.blood
sed -i 's/^\(priv const GRID_WORDS: u64 = \).*/\164/; s/^\(priv const GRID_MOST: u64 = \).*/\1512/; s/^\(priv const GRID_GROUPS: u64 = \).*/\1300/; s/^\(pub const GRID_ROOM: u64 = \).*/\10/; s/^\(priv const GRID_FREE: u64 = \).*/\14/; s/g.rows \* GRID_EARNED/g.rows \/ 128/; s/ \/ GRID_EARNED + 1/ * 128 + 1/' pkg/exec/grids.blood
sed -i 's/^\(priv const STEADY_ROWS: i64 = \).*/\164/' pkg/exec/steady.blood
sed -i 's/^\(priv const FEW_KEYS: u64 = \).*/\18/; s/^\(priv const SKETCHED_KEYS: u32 = \).*/\11/; s/^\(priv const LEAST_EXPECTED: f64 = \).*/\11.0/' pkg/exec/texts.blood
sed -i 's/^\(priv const STRING_ROOM: u64 = \).*/\14096/; s/^\(priv const BLOCK_ROWS: u64 = \).*/\164/; s/^\(priv const LEAST_SHARE: u64 = \).*/\14/; s/^\(priv const FLUSH_ROWS: u64 = \).*/\1256/; s/^\(priv const SPARSE_SPAN: u64 = \).*/\11/; s/^\(priv const SPARSE_LEAST: u64 = \).*/\18/' pkg/exec/spill.blood
sed -i 's/^\(priv const PACK: u64 = \).*/\1512/; s/^\(priv const PACK_LEAST: u64 = \).*/\164/' pkg/exec/packed_texts.blood
sed -i 's/^\(priv const SPLIT_ROWS: u64 = \).*/\1128/' pkg/exec/sort.blood
sed -i 's/^\(priv const WIDE_SAMPLED: u64 = \).*/\12/' pkg/exec/wide_order.blood
sed -i 's/^\(priv const FEW_TEXTS: u64 = \).*/\14/; s/^\(priv const MOST_STEPS: u64 = \).*/\13/' pkg/exec/text_order.blood
sed -i 's/^\(priv const RANKED: u64 = \).*/\164/; s/^\(priv const FEW_CODED: u64 = \).*/\11/' pkg/exec/sort.blood
sed -i 's/^\(priv const SHARED_KEY: u64 = \).*/\1300/' pkg/exec/ordered_builds.blood
sed -i 's/^\(priv const CLUSTER_ROWS: u64 = \).*/\164/; s/^\(priv const CLUSTER_FROM: u64 = \).*/\1128/' pkg/exec/cluster.blood
sed -i 's/^\(priv const LEAST_PAGE: u64 = \).*/\14/; s/^\(priv const LEDGER_PAGES: u64 = \).*/\164/' pkg/exec/ledger.blood
sed -i 's/^\(priv const DIRECT_PROBE: u64 = \).*/\164/; s/^\(priv const DIRECT_MIN_RANGE: u64 = \).*/\116/; s/^\(priv const DIRECT_MIN_ROWS: u64 = \).*/\164/; s/^\(priv const DIRECT_DENSITY_DEN: u64 = \).*/\164/; s/^\(priv const DIRECT_ROWS_NUM: u64 = \).*/\1100/; s/^\(priv const DIRECT_MISS_CHECK: u64 = \).*/\1128/' pkg/exec/direct_counts.blood
sed -i 's/^\(priv const LEAST_PART: u64 = \).*/\164/; s/^\(priv const REST_GROUPS: u64 = \).*/\1128/; s/^\(priv const MOST_WAITING: u64 = \).*/\12/' pkg/exec/complete.blood
sed -i 's/^\(priv const SEEN: u64 = \).*/\164/; s/^\(priv const SEEN_SHIFT: u64 = \).*/\158/; s/^\(priv const SEEN_TRIED: u64 = \).*/\164/; s/^\(priv const SEEN_PAUSE: u64 = \).*/\12/; s/^\(priv const SEEN_KEPT: i64 = \).*/\13000/' pkg/exec/seen.blood
sed -i 's/^\(priv const SAMPLED_DICT: u64 = \).*/\164/; s/^\(priv const ENOUGH: u64 = \).*/\14/' pkg/parquet/new_texts.blood
sed -i 's/^\(priv const LONG_DICT: u64 = \).*/\18/' pkg/parquet/cursor.blood
sed -i 's/^\(priv const COPIED_TEXTS: u64 = \).*/\164/; s/^\(priv const CEDED_BYTES: u64 = \).*/\1200000/' pkg/scan/exec.blood
sed -i 's/^\(priv const FARTHEST: i64 = \).*/\14/' pkg/exec/window_ranges.blood
sed -i 's/^\(priv const STRETCH_ROWS: u64 = \).*/\164/' pkg/exec/window.blood
sed -i 's/^\(priv const SHORT_PIECE: u64 = \).*/\116/' pkg/exec/frame_values.blood
sed -i 's/^\(priv const JUMP: u64 = \).*/\12/' pkg/exec/frame_distinct.blood
sed -i 's/^\(priv const PICKED: u64 = \).*/\116/; s/^\(priv const NEAR_ROWS: u64 = \).*/\14096/; s/^\(priv const ROUND: u64 = \).*/\165536/' pkg/exec/window_rows.blood
sed -i 's/^\(priv const FEW_WORDS: u64 = \).*/\18/; s/^\(priv const DIGIT: u64 = \).*/\14/; s/^\(priv const SHORT_DIGIT: u64 = \).*/\13/' pkg/exec/word_order.blood
sed -i 's/^\(priv const SHARED_FRAME: i64 = \).*/\1200/' pkg/exec/sliding.blood
sed -i 's/^\(priv const KEPT_ELEMENTS: u64 = \).*/\1300/' pkg/exec/unnest_seen.blood
sed -i 's/^\(priv const SPREAD_CHECK: u64 = \).*/\1128/' pkg/exec/unnest.blood
sed -i 's/^\(priv const APART_ROWS: f64 = \).*/\10.0/' pkg/engine/sets_apart.blood
sed -i 's/^\(priv const WORTH_MATCHING: f64 = \).*/\10.0/' pkg/engine/matched.blood
sed -i 's/, 16), 28) }/, 4), 8) }/' pkg/exec/index.blood
sed -i 's/^\(priv const UNITE_ALONE: u64 = \).*/\12/; s/^\(priv const SHARE: u64 = \).*/\18/; s/^\(priv const LINED_BYTES: u64 = \).*/\164/; s/^\(priv const LINED_ENDS: u64 = \).*/\116/; s/^\(priv const SETTLED_ENDS: u64 = \).*/\18/; s/^\(priv const STRETCH_OF_NEW: u64 = \).*/\15/; s/^\(priv const BY_SHARE: u64 = \).*/\1100/' pkg/parquet/unite.blood
sed -i 's/^\(priv const SURE: u64 = \).*/\14/; s/^\(priv const KNOWN_PART: u64 = \).*/\12/; s/^\(priv const RECENT_TEXTS: u64 = \).*/\116/; s/^\(priv const STRETCHED_FROM: u64 = \).*/\164/' pkg/parquet/strings.blood
sed -i 's/^\(priv const LONG_DICT: u64 = \).*/\12/' pkg/parquet/cursor.blood
sed -i 's/^\(priv const HASHED_TEXTS: u64 = \).*/\164/' pkg/exec/sieve.blood
sed -i 's/^\(priv const MAX_LISTED: u64 = \).*/\116/; s/^\(priv const LOOKED: u64 = \).*/\1512/' pkg/exec/table.blood
sed -i 's/^\(priv const SPARSE_WORDS: u64 = \).*/\164/' pkg/engine/region.blood
sed -i 's/^\(priv const BIG_SCAN: f64 = \).*/\11000.0/; s/^\(priv const MOST_TEXTS: u64 = \).*/\150/' pkg/engine/region.blood
sed -i 's/^\(priv const MOST_BOUND_ROWS: u64 = \).*/\1100/' pkg/engine/region.blood
sed -i 's/^\(priv const NARROW_ROWS: f64 = \).*/\1100.0/' pkg/engine/turned.blood
sed -i 's/^\(priv const JUDGED: u64 = \).*/\1500/' pkg/scan/sieve.blood
sed -i 's/^\(priv const SCREEN_ROWS: u64 = \).*/\11000/' pkg/scan/exec.blood
sed -i 's/^\(priv const LEAST_RUN_NS: u64 = \).*/\10/' pkg/scan/relay.blood
sed -i 's/^\(priv const SETUP_PARTS: u64 = \).*/\10/' pkg/scan/relay.blood
sed -i 's/^\(priv const LEAST_PIECE: u64 = \).*/\12048/; s/^\(priv const LEAST_OF_FEW: u64 = \).*/\12048/' pkg/scan/sched.blood
sed -i 's/^\(priv const MIN_TIMED_PAGE: u64 = \).*/\10/' pkg/parquet/cursor.blood
sed -i 's/^\(priv const SLOTS: u64 = \).*/\12048/' pkg/pages/pages.blood
sed -i 's/^\(priv const SMALL: f64 = \).*/\1100.0/' pkg/engine/lower.blood
sed -i 's/^\(priv const RESCAN: f64 = \).*/\10.0/; s/^\(priv const PLACES_WORTH: f64 = \).*/\10.0/; s/^\(priv const TIED: f64 = \).*/\11000000.0/; s/ttfb_ns.to_f64() + RESCAN/ttfb_ns.to_f64() * RESCAN/' pkg/engine/joined_winners.blood
sed -i 's/^\(priv const LEADER_ROWS: f64 = \).*/\11.5/; s/^\(priv const SAMPLED_ROWS: u64 = \).*/\164/; s/^\(priv const WORTH_SAMPLING: f64 = \).*/\10.0/; s/^\(priv const LIGHT_[A-Z]*: f64 = \).*/\10.0/' pkg/engine/leaders.blood
sed -i 's/^\(priv const LAZY_PART: u64 = \).*/\11/; s/^\(priv const LEAST_NEAR: u64 = \).*/\14/; s/^\(priv const LEAST_THINNED: u64 = \).*/\18/' pkg/exec/best_groups.blood
sed -i 's/^\(priv const COUNT_BITS: u64 = \).*/\16/; s/^\(priv const MIN_COUNT_BITS: u64 = \).*/\16/; s/^\(priv const FULL: u64 = \).*/\115/; s/^\(priv const STRINGS_LEFT: u64 = \).*/\11/; s/^\(priv const STOCKED_GROUPS: u64 = \).*/\11/; s/^\(priv const STRETCH_GROUPS: u64 = \).*/\1100/; s/^\(priv const STOCK_HIST: u64 = \).*/\116/; s/^\(priv const SHARE_LEADERS: u64 = \).*/\14/; s/^\(priv const INT_BOUNDED_GROUPS: u64 = \).*/\164/; s/^\(priv const COLLATERAL_CAP: u64 = \).*/\18/' pkg/exec/count_bins.blood
sed -i 's/^\(priv const TRIED_ROWS: u64 = \).*/\1256/' pkg/exec/bars.blood
sed -i 's/^\(priv const THIN_ROWS: u64 = \).*/\164/; s/^\(priv const PART_BITS: u64 = \).*/\12/' pkg/exec/leading.blood
sed -i 's/^\(priv const PIECE_ROWS: u64 = \).*/\18/; s/^\(priv const COUNTED_ROWS: u64 = \).*/\164/; s/^\(priv const LEAST_COUNTED: u64 = \).*/\12/' pkg/exec/leading_groups.blood
sed -i 's/^\(priv const MIN_ROWS: u64 = \).*/\164/; s/^\(priv const PREFIX: u64 = \).*/\14/' pkg/engine/window_limit.blood
sed -i 's/^\(priv const MIN_WANTED_ROWS: f64 = \).*/\164.0/; s/^\(priv const MAX_EST_PART_SHARE: f64 = \).*/\10.85/; s/^\(priv const MAX_REAL_PART_SHARE: f64 = \).*/\10.75/; s/^\(priv const MAX_SEMI_PART_SHARE: f64 = \).*/\10.75/; s/^\(priv const MIN_SAMPLE_ROWS: f64 = \).*/\164.0/; s/^\(priv const SEMI_OVERSHOOT: f64 = \).*/\11.5/' pkg/engine/wanted_partitions.blood
sed -i 's/^\(priv const TOTALS_KEYED_MIN: f64 = \).*/\164.0/' pkg/engine/joined_totals.blood
sed -i 's/^\(priv const FEW: u64 = \).*/\11/; s/^\(priv const SHORT: u64 = \).*/\14/' pkg/exec/witness.blood
sed -i 's/^\(priv const MANY_WANTED: u64 = \).*/\12/; s/^\(priv const CUTOFF_BLOCK: u64 = \).*/\13/; s/^\(priv const CUTOFF_BUCKET: u64 = \).*/\11/' pkg/exec/cutoff.blood
sed -i 's/^\(priv const LOOKED_AT: u64 = \).*/\164/; s/^\(priv const COUNTED_KEYS: u64 = \).*/\18/; s/^\(priv const LOW_BITS: u64 = \).*/\12/; s/^\(priv const KEYS_A_ROW: u64 = \).*/\1512/; s/^\(priv const RADIX_LEAST: u64 = \).*/\14/' pkg/exec/counted.blood
sed -i 's/^\(priv const MANY_GROUPS: f64 = \).*/\112.0/; s/^\(priv const QUICK_TABLE: f64 = \).*/\1100.0/' pkg/engine/together.blood
sed -i 's/^\(priv const MAX_PAIRS: u64 = \).*/\164/' pkg/exec/worker.blood
sed -i 's/^\(priv const LEAST_SPAN: u64 = \).*/\12/; s/^\(priv const SPAN_BITS: u64 = \).*/\11/' pkg/exec/spans.blood
sed -i 's/^\(priv const SORTED_BUILD: u64 = \).*/\1100/' pkg/engine/lower.blood
sed -i 's/^\(priv const MIN_SLIDE: u64 = \).*/\164/' pkg/exec/groups.blood
sed -i 's/^\(priv const HANDED: u64 = \).*/\164/; s/^\(priv const HANDED_LEAST: u64 = \).*/\116/; s/^\(priv const HANDED_MOST: u64 = \).*/\1512/; s/^\(priv const PAIRS_A_GROUP: u64 = \).*/\12/' pkg/exec/distinct.blood
sed -i 's/^\(priv const LEAST_SHARED: u64 = \).*/\1262_144/; s/^\(priv const BLOCK: u64 = \).*/\1512/; s/^\(priv const SHORT_BITS: u64 = \).*/\18/; s/^\(priv const KEPT_BYTES: u64 = \).*/\116_384/' pkg/exec/distinct.blood
sed -i 's/^\(priv const DIRECT_I64_MAX: u64 = \).*/\164/; s/^\(priv const DIRECT_U32_MAX: u64 = \).*/\164/' pkg/exec/one_group.blood
sed -i 's/^\(priv const MOST_LISTED: u64 = \).*/\12/' pkg/engine/twins.blood
sed -i 's/^\(priv const LEAST_IDS: f64 = \).*/\110.0/' pkg/engine/id_texts.blood
sed -i 's/^\(priv const MANY_SHORT: f64 = \).*/\11.0/' pkg/engine/id_texts.blood
sed -i 's/^\(priv const [MP][A-Z]*_IDS: f64 = \)[0-9.e]*$/\11.0/' pkg/engine/id_texts.blood
sed -i 's/^\(priv const LEAST_JOINED: f64 = \).*/\1100.0/' pkg/engine/id_joins.blood
sed -i 's/^\(priv const ODD_SLOTS: u64 = \).*/\1128/; s/^\(priv const ODD_WORDS: u64 = \).*/\11024/' pkg/parquet/text_words.blood
sed -i 's/^\(priv const MANY_LEFT: u64 = \).*/\164/' pkg/exec/given_back.blood
sed -i 's/^\(priv const PARCEL_PAIRS: u64 = \).*/\164/; s/^\(priv const PARCEL_MATCHES: u64 = \).*/\12/; s/^\(priv const SPREAD_PARCEL_PAIRS: u64 = \).*/\164/; s/^\(priv const MIN_SPREAD_SHARE: u64 = \).*/\132/; s/^\(priv const MAX_STREAM_CHUNK_BYTES: u64 = \).*/\14096/' pkg/exec/parcels.blood
sed -i 's/^\(priv const LEAST_TWOS: u64 = \).*/\116/' pkg/exec/twos.blood
sed -i 's/^\(priv const MANY_SETS[A-Z_]*: f64 = \).*/\11.0/' pkg/engine/pairs_first.blood
sed -i 's/^\(priv const MIN_HEAVY_ROWS: f64 = \).*/\1200.0/; s/^\(priv const HEAVY_SAMPLE_ROWS: u64 = \).*/\1256/; s/^\(priv const MIN_HEAVY_SAMPLE: u64 = \).*/\132/; s/^\(priv const MIN_HEAVY_SAMPLE_MAX: u64 = \).*/\12/; s/^\(priv const HEAVY_PASS1_CAP: u64 = \).*/\132/' pkg/engine/heavy_keys.blood
sed -i 's/^\(priv const MIN_BUCKET_ROWS: f64 = \).*/\1200.0/; s/^\(priv const BUCKET_SAMPLE_ROWS: u64 = \).*/\1256/; s/^\(priv const MIN_BUCKET_SAMPLE: u64 = \).*/\132/; s/^\(priv const MIN_BUCKET_SAMPLE_MAX: u64 = \).*/\12/; s/^\(priv const MIN_BUCKET_SAMPLE_DIST: u64 = \).*/\14/; s/^\(priv const MIN_BUCKET_AVG_LEN: f64 = \).*/\14.0/; s/^\(priv const DEFAULT_BUCKET_BITS: u64 = \).*/\14/; s/^\(priv const MAX_BUCKET_BITS: u64 = \).*/\14/; s/^\(priv const MIN_BUCKET_SHARED_BITS: u64 = \).*/\14/; s/^\(priv const MIN_BUCKET_FIT_BITS: u64 = \).*/\14/; s/^\(priv const MIN_BUCKET_LOAD_RATIO: f64 = \).*/\10.0/; s/^\(priv const MAX_BUCKET_ROUND1_SHARE: f64 = \).*/\10.45/; s/^\(priv const MAX_BUCKET_ROUND2_SHARE: f64 = \).*/\10.85/; s/^\(priv const BUCKET_MEM_RATIO: f64 = \).*/\10.0/' pkg/engine/heavy_buckets.blood
sed -i 's/^\(priv const MANY_EARLY: f64 = \).*/\164.0/; s/^\(priv const FEW_LATE: f64 = \).*/\18.0/' pkg/engine/early.blood
sed -i 's/^\(priv const FITS_FROM: u64 = \).*/\11/' pkg/exec/worker.blood
sed -i 's/^\(priv const MOST_BESIDE: u64 = \).*/\1256/' pkg/exec/merge.blood
sed -i 's/^\(priv const LEAST_FIT: u64 = \).*/\14/' pkg/exec/state.blood
sed -i 's/^\(priv const PIVOT_ROWS: f64 = \).*/\10.0/; s/^\(priv const LEAST_\(PIVOT\|NUMBERED\)_ROWS: f64 = \).*/\10.0/' pkg/engine/pivoted.blood
sed -i 's/^\(priv const WORTH_TURNING: f64 = \).*/\10.0/' pkg/engine/turned.blood
sed -i 's/(most \* 2.0 < w.inputs/(most * 0.2 < w.inputs/' pkg/engine/region.blood
sed -i 's/^\(priv const WORTH_SAMPLE: u64 = \).*/\1600/' pkg/exec/statistics.blood
sed -i 's/^\(priv const RUN_PARTS: u64 = \).*/\164/; s/^\(priv const SOME_RUNS: u64 = \).*/\164/' pkg/exec/runs.blood
sed -i 's/^\(priv const TOP_ROOM: u64 = \).*/\1256/' pkg/exec/sort.blood
sed -i 's/^\(priv const LONG: u64 = \).*/\1512/' pkg/exec/match.blood
sed -i 's/^\(priv const SPLIT_SAMPLE: u64 = \).*/\164/' pkg/exec/levels.blood
sed -i 's/^\(priv const TRIED: u64 = \).*/\164/' pkg/exec/program.blood
sed -i 's/^\(priv const RUN_LEAST: u64 = \).*/\164/' pkg/exec/sort_runs.blood
sed -i 's/^\(priv const MAX_WANT: u64 = \).*/\150/; s/^\(priv const FEW_ROWS: u64 = \).*/\164/; s/^\(priv const MORSEL: u64 = \).*/\14096/' pkg/exec/run.blood
sed -i 's/^\(priv const EVICTED_ROWS: u64 = \).*/\14096/; s/^\(priv const STRING_ROOM: u64 = \).*/\14096/; s/^\(priv const CHUNK: u64 = \).*/\14096/; s/^\(priv const FILE_BYTES: u64 = \).*/\165536/; s/^\(priv const LONG_TEXT: u64 = \).*/\130/' pkg/exec/spill.blood
sed -i 's/^\(priv const MOST_FEW: u64 = \).*/\112/; s/^\(priv const FEW_SAMPLED: u64 = \).*/\18/' pkg/exec/few_values.blood
sed -i 's/^\(priv const PAGED_ROWS: u64 = \).*/\116/' pkg/exec/piles.blood
sed -i 's/^\(priv const LEAST_JOINED: u64 = \).*/\14096/; s/^\(priv const ASIDE_BYTES: u64 = \).*/\14096/' pkg/exec/set_aside.blood
sed -i 's/^\(priv const SHARE_BYTES: u64 = \).*/\11/; s/std.num.max(spare . cx.workers, SHARE_BYTES)/SHARE_BYTES/' pkg/exec/apart.blood
sed -i 's/^\( *w.pressed = tight\)$/\1 || (w.chunks.len() + w.saved.len()) % 3 == 2/' pkg/exec/spill.blood
sed -i -e 's/std.num.clamp(j.limits.memory \/ 8, 2 \* objstore.PART_BYTES, OPEN_BYTES \* 2)/65_536/' -e 's/std.num.clamp(j.limits.memory \/ 16, WRITTEN_BYTES, SEND_BYTES)/65_536/' pkg/engine/change.blood
sed -i 's/o.room \/ 2 \/ std.num.max(bytes/65_536 \/ std.num.max(bytes/' pkg/exec/sorted_piles.blood
sed -i 's/^\(priv const LEAST_GATHERED: u64 = \).*/\14096/' pkg/exec/outlet.blood
sed -i 's/^\(priv const PLACES_HELD: u64 = \).*/\1100/; s/^\(priv const LEAST_PLACES_HELD: u64 = \).*/\150/; s/^\(priv const MOST_PIECE: u64 = \).*/\13000/; s/^\(priv const LEAST_GROUP: u64 = \).*/\1500/; s/clamp(j.limits.memory \/ 8 \/ /clamp(1 \/ /' pkg/engine/recast.blood
sed -i 's/^\(priv const JOINED_GROUPS: u64 = \).*/\1700/; s/^\(priv const LEAST_JOINED_GROUPS: u64 = \).*/\1100/' pkg/exec/joined_parts.blood
sed -i 's/^\(priv const SHARE_ROWS: u64 = \).*/\11/' pkg/exec/spill.blood
# Every instruction's result is checked, too: a null's value has to be 0.
sed -i 's/^\(priv const CHECKS_NULLS: bool = \).*/\1true/' pkg/exec/worker.blood
git diff --shortstat
blood build iceblood.main -o "$out" --symbols 2>&1 | tail -1
