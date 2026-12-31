/-
  Machine-checked proof of `SiftedFullSpec` for `IcebloodVerify.Compiled.Sifted`
  (4/4 declarations 100% AST-compiled from `pkg/scan/sieve.blood`).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.Sifted.Generated
import IcebloodVerify.Compiled.Sifted.Spec
import IcebloodVerify.Compiled.Sifted.Contract

namespace IcebloodVerify.Compiled.Sifted

open IcebloodVerify
open IcebloodVerify.Blood
open IcebloodVerify.Compiled.Sifted.Generated
open IcebloodVerify.Compiled.Sifted.Spec

theorem judged_eq : JUDGED = (65536 : UInt64) := rfl

theorem sifted_useless_iff (s : Sifted) :
    s.useless = true ↔ (s.seen ≥ JUDGED ∧ s.kept * 10 > s.seen * 9) := by
  simp [Sifted.useless]

theorem sifted_fade_le (s : Sifted) :
    s.fade.seen ≤ s.seen ∧ s.fade.kept ≤ s.kept := by
  simp only [Sifted.fade, UInt64.le_iff_toNat_le, UInt64.toNat_div]
  exact ⟨Nat.div_le_self _ _, Nat.div_le_self _ _⟩

theorem sifted_fade_toNat (s : Sifted) :
    s.fade.seen.toNat = s.seen.toNat / 2 ∧ s.fade.kept.toNat = s.kept.toNat / 2 := by
  simp [Sifted.fade, UInt64.toNat_div]

theorem sifted_default_not_useless : ({} : Sifted).useless = false := by
  decide

theorem siftedFullSpec_holds : SiftedFullSpec :=
  ⟨judged_eq, sifted_useless_iff, sifted_fade_le, sifted_fade_toNat, sifted_default_not_useless⟩

def solution : ProofContract.ExpectedSolution where
  hyp := ProofContract.expectedHyp
  sound := fun _ _ => siftedFullSpec_holds

end IcebloodVerify.Compiled.Sifted
