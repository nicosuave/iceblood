# Hostile files

Small files that claim more than they hold, each made to keep a reader busy or have it fill the memory without end.
Every one must be refused, or answered, within seconds and in little memory. Beside them are files that are unusual but
right, which must still be read.

```sh
python3 tests/security/files.py ./iceblood
```

It needs PyArrow and takes a few seconds. `files.py ./iceblood dv variant` runs only those cases. The same checks one by
one, on bytes made by hand, are in `hostile_tests.blood` of `pkg/iceberg`, `pkg/avro`, `pkg/orc`, `pkg/parquet` and `pkg/fts`.
