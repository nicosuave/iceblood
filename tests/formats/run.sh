#!/bin/bash
# run.sh BIN: writes the same tables with Parquet, ORC and Avro files through Iceberg's Java library, and compares what BIN answers
# over them. Then the same for ORC files that Arrow wrote. Tables are made once, in formats/ of the tests' folder; delete that to make them again.
set -e; cd "$(dirname "$0")"; BIN=$(realpath "$1"); W=${ICEBLOOD_TESTS:-${TMPDIR:-/tmp}/iceblood-tests}/formats; mkdir -p "$W"; W=$(realpath "$W")
CP="$W/classes:$W/jars/*"; ALL=avro,avroz,avros,avrou,orc,orcz,orcs,orcl,orcn
if [ ! -f "$W/made" ]; then # the tables hold their own paths, so they can't be moved
  mvn -q -f src/pom.xml dependency:copy-dependencies -DoutputDirectory="$W/jars" >&2
  mkdir -p "$W/classes"; javac -nowarn -cp "$W/jars/*" -d "$W/classes" src/Gen.java src/Wrap.java
  java -cp "$CP" Gen "$W/tables" 30000; python3 unlist.py "$W"/tables/v1_*; python3 arrow_orc.py "$W/tables" "$W/arrow"; touch "$W/made"
fi
bad=0; python3 same.py "$BIN" "$W/tables" $ALL || bad=1
python3 foreign.py "$BIN" "$(mktemp -d -p "$W")/w" "$CP" "$W"/arrow/*.orc || bad=1
exit $bad
