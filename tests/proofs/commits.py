#!/usr/bin/env python3
"""Proves that a commit through a REST catalog is never lost, doubled or misreported. See README.md.

    commits.py [--driver PROGRAM] [--breaks]

Unlike the model in pkg/ledger/commit_model_tests.blood, which goes through every state within its bounds, this proof is by
induction and has no bounds: any number of snapshots, of requests under way, of drafts by the client and of changes by others.

The table and the client are relations over snapshots and drafts. INVARIANT holds at the beginning, and Z3 shows for each step that
if it held before, it holds after. What the client concludes from the table's metadata isn't modeled: commits/driver.blood runs
`standing`, `verdict` and `must_look` of pkg/ledger/settle.blood on every kind of argument, and the proof uses their answers.
"""
import argparse
import itertools
import pathlib
import subprocess
import sys
import tempfile

import z3

import plans

HERE = pathlib.Path(__file__).resolve().parent
Int, Bool = z3.IntSort(), z3.BoolSort()
And, Or, Not, If, Implies = z3.And, z3.Or, z3.Not, z3.If, z3.Implies
STEPS = SEND, WAIT, LOOK, MADE, UNSURE, FAILED = range(6)
HEARD = GRANTED, CONFLICT, REFUSED, LOST = range(4)

# The id of the snapshot of each of the client's drafts. No other writer uses it, nor another draft.
ours, whose, is_ours = z3.Function('ours', Int, Int), z3.Function('whose', Int, Int), z3.Function('is_ours', Int, Bool)
d, e, s = z3.Ints('d e s')
FACTS = [z3.ForAll(d, And(is_ours(ours(d)), whose(ours(d)) == d))]


class State:
    """Functions of a snapshot: whether it is there, its parent, its sequence number, and whether it has a draft's rows. Of a draft:
    what it is based on, its sequence number, whether a request for it may still arrive, whether it was ever granted, and
    whether its files were removed."""
    RELATIONS = dict(there=(Int, Bool), parent=(Int, Int), seq=(Int, Int), has=(Int, Int, Bool), base=(Int, Int), number=(Int, Int), flying=(Int, Bool), made=(Int, Bool), gone=(Int, Bool))
    VALUES = ('main', 'last', 'draft', 'sent', 'heard', 'step')

    def __init__(s, **new):
        s.__dict__.update(new)

    @staticmethod
    def any():
        return State(**{k: z3.Function(k, *v) for k, v in State.RELATIONS.items()}, **{k: z3.Int(k) for k in State.VALUES})

    def but(s, **new):
        return State(**{**s.__dict__, **new})


def put(f, at, v):
    return lambda x: If(x == at, v, f(x))


def settled(t, d):
    """The client counts the draft as failed: it reported that, or wrote the rows again."""
    return Or(d < t.draft, And(d == t.draft, t.step == FAILED))


def all_(*vs, of):
    return z3.ForAll(list(vs), of)


INVARIANT = {
    # What a user relies on.
    'no snapshot names files that were removed': lambda t: all_(s, d, of=Implies(And(t.there(s), t.has(s, d)), Not(t.gone(d)))),
    'no snapshot has the rows twice': lambda t: all_(s, d, e, of=Implies(And(t.there(s), t.has(s, d), t.has(s, e)), d == e)),
    'a commit reported as made was made': lambda t: Implies(t.step == MADE, t.made(t.draft)),
    'a commit reported as failed, or written again, was not made': lambda t: all_(d, of=Implies(settled(t, d), Not(t.made(d)))),
    # What makes it so.
    'nor can it be any more': lambda t: all_(d, of=Implies(And(settled(t, d), t.flying(d)), t.last >= t.number(d))),
    'the branch is at a snapshot': lambda t: t.there(t.main),
    'numbers only grow': lambda t: all_(s, of=Implies(t.there(s), t.seq(s) <= t.last)),
    'a granted draft had its number': lambda t: all_(d, of=Implies(t.made(d), t.number(d) <= t.last)),
    'and nobody else has it': lambda t: all_(s, d, of=Implies(And(t.there(s), t.made(d), t.seq(s) == t.number(d)), s == ours(d))),
    'only a granted draft leaves traces': lambda t: all_(s, d, of=Implies(And(t.there(s), Or(s == ours(d), t.parent(s) == ours(d), t.has(s, d))), t.made(d))),
    'drafts to come': lambda t: all_(d, of=Implies(d > t.draft, Not(Or(t.made(d), t.flying(d), t.gone(d))))),
    'files go after a failure or with their snapshots': lambda t: all_(d, of=Implies(t.gone(d), Or(settled(t, d), t.made(d)))),
    'before the first request': lambda t: Implies(t.sent == 0, And(t.step == SEND, Not(t.flying(t.draft)), Not(t.made(t.draft)))),
    'the first request alone': lambda t: Implies(And(t.sent == 1, t.flying(t.draft)), Not(t.made(t.draft))),
    'the answer to the first request': lambda t: Implies(And(t.step == LOOK, t.sent == 1, Or(t.heard == CONFLICT, t.heard == REFUSED)), Not(Or(t.made(t.draft), t.flying(t.draft)))),
    'a grant that was heard': lambda t: Implies(And(t.step == LOOK, t.heard == GRANTED), t.made(t.draft)),
    'values': lambda t: And(t.sent >= 0, t.draft >= 0, t.heard >= 0, t.heard <= 3, t.step >= 0, t.step <= 5),
}


def first(t):
    """One snapshot, and a draft on top of it that wasn't sent."""
    return And(all_(s, of=t.there(s) == (s == 1)), Not(is_ours(1)), t.parent(1) == 0, Not(is_ours(0)), t.seq(1) == 1, all_(s, d, of=Not(t.has(s, d))), t.main == 1, t.last == 1,
               t.draft == 0, t.base(0) == 1, t.number(0) == 2, all_(d, of=Not(Or(t.flying(d), t.made(d), t.gone(d)))), t.sent == 0, t.heard == LOST, t.step == SEND)


# ---- the code's decisions

class Decisions:
    def __init__(self, text):
        self.standing, self.looks, self.verdicts = {}, {}, []
        for line in text.splitlines():
            what, rest = line.split(' ', 1)
            rest = rest.replace('Standing.', '').replace('Verdict.', '').replace('Heard.', '')
            if what == 'standing':
                n, x = rest.split()
                self.standing[tuple(int(n) >> i & 1 == 1 for i in range(8))] = x
            elif what == 'look':
                k, h, x = rest.split()
                self.looks[int(k), h] = x == 'true'
            else:
                args, x = rest.split(';')
                k, h, seen = args.split(' ', 2)
                self.verdicts.append((int(k), h, seen.split(',') if seen else [], x.strip()))

    def check(self):
        """What the induction uses about `verdict`, for a commit of any of up to three tables, which a catalog makes for all or none."""
        assert len(self.standing) == 256 and len(self.verdicts) == 12 * (1 + 6 + 36 + 216), 'the driver said too little'
        # On a branch the same holds as on `main`, and snapshots of others don't matter but for their numbers.
        bad = [f'standing of {k} is {v}' for k, v in self.standing.items() if v == 'error' or v != self.standing[(*k[:6], not k[6], k[7])] or v != self.standing[(*k[:7], not k[7])]]
        for k, h, seen, v in self.verdicts:
            if self.looks[k, h] != bool(seen):
                continue
            made = h == 'Made' or 'Made' in seen
            failed = k == 0 and h in ('Conflict', 'Refused') or 'Never' in seen or 'Outrun' in seen and h != 'Lost'
            if v == 'Made' and not made or v == 'Conflict' and not failed or v == 'Refused' and not (k == 0 and h == 'Refused'):
                bad.append(f'verdict on try {k}, {h}, {seen} is {v}')
        return bad

    def stands(self, t, what):
        """Whether `standing` says `what` of the client's draft in state `t`."""
        k = t.draft
        x = z3.Int('witness')
        facts = [t.there(ours(k)), z3.Exists(x, And(t.there(x), t.parent(x) == ours(k))), z3.Exists(x, And(t.there(x), t.seq(x) == t.number(k))), t.main != t.base(k), t.last >= t.number(k)]
        # Another table under the name says nothing, and is left out.
        return Or(*[And(*[f if on else Not(f) for f, on in zip(facts, row)]) for row, v in self.standing.items() if v == what and not row[5] and not row[6]])


# ---- steps: a name, what must hold before, and the state after

def steps(t, c):
    yield 'the client sends a request', t.step == SEND, t.but(flying=put(t.flying, t.draft, z3.BoolVal(True)), sent=t.sent + 1, step=z3.IntVal(WAIT))
    yield 'the client gives up waiting', t.step == WAIT, t.but(heard=z3.IntVal(LOST), step=z3.IntVal(LOOK))

    # A request arrives, now or long after the client gave up on it. Others for the same draft may still come.
    r, more, told, grants = z3.Int('r'), z3.Bool('more'), z3.Bool('told'), z3.Bool('grants')
    may = And(t.flying(r), Implies(told, And(r == t.draft, t.step == WAIT)), Implies(And(r == t.draft, t.sent == 1), Not(more)))
    after = t.but(flying=put(t.flying, r, more), step=If(told, LOOK, t.step))
    # The catalog refuses what doesn't fit, and may refuse anything else.
    yield 'the catalog refuses', And(may, Not(grants)), after.but(heard=If(told, If(t.main != t.base(r), CONFLICT, REFUSED), t.heard))
    yield 'the catalog grants', And(may, grants, t.main == t.base(r), t.last < t.number(r)), after.but(
        heard=If(told, GRANTED, t.heard), there=put(t.there, ours(r), z3.BoolVal(True)), parent=put(t.parent, ours(r), t.main), seq=put(t.seq, ours(r), t.number(r)),
        has=lambda x, y: If(x == ours(r), Or(t.has(t.main, y), y == r), t.has(x, y)), main=ours(r), last=t.number(r), made=put(t.made, r, z3.BoolVal(True)))

    # The client makes up its mind.
    looks = t.step == LOOK
    once = t.sent == 1
    yield 'the client reports success', And(looks, Or(t.heard == GRANTED, c.stands(t, 'Made'))), t.but(step=z3.IntVal(MADE))
    yield 'the client is in doubt', looks, t.but(step=z3.IntVal(UNSURE))
    yield 'the client asks again', And(looks, t.heard != GRANTED), t.but(step=z3.IntVal(SEND))
    fails = And(looks, Or(And(once, Or(t.heard == CONFLICT, t.heard == REFUSED)), c.stands(t, 'Never'), And(c.stands(t, 'Outrun'), t.heard != LOST)))
    removed = put(t.gone, t.draft, z3.BoolVal(True))
    yield 'the client reports a failure', fails, t.but(step=z3.IntVal(FAILED), gone=removed)
    n = t.draft + 1
    yield 'the client writes the rows again', fails, t.but(step=z3.IntVal(SEND), gone=removed, draft=n, base=put(t.base, n, t.main), number=put(t.number, n, t.last + 1), sent=z3.IntVal(0), heard=z3.IntVal(LOST))

    # Others. Their snapshots have some of the rows of the one they are made from.
    new, of, q, keeps, moves = z3.Int('new'), z3.Int('of'), z3.Int('q'), z3.Function('keeps', Int, Bool), z3.Bool('moves')
    yield 'another writer commits, to this branch or another', And(Not(is_ours(new)), Not(t.there(new)), t.there(of), q > t.last), t.but(
        there=put(t.there, new, z3.BoolVal(True)), parent=put(t.parent, new, of), seq=put(t.seq, new, q), has=lambda x, y: If(x == new, And(t.has(of, y), keeps(y)), t.has(x, y)), last=q, main=If(moves, new, t.main))
    yield 'the branch is moved to any snapshot', t.there(of), t.but(main=of)
    out, swept, last_with = z3.Function('out', Int, Bool), z3.Function('swept', Int, Bool), z3.Function('last_with', Int, Int)
    left = lambda x: And(t.there(x), Not(out(x)))
    yield 'snapshots expire, and files that no other names are removed', And(
        Not(out(t.main)), all_(d, of=Implies(swept(d), And(t.there(last_with(d)), t.has(last_with(d), d)))), all_(s, d, of=Implies(And(left(s), t.has(s, d)), Not(swept(d))))), t.but(
        there=left, gone=lambda y: Or(t.gone(y), swept(y)))


def ask(*facts, ms=20_000):
    s = z3.Solver()
    s.set('timeout', ms)
    s.add(*FACTS, *facts)
    return s.check()


def induction(c, stop=False):
    """What fails, as texts."""
    bad = c.check()
    if bad and stop:
        return bad, 0
    t = State.any()
    # Without this, everything would follow.
    if ask(first(t), ms=2000) == z3.unsat:
        bad.append('there is no first state')
    held = [f(t) for f in INVARIANT.values()]
    for name, f in INVARIANT.items():
        r = ask(first(t), Not(f(t)))
        if r != z3.unsat:
            bad.append(f'at the beginning, {name}: {r}')
    count = 0
    for step, may, after in steps(t, c):
        # A step that can't happen would prove nothing.
        if ask(*held, may, ms=2000) == z3.unsat:
            bad.append(f'never: {step}')
        for name, f in INVARIANT.items():
            r = ask(*held, may, Not(f(after)))
            count += 1
            if VERBOSE: print(step, '|', name, r, flush=True)
            if r != z3.unsat:
                bad.append(f'after "{step}", "{name}": {"may fail" if r == z3.sat else "no proof"}')
                if stop:
                    return bad, count
    return bad, count


VERBOSE = False
BREAKS = [
    ("if s.seq == new[0].1 { taken = true }", "if s.seq >= new[0].1 { taken = true }"),
    ("if (now.doc.long(\"last-sequence-number\") ?? 0) >= new[0].1 { return .Doubtful }", "if (now.doc.long(\"last-sequence-number\") ?? 0) >= new[0].1 { return .Never }"),
    ("    .Pending\n}\n\n/// Whether a branch", "    if moved_away(now, x.needs_, x.updates).len() > 0 { .Never } else { .Pending }\n}\n\n/// Whether a branch"),
    ("if k == 0 && heard == .Conflict { return .Conflict }", "if heard == .Conflict { return .Conflict }"),
    ("if heard == .Conflict { .Unsure } else { .Again }", "if heard == .Conflict { .Conflict } else { .Again }"),
    ("if made && never { return .Unsure }", "if heard == .Lost && k > 1 { return .Conflict }"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--driver', help='a driver that is already built')
    ap.add_argument('--breaks', action='store_true', help='check that seeded bugs are found')
    ap.add_argument('-v', action='store_true')
    a = ap.parse_args()
    global VERBOSE
    VERBOSE = a.v
    run = lambda program: Decisions(subprocess.run([program], capture_output=True, text=True, check=True).stdout)
    with tempfile.TemporaryDirectory() as tmp:
        into = pathlib.Path(tmp)
        if a.breaks:
            plans.copy(into, 'ledger', HERE / 'commits' / 'driver.blood')
            f = into / 'pkg/ledger/settle.blood'
            text, missed = f.read_text(), 0
            for old, new in BREAKS:
                if text.count(old) != 1:
                    sys.exit(f'settle.blood has {text.count(old)} places like: {old}')
                f.write_text(text.replace(old, new))
                bad, _ = induction(run(plans.compile_driver(into, 'ledger')), stop=True)
                missed += not bad
                print(f'{"found" if bad else "MISSED":8} {new.strip()[:110]}\n         {bad[0] if bad else ""}', flush=True)
            print(f'{len(BREAKS) - missed} of {len(BREAKS)} seeded bugs found')
            return 1 if missed else 0
        if not a.driver:
            plans.copy(into, 'ledger', HERE / 'commits' / 'driver.blood')
        bad, count = induction(run(a.driver or plans.compile_driver(into, 'ledger')))
    print(*bad, sep='\n')
    print(f'{count} steps of the induction, {len(bad)} not proved')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
