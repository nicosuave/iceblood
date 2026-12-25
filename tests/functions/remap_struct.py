"""remap_struct.py BINARY [SEED] [N]: N random calls of remap_struct, compared with DuckDB.

Values are nested up to four levels of structs, lists and maps, with NULLs at each. The target drops, reorders, renames, casts and adds fields. DuckDB 2.0.1
fails with an internal error on some rows that are NULL; those are counted apart."""
import json
import pathlib
import random
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'logic'))
import engines
import texts

VALUES = {'INTEGER': ['1', '-7', '2147483647'], 'VARCHAR': ["'a'", "'12'", "''"], 'BIGINT': ['5::BIGINT'], 'DOUBLE': ['1.5::DOUBLE']}


class Calls:
    """Types are a name of `VALUES`, ('struct', [(name, type)]), ('list', type) or ('map', type), whose keys are INTEGER."""

    def __init__(self, seed):
        self.random = random.Random(seed)

    def chance(self, p):
        return self.random.random() < p

    def type(self, depth):
        kind = 'value' if depth > 2 else self.random.choices(['value', 'struct', 'list', 'map'], [50, 25, 15, 10])[0]
        if kind == 'value':
            return self.random.choice(list(VALUES))
        if kind == 'struct':
            return kind, [(name, self.type(depth + 1)) for name in self.random.sample('abcdef', self.random.randint(1, 3))]
        return kind, self.type(depth + 1)

    def value(self, t):
        if self.chance(.15):
            return f'NULL::{written(t)}'
        if isinstance(t, str):
            return self.random.choice(VALUES[t])
        if t[0] == 'struct':
            return '{' + ', '.join(f"'{name}': {self.value(inner)}" for name, inner in t[1]) + '}'
        if t[0] == 'list':
            return f"[{', '.join(self.value(t[1]) for _ in range(self.random.randint(0, 3)))}]::{written(t)}"
        entries = ', '.join(f'{key}: {self.value(t[1])}' for key in self.random.sample(range(9), self.random.randint(0, 2)))
        return f'MAP {{{entries}}}::{written(t)}'

    def default(self, t):
        if t[0] == 'struct' and self.chance(.6):
            return '{' + ', '.join(f"'{name}': {self.default(inner)}" for name, inner in t[1]) + '}'
        return self.value(t)

    def remap(self, t):
        """A target for the nested type `t`, the mapping and the defaults, if it needs any."""
        if t[0] == 'struct':
            fields, mapping, defaults = [], [], []
            for i, (name, inner) in enumerate(self.random.sample(t[1], self.random.randint(1, len(t[1])))):
                target, (to, how, default) = self.random.choice('pqr') + str(i), self.field(inner)
                fields.append((target, to))
                mapping.append(f"'{target}': " + pair(name, how))
                if default:
                    defaults.append(f"'{target}': {default}")
            for i in range(self.random.choice([0, 0, 1, 2])):
                added = self.type(1)
                fields.insert(self.random.randint(0, len(fields)), (f'n{i}', added))
                defaults.append(f"'n{i}': {self.default(added)}")
            return ('struct', fields), f"{{{', '.join(mapping)}}}", f"{{{', '.join(defaults)}}}" if defaults else None
        to, how, default = self.field(t[1])
        name, keys = ('list', '') if t[0] == 'list' else ('value', "'key': 'key', ")
        return (t[0], to), f"{{{keys}'{name}': {pair(name, how)}}}", f"{{'{name}': {default}}}" if default else None

    def field(self, t):
        if not isinstance(t, str) and self.chance(.8):
            return self.remap(t)
        if t == 'INTEGER' and self.chance(.4):
            return self.random.choice(['VARCHAR', 'BIGINT', 'DOUBLE']), None, None
        return t, None, None

    def query(self):
        t = ('struct', [(name, self.type(1)) for name in self.random.sample('abcdef', self.random.randint(1, 4))])
        if self.chance(.2):
            t = (self.random.choice(['list', 'map']), self.type(1))
        to, mapping, defaults = self.remap(t)
        rows = ', '.join(f'({i}, {self.value(t)}::{written(t)})' for i in range(self.random.randint(1, 4)))
        return f"SELECT i, remap_struct(x, NULL::{written(to)}, {mapping}, {defaults or 'NULL'}) AS r, typeof(r) FROM (VALUES {rows}) t(i, x) ORDER BY i"


def pair(name, how):
    return f"'{name}'" if how is None else f"ROW('{name}', {how})"


def written(t):
    if isinstance(t, str):
        return t
    if t[0] == 'struct':
        return f"STRUCT({', '.join(f'{name} {written(inner)}' for name, inner in t[1])})"
    return f'{written(t[1])}[]' if t[0] == 'list' else f'MAP(INTEGER, {written(t[1])})'


def main():
    seed, n = int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    folder = pathlib.Path(tempfile.mkdtemp(prefix='remap_struct_'))
    # A DuckDB that had an internal error can't be opened again in the same process, so each has a folder of its own.
    make = {'iceblood': lambda: engines.Iceblood(sys.argv[1], folder / 'tables', 2000, 2, 20),
            'DuckDB': lambda: engines.DuckDB(pathlib.Path(tempfile.mkdtemp(dir=folder)), 20)}
    running = {name: start() for name, start in make.items()}
    calls, wrong, internal = Calls(seed), 0, 0
    for _ in range(n):
        q, said = calls.query(), {}
        for name in running:
            try:
                said[name] = running[name].run(q)[1]
            except (engines.Failed, texts.Unwritten) as e:
                said[name] = str(e).split('\n')[0]
                if said[name].startswith(('INTERNAL', 'FATAL')):
                    said[name] = None
            except (engines.Crashed, engines.Hung) as e:
                said[name] = type(e).__name__
                running[name] = make[name]()
        if said['DuckDB'] is None:
            internal += 1
            running['DuckDB'] = make['DuckDB']()
        elif said['iceblood'] != said['DuckDB']:
            wrong += 1
            print('\n  '.join([q] + [f'{name:8} {json.dumps(answer, ensure_ascii=False)[:300]}' for name, answer in said.items()]))
    print(f'{n} calls, {wrong} differ, {internal} are internal errors in DuckDB')
    sys.exit(wrong > 0)


main()
