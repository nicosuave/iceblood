#!/usr/bin/env python3
"""Proves the theorems in theorems/ about the engine's compiled code. See README.md.

    prove.py [-k PART] [--list] [--breaks] [--keep DIR]

Each file theorems/NAME.blood joins a copy of the package pkg/NAME, so that it reaches private functions. Its functions
`prove_*` return whether a property holds for their arguments. Blood compiles the package to LLVM IR, and symbolic.py shows
with Z3 that they return true, and never trap, for every value of every argument.

A counterexample is run on the compiled program before it is reported. `--breaks` puts the bugs of breaks.txt into the copy,
one at a time, and fails if the theorems named there still hold.
"""
import argparse
import itertools
import multiprocessing.pool
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

import z3

import symbolic

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
THEOREM = re.compile(r'^pub fn (prove_\w+)\(([^)]*)\) -> bool', re.M)


CHECK = re.compile(r'^pub fn (check_\w+)\(\) -> bool\b', re.M)

# Functions whose code a proof doesn't look into, but for those that establish what it uses instead, which are named here.
# GROWING: a finite number of arguments, all of which a `check_` function goes through. The least and greatest argument, and the
# least and greatest result. The result grows with the argument.
GROWING = {
    ('tabular', 'month_in_era'): ('check_month_in_era', 0, 146_096, -23_638, -18_839),
}
# The same for a last argument of any value, where the others are the same in all calls of the theorem that may use it, with the
# least and greatest result.
ORDERED = {
    ('tabular', 'time_part'): ('prove_part_order', ('prove_time_parts', 'prove_time_far'), -10**12, 10**12),
}
# ANY: any function of numbers of so many bits, the same wherever it is called.
ANY = {
    ('tabular', 'mix'): ('prove_mix', 32),
    ('tabular', 'finish'): ('prove_finish', 32),
}
# UNDONE: the same, but for a first argument of 0 the second one can be told from the result.
UNDONE = {('exec', 'mix'): ('prove_mix_undone', 64)}
# EITHER: only decides how something is done, so that what follows must hold whatever it answers.
EITHER = {('exec', 'tells_apart')}
# Sizes that are smaller in the copy, so that few keys fill a table, make it grow and leave Z3 few places to tell apart.
SMALLER = {
    'exec': [
        ('groups.blood', 'const LEAST_SLOTS: u64 = 16_384', 'const LEAST_SLOTS: u64 = 8'),
        ('index.blood', 'bits_for(rows * 8) }, 16), 28)', 'bits_for(rows * 8) }, 3), 28)'),
        ('run.blood', 'const FEW_ROWS: u64 = 16_384', 'const FEW_ROWS: u64 = 128'),
        ('build.blood', 'const WIDE_BUILD: u64 = 65_536', 'const WIDE_BUILD: u64 = 4'),
        ('merge.blood', 'const SPLIT_GROUPS: u64 = 32_768', 'const SPLIT_GROUPS: u64 = 2'),
        ('vector.blood', 'const BATCH: u64 = 4096', 'const BATCH: u64 = 64'),
        ('vector.blood', 'const WORDS: u64 = 64', 'const WORDS: u64 = 1'),
    ],
}
OPAQUE = [*GROWING, *ORDERED, *ANY, *UNDONE, *EITHER]


CASES = re.compile(r'^/// Cases: (.*)\n(?:@overflow.*\n)?pub fn (prove_\w+)', re.M)


def members():
    """The packages under pkg/. All are copied, as one may use another that it doesn't declare."""
    return re.findall(r'"pkg/([^"]+)"', (ROOT / 'workspace.blood').read_text())


def toolchain():
    return re.search(r'toolchain: "([^"]+)"', (ROOT / 'workspace.blood').read_text())[1]


def theorems(name):
    """The theorems of a file: names and parameters."""
    out = {}
    for m in THEOREM.finditer((HERE / 'theorems' / f'{name}.blood').read_text()):
        out[m[1]] = [tuple(x.strip().split(': ')) for x in m[2].split(',') if x.strip()]
    return out


def cases(name):
    """For each theorem, the values of some parameters to go through one after another, as lists of a dict and what is left:
    Z3 is faster with each of a few types than with all at once. The last one leaves out these values, so nothing is lost."""
    named = {}
    for m in CASES.finditer((HERE / 'theorems' / f'{name}.blood').read_text()):
        named[m[2]] = {p.split()[0]: [int(x) for x in p.split()[1:]] for p in m[1].split(';')}
    out = {}
    for t in theorems(name):
        each = named.get(t, {})
        out[t] = [dict(zip(each, x)) for x in itertools.product(*each.values())] + ([each] if each else [])
    return out


def workspace(name, into):
    """Copies the packages, with the theorems and a main function that runs one on given arguments."""
    names = members()
    for n in names:
        # A package may lie in another one's directory.
        shutil.copytree(ROOT / 'pkg' / n, into / 'pkg' / n, ignore=shutil.ignore_patterns('*_tests.blood', '.blood'), dirs_exist_ok=True)
        f = into / 'pkg' / n / 'package.blood'
        text = re.sub(r',?\s*test_deps:\s*\[.*?\]', '', f.read_text(), flags=re.S)
        if n == name:
            # The main function takes arguments, which a package without capabilities can't.
            text = re.sub(r'\n    (test_)?caps: \[.*?\]', '', text)
            text = re.sub(r'\n    batches: \[.*?\n    \]', '', text, flags=re.S)
            end = text.rindex('}')
            body = re.sub(r'\bffi: Ffi \{ symbols: \[', 'ffi: Ffi { symbols: ["prove_*", ', text[:end])
            text = body.rstrip().rstrip(',') + f'\n    entry: "{name}.main"\n' + ('' if 'ffi: Ffi' in body else '    ffi: Ffi { symbols: ["prove_*"] }\n') + '}\n'
        f.write_text(text)
    for file, old, new in SMALLER.get(name, []):
        f = into / 'pkg' / name / file
        if f.read_text().count(old) != 1:
            sys.exit(f'{name}/{file} has no single {old}')
        f.write_text(f.read_text().replace(old, new))
    (into / 'workspace.blood').write_text('Workspace {\n    members: [' + ', '.join(f'"pkg/{n}"' for n in names) + f']\n    toolchain: "{toolchain()}"\n}}\n')
    text = (HERE / 'theorems' / f'{name}.blood').read_text()
    text = THEOREM.sub(lambda m: f'@export("{m[1]}")\n' + m[0], text)
    main = ['@overflow(wrap)', 'priv fn zz_number(s: str) -> i64 {', '    let n: i64 = 0', "    for c in std.bytes.of_str(s) { if c != '-' { n = n * 10 + (c - 48).to_i64() } }",
            '    if s.len() > 0 && std.bytes.of_str(s)[0] == 45 { -n } else { n }', '}', '', 'pub fn main() -> u8 {', '    provide { std.sys.SystemEnv, std.sys.SystemStdio, std.sys.MemFs, std.tasks.PoolTasks } {', '        let a: Vec<str> = std.os.args()',
            '        let x: Vec<i64> = []', '        for i in 1..a.len() { x.push(zz_number(a[i])) }',
            '        for _ in 0..32 { x.push(0) }', '        let name: str = if a.len() > 0 { a[0].clone() } else { "" }', '        let ok: bool = true']
    for t, ps in theorems(name).items():
        args = ', '.join(f'x[{i}] != 0' if p[1] == 'bool' else f'x[{i}]' + ('' if p[1] == 'i64' else f'.to_{p[1]}()') for i, p in enumerate(ps))
        main.append(f'        if name == "{t}" {{ ok = {t}({args}) }}')
    for t in checks(name):
        main.append(f'        if name == "{t}" {{ ok = {t}() }}')
    main += ['        if ok { 0 } else { 1 }', '    }', '}', '']
    (into / 'pkg' / name / 'zz_theorems.blood').write_text(text + '\n' + '\n'.join(main))


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(' '.join(map(str, cmd)) + '\n' + r.stdout + r.stderr)
    return r.stdout


def checks(name):
    return CHECK.findall((HERE / 'theorems' / f'{name}.blood').read_text())


def growing(least, most, low, high):
    """The model of an opaque function: a new variable for each argument, no less than those of lesser arguments."""
    def call(ex, s, v):
        x = symbolic.bv(v[-1], 64)
        if not ex.holds(z3.And(x >= least, x <= most)):
            raise symbolic.Fault('an argument that the check leaves out')
        r = next((r for a, r in ex.opaque if a.eq(x)), None)
        if r is None:
            r = symbolic.fresh(64, 'result')
            ex.opaque.append((x, r))
        ex.solver.add(r >= low, r <= high)
        for a, q in ex.opaque:
            ex.solver.add(z3.Implies(a <= x, q <= r), z3.Implies(x <= a, r <= q))
        return r
    return call


def anything(name, bits, undone=False):
    def call(ex, s, v):
        sort = z3.BitVecSort(bits)
        r = z3.Function(name, *[sort] * (len(v) + 1))(*[symbolic.bv(x, bits) for x in v])
        if undone and symbolic.is_const(v[0]) and v[0] == 0:
            ex.solver.add(z3.Function(name + ' undone', sort, sort)(r) == symbolic.bv(v[1], bits))
        return r
    return call


def either(ex, s, v):
    return z3.FreshConst(z3.BoolSort(), 'either')


def compile_ir(name, into):
    """The package as LLVM IR in one module, optimized without vectorizing, with the runtime's functions left as calls."""
    run(['blood', 'build', f'{name}.main', '--release', '--emit', 'ir', '-o', into / 'ir'], into)
    linked = subprocess.run(['llvm-link', '-S', *sorted((into / 'ir').glob('*.ll'))], capture_output=True, text=True)
    if linked.returncode:
        sys.exit(linked.stderr)
    text = re.sub(r'^attributes #\d+ = .*$', lambda m: re.sub(r'\{ *\}', '{ "none" }', m[0].replace(' alwaysinline', '')), linked.stdout, flags=re.M)
    for p, f in OPAQUE:
        text = re.sub(rf'^(define .*@"blood\${p}_{p}\.{f}\$[^#\n]*)(#\d+)', r'\1noinline \2', text, flags=re.M)
    text = re.sub(r'^(define .*@"blood\$std\.rt\.[^#\n]*)(#\d+)', r'\1noinline \2', text, flags=re.M)
    (into / 'linked.ll').write_text(text)
    # What stays public keeps its parameters, which the models of the runtime count on.
    public = [*theorems(name), *re.findall(r'^define .*@"(blood\$std\.rt\.[^"]*)"', text, flags=re.M)]
    for p, f in OPAQUE:
        public += re.findall(rf'^define .*@"(blood\${p}_{p}\.{f}\$[^"]*)"', text, flags=re.M)
    (into / 'public.txt').write_text('\n'.join(public) + '\n')
    run(['opt', '-S', '-passes=internalize,globaldce,default<O1>,globaldce', '-vectorize-loops=false', '-vectorize-slp=false',
         '-internalize-public-api-file=public.txt', 'linked.ll', '-o', 'module.ll'], into)
    return (into / 'module.ll').read_text()


MODULES = {}


def symbols(module, name, params):
    f = module.function('@' + name)
    return [z3.Bool(p) if t == ('i', 1) else z3.BitVec(p, t[1]) for (t, _), (p, _) in zip(f.params, params)]


def show(value, kind):
    if kind == 'bool':
        return 'true' if value else 'false'
    n = int(kind[1:])
    return str(symbolic.signed(value, n) if kind[0] == 'i' else value)


def prove(path, name, params, timeout, case):
    """Runs in a process of its own. The outcome, and a counterexample as texts."""
    if path not in MODULES:
        MODULES[path] = symbolic.Module(pathlib.Path(path).read_text())
    module = MODULES[path]
    args = symbols(module, name, params)
    assuming = []
    if case and any(type(v) is list for v in case.values()):
        at = {p: a for (p, _), a in zip(params, args)}
        assuming.append(z3.Or(*[z3.And(*[at[p] != (z3.BoolVal(v == 1) if z3.is_bool(at[p]) else v) for v in vs]) for p, vs in case.items()]))
    else:
        args = [case.get(p, a) for (p, _), a in zip(params, args)]
    start = time.time()
    models = symbolic.RUNTIME | {f'blood${p}_{p}.{f}$': growing(*x[1:]) for (p, f), x in GROWING.items()}
    models |= {f'blood${p}_{p}.{f}$': growing(-(1 << 63), (1 << 63) - 1, *x[2:]) for (p, f), x in ORDERED.items() if name in x[1]}
    models |= {f'blood${p}_{p}.{f}$': anything(f, x[1]) for (p, f), x in ANY.items() if x[0] != name}
    models |= {f'blood${p}_{p}.{f}$': anything(f, x[1], True) for (p, f), x in UNDONE.items() if x[0] != name}
    models |= {f'blood${p}_{p}.{f}$': either for p, f in EITHER}
    ex = symbolic.Executor(module, models, timeout_ms=timeout * 1000)
    ex.opaque = []
    try:
        r = ex.prove('@' + name, args, symbolic.as_bool, assuming)
    except symbolic.Unknown as e:
        return name, 'unknown', str(e), None, ex.result.paths, time.time() - start
    return name, 'proved' if r.why is None else 'refuted', r.why, r.counterexample and [show(v, p[1]) for v, p in zip(r.counterexample, params)], r.paths, time.time() - start


def replay(program, name, params, example):
    """Runs the compiled program on a counterexample: whether the theorem is false there too, and what happened."""
    r = subprocess.run([program, name, *[{'true': '1', 'false': '0'}.get(x, x) for x in example]], capture_output=True, text=True)
    if r.returncode == 0:
        return False, 'true, so the proof fails for what it leaves out about the code'
    return True, 'false' if r.returncode == 1 else 'stops: ' + r.stderr.strip()[:200]


def one(job):
    return job[-1], prove(*job)


def attempt(pkg, into, wanted, timeout):
    """Compiles the copy of a package in `into` and proves the wanted theorems. Yields a name, whether it holds, and a text."""
    compile_ir(pkg, into)
    program = into / 'program'
    run(['blood', 'build', f'{pkg}.main', '--release', '-o', program], into)
    def run_check(t):
        start = time.time()
        r = subprocess.run([program, t], capture_output=True, text=True)
        return t, r.returncode == 0, f'every value run, {time.time() - start:.1f} s' if r.returncode == 0 else 'false ' + r.stderr.strip()[:200]
    # Threads do, as each only waits for a program.
    with multiprocessing.pool.ThreadPool() as pool:
        yield from pool.imap_unordered(run_check, filter(wanted, checks(pkg)))
    todo = {t: p for t, p in theorems(pkg).items() if wanted(t)}
    left, spent, paths = {t: len(cases(pkg)[t]) for t in todo}, dict.fromkeys(todo, 0.0), dict.fromkeys(todo, 0)
    jobs = [(str(into / 'module.ll'), t, p, timeout, c) for t, p in todo.items() for c in cases(pkg)[t]]
    # Leaving this block stops what still runs.
    with multiprocessing.Pool() as pool:
        for c, (name, what, why, example, n, took) in pool.imap_unordered(one, jobs):
            if left[name] < 0:
                continue
            left[name] -= 1
            spent[name] += took
            paths[name] += n
            if what != 'proved':
                left[name] = -1
                text = f'{what}: {why}' + (f' (case {c})' if c and not any(type(v) is list for v in c.values()) else '')
                if example:
                    real, says = replay(program, name, todo[name], example)
                    text += '\n         ' + ', '.join(f'{p} = {x}' for (p, _), x in zip(todo[name], example)) + f'\n         the compiled program: {says}'
                    text = text if real else text.replace('refuted', 'unknown', 1)
                yield name, False, text
            elif left[name] == 0:
                yield name, True, f'{len(cases(pkg)[name])} cases, {paths[name]} paths, {spent[name]:.1f} s'


def breaks():
    """The seeded bugs: package/file, the theorems of which one must fail, the code and what replaces it."""
    for part in (HERE / 'breaks.txt').read_text().split('\n\n'):
        lines = [x for x in part.splitlines() if x and not x.startswith('#')]
        if lines:
            place, *names = lines[0].split()
            old, _, new = '\n'.join(lines[1:]).partition('\n=>')
            yield place, names, old, new.removeprefix('\n')


def seeded(tmp, only, timeout):
    """Puts each bug of breaks.txt into a copy of its package. Fails if no theorem notices it."""
    missed = total = 0
    for i, (place, names, old, new) in enumerate(breaks()):
        pkg, file = place.split('/')
        if only not in f'{place} {names}':
            continue
        into = pathlib.Path(tmp) / f'break{i}'
        into.mkdir()
        workspace(pkg, into)
        f = into / 'pkg' / pkg / file
        text = f.read_text()
        if text.count(old) != 1:
            sys.exit(f'{place} has {text.count(old)} places like: {old}')
        f.write_text(text.replace(old, new))
        # A theorem that Z3 can't decide with the bug hasn't noticed it. One that is false has, even if its values only make it so
        # with another function in place of an opaque one, since it was proved like that without the bug.
        found = next((t for t, ok, why in attempt(pkg, into, lambda t: t in names, timeout) if not ok and (not why.startswith('unknown') or 'the compiled program' in why)), None)
        total += 1
        missed += not found
        print(f'{"found" if found else "MISSED":8} {place}: {new.strip()}  {found or ""}', flush=True)
        shutil.rmtree(into)
    print(f'{total - missed} of {total} seeded bugs found')
    return 1 if missed else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-k', default='', help='only theorems with this in package/name')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--breaks', action='store_true', help='check that seeded bugs are found')
    ap.add_argument('--keep', help='a directory for the copies and their IR')
    ap.add_argument('--timeout', type=int, default=300, help='seconds for one question to Z3')
    a = ap.parse_args()
    files = sorted(f.stem for f in (HERE / 'theorems').glob('*.blood'))
    if a.list:
        for pkg in files:
            print(*(f'{pkg}/{t}' for t in [*checks(pkg), *theorems(pkg)] if a.k in f'{pkg}/{t}'), sep='\n')
        return 0
    bad = total = 0
    with tempfile.TemporaryDirectory() as tmp:
        if a.breaks:
            return seeded(tmp, a.k, a.timeout)
        for pkg in files:
            if not any(a.k in f'{pkg}/{t}' for t in [*checks(pkg), *theorems(pkg)]):
                continue
            into = pathlib.Path(a.keep or tmp) / pkg
            shutil.rmtree(into, ignore_errors=True)
            into.mkdir(parents=True)
            workspace(pkg, into)
            for name, ok, text in attempt(pkg, into, lambda t: a.k in f'{pkg}/{t}', a.timeout):
                total += 1
                bad += not ok
                print(f'{"proved" if ok else "FAILED":8} {pkg}/{name}  {text}', flush=True)
    print(f'{total - bad} of {total} theorems proved')
    return 1 if bad or not total else 0


if __name__ == '__main__':
    sys.exit(main())
