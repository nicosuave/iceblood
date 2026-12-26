"""Writes the tables of pkg/collation: the order of the Unicode collation algorithm and what each language changes in it, as DuckDB 2.0.1 has them.

DuckDB makes them of CLDR 48 and Unicode 17 with extension/icu/scripts/generate_collation_data.py, compressed with a dictionary. They
are unpacked here and compressed one by one, without one, as pkg/zstd reads them. Needs the package zstandard.

    collation_tables.py DUCKDB_SOURCES
"""
import base64
import re
import sys
from pathlib import Path

import zstandard

source = (Path(sys.argv[1]) / "extension/icu/collation/generated/collation_data.cpp").read_text()
out = Path(__file__).resolve().parents[2] / "pkg/collation"
PIECE = 6000


def bytes_of(name):
    body = re.search(rf"const uint8_t {name}\[\] = \{{(.*?)\}};", source, re.S)[1]
    return bytes(int(x, 16) for x in re.findall(r"0x[0-9A-F]{2}", body))


dictionary = zstandard.ZstdCompressionDict(bytes_of("collation_dictionary"))
unpack = zstandard.ZstdDecompressor(dict_data=dictionary)
pack = zstandard.ZstdCompressor(level=22)
units = [unpack.decompress(bytes_of(f"collation_unit_{k}"), max_output_size=1 << 24) for k in range(len(re.findall(r"collation_unit_\d+\[\]", source)))]
# The tables of a language that has many are apart, so that no file is very long.
HEAD = "/// Written by tests/functions/collation_tables.py from the tables of DuckDB 2.0.1, which are made of CLDR 48 and Unicode 17.\nnamespace collation\n\n"
files = {"root": [], "languages": [], "languages_long": []}
spans = []
for k, raw in enumerate(units):
    text = base64.b64encode(pack.compress(raw)).decode()
    name = "root" if k < 2 else "languages_long" if len(text) > 40000 else "languages"
    pieces = [text[i:i + PIECE] for i in range(0, len(text), PIECE)]
    spans.append((list(files).index(name), len(files[name]), len(pieces), len(raw)))
    files[name] += pieces
for name, pieces in files.items():
    body = "".join(f'    "{p}",\n' for p in pieces)
    (out / f"{name}.blood").write_text(f"{HEAD}priv const {name.upper()}: [str; {len(pieces)}] = [\n{body}]\n")

rows = re.findall(r'\{"(\w+)", (\d+), (\d), (true|false), (\d), (true|false), (true|false), (true|false)\}', source)
named = []
for name, unit, strength, case_level, first, shifted, backward, normal in rows:
    yes = [x == "true" for x in (case_level, shifted, backward, normal)]
    named.append((name, int(unit), int(strength) | yes[0] << 3 | int(first) << 4 | yes[1] << 6 | yes[2] << 7 | yes[3] << 8))
assert named == sorted(named)
tops = re.search(r"variable_top_primaries\[\] = \{(.*?)\}", source)[1].split(", ")


def rows_text(rows, n):
    return "".join("    " + ", ".join(rows[i:i + n]) + ",\n" for i in range(0, len(rows), n))


(out / "names.blood").write_text(
    HEAD
    + f"/// Every collation in the order of its name, the place of its tables in [[UNITS]], and its [[Settings]] as bits.\npriv const NAMED: [(str, u32, u32); {len(named)}] = [\n"
    + rows_text([f'("{a}", {b}, {c})' for a, b, c in named], 8)
    + f"]\n\n/// Which file has the tables, where they start among its texts, how many texts they are, and how many bytes when unpacked.\npriv const UNITS: [(u32, u32, u32, u32); {len(spans)}] = [\n"
    + rows_text([str(s) for s in spans], 8)
    + f"]\n\n/// The last first-level weight of spaces, of punctuation, of symbols and of currencies.\npriv const VARIABLE_TOPS: [u64; {len(tops)}] = [{', '.join(t.lower() for t in tops)}]\n")
