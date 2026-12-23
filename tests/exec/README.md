# Speed of joins, grouping, sorting and windows

`two_builds.py A B LAKE QUERIES NAME...` compares wall and CPU time of two iceblood builds, taking turns. CPU is
the steadier number on a shared machine.

```sh
python tests/exec/two_builds.py ./before ./after /data/tpcds_sf10 /data/queries d51 d97
```

The checks of the answers are in [sql-compare](../sql-compare/README.md). Build with its `tiny.sh` for them:
tables large enough for every core's paths would take too long to compare.

`late_keys.sql`, over TPC-DS, is a grouping whose keys come back only after 510,000 other rows, so that a worker's
table is always full before anything repeats. Pass this folder as `QUERIES` to time it.
