#!/bin/sh
# linux.sh ICEBLOOD DRIVER [FOLDER]: puts that Linux binary and the ADBC driver into a .deb and an .rpm for the machine it runs on,
# in FOLDER (default dist/). Needs dpkg-deb and rpmbuild (Debian's packages dpkg and rpm).
set -eu
[ $# -ge 2 ] || { sed -n '2,3s/^# \{0,1\}//p' "$0" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
binary=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
driver=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
# Debian and RPM write a development version with a tilde: 0.2.0~dev0 comes before 0.2.0.
version=$("$binary" --version | awk '{ print $2 }' | tr - '~')
# The newest glibc symbol version that the two files name is the oldest glibc that can load both.
glibc=$(grep -aoh 'GLIBC_2\.[0-9]*' "$binary" "$driver" | sort -uV | tail -1 | cut -d_ -f2)
for file in "$binary" "$driver"; do
  if grep -aq GLIBC_ABI_DT_RELR "$file"; then
    echo "$file has packed relocations, which need glibc 2.36: build it with BLOOD_NO_RELR=1" >&2
    exit 1
  fi
done
out=${3:-dist}
mkdir -p "$out"
out=$(cd "$out" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
summary="Analytical SQL query engine for Apache Iceberg tables"
url=https://iceblood.org

deb=$work/deb
install -Dm755 "$binary" "$deb/usr/bin/iceblood"
# The dynamic loader looks in /usr/lib, and in /usr/lib64 on Fedora and RHEL, so the driver loads by its name.
install -Dm644 "$driver" "$deb/usr/lib/libadbc_driver_iceblood.so"
install -Dm644 "$root/LICENSE" "$deb/usr/share/doc/iceblood/copyright"
install -Dm644 "$root/THIRD_PARTY_NOTICES.md" "$deb/usr/share/doc/iceblood/THIRD_PARTY_NOTICES.md"
arch=$(dpkg --print-architecture)
mkdir "$deb/DEBIAN"
cat > "$deb/DEBIAN/control" <<CONTROL
Package: iceblood
Version: $version
Architecture: $arch
Maintainer: nicosuave <nicosuave@users.noreply.github.com>
Installed-Size: $(du -sk "$deb/usr" | cut -f1)
Depends: libc6 (>= $glibc)
Recommends: ca-certificates
Section: database
Priority: optional
Homepage: $url
Description: $summary
 Queries Iceberg tables, Parquet, CSV and JSON files on object storage or disk,
 from an interactive shell, the command line or over HTTP. Includes the ADBC
 driver. On x86-64 it needs a processor with AVX2.
CONTROL
dpkg-deb --root-owner-group --build "$deb" "$out/iceblood_${version}_$arch.deb"

# rpmbuild would strip the binary and split off its debug information.
cat > "$work/iceblood.spec" <<SPEC
%global debug_package %{nil}
%global __os_install_post %{nil}
%global _build_id_links none
Name: iceblood
Version: $version
Release: 1
Summary: $summary
License: MIT
URL: $url
Requires: glibc >= $glibc
Recommends: ca-certificates
%description
Queries Iceberg tables, Parquet, CSV and JSON files on object storage or disk,
from an interactive shell, the command line or over HTTP. Includes the ADBC
driver. On x86-64 it needs a processor with AVX2.
%install
install -Dm755 "$binary" %{buildroot}/usr/bin/iceblood
install -Dm755 "$driver" %{buildroot}/usr/lib64/libadbc_driver_iceblood.so
install -Dm644 "$root/LICENSE" %{buildroot}/usr/share/licenses/iceblood/LICENSE
install -Dm644 "$root/THIRD_PARTY_NOTICES.md" %{buildroot}/usr/share/licenses/iceblood/THIRD_PARTY_NOTICES.md
%files
/usr/bin/iceblood
/usr/lib64/libadbc_driver_iceblood.so
%license /usr/share/licenses/iceblood/LICENSE
%license /usr/share/licenses/iceblood/THIRD_PARTY_NOTICES.md
SPEC
rpmbuild --quiet -bb --define "_topdir $work/rpm" --define "_rpmdir $out" \
  --define '_rpmfilename %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}.rpm' "$work/iceblood.spec"
