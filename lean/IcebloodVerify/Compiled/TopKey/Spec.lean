/-
  Frozen specification for `Compiled/TopKey`
  (`pkg/exec/sort.blood::place_of`, `pkg/exec/top_key.blood::{TopCutoff, TopCutoff.new, top_cutoff_add}` — 4/4 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.TopKey.Generated

namespace IcebloodVerify.Compiled.TopKey.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.TopKey.Generated

/-- Non-real integer entry point delegating directly to AST-compiled `place_of_raw`. -/
def place_of (v : Int64) (descending : Bool) : Int64 :=
  place_of_raw v false descending

/-- Per-row leading-key acceptance predicate against a cutoff `bar`. -/
def pass_leading_key (v : Option Int64) (descending nulls_first : Bool) (bar : Int64) : Bool :=
  match v with
  | none => nulls_first
  | some x => decide (place_of x descending ≤ bar)

/-- Strictly increasing list of `Int64`. -/
def strictlySorted : List Int64 → Prop
  | [] => True
  | [_] => True
  | x :: y :: rest => x < y ∧ strictlySorted (y :: rest)

/-- Full specification for AST-compiled `place_of_raw`, `TopCutoff.new`, and `top_cutoff_add`. -/
def TopKeyFullSpec : Prop :=
  -- 1. `place_of_raw _ false _` is a bijection on Int64 preserving/reversing order without overflow
  (∀ a b : Int64, place_of a false < place_of b false ↔ a < b) ∧
  (∀ a b : Int64, place_of a true < place_of b true ↔ b < a) ∧
  (∀ a b : Int64, ∀ desc : Bool, place_of a desc = place_of b desc ↔ a = b) ∧
  -- 2. `TopCutoff.new` initializes an empty cutoff
  (TopCutoff.new.vals = [] ∧ TopCutoff.new.saw_null = false) ∧
  -- 3. `top_cutoff_add` output is strictly sorted and every retained element came from inputs
  (∀ (c : TopCutoff) (vals : List Int64) (saw_null : Bool) (want : UInt64) (nulls_first : Bool),
    let (c', _) := top_cutoff_add c vals saw_null want nulls_first
    strictlySorted c'.vals ∧
    (∀ x ∈ c'.vals, x ∈ c.vals ∨ x ∈ vals)) ∧
  -- 4. Soundness of the returned bar (for any `want > 0` and list sizes within `u64`)
  (∀ (c : TopCutoff) (vals : List Int64) (saw_null : Bool) (want : UInt64) (nulls_first : Bool),
    0 < want.toNat →
    c.vals.length + vals.length < UInt64.size →
    match top_cutoff_add c vals saw_null want nulls_first with
    | (c', some bar) =>
      let need := if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat
      if need = 0 then
        bar = Int64.minValue ∧ c'.saw_null = true ∧ nulls_first = true ∧ want.toNat = 1
      else
        c'.vals.length = need ∧
        (∀ x ∈ c'.vals, x ≤ bar) ∧
        (∀ x ∈ c.vals ++ vals, x < bar → x ∈ c'.vals)
    | (_, none) => True) ∧
  -- 5. Zero false negatives: no winning key in the top `want` is ever dropped by `pass_leading_key`
  (∀ (c : TopCutoff) (vals : List Int64) (saw_null : Bool) (want : UInt64) (nulls_first desc : Bool)
     (bar : Int64) (c' : TopCutoff),
    0 < want.toNat →
    c.vals.length + vals.length < UInt64.size →
    top_cutoff_add c vals saw_null want nulls_first = (c', some bar) →
    ∀ k : Option Int64,
      (match k with
       | none => nulls_first = true
       | some x =>
         let smallerCount := (dedupSorted (sortInt64 (c.vals ++ vals))).countP
           (fun p => decide (p < place_of x desc))
         let nullBefore := if nulls_first && c'.saw_null then 1 else 0
         smallerCount + nullBefore < want.toNat) →
      pass_leading_key k desc nulls_first bar = true)

end IcebloodVerify.Compiled.TopKey.Spec
