"""Compare Blood's findings with the counts per declaration in known.txt."""
import collections, json, os, pathlib, re, shutil, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
KNOWN = HERE / "known.txt"
ROOT = HERE.parent.parent


def members(workspace):
    text = (workspace / "workspace.blood").read_text()
    paths = re.search(r"\bmembers:\s*\[([^]]*)\]", text)[1]
    paths = re.findall(r'"([^"]+)"', paths)
    if not paths or any(not re.fullmatch(r"(apps|pkg|extensions)(/[A-Za-z0-9_-]+)+", p) for p in paths):
        sys.exit(f"Expected explicit package directories in {workspace}/workspace.blood")
    return paths


def package_name(path):
    text = (path / "package.blood").read_text()
    return re.search(r'\bPackage\s*\{\s*name:\s*"([^"]+)"', text)[1]


def lint(workspace, env=None):
    done = subprocess.run(["blood", "lint", "--json"], cwd=workspace, env=env, capture_output=True, text=True)
    return parse_report(workspace, done)


def parse_report(workspace, done):
    try:
        report = json.loads(done.stdout)
        # Blood exits 1 for warnings, even when all of them are allowed.
        if done.returncode == int(report["warnings"] > 0) and report.get("errors", 0) == 0:
            return report["findings"]
    except (ValueError, KeyError, TypeError):
        pass
    sys.exit(f"blood lint in {workspace} failed ({done.returncode}):\n{done.stdout[:2000]}\n{done.stderr[:2000]}")


def source(f):
    return f["span"]["file"].replace("\\", "/") if f.get("span") else None


def owned(findings, packages):
    # A declaration can have no span. Its namespace comes from the manifest, not the directory.
    names = tuple(package_name(ROOT / p) + "." for p in packages)
    paths = tuple(p + "/" for p in packages)
    for f in findings:
        path = source(f)
        if (path and path.startswith(paths)) or (not path and f["def_name"].startswith(names)):
            yield f


def stage(app, workspace):
    # The app builds assemble separate workspaces to keep UI and site dependencies out of the engine.
    # Keep their lint stores warm without changing a build in progress.
    manifest = ROOT / app / "workspace"
    files = {name: manifest / name for name in ("workspace.blood", "package.lock")}
    for package in members(manifest):
        folder = ROOT / package
        sources = folder.glob("*.blood") if package == app else folder.rglob("*.blood")
        for src in sources:
            files[src.relative_to(ROOT)] = src
    # The browser build includes every desktop source, plus its own entry points and FFI manifest.
    overlay = {}
    if app == "apps/notebook":
        for src in (ROOT / app / "web").glob("*.blood"):
            dest = pathlib.Path(app) / src.name
            files[dest] = src
            overlay[dest.as_posix()] = src.relative_to(ROOT).as_posix()
    for top in ("apps", "pkg"):
        for old in (workspace / top).rglob("*.blood"):
            if old.relative_to(workspace) not in files:
                old.unlink()
    for name, src in files.items():
        dest = workspace / name
        if not dest.exists() or dest.read_bytes() != src.read_bytes():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
    return overlay


def app_findings(items, app, overlay):
    for f in owned(items, [app]):
        if source(f) in overlay:
            f["span"]["file"] = overlay[source(f)]
        yield f


def findings():
    yield from owned(lint(ROOT), members(ROOT))
    env = os.environ.copy()
    env.pop("BLOOD_DB", None)
    for name in ("site", "notebook"):
        app = "apps/" + name
        workspace = ROOT / "target" / "lint" / name
        overlay = stage(app, workspace)
        subprocess.run(["blood", "pkg", "fetch"], cwd=workspace, env=env, check=True)
        # The root workspace already accounts for the packages these apps import.
        yield from app_findings(lint(workspace, env), app, overlay)


def read_known(path):
    known = collections.Counter()
    for line in path.read_text().splitlines() if path.exists() else []:
        where, rule, count = line.rsplit(" ", 2)
        known[where, rule] = int(count)
    return known


def write_known(path, known):
    path.write_text("".join(f"{where} {rule} {n}\n" for (where, rule), n in sorted(known.items()) if n))


def check(items, mode=None, path=KNOWN):
    groups = collections.defaultdict(list)
    for f in items:
        groups[f["def_name"] or source(f), f["rule"]].append(f)
    found = collections.Counter({key: len(fs) for key, fs in groups.items()})
    known = read_known(path)
    if mode:
        # Lines that a pull request drops conflict with what others change beside them, so only --tidy does it.
        write_known(path, found if mode == "--tidy" else known | found)
        return 0
    more, fewer = found - known, known - found
    for where, rule in sorted(more):
        print(f"{where}: {found[where, rule]} of {rule}, {known[where, rule]} allowed. One of these is new:")
        for f in groups[where, rule]:
            at = f"{source(f)}:{f['span']['line']}:{f['span']['col']}" if f.get("span") else where
            print(f"  {at}: {f['message']}\n    fix: {f.get('suggestion', '')}")
            if os.environ.get("GITHUB_ACTIONS") and f.get("span"):
                print(f"::error file={source(f)},line={f['span']['line']}::{rule}: {f['message']}")
    for (where, rule), n in sorted(fewer.items()):
        print(f"{where}: {n} unused allowance(s) for {rule}")
    if fewer:
        print("These don't fail the check. Leave them in: see tests/lint/README.md.")
    print(f"{sum(found.values())} findings, {sum(more.values())} new, {sum(fewer.values())} fewer.")
    return int(bool(more))


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--write"], ["--tidy"]):
        sys.exit("usage: run.py [--write | --tidy]")
    sys.exit(check(findings(), mode=sys.argv[1] if len(sys.argv) > 1 else None))
