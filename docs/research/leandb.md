# LeanDB: decoupled Lean 4 verification for query engines

*Written on 30 December 2026. Source: Alexandru Oltean, Mihail Stoian, Cristian Rusu, and Andreas Kipf, "LeanDB: Verifying Synthesized Query Engines With Lean" ([arXiv:2612.44661](https://arxiv.org/abs/2612.44661), [UTN Data Systems blog](https://utndatasystems.github.io/blog/2026/leandb/), [github.com/alexoltean61/leandb](https://github.com/alexoltean61/leandb)).*

## Core technique

LeanDB verifies existing query implementations post-hoc in Lean 4 without modifying the engine source or inserting Verus-style inline annotations (**synthesis-proof decoupling**):

1. **Extraction (`Generated.lean`)**: translates the implementation into pure Lean 4. LeanDB uses Charon (MIR → LLBC) and Aeneas (LLBC → Lean 4) for single-threaded Rust queries.
2. **Formal specification (`Spec.lean`)**: states declarative query/operator semantics independently of the physical plan.
3. **Frozen proof contract (`Contract.lean`)**: defines `ProofContract.ExpectedSolution` (`SoundnessSolution` + explicit hypotheses `expectedHyp`) and names the proof symbol via `-- Proof solution: <qualified name>`. `Generated.lean`, `Spec.lean`, and `Contract.lean` stay read-only during proof synthesis.
4. **Agentic proof fan-out (`Correctness.lean`)**: proof agents discharge independent target proofs in parallel against pre-built contracts.
5. **Zero-trust audit**: re-runs extraction into a clean directory and rejects any diff against checked-in `Generated.lean`, rejects `axiom`/`opaque`/`sorry`/`admit`, compiles with `lake build`, and runs `#print axioms` on each solution enforcing `axioms ⊆ {propext, Classical.choice, Quot.sound}`.

## Application to `iceblood`

`lean/` (`IcebloodVerify`, Lean 4 `v4.31.0`, zero external dependencies) applies the LeanDB workflow to **7 soundness-critical kernels** (**63/63 live Blood declarations = 100% mechanically AST-compiled** via `lean/scripts/blood2lean.py`, zero edits to `.blood` files, zero hand-lowered models):

| Target | Live Blood source | AST-compiled | Proved property | Axioms |
|---|---|---:|---|---|
| `Compiled/RealKey` | `pkg/tabular/types.blood` (`NAN_KEY`, `real_key`, `int_be`) | 3 / 3 | IEEE 754 binary64 SQL total order (`-0.0 = +0.0`, NaN above `+∞`), full arbitrary-length `int_be` incl. >8-byte sign-extension overflow | `propext`, `Classical.choice`, `Quot.sound` |
| `Compiled/Interval` | `pkg/engine/interval.blood` (all 33 core decls incl. `mul_bounded`, `interval_div`) | 33 / 33 | Lattice (`intersect`, `union`), forward `{neg,add,sub,mul,div}`, backward `{mul,div}_inv` under checked 64/128-bit `Wide` (incl. `i64.MIN` widening), `BoolInterval` | `propext`, `Classical.choice`, `Quot.sound` |
| `Compiled/TopKey` | `pkg/exec/sort.blood::place_of`, `pkg/exec/top_key.blood::{TopCutoff, TopCutoff.new, top_cutoff_add}` | 4 / 4 | Overflow-free `DESC` bijection (`-1 ^ x`), `TopCutoff` invariant, zero false negatives for top-K groups | `propext`, `Classical.choice`, `Quot.sound` |
| `Compiled/TextSpan` | `pkg/tabular/{shape,types}.blood`, `pkg/engine/{span,text_span}.blood` (`TextShape`, `TextRange`, `MAX_LISTED`, `NO_TEXT`, `followed`, `past`, `starting`, `within_both`) | 8 / 8 | Lexicographic immediate successor, prefix bounds, `within_both` exactness under `MAX_LISTED` & sound over-approximation above cap | `propext`, `Classical.choice`, `Quot.sound` |
| `Compiled/Sifted` | `pkg/scan/sieve.blood` (`JUDGED`, `Sifted`, `Sifted.useless`, `Sifted.fade`) | 4 / 4 | Exact 90%/65536 selectivity bypass threshold and monotonic counter halving | `propext` |
| `Compiled/PagePrune` | `pkg/parquet/page_index.blood::ColumnIndex`, `pkg/scan/unit.blood::{within, whole_bound, ends_of, may_have_nans, page_nulls, page_may_reach, any_live}` | 8 / 8 | NaN/NULL-safe page pruning zero false negatives, unsigned bound rejection, `page_nulls` conservatism, exact 64-bit word-mask `any_live` | `propext`, `Classical.choice`, `Quot.sound` |
| `Compiled/DeleteScope` | `pkg/scan/table.blood::other_partition`, `pkg/keyset/keyset.blood::{KeySet.reaches, KeySet.lend}` | 3 / 3 | Partition-spec delete scoping, `KeySet.reaches` zero false negatives, `KeySet.lend` `plain`-mode invariant | `propext`, `Quot.sound` |

`lean/scripts/audit.py` enforces `n_ast == len(decls)` on every target, zero extraction drift, forbidden-token cleanliness, clean `lake build`, and standard axioms only. `lean/tests/test_blood2lean_mutation.py` runs **10 live `.blood` operator/guard/loop mutations covering all 7 targets** to verify each source edit mechanically changes `Generated.lean` and breaks the corresponding Lean proof.

## Deliberate differences from LeanDB

- **Blood AST compiler (`blood2lean.py`) instead of Charon/Aeneas**: Blood `0.0.24` has no MIR-to-Lean backend. `lean/scripts/blood2lean.py` is a recursive-descent Blood parser and Lean 4 emitter (`const`, `struct`, `enum`, `fn`, `for` loops via `foldl`/`foldLoop`, `continue`, early returns, slice ranges, `Vec`/index mutations, `mut` receivers). Only 100%-AST-compiled kernels are kept so there is zero manual model maintenance.
- **Exact checked 64/128-bit arithmetic and IEEE 754 ordering**: `Core/Int64Ops.lean` models `Int64`/`UInt64`, 128-bit `exec.Wide`, and lexicographic `sliceCmp` directly in pure Lean 4 `Std` (zero Mathlib dependency).

## Limits and TCB

- `blood2lean.py`, foreign-primitive stubs (`overlap_ppm`'s `f64` zero/nonzero oracle in `Compiled/PagePrune/Generated.lean`, `bytes_of` in `Compiled/TextSpan`, `ordered_zero` in `Compiled/TopKey`), the Blood compiler, LLVM codegen, and the Lean 4 kernel remain in the Trusted Computing Base until Blood exposes a compiler-backed MIR/BIR export.
- Proofs cover pure single-threaded algorithmic kernels only; concurrency (`goal.bar` relaxed atomics, multi-worker scheduling), file codecs, Iceberg commit protocols, and the rest of the engine remain guarded by differential tests against DuckDB.
