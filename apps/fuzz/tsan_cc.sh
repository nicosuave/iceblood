#!/bin/sh
# Blood's C compiler for builds with --tsan. The last owner of a std.sync.Shared synchronizes with the others by a release decrement
# and an acquire fence. ThreadSanitizer doesn't know fences, so it would report what is freed there and whatever takes its place.
# Here the decrement acquires too, which means the same.
for a; do
    [ "$a" = -c ] && compiles=1
    source=$a
done
if [ "$compiles" ]; then
    copy=$(mktemp "${TMPDIR:-/tmp}/tsan-XXXXXX.ll") || exit 1
    trap 'rm -f "$copy"' EXIT
    sed 's/\(= atomicrmw sub ptr .*\) release,/\1 acq_rel,/' "$source" > "$copy" || exit 1
    # The source comes last.
    n=$#
    for a; do
        shift
        n=$((n - 1))
        if [ $n = 0 ]; then set -- "$@" "$copy"; else set -- "$@" "$a"; fi
    done
fi
clang "$@"
