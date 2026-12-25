#!/bin/bash
# notarize.sh RUN [--publish]: signs and notarizes the notebook's Mac app that the release workflow's run RUN built, as
# dist/iceblood-notebook-VERSION-macos-arm64.zip. --publish adds it to that version's GitHub release and updates the cask.
#
# Runs on a Mac with a Developer ID Application certificate in its keychain (or CODESIGN_IDENTITY) and notarytool's credentials
# stored as the profile NOTARY_PROFILE. Nothing is compiled here: the app is the one that CI tested.
set -euo pipefail
[ $# -ge 1 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
run=$1
publish=${2:-}
[ -z "$publish" ] || [ "$publish" = --publish ] || { echo "$0: unknown option $publish" >&2; exit 2; }
repo=nicosuave/iceblood
profile=${NOTARY_PROFILE:-sidequery-notarization}
cd "$(dirname "$0")/.."

identity=${CODESIGN_IDENTITY:-$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application:.*\)"/\1/p' | head -n 1)}
[ -n "$identity" ] || { echo "$0: no Developer ID Application certificate in the keychain" >&2; exit 1; }
xcrun notarytool history --keychain-profile "$profile" >/dev/null

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
gh run download "$run" -R "$repo" -n notebook-macos-arm64 -D "$work"
ditto -x -k "$work"/iceblood-notebook-*-macos-arm64.zip "$work"
app="$work/Iceblood Notebook.app"
codesign --verify --deep --strict "$app"
# iceblood VERSION (COMMIT)
read -r _ version commit <<<"$("$app/Contents/MacOS/iceblood" --version)"
commit=$(tr -d '()' <<<"$commit")
built=$(gh api "repos/$repo/actions/runs/$run" --jq .head_sha)
[[ -n $commit && $built == "$commit"* ]] || { echo "$0: the app is from $commit, the run from $built" >&2; exit 1; }
if [ -n "$publish" ]; then
  tagged=$(gh api "repos/$repo/commits/v$version" --jq .sha)
  [ "$tagged" = "$built" ] || { echo "$0: v$version is $tagged, the run is from $built" >&2; exit 1; }
fi

apps/notebook/mac/sign.sh "$app" "$identity"
ditto -c -k --keepParent "$app" "$work/submit.zip"
xcrun notarytool submit "$work/submit.zip" --keychain-profile "$profile" --wait
# These fail if Apple rejected it.
xcrun stapler staple "$app"
xcrun stapler validate "$app"
spctl -a -t exec -vv "$app"

mkdir -p dist
name=iceblood-notebook-$version-macos-arm64.zip
rm -f "dist/$name"
ditto -c -k --keepParent "$app" "dist/$name"
(cd dist && shasum -a 256 "$name" > "$name.sha256")
echo "dist/$name"

if [ -n "$publish" ]; then
  gh release upload "v$version" -R "$repo" "dist/$name" "dist/$name.sha256"
  gh api --method POST repos/nicosuave/homebrew-tap/dispatches -f event_type=update-formula \
    -f 'client_payload[formula]=iceblood' -f "client_payload[version]=$version" -f "client_payload[repo]=$repo"
fi
