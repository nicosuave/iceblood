#!/bin/sh
# driver.sh DRIVER [FLAG...]: builds the ADBC driver into DRIVER, with those flags of `blood build`, as in
#
#   packaging/driver.sh libadbc_driver_iceblood.so --release
#
# `blood build --emit cdylib` also exports every `@c_fn` and five functions of Blood's runtime, and has no setting for that. So on Linux
# and macOS this links a static library itself, and exports only the two functions that driver managers look up. Blood builds no static
# libraries for Windows, where the other exports stay. Needs clang, and lld on Linux.
set -eu
[ $# -gt 0 ] || { sed -n '2,8s/^# \{0,1\}//p' "$0" >&2; exit 2; }
# Blood takes a package by its path in the workspace.
out=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
shift
cd "$(dirname "$0")/.."
case $(uname -s) in
  Linux | Darwin) ;;
  *) exec blood build pkg/adbc --emit cdylib "$@" -o "$out" ;;
esac
strip=
for flag; do [ "$flag" != --release ] || strip=1; done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
blood build pkg/adbc --emit staticlib "$@" -o "$work/driver.a"
# The flags are those that Blood links a cdylib with.
if [ "$(uname -s)" = Linux ]; then
  echo '{ global: AdbcDriverInit; AdbcDriverIcebloodInit; local: *; };' > "$work/exports"
  "${BLOOD_CC:-clang}" -shared -fuse-ld=lld -Wl,-u,AdbcDriverInit,-u,AdbcDriverIcebloodInit "$work/driver.a" \
    -Wl,--version-script="$work/exports" -Wl,--gc-sections,--icf=safe,--build-id=none,--no-undefined,-z,relro,-z,now,-z,noexecstack \
    ${strip:+-Wl,-s} -Wl,--as-needed -lm -ldl -lpthread -o "$out"
  exported=$(nm -D --defined-only "$out")
else
  "${BLOOD_CC:-clang}" -dynamiclib -mmacosx-version-min=15.0 "$work/driver.a" \
    -Wl,-exported_symbol,_AdbcDriverInit,-exported_symbol,_AdbcDriverIcebloodInit -Wl,-dead_strip -Wl,-x \
    -Wl,-install_name,"@rpath/$(basename "$out")" -o "$out"
  exported=$(nm -gU "$out")
fi
exported=$(echo "$exported" | awk '{ sub(/^_/, "", $NF); print $NF }' | sort | tr '\n' ' ')
[ "$exported" = "AdbcDriverIcebloodInit AdbcDriverInit " ] || { echo "$out exports $exported" >&2; exit 1; }
