import Generated.AnyLive
import Blood.Lemmas

/- What `any_live` of `pkg/scan/unit.blood` has to compute: whether a row in `[from, to)` is set in the bitmap. -/
namespace AnyLive
open Blood

/-- Row `i` is set. -/
def Live (live : List UInt64) (i : Nat) : Prop := ∃ h : i / 64 < live.length, bit live[i / 64] (i % 64) = true

/-- The bitmap has to cover the rows, or the range has to be empty. -/
def Correct : Prop :=
  ∀ live first last, first.toNat < last.toNat → last.toNat ≤ 64 * live.length →
    ∃ b, run live first last = pure b ∧ (b = true ↔ ∃ i, first.toNat ≤ i ∧ i < last.toNat ∧ Live live i)

def CorrectEmpty : Prop := ∀ live first last, last.toNat ≤ first.toNat → run live first last = pure false

end AnyLive
