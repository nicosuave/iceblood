#!/bin/sh
# Blood's C compiler for run.py: Clang, with what libFuzzer needs in all that is compiled. Code that reads files and texts also
# tells what it compares. In the planner and the operators, which see no byte of the input, that would take two thirds of the time.
for a; do
    [ "$a" = -c ] && compiles=1
    source=$a
done
[ "$compiles" ] || exec clang "$@"
if grep -qE '^define .*@"blood\$(fuzz_codecs|fuzz_protocol|pgwire|flight|adbc|client|parquet|orc|avro|iceberg|tabular|puffin|bitmap|variant|wkb|json|csv|sql|arrow|server|zstd|lz4|catalog|ledger|pages|std)[_.]' "$source"
then exec clang -fsanitize=fuzzer-no-link "$@"
else exec clang -fsanitize-coverage=inline-8bit-counters,pc-table "$@"
fi
