# IcebloodVerify — Lean 4 verification for iceblood

Decoupled Lean 4 (`v4.31.0`) verification suite for `iceblood`'s soundness-critical pruning,
interval arithmetic, sort-key, text-range, selectivity, and Iceberg delete-scoping kernels,
applying the LeanDB workflow ([Oltean, Stoian, Rusu, Kipf, 2026](https://arxiv.org/abs/2612.44661);
[blog post](https://utndatasystems.github.io/blog/2026/leandb/)).

No `.blood` engine file is modified or annotated. Every target under `IcebloodVerify/Compiled/<Target>/`
is **100% mechanically AST-compiled** from live `pkg/**/*.blood` declarations via `scripts/blood2lean.py`
(`n_ast == len(decls)`, zero handwritten function bodies for extracted declarations):

- `Generated.lean` — mechanically compiled directly from live `pkg/**/*.blood` ASTs (including `for` loops, `continue`, early returns, slice ranges, `Vec`/index mutations, and `mut` receivers).
- `Spec.lean`, `Contract.lean`, `Correctness.lean` — frozen semantic spec, frozen `ProofContract.ExpectedSolution`, and machine-checked proof.
- Every target has live `.blood` mutation tests in `tests/test_blood2lean_mutation.py` proving that mutating an operator or guard in `pkg/**/*.blood` changes `Generated.lean` and breaks the Lean proof.

## Running the audit

```sh
# Re-compile Compiled/*/Generated.lean from live pkg/**/*.blood
python3 lean/scripts/extract.py

# Zero-trust verification across all 7 Compiled/ targets:
#   1. Re-extracts into a temp dir, enforces 100% AST compilation, checks byte-for-byte zero drift
#   2. Rejects sorry/admit/axiom/opaque/unsafe/partial/implemented_by/extern across all Lean sources
#   3. Builds all targets with `lake build`
#   4. Checks each ProofContract.ExpectedSolution and enforces `#print axioms ⊆ {propext, Classical.choice, Quot.sound}`
python3 lean/scripts/audit.py --report lean/results/audit.json

# Unit + live `.blood` mutation tests (10 mutations across all 7 Compiled/ targets)
python3 -m unittest discover -s lean/tests -v
```

## Verified targets (7 targets, 63/63 AST-compiled = 100%)

| Target | Live Blood declarations | Key theorem |
|---|---|---|
| `Compiled/RealKey` | `pkg/tabular/types.blood` (`NAN_KEY`, `real_key`, `int_be`) — 3/3 | IEEE 754 binary64 SQL total order (`-0.0 = +0.0`, NaN above `+∞`), full arbitrary-length `int_be` |
| `Compiled/Interval` | `pkg/engine/interval.blood` (all 33 core decls incl. `mul_bounded`, `interval_div`) — 33/33 | Lattice, forward `{neg,add,sub,mul,div}`, backward `{mul,div}_inv` under checked 64/128-bit `Wide`, `BoolInterval` |
| `Compiled/TopKey` | `pkg/exec/sort.blood::place_of`, `pkg/exec/top_key.blood::{TopCutoff, TopCutoff.new, top_cutoff_add}` — 4/4 | Overflow-free `DESC` bijection (`-1 ^ x`), `TopCutoff` invariant, zero false negatives for top-K groups |
| `Compiled/TextSpan` | `pkg/tabular/{shape,types}.blood`, `pkg/engine/{span,text_span}.blood` (`TextShape`, `TextRange`, `MAX_LISTED`, `NO_TEXT`, `followed`, `past`, `starting`, `within_both`) — 8/8 | Lexicographic immediate successor, prefix bounds, `within_both` exactness under `MAX_LISTED` & sound over-approximation above cap |
| `Compiled/Sifted` | `pkg/scan/sieve.blood` (`JUDGED`, `Sifted`, `Sifted.useless`, `Sifted.fade`) — 4/4 | Exact 90%/65536 selectivity bypass threshold and monotonic counter halving |
| `Compiled/PagePrune` | `pkg/parquet/page_index.blood::ColumnIndex`, `pkg/scan/unit.blood::{within, whole_bound, ends_of, may_have_nans, page_nulls, page_may_reach, any_live}` — 8/8 | NaN/NULL-safe page pruning zero false negatives, unsigned bound rejection, `page_nulls` conservatism, exact 64-bit word-mask `any_live` |
| `Compiled/DeleteScope` | `pkg/scan/table.blood::other_partition`, `pkg/keyset/keyset.blood::{KeySet.reaches, KeySet.lend}` — 3/3 | Partition-spec delete scoping, `KeySet.reaches` zero false negatives, `KeySet.lend` `plain`-mode invariant |

## Trusted Computing Base (TCB) & limits

See [docs/research/leandb.md](../docs/research/leandb.md) for the exact TCB (`blood2lean.py`, foreign
primitive stubs, Blood/LLVM compiler, Lean 4 kernel) and scope boundaries.
