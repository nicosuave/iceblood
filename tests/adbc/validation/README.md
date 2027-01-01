# What differs from the Driver Foundry's suite

The suite at the commit in `requirements.txt` gives 337 passed, 2 skipped. With its own 36 cases instead of those in `queries/`, it gives 280 passed, 57 failed, 2 skipped. To run it that way, empty `queries/`.

Up to 0.5.0, `queries/` had 34 cases, and the setup split statements with the suite's `split_statement(.., dialect="duckdb")`. That also rewrites them: `TIME(3)` became `TIME`, and `TIMESTAMP(3) WITH TIME ZONE` became `TIMESTAMPTZ`. iceblood refuses both with a precision, as DuckDB does, so 27 of the 337 passed only because of it. Without the rewriting, 0.5.0's setup gives 310 passed, 27 failed.

## Changed cases

Each file in `queries/` gives its reason in its header. A case can be in several rows.

| Change | Cases |
| --- | --- |
| **Another value.** iceblood has no moment for the least 64-bit number and takes the greatest for infinity, so the value nearest to it is used | `ingest/timestamp_ns`, `ingest/timestamptz_ns`, `select/timestamp9`, `select/timestamp9tz` |
| **Text instead of a time.** `TIME_NS` arrives as text | `ingest/time_ns`, `bind/time_ns` |
| **Microseconds** where the suite expects seconds or milliseconds | `time_s`, `time_ms`, `timestamp_s`, `timestamp_ms`, `timestamptz_s`, `timestamptz_ms` of `ingest`; `time_s`, `time_ms`, `timestamptz_s`, `timestamptz_ms` of `bind`; `select/timestamp0tz` to `timestamp3tz` |
| **Another scale.** decimal(2, -2) arrives as decimal(4, 0) | `ingest/decimal_scale_negative` |
| **No precision.** `TIME` and `TIMESTAMP WITH TIME ZONE` instead of `TIME(n)` and `TIMESTAMP(n) WITH TIME ZONE`, which are refused | `bind/time_s`, `time_ms`, `time_us`, `timestamptz_s`, `timestamptz_ms`, `timestamptz_us`; `select/timestamp0tz` to `timestamp6tz` |
| **`TIME_NS`, `TIMESTAMP_NS` and `TIMESTAMPTZ_NS`** as the types for nanoseconds. Literals `TIMESTAMP '...'` drop digits after the sixth | `bind/time_ns`, `bind/timestamptz_ns`, `select/timestamp7` to `timestamp9`, `select/timestamp7tz` to `timestamp9tz` |
| **`BLOB`** instead of `VARBINARY(1000)`, which is refused | `bind/binary`, `binary_view`, `large_binary`, `fixed_size_binary` |
| A footnote on the page; the suite's own case passes | `bind/timestamp_ns` |

## Declared as unsupported

- Statistics and foreign keys: the two skipped tests.
- SQL type names in the metadata of result columns. The suite then checks that there are none.
- XDBC fields other than `xdbc_nullable` and `xdbc_is_nullable`. The suite checks only the declared ones.
- No values of `GetInfo` are declared beyond names and versions, so `test_get_info_values` has nothing to check.

## Packaging

- The library needs glibc 2.34. The Foundry's default limit is 2.17, so its checks need `manylinux = "manylinux_2_34"`.
- On macOS, the library needs macOS 15, which is what Blood builds for. The Foundry's default limit is 13.0, so its checks need `macos-deployment-target = "15.0"`.
- On Windows, the library exports 51 functions besides the entry points of ADBC. The Foundry checks this on Linux and macOS only. Up to 0.5.0, the libraries for Linux and macOS export them too and fail that check.
