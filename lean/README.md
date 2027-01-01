# Proofs about compiled Blood

Each proof is about the BIR that Blood's compiler emits for a function, not about its source text:

    Blood source -> linked BIR v33 -> pure Lean functions -> theorem

- `export/bloath-emit.patch`: adds `bloath emit PATH FUNCTION OUT.bir` to [Bloath](https://github.com/komplexkonjugat/bloath) at `8f5e6632`.
- `translate/Translate.lean`: BIR to Lean 4, on Bloath's decoder (Lean 4.37.1). An operation that it doesn't know is an error.
- `verify/Blood/Runtime.lean`: what the operations mean. `verify/Generated`: the translations. Don't edit them.
- `verify/Spec`: what is proved. `verify/Proofs`: the proofs. `verify/Relational`: queries and their output, from
  [LeanDB](https://arxiv.org/abs/2612.44661) (Lean 4.31.0).
- `check.sh`: exports and translates again, compares, builds the proofs, audits their axioms, and runs the translations
  on inputs that native Blood ran.

| Function | Proved | Assuming |
| --- | --- | --- |
| `q1.join`, a nested-loop join | ends, doesn't trap, and its rows are the SQL query's output as a set | each table and the product of their lengths below 2^64 |
| `any_live` of `pkg/scan/unit.blood` | ends, doesn't trap, and says whether a row of the range is set | the bitmap covers the range, or the range is empty |

That callers of `any_live` pass a bitmap that covers the range isn't proved.

Trusted: Lean's kernel, Blood's compiler from BIR to machine code, Bloath's decoder, the translator, `Runtime.lean` and `Spec`.
Checks that Blood's prover removed are proved again. Running out of memory isn't modelled. Blood here is 0.0.30.
