/-
  Frozen specification for `Compiled/PagePrune`
  (`pkg/parquet/page_index.blood::ColumnIndex`, `pkg/scan/unit.blood::{within, whole_bound, ends_of,
   may_have_nans, page_nulls, page_may_reach, any_live}` — 8/8 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.RealKey.Spec
import IcebloodVerify.Compiled.PagePrune.Generated

namespace IcebloodVerify.Compiled.PagePrune.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.RealKey.Generated
open IcebloodVerify.Compiled.RealKey.Spec
open IcebloodVerify.Compiled.PagePrune.Generated

/-- Bit `idx` is set in word-packed bitmap `live`. -/
def liveBit (live : List UInt64) (idx : Nat) : Bool :=
  (((live.getD (idx / 64) 0) >>> UInt64.ofNat (idx % 64)) &&& (1 : UInt64)) != 0

/-- Full specification for all 8 AST-compiled `PagePrune` declarations. -/
def PagePruneFullSpec : Prop :=
  -- 1. `within` exact membership check
  (∀ but a b, within but a b = true ↔ ∃ v, but = some v ∧ a ≤ v ∧ v ≤ b) ∧
  -- 2. `whole_bound` rejects negative decoded values when `leaf.is_unsigned = true`
  (∀ b leaf v, whole_bound b leaf = some v → (leaf.is_unsigned = true → ¬(v < 0)) ∧ int_bound b leaf.phys_type = some v) ∧
  -- 3. `ends_of` rejects NaN lower bounds and widens upper bound to `NAN_KEY` when `nans = true`
  (∀ minB maxB leaf nans lo hi,
    (leaf.phys_type = .Float ∨ leaf.phys_type = .Double) →
    ends_of minB maxB leaf nans = some (lo, hi) →
    lo ≠ NAN_KEY ∧ (nans = true → hi = NAN_KEY)) ∧
  -- 4. `page_may_reach` never prunes a NULL matching an `or_null` range
  (∀ ci i leaf plain nulls nans r,
    r.or_null = true → (nulls = true ∨ listGetU64 ci.null_pages i = true) →
    page_may_reach ci i leaf plain nulls nans r = true) ∧
  -- 5. `page_may_reach` never prunes a matching non-null Int64 value
  (∀ ci i plain nulls nans r minV maxV v,
    listGetU64 ci.null_pages i = false →
    int_bound (listGetU64 ci.mins i) .Int64 = some minV →
    int_bound (listGetU64 ci.maxs i) .Int64 = some maxV →
    minV ≤ v → v ≤ maxV →
    r.lo ≤ v → v ≤ r.hi →
    page_may_reach ci i { phys_type := .Int64 } plain nulls nans r = true) ∧
  -- 6. `page_may_reach` never prunes a matching Double value (finite/±∞ or NaN when `nans = true`)
  (∀ ci i plain nulls nans r minBits maxBits vBits,
    listGetU64 ci.null_pages i = false →
    real_bits (listGetU64 ci.mins i) = some minBits →
    real_bits (listGetU64 ci.maxs i) = some maxBits →
    r.lo ≤ real_key vBits → real_key vBits ≤ r.hi →
    ((¬isNaN vBits ∧ real_key minBits ≤ real_key vBits ∧ real_key vBits ≤ real_key maxBits) ∨
     (isNaN vBits ∧ nans = true)) →
    page_may_reach ci i { phys_type := .Double } plain nulls nans r = true) ∧
  -- 7. `may_have_nans` exact conservatism
  (∀ df c n, may_have_nans df c n = false →
    n = some 0 ∨ (n = none ∧ c < listLenU64 df.no_nans ∧ listGetU64 df.no_nans c = true)) ∧
  -- 8. `page_nulls` conservatism: returns `false` only if column is Required or null count is explicitly 0
  (∀ m k ci i, page_nulls m k ci i = false →
    (listGetU64 m.leaves k).repetition = .Required ∨
    (m.counts_nulls = true ∧ i < listLenU64 ci.nulls ∧ listGetU64 ci.nulls i = 0)) ∧
  -- 9. AST-compiled `any_live` exact equivalence with existence of a live bit in `[from, to)`
  (∀ (live : List UInt64) (fromRow toRow : UInt64),
    any_live live fromRow toRow = true ↔
      ∃ idx : Nat, fromRow.toNat ≤ idx ∧ idx < toRow.toNat ∧ liveBit live idx = true)

end IcebloodVerify.Compiled.PagePrune.Spec
