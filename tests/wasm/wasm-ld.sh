#!/bin/sh
# Blood links with a stack of 1 MiB, which queries within the parser's nesting limit overflow. The last -z stack-size counts.
exec "${WASM_LD:-wasm-ld}" "$@" -z stack-size=33554432
