# Attacks

What the security reviews tried, each of which has to be refused. The scripts talk to servers and catalogs that they start
themselves on this machine, and to nothing else.

```sh
pip install -r ../requirements.txt
blood build iceblood.main -o iceblood
python tests/security/places.py iceblood
```

| Script | What it tries |
|---|---|
| `places.py` | Reading, writing and removing files elsewhere: as a client of a server without `--allow-paths`, as a REST catalog that says where its tables are, by copying over a `READ_ONLY` catalog's files, and by registering a table of a `READ_ONLY` catalog in another. And queries nested or chained so far that they could end the stack |
