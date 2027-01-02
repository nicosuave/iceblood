#!/bin/sh
# stamp.sh COMMAND...: runs a build that knows its commit, as in
#
#   pkg/version/stamp.sh blood build iceblood.main --release -o iceblood
#
# Blood can't hand a build a value or run a program in one, so this writes the commit into commit.blood and empties it again
# afterwards. Without git, or outside of a clone, the build says "unknown commit", as one without this script does. In a clone
# that git can't read, such as one built in a container without git, it warns with the reason.
set -eu
[ $# -gt 0 ] || { echo "usage: $0 COMMAND..." >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
write() {
  text=$(sed "s/^priv const COMMIT: str = \".*\"/priv const COMMIT: str = \"$1\"/" "$here/commit.blood")
  printf '%s\n' "$text" > "$here/commit.blood"
}
write ""
commit=
# The sources of a release may lie in a clone of something else.
if reason=$(git -C "$here" ls-files --error-unmatch commit.blood 2>&1 >/dev/null); then
  commit=$(git -C "$here" rev-parse --short=8 HEAD)
  [ -z "$(GIT_OPTIONAL_LOCKS=0 git -C "$here" status --porcelain --untracked-files=no)" ] || commit="$commit, modified"
elif [ -e "$here/../../.git" ]; then
  printf '%s: the build will say "unknown commit", git failed:\n%s\n' "$0" "$reason" >&2
fi
trap 'write ""' EXIT
trap 'exit 130' INT TERM
write "$commit"
"$@"
