# Runtime filters from joins

`check.py ICEBLOOD [DIR]` joins small inputs with a sorted table of 10 million rows in 32 shapes and prints the row groups that
iceblood and DuckDB 2.0.1 scan, beside how many hold rows that can matter. It makes its files on the first run and fails when an
answer differs. The findings are in [docs/research/joins.md](../../docs/research/joins.md).
