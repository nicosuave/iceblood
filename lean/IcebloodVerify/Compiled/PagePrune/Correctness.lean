/-
  Machine-checked soundness proof for `PagePrune` (`pkg/parquet/page_index.blood`, `pkg/scan/unit.blood`).
  Proves `PagePruneFullSpec` against `Generated.lean` and `Spec.lean`.
-/
import IcebloodVerify.Compiled.PagePrune.Contract

namespace IcebloodVerify.Compiled.PagePrune

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.RealKey.Generated
open IcebloodVerify.Compiled.RealKey.Spec
open IcebloodVerify.Compiled.PagePrune.Generated
open IcebloodVerify.Compiled.PagePrune.Spec

/-! ### `Int64` and `real_key` helpers -/

private theorem int64_le_maxValue (x : Int64) : x ≤ Int64.maxValue := by
  rw [int64_le_iff_toInt]
  have hb := int64_toInt_bounds x
  have hmax : Int64.maxValue.toInt = I64_MAX := by decide
  omega

private theorem int64_le_trans {a b c : Int64} (h1 : a ≤ b) (h2 : b ≤ c) : a ≤ c := by
  rw [int64_le_iff_toInt] at h1 h2 ⊢
  omega

private theorem real_key_of_isNaN {bits : Int64} (h : isNaN bits) :
    real_key bits = NAN_KEY := by
  unfold real_key
  have hgt : (bits &&& Int64.maxValue) > (0x7ff0000000000000 : Int64) := by
    rw [GT.gt, int64_lt_iff_toInt]
    have hmask : (bits &&& Int64.maxValue).toBitVec = bits.toBitVec &&& (0x7fffffffffffffff#64) := by
      rfl
    have hmsb : (bits &&& Int64.maxValue).toBitVec.msb = false := by
      rw [hmask, BitVec.msb_and]
      have : (0x7fffffffffffffff#64).msb = false := by decide
      simp [this]
    have htoInt : (bits &&& Int64.maxValue).toInt = (ieeeMag bits : Int) := by
      rw [Int64.toInt, BitVec.toInt_eq_msb_cond, hmsb]
      simp [ieeeMag, hmask]
    have hconst : (0x7ff0000000000000 : Int64).toInt = (0x7ff0000000000000 : Int) := by decide
    unfold isNaN at h
    omega
  simp [hgt]

private theorem overlap_ppm_pos_of_overlap {lo hi rlo rhi : Int64}
    (h1 : rlo ≤ hi) (h2 : lo ≤ rhi) :
    overlap_ppm lo hi rlo rhi > 0 := by
  unfold overlap_ppm
  by_cases hinv : hi < lo
  · simp [hinv]
  · have hnot1 : ¬(hi < rlo) := by
      rw [int64_lt_iff_toInt]
      rw [int64_le_iff_toInt] at h1
      omega
    have hnot2 : ¬(lo > rhi) := by
      rw [GT.gt, int64_lt_iff_toInt]
      rw [int64_le_iff_toInt] at h2
      omega
    simp [hinv, hnot1, hnot2]

/-! ### 1. `within` exact membership -/

theorem within_spec (but : Option Int64) (a b : Int64) :
    within but a b = true ↔ ∃ v, but = some v ∧ a ≤ v ∧ v ≤ b := by
  cases but with
  | none =>
    simp [within]
  | some x =>
    simp [within, ge_iff_le]

/-! ### 2. `whole_bound` unsigned rejection + `int_bound` -/

theorem whole_bound_spec (b : List UInt8) (leaf : LeafColumn) (v : Int64)
    (h : whole_bound b leaf = some v) :
    (leaf.is_unsigned = true → ¬(v < 0)) ∧ int_bound b leaf.phys_type = some v := by
  unfold whole_bound at h
  cases hb : int_bound b leaf.phys_type with
  | none =>
    simp [hb] at h
  | some x =>
    simp only [hb, Bind.bind, Option.bind] at h
    cases hu : leaf.is_unsigned with
    | false =>
      simp only [hu, Bool.false_eq_true, ↓reduceIte, Option.some.injEq] at h
      subst h
      exact ⟨fun hf => Bool.noConfusion hf, rfl⟩
    | true =>
      simp only [hu, ↓reduceIte] at h
      by_cases hneg : x < 0
      · simp [hneg] at h
      · simp only [hneg, ↓reduceIte, Option.some.injEq] at h
        subst h
        exact ⟨fun _ => hneg, rfl⟩

/-! ### 3. `ends_of` Float/Double NaN lower bound rejection & upper widening -/

theorem ends_of_spec (minB maxB : List UInt8) (leaf : LeafColumn) (nans : Bool) (lo hi : Int64)
    (hpt : leaf.phys_type = .Float ∨ leaf.phys_type = .Double)
    (h : ends_of minB maxB leaf nans = some (lo, hi)) :
    lo ≠ NAN_KEY ∧ (nans = true → hi = NAN_KEY) := by
  unfold ends_of at h
  rcases hpt with hpt | hpt
  all_goals
    simp only [hpt, Bool.not_true, Bool.false_eq_true, ↓reduceIte] at h
    cases hmin : real_bits minB with
    | none => simp [hmin] at h
    | some a =>
      simp only [hmin] at h
      cases hmax : real_bits maxB with
      | none => simp [hmax] at h
      | some b =>
        simp only [hmax] at h
        by_cases hnan : (real_key a == NAN_KEY) = true
        · simp [hnan] at h
        · simp only [hnan, Bool.false_eq_true, ↓reduceIte, Option.some.injEq, Prod.mk.injEq] at h
          rcases h with ⟨rfl, rfl⟩
          refine ⟨?_, ?_⟩
          · intro heq
            apply hnan
            simp [heq]
          · intro hn
            simp [hn]

/-! ### 4–6. `page_may_reach` soundness -/

theorem page_may_reach_or_null
    (ci : ColumnIndex) (i : UInt64) (leaf : LeafColumn)
    (plain nulls nans : Bool) (r : IntRange)
    (hor : r.or_null = true)
    (hnull : nulls = true ∨ listGetU64 ci.null_pages i = true) :
    page_may_reach ci i leaf plain nulls nans r = true := by
  unfold page_may_reach
  rcases hnull with h | h <;> simp [hor, h]

theorem page_may_reach_int64
    (ci : ColumnIndex) (i : UInt64)
    (plain nulls nans : Bool) (r : IntRange) (minV maxV v : Int64)
    (hnp : listGetU64 ci.null_pages i = false)
    (hmin : int_bound (listGetU64 ci.mins i) .Int64 = some minV)
    (hmax : int_bound (listGetU64 ci.maxs i) .Int64 = some maxV)
    (h1 : minV ≤ v) (h2 : v ≤ maxV)
    (h3 : r.lo ≤ v) (h4 : v ≤ r.hi) :
    page_may_reach ci i { phys_type := .Int64 } plain nulls nans r = true := by
  have hov : overlap_ppm minV maxV r.lo r.hi > 0 :=
    overlap_ppm_pos_of_overlap (int64_le_trans h3 h2) (int64_le_trans h1 h4)
  have hends : ends_of (listGetU64 ci.mins i) (listGetU64 ci.maxs i) { phys_type := .Int64 } nans = some (minV, maxV) := by
    simp [ends_of, whole_bound, hmin, hmax]
  unfold page_may_reach
  cases hor : r.or_null <;> cases nulls <;> cases plain <;>
    simp [hnp, hends, hov]

theorem page_may_reach_double
    (ci : ColumnIndex) (i : UInt64)
    (plain nulls nans : Bool) (r : IntRange) (minBits maxBits vBits : Int64)
    (hnp : listGetU64 ci.null_pages i = false)
    (hmin : real_bits (listGetU64 ci.mins i) = some minBits)
    (hmax : real_bits (listGetU64 ci.maxs i) = some maxBits)
    (hlo : r.lo ≤ real_key vBits) (hhi : real_key vBits ≤ r.hi)
    (hval : (¬isNaN vBits ∧ real_key minBits ≤ real_key vBits ∧ real_key vBits ≤ real_key maxBits) ∨
            (isNaN vBits ∧ nans = true)) :
    page_may_reach ci i { phys_type := .Double } plain nulls nans r = true := by
  have hcheck :
      (match ends_of (listGetU64 ci.mins i) (listGetU64 ci.maxs i) { phys_type := .Double } nans with
       | some (min, max) => decide (0 < overlap_ppm min max r.lo r.hi)
       | none => true) = true := by
    unfold ends_of
    simp only [hmin, hmax, Bool.not_true, Bool.false_eq_true, ↓reduceIte]
    by_cases hnanMin : (real_key minBits == NAN_KEY) = true
    · simp [hnanMin]
    · simp only [hnanMin, Bool.false_eq_true, ↓reduceIte, decide_eq_true_eq]
      apply overlap_ppm_pos_of_overlap
      · rcases hval with ⟨_, _, hvmax⟩ | ⟨_, hnans⟩
        · cases nans
          · exact int64_le_trans hlo hvmax
          · exact int64_le_maxValue r.lo
        · subst hnans
          exact int64_le_maxValue r.lo
      · rcases hval with ⟨_, hminv, _⟩ | ⟨hnanV, _⟩
        · exact int64_le_trans hminv hhi
        · have hv : real_key vBits = NAN_KEY := real_key_of_isNaN hnanV
          rw [hv] at hhi
          exact int64_le_trans (int64_le_maxValue (real_key minBits)) hhi
  unfold page_may_reach
  cases hor : r.or_null <;> cases nulls <;> cases plain <;>
    simp only [hnp, Bool.or_false, Bool.not_false, Bool.not_true,
      Bool.false_eq_true, ↓reduceIte]
  all_goals
    cases he : ends_of (listGetU64 ci.mins i) (listGetU64 ci.maxs i) { phys_type := .Double } nans with
    | none => rfl
    | some p =>
      rw [he] at hcheck
      simpa using hcheck

/-! ### 7. `may_have_nans` conservatism -/

theorem may_have_nans_conservative (df : DataFile) (c : UInt64) (n : Option Int64)
    (h : may_have_nans df c n = false) :
    n = some 0 ∨ (n = none ∧ c < listLenU64 df.no_nans ∧ listGetU64 df.no_nans c = true) := by
  cases n with
  | none =>
    simp [may_have_nans] at h
    exact Or.inr ⟨rfl, h.1, h.2⟩
  | some k =>
    simp [may_have_nans] at h
    exact Or.inl (congrArg some h)

/-! ### 8. `page_nulls` conservatism -/

theorem page_nulls_conservative (m : FileMetaData) (k : UInt64) (ci : ColumnIndex) (i : UInt64)
    (h : page_nulls m k ci i = false) :
    (listGetU64 m.leaves k).repetition = .Required ∨
    (m.counts_nulls = true ∧ i < listLenU64 ci.nulls ∧ listGetU64 ci.nulls i = 0) := by
  unfold page_nulls at h
  simp only [Bool.and_eq_false_iff, Bool.not_eq_false', Bool.and_eq_true,
    bne_eq_false_iff_eq, beq_iff_eq, decide_eq_true_eq] at h
  rcases h with hreq | ⟨⟨hc, hlt⟩, hzero⟩
  · exact Or.inl hreq
  · exact Or.inr ⟨hc, hlt, hzero⟩

/-! ### 9. Bitvector & bitmap helpers for AST-compiled `any_live` -/

private theorem uint64_and_one_ne_zero_eq_getLsbD (x : UInt64) :
    ((x &&& (1 : UInt64)) != 0) = x.toBitVec.getLsbD 0 := by
  cases h : x.toBitVec.getLsbD 0 with
  | false =>
    suffices hzero : (x &&& (1 : UInt64)) = 0 by simp [hzero]
    apply UInt64.toBitVec_inj.mp
    apply BitVec.eq_of_getLsbD_eq
    intro i hi
    simp only [UInt64.toBitVec_and, BitVec.getLsbD_and]
    cases i with
    | zero =>
      rw [h]
      simp
    | succ j =>
      have h1 : (1 : UInt64).toBitVec.getLsbD (j + 1) = false := by
        change (1#64).getLsbD (j + 1) = false
        rw [BitVec.getLsbD_ofNat]
        simp [Nat.testBit_succ]
      rw [h1]
      simp
  | true =>
    suffices hne : (x &&& (1 : UInt64)) ≠ 0 by simp [hne]
    intro heq
    have h0 := congrArg (fun u : UInt64 => u.toBitVec.getLsbD 0) heq
    rw [UInt64.toBitVec_and, BitVec.getLsbD_and] at h0
    have h1 : (1 : UInt64).toBitVec.getLsbD 0 = true := by decide
    have h0' : (0 : UInt64).toBitVec.getLsbD 0 = false := by decide
    rw [h, h1, h0'] at h0
    exact Bool.noConfusion h0

private theorem uint64_bit_eq_getLsbD (w : UInt64) {k : Nat} (hk : k < 64) :
    (((w >>> UInt64.ofNat k) &&& (1 : UInt64)) != 0) = w.toBitVec.getLsbD k := by
  rw [uint64_and_one_ne_zero_eq_getLsbD]
  have hshift : (w >>> UInt64.ofNat k).toBitVec = w.toBitVec >>> k := by
    rw [UInt64.toBitVec_shiftRight]
    simp [Nat.mod_eq_of_lt hk]
  rw [hshift, BitVec.getLsbD_ushiftRight]
  simp

private theorem liveBit_eq_getLsbD (live : List UInt64) (idx : Nat) :
    liveBit live idx = (live.getD (idx / 64) 0).toBitVec.getLsbD (idx % 64) := by
  unfold liveBit
  exact uint64_bit_eq_getLsbD (live.getD (idx / 64) 0) (Nat.mod_lt idx (by decide))

private theorem uint64_ne_zero_iff_exists_getLsbD (w : UInt64) :
    (w != 0) = true ↔ ∃ k : Nat, k < 64 ∧ w.toBitVec.getLsbD k = true := by
  simp only [bne_iff_ne, ne_eq]
  constructor
  · intro hne
    apply Classical.byContradiction
    intro hno
    apply hne
    apply UInt64.toBitVec_inj.mp
    apply BitVec.eq_of_getLsbD_eq
    intro i hi
    cases hb : w.toBitVec.getLsbD i with
    | false => simp
    | true => exact absurd ⟨i, hi, hb⟩ hno
  · rintro ⟨k, hk, hbit⟩ heq
    rw [heq] at hbit
    simp at hbit

private theorem allOnes_getLsbD (i : Nat) :
    (18446744073709551615#64).getLsbD i = decide (i < 64) := by
  have hall : (18446744073709551615#64) = BitVec.allOnes 64 := by decide
  rw [hall, BitVec.getLsbD_allOnes]

private theorem allOnes_getElem {i : Nat} (hi : i < 64) :
    (18446744073709551615#64)[i] = true := by
  have hall : (18446744073709551615#64) = BitVec.allOnes 64 := by decide
  rw [hall, BitVec.getElem_allOnes]

private theorem getLsbD_loMask {r k : Nat} (hr : r < 64) (hk : k < 64) :
    ((0xffffffffffffffff : UInt64) <<< UInt64.ofNat r).toBitVec.getLsbD k = decide (r ≤ k) := by
  by_cases hle : r ≤ k
  · simp [UInt64.toBitVec_shiftLeft, Nat.mod_eq_of_lt hr, hk, hle]
    exact allOnes_getElem (by omega)
  · simp [UInt64.toBitVec_shiftLeft, Nat.mod_eq_of_lt hr, hk, hle]

private theorem getLsbD_hiMask {r k : Nat} (hr : r < 64) :
    ((0xffffffffffffffff : UInt64) >>> UInt64.ofNat (63 - r)).toBitVec.getLsbD k = decide (k ≤ r) := by
  have hsub : 63 - r < 64 := by omega
  by_cases hle : k ≤ r
  · simp [UInt64.toBitVec_shiftRight, Nat.mod_eq_of_lt hsub, hle, allOnes_getLsbD]
    omega
  · simp [UInt64.toBitVec_shiftRight, Nat.mod_eq_of_lt hsub, hle, allOnes_getLsbD]
    omega

private theorem uint64_shr6_toNat (x : UInt64) :
    (x >>> (6 : UInt64)).toNat = x.toNat / 64 := by
  rw [UInt64.toNat_shiftRight]
  have h6 : (6 : UInt64).toNat % 64 = 6 := by decide
  rw [h6, Nat.shiftRight_eq_div_pow]

private theorem uint64_and63_toNat (x : UInt64) :
    (x &&& (63 : UInt64)).toNat = x.toNat % 64 := by
  rw [UInt64.toNat_and]
  have h63 : (63 : UInt64).toNat = 2 ^ 6 - 1 := by decide
  rw [h63, Nat.and_two_pow_sub_one_eq_mod]

private theorem uint64_toNat_ofNat_lt {n : Nat} (hn : n < 2 ^ 64) :
    (UInt64.ofNat n).toNat = n := by
  simpa using Nat.mod_eq_of_lt hn

private theorem uint64_and63_eq_ofNat (x : UInt64) :
    (x &&& (63 : UInt64)) = UInt64.ofNat (x.toNat % 64) := by
  apply UInt64.toNat_inj.mp
  have hlt : x.toNat % 64 < 64 := Nat.mod_lt _ (by decide)
  rw [uint64_and63_toNat, uint64_toNat_ofNat_lt (by omega)]

private theorem uint64_63_sub_and63_eq_ofNat (x : UInt64) :
    ((63 : UInt64) - (x &&& (63 : UInt64))) = UInt64.ofNat (63 - x.toNat % 64) := by
  apply UInt64.toNat_inj.mp
  have hlt : x.toNat % 64 < 64 := Nat.mod_lt _ (by decide)
  have hle : (x &&& (63 : UInt64)) ≤ (63 : UInt64) := by
    rw [UInt64.le_iff_toNat_le, uint64_and63_toNat]
    have h63 : (63 : UInt64).toNat = 63 := by decide
    omega
  rw [UInt64.toNat_sub_of_le _ _ hle, uint64_and63_toNat, uint64_toNat_ofNat_lt (by omega)]
  have h63 : (63 : UInt64).toNat = 63 := by decide
  omega

private theorem listGetU64_eq_getD (live : List UInt64) (w : UInt64) :
    listGetU64 live w = live.getD w.toNat 0 := rfl

private theorem foldLoop_any_eq {β : Type} (xs : List β) (p : β → Bool) :
    (match foldLoop xs () (fun _ w => if p w then LoopFlow.done true else LoopFlow.next ()) with
     | .done r => r
     | .next _ => false) = xs.any p := by
  induction xs with
  | nil => rfl
  | cons x rest ih =>
    unfold foldLoop
    cases hpx : p x with
    | true => simp [hpx]
    | false =>
      simp only [Bool.false_eq_true, ↓reduceIte, List.any_cons, hpx, Bool.false_or]
      exact ih

theorem any_live_spec (live : List UInt64) (fromRow toRow : UInt64) :
    any_live live fromRow toRow = true ↔
      ∃ idx : Nat, fromRow.toNat ≤ idx ∧ idx < toRow.toNat ∧ liveBit live idx = true := by
  unfold any_live
  by_cases hge : fromRow ≥ toRow
  · simp only [hge, ↓reduceIte, Bool.false_eq_true, false_iff, not_exists, not_and]
    intro idx h1 h2
    have hgeNat : toRow.toNat ≤ fromRow.toNat := UInt64.le_iff_toNat_le.mp hge
    omega
  · simp only [hge, ↓reduceIte]
    have hlt : fromRow.toNat < toRow.toNat := by
      have : ¬(toRow.toNat ≤ fromRow.toNat) := fun h => hge (UInt64.le_iff_toNat_le.mpr h)
      omega
    have hto1_le : (1 : UInt64) ≤ toRow := by
      rw [UInt64.le_iff_toNat_le]
      have h1 : (1 : UInt64).toNat = 1 := by decide
      omega
    have hto1_nat : (toRow - 1).toNat = toRow.toNat - 1 := by
      rw [UInt64.toNat_sub_of_le _ _ hto1_le]
      rfl
    let a : UInt64 := fromRow >>> 6
    let b : UInt64 := (toRow - 1) >>> 6
    let lo : UInt64 := (0xffffffffffffffff : UInt64) <<< (fromRow &&& 63)
    let hi : UInt64 := (0xffffffffffffffff : UInt64) >>> (63 - ((toRow - 1) &&& 63))
    have ha_nat : a.toNat = fromRow.toNat / 64 := uint64_shr6_toNat fromRow
    have hb_nat : b.toNat = (toRow.toNat - 1) / 64 := by
      rw [uint64_shr6_toNat (toRow - 1), hto1_nat]
    have ha_lt : a.toNat < 2 ^ 58 := by
      have hfr := fromRow.toBitVec.isLt
      change fromRow.toNat < 2 ^ 64 at hfr
      omega
    have hb_lt : b.toNat < 2 ^ 58 := by
      have htr := toRow.toBitVec.isLt
      change toRow.toNat < 2 ^ 64 at htr
      omega
    have hab : a.toNat ≤ b.toNat := by
      rw [ha_nat, hb_nat]
      exact Nat.div_le_div_right (by omega)
    have hlo_bit : ∀ k, k < 64 → lo.toBitVec.getLsbD k = decide (fromRow.toNat % 64 ≤ k) := by
      intro k hk
      show ((0xffffffffffffffff : UInt64) <<< (fromRow &&& 63)).toBitVec.getLsbD k = _
      rw [uint64_and63_eq_ofNat fromRow]
      exact getLsbD_loMask (Nat.mod_lt fromRow.toNat (by decide)) hk
    have hhi_bit : ∀ k, k < 64 → hi.toBitVec.getLsbD k = decide (k ≤ (toRow.toNat - 1) % 64) := by
      intro k _
      show ((0xffffffffffffffff : UInt64) >>> (63 - ((toRow - 1) &&& 63))).toBitVec.getLsbD k = _
      rw [uint64_63_sub_and63_eq_ofNat (toRow - 1), hto1_nat]
      exact getLsbD_hiMask (Nat.mod_lt (toRow.toNat - 1) (by decide))
    change (if (a == b) then
              (((listGetU64 live a) &&& lo) &&& hi) != 0
            else
              if (((listGetU64 live a) &&& lo) != 0) || (((listGetU64 live b) &&& hi) != 0) then
                true
              else
                match foldLoop (rangeU64 (a + 1) b) () (fun _ w =>
                  if (listGetU64 live w) != 0 then LoopFlow.done true else LoopFlow.next ()) with
                | .done _ret => _ret
                | .next _ => false) = true ↔
           ∃ idx : Nat, fromRow.toNat ≤ idx ∧ idx < toRow.toNat ∧ liveBit live idx = true
    by_cases heq : a = b
    · simp only [heq, beq_self_eq_true, ↓reduceIte]
      have hab_eq : a.toNat = b.toNat := congrArg UInt64.toNat heq
      rw [uint64_ne_zero_iff_exists_getLsbD]
      constructor
      · rintro ⟨k, hk, hbit⟩
        simp only [UInt64.toBitVec_and, BitVec.getLsbD_and, Bool.and_eq_true,
          hlo_bit k hk, hhi_bit k hk, decide_eq_true_eq] at hbit
        rcases hbit with ⟨⟨hw, hlo⟩, hhi⟩
        refine ⟨b.toNat * 64 + k, ?_, ?_, ?_⟩
        · omega
        · omega
        · rw [liveBit_eq_getLsbD]
          have hdiv : (b.toNat * 64 + k) / 64 = b.toNat := by omega
          have hmod : (b.toNat * 64 + k) % 64 = k := by omega
          rw [hdiv, hmod]
          exact hw
      · rintro ⟨idx, h1, h2, hlive⟩
        rw [liveBit_eq_getLsbD] at hlive
        have hdiv : idx / 64 = b.toNat := by omega
        have hk : idx % 64 < 64 := Nat.mod_lt idx (by decide)
        refine ⟨idx % 64, hk, ?_⟩
        simp only [UInt64.toBitVec_and, BitVec.getLsbD_and, Bool.and_eq_true,
          hlo_bit _ hk, hhi_bit _ hk, decide_eq_true_eq]
        rw [hdiv] at hlive
        exact ⟨⟨hlive, by omega⟩, by omega⟩
    · have hbeq : (a == b) = false := beq_false_of_ne heq
      have hne_nat : a.toNat ≠ b.toNat := fun h => heq (UInt64.toNat_inj.mp h)
      have hltab : a.toNat < b.toNat := by omega
      simp only [hbeq, Bool.false_eq_true, ↓reduceIte]
      by_cases hEdge : ((((listGetU64 live a) &&& lo) != 0) || (((listGetU64 live b) &&& hi) != 0)) = true
      · simp only [hEdge, ↓reduceIte, true_iff]
        rw [Bool.or_eq_true] at hEdge
        rcases hEdge with ha | hb
        · rw [uint64_ne_zero_iff_exists_getLsbD] at ha
          rcases ha with ⟨k, hk, hbit⟩
          simp only [UInt64.toBitVec_and, BitVec.getLsbD_and, Bool.and_eq_true,
            hlo_bit k hk, decide_eq_true_eq] at hbit
          refine ⟨a.toNat * 64 + k, ?_, ?_, ?_⟩
          · omega
          · omega
          · rw [liveBit_eq_getLsbD]
            have hdiv : (a.toNat * 64 + k) / 64 = a.toNat := by omega
            have hmod : (a.toNat * 64 + k) % 64 = k := by omega
            rw [hdiv, hmod]
            exact hbit.1
        · rw [uint64_ne_zero_iff_exists_getLsbD] at hb
          rcases hb with ⟨k, hk, hbit⟩
          simp only [UInt64.toBitVec_and, BitVec.getLsbD_and, Bool.and_eq_true,
            hhi_bit k hk, decide_eq_true_eq] at hbit
          refine ⟨b.toNat * 64 + k, ?_, ?_, ?_⟩
          · omega
          · omega
          · rw [liveBit_eq_getLsbD]
            have hdiv : (b.toNat * 64 + k) / 64 = b.toNat := by omega
            have hmod : (b.toNat * 64 + k) % 64 = k := by omega
            rw [hdiv, hmod]
            exact hbit.1
      · have hEdgeF : ((((listGetU64 live a) &&& lo) != 0) || (((listGetU64 live b) &&& hi) != 0)) = false :=
          Bool.eq_false_iff.mpr hEdge
        simp only [hEdgeF, Bool.false_eq_true, ↓reduceIte]
        rw [Bool.or_eq_false_iff] at hEdgeF
        obtain ⟨hnotA, hnotB⟩ := hEdgeF
        rw [foldLoop_any_eq, List.any_eq_true]
        have ha1_nat : (a + 1).toNat = a.toNat + 1 := by
          rw [UInt64.toNat_add]
          have h1 : (1 : UInt64).toNat = 1 := by decide
          rw [h1]
          exact Nat.mod_eq_of_lt (by omega)
        constructor
        · rintro ⟨w, hwMem, hnz⟩
          unfold rangeU64 at hwMem
          rw [List.mem_map] at hwMem
          rcases hwMem with ⟨d, hdMem, rfl⟩
          rw [List.mem_range] at hdMem
          have hw_nat : (a + 1 + UInt64.ofNat d).toNat = a.toNat + 1 + d := by
            rw [UInt64.toNat_add, ha1_nat, uint64_toNat_ofNat_lt (by omega)]
            exact Nat.mod_eq_of_lt (by omega)
          rw [uint64_ne_zero_iff_exists_getLsbD] at hnz
          rcases hnz with ⟨k, hk, hbit⟩
          refine ⟨(a.toNat + 1 + d) * 64 + k, ?_, ?_, ?_⟩
          · omega
          · omega
          · rw [liveBit_eq_getLsbD]
            have hdiv : ((a.toNat + 1 + d) * 64 + k) / 64 = a.toNat + 1 + d := by omega
            have hmod : ((a.toNat + 1 + d) * 64 + k) % 64 = k := by omega
            rw [hdiv, hmod]
            rw [listGetU64_eq_getD, hw_nat] at hbit
            exact hbit
        · rintro ⟨idx, h1, h2, hlive⟩
          rw [liveBit_eq_getLsbD] at hlive
          have hwlo : a.toNat ≤ idx / 64 := by omega
          have hwhi : idx / 64 ≤ b.toNat := by omega
          have hk : idx % 64 < 64 := Nat.mod_lt idx (by decide)
          by_cases hwa : idx / 64 = a.toNat
          · exfalso
            have htrue : (((listGetU64 live a) &&& lo) != 0) = true := by
              rw [uint64_ne_zero_iff_exists_getLsbD]
              refine ⟨idx % 64, hk, ?_⟩
              simp only [UInt64.toBitVec_and, BitVec.getLsbD_and, Bool.and_eq_true,
                hlo_bit _ hk, decide_eq_true_eq]
              rw [hwa] at hlive
              exact ⟨hlive, by omega⟩
            rw [hnotA] at htrue
            exact Bool.noConfusion htrue
          · by_cases hwb : idx / 64 = b.toNat
            · exfalso
              have htrue : (((listGetU64 live b) &&& hi) != 0) = true := by
                rw [uint64_ne_zero_iff_exists_getLsbD]
                refine ⟨idx % 64, hk, ?_⟩
                simp only [UInt64.toBitVec_and, BitVec.getLsbD_and, Bool.and_eq_true,
                  hhi_bit _ hk, decide_eq_true_eq]
                rw [hwb] at hlive
                exact ⟨hlive, by omega⟩
              rw [hnotB] at htrue
              exact Bool.noConfusion htrue
            · let d : Nat := idx / 64 - (a.toNat + 1)
              have hd_lt : d < b.toNat - (a + 1).toNat := by omega
              have hw_nat : (a + 1 + UInt64.ofNat d).toNat = idx / 64 := by
                rw [UInt64.toNat_add, ha1_nat, uint64_toNat_ofNat_lt (by omega)]
                rw [Nat.mod_eq_of_lt (by omega)]
                omega
              refine ⟨a + 1 + UInt64.ofNat d, ?_, ?_⟩
              · unfold rangeU64
                rw [List.mem_map]
                exact ⟨d, List.mem_range.mpr hd_lt, rfl⟩
              · rw [uint64_ne_zero_iff_exists_getLsbD]
                refine ⟨idx % 64, hk, ?_⟩
                rw [listGetU64_eq_getD, hw_nat]
                exact hlive

/-! ### Solution packaging -/

def solution : ProofContract.ExpectedSolution where
  hyp := ProofContract.expectedHyp
  sound := fun _ _ =>
    ⟨within_spec,
     whole_bound_spec,
     ends_of_spec,
     page_may_reach_or_null,
     page_may_reach_int64,
     page_may_reach_double,
     may_have_nans_conservative,
     page_nulls_conservative,
     any_live_spec⟩

end IcebloodVerify.Compiled.PagePrune
