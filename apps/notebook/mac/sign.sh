#!/bin/sh
# sign.sh APP IDENTITY: signs the app and the engine in it with the hardened runtime. The identity - is an ad hoc signature.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 APP IDENTITY" >&2; exit 2; }
time=--timestamp
[ "$2" != - ] || time=--timestamp=none
codesign --force --options runtime $time --sign "$2" --identifier io.github.nicosuave.iceblood "$1/Contents/MacOS/iceblood"
codesign --force --options runtime $time --sign "$2" "$1"
codesign --verify --deep --strict "$1"
