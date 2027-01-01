"""Compare what Blood's THIRD-PARTY-NOTICES.md lists with THIRD_PARTY_NOTICES.md, for the toolchain that is installed."""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
# Entries of Blood's tests, benchmarks and packages that no build of iceblood is linked with.
ELSEWHERE = {"notcurses", "Project Wycheproof", "image-rs", "tree-sitter-javascript", "jsdiff", "OpenCode", "OpenTUI", "1BRC", "Zoekt",
             # The notebook isn't released for Linux.
             "wayland-protocols", "wlr-protocols (wlr-layer-shell)"}
NAMES = {"Brotli RFC 7932 static dictionary": "Brotli", "Unicode License V3": "Unicode Character Database"}

version = re.search(r'toolchain: "([^"]+)"', (ROOT / "workspace.blood").read_text())[1]
theirs = pathlib.Path.home() / f".blood/toolchains/v{version}/THIRD-PARTY-NOTICES.md"
entries = [h.split(" — ")[0] for h in re.findall(r"^## (.+)$", theirs.read_text(encoding="utf-8"), re.M)]
# The texts of licenses come last.
entries = entries[:entries.index("MIT License")]
ours = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
ours = ours[ours.index("## Blood\n"):ours.index("## DuckDB\n")]
missing = [e for e in entries if e not in ELSEWHERE and NAMES.get(e, e) not in ours]
missing += [f"v{version}"] if f"v{version}" not in ours else []
if missing:
    sys.exit(f"THIRD_PARTY_NOTICES.md, section Blood, doesn't name {', '.join(missing)}. If no build is linked with it, add it to ELSEWHERE in {__file__}.")
print(f"{len(entries)} notices of Blood {version} accounted for")
