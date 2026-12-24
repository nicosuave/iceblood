# ORC, Avro, and tables of format version 1

`./run.sh BIN` writes the same rows as Iceberg tables with Parquet, ORC and Avro files in every compression, asks 360 questions of each,
and compares the ORC and Avro answers with Parquet's. The tables have deletes by position and by key, partitions, changed schemas, nested
columns, and manifests listed in the metadata itself, as the oldest tables do. Then the same for ORC files that Arrow wrote. It ends with
an error when an answer differs. One question fails on every format: its sum doesn't fit in 128 bits. About two minutes, half of it to
make the tables, once.

PyIceberg can't write ORC or Avro data files, so `src/` holds two Java programs that do it with Iceberg's own library, for these tests
only. They need a JDK and Maven, and Python needs `pip install -r ../requirements.txt`.

- `src/Gen.java`: writes the tables. `ORC_PROPS="orc.write.format=0.11,..."` sets more of the ORC writer's options, `S3ROOT` writes tables
  whose paths begin with `s3://`.
- `unlist.py TABLE..`: turns tables of version 1 into the oldest kind. Iceberg 1.10 no longer writes these.
- `same.py BIN TABLES KIND,KIND [options]`: the comparison. Options go to iceblood.
- `src/Wrap.java`, `foreign.py BIN NEW_DIR CLASSPATH FILE.orc..`: makes tables around ORC files of any writer, and compares with what Arrow
  reads from them. Apache ORC's repository has more such files in `examples/`.
- `arrow_orc.py TABLES OUT_DIR`: writes ORC with Arrow in five settings.
- `bigblocks.py TABLE`: rewrites a table's Avro files with blocks of 6 MB.
