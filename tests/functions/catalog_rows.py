"""catalog_rows.py BINARY: writes pkg/sql/function_rows.blood, the rows of duckdb_functions(), from DuckDB's own table.

Functions that BINARY doesn't have are left out, as are DuckDB's internal ones. Run it again after adding functions that
docs/functions-list.md doesn't have yet, or with a new DuckDB. A line has a function's fields, with tabs between them, and
its overloads in the last one: `¶` between overloads, `§` between their fields, `¦` between the items of lists."""
import collections, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, HERE = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..')
MISSING = re.compile(r"there is no function|there is no table|no table function|there is no column|not a window function|no window function|there is no pragma")
LEFT_OUT = re.compile(r'^(__|collate_|icu_collate_|python_|pandas_|arrow_|test_)')

built = set(re.findall(r'`([^`]+)`', '\n'.join(l for l in open(os.path.join(ROOT, 'docs', 'functions-list.md'), encoding='utf-8') if l.startswith('Built'))))
rows = duckdb.sql("""select function_name, function_type, schema_name, alias_of, description, stability, has_side_effects, extension_name, examples, categories,
    return_type, parameters, parameter_types, varargs from duckdb_functions() where internal and function_type <> 'pragma'""").fetchall()

def has(name):
    if name in built or name == 'duckdb_functions': return True
    if LEFT_OUT.match(name): return False
    if not re.match(r'^[a-z_][a-z_0-9]*$', name): return True
    for call in (f'{name}()', f'{name}(1)', f"{name}('a')", f"{name}('a', 'b')", f'{name}(1, 1, 1)', f'* from {name}()', f"* from {name}('a')"):
        r = subprocess.run([BIN, 'select ' + call], capture_output=True, text=True, encoding='utf-8')
        if not MISSING.search(r.stderr): return True
    return False

names = sorted({r[0] for r in rows})
with ThreadPoolExecutor(4) as pool: kept = {n for n, ok in zip(names, pool.map(has, names)) if ok}
print('left out:', ' '.join(n for n in names if n not in kept and not LEFT_OUT.match(n)))

def item(x): return '' if x is None else str(x).replace('\n', ' ').replace('\t', ' ')
# VERSION is the only one that says something else here than in DuckDB.
OURS = {'version': 'Returns the version of iceblood and the commit that it was built from: iceblood 0.1.0 (15bc42b0)'}
def many(xs): return '¦'.join(map(item, xs or []))
lines = collections.OrderedDict()
for r in sorted(rows, key=lambda r: (r[0], r[1])):
    if r[0] not in kept or 'BIGNUM' in str(r): continue
    side = '' if r[6] is None else str(r[6]).lower()
    # An alias has the text of what it stands for.
    head = '\t'.join([*map(item, r[:4]), OURS.get(r[0], item(r[4])), item(r[5]), side, item(r[7]), many(r[8]), many(r[9])])
    lines.setdefault(head, []).append('§'.join([item(r[10]), many(r[11]), many(r[12]), item(r[13])]))
text = '\n'.join(h + '\t' + '¶'.join(o) for h, o in lines.items())
assert not re.search('[¶§¦]', ''.join(''.join(map(str, r)) for r in rows))

def quoted(s): return '"' + s.replace('\\', '\\\\').replace('"', '\\"').replace('$', '$$').replace('\n', '\\n').replace('\t', '\\t') + '"'
parts, part = [], ''
for line in text.split('\n'):
    if len(part) + len(line) > 6000: parts.append(part); part = ''
    part += line + '\n'
parts.append(part)
parts[-1] = parts[-1].rstrip('\n')
with open(os.path.join(ROOT, 'pkg', 'sql', 'function_rows.blood'), 'w', encoding='utf-8', newline='\n') as f:
    f.write(f"/// The rows of `duckdb_functions()`, from DuckDB {duckdb.__version__}. tests/functions/catalog_rows.py writes this file and has its form.\nnamespace sql\n\n")
    f.write(f"const FUNCTION_ROWS: [str; {len(parts)}] = [\n" + ''.join(f'    {quoted(p)},\n' for p in parts) + ']\n')
print(len(kept), 'functions,', sum(map(len, lines.values())), 'rows,', len(text), 'characters')
