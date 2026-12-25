"""The versions of the engines in a benchmark, asked from the programs that run it. Each script prints them above its results."""
import subprocess

PACKAGE = "import importlib.metadata, sys; print(importlib.metadata.version(sys.argv[1]))"


def program(path):
    """The first line that `path --version` prints. `path` may have arguments after spaces."""
    p = subprocess.run([*path.split()[:1], "--version"], capture_output=True, text=True, timeout=60)
    text = (p.stdout.strip() or p.stderr.strip()).splitlines()
    if p.returncode or not text:
        raise SystemExit(f"{path} --version doesn't name a version, so its results couldn't be labeled")
    return text[0]


def package(python, name):
    """The version of a package that the interpreter `python` has."""
    p = subprocess.run([python, "-c", PACKAGE, name], capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise SystemExit(f"{python} has no package {name}: {p.stderr.strip()[-200:]}")
    return p.stdout.strip()


def line(versions):
    """The line that belongs above a table, from {name: version}."""
    return "Versions: " + ", ".join(v if v.lower().startswith(n.lower()) else f"{n} {v}" for n, v in versions.items())
