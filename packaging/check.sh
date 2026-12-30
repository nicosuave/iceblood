#!/bin/sh
# check.sh FOLDER: installs the .deb or .rpm in FOLDER on the distributions below, in Docker containers, and writes and reads
# a table with the command and with the ADBC driver. Also starts both from the .tar.gz. RHEL 9 has the oldest glibc that all of
# them allow, 2.34.
set -eu
[ $# -gt 0 ] || { sed -n '2,4s/^# \{0,1\}//p' "$0" >&2; exit 2; }
packages=$(cd "$1" && pwd)
tests=$(cd "$(dirname "$0")/../tests/adbc" && pwd)
check() {
  echo "== $1"
  docker run --rm -v "$packages:/packages:ro" -v "$tests:/tests:ro" "$1" sh -euc "$2"'
    $python -m venv /tmp/venv
    /tmp/venv/bin/pip install -q --only-binary=:all: adbc_driver_manager pyarrow
    cd "$(mktemp -d)"
    tar -xzf /packages/*.tar.gz && ./iceblood "select 40 + 2 as n" | grep -x 42
    /tmp/venv/bin/python /tests/installed.py "$PWD/libadbc_driver_iceblood.so" "$PWD/iceblood"
    iceblood --version
    iceblood --folder . "create table made (n int)"
    iceblood --folder . "insert into made values (40), (2)"
    iceblood --folder . "select sum(n) as n from made" | grep -x 42
    /tmp/venv/bin/python /tests/installed.py adbc_driver_iceblood'
}
for image in debian:12 ubuntu:22.04 ubuntu:24.04; do
  check $image 'python=python3; apt-get update -q >/dev/null
    apt-get install -yq --no-install-recommends /packages/*.deb python3-venv >/dev/null;'
done
# Rocky's own python3 is 3.9, older than the driver manager supports.
check rockylinux:9 'python=python3.12; dnf install -yq --setopt=install_weak_deps=False /packages/*.rpm python3.12 >/dev/null;'
check fedora:latest 'python=python3; dnf install -yq --setopt=install_weak_deps=False /packages/*.rpm python3 >/dev/null;'
