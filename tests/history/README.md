# Tables as they were, and what they say of themselves

```sh
python tests/history/past.py iceblood
python tests/history/metadata.py iceblood
python tests/history/listed_counts.py iceblood
python tests/history/branches.py iceblood [SEED [STEPS]]
python tests/history/changes.py iceblood [SEED [STEPS]]
python tests/history/schema_changes.py iceblood [SEED [TABLES [STEPS]]]
```

| Script | What it checks |
|---|---|
| `past.py` | Every snapshot, branch, tag and time of tables on versions 2 and 3, in every spelling, with the columns of then, against PyIceberg |
| `metadata.py` | Every cell of `t.files`, `t.snapshots` and the other metadata tables that PyIceberg has too, with several partition fields, deletes and a renamed column. PyIceberg has no `all_entries`. `position_deletes`, against what the data files have and the table hasn't |
| `listed_counts.py` | `COUNT(*)` on versions 2 and 3, partitioned, with merge-on-read deletes and inside a transaction, then again with the manifests moved away: whole-table counts need only the manifest list |
| `branches.py` | Random changes and compactions of a table and two of its branches, each beside a table of its own in DuckDB, and writers on all of them at once |
| `changes.py` | `table_changes` on tables changed at random, with and without delete files, against the rows of every snapshot counted in Python; net changes and updates too |
| `schema_changes.py` | Random changes of rows, columns, `NOT NULL`, branches and tags with rollbacks, fast-forwards, compactions and transactions, against a model in Python that keeps every snapshot |
