"""Checks the function reference, docs/functions/*.md, and writes its index, docs/functions-list.md. See README.md.

    python functions.py ICEBLOOD [--write]
"""
import json, pathlib, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DOCS = ROOT / "docs"
PAGES = ["text", "regex", "blob", "numeric", "datetime", "aggregate", "window", "list", "struct-map", "json", "geometry", "utility"]
iceblood = str(pathlib.Path(sys.argv[1]).resolve())
write = "--write" in sys.argv

# DuckDB's functions that tests/functions/list.py counts as built, but no form of which works.
NOT_BUILT = {"variant_group_array", "variant_group_object", "variant_to_parquet_variant"}
# Built functions that list.py leaves out, since collations have the same names.
UNLISTED = {"chr", "ln"}

BLOCK = re.compile(r"^```sql\n(.*?)^```\n(?:\n```text\n(┌.*?)^```\n)?", re.S | re.M)
EXAMPLE = re.compile(r"^(SELECT .*;)  +-- (.*)$")
SHOWN = re.compile(r"^`(.*)` → (.*)$")
CALL = re.compile(r"`(\w+)\(")


def run(folder, mode, sql):
    done = subprocess.run([iceblood, "--no-init", "--workers", "1", "--folder", folder, "--mode", mode, "--file", "/dev/stdin"],
                          input=sql, text=True, capture_output=True, timeout=60)
    return done.stdout, done.stderr.strip() if done.returncode else ""


def result(folder, sql):
    """The only value of a query as the pages show it: text in quotes, everything else as it is cast to text."""
    out, error = run(folder, "json", f"SELECT typeof(r) AS t, r::VARCHAR AS v FROM ({sql.rstrip(';')}) x(r);")
    if error:
        return "error: " + re.sub(r"^iceblood: (\d+:\d+: )?", "", error)
    try:
        rows = json.loads(out)
    except ValueError:
        rows = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    if len(rows) != 1:
        return f"{len(rows)} rows"
    t, v = rows[0]["t"], rows[0]["v"]
    return "NULL" if v is None else "'" + v.replace("'", "''") + "'" if t == "VARCHAR" else v


def cells(line):
    """The cells of a line of a table of functions: | `name(..)` | returns, unless all return the same | description | `call` → result |."""
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)[1:-1]] if line.startswith("| `") else []


def check(page):
    """Runs the examples of a page. Returns how many there are and what is wrong."""
    text = (DOCS / "functions" / f"{page}.md").read_text()
    wrong, asked = [], []
    with tempfile.TemporaryDirectory() as folder:
        table = ""
        for block in BLOCK.finditer(text):
            sql, drawn = block.groups()
            lines = sql.replace(";\n-- ", ";  -- ").splitlines()  # a result too wide for the line is on the next one
            if all(EXAMPLE.match(x) for x in lines):
                asked += [EXAMPLE.match(x).groups() for x in lines]
                continue
            out, error = run(folder, "duckbox", sql)
            if created := re.search(r"CREATE TABLE (\w+)", sql):
                table = " FROM " + created[1]
            if error or (drawn and drawn.strip() not in out):
                wrong.append(f"{sql}{error or out}")
        for line in text.splitlines():
            if (row := cells(line)) and (shown := SHOWN.match(row[-1])):
                asked.append((f"SELECT {shown[1]}{table if page == 'aggregate' else ''};", shown[2].strip("`")))
        with ThreadPoolExecutor(4) as pool:
            for (sql, shown), got in zip(asked, pool.map(lambda x: result(folder, x[0]), asked)):
                if got.strip("`") != shown:
                    wrong.append(f"{sql} shows {shown} and gives {got}")
    return len(asked), wrong


def entries(page):
    """The functions of a page as (names, anchor, first sentence of the description), by section."""
    text = re.sub(r"^```.*?^```$", "", (DOCS / "functions" / f"{page}.md").read_text(), flags=re.S | re.M)
    out, anchor, lines = [], "", text.splitlines()
    for i, line in enumerate(lines):
        if head := re.match(r"##+ (.*)", line):
            anchor = re.sub(r"[^\w\- ]", "", head[1].lower()).replace(" ", "-")
            if i + 2 < len(lines) and lines[i + 2].startswith(f"`{head[1]}"):
                rest = [x for x in lines[i + 2:i + 12] if x and not x.startswith(f"`{head[1]}")]
                also = re.findall(r"`(\w+)`", rest[0]) if rest[0].startswith("**Aliases**") else []
                about = rest[1] if also else rest[0]
                out.append(([head[1]] + also, anchor, first_sentence(about)))
        elif (row := cells(line)) and CALL.search(row[0]):
            about = row[-2] if SHOWN.match(row[-1]) else row[-1]
            out.append((CALL.findall(row[0]), anchor, first_sentence(about.replace("|", "\\|"))))
    return out


def first_sentence(text):
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    end = re.search(r"(?<!\be\.g)[.:](?= [A-Z`*]|$)", text)
    return text[:end.start()] if end else text


wrong = []
found = {}
index = """# Function index

<!-- Written by tests/docs/functions.py from the pages of docs/functions. -->

All functions with their aliases, by page. The pages have signatures, behavior for `NULL` and errors, and examples. iceblood has COUNT functions of DuckDB 2.0.1, leaving out collations, settings, and Postgres catalog functions; [Differences from DuckDB](functions.md) lists what works differently.

Table functions are described with their files: [`read_parquet`, `glob`, `read_text`, `read_blob`](parquet.md), [`read_csv`, `sniff_csv`](csv.md), [`read_json`, `read_ndjson`](json.md). Tables have [metadata tables](tables.md) and [maintenance procedures](maintenance.md).
"""
for page in PAGES:
    ran, bad = check(page)
    wrong += [f"docs/functions/{page}.md: {x}" for x in bad]
    title = re.match(r"# (.*)", (DOCS / "functions" / f"{page}.md").read_text())[1]
    index += f"\n## {title}\n\n| Function | Description |\n|---|---|\n"
    of_page = entries(page)
    for names, anchor, about in of_page:
        for n in names:
            if n in found:
                wrong.append(f"{n} is on {found[n]} and {page}")
            found[n] = page
        index += f"| {', '.join(f'[`{n}`](functions/{page}.md#{anchor})' for n in names)} | {about} |\n"
    print(f"{page}: {sum(len(x[0]) for x in of_page)} names, {ran} examples")

names = (ROOT / "pkg" / "engine" / "function_names.blood").read_text()
built = set(re.search(r'= "(.*)"', names)[1].split()) | UNLISTED
wrong += [f"{n} is in no page" for n in sorted(built - NOT_BUILT - set(found))]
wrong += [f"{n} is in {found[n]}.md, but not built" for n in sorted(NOT_BUILT & set(found))]
not_duckdb = {"xxhash64", "from_big_endian_64"}
index = index.replace("COUNT", f"{len(built - NOT_BUILT - not_duckdb)} of the {len(built - not_duckdb)}")
listing = DOCS / "functions-list.md"
if write:
    listing.write_text(index)
elif listing.read_text() != index:
    wrong.append("docs/functions-list.md isn't what --write makes")
for w in wrong:
    print(w)
sys.exit(1 if wrong else 0)
