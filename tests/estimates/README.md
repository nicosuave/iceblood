# Estimates and pruning across a query

What [query-optimizer.md](../../docs/research/query-optimizer.md) was measured with. Needs `tests/requirements.txt`.

| Script | What it shows |
|---|---|
| `qerror.py make DIR [SF]`, `qerror.py run BIN DIR [N]` | Expected against real rows for every step of TPC-H and TPC-DS, and the N worst. `qerror.py duckdb [SF]` prints the same for DuckDB's own tables |
| `reads.py BIN DIR` | Files and bytes read where a predicate's value comes from a CTE, a join key above a window or an outer join, or `IN`, against DuckDB. Compares the answers too |
| `over_store.py BIN S3SIM DIR` | Times, requests and bytes of some of those cases over the simulated store, cold |

At SF1 each run takes under 30 seconds.
