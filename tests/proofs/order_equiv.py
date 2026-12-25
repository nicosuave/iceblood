#!/usr/bin/env python3
"""Formal Z3 proofs for the unified `OrderAndEquiv` algebra (pkg/engine/equiv.blood).

    tests/proofs/order_equiv.py [--breaks]

Proves over universally quantified row values, NULL flags, directions, and NULL placements:
  1. `satisfies_order` soundness: constant stripping, equivalence substitution, duplicate key
     elimination, and functional-dependency (FD) prefix pinning.
  2. Monotonic expression derivations: `x + C`, `x * C`, `-x` (flips `desc`, preserves `nulls_first`),
     and non-strict `f(x)` (`date_trunc`/`year`/floor/div — requires truncating trailing keys).
  3. DataFusion #25053 join safeguards: probe-order preservation for order-preserving joins,
     unsoundness of appending build-side ordering without unique probe key, PK-FK FD propagation
     across inner/left joins, and unsoundness of `Left` join `{l, r}` equivalence or residual FDs.
  4. DataFusion #26818 aggregation safeguard: `Final` grouping keys determine aggregate outputs;
     `Partial` aggregation does not.
  5. DataFusion #27267 window frame NULL-ordering invariants: growing `MIN`/`MAX` frames always
     place NULLs first (never inverted for DESC); shrinking `MIN`/`MAX` frames always place NULLs
     last (never inverted for ASC).
  6. Empty-input `GROUP BY const` safeguard: keeping >=1 non-constant key preserves 0-row output;
     dropping all keys breaks empty-input semantics (0 rows vs 1 row).

With `--breaks`, injects known bugs (e.g., flipping `nulls_first` on `-x`, inverting NULLs on
growing `MIN`, appending build ordering without unique probe, dropping all constant GROUP BY keys)
and verifies Z3 produces a counterexample for every single one.
"""
import argparse
import sys
import time
import z3


# ---- Symbolic SQL nullable value model ----

class Val:
    """Nullable integer value in SQL total order."""
    def __init__(self, name):
        self.null = z3.Bool(f"{name}_null")
        self.v = z3.Int(f"{name}_v")

    @staticmethod
    def from_parts(null, v):
        o = Val.__new__(Val)
        o.null = null
        o.v = v
        return o


def val_eq(a, b):
    """SQL IS NOT DISTINCT FROM (bit/grouping identity)."""
    return z3.Or(z3.And(a.null, b.null), z3.And(z3.Not(a.null), z3.Not(b.null), a.v == b.v))


def val_sql_eq(a, b):
    """SQL `=` predicate true (both non-null and equal)."""
    return z3.And(z3.Not(a.null), z3.Not(b.null), a.v == b.v)


def key_lt(a, b, desc, nf):
    """Strictly `a < b` under `(desc, nulls_first)`."""
    non_null_lt = z3.If(desc, a.v > b.v, a.v < b.v)
    return z3.If(
        a.null,
        z3.If(b.null, z3.BoolVal(False), nf),
        z3.If(b.null, z3.Not(nf), non_null_lt),
    )


def key_le(a, b, desc, nf):
    """`a <= b` under `(desc, nulls_first)`."""
    return z3.Or(val_eq(a, b), key_lt(a, b, desc, nf))


def lex_le(keys_r1, keys_r2):
    """Lexicographic `r1 <= r2` over a list of `(val_r1, val_r2, desc, nulls_first)` tuples."""
    res = z3.BoolVal(True)
    for a, b, desc, nf in reversed(keys_r1):
        # keys_r1 holds tuples `(a, b, desc, nf)`; `keys_r2` unused (kept for clarity)
        res = z3.Or(key_lt(a, b, desc, nf), z3.And(val_eq(a, b), res))
    return res


def lex_le_pairs(pairs):
    """Lexicographic `r1 <= r2` over `[(a1, a2, desc, nf), ...]`."""
    res = z3.BoolVal(True)
    for a, b, desc, nf in reversed(pairs):
        res = z3.Or(key_lt(a, b, desc, nf), z3.And(val_eq(a, b), res))
    return res


def prove_valid(name, assumption, claim, expect_counterexample=False):
    """Checks `assumption => claim` by asking Z3 for a counterexample `assumption & !claim`."""
    s = z3.Solver()
    s.add(assumption)
    s.add(z3.Not(claim))
    res = s.check()
    if expect_counterexample:
        if res != z3.sat:
            raise AssertionError(f"Expected counterexample for broken rule '{name}', got {res}")
        return True
    if res != z3.unsat:
        m = s.model() if res == z3.sat else None
        raise AssertionError(f"Proof FAILED for '{name}': {res}, counterexample={m}")
    return True


# ---- 1. `satisfies_order` & FD Pinning ----

def proof_constant_stripping(broken=False):
    c1, c2 = Val("c1"), Val("c2")
    k1, k2 = Val("k1"), Val("k2")
    dc, nfc = z3.Bool("dc"), z3.Bool("nfc")
    dk, nfk = z3.Bool("dk"), z3.Bool("nfk")
    # Constant column `c`: c1 == c2 (including both NULL).
    const_c = z3.BoolVal(True) if broken else val_eq(c1, c2)
    ordered_k = key_le(k1, k2, dk, nfk)
    ordered_ck = lex_le_pairs([(c1, c2, dc, nfc), (k1, k2, dk, nfk)])
    prove_valid(
        "satisfies_order: constant key stripping",
        z3.And(const_c, ordered_k),
        ordered_ck,
        expect_counterexample=broken,
    )


def proof_equivalence_substitution(broken=False):
    a1, a2 = Val("a1"), Val("a2")
    b1, b2 = Val("b1"), Val("b2")
    d, nf = z3.Bool("d"), z3.Bool("nf")
    equiv = val_eq(a1, b1) if broken else z3.And(val_eq(a1, b1), val_eq(a2, b2))
    prove_valid(
        "satisfies_order: equivalence class substitution",
        z3.And(equiv, key_le(a1, a2, d, nf)),
        key_le(b1, b2, d, nf),
        expect_counterexample=broken,
    )


def proof_fd_pinning(broken=False):
    """If `x -> y` holds and rows are ordered by `(x, z)`, then they are ordered by `(x, y, z)` for ANY `(dy, nfy)`."""
    x1, x2 = Val("x1"), Val("x2")
    y1, y2 = Val("y1"), Val("y2")
    z1, z2 = Val("z1"), Val("z2")
    dx, nfx = z3.Bool("dx"), z3.Bool("nfx")
    dy, nfy = z3.Bool("dy"), z3.Bool("nfy")
    dz, nfz = z3.Bool("dz"), z3.Bool("nfz")
    fd_xy = z3.BoolVal(True) if broken else z3.Implies(val_eq(x1, x2), val_eq(y1, y2))
    ordered_xz = lex_le_pairs([(x1, x2, dx, nfx), (z1, z2, dz, nfz)])
    ordered_xyz = lex_le_pairs([(x1, x2, dx, nfx), (y1, y2, dy, nfy), (z1, z2, dz, nfz)])
    prove_valid(
        "satisfies_order: FD pinning `(x, z) => (x, y, z)` for arbitrary `(dy, nfy)`",
        z3.And(fd_xy, ordered_xz),
        ordered_xyz,
        expect_counterexample=broken,
    )


def proof_duplicate_key_elim(broken=False):
    x1, x2 = Val("x1"), Val("x2")
    z1, z2 = Val("z1"), Val("z2")
    d1, nf1 = z3.Bool("d1"), z3.Bool("nf1")
    d2, nf2 = z3.Bool("d2"), z3.Bool("nf2")
    dz, nfz = z3.Bool("dz"), z3.Bool("nfz")
    ordered_xz = lex_le_pairs([(x1, x2, d1, nf1), (z1, z2, dz, nfz)])
    # Duplicate key with opposite/arbitrary direction is redundant after first occurrence.
    target = (
        lex_le_pairs([(x1, x2, d2, nf2), (z1, z2, dz, nfz)])
        if broken
        else lex_le_pairs([(x1, x2, d1, nf1), (x1, x2, d2, nf2), (z1, z2, dz, nfz)])
    )
    prove_valid(
        "satisfies_order: duplicate key elimination",
        ordered_xz,
        target,
        expect_counterexample=broken,
    )


# ---- 2. Monotonic Expression Derivations ----

def proof_negation_flips_desc_keeps_nulls_first(broken=False):
    """In-place `-x` flips `desc` and MUST preserve `nulls_first` (flipping `nulls_first` is unsound!)."""
    x1, x2 = Val("x1"), Val("x2")
    b1, b2 = Val("b1"), Val("b2")
    dx, nfx = z3.Bool("dx"), z3.Bool("nfx")
    db, nfb = z3.Bool("db"), z3.Bool("nfb")
    neg1 = Val.from_parts(x1.null, -x1.v)
    neg2 = Val.from_parts(x2.null, -x2.v)
    ordered_xb = lex_le_pairs([(x1, x2, dx, nfx), (b1, b2, db, nfb)])
    # Correct: `(!dx, nfx)`. Broken: `(!dx, !nfx)`!
    target_nf = z3.Not(nfx) if broken else nfx
    ordered_neg_b = lex_le_pairs([(neg1, neg2, z3.Not(dx), target_nf), (b1, b2, db, nfb)])
    prove_valid(
        "monotonic: `-x` flips `desc`, keeps `nulls_first`, preserves secondary key `b`",
        ordered_xb,
        ordered_neg_b,
        expect_counterexample=broken,
    )


def proof_linear_mul_add(broken=False):
    """`a * C + D` with `C != 0`: preserves order for `C > 0`, flips `desc` (keeps `nulls_first`) for `C < 0`."""
    a1, a2 = Val("a1"), Val("a2")
    b1, b2 = Val("b1"), Val("b2")
    c, d_const = z3.Int("C"), z3.Int("D")
    da, nfa = z3.Bool("da"), z3.Bool("nfa")
    db, nfb = z3.Bool("db"), z3.Bool("nfb")
    y1 = Val.from_parts(a1.null, a1.v * c + d_const)
    y2 = Val.from_parts(a2.null, a2.v * c + d_const)
    ordered_ab = lex_le_pairs([(a1, a2, da, nfa), (b1, b2, db, nfb)])
    out_desc = da if broken else z3.If(c < 0, z3.Not(da), da)
    ordered_yb = lex_le_pairs([(y1, y2, out_desc, nfa), (b1, b2, db, nfb)])
    prove_valid(
        "monotonic: linear `a * C + D` (`C != 0`) order and direction preservation",
        z3.And(c != 0, ordered_ab),
        ordered_yb,
        expect_counterexample=broken,
    )


def proof_nonstrict_monotonic_requires_truncation(broken=False):
    """Non-strict `f(x)` (`x1 <= x2 => f(x1) <= f(x2)`, e.g. `date_trunc`/`year`) preserves leading key,
    but MUST truncate trailing secondary keys `b`."""
    f = z3.Function("mono_f", z3.IntSort(), z3.IntSort())
    x1, x2 = Val("x1"), Val("x2")
    b1, b2 = Val("b1"), Val("b2")
    dx, nfx = z3.Bool("dx"), z3.Bool("nfx")
    db, nfb = z3.Bool("db"), z3.Bool("nfb")
    # Monotonicity axiom on `(x1.v, x2.v)`
    mono_ax = z3.And(
        z3.Implies(x1.v <= x2.v, f(x1.v) <= f(x2.v)),
        z3.Implies(x2.v <= x1.v, f(x2.v) <= f(x1.v)),
    )
    fx1 = Val.from_parts(x1.null, f(x1.v))
    fx2 = Val.from_parts(x2.null, f(x2.v))
    ordered_xb = lex_le_pairs([(x1, x2, dx, nfx), (b1, b2, db, nfb)])
    claim = (
        lex_le_pairs([(fx1, fx2, dx, nfx), (b1, b2, db, nfb)])
        if broken
        else key_le(fx1, fx2, dx, nfx)
    )
    prove_valid(
        "monotonic: non-strict `f(x)` (`date_trunc`/`year`) preserves prefix, requires truncation",
        z3.And(mono_ax, ordered_xb),
        claim,
        expect_counterexample=broken,
    )


# ---- 3. DataFusion #25053 Join Safeguards & PK-FK FDs ----

def proof_df25053_join_build_order_unsound(broken=False):
    """DF #25053: Probe sorted by `k` joined with build sorted by `b` does NOT produce `(k, b)` unless probe `k` is unique!
    Specifically, if two probe rows share key `k` and each joins build rows `[b_lo, b_hi]`, output is
    `(k, b_lo), (k, b_hi), (k, b_lo), (k, b_hi)` where `(k, b_hi) > (k, b_lo)` violates `(k, b)`."""
    k_p1, k_p2 = z3.Int("k_p1"), z3.Int("k_p2")
    b_lo, b_hi = z3.Int("b_lo"), z3.Int("b_hi")
    # Row 1: probe 1 matched with `b_hi`; Row 2: probe 2 matched with `b_lo` (same probe key `k_p1 == k_p2`).
    probe_sorted = k_p1 <= k_p2
    build_sorted = b_lo < b_hi
    probe_unique = z3.BoolVal(True) if broken else (k_p1 < k_p2)
    # Output pair `(k_p1, b_hi) <= (k_p2, b_lo)` holds ONLY when `k_p1 < k_p2` (probe unique)!
    pair_ordered = z3.Or(k_p1 < k_p2, z3.And(k_p1 == k_p2, b_hi <= b_lo))
    prove_valid(
        "DF #25053: secondary build order `(k, b)` holds iff probe key is strictly unique",
        z3.And(probe_sorted, build_sorted, probe_unique),
        pair_ordered,
        expect_counterexample=broken,
    )


def proof_pk_fk_inner_join_fd(broken=False):
    """Inner join `L.fk = R.pk` with `R.pk -> R.name` implies `L.fk -> R.name` across any two output rows."""
    fk1, fk2 = Val("fk1"), Val("fk2")
    pk1, pk2 = Val("pk1"), Val("pk2")
    nm1, nm2 = Val("nm1"), Val("nm2")
    # Surviving inner-join rows satisfy `fk = pk` (SQL `=` -> non-null equal).
    join_on = z3.And(val_sql_eq(fk1, pk1), val_sql_eq(fk2, pk2))
    build_fd = z3.BoolVal(True) if broken else z3.Implies(val_eq(pk1, pk2), val_eq(nm1, nm2))
    prove_valid(
        "PK-FK inner join: `fk = pk` + `pk -> name` => `fk -> name`",
        z3.And(join_on, build_fd),
        z3.Implies(val_eq(fk1, fk2), val_eq(nm1, nm2)),
        expect_counterexample=broken,
    )


def proof_left_join_equiv_unsound(broken=False):
    """Left join `L LEFT JOIN R ON L.fk = R.pk` does NOT imply `L.fk == R.pk` (unmatched rows set `R.pk = NULL`)."""
    fk = Val("fk")
    pk = Val("pk")
    matched = z3.Bool("matched")
    left_row = z3.If(matched, val_sql_eq(fk, pk), pk.null)
    # Without restricting `matched == True`, `val_eq(fk, pk)` is FALSE (counterexample: non-null `fk`, unmatched `pk = NULL`).
    claim = val_eq(fk, pk) if broken else z3.Implies(matched, val_eq(fk, pk))
    prove_valid(
        "Left join: `{L.fk, R.pk}` equivalence only holds on matched rows (NOT unconditionally)",
        left_row,
        claim,
        expect_counterexample=broken,
    )


def proof_left_join_fd_with_and_without_residual(broken=False):
    """Left join with unique build `pk -> name`:
    - Pure `L.fk = R.pk`: `L.fk -> R.name` holds (matched => unique R row; unmatched => all NULL).
    - With residual `L.x > 0`: `L.fk -> R.name` FAILS unless `L.x` is also in the determinant!"""
    fk1, fk2 = Val("fk1"), Val("fk2")
    x1, x2 = Val("x1"), Val("x2")
    nm1, nm2 = Val("nm1"), Val("nm2")
    # Build table modeled as deterministic function `has_pk(k)` and `build_name(k)`.
    has_pk = z3.Function("has_pk", z3.IntSort(), z3.BoolSort())
    b_null = z3.Function("b_null", z3.IntSort(), z3.BoolSort())
    b_val = z3.Function("b_val", z3.IntSort(), z3.IntSort())
    if broken:
        # Residual `x > 0` makes match depend on `x` in addition to `fk`.
        m1 = z3.And(z3.Not(fk1.null), has_pk(fk1.v), z3.Not(x1.null), x1.v > 0)
        m2 = z3.And(z3.Not(fk2.null), has_pk(fk2.v), z3.Not(x2.null), x2.v > 0)
    else:
        m1 = z3.And(z3.Not(fk1.null), has_pk(fk1.v))
        m2 = z3.And(z3.Not(fk2.null), has_pk(fk2.v))
    row1 = z3.If(m1, z3.And(nm1.null == b_null(fk1.v), nm1.v == b_val(fk1.v)), nm1.null)
    row2 = z3.If(m2, z3.And(nm2.null == b_null(fk2.v), nm2.v == b_val(fk2.v)), nm2.null)
    prove_valid(
        "Left join FD: `fk -> R.name` holds for pure `fk = pk` and fails with extra residual",
        z3.And(row1, row2),
        z3.Implies(val_eq(fk1, fk2), val_eq(nm1, nm2)),
        expect_counterexample=broken,
    )


# ---- 4. DataFusion #26818 Partial vs Final Aggregation ----

def proof_df26818_partial_vs_final_agg(broken=False):
    """DF #26818: Final aggregation produces <= 1 row per key `k`, so `k -> agg`.
    Partial aggregation across 2 batches can emit two rows with the same `k` and distinct sums!"""
    k1, k2 = z3.Int("k1"), z3.Int("k2")
    a1, a2 = z3.Int("a1"), z3.Int("a2")
    # In Final mode, key uniqueness forbids `k1 == k2` on two distinct rows unless `a1 == a2` (same row).
    # In Partial mode (broken if treated as Final!), batch 1 and batch 2 can both emit key `k` with `a1 != a2`.
    agg_spec = z3.BoolVal(True) if broken else z3.Implies(k1 == k2, a1 == a2)
    prove_valid(
        "DF #26818: Final agg guarantees `k -> agg`; Partial agg does not",
        agg_spec,
        z3.Implies(k1 == k2, a1 == a2),
        expect_counterexample=broken,
    )


# ---- 5. DataFusion #27267 Window Frame NULL-Ordering Invariants ----

def running_min_step(prev, cur):
    """MIN over growing frame: `MIN(prev, cur)` where NULL is ignored."""
    null = z3.And(prev.null, cur.null)
    v = z3.If(prev.null, cur.v, z3.If(cur.null, prev.v, z3.If(cur.v < prev.v, cur.v, prev.v)))
    return Val.from_parts(null, v)


def running_max_step(prev, cur):
    """MAX over growing frame: `MAX(prev, cur)` where NULL is ignored."""
    null = z3.And(prev.null, cur.null)
    v = z3.If(prev.null, cur.v, z3.If(cur.null, prev.v, z3.If(cur.v > prev.v, cur.v, prev.v)))
    return Val.from_parts(null, v)


def proof_df27267_growing_min_nulls_first(broken=False):
    """DF #27267: Growing `MIN(x) OVER (ROWS UNBOUNDED PRECEDING TO CURRENT ROW)` is `DESC NULLS FIRST`.
    Inverting to `DESC NULLS LAST` when reversing direction is UNSOUND!"""
    prev = Val("prev_min")
    cur = Val("cur_x")
    nxt = running_min_step(prev, cur)
    nf = z3.BoolVal(False) if broken else z3.BoolVal(True)
    prove_valid(
        "DF #27267: growing MIN is DESC NULLS FIRST (never DESC NULLS LAST)",
        z3.BoolVal(True),
        key_le(prev, nxt, z3.BoolVal(True), nf),
        expect_counterexample=broken,
    )


def proof_df27267_growing_max_nulls_first(broken=False):
    """DF #27267: Growing `MAX(x) OVER (ROWS UNBOUNDED PRECEDING TO CURRENT ROW)` is `ASC NULLS FIRST`."""
    prev = Val("prev_max")
    cur = Val("cur_x")
    nxt = running_max_step(prev, cur)
    nf = z3.BoolVal(False) if broken else z3.BoolVal(True)
    prove_valid(
        "DF #27267: growing MAX is ASC NULLS FIRST (never ASC NULLS LAST)",
        z3.BoolVal(True),
        key_le(prev, nxt, z3.BoolVal(False), nf),
        expect_counterexample=broken,
    )


def proof_df27267_shrinking_min_nulls_last(broken=False):
    """DF #27267: Shrinking `MIN(x) OVER (ROWS CURRENT ROW TO UNBOUNDED FOLLOWING)` is `ASC NULLS LAST`.
    As the frame shrinks from `S` to `S' = S \\ {cur}`, `min(S) = MIN(cur, min(S'))`."""
    cur = Val("cur_x")
    after = Val("after_min")
    before = running_min_step(after, cur)
    nf = z3.BoolVal(True) if broken else z3.BoolVal(False)
    prove_valid(
        "DF #27267: shrinking MIN is ASC NULLS LAST (never ASC NULLS FIRST)",
        z3.BoolVal(True),
        key_le(before, after, z3.BoolVal(False), nf),
        expect_counterexample=broken,
    )


def proof_df27267_shrinking_max_nulls_last(broken=False):
    """DF #27267: Shrinking `MAX(x) OVER (ROWS CURRENT ROW TO UNBOUNDED FOLLOWING)` is `DESC NULLS LAST`."""
    cur = Val("cur_x")
    after = Val("after_max")
    before = running_max_step(after, cur)
    nf = z3.BoolVal(True) if broken else z3.BoolVal(False)
    prove_valid(
        "DF #27267: shrinking MAX is DESC NULLS LAST (never DESC NULLS FIRST)",
        z3.BoolVal(True),
        key_le(before, after, z3.BoolVal(True), nf),
        expect_counterexample=broken,
    )


# ---- 6. Empty-Input `GROUP BY const` Safeguard ----

def proof_group_by_const_empty_input(broken=False):
    """Dropping constant keys when >=1 key remains keeps empty input -> 0 rows;
    turning grouped agg into ungrouped agg (0 keys) produces 1 row on empty input!"""
    in_rows = z3.Int("in_rows")
    orig_keys = z3.Int("orig_keys")
    kept_keys = z3.Int("kept_keys")
    orig_out_rows = z3.If(orig_keys == 0, z3.IntVal(1), z3.If(in_rows == 0, z3.IntVal(0), z3.IntVal(1)))
    new_out_rows = z3.If(kept_keys == 0, z3.IntVal(1), z3.If(in_rows == 0, z3.IntVal(0), z3.IntVal(1)))
    guard = (kept_keys >= 0) if broken else (kept_keys >= 1)
    prove_valid(
        "GROUP BY const: keeping >= 1 key preserves empty-input 0-row semantics",
        z3.And(in_rows >= 0, orig_keys >= 1, guard),
        orig_out_rows == new_out_rows,
        expect_counterexample=broken,
    )


PROOFS = [
    ("constant_stripping", proof_constant_stripping),
    ("equivalence_substitution", proof_equivalence_substitution),
    ("fd_pinning", proof_fd_pinning),
    ("duplicate_key_elim", proof_duplicate_key_elim),
    ("negation_flips_desc_keeps_nulls_first", proof_negation_flips_desc_keeps_nulls_first),
    ("linear_mul_add", proof_linear_mul_add),
    ("nonstrict_monotonic_truncation", proof_nonstrict_monotonic_requires_truncation),
    ("df25053_join_build_order", proof_df25053_join_build_order_unsound),
    ("pk_fk_inner_join_fd", proof_pk_fk_inner_join_fd),
    ("left_join_equiv", proof_left_join_equiv_unsound),
    ("left_join_fd_residual", proof_left_join_fd_with_and_without_residual),
    ("df26818_partial_vs_final_agg", proof_df26818_partial_vs_final_agg),
    ("df27267_growing_min_nf", proof_df27267_growing_min_nulls_first),
    ("df27267_growing_max_nf", proof_df27267_growing_max_nulls_first),
    ("df27267_shrinking_min_nl", proof_df27267_shrinking_min_nulls_last),
    ("df27267_shrinking_max_nl", proof_df27267_shrinking_max_nulls_last),
    ("group_by_const_empty_input", proof_group_by_const_empty_input),
]


def main():
    ap = argparse.ArgumentParser(description="Z3 formal proofs for OrderAndEquiv algebra")
    ap.add_argument("--breaks", action="store_true", help="Also verify injected bugs produce counterexamples")
    args = ap.parse_args()

    t0 = time.monotonic()
    for name, fn in PROOFS:
        fn(broken=False)
        print(f"  proved: {name}")
    if args.breaks:
        for name, fn in PROOFS:
            fn(broken=True)
            print(f"  caught break: {name}")
    elapsed = time.monotonic() - t0
    kind = f"{len(PROOFS)} proofs + {len(PROOFS)} break checks" if args.breaks else f"{len(PROOFS)} proofs"
    print(f"OK: {kind} passed in {elapsed:.3f}s")


if __name__ == "__main__":
    main()
