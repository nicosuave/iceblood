"""Writes `lean/verify/Spec/JobLight.lean`, what the three programs have to compute, from `queries.sql`. Nothing in it comes from the
programs but the types of their arguments and results, so a proof can't be made easier by changing what it says.

    spec.py Generated/JobLight.lean > Spec/JobLight.lean
"""
import pathlib
import re
import sys

# The columns of each table that the queries read, each with the field of the program's struct that holds it.
TABLES = {
    "title": ("titles", {"id": "movie", "production_year": "id"}),
    "movie_info": ("infos", {"movie_id": "movie", "id": "id", "info_type_id": "kind"}),
    "movie_info_idx": ("ratings", {"movie_id": "movie", "id": "id", "info_type_id": "kind"}),
    "cast_info": ("casts", {"movie_id": "movie", "id": "id"}),
    "movie_companies": ("companies", {"movie_id": "movie", "id": "id"}),
    "movie_keyword": ("keywords", {"movie_id": "movie", "id": "id"}),
}
LIMIT = "2^64"

here = pathlib.Path(__file__).parent
generated = pathlib.Path(sys.argv[1]).read_text()
blood = (here / "joblight.blood").read_text()
fields = {name: re.findall(r"«(\w+)» : (.+)", body) for name, body in re.findall(r"structure (\w+) where\n((?:  «.*\n)+)", generated)}


def signature(query):
    """The program's parameters with their row types, and the row type of its result."""
    names = re.search(rf"pub fn {query}\((.*?)\)", blood)[1]
    names = [part.split(":")[0].strip() for part in names.split(", ")]
    run = re.search(rf"^namespace {query}$.*?^def run (.*?) : Result (\w+) := do", generated, re.M | re.S)
    types = re.findall(r"\(List (\w+)\)", run[1])
    assert len(names) == len(types), query
    return dict(zip(names, types)), re.fullmatch(r"\(List (\w+)\)", fields[run[2]][0][1])[1]


def camel(table):
    first, *rest = table.split("_")
    return first + "".join(map(str.capitalize, rest))


def integers(n):
    return "[" + ", ".join([".integer"] * n) + "]"


queries = {}
for name, text in re.findall(r"^-- (\w+)\n(.*?);", (here / "queries.sql").read_text(), re.M | re.S):
    columns, tables, conditions = re.fullmatch(r"select (.*?) from (.*?) where (.*)", " ".join(text.split())).groups()
    queries[name] = (
        columns.split(", "),
        dict(reversed(t.split()) for t in tables.split(", ")),
        [re.fullmatch(r"(\S+) ([=<>]) (\S+)", c).groups() for c in conditions.split(" and ")],
        *signature(name),
    )
row_types = {}
for *_, parameters, _ in queries.values():
    for parameter, kind in parameters.items():
        assert row_types.setdefault(parameter, kind) == kind

out = ["""/- Written by lean/queries/joblight/spec.py from queries.sql. Don't edit it: check.sh compares. -/
import Relational.QueryOutput
import Relational.SQLNotation
import Generated.JobLight

namespace JobLight

inductive Table where"""]
out.append("  | " + " | ".join(map(camel, TABLES)))
out.append("deriving DecidableEq, Fintype\n\ninstance : Schema where\n  Rel := Table\n  attrs")
for table, (_, columns) in TABLES.items():
    out.append(f"    | .{camel(table)} => [" + ", ".join(f'⟨"{c}", .integer⟩' for c in columns) + "]")
out.append("")
out += [f"abbrev {table} : Table := .{camel(table)}" for table in TABLES]
out.append("")
everything = " ".join(f"({parameter} : List {row_types[parameter]})" for parameter, _ in TABLES.values())
out.append(f"def database {everything} : Database where\n  fact")
for table, (parameter, columns) in TABLES.items():
    values = ", ".join(f"x.{field}.toInt" for field in columns.values())
    out.append(f"    | .{camel(table)} => ({parameter}.map fun x => (({values}) : DBTuple {integers(len(columns))})).toFinset")

for name, (columns, tables, conditions, parameters, row) in queries.items():
    number = name[1:]

    def value(term):
        if re.fullmatch(r"-?\d+", term):
            return term
        alias, column = term.split(".")
        return f"{alias}.{TABLES[tables[alias]][1][column]}.toInt"

    arguments = " ".join(parameters)
    binders = " ".join(f"({p} : List {kind})" for p, kind in parameters.items())
    sql = " ".join(f"{table} {alias}," for alias, table in tables.items()).rstrip(",")
    out.append(f"\ndef query{number} : Query :=\n  sql⟦ SELECT {', '.join(columns)}\n       FROM {sql}")
    out.append("       WHERE " + " AND ".join(" ".join(c) for c in conditions) + " ⟧")
    sorts = integers(len(columns))
    got = [field for field, _ in fields[row]]
    assert len(got) == len(columns), name
    out.append(f"\n/-- A row of the program's result. -/\ndef row{number} (r : {row}) : DBTuple {sorts} := (" + ", ".join(f"r.{f}.toInt" for f in got) + ")")
    out.append(f"\n/-- The rows of the SQL query with duplicates: every combination of rows that meets the conditions. -/")
    out.append(f"def answer{number} {binders} : List (DBTuple {sorts}) :=")
    *outer, last = [(alias, TABLES[table][0]) for alias, table in tables.items()]
    for alias, parameter in outer:
        out.append(f"  {parameter}.flatMap fun {alias} =>")
    test = " ∧ ".join(f"{value(a)} {op} {value(b)}" for a, op, b in conditions)
    out.append(f"  ({last[1]}.filter fun {last[0]} => decide ({test})).map fun {last[0]} =>\n    (" + ", ".join(map(value, columns)) + ")")
    sizes = "".join(f"{p}.length < {LIMIT} → " for p in parameters).rstrip()
    names = " ".join(parameter for parameter, _ in TABLES.values())
    out.append(f"""
/-- If the inputs and the answer fit in memory, the program ends without a trap, returns exactly the rows of the answer, each as often
    as there, and as a set they are the query's output in LeanDB's semantics. -/
def Q{number}Correct : Prop :=
  ∀ {names}, {sizes}
    (answer{number} {arguments}).length < {LIMIT} →
    ∃ out, q{number}.run {arguments} = pure out ∧ (out.items.map row{number}).Perm (answer{number} {arguments}) ∧
      (out.items.map row{number}).toFinset = query{number}.output (database {names})""")
out.append("\nend JobLight")
print("\n".join(out))
