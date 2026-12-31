# Third-party notices

iceblood is released under the [MIT License](LICENSE), copyright (c) 2026 Nico Ritschel.
The files listed here are vendored or closely adapted from other projects, whose copyright and license notices follow.
"Adapted" means that the code was written with the upstream source open and keeps its algorithm, tables or control flow.

Other files name an engine or library because they reproduce its observable behavior, file format or published algorithm.
As far as is known they translate no upstream code, and they are not listed.

## Blood packages

Vendored from Blood v0.0.19 (<https://github.com/anomalyco/blood>) and modified: `pkg/arrow`, `pkg/bitmap`, `pkg/lz4`,
`pkg/parquet`, `pkg/time`, `pkg/tls`, and `pkg/zstd` from its `std.compress.zstd`. Copyright (c) 2026
Anomaly. [MIT License](#mit-license); each directory has its `LICENSE`.

The notebook window is also linked with `pkg/ui`, `pkg/md`, `pkg/ansi` and `pkg/abi` of the same version, which are fetched, not vendored. So is `pkg/brotli`, which every build is linked with.

## DuckDB

<https://github.com/duckdb/duckdb>. Copyright 2018-2026 Stichting DuckDB Foundation. [MIT License](#mit-license).

| File | Adapted from |
| --- | --- |
| `pkg/collation/` | Collation elements, sort keys and language tags: `extension/icu/collation/` |
| `pkg/csv/machine.blood` | Dialect state machine and transition table: `csv_state_machine_cache.cpp` |
| `pkg/csv/count.blood` | Dialect detection and candidate ranking: `dialect_detection.cpp`, `column_count_scanner.cpp` |
| `pkg/engine/csv_shape.blood` | Type and header detection, name normalization and its keyword list: `csv_scanner/sniffer/` |
| `pkg/engine/file_views.blood` | Columns and value conversion of the `parquet_*` metadata functions: `parquet_metadata.cpp` |
| `pkg/engine/json_shape.blood` | JSON type inference and its format list: `json_schema_inference.cpp` |
| `pkg/engine/catalog_views.blood` | Keyword categories and type list of the catalog functions |
| `pkg/engine/keyed.blood` | Binding rules and checks of `USING KEY`: `bind_recursive_cte_node.cpp` |
| `pkg/engine/odds.blood` | `EQUI_WIDTH_BINS`: `binning.cpp` |
| `pkg/exec/chance.blood` | Random engine seeding and UUID layout: `random_engine.cpp`, `uuid.cpp` |
| `pkg/exec/geometry.blood` | WKT and GeoJSON conversion: `geometry.cpp`, `json_geojson.cpp` |
| `pkg/exec/intervals.blood` | Interval arithmetic and `AGE`: `interval.cpp`, `multiply.cpp` |
| `pkg/exec/nested_text.blood` | Text to LIST, STRUCT and MAP: `vector_cast_helpers.cpp` |
| `pkg/exec/odds.blood` | Hash functions, byte-size parsing, path functions: `hash.cpp`, `string_util.cpp`, `path.cpp` |
| `pkg/exec/points.blood` | LTTB and window `FILL`: `lttb.cpp`, `window_value_function.cpp` |
| `pkg/exec/spread.blood` | Update, merge and finalize formulas of the statistical aggregates |
| `pkg/exec/time_text.blood`, `pkg/exec/moment_forms.blood` | `STRFTIME` and `STRPTIME`: `strftime_format.cpp` |
| `pkg/exec/moment_read.blood` | Casts from text to dates, times and timestamps: `date.cpp`, `time.cpp`, `timestamp.cpp` |
| `pkg/json/change.blood` | JSON comparison, containment, merge patch: DuckDB's JSON extension |
| `pkg/sql/function_rows.blood` | Names, descriptions, examples and signatures of DuckDB's functions, exported from `duckdb_functions()` |
| `pkg/engine/pg_calls.blood` | PostgreSQL catalog functions and their constants: DuckDB's `default_functions.cpp` |
| `pkg/ducklake/duckdb_deser.blood`, `pkg/ducklake/duckdb_codecs.blood`, `pkg/ducklake/duckdb_wal.blood` | Single-file checksum, metadata chain, segment decoders, FSST import, and WAL replay: `checksum.cpp`, `src/storage/compression/`, `third_party/fsst/libfsst.cpp`, `wal_replay.cpp` |

## {fmt}

<https://github.com/fmtlib/fmt>, in the version DuckDB vendors. Copyright (c) 2012 - present, Victor Zverovich.
[MIT License](#mit-license).

| File | Adapted from |
| --- | --- |
| `pkg/exec/written.blood` | Format specification parsing and validation: `format.h`, `printf.h` |

## PCG

<https://www.pcg-random.org>. Copyright (c) 2014-2017 Melissa O'Neill and PCG Project contributors.
[MIT License](#mit-license).

| File | Adapted from |
| --- | --- |
| `pkg/exec/chance.blood` | The PCG32 generator: `pcg_random.hpp` |

## rapidfuzz jaro_winkler

<https://github.com/rapidfuzz/jarowinkler-cpp>. Copyright © 2022 Max Bachmann. [MIT License](#mit-license).

| File | Adapted from |
| --- | --- |
| `pkg/exec/likeness.blood` | Jaro similarity: `jaro_calculate_similarity` and its matching pass |

## utf8proc

<https://github.com/JuliaStrings/utf8proc>. Copyright © 2014-2019 by Steven G. Johnson, Jiahao Chen, Tony Kelman, Jonas
Fonseca, and other contributors listed in the git history. Copyright (c) 2009, 2013 Public Software Group e. V., Berlin,
Germany. [MIT License](#mit-license).

| File | Adapted from |
| --- | --- |
| `pkg/exec/graphemes.blood` | Grapheme break rules and property classes |
| `pkg/exec/accents.blood` | Canonical decomposition and composition |

## RE2

<https://github.com/google/re2>. [BSD 3-Clause License](#re2-license).

| File | Adapted from |
| --- | --- |
| `pkg/regex/tables.blood` | Generated from `unicode_groups.cc` and `unicode_casefold.cc` by `tests/functions/make_regex_tables.py` |
| `pkg/regex/parse.blood` | Accepted syntax, limits and error messages: `parse.cc` |
| `pkg/regex/compile.blood` | Program construction and preference order: `compile.cc` |
| `pkg/regex/walk.blood` | Lazily built DFA: `dfa.cc` |
| `pkg/exec/regexes.blood` | Replacement of matches: `RE2::GlobalReplace` |

## Snowball

<https://snowballstem.org>, version 3.2.1. [BSD 3-Clause License](#snowball-license).

Stemming algorithms and suffix tables in `pkg/fts/`: `endings.blood`, `english.blood`, `french.blood`, `german.blood`,
`italian.blood`, `portuguese.blood`, `russian.blood`, `scandinavian.blood`, `spanish.blood`, `stem.blood`.

## PostgreSQL

<https://www.postgresql.org>. [PostgreSQL License](#postgresql-license).

| File | Adapted from |
| --- | --- |
| `pkg/exec/intervals.blood` | `interval_mul` and `TSROUND`, by way of DuckDB's `multiply.cpp` |

## Unicode data

Copyright © 1991-2026 Unicode, Inc. [Unicode License V3](#unicode-license-v3).

Tables derived from the Unicode Character Database: `pkg/exec/accents_table.blood`, `pkg/exec/case.blood`,
`pkg/exec/graphemes.blood`, `pkg/regex/tables.blood`.

Tables derived from CLDR 48 and the Unicode Character Database 17, by way of DuckDB's `collation_data.cpp`: `pkg/collation/names.blood`,
`pkg/collation/root.blood`, `pkg/collation/languages.blood`, `pkg/collation/languages_long.blood`.

## Time zone database

`pkg/zone/table.blood` is generated from the IANA time zone database (<https://www.iana.org/time-zones>), which is in the
public domain.

## ADBC Driver Foundry's validation suite

<https://github.com/adbc-drivers/validation>. Copyright 2025-2026 ADBC Drivers Contributors. Apache License 2.0, whose text is in
[`LICENSE.txt`](tests/adbc/validation/queries/LICENSE.txt) beside the files, with the project's [`NOTICE.txt`](tests/adbc/validation/queries/NOTICE.txt).

| File | Adapted from |
| --- | --- |
| `tests/adbc/validation/queries/` | Parts of the test cases of the same names in `adbc_drivers_validation/queries/`, changed for iceblood's types |

## License texts

### MIT License

Applies to each project above that refers to it, under the copyright line given there.

```
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### RE2 license

```
Copyright (c) 2009 The RE2 Authors. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.
   * Neither the name of Google Inc. nor the names of its
contributors may be used to endorse or promote products derived from
this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### Snowball license

```
Copyright (c) 2001, Dr Martin Porter
Copyright (c) 2004,2005, Richard Boulton
Copyright (c) 2013, Yoshiki Shibukawa
Copyright (c) 2006-2025, Olly Betts
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:

  1. Redistributions of source code must retain the above copyright notice,
     this list of conditions and the following disclaimer.
  2. Redistributions in binary form must reproduce the above copyright notice,
     this list of conditions and the following disclaimer in the documentation
     and/or other materials provided with the distribution.
  3. Neither the name of the Snowball project nor the names of its contributors
     may be used to endorse or promote products derived from this software
     without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### PostgreSQL license

```
Portions Copyright (c) 1996-2026, PostgreSQL Global Development Group

Portions Copyright (c) 1994, The Regents of the University of California

Permission to use, copy, modify, and distribute this software and its
documentation for any purpose, without fee, and without a written agreement
is hereby granted, provided that the above copyright notice and this
paragraph and the following two paragraphs appear in all copies.

IN NO EVENT SHALL THE UNIVERSITY OF CALIFORNIA BE LIABLE TO ANY PARTY FOR
DIRECT, INDIRECT, SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, INCLUDING
LOST PROFITS, ARISING OUT OF THE USE OF THIS SOFTWARE AND ITS
DOCUMENTATION, EVEN IF THE UNIVERSITY OF CALIFORNIA HAS BEEN ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.

THE UNIVERSITY OF CALIFORNIA SPECIFICALLY DISCLAIMS ANY WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS FOR A PARTICULAR PURPOSE.  THE SOFTWARE PROVIDED HEREUNDER IS
ON AN "AS IS" BASIS, AND THE UNIVERSITY OF CALIFORNIA HAS NO OBLIGATIONS TO
PROVIDE MAINTENANCE, SUPPORT, UPDATES, ENHANCEMENTS, OR MODIFICATIONS.
```

### Unicode License V3

```
UNICODE LICENSE V3

COPYRIGHT AND PERMISSION NOTICE

Copyright © 1991-2026 Unicode, Inc.

NOTICE TO USER: Carefully read the following legal agreement. BY
DOWNLOADING, INSTALLING, COPYING OR OTHERWISE USING DATA FILES, AND/OR
SOFTWARE, YOU UNEQUIVOCALLY ACCEPT, AND AGREE TO BE BOUND BY, ALL OF THE
TERMS AND CONDITIONS OF THIS AGREEMENT. IF YOU DO NOT AGREE, DO NOT
DOWNLOAD, INSTALL, COPY, DISTRIBUTE OR USE THE DATA FILES OR SOFTWARE.

Permission is hereby granted, free of charge, to any person obtaining a
copy of data files and any associated documentation (the "Data Files") or
software and any associated documentation (the "Software") to deal in the
Data Files or Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, and/or sell
copies of the Data Files or Software, and to permit persons to whom the
Data Files or Software are furnished to do so, provided that either (a)
this copyright and permission notice appear with all copies of the Data
Files or Software, or (b) this copyright and permission notice appear in
associated Documentation.

THE DATA FILES AND SOFTWARE ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT OF
THIRD PARTY RIGHTS.

IN NO EVENT SHALL THE COPYRIGHT HOLDER OR HOLDERS INCLUDED IN THIS NOTICE
BE LIABLE FOR ANY CLAIM, OR ANY SPECIAL INDIRECT OR CONSEQUENTIAL DAMAGES,
OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THE DATA
FILES OR SOFTWARE.

Except as contained in this notice, the name of a copyright holder shall
not be used in advertising or otherwise to promote the sale, use or other
dealings in these Data Files or Software without prior written
authorization of the copyright holder.
```
