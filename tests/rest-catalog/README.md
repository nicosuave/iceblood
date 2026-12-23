# REST catalogs

`restcat.py` is a strict Iceberg REST catalog, together with a store that checks every signature and takes a table's keys only for that
table. It knows the ways real catalogs differ: the credentials they take (OAuth, a token, AWS signatures), how answers are sent (chunked,
gzip, one a connection), where a table's keys stand, prefixes with odd letters, and keys and tokens that run out in the middle of a query.
Its top lists the modes. All keys are made up.

```sh
pip install -r ../requirements.txt
python run.py /path/to/iceblood                          # 16 modes, about a minute
python run.py /path/to/iceblood oauth+vended 8 0 4       # one mode, with keys that last 8 seconds and reads that take 4
```

`run.py` makes TPC-H at scale factor 0.1 on first use, in `$ICEBLOOD_TESTS` or `iceblood-tests` in the temporary directory. It
compares with DuckDB, prints what each mode asked of the catalog, and ends with an error when an answer is wrong.

`attach.py /path/to/iceblood` is about several catalogs at once: `init.sql`, `ATTACH`, `USE`, secrets, names with a catalog in
them, views, `READ_ONLY`, a folder beside catalogs, and the server. It takes 20 seconds.

Commits through a REST catalog are in [../writes](../writes/README.md), a real Lakekeeper in [../lakekeeper](../lakekeeper/README.md).
