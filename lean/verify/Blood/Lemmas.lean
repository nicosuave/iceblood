import Blood.Runtime
import Mathlib.Tactic

/- What the operations give when they don't trap. -/
namespace Blood

theorem index_eq {α : Type} {t : Trap} {xs : List α} {i : UInt64} (h : i.toNat < xs.length) :
    index t xs i = pure xs[i.toNat] := by
  simp [index, List.getElem?_eq_getElem h]

theorem length_eq {α : Type} {xs : List α} (h : xs.length < 2^64) : length xs = pure (UInt64.ofNat xs.length) := by
  simp only [length, if_pos h]

theorem push_eq {α : Type} {xs : List α} {x : α} (h : xs.length + 1 < 2^64) : push xs x = pure (xs ++ [x]) := by
  simp only [push, if_pos h]

theorem ofInt_natCast (n : Nat) : UInt64.ofInt (n : Int) = UInt64.ofNat n := by
  apply UInt64.toNat_inj.mp
  simp [UInt64.ofInt, UInt64.toNat_ofNat']
  omega

theorem add_one {t : Trap} {i : UInt64} (h : i.toNat + 1 < 2^64) :
    add t i (UInt64.ofInt 1) = pure (UInt64.ofNat (i.toNat + 1)) := by
  have one : (UInt64.ofInt 1).toNat = 1 := by decide
  have sum : (i.toNat : Int) + 1 = ((i.toNat + 1 : Nat) : Int) := by omega
  simp only [add, exact, Machine.value, Machine.low, Machine.high, Machine.wrap, one]
  rw [if_pos (by omega)]
  simp only [Int.natCast_one, sum, ofInt_natCast]

end Blood

namespace Blood

theorem sub_eq {t : Trap} {a b : UInt64} (h : b.toNat ≤ a.toNat) :
    sub t a b = pure (UInt64.ofNat (a.toNat - b.toNat)) := by
  have less := a.toNat_lt
  have diff : (a.toNat : Int) - b.toNat = ((a.toNat - b.toNat : Nat) : Int) := by omega
  simp only [sub, exact, Machine.value, Machine.low, Machine.high, Machine.wrap]
  rw [if_pos (by omega), diff, ofInt_natCast]

theorem shiftBy_eq {t : Trap} {b : UInt64} (h : b.toNat < 64) : shiftBy t 64 b = pure () := by
  simp only [shiftBy, Machine.value]
  rw [if_pos (by omega)]

/-- Bit `k` of a word, from the low end. -/
def bit (w : UInt64) (k : Nat) : Bool := w.toNat.testBit k

theorem bit_and {a b : UInt64} {k : Nat} : bit (a &&& b) k = (bit a k && bit b k) := by
  simp [bit, UInt64.toNat_and, Nat.testBit_and]

theorem ne_zero_iff {w : UInt64} : w ≠ 0 ↔ ∃ k < 64, bit w k = true := by
  constructor
  · intro h
    have nz : w.toNat ≠ 0 := fun e => h (UInt64.toNat_inj.mp e)
    obtain ⟨k, hk⟩ := Nat.exists_testBit_of_ne_zero nz
    refine ⟨k, ?_, hk⟩
    by_contra big
    have : w.toNat < 2^k := lt_of_lt_of_le w.toNat_lt (Nat.pow_le_pow_right (by decide) (by omega))
    rw [Nat.testBit_lt_two_pow this] at hk
    exact absurd hk (by decide)
  · rintro ⟨k, _, hk⟩ rfl
    simp [bit] at hk

theorem ones : (UInt64.ofInt 18446744073709551615).toNat = 2^64 - 1 := by decide

theorem bit_ones_shl {s : UInt64} {k : Nat} (hs : s.toNat < 64) (hk : k < 64) :
    bit (UInt64.ofInt 18446744073709551615 <<< s) k = decide (s.toNat ≤ k) := by
  simp only [bit, UInt64.toNat_shiftLeft, ones, Nat.mod_eq_of_lt hs, Nat.testBit_mod_two_pow, Nat.testBit_shiftLeft,
    Nat.testBit_two_pow_sub_one]
  by_cases h : s.toNat ≤ k <;> simp [h, hk]; omega

theorem bit_ones_shr {s : UInt64} {k : Nat} (hs : s.toNat < 64) :
    bit (UInt64.ofInt 18446744073709551615 >>> s) k = decide (s.toNat + k < 64) := by
  simp only [bit, UInt64.toNat_shiftRight, ones, Nat.mod_eq_of_lt hs, Nat.testBit_shiftRight, Nat.testBit_two_pow_sub_one]

end Blood

namespace Blood

/-- A run that gives a value got one from its first step. -/
theorem of_bind {α β : Type} {x : Result α} {f : α → Result β} {b : β} (h : x >>= f = pure b) : ∃ a, x = pure a ∧ f a = pure b := by
  rcases x with _ | (_ | a)
  · cases h
  · cases h
  · exact ⟨a, rfl, h⟩

theorem pure_inj {α : Type} {a b : α} (h : (pure a : Result α) = pure b) : a = b := by cases h; rfl

theorem trap_ne {α : Type} {t : Trap} {a : α} : (trap t : Result α) ≠ pure a := fun h => by cases h

theorem of_index {α : Type} {t : Trap} {xs : List α} {i : UInt64} {a : α} (h : index t xs i = pure a) : xs[i.toNat]? = some a := by
  unfold index at h
  split at h
  · rename_i e; rw [e, pure_inj h]
  · exact absurd h trap_ne

theorem slice_all {α : Type} {t : Trap} {xs : List α} (h : xs.length < 2^64) :
    slice t xs (UInt64.ofInt 0) (UInt64.ofNat xs.length) = pure xs := by
  have a : (UInt64.ofInt 0).toNat = 0 := by decide
  have b : (UInt64.ofNat xs.length).toNat = xs.length := by simp [UInt64.toNat_ofNat']; omega
  simp [slice, a, b]

end Blood

namespace Blood

theorem toNat_ofNat64 {n : Nat} (h : n < 2^64) : (UInt64.ofNat n).toNat = n := by
  simp [UInt64.toNat_ofNat']; omega

theorem store_eq {α : Type} {t : Trap} {xs : List α} {i : UInt64} {x : α} (h : i.toNat < xs.length) :
    store t xs i x = pure (xs.set i.toNat x) := by simp only [store, if_pos h]

theorem index_some {α : Type} {t : Trap} {xs : List α} {i : UInt64} {a : α} (h : xs[i.toNat]? = some a) : index t xs i = pure a := by
  simp [index, h]

/-- A count of 64 bits cut to 32 keeps its value below 2^32. -/
theorem cast32 {a : UInt64} (h : a.toNat < 2^32) : (cast a : UInt32).toNat = a.toNat := by
  simp only [cast, Machine.wrap, Machine.value, UInt32.ofInt, UInt32.toNat_ofNat']; omega

theorem cast64 (a : UInt32) : (cast a : UInt64).toNat = a.toNat := by
  have := a.toNat_lt
  simp only [cast, Machine.wrap, Machine.value, UInt64.ofInt, UInt64.toNat_ofNat']; omega

end Blood
