#!/bin/bash
# sqlite.sh ICEBLOOD [OPTIONS OF run.py..]: SQLite's sqllogictest corpus, 622 files with 7.2 million records.
# It is fetched once into $SLT (by default beside the temporary files) and is never committed: it takes 1.2 GB.
# FILES=40 takes a random 40 of the files, the same ones each time. All of them take hours on 4 cores.
set -e
b=$(realpath "$1"); shift
at=c93ac416f05635ff5cc490009add936d9753d01d
slt=${SLT:-${TMPDIR:-/tmp}/sqllogictest-$at}
if [ ! -d "$slt/src/test" ]; then
  mkdir -p "$slt.part"
  curl -fsSL "https://codeload.github.com/gregrahn/sqllogictest/tar.gz/$at" | tar xz -C "$slt.part" --strip-components=1 --wildcards '*/src/test'
  mv "$slt.part" "$slt"
fi
cd "$(dirname "$0")"
find "$slt/src/test" -name '*.test' | LC_ALL=C sort | shuf --random-source=<(yes) -n "${FILES:-622}" |
  xargs -x -n 622 sh -c 'exec python3 run.py "$@"' - "$b" --dialect sqlite --system duckdb --root "$slt/src/test" "$@"
