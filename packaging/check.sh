#!/bin/sh
# check.sh FOLDER: installs the .deb and .rpm in FOLDER on the distributions below, in Docker containers, and writes and reads a table
# with each. Debian 12 and RHEL 9 have the oldest glibc that the packages allow, or nearly.
set -eu
[ $# -gt 0 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
packages=$(cd "$1" && pwd)
check() {
  echo "== $1"
  docker run --rm -v "$packages:/packages:ro" "$1" sh -euc "$2"'
    cd "$(mktemp -d)"
    iceblood --version
    iceblood --folder . "create table made (n int)"
    iceblood --folder . "insert into made values (40), (2)"
    iceblood --folder . "select sum(n) as n from made" | grep -x 42'
}
for image in debian:12 ubuntu:22.04 ubuntu:24.04; do
  check $image 'apt-get update -q >/dev/null; apt-get install -yq --no-install-recommends /packages/*.deb >/dev/null;'
done
for image in rockylinux:9 fedora:latest; do
  check $image 'dnf install -yq --setopt=install_weak_deps=False /packages/*.rpm >/dev/null;'
done
