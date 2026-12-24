#!/bin/sh
# app.sh "PATH/Iceblood Notebook.app": copies the program into a folder of its own and starts it as the Finder does:
# without a file, then with one while it runs, then with one from the start. Needs a desktop, and the permission to
# record the screen, without which macOS doesn't tell the titles of windows.
set -eu
at=$(mktemp -d)
mkdir "$at/Some folder"
ditto "$1" "$at/Some folder/Iceblood Notebook.app"
app="$at/Some folder/Iceblood Notebook.app"
for name in first second; do printf 'select 1 as x;\n' > "$at/$name.sql"; done
cat > "$at/title.js" <<'JS'
ObjC.import('CoreGraphics')
function run(argv) {
  const all = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1, 0)))
  return all.filter(w => w.kCGWindowOwnerPID == argv[0] && w.kCGWindowName).map(w => w.kCGWindowName).join('\n')
}
JS
pid() { pgrep -f "$app/Contents/MacOS/iceblood-notebook" | head -1; }
stop() { p=$(pid || true); [ -z "$p" ] || { kill "$p"; sleep 2; }; }
trap stop EXIT

# shows TITLE: waits for a window with this title and for the engine.
shows() {
  n=0
  while [ $n -lt 20 ]; do
    sleep 1
    n=$((n + 1))
    p=$(pid || true)
    [ -n "$p" ] || continue
    title=$(osascript -l JavaScript "$at/title.js" "$p")
    case $title in "$1"*) pgrep -P "$p" >/dev/null && { echo "shows $1"; return; } ;; esac
  done
  echo "no window with the title $1, but: ${title:-none}" >&2
  find "$HOME/Library/Logs/DiagnosticReports" -name 'iceblood*' -newer "$at/title.js" -exec cat {} + 2>/dev/null >&2
  exit 1
}

open "$app"
shows "Untitled notebook"
open -a "$app" "$at/first.sql"
shows "first.sql"
stop
open -a "$app" "$at/second.sql"
shows "second.sql"
