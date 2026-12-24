# Time zones

The rules of the IANA time zone database are compiled into iceblood: `pkg/zone/table.blood` holds them, and `pkg/zone` works out from
them when clocks change.

- `clocks.py BIN [SEED ZONES]`: `AT TIME ZONE` against DuckDB around every change of clocks from 1840 to 2140, in all of DuckDB's zones or in some of them,
  with clock times that are skipped or there twice, and random moments up to the year 9999.
- `session.py BIN [SEED N]`: random expressions over moments in sessions with `SET TimeZone`, near changes of clocks, against DuckDB.
  `-v` shows what iceblood refuses.
- `date_sub.py BIN`: `DATE_SUB` of months and longer units over 160,000 pairs of moments, with and without a zone, against DuckDB.
- `table.py TZDATA`: writes `pkg/zone/table.blood` from a new release of the database, which is in the public domain. The file is
  `tzdata/zoneinfo/tzdata.zi` in the package [tzdata](https://pypi.org/project/tzdata/). Answers can differ from DuckDB's where the two
  have different releases.
