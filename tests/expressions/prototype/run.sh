#!/bin/sh
# run.sh: builds the prototype in a worktree of its own and runs it on messages and documents of events.py. The engine's workspace isn't changed.
set -e
here=$(cd "$(dirname "$0")" && pwd)
root=$(git -C "$here" rev-parse --show-toplevel)
work=$(mktemp -d)
trap 'git -C "$root" worktree remove --force "$work/tree"; rm -rf "$work"' EXIT
git -C "$root" worktree add -q --detach "$work/tree" HEAD
mkdir "$work/tree/apps/proto"
cp "$here/main.blood" "$here/bits.blood" "$here/package.blood" "$work/tree/apps/proto/"
cp "$here/many.blood" "$work/tree/pkg/json/"
sed -i 's/^priv fn Walk\.\(next_key\|take\)(/pub fn Walk.\1(/' "$work/tree/pkg/json/text.blood"
sed -i 's|^ *"apps/iceblood",|&\n        "apps/proto",|' "$work/tree/workspace.blood"
(cd "$here/.." && python3 -c "
import duckdb, sys
from events import make
con = duckdb.connect()
for column, n, name in (('msg', 400000, 'messages'), ('js', 150000, 'documents')):
    con.execute(f\"COPY (SELECT {column} FROM '{make()}' WHERE {column} IS NOT NULL LIMIT {n}) TO '{sys.argv[1]}/{name}.txt' (FORMAT csv, HEADER false, QUOTE '', ESCAPE '', DELIMITER '\\x01')\")
" "$work")
cd "$work/tree"
blood pkg fetch >/dev/null 2>&1 || true
blood build proto.main --release -o "$work/proto"
cd "$work" && ./proto
