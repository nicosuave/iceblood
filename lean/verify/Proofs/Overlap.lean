import Spec.PageMayReach
import Blood.FloatLemmas

namespace PageMayReach
open Blood

theorem clamp_pos (x : UInt64) : ∃ n, clamp.run x (UInt64.ofInt 1) (UInt64.ofInt 1000000) = pure n ∧ 0 < n := by
  have ok : clamp_bounds_ok.run (UInt64.ofInt 1) (UInt64.ofInt 1000000) = pure true := by
    have b : UInt64.ofInt 1 < UInt64.ofInt 1000000 := by decide
    have tag : ((.Less : E15).tag == UInt8.ofInt 2) = false := by decide
    simp only [clamp_bounds_ok.run, clamp_bounds_ok.b10, clamp_bounds_ok.b13, Ord_for_u64.run, Ord_for_u64_2.run, Ord_for_u64_2.b8,
      pure_bind, b, decide_true, Bool.not_false, if_true, tag, Bool.false_eq_true, if_false]
  have order : ∀ a b, Ord_for_u64_2.run a b = pure (if a < b then .Less else if a > b then .Greater else .Equal) := by
    intro a b
    simp only [Ord_for_u64_2.run, Ord_for_u64_2.b7, Ord_for_u64_2.b8, pure_bind]
    split_ifs <;> simp_all
  have less : (.Less : E15).tag = UInt8.ofInt 0 := by decide
  simp only [clamp.run, ok, pure_bind, clamp_within.run, Ord_for_u64.run, order, if_true, Bool.false_eq_true, if_false,
    clamp_within.b11, clamp_within.b14, clamp_within.b15]
  by_cases a : x < UInt64.ofInt 1
  · simp only [a, if_true]; exact ⟨_, rfl, by decide⟩
  · have pos : 0 < x := by
      have one : (UInt64.ofInt 1).toNat = 1 := by decide
      rw [UInt64.lt_iff_toNat_lt] at a ⊢
      simp only [one, UInt64.toNat_zero] at a ⊢; omega
    have tag : ((if x > UInt64.ofInt 1 then .Greater else .Equal : E15).tag == UInt8.ofInt 0) = false := by
      split_ifs <;> decide
    simp only [a, if_false, tag, Bool.false_eq_true]
    split_ifs
    all_goals first | exact ⟨_, rfl, pos⟩ | exact ⟨_, rfl, by decide⟩

/-- The exact distance as a float is zero or at least 1, and zero only for equal ends. -/
theorem distance (a b : Int64) :
    0 ≤ Machine.value (Blood.cast (b - a) : UInt64) ∧ (a ≠ b → 1 ≤ Machine.value (Blood.cast (b - a) : UInt64)) := by
  simp only [Machine.value, Blood.cast, Machine.wrap]
  refine ⟨by omega, fun ne => ?_⟩
  by_contra c
  have z : (UInt64.ofInt (b - a).toInt).toNat = 0 := by omega
  have l := (b - a).le_toInt
  have h := (b - a).toInt_lt
  have m : (UInt64.ofInt (b - a).toInt).toNat = ((b - a).toInt % 2^64).toNat := by simp [UInt64.ofInt, UInt64.toNat_ofNat']; omega
  have e : (b - a).toInt = 0 := by omega
  have : b - a = 0 := Int64.toInt_inj.mp (by simpa using e)
  exact ne (by rw [← Int64.sub_add_cancel b a, this, Int64.zero_add])

theorem float_distance (a b : Int64) :
    (Fp.ofInt (Machine.value (Blood.cast (b - a) : UInt64)) : F64) = zero ∨ AtLeast 0 (Fp.ofInt (Machine.value (Blood.cast (b - a) : UInt64))) := by
  have h := (distance a b).1
  by_cases z : Machine.value (Blood.cast (b - a) : UInt64) = 0
  · rw [z]; exact .inl ofInt_zero
  · exact .inr (ofInt_atLeast (by omega))

/-- The end of the function: `drop` is 0, or 1 when there are two values or more. -/
theorem last_block {drop all : F64} {a b : Int64} (h : drop = zero ∨ drop = one ∧ a ≠ b) :
    ∃ n, overlap_ppm.b33 drop b a all = pure n ∧ 0 < n := by
  have part : AtLeast 0 (Fp.sub (Fp.add (Fp.ofInt (Machine.value (Blood.cast (b - a) : UInt64))) one) drop) := by
    rcases h with rfl | ⟨rfl, ne⟩
    · exact sub_zero_atLeast (add_one_atLeast (float_distance a b))
    · exact sub_one_atLeast (add_one_atLeast_two (ofInt_atLeast ((distance a b).2 ne)))
  simp only [overlap_ppm.b33, pure_bind, ofBits_zero, ofBits_one, not_le_zero part, Bool.false_eq_true, if_false]
  obtain ⟨n, run, pos⟩ := clamp_pos (floatToInt (Fp.mul (Fp.div (Fp.sub (Fp.add (Fp.ofInt (Machine.value (Blood.cast (b - a) : UInt64))) one) drop) all)
    (Fp.ofBits binary64 4696837146684686336)))
  exact ⟨n, by rw [run]; rfl, pos⟩

theorem drop_block {a b max min v : Int64} {but : E12} (h1 : a ≤ v) (h2 : v ≤ b) (h3 : but ≠ .Some v) :
    ∃ n, overlap_ppm.b22 b max min but a = pure n ∧ 0 < n := by
  simp only [overlap_ppm.b22, overlap_ppm.b23, pure_bind, ofBits_zero, ofBits_one]
  rcases but with _ | w
  · have : ((.None : E12).tag == UInt8.ofInt 1) = false := by decide
    simp only [this, Bool.false_eq_true, if_false]; exact last_block (.inl rfl)
  · have : ((.Some w : E12).tag == UInt8.ofInt 1) = true := rfl
    simp only [this, if_true, pure_bind]
    by_cases x : w ≥ a
    · by_cases y : w ≤ b
      · simp only [x, y, decide_true, if_true]
        refine last_block (.inr ⟨rfl, fun e => h3 ?_⟩)
        subst e
        rw [Int64.le_antisymm y x, Int64.le_antisymm h2 h1]
      · simp only [x, y, decide_true, decide_false, Bool.false_eq_true, if_true, if_false]; exact last_block (.inl rfl)
    · simp only [x, decide_false, Bool.false_eq_true, if_false]; exact last_block (.inl rfl)

theorem overlapCorrect : OverlapCorrect := by
  intro min max lo hi but v h1 h2 h3 h4 h5
  have a : ¬ max < min := Int64.not_lt.mpr (Int64.le_trans h1 h2)
  have b : ¬ max < lo := Int64.not_lt.mpr (Int64.le_trans h3 h2)
  have c : ¬ min > hi := Int64.not_lt.mpr (Int64.le_trans h1 h4)
  simp only [overlap_ppm.run, overlap_ppm.b11, overlap_ppm.b18, pure_bind, a, b, c, decide_false, Bool.false_eq_true, if_false]
  by_cases d : lo > min <;> by_cases e : hi < max <;>
    simp only [d, e, decide_true, decide_false, Bool.false_eq_true, if_true, if_false] <;>
    apply drop_block (v := v) <;> assumption

end PageMayReach
