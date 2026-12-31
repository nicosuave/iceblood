import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.TopKey.Generated
import IcebloodVerify.Compiled.TopKey.Spec
import IcebloodVerify.Compiled.TopKey.Contract

namespace IcebloodVerify.Compiled.TopKey

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.TopKey.Generated
open IcebloodVerify.Compiled.TopKey.Spec

/-! ### `Int64` order helpers -/

private theorem int64_le_refl (a : Int64) : a ≤ a := by
  rw [int64_le_iff_toInt]; omega

private theorem int64_lt_trans {a b c : Int64} (h1 : a < b) (h2 : b < c) : a < c := by
  rw [int64_lt_iff_toInt] at *; omega

private theorem int64_le_trans {a b c : Int64} (h1 : a ≤ b) (h2 : b ≤ c) : a ≤ c := by
  rw [int64_le_iff_toInt] at *; omega

private theorem int64_lt_of_le_of_lt {a b c : Int64} (h1 : a ≤ b) (h2 : b < c) : a < c := by
  rw [int64_le_iff_toInt] at h1
  rw [int64_lt_iff_toInt] at h2 ⊢
  omega

private theorem int64_lt_of_lt_of_le {a b c : Int64} (h1 : a < b) (h2 : b ≤ c) : a < c := by
  rw [int64_lt_iff_toInt] at h1 ⊢
  rw [int64_le_iff_toInt] at h2
  omega

private theorem int64_le_of_lt {a b : Int64} (h : a < b) : a ≤ b := by
  rw [int64_lt_iff_toInt] at h
  rw [int64_le_iff_toInt]
  omega

private theorem int64_lt_of_le_of_ne {a b : Int64} (hle : a ≤ b) (hne : a ≠ b) : a < b := by
  rw [int64_le_iff_toInt] at hle
  rw [int64_lt_iff_toInt]
  have hne' : a.toInt ≠ b.toInt := fun h => hne ((int64_eq_iff_toInt a b).mpr h)
  omega

private theorem int64_le_of_not_le {a b : Int64} (h : ¬(a ≤ b)) : b ≤ a := by
  rw [int64_le_iff_toInt] at h ⊢; omega

private theorem int64_lt_of_not_le {a b : Int64} (h : ¬(a ≤ b)) : b < a := by
  rw [int64_le_iff_toInt] at h
  rw [int64_lt_iff_toInt]
  omega

private theorem int64_lt_asymm {a b : Int64} (h1 : a < b) (h2 : b < a) : False := by
  rw [int64_lt_iff_toInt] at h1 h2; omega

/-! ### `place_of` order-preservation, order-reversal, and bijectivity -/

theorem int64_xor_neg_one_toInt (a : Int64) : ((-1 : Int64) ^^^ a).toInt = -1 - a.toInt := by
  have hbv : ((-1 : Int64) ^^^ a).toBitVec = ~~~ a.toBitVec := by
    change ((-1 : Int64).toBitVec ^^^ a.toBitVec) = ~~~ a.toBitVec
    have hneg1 : (-1 : Int64).toBitVec = BitVec.allOnes 64 := by decide
    rw [hneg1, BitVec.allOnes_xor]
  rw [Int64.toInt, Int64.toInt, hbv]
  rw [BitVec.toInt_eq_msb_cond, BitVec.toInt_eq_msb_cond]
  rw [BitVec.msb_not, BitVec.toNat_not]
  have hlt := a.toBitVec.isLt
  cases a.toBitVec.msb <;> simp <;> omega

theorem place_of_asc_lt (a b : Int64) : place_of a false < place_of b false ↔ a < b := by
  simp [place_of, place_of_raw]

theorem place_of_desc_lt (a b : Int64) : place_of a true < place_of b true ↔ b < a := by
  simp only [place_of, place_of_raw, Bool.false_eq_true, ↓reduceIte]
  rw [int64_lt_iff_toInt, int64_lt_iff_toInt, int64_xor_neg_one_toInt, int64_xor_neg_one_toInt]
  omega

theorem place_of_eq_iff (a b : Int64) (desc : Bool) :
    place_of a desc = place_of b desc ↔ a = b := by
  cases desc with
  | false => simp [place_of, place_of_raw]
  | true =>
    simp only [place_of, place_of_raw, Bool.false_eq_true, ↓reduceIte]
    rw [int64_eq_iff_toInt, int64_eq_iff_toInt, int64_xor_neg_one_toInt, int64_xor_neg_one_toInt]
    omega

/-! ### Sorting and deduplication invariants -/

theorem insertSorted_mem (x : Int64) (xs : List Int64) (z : Int64) :
    z ∈ insertSorted x xs ↔ z = x ∨ z ∈ xs := by
  induction xs with
  | nil => simp [insertSorted]
  | cons y ys ih =>
    simp only [insertSorted]
    split
    · simp [List.mem_cons]
    · simp only [List.mem_cons, ih]
      constructor
      · rintro (rfl | rfl | hz)
        · exact Or.inr (Or.inl rfl)
        · exact Or.inl rfl
        · exact Or.inr (Or.inr hz)
      · rintro (rfl | rfl | hz)
        · exact Or.inr (Or.inl rfl)
        · exact Or.inl rfl
        · exact Or.inr (Or.inr hz)

theorem sortInt64_mem (xs : List Int64) (z : Int64) : z ∈ sortInt64 xs ↔ z ∈ xs := by
  induction xs with
  | nil => simp [sortInt64]
  | cons x xs ih =>
    simp [sortInt64, insertSorted_mem, ih]

theorem insertSorted_pairwise (x : Int64) {xs : List Int64} (h : xs.Pairwise (· ≤ ·)) :
    (insertSorted x xs).Pairwise (· ≤ ·) := by
  induction xs with
  | nil => simp [insertSorted]
  | cons y ys ih =>
    simp only [insertSorted]
    rcases List.pairwise_cons.mp h with ⟨hy_all, hys⟩
    split
    · rename_i hxy
      refine List.pairwise_cons.mpr ⟨?_, List.pairwise_cons.mpr ⟨hy_all, hys⟩⟩
      intro z hz
      rcases List.mem_cons.mp hz with rfl | hz'
      · exact hxy
      · exact int64_le_trans hxy (hy_all z hz')
    · rename_i hxy
      have hyx : y ≤ x := int64_le_of_not_le hxy
      refine List.pairwise_cons.mpr ⟨?_, ih hys⟩
      intro z hz
      rcases (insertSorted_mem x ys z).mp hz with rfl | hz'
      · exact hyx
      · exact hy_all z hz'

theorem sortInt64_pairwise (xs : List Int64) : (sortInt64 xs).Pairwise (· ≤ ·) := by
  induction xs with
  | nil => simp [sortInt64]
  | cons x xs ih => exact insertSorted_pairwise x ih

theorem dedupSorted_mem (xs : List Int64) (z : Int64) : z ∈ dedupSorted xs ↔ z ∈ xs := by
  match xs with
  | [] => simp [dedupSorted]
  | [x] => simp [dedupSorted]
  | x :: y :: rest =>
    simp only [dedupSorted]
    split
    · rename_i hxy
      have heq : x = y := beq_iff_eq.mp hxy
      subst heq
      rw [dedupSorted_mem (x :: rest) z]
      simp [List.mem_cons]
    · simp only [List.mem_cons, dedupSorted_mem (y :: rest) z]

theorem dedupSorted_pairwise {xs : List Int64} (h : xs.Pairwise (· ≤ ·)) :
    (dedupSorted xs).Pairwise (· < ·) := by
  match xs with
  | [] => simp [dedupSorted]
  | [x] => simp [dedupSorted]
  | x :: y :: rest =>
    rcases List.pairwise_cons.mp h with ⟨hx_all, hy_pw⟩
    simp only [dedupSorted]
    split
    · exact dedupSorted_pairwise hy_pw
    · rename_i hne_beq
      have hne : x ≠ y := fun heq => hne_beq (beq_iff_eq.mpr heq)
      have hxy : x < y := int64_lt_of_le_of_ne (hx_all y (List.mem_cons_self ..)) hne
      refine List.pairwise_cons.mpr ⟨?_, dedupSorted_pairwise hy_pw⟩
      intro z hz
      have hz_mem : z ∈ y :: rest := (dedupSorted_mem (y :: rest) z).mp hz
      rcases List.mem_cons.mp hz_mem with rfl | hz_rest
      · exact hxy
      · rcases List.pairwise_cons.mp hy_pw with ⟨hy_all, _⟩
        exact int64_lt_of_lt_of_le hxy (hy_all z hz_rest)

theorem strictlySorted_iff_pairwise (xs : List Int64) :
    strictlySorted xs ↔ xs.Pairwise (· < ·) := by
  match xs with
  | [] => simp [strictlySorted]
  | [x] => simp [strictlySorted]
  | x :: y :: rest =>
    rw [strictlySorted, List.pairwise_cons, strictlySorted_iff_pairwise (y :: rest)]
    constructor
    · rintro ⟨hxy, hpw⟩
      refine ⟨?_, hpw⟩
      intro z hz
      rcases List.mem_cons.mp hz with rfl | hz_rest
      · exact hxy
      · rcases List.pairwise_cons.mp hpw with ⟨hy_all, _⟩
        exact int64_lt_trans hxy (hy_all z hz_rest)
    · rintro ⟨hx_all, hpw⟩
      exact ⟨hx_all y (List.mem_cons_self ..), hpw⟩

private theorem pairwise_take {α : Type} {R : α → α → Prop} {xs : List α}
    (h : xs.Pairwise R) (n : Nat) : (xs.take n).Pairwise R := by
  induction xs generalizing n with
  | nil => simp
  | cons x xs ih =>
    cases n with
    | zero => simp
    | succ k =>
      rcases List.pairwise_cons.mp h with ⟨hx, hxs⟩
      refine List.pairwise_cons.mpr ⟨?_, ih hxs k⟩
      intro z hz
      exact hx z (List.mem_of_mem_take hz)

private theorem pairwise_lt_getElem {xs : List Int64} (h : xs.Pairwise (· < ·))
    {i j : Nat} (hi : i < xs.length) (hj : j < xs.length) (hij : i < j) :
    xs[i] < xs[j] :=
  (List.pairwise_iff_getElem.mp h) i j hi hj hij

/-! ### `top_cutoff_add` branch characterizations -/

private def needU64 (want : UInt64) (nulls_first saw : Bool) : UInt64 :=
  if nulls_first then
    if saw then
      if want ≥ 1 then want - 1 else (0 : UInt64)
    else
      want
  else
    want

private theorem needU64_toNat (want : UInt64) (nulls_first saw : Bool) :
    (needU64 want nulls_first saw).toNat =
      if nulls_first && saw then want.toNat - 1 else want.toNat := by
  unfold needU64
  cases nulls_first <;> cases saw
  · simp
  · simp
  · simp
  · simp only [Bool.and_self, ↓reduceIte]
    by_cases h1 : want ≥ 1
    · rw [if_pos h1]
      have hle : (1 : UInt64) ≤ want := h1
      rw [UInt64.toNat_sub_of_le want 1 hle]
      rfl
    · rw [if_neg h1]
      have hlt : want.toNat < 1 := by
        have : ¬((1 : UInt64).toNat ≤ want.toNat) := fun h => h1 (UInt64.le_iff_toNat_le.mpr h)
        change ¬(1 ≤ want.toNat) at this
        omega
      change 0 = want.toNat - 1
      omega

private theorem top_cutoff_add_unfold (c : TopCutoff) (vals : List Int64)
    (saw_null : Bool) (want : UInt64) (nulls_first : Bool) :
    let saw := c.saw_null || saw_null
    let merged := dedupSorted (sortInt64 (c.vals ++ vals))
    let need := needU64 want nulls_first saw
    top_cutoff_add c vals saw_null want nulls_first =
      if (need == 0) then
        ({ vals := [], saw_null := saw }, some Int64.minValue)
      else
        let trunc := listTakeU64 merged need
        ({ vals := trunc, saw_null := saw },
          if listLenU64 trunc == need then some (listGetU64 trunc (need - 1)) else none) := by
  cases c with
  | mk cvals csaw =>
    cases csaw <;> cases saw_null <;> rfl

private theorem top_cutoff_add_eq_zero (c : TopCutoff) (vals : List Int64)
    (saw_null : Bool) (want : UInt64) (nulls_first : Bool)
    (h : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) = 0) :
    top_cutoff_add c vals saw_null want nulls_first =
      ({ vals := [], saw_null := c.saw_null || saw_null }, some Int64.minValue) := by
  rw [top_cutoff_add_unfold]
  dsimp only
  have hzero : needU64 want nulls_first (c.saw_null || saw_null) = 0 := by
    apply UInt64.toNat_inj.mp
    rw [needU64_toNat]
    exact h
  rw [hzero]
  rfl

private theorem top_cutoff_add_eq_pos (c : TopCutoff) (vals : List Int64)
    (saw_null : Bool) (want : UInt64) (nulls_first : Bool)
    (h : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) ≠ 0) :
    let need := if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat
    let trunc := (dedupSorted (sortInt64 (c.vals ++ vals))).take need
    let bar := if trunc.length == need then trunc[need - 1]? else none
    top_cutoff_add c vals saw_null want nulls_first =
      ({ vals := trunc, saw_null := c.saw_null || saw_null }, bar) := by
  rw [top_cutoff_add_unfold]
  dsimp only
  generalize hneedU_def : needU64 want nulls_first (c.saw_null || saw_null) = needU
  generalize hneed_def : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) = need
  generalize hmerged_def : dedupSorted (sortInt64 (c.vals ++ vals)) = merged
  rw [hneed_def] at h
  have hneed_toNat : needU.toNat = need := by
    rw [← hneedU_def, ← hneed_def]
    exact needU64_toNat want nulls_first (c.saw_null || saw_null)
  have hne0 : needU ≠ 0 := by
    intro h0
    apply h
    rw [← hneed_toNat, h0]
    rfl
  have hbeq0 : (needU == 0) = false := beq_false_of_ne hne0
  simp only [hbeq0, Bool.false_eq_true, ↓reduceIte]
  have htrunc : listTakeU64 merged needU = merged.take need := by
    simp only [listTakeU64, hneed_toNat]
  rw [htrunc]
  congr 1
  have htrunc_lt : (merged.take need).length < UInt64.size := by
    have hle : (merged.take need).length ≤ need := by
      rw [List.length_take]
      exact Nat.min_le_left _ _
    have hlt : need < UInt64.size := by
      rw [← hneed_toNat]
      exact needU.toBitVec.isLt
    omega
  have hlen_toNat : (listLenU64 (merged.take need)).toNat = (merged.take need).length := by
    simp only [listLenU64]
    exact Nat.mod_eq_of_lt htrunc_lt
  by_cases hlen : (merged.take need).length = need
  · have hlenU : listLenU64 (merged.take need) = needU := by
      apply UInt64.toNat_inj.mp
      rw [hlen_toNat, hneed_toNat, hlen]
    have hbeqU : (listLenU64 (merged.take need) == needU) = true := beq_iff_eq.mpr hlenU
    have hbeqN : ((merged.take need).length == need) = true := beq_iff_eq.mpr hlen
    rw [if_pos hbeqU, if_pos hbeqN]
    have h1_le : (1 : UInt64) ≤ needU := by
      rw [UInt64.le_iff_toNat_le, hneed_toNat]
      change 1 ≤ need
      omega
    have hsub : (needU - 1).toNat = need - 1 := by
      rw [UInt64.toNat_sub_of_le needU 1 h1_le, hneed_toNat]
      rfl
    have hidx : need - 1 < (merged.take need).length := by omega
    rw [listGetU64, hsub, List.getD_eq_getElem?_getD, List.getElem?_eq_getElem hidx]
    rfl
  · have hlenU_ne : listLenU64 (merged.take need) ≠ needU := by
      intro heq
      apply hlen
      have htn := congrArg UInt64.toNat heq
      rw [hlen_toNat, hneed_toNat] at htn
      exact htn
    have hbeqU : (listLenU64 (merged.take need) == needU) = false := beq_false_of_ne hlenU_ne
    have hbeqN : ((merged.take need).length == need) = false := beq_false_of_ne hlen
    rw [if_neg (by rw [hbeqU]; decide), if_neg (by rw [hbeqN]; decide)]

private theorem top_cutoff_add_saw_null (c : TopCutoff) (vals : List Int64)
    (saw_null : Bool) (want : UInt64) (nulls_first : Bool) :
    (top_cutoff_add c vals saw_null want nulls_first).1.saw_null = (c.saw_null || saw_null) := by
  by_cases h0 : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) = 0
  · rw [top_cutoff_add_eq_zero c vals saw_null want nulls_first h0]
  · rw [top_cutoff_add_eq_pos c vals saw_null want nulls_first h0]

/-! ### `top_cutoff_add` and `pass_leading_key` correctness -/

theorem top_cutoff_add_strictlySorted_and_mem (c : TopCutoff) (vals : List Int64)
    (saw_null : Bool) (want : UInt64) (nulls_first : Bool) :
    let (c', _) := top_cutoff_add c vals saw_null want nulls_first
    strictlySorted c'.vals ∧ (∀ x ∈ c'.vals, x ∈ c.vals ∨ x ∈ vals) := by
  by_cases hneed0 : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) = 0
  · rw [top_cutoff_add_eq_zero c vals saw_null want nulls_first hneed0]
    simp [strictlySorted]
  · rw [top_cutoff_add_eq_pos c vals saw_null want nulls_first hneed0]
    dsimp only
    have hmerged_pw : (dedupSorted (sortInt64 (c.vals ++ vals))).Pairwise (· < ·) :=
      dedupSorted_pairwise (sortInt64_pairwise (c.vals ++ vals))
    constructor
    · exact (strictlySorted_iff_pairwise _).mpr (pairwise_take hmerged_pw _)
    · intro x hx
      have hx1 := List.mem_of_mem_take hx
      have hx2 := (dedupSorted_mem _ x).mp hx1
      have hx3 := (sortInt64_mem _ x).mp hx2
      exact List.mem_append.mp hx3

theorem top_cutoff_add_bar_sound (c : TopCutoff) (vals : List Int64)
    (saw_null : Bool) (want : UInt64) (nulls_first : Bool)
    (hwant : 0 < want.toNat)
    (_hsize : c.vals.length + vals.length < UInt64.size) :
    match top_cutoff_add c vals saw_null want nulls_first with
    | (c', some bar) =>
      let need := if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat
      if need = 0 then
        bar = Int64.minValue ∧ c'.saw_null = true ∧ nulls_first = true ∧ want.toNat = 1
      else
        c'.vals.length = need ∧
        (∀ x ∈ c'.vals, x ≤ bar) ∧
        (∀ x ∈ c.vals ++ vals, x < bar → x ∈ c'.vals)
    | (_, none) => True := by
  by_cases hneed0 : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) = 0
  · rw [top_cutoff_add_eq_zero c vals saw_null want nulls_first hneed0]
    dsimp only
    rw [if_pos hneed0]
    cases hnf : nulls_first <;> cases hsaw : (c.saw_null || saw_null)
    · simp [hnf, hsaw] at hneed0; omega
    · simp [hnf, hsaw] at hneed0; omega
    · simp [hnf, hsaw] at hneed0; omega
    · simp only [hnf, hsaw, Bool.and_self, ↓reduceIte] at hneed0
      exact ⟨rfl, rfl, rfl, by omega⟩
  · rw [top_cutoff_add_eq_pos c vals saw_null want nulls_first hneed0]
    dsimp only
    generalize hneed_def : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) = need
    rw [hneed_def] at hneed0
    generalize hmerged_def : dedupSorted (sortInt64 (c.vals ++ vals)) = merged
    have hmerged_pw : merged.Pairwise (· < ·) := by
      rw [← hmerged_def]
      exact dedupSorted_pairwise (sortInt64_pairwise (c.vals ++ vals))
    by_cases hlen : (merged.take need).length = need
    · have hlen_beq : ((merged.take need).length == need) = true := beq_iff_eq.mpr hlen
      have hidx : need - 1 < (merged.take need).length := by omega
      have hget : (merged.take need)[need - 1]? = some (merged.take need)[need - 1] :=
        List.getElem?_eq_getElem hidx
      rw [if_pos hlen_beq, hget]
      dsimp only
      rw [hneed_def, if_neg hneed0]
      have htrunc_pw : (merged.take need).Pairwise (· < ·) := pairwise_take hmerged_pw need
      refine ⟨hlen, ?_, ?_⟩
      · intro x hx
        rcases List.getElem_of_mem hx with ⟨i, hi, rfl⟩
        by_cases hlt : i < need - 1
        · exact int64_le_of_lt (pairwise_lt_getElem htrunc_pw hi hidx hlt)
        · have heq : i = need - 1 := by omega
          subst heq
          exact int64_le_refl _
      · intro x hx hxlt
        have hx_merged : x ∈ merged := by
          rw [← hmerged_def]
          exact (dedupSorted_mem _ x).mpr ((sortInt64_mem _ x).mpr hx)
        rcases List.getElem_of_mem hx_merged with ⟨j, hj, rfl⟩
        have hneed_le : need ≤ merged.length := by
          have : (merged.take need).length = min need merged.length := List.length_take
          omega
        have hbar_eq : (merged.take need)[need - 1] = merged[need - 1]'(by omega) :=
          List.getElem_take
        rw [hbar_eq] at hxlt
        have hj_lt : j < need := by
          by_cases hge : need ≤ j
          · have hlt_idx : need - 1 < j := by omega
            have hbar_lt : merged[need - 1]'(by omega) < merged[j] :=
              pairwise_lt_getElem hmerged_pw (by omega) hj hlt_idx
            exact False.elim (int64_lt_asymm hxlt hbar_lt)
          · omega
        have hj_trunc : j < (merged.take need).length := by omega
        have hmem_elem : (merged.take need)[j] ∈ merged.take need := List.getElem_mem hj_trunc
        have heq_elem : (merged.take need)[j] = merged[j] := List.getElem_take
        rw [← heq_elem]
        exact hmem_elem
    · have hlen_beq : ((merged.take need).length == need) = false := beq_false_of_ne hlen
      rw [if_neg (by rw [hlen_beq]; decide)]
      trivial

private theorem countP_eq_length_of_forall {α : Type} (l : List α) (p : α → Bool)
    (h : ∀ x ∈ l, p x = true) : l.countP p = l.length := by
  induction l with
  | nil => simp
  | cons x xs ih =>
    have hx : p x = true := h x (List.mem_cons_self ..)
    have hxs : ∀ y ∈ xs, p y = true := fun y hy => h y (List.mem_cons_of_mem x hy)
    simp [hx, ih hxs]

theorem pass_leading_key_no_false_negatives
    (c : TopCutoff) (vals : List Int64) (saw_null : Bool) (want : UInt64)
    (nulls_first desc : Bool) (bar : Int64) (c' : TopCutoff)
    (hwant : 0 < want.toNat)
    (hsize : c.vals.length + vals.length < UInt64.size)
    (hadd : top_cutoff_add c vals saw_null want nulls_first = (c', some bar))
    (k : Option Int64)
    (hwin : match k with
      | none => nulls_first = true
      | some x =>
        let smallerCount := (dedupSorted (sortInt64 (c.vals ++ vals))).countP
          (fun p => decide (p < place_of x desc))
        let nullBefore := if nulls_first && c'.saw_null then 1 else 0
        smallerCount + nullBefore < want.toNat) :
    pass_leading_key k desc nulls_first bar = true := by
  cases k with
  | none =>
    simp only [pass_leading_key]
    exact hwin
  | some x =>
    simp only [pass_leading_key]
    have hsound := top_cutoff_add_bar_sound c vals saw_null want nulls_first hwant hsize
    rw [hadd] at hsound
    dsimp only at hsound hwin
    have hsaw_eq : c'.saw_null = (c.saw_null || saw_null) := by
      have h := top_cutoff_add_saw_null c vals saw_null want nulls_first
      rw [hadd] at h
      exact h
    by_cases hneed0 : (if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat) = 0
    · rw [if_pos hneed0] at hsound
      rcases hsound with ⟨_, hsaw, hnf, hwant1⟩
      rw [hnf, hsaw] at hwin
      simp only [Bool.and_self, ↓reduceIte] at hwin
      omega
    · rw [if_neg hneed0] at hsound
      rcases hsound with ⟨hlen, hle_bar, _⟩
      have hneed0' : (if nulls_first && (c.saw_null || saw_null) then want.toNat - 1 else want.toNat) ≠ 0 := by
        rw [← hsaw_eq]
        exact hneed0
      have hc'_vals : c'.vals =
          (dedupSorted (sortInt64 (c.vals ++ vals))).take
            (if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat) := by
        have hpos := top_cutoff_add_eq_pos c vals saw_null want nulls_first hneed0'
        dsimp only at hpos
        rw [hpos] at hadd
        have hfst := congrArg Prod.fst hadd
        dsimp only at hfst
        rw [← hfst]
      have hsmaller_lt_need :
          (dedupSorted (sortInt64 (c.vals ++ vals))).countP
            (fun p => decide (p < place_of x desc)) <
          (if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat) := by
        cases hnb : (nulls_first && c'.saw_null)
        · simp only [hnb, Bool.false_eq_true, ↓reduceIte] at hwin ⊢
          omega
        · simp only [hnb, ↓reduceIte] at hwin ⊢
          omega
      have hpx_le : place_of x desc ≤ bar := by
        by_cases hle : place_of x desc ≤ bar
        · exact hle
        · exfalso
          have hbar_lt : bar < place_of x desc := int64_lt_of_not_le hle
          have hall_lt : ∀ p ∈ c'.vals, decide (p < place_of x desc) = true := by
            intro p hp
            exact decide_eq_true (int64_lt_of_le_of_lt (hle_bar p hp) hbar_lt)
          have hcount_take :
              c'.vals.countP (fun p => decide (p < place_of x desc)) =
                (if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat) := by
            rw [countP_eq_length_of_forall c'.vals _ hall_lt, hlen]
          have hsplit :
              dedupSorted (sortInt64 (c.vals ++ vals)) =
                c'.vals ++ (dedupSorted (sortInt64 (c.vals ++ vals))).drop
                  (if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat) := by
            rw [hc'_vals, List.take_append_drop]
          have hcount_ge :
              (if nulls_first && c'.saw_null then want.toNat - 1 else want.toNat) ≤
                (dedupSorted (sortInt64 (c.vals ++ vals))).countP
                  (fun p => decide (p < place_of x desc)) := by
            rw [hsplit, List.countP_append, hcount_take]
            omega
          omega
      exact decide_eq_true hpx_le

theorem topKeyFullSpec_holds : TopKeyFullSpec := by
  refine ⟨place_of_asc_lt, place_of_desc_lt, place_of_eq_iff, ⟨rfl, rfl⟩,
    top_cutoff_add_strictlySorted_and_mem, top_cutoff_add_bar_sound, ?_⟩
  intro c vals saw_null want nulls_first desc bar c' hwant hsize hadd k hwin
  exact pass_leading_key_no_false_negatives c vals saw_null want nulls_first desc bar c'
    hwant hsize hadd k hwin

def solution : ProofContract.ExpectedSolution where
  hyp := ProofContract.expectedHyp
  sound := fun _ _ => topKeyFullSpec_holds

end IcebloodVerify.Compiled.TopKey
