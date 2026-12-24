# Memory designs, measured

What the second half of [docs/research/memory.md](../../docs/research/memory.md) rests on. All data is synthetic and made by the scripts. The scripts need Python with `duckdb` and a release build of iceblood.

| Program | What it compares |
|---|---|
| `distinct WAY [options]` | Four ways to hold the distinct strings of each group: a set per stream, buffers per value partition, one shared set per value partition, and that with 128-bit keys |
| `growth WAY [ROUNDS]` | Large buffers that grow and are freed: one `Vec`, 256 KB pages, pages from a pool |
| `wide_join.py BIN [ROWS]` | A 4 KB JSON column carried through a CTE, `UNION ALL` and a left join, against extracting below the join and against fetching by row number, in iceblood and DuckDB |
| `share.py BIN [ROWS]` | A grouping and a join at all, 1/2, 1/4 and 1/8 of the memory, and two groupings side by side or in turn |

The two Blood programs are not in the workspace, so CI doesn't build them:

```sh
cd tests/memory/distinct && blood build --release -o /tmp/distinct
BLOOD_THREADS=4 /usr/bin/time -v /tmp/distinct shared --streams 12 --groups 10
```

`BLOOD_THREADS` sets the threads. Run each way in a process of its own, since the peak is the process's.

`SIDES` picks cases of `wide_join.py` (`kept,looked up,held,twice`) and `OPTIONS` adds flags for iceblood, such as `--memory 1000`. `MEMORY` is the full limit of `share.py` in MB, 3200 by default.
