# Proofs about compiled Blood

Each proof is about the BIR that Blood's compiler emits for a function, not about its source text:

    Blood source -> linked BIR v33 -> pure Lean functions -> theorem

- `export/bloath-emit.patch`: adds `bloath emit PATH FUNCTION OUT.bir` to [Bloath](https://github.com/komplexkonjugat/bloath) at `8f5e6632`.
- `translate/Translate.lean`: BIR to Lean 4, on Bloath's decoder (Lean 4.37.1). An operation that it doesn't know is an error.
- `verify/Blood/Runtime.lean`: what the operations mean. `verify/Generated`: the translations. Don't edit them.
- `verify/Spec`: what is proved. `verify/Proofs`: the proofs. `verify/Relational`: queries and their output, from
  [LeanDB](https://arxiv.org/abs/2612.44661) (Lean 4.31.0).
- `queries`: programs written for one query each. `joblight` has Q30, Q46 and Q61 of JOB-light, which LeanDB's paper also proves.
- `tools.sh DIR`: builds the exporter and the translator. `.github/workflows/lean.yml` runs it and `check.sh`.
- `check.sh`: exports and translates again, compares, builds the proofs, audits their axioms, and runs the translations
  on inputs that native Blood ran.

| Function | Proved | Assuming |
| --- | --- | --- |
| `q1.join`, a nested-loop join | ends, doesn't trap, and its rows are the SQL query's output as a set | each table and the product of their lengths below 2^64 |
| `joblight.q30`, `q46`, `q61`: hash joins with semi-join reduction | ends, doesn't trap, and returns exactly the rows of the nested loop over all tables, duplicates included; as a set they are the SQL query's output | looked-up tables (all but `title` and `cast_info`) and the stored join of titles with companies or ratings below 2^32 rows; the other tables and the answer below 2^64 |
| `any_live` of `pkg/scan/unit.blood` | ends, doesn't trap, and says whether a row of the range is set | the bitmap covers the range, or the range is empty |
| `page_may_reach` of `pkg/scan/unit.blood` | a page that it skips is all null, or has bounds, as `ends_of` reads them, that miss the filter's range, and nulls are kept where the filter wants them; for INT64, from the bounds' bytes in the file | the recorded bounds hold for the page's rows, and no `FLOAT` bound is NaN |

Not proved: that callers of `any_live` pass a bitmap that covers the range, that page statistics in a file are right, and NaN bounds: the
float model has one NaN without a payload, so it can't say what reading one's bits gives. With 2^32 rows or more in a looked-up table,
`joblight.group` cuts positions to 32 bits without an error, so that limit is needed. The queries have no NULLs: `load.py` leaves out
titles without a year.

LeanDB's semantics are sets. `Spec/Q30.lean`, `Q46` and `Q61` say what the rows are with duplicates, and `Spec/JobLightSql.lean` has the SQL.

Trusted: Lean's kernel, Blood's compiler from BIR to machine code, Bloath's decoder, the translator, `Runtime.lean` and `Spec`.
Checks that Blood's prover removed are proved again. Running out of memory isn't modelled. Blood here is 0.0.30.
