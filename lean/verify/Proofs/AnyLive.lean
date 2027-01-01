import Spec.AnyLive

namespace AnyLive
open Blood

theorem toNat_ofNat {n : Nat} (h : n < 2^64) : (UInt64.ofNat n).toNat = n := by
  simp [UInt64.toNat_ofNat']; omega

theorem loop (n : Nat) : ∀ (i stop : UInt64) (live : List UInt64), i.toNat + n = stop.toNat → stop.toNat ≤ live.length →
    ∃ b, b19 i stop live = pure b ∧
      (b = true ↔ ∃ w, i.toNat ≤ w ∧ w < stop.toNat ∧ ∃ h : w < live.length, live[w] ≠ 0) := by
  induction n with
  | zero =>
    intro i stop live hi _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    refine ⟨false, ?_, ?_⟩
    · rw [b19]; simp [no]
    · simp only [Bool.false_eq_true, false_iff]; rintro ⟨w, a, b, _⟩; omega
  | succ n ih =>
    intro i stop live hi hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have bound := stop.toNat_lt
    have here : i.toNat < live.length := by omega
    have step : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat (by omega)
    have zero : UInt64.ofInt 0 = 0 := by decide
    rw [b19]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq here, zero]
    by_cases z : live[i.toNat] = 0
    · simp only [z, bne_self_eq_false, Bool.false_eq_true, if_false]
      obtain ⟨b, run, iff⟩ := ih (UInt64.ofNat (i.toNat + 1)) stop live (by omega) hs
      refine ⟨b, run, iff.trans ?_⟩
      rw [step]
      constructor
      · rintro ⟨w, a, c, d⟩; exact ⟨w, by omega, c, d⟩
      · rintro ⟨w, a, c, h, nz⟩
        refine ⟨w, ?_, c, h, nz⟩
        by_contra k
        obtain rfl : w = i.toNat := by omega
        exact nz z
    · simp only [bne_iff_ne.mpr z, if_true]
      exact ⟨true, rfl, by simp only [true_iff]; exact ⟨_, le_refl _, by omega, here, z⟩⟩

theorem correctEmpty : CorrectEmpty := by
  intro live first last h
  have ge : first ≥ last := UInt64.le_iff_toNat_le.mpr h
  rw [run]; simp [ge]

theorem correct : Correct := by
  intro live first last hlt hcover
  have bound := last.toNat_lt
  have ge : ¬ first ≥ last := fun h => by have := UInt64.le_iff_toNat_le.mp h; omega
  have one : (UInt64.ofInt 1).toNat = 1 := by decide
  have six : (UInt64.ofInt 6).toNat = 6 := by decide
  have m63 : (UInt64.ofInt 63).toNat = 63 := by decide
  have zero : UInt64.ofInt 0 = 0 := by decide
  have low : ∀ x : UInt64, (x &&& UInt64.ofInt 63).toNat = x.toNat % 64 := fun x => by
    rw [UInt64.toNat_and, m63]; exact Nat.and_two_pow_sub_one_eq_mod x.toNat 6
  have word : ∀ x : UInt64, (x >>> UInt64.ofInt 6).toNat = x.toNat / 64 := fun x => by
    rw [UInt64.toNat_shiftRight, six, Nat.shiftRight_eq_div_pow]
  rw [run]
  simp only [pure_bind, ge, decide_false, Bool.false_eq_true, if_false, zero,
    shiftBy_eq (show (UInt64.ofInt 6).toNat < 64 by omega), sub_eq (show (UInt64.ofInt 1).toNat ≤ last.toNat by omega), one]
  generalize hz : UInt64.ofNat (last.toNat - 1) = z
  have zval : z.toNat = last.toNat - 1 := by rw [← hz]; exact toNat_ofNat (by omega)
  have lowF := low first
  have lowZ := low z
  have hiAmount : (UInt64.ofNat (63 - z.toNat % 64)).toNat = 63 - z.toNat % 64 := toNat_ofNat (by omega)
  simp only [shiftBy_eq (show (first &&& UInt64.ofInt 63).toNat < 64 by omega), pure_bind,
    sub_eq (show (z &&& UInt64.ofInt 63).toNat ≤ (UInt64.ofInt 63).toNat by omega), m63, lowZ,
    shiftBy_eq (show (UInt64.ofNat (63 - z.toNat % 64)).toNat < 64 by omega)]
  have bitLo : ∀ k < 64, bit (UInt64.ofInt 18446744073709551615 <<< (first &&& UInt64.ofInt 63)) k
      = decide (first.toNat % 64 ≤ k) := fun k hk => by rw [bit_ones_shl (by omega) hk, lowF]
  have bitHi : ∀ k < 64, bit (UInt64.ofInt 18446744073709551615 >>> UInt64.ofNat (63 - z.toNat % 64)) k
      = decide (k ≤ z.toNat % 64) := fun k hk => by
    rw [bit_ones_shr (by omega), hiAmount]; exact decide_eq_decide.mpr (by omega)
  generalize UInt64.ofInt 18446744073709551615 <<< (first &&& UInt64.ofInt 63) = lo at *
  generalize UInt64.ofInt 18446744073709551615 >>> UInt64.ofNat (63 - z.toNat % 64) = hi at *
  have wa := word first
  have wb := word z
  generalize first >>> UInt64.ofInt 6 = a at *
  generalize z >>> UInt64.ofInt 6 = b at *
  have ha : a.toNat < live.length := by omega
  have hb : b.toNat < live.length := by omega
  simp only [index_eq ha, index_eq hb, pure_bind]
  -- A row, as a word and a bit.
  have row : ∀ w k (h : w < live.length), k < 64 → bit live[w] k = true → Live live (64 * w + k) := fun w k h hk hb => by
    have e1 : (64 * w + k) / 64 = w := by omega
    have e2 : (64 * w + k) % 64 = k := by omega
    unfold Live; simp only [e1, e2]; exact ⟨h, hb⟩
  by_cases same : a = b
  · subst same
    simp only [beq_self_eq_true, if_true]
    refine ⟨_, rfl, ?_⟩
    rw [bne_iff_ne, ne_zero_iff]
    constructor
    · rintro ⟨k, hk, h⟩
      simp only [bit_and, bitLo k hk, bitHi k hk, Bool.and_eq_true, decide_eq_true_eq] at h
      exact ⟨64 * a.toNat + k, by omega, by omega, row _ _ ha hk h.1.1⟩
    · rintro ⟨i, h1, h2, h3, h4⟩
      have e : i / 64 = a.toNat := by omega
      refine ⟨i % 64, by omega, ?_⟩
      simp only [bit_and, bitLo _ (show i % 64 < 64 by omega), bitHi _ (show i % 64 < 64 by omega), Bool.and_eq_true,
        decide_eq_true_eq]
      simp only [e] at h4
      exact ⟨⟨h4, by omega⟩, by omega⟩
  · have diff : a.toNat ≠ b.toNat := fun e => same (UInt64.toNat_inj.mp e)
    simp only [beq_eq_false_iff_ne.mpr same, Bool.false_eq_true, if_false]
    by_cases atA : live[a.toNat] &&& lo = 0
    · simp only [atA, bne_self_eq_false, Bool.false_eq_true, if_false]
      by_cases atB : live[b.toNat] &&& hi = 0
      · simp only [atB, bne_self_eq_false, Bool.false_eq_true, if_false]
        have next : (UInt64.ofNat (a.toNat + 1)).toNat = a.toNat + 1 := toNat_ofNat (by omega)
        rw [b15]
        simp only [pure_bind, Bool.false_eq_true, if_false, add_one (show a.toNat + 1 < 2^64 by omega)]
        obtain ⟨r, hr, iff⟩ := loop (b.toNat - (a.toNat + 1)) (UInt64.ofNat (a.toNat + 1)) b live (by omega) (by omega)
        refine ⟨r, hr, iff.trans ?_⟩
        rw [next]
        constructor
        · rintro ⟨w, h1, h2, h, nz⟩
          obtain ⟨k, hk, hbit⟩ := ne_zero_iff.mp nz
          exact ⟨64 * w + k, by omega, by omega, row _ _ h hk hbit⟩
        · rintro ⟨i, h1, h2, h3, h4⟩
          have hk : i % 64 < 64 := by omega
          refine ⟨i / 64, ?_, ?_, h3, ne_zero_iff.mpr ⟨_, hk, h4⟩⟩
          · by_contra c
            have e : i / 64 = a.toNat := by omega
            simp only [e] at h4
            refine absurd atA (ne_zero_iff.mpr ⟨_, hk, ?_⟩)
            simp only [bit_and, bitLo _ hk, h4, Bool.true_and, decide_eq_true_eq]; omega
          · by_contra c
            have e : i / 64 = b.toNat := by omega
            simp only [e] at h4
            refine absurd atB (ne_zero_iff.mpr ⟨_, hk, ?_⟩)
            simp only [bit_and, bitHi _ hk, h4, Bool.true_and, decide_eq_true_eq]; omega
      · simp only [bne_iff_ne.mpr atB, if_true]
        rw [b10, pure_bind, b15]
        refine ⟨true, rfl, by
          simp only [true_iff]
          obtain ⟨k, hk, h⟩ := ne_zero_iff.mp atB
          simp only [bit_and, bitHi k hk, Bool.and_eq_true, decide_eq_true_eq] at h
          exact ⟨64 * b.toNat + k, by omega, by omega, row _ _ hb hk h.1⟩⟩
    · simp only [bne_iff_ne.mpr atA, if_true]
      rw [b10, pure_bind, b15]
      refine ⟨true, rfl, by
        simp only [true_iff]
        obtain ⟨k, hk, h⟩ := ne_zero_iff.mp atA
        simp only [bit_and, bitLo k hk, Bool.and_eq_true, decide_eq_true_eq] at h
        exact ⟨64 * a.toNat + k, by omega, by omega, row _ _ ha hk h.1⟩⟩

end AnyLive

