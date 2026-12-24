"""Fails when Blood's linter finds something that known.txt doesn't list. See README.md."""
import collections, json, os, pathlib, subprocess, sys

HERE = pathlib.Path(__file__).parent
KNOWN = HERE / "known.txt"
ROOT = HERE.parent.parent


def lint():
    done = subprocess.run(["blood", "lint", "--json"], cwd=ROOT, capture_output=True, text=True)
    try:
        return json.loads(done.stdout)["findings"]
    except (ValueError, KeyError):
        sys.exit(f"blood lint gave no findings to read:\n{done.stdout[:2000]}\n{done.stderr[:2000]}")


def place(f):
    # What is wrong with a whole declaration comes without a file.
    return f["span"]["file"].replace("\\", "/") if f.get("span") else f["def_name"]


def ours(where):
    # The packages that tests depend on, such as Blood's `verify`, are linted too.
    if where.startswith(".blood/"):
        return False
    return "/" in where or any((ROOT / top / where.split(".")[0]).is_dir() for top in ("pkg", "apps"))


def read_known():
    known = collections.Counter()
    for line in KNOWN.read_text().splitlines() if KNOWN.exists() else []:
        where, rule, count = line.rsplit(" ", 2)
        known[where, rule] = int(count)
    return known


def write_known(known):
    KNOWN.write_text("".join(f"{where} {rule} {n}\n" for (where, rule), n in sorted(known.items()) if n))


def main(args):
    if args not in ([], ["--write"], ["--raise"]):
        sys.exit("usage: run.py [--write | --raise]")
    groups = collections.defaultdict(list)
    for f in lint():
        if ours(place(f)):
            groups[place(f), f["rule"]].append(f)
    found = collections.Counter({key: len(fs) for key, fs in groups.items()})
    known = read_known()
    if args:
        write_known(found if args == ["--write"] else found | known)
        return 0
    more = [key for key in sorted(groups) if found[key] > known[key]]
    for where, rule in more:
        print(f"{where}: {found[where, rule]} of {rule}, {known[where, rule]} allowed. One of these is new:")
        for f in groups[where, rule]:
            at = f"{where}:{f['span']['line']}:{f['span']['col']}" if f.get("span") else where
            print(f"  {at}: {f['message']}\n    fix: {f.get('suggestion', '')}")
            if os.environ.get("GITHUB_ACTIONS") and f.get("span"):
                print(f"::error file={where},line={f['span']['line']}::{rule}: {f['message']}")
    fewer = sum(max(n - found[key], 0) for key, n in known.items())
    print(f"{sum(found.values())} findings, {len(more)} places with more than known.txt allows, {fewer} fewer than it allows.")
    return 1 if more else 0


sys.exit(main(sys.argv[1:]))
