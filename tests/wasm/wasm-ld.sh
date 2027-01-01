#!/bin/sh
# Blood links with a stack of 1 MiB, which queries within the parser's nesting limit overflow. The last -z stack-size counts.
# js/host.js gives each of the queries that wait beside each other a stack of its own,
# and a part of what Blood keeps for each thread and call.
exec "${WASM_LD:-wasm-ld}" "$@" -z stack-size=33554432 --export-if-defined=__stack_pointer --export-if-defined=__blood_rt_tls --export-if-defined=__blood_wasm_latch
