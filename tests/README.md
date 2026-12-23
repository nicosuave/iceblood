# Check scripts

Scripts that compare iceblood with DuckDB and PyIceberg: random statements, whole suites, and the data they
need. They are Python because those engines are; iceblood and its build are not, and use nothing in this
folder. The unit tests are in the packages, in Blood (`blood test`).

```sh
blood build iceblood.main --release -o iceblood
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
.venv/bin/python tests/writes/dml_random.py ./iceblood 1 350
```

| Folder | What it checks |
|---|---|
| [writes](writes/README.md) | `CREATE TABLE`, `INSERT`, `DELETE`, `UPDATE`, `MERGE`, `TRUNCATE`, and commits through a REST catalog |

A pull request that says "compared with DuckDB" or "read back with PyIceberg" adds the script that did it, here,
with a line in its folder's README. A script takes the binary as an argument, keeps its files in a temporary
directory, ends with an error when something differs, and holds no real credentials.
