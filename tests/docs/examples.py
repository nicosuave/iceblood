"""Runs the SQL examples of the documentation. See README.md.

    python examples.py ICEBLOOD [PAGE..]
"""
import pathlib, re, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "docs"
iceblood = str(pathlib.Path(sys.argv[1]).resolve())
pages = sys.argv[2:] or sorted(p.stem for p in (HERE / "setup").glob("*.sql"))
BLOCK = re.compile(r"(?:<!-- not run: ([^\n]*) -->\n)?^```sql\n(.*?)^```\n(?:\n```text\n(┌.*?)^```\n)?", re.S | re.M)


def run(folder, sql):
    """Runs statements in `folder`, which is also the working directory, and returns the results and the error, if any."""
    # Rows of tables without ORDER BY come in the workers' order.
    done = subprocess.run([iceblood, "--no-init", "--workers", "1", "--folder", "wh", "--mode", "duckbox", "--file", "/dev/stdin"],
                          input=sql, cwd=folder, text=True, capture_output=True, timeout=60)
    return done.stdout, done.stderr if done.returncode else ""


SNAPSHOT, TIME = "5781947118336215154", "2026-12-01 09:00:00"
failed = 0
for page in pages:
    text = (DOCS / f"{page}.md").read_text()
    ran = skipped = compared = 0
    setup = (HERE / "setup" / f"{page}.sql").read_text()
    with tempfile.TemporaryDirectory() as folder:
        _, error = run(folder, setup)
        if error:
            sys.exit(f"setup/{page}.sql: {error}")
        # The id and the time that the examples use stand for the first snapshot of the table that the setup file names.
        known = {"s3://bucket": "bucket", "gs://bucket": "bucket"}    # directories instead of object stores
        if table := re.match(r"-- first snapshot of (\S+)", setup):
            out, _ = run(folder, f"SELECT snapshot_id, strftime(committed_at + INTERVAL 1 MILLISECOND, '%Y-%m-%d %H:%M:%S.%f') FROM {table[1]}.snapshots ORDER BY committed_at LIMIT 1")
            known |= {SNAPSHOT: re.search(r"\d{15,}", out)[0], TIME: re.search(r"\d+-\d+-\d+ [\d:.]+", out)[0]}
        for block in BLOCK.finditer(text):
            reason, sql, expected = block.groups()
            if reason:
                skipped += 1
                continue
            line = text.count("\n", 0, block.start(2)) + 1
            out, error = run(folder, re.sub("|".join(known), lambda m: known[m[0]], sql))
            ran += 1
            if expected:
                compared += 1
            if error or (expected and expected.strip() not in out):
                failed += 1
                print(f"docs/{page}.md:{line}: {error or 'another result:' + chr(10) + out}")
    print(f"{page}: {ran} blocks ran, {compared} results compared, {skipped} skipped")
sys.exit(1 if failed else 0)
