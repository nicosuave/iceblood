/-
  Frozen specification for `Compiled/DeleteScope`
  (`pkg/scan/table.blood::other_partition`, `pkg/keyset/keyset.blood::{KeySet.reaches, KeySet.lend}` — 3/3 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.DeleteScope.Generated

namespace IcebloodVerify.Compiled.DeleteScope.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.DeleteScope.Generated

/-- Full specification for AST-compiled `other_partition`, `KeySet.reaches`, and `KeySet.lend`. -/
def DeleteScopeFullSpec : Prop :=
  -- 1. `other_partition` never excludes unpartitioned (`wide`) or unknown specs, and matches exact `(spec_id, partition)`
  (∀ t d e, other_partition t d e = true ↔
    ∃ s, t.spec d.spec_id = some s ∧ s.wide = false ∧ (d.spec_id ≠ e.spec_id ∨ d.partition ≠ e.partition)) ∧
  -- 2. `KeySet.reaches` zero false negatives (both NULL and non-NULL values)
  (∀ s i lo hi nulls,
    ((nulls = true ∧ listGetU64 s.extent.nulls i = true) ∨
     (∃ v : Int64, lo ≤ v ∧ v ≤ hi ∧
       listGetU64 s.extent.lo i ≤ v ∧ v ≤ listGetU64 s.extent.hi i)) →
    KeySet.reaches s i lo hi nulls = true) ∧
  -- 3. `KeySet.lend` records columns and sets `plain` iff `dense` and all deletes strictly postdate `last`
  (∀ s cols last,
    let s' := KeySet.lend s cols last
    s'.cols = cols ∧ (s'.plain = true ↔ s.dense = true ∧ s.extent.oldest > last))

end IcebloodVerify.Compiled.DeleteScope.Spec
