/-
  Machine-checked soundness proof for `Compiled/DeleteScope`
  (3/3 declarations 100% AST-compiled from `pkg/scan/table.blood` & `pkg/keyset/keyset.blood`).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.DeleteScope.Generated
import IcebloodVerify.Compiled.DeleteScope.Spec
import IcebloodVerify.Compiled.DeleteScope.Contract

namespace IcebloodVerify.Compiled.DeleteScope

open IcebloodVerify
open IcebloodVerify.Blood
open IcebloodVerify.Compiled.DeleteScope.Generated
open IcebloodVerify.Compiled.DeleteScope.Spec

theorem other_partition_iff (t : Table) (d e : Entry) :
    other_partition t d e = true ↔
      ∃ s, t.spec d.spec_id = some s ∧ s.wide = false ∧
        (d.spec_id ≠ e.spec_id ∨ d.partition ≠ e.partition) := by
  unfold other_partition
  cases hspec : t.spec d.spec_id with
  | none => simp
  | some s =>
    unfold PartSpec.is_wide
    cases hwide : s.wide with
    | true => simp
    | false => simp [bne_iff_ne]

theorem keyset_reaches_no_false_negatives (s : KeySet) (i : UInt64) (lo hi : Int64) (nulls : Bool)
    (h : (nulls = true ∧ listGetU64 s.extent.nulls i = true) ∨
         (∃ v : Int64, lo ≤ v ∧ v ≤ hi ∧
           listGetU64 s.extent.lo i ≤ v ∧ v ≤ listGetU64 s.extent.hi i)) :
    KeySet.reaches s i lo hi nulls = true := by
  unfold KeySet.reaches
  rcases h with ⟨hnulls, hext⟩ | ⟨v, hlo, hhi, helo, hehi⟩
  · simp [hnulls, hext]
  · have h1 : listGetU64 s.extent.lo i ≤ hi := by
      rw [int64_le_iff_toInt] at helo hhi ⊢
      omega
    have h2 : listGetU64 s.extent.hi i ≥ lo := by
      change lo ≤ listGetU64 s.extent.hi i
      rw [int64_le_iff_toInt] at hlo hehi ⊢
      omega
    simp [h1, h2]

theorem keyset_lend_spec (s : KeySet) (cols : List UInt64) (last : Int64) :
    let s' := KeySet.lend s cols last
    s'.cols = cols ∧ (s'.plain = true ↔ s.dense = true ∧ s.extent.oldest > last) := by
  simp [KeySet.lend]

theorem deleteScopeFullSpec_holds : DeleteScopeFullSpec :=
  ⟨other_partition_iff, keyset_reaches_no_false_negatives, keyset_lend_spec⟩

def solution : ProofContract.ExpectedSolution where
  hyp := ProofContract.expectedHyp
  sound := fun _ _ => deleteScopeFullSpec_holds

end IcebloodVerify.Compiled.DeleteScope
