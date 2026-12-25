#!/bin/sh
# check.sh FOLDER: installs the .deb or .rpm in FOLDER on the distributions below, in Docker containers, and writes and reads
# a table with it. Also starts the program in the .tar.gz. RHEL 9 has the oldest glibc that all of them allow, 2.34.
set -eu
[ $# -gt 0 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
packages=$(cd "$1" && pwd)
check() {
  echo "== $1"
  docker run --rm -v "$packages:/packages:ro" "$1" sh -euc "$2"'
    cd "$(mktemp -d)"
    tar -xzf /packages/*.tar.gz && ./iceblood "select 40 + 2 as n" | grep -x 42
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
