#!/bin/sh
# launch.sh DIR [SECONDS]: opens a notebook with the iceblood and iceblood-notebook in DIR, and fails if the window
# doesn't stay open for SECONDS (15). Needs a desktop. Prints the crash report on macOS.
set -u
dir=$(cd "$1" && pwd)
for_s=${2:-15}
at=$(mktemp -d)
printf -- '-- Numbers\nselect x, x %% 7 as y from generate_series(1, 20000) t(x);\n' > "$at/numbers.sql"
touch "$at/before"
"$dir/iceblood" notebook --no-init --folder "$at" "$at/numbers.sql" > "$at/log" 2>&1 &
pid=$!
n=0
while [ $n -lt "$for_s" ]; do
  sleep 1
  n=$((n + 1))
  if ! kill -0 $pid 2>/dev/null || ! pgrep -f iceblood-notebook >/dev/null; then
    wait $pid
    echo "the window closed after $n s, exit status $?" >&2
    cat "$at/log" >&2
    # macOS takes a few seconds to write the report.
    sleep 8
    find "$HOME/Library/Logs/DiagnosticReports" -name 'iceblood*' -newer "$at/before" -exec cat {} + 2>/dev/null >&2
    exit 1
  fi
done
echo "the window stayed open for $for_s s"
[ -z "${SHOT:-}" ] || screencapture -x "$SHOT"
pkill -f iceblood-notebook
wait $pid 2>/dev/null
exit 0
