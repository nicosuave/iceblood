/-
  Frozen specification for `Compiled/Sifted`
  (`pkg/scan/sieve.blood`: `JUDGED`, `Sifted`, `Sifted.useless`, `Sifted.fade` — 4/4 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.Sifted.Generated

namespace IcebloodVerify.Compiled.Sifted.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.Sifted.Generated

/-- Full specification for AST-compiled `JUDGED`, `Sifted`, `Sifted.useless`, and `Sifted.fade`. -/
def SiftedFullSpec : Prop :=
  -- 1. `JUDGED` threshold value
  (JUDGED = (65536 : UInt64)) ∧
  -- 2. `Sifted.useless` exact threshold characterization
  (∀ s : Sifted, s.useless = true ↔ (s.seen ≥ JUDGED ∧ s.kept * 10 > s.seen * 9)) ∧
  -- 3. `Sifted.fade` halves both counters monotonically
  (∀ s : Sifted, s.fade.seen ≤ s.seen ∧ s.fade.kept ≤ s.kept) ∧
  (∀ s : Sifted, s.fade.seen.toNat = s.seen.toNat / 2 ∧ s.fade.kept.toNat = s.kept.toNat / 2) ∧
  -- 4. Default/fresh `Sifted` is not useless
  ((({} : Sifted).useless) = false)

end IcebloodVerify.Compiled.Sifted.Spec
