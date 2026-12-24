#!/bin/sh
# launch.sh DIR [SECONDS]: opens a notebook with the iceblood and iceblood-notebook in DIR, and fails if the window
# doesn't stay open for SECONDS (15). Needs a desktop. On macOS it prints the crash report, and measures the window's
# buttons in a screenshot (buttons.py), with FULL=1 also in full screen, for which the terminal needs the permission to
# control the computer. ZOOM is the notebook's zoom in percent, SHOT a file for the last screenshot.
set -u
here=$(cd "$(dirname "$0")" && pwd)
dir=$(cd "$1" && pwd)
for_s=${2:-15}
at=$(mktemp -d)
printf -- '-- Numbers\nselect x, x %% 7 as y from generate_series(1, 20000) t(x);\n' > "$at/numbers.sql"
# The settings are read from the home folder.
mkdir "$at/.iceblood"
printf 'appearance = light\nzoom = %s\n' "${ZOOM:-100}" > "$at/.iceblood/notebook.settings"
touch "$at/before"
HOME=$at "$dir/iceblood" notebook --no-init --folder "$at" "$at/numbers.sql" > "$at/log" 2>&1 &
pid=$!
n=0
while [ $n -lt "$for_s" ]; do
  sleep 1
  n=$((n + 1))
  if ! kill -0 $pid 2>/dev/null || ! pgrep -P $pid >/dev/null; then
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
code=0
if [ "$(uname)" = Darwin ]; then
  cat > "$at/place.js" <<'JS'
ObjC.import('AppKit')
ObjC.import('CoreGraphics')
function run(argv) {
  const all = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1, 0)))
  const ours = all.filter(w => w.kCGWindowOwnerPID == argv[0]).map(w => w.kCGWindowBounds)
  const b = ours.sort((a, b) => b.Width * b.Height - a.Width * a.Height)[0]
  return [b.X, b.Y, b.Width, $.NSScreen.mainScreen.backingScaleFactor].join(' ')
}
JS
  # measure [full]: X, Y, width and scale are those of the program's largest window.
  measure() {
    place=$(osascript -l JavaScript "$at/place.js" "$(pgrep -P $pid)")
    screencapture -x "$at/shot.png"
    sips -s format bmp "$at/shot.png" --out "$at/shot.bmp" >/dev/null
    # shellcheck disable=SC2086
    python3 "$here/buttons.py" "$at/shot.bmp" $place "$@" || code=1
  }
  measure
  if [ -n "${FULL:-}" ]; then
    echo "in full screen:"
    osascript -e 'tell application "System Events" to keystroke "f" using {command down, control down}' || code=1
    sleep 4
    measure full
  fi
  [ -z "${SHOT:-}" ] || cp "$at/shot.png" "$SHOT"
fi
pkill -P $pid
wait $pid 2>/dev/null
exit $code
