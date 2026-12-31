/-
  Machine-checked correctness proof for `Interval` (`pkg/engine/interval.blood`).
  Proves `IcebloodVerify.Compiled.Interval.Spec.IntervalFullSpec` and constructs
  `IcebloodVerify.Compiled.Interval.solution : ProofContract.ExpectedSolution`.
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.Interval.Generated
import IcebloodVerify.Compiled.Interval.Spec
import IcebloodVerify.Compiled.Interval.Contract

namespace IcebloodVerify.Compiled.Interval

open IcebloodVerify
open IcebloodVerify.Blood
open IcebloodVerify.Compiled.Interval.Generated
open IcebloodVerify.Compiled.Interval.Spec

/-! ### Helper lemmas on `Int64`, `Wide`, and `opt_*` -/

private theorem int64_gt_iff_toInt (a b : Int64) : a > b ↔ a.toInt > b.toInt :=
  int64_lt_iff_toInt b a

private theorem int64_ge_iff_toInt (a b : Int64) : a ≥ b ↔ a.toInt ≥ b.toInt :=
  int64_le_iff_toInt b a

private theorem int64_zero_toInt : (0 : Int64).toInt = 0 := by decide

private theorem int64_one_toInt : (1 : Int64).toInt = 1 := by decide

private theorem int64_neg_one_toInt : (-1 : Int64).toInt = -1 := by decide

private theorem int64_sub_one_toInt_of_pos {k : Int64} (hk : 0 < k.toInt) :
    (k - 1).toInt = k.toInt - 1 := by
  have hb := int64_toInt_bounds k
  rw [Int64.toInt_sub, int64_one_toInt]
  change Int.bmod (k.toInt - 1) (2 ^ 64) = k.toInt - 1
  rw [Int.bmod_eq_of_le_mul_two] <;> simp only [I64_MIN, I64_MAX] at hb <;> omega

private theorem wide_ofInt_eq_some {z : Int} {w : Wide} (h : Wide.ofInt z = some w) :
    w.val = z := by
  unfold Wide.ofInt at h
  split at h
  · cases h; rfl
  · cases h

private theorem wide_narrow_eq_some {w : Wide} {x : Int64} (h : Wide.narrow w = some x) :
    x.toInt = w.val := by
  unfold Wide.narrow at h
  split at h
  · next hf =>
    cases h
    have ⟨hlo, hhi⟩ := (fitsI64_iff w.val).mp hf
    exact int64_ofInt_toInt_of_fits hlo hhi
  · cases h

private theorem opt_neg_eq_some {a : Option Int64} {r : Int64} (h : opt_neg a = some r) :
    ∃ x, a = some x ∧ r.toInt = -x.toInt := by
  cases a with
  | none => simp [opt_neg] at h
  | some x =>
    simp only [opt_neg, bind, Option.bind] at h
    cases hw : Wide.neg (Wide.of x) with
    | none => simp [hw] at h
    | some s =>
      simp [hw] at h
      have hs : s.val = -x.toInt := wide_ofInt_eq_some hw
      have hr : r.toInt = s.val := wide_narrow_eq_some h
      exact ⟨x, rfl, hr.trans hs⟩

private theorem opt_add_eq_some {a b : Option Int64} {r : Int64} (h : opt_add a b = some r) :
    ∃ x y, a = some x ∧ b = some y ∧ r.toInt = x.toInt + y.toInt := by
  cases a with
  | none => simp [opt_add] at h
  | some x =>
    cases b with
    | none => simp [opt_add] at h
    | some y =>
      simp only [opt_add, bind, Option.bind] at h
      cases hw : Wide.add (Wide.of x) (Wide.of y) with
      | none => simp [hw] at h
      | some s =>
        simp [hw] at h
        have hs : s.val = x.toInt + y.toInt := wide_ofInt_eq_some hw
        have hr : r.toInt = s.val := wide_narrow_eq_some h
        exact ⟨x, y, rfl, rfl, hr.trans hs⟩

private theorem opt_sub_eq_some {a b : Option Int64} {r : Int64} (h : opt_sub a b = some r) :
    ∃ x y, a = some x ∧ b = some y ∧ r.toInt = x.toInt - y.toInt := by
  cases a with
  | none => simp [opt_sub] at h
  | some x =>
    cases b with
    | none => simp [opt_sub] at h
    | some y =>
      simp only [opt_sub, bind, Option.bind] at h
      cases hw : Wide.sub (Wide.of x) (Wide.of y) with
      | none => simp [hw] at h
      | some s =>
        simp [hw] at h
        have hs : s.val = x.toInt - y.toInt := wide_ofInt_eq_some hw
        have hr : r.toInt = s.val := wide_narrow_eq_some h
        exact ⟨x, y, rfl, rfl, hr.trans hs⟩

private theorem opt_mul_eq_some {a b : Option Int64} {r : Int64} (h : opt_mul a b = some r) :
    ∃ x y, a = some x ∧ b = some y ∧ r.toInt = x.toInt * y.toInt := by
  cases a with
  | none => simp [opt_mul] at h
  | some x =>
    cases b with
    | none => simp [opt_mul] at h
    | some y =>
      simp only [opt_mul, bind, Option.bind] at h
      cases hw : Wide.mul (Wide.of x) (Wide.of y) with
      | none => simp [hw] at h
      | some s =>
        simp [hw] at h
        have hs : s.val = x.toInt * y.toInt := wide_ofInt_eq_some hw
        have hr : r.toInt = s.val := wide_narrow_eq_some h
        exact ⟨x, y, rfl, rfl, hr.trans hs⟩

private theorem wide_divRem_eq_some {a b qw rw : Wide} (h : Wide.divRem a b = some (qw, rw)) :
    b.val ≠ 0 ∧ qw.val = a.val.tdiv b.val ∧ rw.val = a.val.tmod b.val := by
  unfold Wide.divRem at h
  split at h
  · cases h
  · next hne =>
    have hb0 : b.val ≠ 0 := by
      intro h0
      exact hne (by simp [h0])
    cases hq : Wide.ofInt (a.val.tdiv b.val) with
    | none => simp [hq] at h
    | some q0 =>
      cases hr : Wide.ofInt (a.val.tmod b.val) with
      | none => simp [hq, hr] at h
      | some r0 =>
        simp [hq, hr] at h
        rcases h with ⟨rfl, rfl⟩
        exact ⟨hb0, wide_ofInt_eq_some hq, wide_ofInt_eq_some hr⟩

private theorem opt_div_trunc_eq_some {a b r : Int64} (h : opt_div_trunc a b = some r) :
    b.toInt ≠ 0 ∧ r.toInt = a.toInt.tdiv b.toInt := by
  simp only [opt_div_trunc] at h
  cases hd : Wide.divRem (Wide.of a) (Wide.of b) with
  | none => simp [hd] at h
  | some qr =>
    rcases qr with ⟨qw, rw⟩
    simp [hd] at h
    have ⟨hb0, hq, _⟩ := wide_divRem_eq_some hd
    exact ⟨hb0, (wide_narrow_eq_some h).trans hq⟩

/-! ### Exact `Int.tdiv` / `Int.tmod` arithmetic lemmas -/

private theorem tdiv_mul_add_tmod (a b : Int) : a.tdiv b * b + a.tmod b = a := by
  have h := Int.mul_tdiv_add_tmod a b
  rw [Int.mul_comm] at h
  exact h

private theorem tmod_nonneg_of_nonneg {a b : Int} (ha : 0 ≤ a) : 0 ≤ a.tmod b :=
  Int.tmod_nonneg b ha

private theorem tmod_lt_of_pos {a b : Int} (hb : 0 < b) : a.tmod b < b :=
  Int.tmod_lt_of_pos a hb

private theorem tmod_nonpos_of_nonpos {a b : Int} (ha : a ≤ 0) : a.tmod b ≤ 0 := by
  have h := Int.neg_tmod a b
  have hnn : 0 ≤ (-a).tmod b := Int.tmod_nonneg b (by omega)
  omega

private theorem neg_lt_tmod_of_pos {a b : Int} (hb : 0 < b) : -b < a.tmod b := by
  have h := Int.neg_tmod a b
  have hlt : (-a).tmod b < b := Int.tmod_lt_of_pos (-a) hb
  omega

private theorem tdiv_bounds_of_pos {a b : Int} (hb : 0 < b) :
    (0 ≤ a → a.tdiv b * b ≤ a ∧ a < (a.tdiv b + 1) * b) ∧
    (a ≤ 0 → (a.tdiv b - 1) * b < a ∧ a ≤ a.tdiv b * b) := by
  have hdm := tdiv_mul_add_tmod a b
  have hlt := tmod_lt_of_pos (a := a) hb
  have hgt := neg_lt_tmod_of_pos (a := a) hb
  constructor
  · intro ha
    have hnn := tmod_nonneg_of_nonneg (b := b) ha
    rw [Int.add_mul, Int.one_mul]
    omega
  · intro ha
    have hnp := tmod_nonpos_of_nonpos (b := b) ha
    rw [Int.sub_mul, Int.one_mul]
    omega

private theorem lt_of_mul_lt_mul_right' {x y b : Int} (h : x * b < y * b) (hb : 0 < b) :
    x < y := by
  by_cases hlt : x < y
  · exact hlt
  · have hle : y ≤ x := by omega
    have hmul := Int.mul_le_mul_of_nonneg_right hle (by omega : 0 ≤ b)
    omega

private theorem tdiv_mono_left_of_pos {a1 a2 b : Int} (hle : a1 ≤ a2) (hb : 0 < b) :
    a1.tdiv b ≤ a2.tdiv b := by
  by_cases h1 : 0 ≤ a1
  · have h2 : 0 ≤ a2 := by omega
    have ⟨h1l, _⟩ := (tdiv_bounds_of_pos (a := a1) hb).1 h1
    have ⟨_, h2u⟩ := (tdiv_bounds_of_pos (a := a2) hb).1 h2
    have hlt : a1.tdiv b * b < (a2.tdiv b + 1) * b := by omega
    have := lt_of_mul_lt_mul_right' hlt hb
    omega
  · by_cases h2 : 0 ≤ a2
    · have hq1 : a1.tdiv b ≤ 0 := by
        have ⟨h1l, _⟩ := (tdiv_bounds_of_pos (a := a1) hb).2 (by omega)
        rw [Int.sub_mul, Int.one_mul] at h1l
        have hlt : a1.tdiv b * b < 1 * b := by rw [Int.one_mul]; omega
        have := lt_of_mul_lt_mul_right' hlt hb
        omega
      have hq2 : 0 ≤ a2.tdiv b := by
        have ⟨_, h2u⟩ := (tdiv_bounds_of_pos (a := a2) hb).1 h2
        have hlt0 : 0 * b < (a2.tdiv b + 1) * b := by simp; omega
        have := lt_of_mul_lt_mul_right' hlt0 hb
        omega
      omega
    · have ⟨h1l, _⟩ := (tdiv_bounds_of_pos (a := a1) hb).2 (by omega)
      have ⟨_, h2u⟩ := (tdiv_bounds_of_pos (a := a2) hb).2 (by omega)
      have hlt : (a1.tdiv b - 1) * b < a2.tdiv b * b := by omega
      have := lt_of_mul_lt_mul_right' hlt hb
      omega

private theorem tdiv_anti_right_of_nonneg {a b1 b2 : Int} (ha : 0 ≤ a) (hb1 : 0 < b1) (hble : b1 ≤ b2) :
    a.tdiv b2 ≤ a.tdiv b1 := by
  have hb2 : 0 < b2 := by omega
  have ⟨h2l, h2u⟩ := (tdiv_bounds_of_pos (a := a) hb2).1 ha
  have ⟨_, h1u⟩ := (tdiv_bounds_of_pos (a := a) hb1).1 ha
  have hq2nn : 0 ≤ a.tdiv b2 := by
    have hlt0 : 0 * b2 < (a.tdiv b2 + 1) * b2 := by simp; omega
    have := lt_of_mul_lt_mul_right' hlt0 hb2
    omega
  have hmul : a.tdiv b2 * b1 ≤ a.tdiv b2 * b2 := Int.mul_le_mul_of_nonneg_left hble hq2nn
  have hlt : a.tdiv b2 * b1 < (a.tdiv b1 + 1) * b1 := by omega
  have := lt_of_mul_lt_mul_right' hlt hb1
  omega

private theorem tdiv_mono_right_of_nonpos {a b1 b2 : Int} (ha : a ≤ 0) (hb1 : 0 < b1) (hble : b1 ≤ b2) :
    a.tdiv b1 ≤ a.tdiv b2 := by
  have h := tdiv_anti_right_of_nonneg (a := -a) (by omega) hb1 hble
  rw [Int.neg_tdiv, Int.neg_tdiv] at h
  omega

private theorem opt_div_floor_bounds_of_pos {a b r : Int64} (hb : 0 < b.toInt)
    (h : opt_div_floor a b = some r) :
    r.toInt * b.toInt ≤ a.toInt ∧ a.toInt < (r.toInt + 1) * b.toInt := by
  simp only [opt_div_floor, bind, Option.bind] at h
  cases hd : Wide.divRem (Wide.of a) (Wide.of b) with
  | none => simp [hd] at h
  | some qr =>
    rcases qr with ⟨qw, rw⟩
    simp only [hd] at h
    have ⟨_, hq, hr⟩ := wide_divRem_eq_some hd
    change qw.val = a.toInt.tdiv b.toInt at hq
    change rw.val = a.toInt.tmod b.toInt at hr
    have hdm := tdiv_mul_add_tmod a.toInt b.toInt
    have hlt := tmod_lt_of_pos (a := a.toInt) hb
    have hgt := neg_lt_tmod_of_pos (a := a.toInt) hb
    have hxor := int64_xor_neg_iff a b
    by_cases hcond : (rw != Wide.of 0 && decide ((a ^^^ b) < 0)) = true
    · simp only [hcond, ↓reduceIte] at h
      cases hsub : Wide.sub qw (Wide.of 1) with
      | none => simp [hsub] at h
      | some adj =>
        simp [hsub] at h
        have hadj : adj.val = qw.val - 1 := wide_ofInt_eq_some hsub
        have hrval : r.toInt = a.toInt.tdiv b.toInt - 1 := by
          have := wide_narrow_eq_some h
          omega
        have hcond' : rw ≠ Wide.of 0 ∧ (a ^^^ b) < 0 := by
          simp only [Bool.and_eq_true, bne_iff_ne, decide_eq_true_eq] at hcond
          exact hcond
        have ha_neg : a.toInt < 0 := by
          have := hxor.mp hcond'.2
          omega
        have hrm_ne : a.toInt.tmod b.toInt ≠ 0 := by
          intro h0
          apply hcond'.1
          cases rw
          simp [Wide.of, int64_zero_toInt] at hr ⊢
          omega
        have hrm_le : a.toInt.tmod b.toInt ≤ 0 := tmod_nonpos_of_nonpos (by omega)
        rw [hrval, Int.sub_mul, Int.one_mul]
        have heq : (a.toInt.tdiv b.toInt - 1 + 1) * b.toInt = a.toInt.tdiv b.toInt * b.toInt := by
          congr 1; omega
        rw [heq]
        omega
    · simp only [hcond, Bool.false_eq_true, ↓reduceIte] at h
      have hrval : r.toInt = a.toInt.tdiv b.toInt := (wide_narrow_eq_some h).trans hq
      rw [hrval]
      by_cases ha : 0 ≤ a.toInt
      · exact (tdiv_bounds_of_pos hb).1 ha
      · have hrm0 : a.toInt.tmod b.toInt = 0 := by
          have hxlt : (a ^^^ b) < 0 := hxor.mpr (by constructor <;> intro <;> omega)
          have hrweq : rw = Wide.of 0 := by
            by_cases heq : rw = Wide.of 0
            · exact heq
            · exfalso
              apply hcond
              simp [bne_iff_ne, heq, hxlt]
          have : rw.val = 0 := by rw [hrweq]; exact int64_zero_toInt
          omega
        rw [Int.add_mul, Int.one_mul]
        omega

private theorem opt_div_ceil_bounds_of_pos {a b r : Int64} (hb : 0 < b.toInt)
    (h : opt_div_ceil a b = some r) :
    (r.toInt - 1) * b.toInt < a.toInt ∧ a.toInt ≤ r.toInt * b.toInt := by
  simp only [opt_div_ceil, bind, Option.bind] at h
  cases hd : Wide.divRem (Wide.of a) (Wide.of b) with
  | none => simp [hd] at h
  | some qr =>
    rcases qr with ⟨qw, rw⟩
    simp only [hd] at h
    have ⟨_, hq, hr⟩ := wide_divRem_eq_some hd
    change qw.val = a.toInt.tdiv b.toInt at hq
    change rw.val = a.toInt.tmod b.toInt at hr
    have hdm := tdiv_mul_add_tmod a.toInt b.toInt
    have hlt := tmod_lt_of_pos (a := a.toInt) hb
    have hgt := neg_lt_tmod_of_pos (a := a.toInt) hb
    have hxor := int64_xor_neg_iff a b
    have hge_iff_not_lt : ((a ^^^ b) ≥ 0) ↔ ¬((a ^^^ b) < 0) := by
      rw [int64_ge_iff_toInt, int64_lt_iff_toInt]
      omega
    by_cases hcond : (rw != Wide.of 0 && decide ((a ^^^ b) ≥ 0)) = true
    · simp only [hcond, ↓reduceIte] at h
      cases hadd : Wide.add qw (Wide.of 1) with
      | none => simp [hadd] at h
      | some adj =>
        simp [hadd] at h
        have hadj : adj.val = qw.val + 1 := wide_ofInt_eq_some hadd
        have hrval : r.toInt = a.toInt.tdiv b.toInt + 1 := by
          have := wide_narrow_eq_some h
          omega
        have hcond' : rw ≠ Wide.of 0 ∧ (a ^^^ b) ≥ 0 := by
          simp only [Bool.and_eq_true, bne_iff_ne, decide_eq_true_eq] at hcond
          exact hcond
        have ha_nn : 0 ≤ a.toInt := by
          by_cases hnn : 0 ≤ a.toInt
          · exact hnn
          · exfalso
            exact (hge_iff_not_lt.mp hcond'.2) (hxor.mpr (by constructor <;> intro <;> omega))
        have hrm_ne : a.toInt.tmod b.toInt ≠ 0 := by
          intro h0
          apply hcond'.1
          cases rw
          simp [Wide.of, int64_zero_toInt] at hr ⊢
          omega
        have hrm_nn : 0 ≤ a.toInt.tmod b.toInt := tmod_nonneg_of_nonneg ha_nn
        rw [hrval]
        have heq : (a.toInt.tdiv b.toInt + 1 - 1) * b.toInt = a.toInt.tdiv b.toInt * b.toInt := by
          congr 1; omega
        rw [heq, Int.add_mul, Int.one_mul]
        omega
    · simp only [hcond, Bool.false_eq_true, ↓reduceIte] at h
      have hrval : r.toInt = a.toInt.tdiv b.toInt := (wide_narrow_eq_some h).trans hq
      rw [hrval]
      by_cases ha : a.toInt ≤ 0
      · exact (tdiv_bounds_of_pos hb).2 ha
      · have hrm0 : a.toInt.tmod b.toInt = 0 := by
          have hxge : (a ^^^ b) ≥ 0 := hge_iff_not_lt.mpr (by
            intro hlt'
            have := hxor.mp hlt'
            omega)
          have hrweq : rw = Wide.of 0 := by
            by_cases heq : rw = Wide.of 0
            · exact heq
            · exfalso
              apply hcond
              simp [bne_iff_ne, heq, hxge]
          have : rw.val = 0 := by rw [hrweq]; exact int64_zero_toInt
          omega
        rw [Int.sub_mul, Int.one_mul]
        omega

/-! ### Helper lemmas on `Interval.contains` and `Interval.range` -/

theorem contains_iff (a : Interval) (v : Int64) :
    a.contains v = true ↔
      a.empty = false ∧
      (∀ l, a.lo = some l → l.toInt ≤ v.toInt) ∧
      (∀ h, a.hi = some h → v.toInt ≤ h.toInt) := by
  unfold Interval.contains
  cases he : a.empty
  · simp only [Bool.false_eq_true, ↓reduceIte, true_and]
    cases hlo : a.lo <;> cases hhi : a.hi <;>
      simp [int64_lt_iff_toInt] <;> omega
  · simp

theorem contains_any (v : Int64) : Interval.any.contains v = true := by
  simp [Interval.any, Interval.contains]

theorem contains_emptyVal (v : Int64) : Interval.emptyVal.contains v = false := by
  simp [Interval.emptyVal, Interval.contains]

theorem contains_point (x v : Int64) :
    (Interval.point x).contains v = true ↔ v = x := by
  rw [contains_iff, int64_eq_iff_toInt]
  simp only [Interval.point, true_and, Option.some.injEq]
  constructor
  · intro ⟨h1, h2⟩
    have := h1 x rfl
    have := h2 x rfl
    omega
  · intro h
    constructor <;> intro y hy <;> subst hy <;> omega

theorem contains_range (lo hi : Option Int64) (v : Int64) :
    (Interval.range lo hi).contains v = true ↔
      (∀ l, lo = some l → l.toInt ≤ v.toInt) ∧
      (∀ h, hi = some h → v.toInt ≤ h.toInt) := by
  unfold Interval.range
  cases lo with
  | none =>
    rw [contains_iff]
    simp
  | some a =>
    cases hi with
    | none =>
      rw [contains_iff]
      simp
    | some b =>
      by_cases hgt : a > b
      · simp only [hgt, ↓reduceIte, contains_emptyVal, Bool.false_eq_true, false_iff]
        rw [int64_gt_iff_toInt] at hgt
        intro ⟨h1, h2⟩
        have := h1 a rfl
        have := h2 b rfl
        omega
      · simp only [hgt, ↓reduceIte]
        rw [contains_iff]
        simp

/-! ### 1. Lattice operations soundness -/

theorem intersect_sound (a b : Interval) (v : Int64) :
    (a.intersect b).contains v = (a.contains v && b.contains v) := by
  apply Bool.eq_iff_iff.mpr
  rw [Bool.and_eq_true, contains_iff a v, contains_iff b v]
  unfold Interval.intersect
  cases hae : a.empty <;> cases hbe : b.empty
  · simp only [Bool.or_self, Bool.false_eq_true, ↓reduceIte, true_and]
    rw [contains_range]
    constructor
    · intro ⟨hlo, hhi⟩
      constructor
      · constructor
        · intro l hal
          cases hbl : b.lo with
          | none => exact hlo l (by simp [hal, hbl])
          | some bl =>
            by_cases hge : l ≥ bl
            · exact hlo l (by simp [hal, hbl, hge])
            · have := hlo bl (by simp [hal, hbl, hge])
              rw [int64_ge_iff_toInt] at hge
              omega
        · intro h hah
          cases hbh : b.hi with
          | none => exact hhi h (by simp [hah, hbh])
          | some bh =>
            by_cases hle : h ≤ bh
            · exact hhi h (by simp [hah, hbh, hle])
            · have := hhi bh (by simp [hah, hbh, hle])
              rw [int64_le_iff_toInt] at hle
              omega
      · constructor
        · intro l hbl
          cases hal : a.lo with
          | none => exact hlo l (by simp [hal, hbl])
          | some al =>
            by_cases hge : al ≥ l
            · have := hlo al (by simp [hal, hbl, hge])
              rw [int64_ge_iff_toInt] at hge
              omega
            · exact hlo l (by simp [hal, hbl, hge])
        · intro h hbh
          cases hah : a.hi with
          | none => exact hhi h (by simp [hah, hbh])
          | some ah =>
            by_cases hle : ah ≤ h
            · have := hhi ah (by simp [hah, hbh, hle])
              rw [int64_le_iff_toInt] at hle
              omega
            · exact hhi h (by simp [hah, hbh, hle])
    · intro ⟨⟨hal, hah⟩, ⟨hbl, hbh⟩⟩
      constructor
      · intro l hl
        cases ha : a.lo with
        | none =>
          cases hb : b.lo with
          | none => simp [ha, hb] at hl
          | some bl' =>
            simp [ha, hb] at hl
            subst hl
            exact hbl bl' hb
        | some al' =>
          cases hb : b.lo with
          | none =>
            simp [ha, hb] at hl
            subst hl
            exact hal al' ha
          | some bl' =>
            simp [ha, hb] at hl
            split at hl <;> subst hl
            · exact hal al' ha
            · exact hbl bl' hb
      · intro h hh
        cases ha : a.hi with
        | none =>
          cases hb : b.hi with
          | none => simp [ha, hb] at hh
          | some bh' =>
            simp [ha, hb] at hh
            subst hh
            exact hbh bh' hb
        | some ah' =>
          cases hb : b.hi with
          | none =>
            simp [ha, hb] at hh
            subst hh
            exact hah ah' ha
          | some bh' =>
            simp [ha, hb] at hh
            split at hh <;> subst hh
            · exact hah ah' ha
            · exact hbh bh' hb
  · simp [contains_emptyVal]
  · simp [contains_emptyVal]
  · simp [contains_emptyVal]

theorem union_sound (a b : Interval) (v : Int64)
    (h : a.contains v = true ∨ b.contains v = true) :
    (a.union b).contains v = true := by
  unfold Interval.union
  cases hae : a.empty
  · cases hbe : b.empty
    · simp only [Bool.false_eq_true, ↓reduceIte]
      rw [contains_range]
      rcases h with ha | hb
      · have ⟨_, halo, hahi⟩ := (contains_iff a v).mp ha
        constructor
        · intro l hl
          cases h1 : a.lo <;> cases h2 : b.lo <;> simp [h1, h2] at hl
          next al bl =>
            split at hl
            · subst hl; exact halo al h1
            · next hle =>
              subst hl
              have := halo al h1
              rw [int64_le_iff_toInt] at hle
              omega
        · intro hi hhi
          cases h1 : a.hi <;> cases h2 : b.hi <;> simp [h1, h2] at hhi
          next ah bh =>
            split at hhi
            · subst hhi; exact hahi ah h1
            · next hge =>
              subst hhi
              have := hahi ah h1
              rw [int64_le_iff_toInt] at hge
              omega
      · have ⟨_, hblo, hbhi⟩ := (contains_iff b v).mp hb
        constructor
        · intro l hl
          cases h1 : a.lo <;> cases h2 : b.lo <;> simp [h1, h2] at hl
          next al bl =>
            split at hl
            · next hle =>
              subst hl
              have := hblo bl h2
              rw [int64_le_iff_toInt] at hle
              omega
            · subst hl; exact hblo bl h2
        · intro hi hhi
          cases h1 : a.hi <;> cases h2 : b.hi <;> simp [h1, h2] at hhi
          next ah bh =>
            split at hhi
            · next hge =>
              subst hhi
              have := hbhi bh h2
              rw [int64_le_iff_toInt] at hge
              omega
            · subst hhi; exact hbhi bh h2
    · simp only [Bool.false_eq_true, ↓reduceIte]
      rcases h with ha | hb
      · exact ha
      · have ⟨hbe', _, _⟩ := (contains_iff b v).mp hb
        simp [hbe] at hbe'
  · simp only [↓reduceIte]
    rcases h with ha | hb
    · have ⟨hae', _, _⟩ := (contains_iff a v).mp ha
      simp [hae] at hae'
    · exact hb

/-! ### 2. Forward arithmetic soundness -/

theorem interval_neg_sound (a : Interval) (x r : Int64)
    (hx : a.contains x = true) (hneg : checkedNeg x = some r) :
    (interval_neg a).contains r = true := by
  have ⟨hae, halo, hahi⟩ := (contains_iff a x).mp hx
  have ⟨x', hxeq, hr⟩ := opt_neg_eq_some hneg
  cases hxeq
  unfold interval_neg
  simp only [hae, Bool.false_eq_true, ↓reduceIte]
  rw [contains_range]
  constructor
  · intro l hl
    have ⟨h, hah, hlv⟩ := opt_neg_eq_some hl
    have := hahi h hah
    omega
  · intro h hh
    have ⟨l, hal, hhv⟩ := opt_neg_eq_some hh
    have := halo l hal
    omega

theorem interval_add_sound (a b : Interval) (x y r : Int64)
    (hx : a.contains x = true) (hy : b.contains y = true) (hadd : checkedAdd x y = some r) :
    (interval_add a b).contains r = true := by
  have ⟨hae, halo, hahi⟩ := (contains_iff a x).mp hx
  have ⟨hbe, hblo, hbhi⟩ := (contains_iff b y).mp hy
  have ⟨x', y', hxeq, hyeq, hr⟩ := opt_add_eq_some hadd
  cases hxeq; cases hyeq
  unfold interval_add
  simp only [hae, hbe, Bool.or_self, Bool.false_eq_true, ↓reduceIte]
  rw [contains_range]
  constructor
  · intro l hl
    have ⟨al, bl, hal, hbl, hlv⟩ := opt_add_eq_some hl
    have := halo al hal
    have := hblo bl hbl
    omega
  · intro h hh
    have ⟨ah, bh, hah, hbh, hhv⟩ := opt_add_eq_some hh
    have := hahi ah hah
    have := hbhi bh hbh
    omega

theorem interval_sub_sound (a b : Interval) (x y r : Int64)
    (hx : a.contains x = true) (hy : b.contains y = true) (hsub : checkedSub x y = some r) :
    (interval_sub a b).contains r = true := by
  have ⟨hae, halo, hahi⟩ := (contains_iff a x).mp hx
  have ⟨hbe, hblo, hbhi⟩ := (contains_iff b y).mp hy
  have ⟨x', y', hxeq, hyeq, hr⟩ := opt_sub_eq_some hsub
  cases hxeq; cases hyeq
  unfold interval_sub
  simp only [hae, hbe, Bool.or_self, Bool.false_eq_true, ↓reduceIte]
  rw [contains_range]
  constructor
  · intro l hl
    have ⟨al, bh, hal, hbh, hlv⟩ := opt_sub_eq_some hl
    have := halo al hal
    have := hbhi bh hbh
    omega
  · intro h hh
    have ⟨ah, bl, hah, hbl, hhv⟩ := opt_sub_eq_some hh
    have := hahi ah hah
    have := hblo bl hbl
    omega

private theorem mul_const_sound (a : Interval) (x k r : Int64)
    (hx : a.contains x = true) (hr : r.toInt = x.toInt * k.toInt) :
    (mul_const a k).contains r = true := by
  have ⟨_, halo, hahi⟩ := (contains_iff a x).mp hx
  unfold mul_const
  by_cases hpos : k > 0
  · simp only [hpos, ↓reduceIte]
    rw [contains_range]
    rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
    constructor
    · intro l hl
      have ⟨al, k', hal, hkeq, hlv⟩ := opt_mul_eq_some hl
      cases hkeq
      have := halo al hal
      have := Int.mul_le_mul_of_nonneg_right this (by omega : 0 ≤ k.toInt)
      omega
    · intro h hh
      have ⟨ah, k', hah, hkeq, hhv⟩ := opt_mul_eq_some hh
      cases hkeq
      have := hahi ah hah
      have := Int.mul_le_mul_of_nonneg_right this (by omega : 0 ≤ k.toInt)
      omega
  · simp only [hpos, ↓reduceIte]
    by_cases hneg : k < 0
    · simp only [hneg, ↓reduceIte]
      rw [contains_range]
      rw [int64_lt_iff_toInt, int64_zero_toInt] at hneg
      constructor
      · intro l hl
        have ⟨ah, k', hah, hkeq, hlv⟩ := opt_mul_eq_some hl
        cases hkeq
        have := hahi ah hah
        have := Int.mul_le_mul_of_nonneg_right this (by omega : 0 ≤ -k.toInt)
        rw [Int.mul_neg, Int.mul_neg] at this
        omega
      · intro h hh
        have ⟨al, k', hal, hkeq, hhv⟩ := opt_mul_eq_some hh
        cases hkeq
        have := halo al hal
        have := Int.mul_le_mul_of_nonneg_right this (by omega : 0 ≤ -k.toInt)
        rw [Int.mul_neg, Int.mul_neg] at this
        omega
    · simp only [hneg, ↓reduceIte]
      rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
      rw [int64_lt_iff_toInt, int64_zero_toInt] at hneg
      have hk0 : k.toInt = 0 := by omega
      rw [contains_point, int64_eq_iff_toInt, int64_zero_toInt]
      rw [hk0, Int.mul_zero] at hr
      exact hr

private theorem mul_rect_bounds {al ah bl bh x y : Int}
    (hx1 : al ≤ x) (hx2 : x ≤ ah) (hy1 : bl ≤ y) (hy2 : y ≤ bh) :
    (al * bl ≤ x * y ∨ al * bh ≤ x * y ∨ ah * bl ≤ x * y ∨ ah * bh ≤ x * y) ∧
    (x * y ≤ al * bl ∨ x * y ≤ al * bh ∨ x * y ≤ ah * bl ∨ x * y ≤ ah * bh) := by
  have step_lo : ∀ a : Int, bl ≤ y → y ≤ bh → (a * bl ≤ a * y ∨ a * bh ≤ a * y) := by
    intro a h1 h2
    by_cases ha : 0 ≤ a
    · exact Or.inl (Int.mul_le_mul_of_nonneg_left h1 ha)
    · have := Int.mul_le_mul_of_nonneg_left h2 (by omega : 0 ≤ -a)
      rw [Int.neg_mul, Int.neg_mul] at this
      exact Or.inr (by omega)
  have step_hi : ∀ a : Int, bl ≤ y → y ≤ bh → (a * y ≤ a * bl ∨ a * y ≤ a * bh) := by
    intro a h1 h2
    by_cases ha : 0 ≤ a
    · exact Or.inr (Int.mul_le_mul_of_nonneg_left h2 ha)
    · have := Int.mul_le_mul_of_nonneg_left h1 (by omega : 0 ≤ -a)
      rw [Int.neg_mul, Int.neg_mul] at this
      exact Or.inl (by omega)
  constructor
  · by_cases hy : 0 ≤ y
    · have hxy : al * y ≤ x * y := Int.mul_le_mul_of_nonneg_right hx1 hy
      rcases step_lo al hy1 hy2 with h | h
      · exact Or.inl (by omega)
      · exact Or.inr (Or.inl (by omega))
    · have hxy : ah * y ≤ x * y := by
        have := Int.mul_le_mul_of_nonneg_right hx2 (by omega : 0 ≤ -y)
        rw [Int.mul_neg, Int.mul_neg] at this
        omega
      rcases step_lo ah hy1 hy2 with h | h
      · exact Or.inr (Or.inr (Or.inl (by omega)))
      · exact Or.inr (Or.inr (Or.inr (by omega)))
  · by_cases hy : 0 ≤ y
    · have hxy : x * y ≤ ah * y := Int.mul_le_mul_of_nonneg_right hx2 hy
      rcases step_hi ah hy1 hy2 with h | h
      · exact Or.inr (Or.inr (Or.inl (by omega)))
      · exact Or.inr (Or.inr (Or.inr (by omega)))
    · have hxy : x * y ≤ al * y := by
        have := Int.mul_le_mul_of_nonneg_right hx1 (by omega : 0 ≤ -y)
        rw [Int.mul_neg, Int.mul_neg] at this
        omega
      rcases step_hi al hy1 hy2 with h | h
      · exact Or.inl (by omega)
      · exact Or.inr (Or.inl (by omega))

private theorem wide_foldl_minmax (p0 p1 p2 p3 : Wide) :
    let lh := [p1, p2, p3].foldl (fun (lo_w, hi_w) p =>
      let lo_w := if p.cmp lo_w == Ordering.Less then p else lo_w
      let hi_w := if p.cmp hi_w == Ordering.Greater then p else hi_w
      (lo_w, hi_w)) (p0, p0)
    (lh.1.val ≤ p0.val ∧ lh.1.val ≤ p1.val ∧ lh.1.val ≤ p2.val ∧ lh.1.val ≤ p3.val) ∧
    (p0.val ≤ lh.2.val ∧ p1.val ≤ lh.2.val ∧ p2.val ≤ lh.2.val ∧ p3.val ≤ lh.2.val) := by
  have hstep : ∀ (lo hi p : Wide),
      let lo' := if (p.cmp lo == Ordering.Less) = true then p else lo
      let hi' := if (p.cmp hi == Ordering.Greater) = true then p else hi
      (lo'.val ≤ lo.val ∧ lo'.val ≤ p.val) ∧
      (hi.val ≤ hi'.val ∧ p.val ≤ hi'.val) := by
    intro lo hi p
    dsimp only
    constructor
    · unfold Wide.cmp
      split
      · simp; omega
      · split <;> simp <;> omega
    · unfold Wide.cmp
      split
      · simp; omega
      · split <;> simp <;> omega
  dsimp only [List.foldl]
  have ⟨⟨h1la, h1lb⟩, ⟨h1ha, h1hb⟩⟩ := hstep p0 p0 p1
  have ⟨⟨h2la, h2lb⟩, ⟨h2ha, h2hb⟩⟩ := hstep
    (if (p1.cmp p0 == Ordering.Less) = true then p1 else p0)
    (if (p1.cmp p0 == Ordering.Greater) = true then p1 else p0) p2
  have ⟨⟨h3la, h3lb⟩, ⟨h3ha, h3hb⟩⟩ := hstep
    (if (p2.cmp (if (p1.cmp p0 == Ordering.Less) = true then p1 else p0) == Ordering.Less) = true then p2
     else if (p1.cmp p0 == Ordering.Less) = true then p1 else p0)
    (if (p2.cmp (if (p1.cmp p0 == Ordering.Greater) = true then p1 else p0) == Ordering.Greater) = true then p2
     else if (p1.cmp p0 == Ordering.Greater) = true then p1 else p0) p3
  omega

private theorem mul_bounded_sound (al ah bl bh x y r : Int64)
    (hx1 : al.toInt ≤ x.toInt) (hx2 : x.toInt ≤ ah.toInt)
    (hy1 : bl.toInt ≤ y.toInt) (hy2 : y.toInt ≤ bh.toInt)
    (hr : r.toInt = x.toInt * y.toInt) :
    (mul_bounded al ah bl bh).contains r = true := by
  unfold mul_bounded
  simp only [foldLoop]
  cases h0 : Wide.mul (Wide.of al) (Wide.of bl) with
  | none => exact contains_any r
  | some p0 =>
    simp only [List.nil_append]
    cases h1 : Wide.mul (Wide.of al) (Wide.of bh) with
    | none => exact contains_any r
    | some p1 =>
      simp only [List.cons_append, List.nil_append]
      cases h2 : Wide.mul (Wide.of ah) (Wide.of bl) with
      | none => exact contains_any r
      | some p2 =>
        simp only [List.cons_append, List.nil_append]
        cases h3 : Wide.mul (Wide.of ah) (Wide.of bh) with
        | none => exact contains_any r
        | some p3 =>
          simp only [listGetU64, listDropU64]
          change (Interval.range
            (([p1, p2, p3].foldl (fun (lo_w, hi_w) p =>
              let lo_w := if p.cmp lo_w == Ordering.Less then p else lo_w
              let hi_w := if p.cmp hi_w == Ordering.Greater then p else hi_w
              (lo_w, hi_w)) (p0, p0)).1.narrow)
            (([p1, p2, p3].foldl (fun (lo_w, hi_w) p =>
              let lo_w := if p.cmp lo_w == Ordering.Less then p else lo_w
              let hi_w := if p.cmp hi_w == Ordering.Greater then p else hi_w
              (lo_w, hi_w)) (p0, p0)).2.narrow)).contains r = true
          rw [contains_range]
          have hp0 : p0.val = al.toInt * bl.toInt := wide_ofInt_eq_some h0
          have hp1 : p1.val = al.toInt * bh.toInt := wide_ofInt_eq_some h1
          have hp2 : p2.val = ah.toInt * bl.toInt := wide_ofInt_eq_some h2
          have hp3 : p3.val = ah.toInt * bh.toInt := wide_ofInt_eq_some h3
          have ⟨hlo_b, hhi_b⟩ := mul_rect_bounds hx1 hx2 hy1 hy2
          have ⟨hmin, hmax⟩ := wide_foldl_minmax p0 p1 p2 p3
          constructor
          · intro l hl
            have hlv := wide_narrow_eq_some hl
            rcases hlo_b with h | h | h | h <;> omega
          · intro h hh
            have hhv := wide_narrow_eq_some hh
            rcases hhi_b with h | h | h | h <;> omega

theorem interval_mul_sound (a b : Interval) (x y r : Int64)
    (hx : a.contains x = true) (hy : b.contains y = true) (hmul : checkedMul x y = some r) :
    (interval_mul a b).contains r = true := by
  have ⟨hae, halo, hahi⟩ := (contains_iff a x).mp hx
  have ⟨hbe, hblo, hbhi⟩ := (contains_iff b y).mp hy
  have ⟨x', y', hxeq, hyeq, hr⟩ := opt_mul_eq_some hmul
  cases hxeq; cases hyeq
  unfold interval_mul
  simp only [hae, hbe, Bool.or_self, Bool.false_eq_true, ↓reduceIte]
  by_cases hz : ((a.lo == some 0 && a.hi == some 0) || (b.lo == some 0 && b.hi == some 0)) = true
  · simp only [hz, ↓reduceIte]
    rw [contains_point, int64_eq_iff_toInt, int64_zero_toInt]
    simp only [Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at hz
    rcases hz with ⟨hal, hah⟩ | ⟨hbl, hbh⟩
    · have := halo 0 hal
      have := hahi 0 hah
      have hx0 : x.toInt = 0 := by rw [int64_zero_toInt] at *; omega
      rw [hx0, Int.zero_mul] at hr
      exact hr
    · have := hblo 0 hbl
      have := hbhi 0 hbh
      have hy0 : y.toInt = 0 := by rw [int64_zero_toInt] at *; omega
      rw [hy0, Int.mul_zero] at hr
      exact hr
  · simp only [hz, Bool.false_eq_true, ↓reduceIte]
    have hmul_b_eq : ∀ k, b.lo = some k → b.hi = some k → (mul_const a k).contains r = true := by
      intro k hbl hbh
      have hyk : y = k := Int64.toInt_inj.mp (by have := hblo k hbl; have := hbhi k hbh; omega)
      subst hyk
      exact mul_const_sound a x y r hx hr
    have hmul_a_eq : ∀ k, a.lo = some k → a.hi = some k → (mul_const b k).contains r = true := by
      intro k hal hah
      have hxk : x = k := Int64.toInt_inj.mp (by have := halo k hal; have := hahi k hah; omega)
      subst hxk
      exact mul_const_sound b y x r hy (by rw [hr, Int.mul_comm])
    cases hal : a.lo <;> cases hah : a.hi <;> cases hbl : b.lo <;> cases hbh : b.hi <;> dsimp only
    all_goals first
      | exact mul_bounded_sound _ _ _ _ x y r (halo _ hal) (hahi _ hah) (hblo _ hbl) (hbhi _ hbh) hr
      | exact contains_any r
      | (simp only [beq_iff_eq, reduceCtorEq, ↓reduceIte];
         repeat split) <;> first
          | exact contains_any r
          | (rename_i h; exact hmul_b_eq _ hbl (by simpa [hbh] using h))
          | (rename_i h; exact hmul_a_eq _ hal (by simpa [hah] using h))

private theorem tdiv_rect_bounds_pos {al ah bl bh x y : Int}
    (hx1 : al ≤ x) (hx2 : x ≤ ah) (hbl : 0 < bl) (hy1 : bl ≤ y) (hy2 : y ≤ bh) :
    (al.tdiv bl ≤ x.tdiv y ∨ al.tdiv bh ≤ x.tdiv y ∨ ah.tdiv bl ≤ x.tdiv y ∨ ah.tdiv bh ≤ x.tdiv y) ∧
    (x.tdiv y ≤ al.tdiv bl ∨ x.tdiv y ≤ al.tdiv bh ∨ x.tdiv y ≤ ah.tdiv bl ∨ x.tdiv y ≤ ah.tdiv bh) := by
  have hy : 0 < y := by omega
  have h1 : al.tdiv y ≤ x.tdiv y := tdiv_mono_left_of_pos hx1 hy
  have h2 : x.tdiv y ≤ ah.tdiv y := tdiv_mono_left_of_pos hx2 hy
  constructor
  · by_cases hal : 0 ≤ al
    · have := tdiv_anti_right_of_nonneg hal hy hy2
      exact Or.inr (Or.inl (by omega))
    · have := tdiv_mono_right_of_nonpos (a := al) (by omega) hbl hy1
      exact Or.inl (by omega)
  · by_cases hah : 0 ≤ ah
    · have := tdiv_anti_right_of_nonneg hah hbl hy1
      exact Or.inr (Or.inr (Or.inl (by omega)))
    · have := tdiv_mono_right_of_nonpos (a := ah) (by omega) hy hy2
      exact Or.inr (Or.inr (Or.inr (by omega)))

private theorem tdiv_rect_bounds_neg {al ah bl bh x y : Int}
    (hx1 : al ≤ x) (hx2 : x ≤ ah) (hbh : bh < 0) (hy1 : bl ≤ y) (hy2 : y ≤ bh) :
    (al.tdiv bl ≤ x.tdiv y ∨ al.tdiv bh ≤ x.tdiv y ∨ ah.tdiv bl ≤ x.tdiv y ∨ ah.tdiv bh ≤ x.tdiv y) ∧
    (x.tdiv y ≤ al.tdiv bl ∨ x.tdiv y ≤ al.tdiv bh ∨ x.tdiv y ≤ ah.tdiv bl ∨ x.tdiv y ≤ ah.tdiv bh) := by
  have ⟨hlo, hhi⟩ := tdiv_rect_bounds_pos (al := al) (ah := ah) (bl := -bh) (bh := -bl) (x := x) (y := -y)
    hx1 hx2 (by omega) (by omega) (by omega)
  rw [Int.tdiv_neg, Int.tdiv_neg, Int.tdiv_neg, Int.tdiv_neg, Int.tdiv_neg] at hlo hhi
  constructor
  · rcases hhi with h | h | h | h
    · exact Or.inr (Or.inl (by omega))
    · exact Or.inl (by omega)
    · exact Or.inr (Or.inr (Or.inr (by omega)))
    · exact Or.inr (Or.inr (Or.inl (by omega)))
  · rcases hlo with h | h | h | h
    · exact Or.inr (Or.inl (by omega))
    · exact Or.inl (by omega)
    · exact Or.inr (Or.inr (Or.inr (by omega)))
    · exact Or.inr (Or.inr (Or.inl (by omega)))

private theorem div_bounded_foldl_eq (al ah bl bh : Int64)
    (step : Int64 → (Bool × Option Int64 × Option Int64) → Int64 → (Bool × Option Int64 × Option Int64))
    (hstep : ∀ x s y, step x s y =
      match opt_div_trunc x y with
      | some q =>
        (s.1,
         some (match s.2.1 with | some cur => if cur ≤ q then cur else q | none => q),
         some (match s.2.2 with | some cur => if cur ≥ q then cur else q | none => q))
      | none => (false, s.2.1, s.2.2)) :
    let res := ([al, ah]).foldl (fun x x_1 =>
      ((([bl, bh]).foldl (step x_1) (x.1, x.2.1, x.2.2)).1,
       (([bl, bh]).foldl (step x_1) (x.1, x.2.1, x.2.2)).2.1,
       (([bl, bh]).foldl (step x_1) (x.1, x.2.1, x.2.2)).2.2)) (true, none, none)
    res.1 = false ∨
    (∃ q0 q1 q2 q3 lo hi,
      opt_div_trunc al bl = some q0 ∧
      opt_div_trunc al bh = some q1 ∧
      opt_div_trunc ah bl = some q2 ∧
      opt_div_trunc ah bh = some q3 ∧
      res = (true, some lo, some hi) ∧
      (lo.toInt ≤ q0.toInt ∧ lo.toInt ≤ q1.toInt ∧ lo.toInt ≤ q2.toInt ∧ lo.toInt ≤ q3.toInt) ∧
      (q0.toInt ≤ hi.toInt ∧ q1.toInt ≤ hi.toInt ∧ q2.toInt ≤ hi.toInt ∧ q3.toInt ≤ hi.toInt)) := by
  have hfalse : ∀ (x y : Int64) (s : Bool × Option Int64 × Option Int64),
      s.1 = false → (step x s y).1 = false := by
    intro x y s hs
    rw [hstep]
    cases opt_div_trunc x y <;> simp [hs]
  have hmin : ∀ (a b : Int64),
      (if a ≤ b then a else b).toInt ≤ a.toInt ∧ (if a ≤ b then a else b).toInt ≤ b.toInt := by
    intro a b
    by_cases h : a ≤ b <;> simp only [h, ↓reduceIte] <;> rw [int64_le_iff_toInt] at h <;> omega
  have hmax : ∀ (a b : Int64),
      a.toInt ≤ (if a ≥ b then a else b).toInt ∧ b.toInt ≤ (if a ≥ b then a else b).toInt := by
    intro a b
    by_cases h : a ≥ b <;> simp only [h, ↓reduceIte] <;> rw [int64_ge_iff_toInt] at h <;> omega
  dsimp only [List.foldl]
  cases hq0 : opt_div_trunc al bl with
  | none =>
    left
    have h0 : (step al (true, none, none) bl).1 = false := by rw [hstep, hq0]
    exact hfalse ah bh _ (hfalse ah bl _ (hfalse al bh _ h0))
  | some q0 =>
    have hs0 : step al (true, none, none) bl = (true, some q0, some q0) := by
      rw [hstep, hq0]
    rw [hs0]
    cases hq1 : opt_div_trunc al bh with
    | none =>
      left
      have h1 : (step al (true, some q0, some q0) bh).1 = false := by rw [hstep, hq1]
      exact hfalse ah bh _ (hfalse ah bl _ h1)
    | some q1 =>
      have hs1 : step al (true, some q0, some q0) bh =
          (true, some (if q0 ≤ q1 then q0 else q1), some (if q0 ≥ q1 then q0 else q1)) := by
        rw [hstep, hq1]
      rw [hs1]
      cases hq2 : opt_div_trunc ah bl with
      | none =>
        left
        have h2 : (step ah (true, some (if q0 ≤ q1 then q0 else q1), some (if q0 ≥ q1 then q0 else q1)) bl).1 = false := by
          rw [hstep, hq2]
        exact hfalse ah bh _ h2
      | some q2 =>
        have hs2 : step ah (true, some (if q0 ≤ q1 then q0 else q1), some (if q0 ≥ q1 then q0 else q1)) bl =
            (true,
             some (if (if q0 ≤ q1 then q0 else q1) ≤ q2 then (if q0 ≤ q1 then q0 else q1) else q2),
             some (if (if q0 ≥ q1 then q0 else q1) ≥ q2 then (if q0 ≥ q1 then q0 else q1) else q2)) := by
          rw [hstep, hq2]
        rw [hs2]
        cases hq3 : opt_div_trunc ah bh with
        | none =>
          left
          rw [hstep, hq3]
        | some q3 =>
          have hs3 : step ah
              (true,
               some (if (if q0 ≤ q1 then q0 else q1) ≤ q2 then (if q0 ≤ q1 then q0 else q1) else q2),
               some (if (if q0 ≥ q1 then q0 else q1) ≥ q2 then (if q0 ≥ q1 then q0 else q1) else q2)) bh =
              (true,
               some (if (if (if q0 ≤ q1 then q0 else q1) ≤ q2 then (if q0 ≤ q1 then q0 else q1) else q2) ≤ q3
                     then (if (if q0 ≤ q1 then q0 else q1) ≤ q2 then (if q0 ≤ q1 then q0 else q1) else q2) else q3),
               some (if (if (if q0 ≥ q1 then q0 else q1) ≥ q2 then (if q0 ≥ q1 then q0 else q1) else q2) ≥ q3
                     then (if (if q0 ≥ q1 then q0 else q1) ≥ q2 then (if q0 ≥ q1 then q0 else q1) else q2) else q3)) := by
            rw [hstep, hq3]
          rw [hs3]
          right
          refine ⟨q0, q1, q2, q3, _, _, rfl, rfl, rfl, rfl, rfl, ?_, ?_⟩
          · have ⟨h1a, h1b⟩ := hmin q0 q1
            have ⟨h2a, h2b⟩ := hmin (if q0 ≤ q1 then q0 else q1) q2
            have ⟨h3a, h3b⟩ := hmin (if (if q0 ≤ q1 then q0 else q1) ≤ q2 then (if q0 ≤ q1 then q0 else q1) else q2) q3
            omega
          · have ⟨h1a, h1b⟩ := hmax q0 q1
            have ⟨h2a, h2b⟩ := hmax (if q0 ≥ q1 then q0 else q1) q2
            have ⟨h3a, h3b⟩ := hmax (if (if q0 ≥ q1 then q0 else q1) ≥ q2 then (if q0 ≥ q1 then q0 else q1) else q2) q3
            omega

private theorem div_bounded_foldl_contains (al ah bl bh r : Int64)
    (step : Int64 → (Bool × Option Int64 × Option Int64) → Int64 → (Bool × Option Int64 × Option Int64))
    (hstep : ∀ x s y, step x s y =
      match opt_div_trunc x y with
      | some q =>
        (s.1,
         some (match s.2.1 with | some cur => if cur ≤ q then cur else q | none => q),
         some (match s.2.2 with | some cur => if cur ≥ q then cur else q | none => q))
      | none => (false, s.2.1, s.2.2))
    (hcont : ∀ q0 q1 q2 q3 lo hi,
      opt_div_trunc al bl = some q0 →
      opt_div_trunc al bh = some q1 →
      opt_div_trunc ah bl = some q2 →
      opt_div_trunc ah bh = some q3 →
      (lo.toInt ≤ q0.toInt ∧ lo.toInt ≤ q1.toInt ∧ lo.toInt ≤ q2.toInt ∧ lo.toInt ≤ q3.toInt) →
      (q0.toInt ≤ hi.toInt ∧ q1.toInt ≤ hi.toInt ∧ q2.toInt ≤ hi.toInt ∧ q3.toInt ≤ hi.toInt) →
      (Interval.range (some lo) (some hi)).contains r = true) :
    let res := ([al, ah]).foldl (fun x x_1 =>
      ((([bl, bh]).foldl (step x_1) (x.1, x.2.1, x.2.2)).1,
       (([bl, bh]).foldl (step x_1) (x.1, x.2.1, x.2.2)).2.1,
       (([bl, bh]).foldl (step x_1) (x.1, x.2.1, x.2.2)).2.2)) (true, none, none)
    (if res.1 = true then Interval.range res.2.1 res.2.2 else Interval.any).contains r = true := by
  dsimp only
  rcases div_bounded_foldl_eq al ah bl bh step hstep with
    hfalse | ⟨q0, q1, q2, q3, lo, hi, hq0, hq1, hq2, hq3, hres, hmin, hmax⟩
  · simp only [hfalse, Bool.false_eq_true, ↓reduceIte]
    exact contains_any r
  · rw [hres]
    simp only [↓reduceIte]
    exact hcont q0 q1 q2 q3 lo hi hq0 hq1 hq2 hq3 hmin hmax

private theorem interval_div_const_sound (a : Interval) (x k r : Int64)
    (hx : a.contains x = true) (hk0 : k.toInt ≠ 0) (hr : r.toInt = x.toInt.tdiv k.toInt) :
    (if k > 0 then
       let lo := match a.lo with | some x => opt_div_trunc x k | none => none
       let hi := match a.hi with | some x => opt_div_trunc x k | none => none
       Interval.range lo hi
     else
       let lo := match a.hi with | some x => opt_div_trunc x k | none => none
       let hi := match a.lo with | some x => opt_div_trunc x k | none => none
       Interval.range lo hi).contains r = true := by
  have ⟨_, halo, hahi⟩ := (contains_iff a x).mp hx
  by_cases hpos : k > 0
  · simp only [hpos, ↓reduceIte]
    rw [contains_range]
    rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
    constructor
    · intro l hl
      cases hal : a.lo with
      | none => simp [hal] at hl
      | some al =>
        simp [hal] at hl
        have ⟨_, hlv⟩ := opt_div_trunc_eq_some hl
        have := tdiv_mono_left_of_pos (halo al hal) hpos
        omega
    · intro h hh
      cases hah : a.hi with
      | none => simp [hah] at hh
      | some ah =>
        simp [hah] at hh
        have ⟨_, hhv⟩ := opt_div_trunc_eq_some hh
        have := tdiv_mono_left_of_pos (hahi ah hah) hpos
        omega
  · simp only [hpos, ↓reduceIte]
    rw [contains_range]
    rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
    have hkneg : 0 < -k.toInt := by omega
    constructor
    · intro l hl
      cases hah : a.hi with
      | none => simp [hah] at hl
      | some ah =>
        simp [hah] at hl
        have ⟨_, hlv⟩ := opt_div_trunc_eq_some hl
        have hm := tdiv_mono_left_of_pos (hahi ah hah) hkneg
        have h1 : x.toInt.tdiv (-k.toInt) = -(x.toInt.tdiv k.toInt) := Int.tdiv_neg x.toInt k.toInt
        have h2 : ah.toInt.tdiv (-k.toInt) = -(ah.toInt.tdiv k.toInt) := Int.tdiv_neg ah.toInt k.toInt
        omega
    · intro h hh
      cases hal : a.lo with
      | none => simp [hal] at hh
      | some al =>
        simp [hal] at hh
        have ⟨_, hhv⟩ := opt_div_trunc_eq_some hh
        have hm := tdiv_mono_left_of_pos (halo al hal) hkneg
        have h1 : al.toInt.tdiv (-k.toInt) = -(al.toInt.tdiv k.toInt) := Int.tdiv_neg al.toInt k.toInt
        have h2 : x.toInt.tdiv (-k.toInt) = -(x.toInt.tdiv k.toInt) := Int.tdiv_neg x.toInt k.toInt
        omega

theorem interval_div_sound (a b : Interval) (x y r : Int64)
    (hx : a.contains x = true) (hy : b.contains y = true) (hdiv : checkedDiv x y = some r) :
    (interval_div a b).contains r = true := by
  have ⟨hae, halo, hahi⟩ := (contains_iff a x).mp hx
  have ⟨hbe, hblo, hbhi⟩ := (contains_iff b y).mp hy
  have ⟨hy0, hr⟩ := opt_div_trunc_eq_some hdiv
  unfold interval_div
  simp only [hae, hbe, Bool.or_self, Bool.false_eq_true, ↓reduceIte]
  cases hb0 : b.contains 0
  · simp only [Bool.false_eq_true, ↓reduceIte]
    have hdiv_b_point : ∀ k k', b.lo = some k → b.hi = some k' →
        (if k' == k then
           if k > 0 then
             let lo := match a.lo with | some x => opt_div_trunc x k | none => none
             let hi := match a.hi with | some x => opt_div_trunc x k | none => none
             Interval.range lo hi
           else
             let lo := match a.hi with | some x => opt_div_trunc x k | none => none
             let hi := match a.lo with | some x => opt_div_trunc x k | none => none
             Interval.range lo hi
         else Interval.any).contains r = true := by
      intro k k' hbl hbh
      by_cases hkk : (k' == k) = true
      · simp only [hkk, ↓reduceIte]
        have hEq : k = k' := (beq_iff_eq.mp hkk).symm
        subst hEq
        have hyk : y = k := Int64.toInt_inj.mp (by have := hblo k hbl; have := hbhi k hbh; omega)
        subst hyk
        exact interval_div_const_sound a x y r hx hy0 hr
      · simp only [hkk, Bool.false_eq_true, ↓reduceIte]
        exact contains_any r
    cases hal : a.lo with
    | none =>
      cases hbl : b.lo with
      | none => exact contains_any r
      | some bl =>
        cases hbh : b.hi with
        | none => exact contains_any r
        | some bh =>
          cases hah : a.hi <;> simpa [hal, hah] using hdiv_b_point bl bh hbl hbh
    | some al =>
      cases hah : a.hi with
      | none =>
        cases hbl : b.lo with
        | none => exact contains_any r
        | some bl =>
          cases hbh : b.hi with
          | none => exact contains_any r
          | some bh => simpa [hal, hah] using hdiv_b_point bl bh hbl hbh
      | some ah =>
        cases hbl : b.lo with
        | none => exact contains_any r
        | some bl =>
          cases hbh : b.hi with
          | none => exact contains_any r
          | some bh =>
            dsimp only
            apply div_bounded_foldl_contains al ah bl bh r
            · intro x s y
              cases opt_div_trunc x y <;> cases s.2.1 <;> cases s.2.2 <;> rfl
            · intro q0 q1 q2 q3 lo hi hq0 hq1 hq2 hq3 hmin hmax
              rw [contains_range]
              have ⟨_, hq0v⟩ := opt_div_trunc_eq_some hq0
              have ⟨_, hq1v⟩ := opt_div_trunc_eq_some hq1
              have ⟨_, hq2v⟩ := opt_div_trunc_eq_some hq2
              have ⟨_, hq3v⟩ := opt_div_trunc_eq_some hq3
              have hsign : 0 < bl.toInt ∨ bh.toInt < 0 := by
                by_cases hblp : 0 < bl.toInt
                · exact Or.inl hblp
                · by_cases hbhneg : bh.toInt < 0
                  · exact Or.inr hbhneg
                  · exfalso
                    have hbt : b.contains 0 = true := by
                      rw [contains_iff]
                      refine ⟨hbe, ?_, ?_⟩
                      · intro l hl; rw [hbl] at hl; cases hl; rw [int64_zero_toInt]; omega
                      · intro h hh; rw [hbh] at hh; cases hh; rw [int64_zero_toInt]; omega
                    rw [hb0] at hbt
                    exact Bool.false_ne_true hbt
              have ⟨hlo_b, hhi_b⟩ :
                  (al.toInt.tdiv bl.toInt ≤ x.toInt.tdiv y.toInt ∨
                   al.toInt.tdiv bh.toInt ≤ x.toInt.tdiv y.toInt ∨
                   ah.toInt.tdiv bl.toInt ≤ x.toInt.tdiv y.toInt ∨
                   ah.toInt.tdiv bh.toInt ≤ x.toInt.tdiv y.toInt) ∧
                  (x.toInt.tdiv y.toInt ≤ al.toInt.tdiv bl.toInt ∨
                   x.toInt.tdiv y.toInt ≤ al.toInt.tdiv bh.toInt ∨
                   x.toInt.tdiv y.toInt ≤ ah.toInt.tdiv bl.toInt ∨
                   x.toInt.tdiv y.toInt ≤ ah.toInt.tdiv bh.toInt) := by
                rcases hsign with hpos | hneg
                · exact tdiv_rect_bounds_pos (halo al hal) (hahi ah hah) hpos (hblo bl hbl) (hbhi bh hbh)
                · exact tdiv_rect_bounds_neg (halo al hal) (hahi ah hah) hneg (hblo bl hbl) (hbhi bh hbh)
              constructor
              · intro l hl; cases hl
                rcases hlo_b with h | h | h | h <;> omega
              · intro h hh; cases hh
                rcases hhi_b with h | h | h | h <;> omega
  · simp only [↓reduceIte]
    exact contains_any r

/-! ### 3. Backward propagation soundness -/

/-- General mathematical-integer soundness lemma for `mul_inv_pos`.
    Working with mathematical `y' r' : Int` lets this single lemma cover both
    the positive `other` branch and the negated negative `other` branch, even
    when `y = Int64.minValue` or `r = Int64.minValue`. -/
private theorem mul_inv_pos_sound_int (target : Interval) (ol : Int64) (oh : Option Int64)
    (x : Int64) (y' r' : Int)
    (hol : 0 < ol.toInt)
    (hy_lo : ol.toInt ≤ y')
    (hy_hi : ∀ h, oh = some h → y' ≤ h.toInt)
    (hr : r' = x.toInt * y')
    (ht_lo : ∀ tl, target.lo = some tl → tl.toInt ≤ r')
    (ht_hi : ∀ th, target.hi = some th → r' ≤ th.toInt) :
    (mul_inv_pos target ol oh).contains x = true := by
  unfold mul_inv_pos
  rw [contains_range]
  have hy_pos : 0 < y' := by omega
  constructor
  · intro l hl
    cases htl : target.lo with
    | none => simp [htl] at hl
    | some tl =>
      simp only [htl] at hl
      have htlr : tl.toInt ≤ x.toInt * y' := by rw [← hr]; exact ht_lo tl htl
      by_cases hpos : tl > 0
      · simp only [hpos, ↓reduceIte] at hl
        rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
        have hx_pos : 0 < x.toInt := by
          by_cases hxp : 0 < x.toInt
          · exact hxp
          · have : x.toInt * y' ≤ 0 := by
              have := Int.mul_le_mul_of_nonneg_right (by omega : x.toInt ≤ 0) (by omega : 0 ≤ y')
              simp at this; exact this
            omega
        cases hoh : oh with
        | none =>
          simp [hoh] at hl
          subst hl
          rw [int64_one_toInt]
          omega
        | some h =>
          simp [hoh] at hl
          have hh_ge : y' ≤ h.toInt := hy_hi h hoh
          have hh_pos : 0 < h.toInt := by omega
          have ⟨hcl, _⟩ := opt_div_ceil_bounds_of_pos hh_pos hl
          have hmul : x.toInt * y' ≤ x.toInt * h.toInt :=
            Int.mul_le_mul_of_nonneg_left hh_ge (by omega)
          have hlt : (l.toInt - 1) * h.toInt < x.toInt * h.toInt := by omega
          have := lt_of_mul_lt_mul_right' hlt hh_pos
          omega
      · simp only [hpos, ↓reduceIte] at hl
        rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
        have ⟨hcl, _⟩ := opt_div_ceil_bounds_of_pos hol hl
        by_cases hxnn : 0 ≤ x.toInt
        · have hlt : (l.toInt - 1) * ol.toInt < 0 * ol.toInt := by simp; omega
          have := lt_of_mul_lt_mul_right' hlt hol
          omega
        · have hmul : x.toInt * y' ≤ x.toInt * ol.toInt := by
            have := Int.mul_le_mul_of_nonneg_left hy_lo (by omega : 0 ≤ -x.toInt)
            rw [Int.neg_mul, Int.neg_mul] at this
            omega
          have hlt : (l.toInt - 1) * ol.toInt < x.toInt * ol.toInt := by omega
          have := lt_of_mul_lt_mul_right' hlt hol
          omega
  · intro hi hhi
    cases hth : target.hi with
    | none => simp [hth] at hhi
    | some th =>
      simp only [hth] at hhi
      have hthr : x.toInt * y' ≤ th.toInt := by rw [← hr]; exact ht_hi th hth
      by_cases hneg : th < 0
      · simp only [hneg, ↓reduceIte] at hhi
        rw [int64_lt_iff_toInt, int64_zero_toInt] at hneg
        have hx_neg : x.toInt < 0 := by
          by_cases hxn : x.toInt < 0
          · exact hxn
          · have : 0 ≤ x.toInt * y' := by
              have := Int.mul_le_mul_of_nonneg_right (by omega : 0 ≤ x.toInt) (by omega : 0 ≤ y')
              simp at this; exact this
            omega
        cases hoh : oh with
        | none =>
          simp [hoh] at hhi
          subst hhi
          rw [int64_neg_one_toInt]
          omega
        | some h =>
          simp [hoh] at hhi
          have hh_ge : y' ≤ h.toInt := hy_hi h hoh
          have hh_pos : 0 < h.toInt := by omega
          have ⟨_, hfu⟩ := opt_div_floor_bounds_of_pos hh_pos hhi
          have hmul : x.toInt * h.toInt ≤ x.toInt * y' := by
            have := Int.mul_le_mul_of_nonneg_left hh_ge (by omega : 0 ≤ -x.toInt)
            rw [Int.neg_mul, Int.neg_mul] at this
            omega
          have hlt : x.toInt * h.toInt < (hi.toInt + 1) * h.toInt := by omega
          have := lt_of_mul_lt_mul_right' hlt hh_pos
          omega
      · simp only [hneg, ↓reduceIte] at hhi
        rw [int64_lt_iff_toInt, int64_zero_toInt] at hneg
        have ⟨_, hfu⟩ := opt_div_floor_bounds_of_pos hol hhi
        by_cases hxnp : x.toInt ≤ 0
        · have hlt : 0 * ol.toInt < (hi.toInt + 1) * ol.toInt := by simp; omega
          have := lt_of_mul_lt_mul_right' hlt hol
          omega
        · have hmul : x.toInt * ol.toInt ≤ x.toInt * y' :=
            Int.mul_le_mul_of_nonneg_left hy_lo (by omega)
          have hlt : x.toInt * ol.toInt < (hi.toInt + 1) * ol.toInt := by omega
          have := lt_of_mul_lt_mul_right' hlt hol
          omega

private theorem interval_neg_bounds_int {a : Interval} {v : Int64} (hv : a.contains v = true) :
    (∀ l, (interval_neg a).lo = some l → l.toInt ≤ -v.toInt) ∧
    (∀ h, (interval_neg a).hi = some h → -v.toInt ≤ h.toInt) := by
  have ⟨hae, halo, hahi⟩ := (contains_iff a v).mp hv
  unfold interval_neg
  simp only [hae, Bool.false_eq_true, ↓reduceIte]
  unfold Interval.range
  cases h1 : opt_neg a.hi with
  | none =>
    cases h2 : opt_neg a.lo with
    | none => simp
    | some nl =>
      have ⟨al, hal, hnlv⟩ := opt_neg_eq_some h2
      have := halo al hal
      constructor
      · intro l hl; simp at hl
      · intro h hh; simp at hh; subst hh; omega
  | some nh =>
    have ⟨ah, hah, hnhv⟩ := opt_neg_eq_some h1
    have hvah := hahi ah hah
    cases h2 : opt_neg a.lo with
    | none =>
      constructor
      · intro l hl; simp at hl; subst hl; omega
      · intro h hh; simp at hh
    | some nl =>
      have ⟨al, hal, hnlv⟩ := opt_neg_eq_some h2
      have halx := halo al hal
      have hnotgt : ¬(nh > nl) := by
        rw [int64_gt_iff_toInt]
        omega
      simp only [hnotgt, ↓reduceIte]
      constructor
      · intro l hl; simp at hl; subst hl; omega
      · intro h hh; simp at hh; subst hh; omega

private theorem interval_mul_inv_neg_branch (target other : Interval) (x y r nl : Int64)
    (hy : other.contains y = true) (ht : target.contains r = true)
    (hr : r.toInt = x.toInt * y.toInt)
    (hnl : (interval_neg other).lo = some nl) (hpos : nl > 0) :
    (mul_inv_pos (interval_neg target) nl (interval_neg other).hi).contains x = true := by
  have ⟨hno_lo, hno_hi⟩ := interval_neg_bounds_int hy
  have ⟨hnt_lo, hnt_hi⟩ := interval_neg_bounds_int ht
  rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
  exact mul_inv_pos_sound_int (interval_neg target) nl (interval_neg other).hi
    x (-y.toInt) (-r.toInt)
    hpos (hno_lo nl hnl) hno_hi
    (by rw [hr, Int.mul_neg])
    hnt_lo hnt_hi

theorem interval_mul_inv_sound (target other : Interval) (x y r : Int64)
    (_hwf : wfInterval other) (hy : other.contains y = true)
    (hmul : checkedMul x y = some r) (ht : target.contains r = true) :
    (interval_mul_inv target other).contains x = true := by
  have ⟨hte, htlo, hthi⟩ := (contains_iff target r).mp ht
  have ⟨hoe, holo, hohi⟩ := (contains_iff other y).mp hy
  have ⟨x', y', hxeq, hyeq, hr⟩ := opt_mul_eq_some hmul
  cases hxeq; cases hyeq
  have htail :
      (if other.contains 0 = true then Interval.any
       else
         match other.lo with
         | some ol =>
           if ol > 0 then mul_inv_pos target ol other.hi
           else
             match other.hi with
             | some oh =>
               if oh < 0 then
                 let neg_other := interval_neg other
                 match neg_other.lo with
                 | some nl =>
                   if nl > 0 then mul_inv_pos (interval_neg target) nl neg_other.hi else Interval.any
                 | _ => Interval.any
               else Interval.any
             | _ => Interval.any
         | _ =>
           match other.hi with
           | some oh =>
             if oh < 0 then
               let neg_other := interval_neg other
               match neg_other.lo with
               | some nl =>
                 if nl > 0 then mul_inv_pos (interval_neg target) nl neg_other.hi else Interval.any
               | _ => Interval.any
             else Interval.any
           | _ => Interval.any).contains x = true := by
    by_cases h0 : other.contains 0 = true
    · simp only [h0, ↓reduceIte]
      exact contains_any x
    · simp only [h0, Bool.false_eq_true, ↓reduceIte]
      cases hol : other.lo with
      | some ol =>
        by_cases hpos : ol > 0
        · simp only [hpos, ↓reduceIte]
          rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
          exact mul_inv_pos_sound_int target ol other.hi x y.toInt r.toInt
            hpos (holo ol hol) hohi hr htlo hthi
        · simp only [hpos, ↓reduceIte]
          cases hoh : other.hi with
          | none => exact contains_any x
          | some oh =>
            by_cases hneg : oh < 0
            · simp only [hneg, ↓reduceIte]
              cases hnl : (interval_neg other).lo with
              | none => exact contains_any x
              | some nl =>
                by_cases hnpos : nl > 0
                · simp only [hnpos, ↓reduceIte]
                  exact interval_mul_inv_neg_branch target other x y r nl hy ht hr hnl hnpos
                · simp only [hnpos, ↓reduceIte]
                  exact contains_any x
            · simp only [hneg, ↓reduceIte]
              exact contains_any x
      | none =>
        cases hoh : other.hi with
        | none => exact contains_any x
        | some oh =>
          by_cases hneg : oh < 0
          · simp only [hneg, ↓reduceIte]
            cases hnl : (interval_neg other).lo with
            | none => exact contains_any x
            | some nl =>
              by_cases hnpos : nl > 0
              · simp only [hnpos, ↓reduceIte]
                exact interval_mul_inv_neg_branch target other x y r nl hy ht hr hnl hnpos
              · simp only [hnpos, ↓reduceIte]
                exact contains_any x
          · simp only [hneg, ↓reduceIte]
            exact contains_any x
  unfold interval_mul_inv
  simp only [hte, hoe, Bool.or_self, Bool.false_eq_true, ↓reduceIte]
  by_cases hz1 : (other.lo == some 0) = true
  · simp only [hz1, ↓reduceIte]
    by_cases hz2 : (other.hi == some 0) = true
    · simp only [hz2, ↓reduceIte]
      have hlo0 : other.lo = some 0 := beq_iff_eq.mp hz1
      have hhi0 : other.hi = some 0 := beq_iff_eq.mp hz2
      have hy0 : y = 0 := Int64.toInt_inj.mp (by
        have := holo 0 hlo0
        have := hohi 0 hhi0
        omega)
      subst hy0
      have hr0 : r = 0 := Int64.toInt_inj.mp (by
        rw [hr, int64_zero_toInt, Int.mul_zero])
      subst hr0
      simp only [ht, ↓reduceIte]
      exact contains_any x
    · simp only [hz2, Bool.false_eq_true, ↓reduceIte]
      exact htail
  · simp only [hz1, Bool.false_eq_true, ↓reduceIte]
    exact htail

private theorem div_inv_pos_sound_int (target : Interval) (k : Int64)
    (x : Int64) (r' : Int)
    (hk : 0 < k.toInt)
    (hr : r' = x.toInt.tdiv k.toInt)
    (ht_lo : ∀ tl, target.lo = some tl → tl.toInt ≤ r')
    (ht_hi : ∀ th, target.hi = some th → r' ≤ th.toInt) :
    (div_inv_pos target k).contains x = true := by
  unfold div_inv_pos
  rw [contains_range]
  have hkm1 : (k - 1).toInt = k.toInt - 1 := int64_sub_one_toInt_of_pos hk
  have hdm := tdiv_mul_add_tmod x.toInt k.toInt
  have hlt := tmod_lt_of_pos (a := x.toInt) hk
  have hgt := neg_lt_tmod_of_pos (a := x.toInt) hk
  have hx_bounds_nn : 0 ≤ x.toInt → r' * k.toInt ≤ x.toInt ∧ x.toInt ≤ r' * k.toInt + (k.toInt - 1) := by
    intro hxn
    have hnn := tmod_nonneg_of_nonneg (b := k.toInt) hxn
    rw [hr]; omega
  have hx_bounds_np : x.toInt ≤ 0 → r' * k.toInt - (k.toInt - 1) ≤ x.toInt ∧ x.toInt ≤ r' * k.toInt := by
    intro hxn
    have hnp := tmod_nonpos_of_nonpos (b := k.toInt) hxn
    rw [hr]; omega
  constructor
  · intro l hl
    cases htl : target.lo with
    | none => simp [htl] at hl
    | some tl =>
      simp only [htl] at hl
      have htlr : tl.toInt ≤ r' := ht_lo tl htl
      by_cases hpos : tl > 0
      · simp only [hpos, ↓reduceIte] at hl
        rw [int64_gt_iff_toInt, int64_zero_toInt] at hpos
        have ⟨tl', k', htleq, hkeq, hlv⟩ := opt_mul_eq_some hl
        cases htleq; cases hkeq
        have hxnn : 0 ≤ x.toInt := by
          by_cases hxn : 0 ≤ x.toInt
          · exact hxn
          · have ⟨hxl, _⟩ := hx_bounds_np (by omega)
            have hrk : k.toInt ≤ r' * k.toInt := by
              have := Int.mul_le_mul_of_nonneg_right (by omega : 1 ≤ r') (by omega : 0 ≤ k.toInt)
              rw [Int.one_mul] at this
              exact this
            omega
        have ⟨hxl, _⟩ := hx_bounds_nn hxnn
        have hmul := Int.mul_le_mul_of_nonneg_right htlr (by omega : 0 ≤ k.toInt)
        omega
      · simp only [hpos, ↓reduceIte] at hl
        have ⟨p, km, hp, hkmeq, hlv⟩ := opt_sub_eq_some hl
        cases hkmeq
        have ⟨tl', k', htleq, hkeq, hpv⟩ := opt_mul_eq_some hp
        cases htleq; cases hkeq
        have hmul := Int.mul_le_mul_of_nonneg_right htlr (by omega : 0 ≤ k.toInt)
        by_cases hxnn : 0 ≤ x.toInt
        · have ⟨hxl, _⟩ := hx_bounds_nn hxnn
          omega
        · have ⟨hxl, _⟩ := hx_bounds_np (by omega)
          omega
  · intro hi hhi
    cases hth : target.hi with
    | none => simp [hth] at hhi
    | some th =>
      simp only [hth] at hhi
      have hthr : r' ≤ th.toInt := ht_hi th hth
      by_cases hnn : th ≥ 0
      · simp only [hnn, ↓reduceIte] at hhi
        have ⟨p, km, hp, hkmeq, hhv⟩ := opt_add_eq_some hhi
        cases hkmeq
        have ⟨th', k', htheq, hkeq, hpv⟩ := opt_mul_eq_some hp
        cases htheq; cases hkeq
        have hmul := Int.mul_le_mul_of_nonneg_right hthr (by omega : 0 ≤ k.toInt)
        by_cases hxnn : 0 ≤ x.toInt
        · have ⟨_, hxu⟩ := hx_bounds_nn hxnn
          omega
        · have ⟨_, hxu⟩ := hx_bounds_np (by omega)
          omega
      · simp only [hnn, ↓reduceIte] at hhi
        rw [int64_ge_iff_toInt, int64_zero_toInt] at hnn
        have ⟨th', k', htheq, hkeq, hhv⟩ := opt_mul_eq_some hhi
        cases htheq; cases hkeq
        have hxnp : x.toInt ≤ 0 := by
          by_cases hxn : x.toInt ≤ 0
          · exact hxn
          · have ⟨_, hxu⟩ := hx_bounds_nn (by omega)
            have hrk : r' * k.toInt ≤ -k.toInt := by
              have := Int.mul_le_mul_of_nonneg_right (by omega : r' ≤ -1) (by omega : 0 ≤ k.toInt)
              have hneg1 : (-1) * k.toInt = -k.toInt := by omega
              omega
            omega
        have ⟨_, hxu⟩ := hx_bounds_np hxnp
        have hmul := Int.mul_le_mul_of_nonneg_right hthr (by omega : 0 ≤ k.toInt)
        omega

theorem interval_div_inv_sound (target divisor : Interval) (x k r : Int64)
    (_hwf : wfInterval divisor) (hk : divisor.contains k = true)
    (hdiv : checkedDiv x k = some r) (ht : target.contains r = true) :
    (interval_div_inv target divisor).contains x = true := by
  have ⟨hte, htlo, hthi⟩ := (contains_iff target r).mp ht
  have ⟨hde, hdlo, hdhi⟩ := (contains_iff divisor k).mp hk
  have ⟨hk0, hr⟩ := opt_div_trunc_eq_some hdiv
  unfold interval_div_inv
  simp only [hte, hde, Bool.or_self, Bool.false_eq_true, ↓reduceIte]
  by_cases hd0 : divisor.contains 0 = true
  · simp only [hd0, ↓reduceIte]
    exact contains_any x
  · simp only [hd0, Bool.false_eq_true, ↓reduceIte]
    cases hdl : divisor.lo with
    | none => exact contains_any x
    | some dlo =>
      by_cases hne : (divisor.hi != some dlo) = true
      · simp only [hne, ↓reduceIte]
        exact contains_any x
      · simp only [hne, Bool.false_eq_true, ↓reduceIte]
        have hdh : divisor.hi = some dlo := by
          by_cases heq : divisor.hi = some dlo
          · exact heq
          · exfalso
            exact hne (by simp [bne_iff_ne, heq])
        have hkeq : k = dlo := Int64.toInt_inj.mp (by
          have := hdlo dlo hdl
          have := hdhi dlo hdh
          omega)
        subst hkeq
        by_cases hneg : k < 0
        · simp only [hneg, ↓reduceIte]
          cases hm : opt_neg (some k) with
          | none => exact contains_any x
          | some m =>
            have ⟨k', hkeq', hmv⟩ := opt_neg_eq_some hm
            cases hkeq'
            rw [int64_lt_iff_toInt, int64_zero_toInt] at hneg
            have ⟨hnt_lo, hnt_hi⟩ := interval_neg_bounds_int ht
            have hdiv_m : -r.toInt = x.toInt.tdiv m.toInt := by
              have := Int.tdiv_neg x.toInt k.toInt
              rw [hmv, hr]
              omega
            exact div_inv_pos_sound_int (interval_neg target) m x (-r.toInt)
              (by omega) hdiv_m hnt_lo hnt_hi
        · simp only [hneg, ↓reduceIte]
          rw [int64_lt_iff_toInt, int64_zero_toInt] at hneg
          exact div_inv_pos_sound_int target k x r.toInt (by omega) hr htlo hthi

/-! ### 4. `BoolInterval` soundness -/

theorem boolInterval_not_sound (bi : BoolInterval) (b : Bool)
    (h : boolIntervalContains bi b) : boolIntervalContains bi.not (!b) := by
  cases bi <;> cases b <;> simp_all [boolIntervalContains, BoolInterval.not]

theorem boolInterval_and_sound (ba bb : BoolInterval) (a b : Bool)
    (ha : boolIntervalContains ba a) (hb : boolIntervalContains bb b) :
    boolIntervalContains (ba.and bb) (a && b) := by
  cases ba <;> cases bb <;> cases a <;> cases b <;> simp_all [boolIntervalContains, BoolInterval.and]

theorem boolInterval_or_sound (ba bb : BoolInterval) (a b : Bool)
    (ha : boolIntervalContains ba a) (hb : boolIntervalContains bb b) :
    boolIntervalContains (ba.or bb) (a || b) := by
  cases ba <;> cases bb <;> cases a <;> cases b <;> simp_all [boolIntervalContains, BoolInterval.or]

/-! ### Full specification proof and exported contract solution -/

theorem intervalFullSpec_proved : IntervalFullSpec :=
  ⟨intersect_sound,
   union_sound,
   interval_neg_sound,
   interval_add_sound,
   interval_sub_sound,
   interval_mul_sound,
   interval_div_sound,
   interval_mul_inv_sound,
   interval_div_inv_sound,
   boolInterval_not_sound,
   boolInterval_and_sound,
   boolInterval_or_sound⟩

def solution : ProofContract.ExpectedSolution where
  hyp := ProofContract.expectedHyp
  sound := fun _ _ => intervalFullSpec_proved

end IcebloodVerify.Compiled.Interval
