import Blood.Lemmas

/- What rounding keeps: a number that is at least a power of two, and not a fraction, is still at least that afterwards. -/
namespace Blood

theorem two_pos (e : Int) : 0 < two e := zpow_pos (by norm_num) e
theorem two_add (a b : Int) : two (a + b) = two a * two b := zpow_add₀ (by norm_num) a b
theorem two_natCast (n : Nat) : two n = ((2^n : Nat) : Rat) := by simp [two]

theorem exponent_le {q : Rat} (h : 0 < q) : two (exponent q) ≤ q := by
  unfold exponent
  simp only
  split
  · have num : 0 < q.num := Rat.num_pos.mpr h
    have a : 2 ^ q.num.toNat.log2 ≤ q.num.toNat := Nat.log2_self_le (by omega)
    have b : q.den < 2 ^ (q.den.log2 + 1) := Nat.lt_log2_self
    have den : (0 : Rat) < q.den := by exact_mod_cast q.den_pos
    have a' : two q.num.toNat.log2 ≤ q.num := by
      rw [two_natCast]; have : ((2 ^ q.num.toNat.log2 : Nat) : Int) ≤ q.num := by omega
      exact_mod_cast this
    have b' : (q.den : Rat) ≤ two (q.den.log2 + 1) := by
      have := two_natCast (q.den.log2 + 1); push_cast at this; rw [this]; exact_mod_cast b.le
    have whole : q * q.den = q.num := Rat.mul_den_eq_num q
    have split : two q.num.toNat.log2 = two ((q.num.toNat.log2 : Int) - q.den.log2 - 1) * two (q.den.log2 + 1) := by
      rw [← two_add]; congr 1; omega
    by_contra c
    push Not at c
    have : q * q.den < two q.num.toNat.log2 := by
      rw [split]; exact mul_lt_mul c b' den (two_pos _).le
    linarith
  · rename_i c; exact not_lt.mp c

theorem nearest_ge {q : Rat} {n : Int} (h : (n : Rat) ≤ q) : n ≤ nearest q := by
  have : n ≤ q.floor := Rat.le_floor_iff.mpr h
  unfold nearest; simp only; split_ifs <;> omega

/-- Infinite, or at least `2^j`. -/
def AtLeast (j : Nat) (x : F64) : Prop := x = .inf false ∨ ∃ q, two j ≤ q ∧ x = .finite false q

theorem round_atLeast {j : Nat} {q : Rat} (h : two j ≤ q) : AtLeast j (Fp.round false q) := by
  have pos : 0 < q := lt_of_lt_of_le (two_pos _) h
  have key : two j ≤ (nearest (q / two (Fp.last binary64 q)) : Rat) * two (Fp.last binary64 q) := by
    have p := two_pos (Fp.last binary64 q)
    -- Some power of two that isn't below `2^j` is a multiple of the last digit.
    obtain ⟨k, n, hk, hq, hn⟩ : ∃ k : Int, ∃ n : Nat, (j : Int) ≤ k ∧ two k ≤ q ∧ k = n + Fp.last binary64 q := by
      by_cases c : Fp.last binary64 q ≤ j
      · exact ⟨j, (j - Fp.last binary64 q).toNat, le_refl _, h, by omega⟩
      · refine ⟨exponent q, 52, ?_, exponent_le pos, ?_⟩ <;>
          simp only [Fp.last, binary64] at c ⊢ <;> omega
    have whole : ((2^n : Nat) : Int) ≤ nearest (q / two (Fp.last binary64 q)) := by
      apply nearest_ge
      rw [le_div_iff₀ p, Int.cast_natCast, ← two_natCast, ← two_add, ← hn]; exact hq
    calc two j ≤ two k := zpow_le_zpow_right₀ (by norm_num) hk
      _ = ((2^n : Nat) : Rat) * two (Fp.last binary64 q) := by rw [hn, two_add, two_natCast]
      _ ≤ _ := by
        apply mul_le_mul_of_nonneg_right _ p.le
        exact_mod_cast whole
  unfold Fp.round
  rw [if_neg pos.ne']
  simp only
  split
  · exact .inl rfl
  · exact .inr ⟨_, key, rfl⟩

theorem ofExact_atLeast {j : Nat} {q : Rat} (h : two j ≤ q) : AtLeast j (Fp.ofExact q) := by
  have : ¬ q < 0 := not_lt.mpr ((two_pos _).le.trans h)
  rw [Fp.ofExact, if_neg this]; exact round_atLeast h

def zero : F64 := .finite false 0
def one : F64 := .finite false 1

theorem ofBits_zero : (Fp.ofBits binary64 0 : F64) = zero := by decide +kernel
theorem ofBits_one : (Fp.ofBits binary64 4607182418800017408 : F64) = one := by decide +kernel

theorem ofInt_zero : (Fp.ofInt 0 : F64) = zero := by decide +kernel

theorem add_one_atLeast {x : F64} : x = zero ∨ AtLeast 0 x → AtLeast 0 (Fp.add x one) := by
  rintro (rfl | rfl | ⟨q, h, rfl⟩)
  · have : Fp.add zero one = (Fp.ofExact 1 : F64) := by decide +kernel
    rw [this]; exact ofExact_atLeast (by simp [two])
  · exact .inl rfl
  · simp only [two, Nat.cast_zero, zpow_zero] at h
    simp only [Fp.add, one, Fp.signed, Bool.false_eq_true, if_false]
    rw [if_neg (by linarith)]
    exact ofExact_atLeast (by simp only [two, Nat.cast_zero, zpow_zero]; linarith)

theorem add_one_atLeast_two {x : F64} : AtLeast 0 x → AtLeast 1 (Fp.add x one) := by
  rintro (rfl | ⟨q, h, rfl⟩)
  · exact .inl rfl
  · simp only [two, Nat.cast_zero, zpow_zero] at h
    simp only [Fp.add, one, Fp.signed, Bool.false_eq_true, if_false]
    rw [if_neg (by linarith)]
    exact ofExact_atLeast (by simp only [two, Nat.cast_one, zpow_one]; linarith)

theorem sub_zero_atLeast {x : F64} : AtLeast 0 x → AtLeast 0 (Fp.sub x zero) := by
  rintro (rfl | ⟨q, h, rfl⟩)
  · exact .inl rfl
  · have h' := h
    simp only [two, Nat.cast_zero, zpow_zero] at h'
    simp only [Fp.sub, Fp.neg, zero, Fp.add, Fp.signed, Bool.false_eq_true, if_false, Bool.not_false, if_true, neg_zero, add_zero]
    rw [if_neg (by linarith)]
    exact ofExact_atLeast h

theorem sub_one_atLeast {x : F64} : AtLeast 1 x → AtLeast 0 (Fp.sub x one) := by
  rintro (rfl | ⟨q, h, rfl⟩)
  · exact .inl rfl
  · simp only [two, Nat.cast_one, zpow_one] at h
    simp only [Fp.sub, Fp.neg, one, Fp.add, Fp.signed, Bool.false_eq_true, if_false, Bool.not_false, if_true]
    rw [if_neg (by linarith)]
    exact ofExact_atLeast (by simp only [two, Nat.cast_zero, zpow_zero]; linarith)

theorem not_le_zero {x : F64} : AtLeast 0 x → Fp.le x zero = false := by
  rintro (rfl | ⟨q, h, rfl⟩)
  · rfl
  · simp only [two, Nat.cast_zero, zpow_zero] at h
    have a : ¬ q < 0 := by linarith
    have b : ¬ q = 0 := by linarith
    simp [Fp.le, Fp.lt, Fp.eq, zero, Fp.signed, a, b]

theorem ofInt_atLeast {n : Int} (h : 1 ≤ n) : AtLeast 0 (Fp.ofInt n) :=
  ofExact_atLeast (by simp only [two, Nat.cast_zero, zpow_zero]; exact_mod_cast h)

end Blood
