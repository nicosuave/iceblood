/-
  Machine-checked proof of `TextSpanFullSpec` for AST-compiled `Compiled/TextSpan`
  (`pkg/tabular/{shape,types}.blood`, `pkg/engine/{span,text_span}.blood`).
-/

import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.TextSpan.Generated
import IcebloodVerify.Compiled.TextSpan.Spec
import IcebloodVerify.Compiled.TextSpan.Contract

namespace IcebloodVerify.Compiled.TextSpan

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.TextSpan.Generated
open IcebloodVerify.Compiled.TextSpan.Spec

/-! ### Lexicographic byte-slice order lemmas -/

private theorem uint8_eq_of_not_lt_not_gt {x y : UInt8}
    (h1 : ¬(x < y)) (h2 : ¬(x > y)) : x = y := by
  have h1' : ¬(x.toNat < y.toNat) := fun h => h1 (UInt8.lt_iff_toNat_lt.mpr h)
  have h2' : ¬(y.toNat < x.toNat) := fun h => h2 (UInt8.lt_iff_toNat_lt.mpr h)
  exact UInt8.toNat_inj.mp (by omega)

private theorem sliceLe_nil (a : List UInt8) : sliceLe [] a := by
  cases a <;> simp [sliceLe, sliceCmp]

private theorem not_sliceLt_nil (a : List UInt8) : ¬sliceLt a [] := by
  cases a <;> simp [sliceLt, sliceCmp]

private theorem sliceLe_iff_lt_or_eq (a b : List UInt8) :
    sliceLe a b ↔ sliceLt a b ∨ a = b := by
  unfold sliceLe sliceLt
  rw [← sliceCmp_eq_iff a b]
  cases sliceCmp a b <;> simp

private theorem not_sliceLt_iff_sliceLe (a b : List UInt8) :
    ¬sliceLt a b ↔ sliceLe b a := by
  unfold sliceLt sliceLe
  rw [sliceCmp_antisymm a b]

private theorem sliceLt_irrefl (a : List UInt8) : ¬sliceLt a a := by
  simp [sliceLt, sliceCmp_refl]

private theorem sliceLt_of_lt_of_le {a b c : List UInt8}
    (hab : sliceLt a b) (hbc : sliceLe b c) : sliceLt a c := by
  rcases (sliceLe_iff_lt_or_eq b c).mp hbc with hlt | rfl
  · exact sliceCmp_trans hab hlt
  · exact hab

private theorem sliceLe_trans {a b c : List UInt8}
    (hab : sliceLe a b) (hbc : sliceLe b c) : sliceLe a c := by
  rcases (sliceLe_iff_lt_or_eq a b).mp hab with hlt | rfl
  · exact (sliceLe_iff_lt_or_eq a c).mpr (Or.inl (sliceLt_of_lt_of_le hlt hbc))
  · exact hbc

private theorem sliceCmp_beq_less_iff (a b : List UInt8) :
    (sliceCmp a b == Ordering.Less) = true ↔ sliceLt a b := by
  simp [sliceLt]

private theorem sliceCmp_bne_less_iff (a b : List UInt8) :
    (sliceCmp a b != Ordering.Less) = true ↔ sliceLe b a := by
  rw [← not_sliceLt_iff_sliceLe a b]
  simp [sliceLt]

/-! ### Part 1: `NO_TEXT` is empty -/

theorem no_text_empty (s : List UInt8) : ¬inRange NO_TEXT s := by
  intro h
  exact not_sliceLt_nil s h.2

/-! ### Part 2: `followed` is the immediate lexicographic successor -/

theorem followed_spec (b s : List UInt8) : sliceLt s (followed b) ↔ sliceLe s b := by
  induction b generalizing s with
  | nil =>
    cases s with
    | nil =>
      simp [followed, sliceLt, sliceLe, sliceCmp]
    | cons a as =>
      simp only [followed, List.nil_append, sliceLt, sliceLe, sliceCmp]
      have hnotlt : ¬(a < (0 : UInt8)) := by
        intro h
        have hnat := UInt8.lt_iff_toNat_lt.mp h
        simp at hnat
      by_cases hgt : a > (0 : UInt8)
      · simp [hnotlt, hgt]
      · simp only [hnotlt, hgt, ↓reduceIte, ne_eq, not_true_eq_false, iff_false]
        exact not_sliceLt_nil as
  | cons x xs ih =>
    cases s with
    | nil =>
      simp [followed, sliceLt, sliceLe, sliceCmp]
    | cons y ys =>
      simp only [followed, List.cons_append, sliceLt, sliceLe, sliceCmp]
      by_cases hlt : y < x
      · simp [hlt]
      · by_cases hgt : y > x
        · simp [hlt, hgt]
        · simp only [hlt, hgt, ↓reduceIte]
          exact ih ys

/-! ### Part 3 & 4: `past` and `starting` -/

/-- Recursive reference specification for incrementing the last byte of a slice. -/
private def incLast : List UInt8 → Option (List UInt8)
  | [] => none
  | [x] => if x == 255 then none else some [x + 1]
  | x :: y :: rest => (incLast (y :: rest)).map (x :: ·)

private theorem incLast_eq_set (b : List UInt8) (hne : b ≠ []) :
    incLast b =
      let last := b.getD (b.length - 1) default
      if last == 255 then none else some (b.set (b.length - 1) (last + 1)) := by
  induction b with
  | nil => contradiction
  | cons x xs ih =>
    cases xs with
    | nil =>
      simp [incLast]
    | cons y ys =>
      have hne' : y :: ys ≠ [] := List.cons_ne_nil y ys
      have hih := ih hne'
      simp only [incLast, hih]
      have hlen : (x :: y :: ys).length - 1 = (y :: ys).length - 1 + 1 := by simp
      rw [hlen]
      simp only [List.getD_cons_succ, List.set_cons_succ]
      split <;> rfl

private theorem listLenU64_toNat {α : Type} (xs : List α) (h : xs.length < UInt64.size) :
    (listLenU64 xs).toNat = xs.length := by
  unfold listLenU64
  rw [UInt64.toNat_ofNat']
  exact Nat.mod_eq_of_lt h

private theorem past_eq_incLast (b : List UInt8) (hlen : b.length < UInt64.size) :
    past b = incLast b := by
  cases b with
  | nil =>
    simp [past, incLast, listLenU64]
  | cons x xs =>
    have hpos : 0 < (x :: xs).length := Nat.succ_pos _
    have hlen_nat : (listLenU64 (x :: xs)).toNat = (x :: xs).length :=
      listLenU64_toNat (x :: xs) hlen
    have hne0 : (listLenU64 (x :: xs) == 0) = false := by
      rw [beq_eq_false_iff_ne]
      intro h
      have h0 : (listLenU64 (x :: xs)).toNat = 0 := by rw [h]; rfl
      omega
    have hsub : (listLenU64 (x :: xs) - 1).toNat = (x :: xs).length - 1 := by
      rw [UInt64.toNat_sub_of_le]
      · rw [hlen_nat]; rfl
      · rw [UInt64.le_iff_toNat_le, hlen_nat]
        change 1 ≤ (x :: xs).length
        omega
    rw [incLast_eq_set (x :: xs) (List.cons_ne_nil x xs)]
    unfold past
    simp only [hne0, Bool.false_eq_true, ↓reduceIte, listGetU64, listSetU64, hsub]

private theorem sliceLe_append_right (b rest : List UInt8) : sliceLe b (b ++ rest) := by
  induction b with
  | nil => exact sliceLe_nil rest
  | cons x xs ih =>
    simp only [List.cons_append, sliceLe, sliceCmp]
    have h1 : ¬(x < x) := Nat.lt_irrefl _
    simp [h1]
    exact ih

private theorem uint8_lt_succ_of_ne_255 {x : UInt8} (h : x ≠ 255) : x < x + 1 := by
  rw [UInt8.lt_iff_toNat_lt, UInt8.toNat_add]
  have hlt : x.toNat < 256 := x.toNat_lt
  have hne : x.toNat ≠ 255 := by
    intro heq
    apply h
    exact UInt8.toNat_inj.mp heq
  change x.toNat < (x.toNat + 1) % 256
  omega

private theorem sliceLt_incLast_append {b e : List UInt8}
    (h : incLast b = some e) (rest : List UInt8) : sliceLt (b ++ rest) e := by
  induction b generalizing e with
  | nil => simp [incLast] at h
  | cons x xs ih =>
    cases xs with
    | nil =>
      simp only [incLast] at h
      by_cases h255 : x == (255 : UInt8)
      · simp [h255] at h
      · simp only [h255, Bool.false_eq_true, ↓reduceIte, Option.some.injEq] at h
        subst h
        have hne : x ≠ 255 := by simpa using h255
        have hlt : x < x + 1 := uint8_lt_succ_of_ne_255 hne
        simp [sliceLt, sliceCmp, hlt]
    | cons y ys =>
      simp only [incLast, Option.map_eq_some_iff] at h
      rcases h with ⟨e', he', rfl⟩
      simp only [List.cons_append, sliceLt, sliceCmp]
      have h1 : ¬(x < x) := Nat.lt_irrefl _
      simp [h1]
      exact ih he'

theorem past_covers_prefix (b rest : List UInt8) (hlen : b.length < UInt64.size) :
    inRange { lo := b, «end» := past b } (b ++ rest) := by
  unfold inRange
  refine ⟨sliceLe_append_right b rest, ?_⟩
  rw [past_eq_incLast b hlen]
  cases hp : incLast b with
  | none => trivial
  | some e => exact sliceLt_incLast_append hp rest

private theorem prefix_of_inRange_incLast {b e s : List UInt8}
    (h : incLast b = some e) (hle : sliceLe b s) (hlt : sliceLt s e) :
    ∃ rest, s = b ++ rest := by
  induction b generalizing e s with
  | nil => simp [incLast] at h
  | cons x xs ih =>
    cases xs with
    | nil =>
      simp only [incLast] at h
      by_cases h255 : x == (255 : UInt8)
      · simp [h255] at h
      · simp only [h255, Bool.false_eq_true, ↓reduceIte, Option.some.injEq] at h
        subst h
        have hne : x ≠ 255 := by simpa using h255
        cases s with
        | nil => simp [sliceLe, sliceCmp] at hle
        | cons y ys =>
          have hxy : x.toNat ≤ y.toNat := by
            simp only [sliceLe, sliceCmp] at hle
            by_cases h1 : x < y
            · exact Nat.le_of_lt (UInt8.lt_iff_toNat_lt.mp h1)
            · by_cases h2 : x > y
              · simp [h1, h2] at hle
              · have heq := uint8_eq_of_not_lt_not_gt h1 h2
                rw [heq]; exact Nat.le_refl _
          have hyx1 : y.toNat < (x + 1).toNat := by
            simp only [sliceLt, sliceCmp] at hlt
            by_cases h1 : y < x + 1
            · exact UInt8.lt_iff_toNat_lt.mp h1
            · by_cases h2 : y > x + 1
              · simp [h1, h2] at hlt
              · simp only [h1, h2, ↓reduceIte] at hlt
                exact absurd hlt (not_sliceLt_nil ys)
          have hsucc : (x + 1).toNat = x.toNat + 1 := by
            rw [UInt8.toNat_add]
            have hxlt : x.toNat < 256 := x.toNat_lt
            have hxne : x.toNat ≠ 255 := fun heq => hne (UInt8.toNat_inj.mp heq)
            change (x.toNat + 1) % 256 = x.toNat + 1
            omega
          have hy_eq : y = x := UInt8.toNat_inj.mp (by omega)
          exact ⟨ys, by simp [hy_eq]⟩
    | cons y ys =>
      simp only [incLast, Option.map_eq_some_iff] at h
      rcases h with ⟨e', he', rfl⟩
      cases s with
      | nil => simp [sliceLe, sliceCmp] at hle
      | cons z zs =>
        have hxz : x.toNat ≤ z.toNat := by
          simp only [sliceLe, sliceCmp] at hle
          by_cases h1 : x < z
          · exact Nat.le_of_lt (UInt8.lt_iff_toNat_lt.mp h1)
          · by_cases h2 : x > z
            · simp [h1, h2] at hle
            · have heq := uint8_eq_of_not_lt_not_gt h1 h2
              rw [heq]; exact Nat.le_refl _
        have hzx : z.toNat ≤ x.toNat := by
          simp only [sliceLt, sliceCmp] at hlt
          by_cases h1 : z < x
          · exact Nat.le_of_lt (UInt8.lt_iff_toNat_lt.mp h1)
          · by_cases h2 : z > x
            · simp [h1, h2] at hlt
            · have heq := uint8_eq_of_not_lt_not_gt h1 h2
              rw [heq]; exact Nat.le_refl _
        have hzeq : z = x := UInt8.toNat_inj.mp (by omega)
        subst hzeq
        have h1 : ¬(z < z) := Nat.lt_irrefl _
        simp only [sliceLe, sliceCmp, h1, ↓reduceIte] at hle
        simp only [sliceLt, sliceCmp, h1, ↓reduceIte] at hlt
        rcases ih he' hle hlt with ⟨rest, rfl⟩
        exact ⟨rest, rfl⟩

theorem past_exact_of_some (b e s : List UInt8) (hlen : b.length < UInt64.size)
    (hp : past b = some e) :
    inRange { lo := b, «end» := some e } s ↔ ∃ rest, s = b ++ rest := by
  constructor
  · intro hin
    rw [past_eq_incLast b hlen] at hp
    exact prefix_of_inRange_incLast hp hin.1 hin.2
  · rintro ⟨rest, rfl⟩
    have hcov := past_covers_prefix b rest hlen
    rw [hp] at hcov
    exact hcov

theorem starting_covers_prefix (str : String) (rest : List UInt8)
    (hlen : (bytes_of str).length < UInt64.size) :
    inRange (starting str) (bytes_of str ++ rest) :=
  past_covers_prefix (bytes_of str) rest hlen

/-! ### Part 5 & 6: `within_both` soundness and exactness -/

private theorem inRanges_append (a b : List TextRange) (s : List UInt8) :
    inRanges (a ++ b) s ↔ inRanges a s ∨ inRanges b s := by
  unfold inRanges
  simp only [List.mem_append]
  constructor
  · rintro ⟨r, ha | hb, hrs⟩
    · exact Or.inl ⟨r, ha, hrs⟩
    · exact Or.inr ⟨r, hb, hrs⟩
  · rintro (⟨r, ha, hrs⟩ | ⟨r, hb, hrs⟩)
    · exact ⟨r, Or.inl ha, hrs⟩
    · exact ⟨r, Or.inr hb, hrs⟩

private theorem inRanges_post_no_text (out : List TextRange) (s : List UInt8) :
    inRanges (if (listLenU64 out == 0) then out ++ [NO_TEXT] else out) s ↔ inRanges out s := by
  by_cases h : (listLenU64 out == 0) = true
  · simp only [h, ↓reduceIte, inRanges_append]
    constructor
    · rintro (hout | ⟨r, hr, hrs⟩)
      · exact hout
      · simp only [List.mem_singleton] at hr
        subst hr
        exact absurd hrs (no_text_empty s)
    · exact Or.inl
  · simp [h]

private theorem inRanges_foldl_iff {β : Type} (ys : List β)
    (f : List TextRange → β → List TextRange) (P : β → Prop) (s : List UInt8)
    (hstep : ∀ acc y, inRanges (f acc y) s ↔ inRanges acc s ∨ P y) :
    ∀ acc, inRanges (ys.foldl f acc) s ↔ inRanges acc s ∨ ∃ y ∈ ys, P y := by
  induction ys with
  | nil =>
    intro acc
    simp
  | cons y ys ih =>
    intro acc
    simp only [List.foldl_cons, ih, hstep, List.mem_cons]
    constructor
    · rintro ((hacc | hy) | ⟨y', hy', hp⟩)
      · exact Or.inl hacc
      · exact Or.inr ⟨y, Or.inl rfl, hy⟩
      · exact Or.inr ⟨y', Or.inr hy', hp⟩
    · rintro (hacc | ⟨y', rfl | hy', hp⟩)
      · exact Or.inl (Or.inl hacc)
      · exact Or.inl (Or.inr hp)
      · exact Or.inr ⟨y', hy', hp⟩

private def withinStep (x : TextRange) (out : List TextRange) (y : TextRange) : List TextRange :=
  let lo : List UInt8 :=
    if ((sliceCmp x.lo y.lo) == Ordering.Less) then y.lo else x.lo
  let «end» : Option (List UInt8) :=
    match (x.«end», y.«end») with
    | (some p, some q) => some (if ((sliceCmp p q) == Ordering.Less) then p else q)
    | (some p, none) => some p
    | (none, some p) => some p
    | _ => none
  match «end» with
  | some e =>
    if ((sliceCmp lo e) != Ordering.Less) then
      out
    else
      out ++ [{ lo := lo, «end» := «end», shape :=
        match x.shape with
        | some s => some s
        | _ => y.shape }]
  | _ =>
    out ++ [{ lo := lo, «end» := «end», shape :=
      match x.shape with
      | some s => some s
      | _ => y.shape }]

private theorem withinStep_finalize (lo : List UInt8) (endOpt : Option (List UInt8))
    (sh : Option TextShape) (acc : List TextRange) (s : List UInt8) :
    inRanges
      (match endOpt with
       | some e =>
         if (sliceCmp lo e != Ordering.Less) then acc
         else acc ++ [{ lo := lo, «end» := endOpt, shape := sh }]
       | _ =>
         acc ++ [{ lo := lo, «end» := endOpt, shape := sh }]) s ↔
    inRanges acc s ∨ (sliceLe lo s ∧ match endOpt with | none => True | some e => sliceLt s e) := by
  cases endOpt with
  | none =>
    rw [inRanges_append]
    simp [inRanges, inRange]
  | some e =>
    by_cases hne : sliceCmp lo e != Ordering.Less
    · simp only [hne, ↓reduceIte]
      constructor
      · exact Or.inl
      · rintro (hacc | ⟨hlos, hse⟩)
        · exact hacc
        · have helo : sliceLe e lo := (sliceCmp_bne_less_iff lo e).mp hne
          have hss : sliceLt s s := sliceLt_of_lt_of_le hse (sliceLe_trans helo hlos)
          exact absurd hss (sliceLt_irrefl s)
    · simp only [hne, Bool.false_eq_true, ↓reduceIte]
      rw [inRanges_append]
      simp [inRanges, inRange]

private theorem inRanges_withinStep_iff (x y : TextRange) (acc : List TextRange) (s : List UInt8) :
    inRanges (withinStep x acc y) s ↔ inRanges acc s ∨ (inRange x s ∧ inRange y s) := by
  unfold withinStep
  let lo := if (sliceCmp x.lo y.lo == Ordering.Less) then y.lo else x.lo
  let endOpt : Option (List UInt8) :=
    match (x.«end», y.«end») with
    | (some p, some q) => some (if (sliceCmp p q == Ordering.Less) then p else q)
    | (some p, none) => some p
    | (none, some p) => some p
    | _ => none
  let sh : Option TextShape :=
    match x.shape with
    | some s => some s
    | _ => y.shape
  have hlo : sliceLe lo s ↔ (sliceLe x.lo s ∧ sliceLe y.lo s) := by
    dsimp only [lo]
    by_cases hcmp : sliceCmp x.lo y.lo == Ordering.Less
    · simp only [hcmp, ↓reduceIte]
      have hlt : sliceLt x.lo y.lo := (sliceCmp_beq_less_iff x.lo y.lo).mp hcmp
      constructor
      · intro hys
        exact ⟨sliceLe_trans ((sliceLe_iff_lt_or_eq x.lo y.lo).mpr (Or.inl hlt)) hys, hys⟩
      · exact fun h => h.2
    · simp only [hcmp, Bool.false_eq_true, ↓reduceIte]
      have hle : sliceLe y.lo x.lo := by
        apply (not_sliceLt_iff_sliceLe x.lo y.lo).mp
        intro hlt
        exact hcmp ((sliceCmp_beq_less_iff x.lo y.lo).mpr hlt)
      constructor
      · intro hxs
        exact ⟨hxs, sliceLe_trans hle hxs⟩
      · exact fun h => h.1
  have hend : (match endOpt with | none => True | some e => sliceLt s e) ↔
      ((match x.«end» with | none => True | some e => sliceLt s e) ∧
       (match y.«end» with | none => True | some e => sliceLt s e)) := by
    dsimp only [endOpt]
    cases hx : x.«end» with
    | none =>
      cases hy : y.«end» <;> simp
    | some p =>
      cases hy : y.«end» with
      | none => simp
      | some q =>
        by_cases hcmp : sliceCmp p q == Ordering.Less
        · simp only [hcmp, ↓reduceIte]
          have hlt : sliceLt p q := (sliceCmp_beq_less_iff p q).mp hcmp
          constructor
          · intro hsp
            exact ⟨hsp, sliceCmp_trans hsp hlt⟩
          · exact fun h => h.1
        · simp only [hcmp, Bool.false_eq_true, ↓reduceIte]
          have hle : sliceLe q p := by
            apply (not_sliceLt_iff_sliceLe p q).mp
            intro hlt
            exact hcmp ((sliceCmp_beq_less_iff p q).mpr hlt)
          constructor
          · intro hsq
            exact ⟨sliceLt_of_lt_of_le hsq hle, hsq⟩
          · exact fun h => h.2
  refine (withinStep_finalize lo endOpt sh acc s).trans ?_
  constructor
  · rintro (hacc | ⟨hl, he⟩)
    · exact Or.inl hacc
    · have hl' := hlo.mp hl
      have he' := hend.mp he
      exact Or.inr ⟨⟨hl'.1, he'.1⟩, ⟨hl'.2, he'.2⟩⟩
  · rintro (hacc | ⟨hx, hy⟩)
    · exact Or.inl hacc
    · exact Or.inr ⟨hlo.mpr ⟨hx.1, hy.1⟩, hend.mpr ⟨hx.2, hy.2⟩⟩

private theorem within_both_fold_iff (a b : List TextRange) (s : List UInt8) :
    inRanges (a.foldl (fun out x => b.foldl (withinStep x) out) []) s ↔
      (inRanges a s ∧ inRanges b s) := by
  have houter : ∀ acc,
      inRanges (a.foldl (fun out x => b.foldl (withinStep x) out) acc) s ↔
        inRanges acc s ∨ ∃ x ∈ a, inRange x s ∧ inRanges b s := by
    apply inRanges_foldl_iff a (fun out x => b.foldl (withinStep x) out)
      (fun x => inRange x s ∧ inRanges b s) s
    intro acc x
    rw [inRanges_foldl_iff b (withinStep x) (fun y => inRange x s ∧ inRange y s) s
      (fun acc' y => inRanges_withinStep_iff x y acc' s) acc]
    constructor
    · rintro (hacc | ⟨y, hy, hx, hys⟩)
      · exact Or.inl hacc
      · exact Or.inr ⟨hx, ⟨y, hy, hys⟩⟩
    · rintro (hacc | ⟨hx, ⟨y, hy, hys⟩⟩)
      · exact Or.inl hacc
      · exact Or.inr ⟨y, hy, hx, hys⟩
  rw [houter []]
  have hnil : ¬inRanges [] s := by simp [inRanges]
  simp only [hnil, false_or]
  constructor
  · rintro ⟨x, hxa, hxs, hbs⟩
    exact ⟨⟨x, hxa, hxs⟩, hbs⟩
  · rintro ⟨⟨x, hxa, hxs⟩, hbs⟩
    exact ⟨x, hxa, hxs, hbs⟩

private theorem within_both_else_iff (a b : List TextRange) (s : List UInt8) :
    let out := a.foldl (fun out x => b.foldl (withinStep x) out) []
    inRanges (if (listLenU64 out == 0) then out ++ [NO_TEXT] else out) s ↔
      (inRanges a s ∧ inRanges b s) := by
  intro out
  rw [inRanges_post_no_text out s]
  exact within_both_fold_iff a b s

theorem within_both_sound (a b : List TextRange) (s : List UInt8)
    (_ha_len : a.length < UInt64.size) (_hb_len : b.length < UInt64.size)
    (_hmul_len : a.length * b.length < UInt64.size)
    (ha : inRanges a s) (hb : inRanges b s) :
    inRanges (within_both a b) s := by
  unfold within_both
  by_cases hcap : listLenU64 a * listLenU64 b > MAX_LISTED
  · simp only [hcap, ↓reduceIte]
    split <;> assumption
  · simp only [hcap, ↓reduceIte]
    exact (within_both_else_iff a b s).mpr ⟨ha, hb⟩

private theorem not_gt_max_listed_of_mul_le (a b : List TextRange)
    (hmul : a.length * b.length ≤ MAX_LISTED.toNat) :
    ¬(listLenU64 a * listLenU64 b > MAX_LISTED) := by
  rcases Nat.eq_zero_or_pos a.length with ha0 | hapos
  · have ha : listLenU64 a = 0 := by
      unfold listLenU64
      rw [ha0]
      rfl
    rw [ha, UInt64.zero_mul]
    decide
  · rcases Nat.eq_zero_or_pos b.length with hb0 | hbpos
    · have hb : listLenU64 b = 0 := by
        unfold listLenU64
        rw [hb0]
        rfl
      rw [hb, UInt64.mul_zero]
      decide
    · have hmax : MAX_LISTED.toNat = 128 := by decide
      have ha_le : a.length ≤ 128 := by
        have h1 : a.length * 1 ≤ a.length * b.length := Nat.mul_le_mul_left a.length hbpos
        omega
      have hb_le : b.length ≤ 128 := by
        have h1 : 1 * b.length ≤ a.length * b.length := Nat.mul_le_mul_right b.length hapos
        omega
      have hsize : 128 < UInt64.size := by decide
      have ha_nat : (listLenU64 a).toNat = a.length :=
        listLenU64_toNat a (by omega)
      have hb_nat : (listLenU64 b).toNat = b.length :=
        listLenU64_toNat b (by omega)
      intro hgt
      have hgt_nat : MAX_LISTED.toNat < (listLenU64 a * listLenU64 b).toNat :=
        UInt64.lt_iff_toNat_lt.mp hgt
      rw [UInt64.toNat_mul, ha_nat, hb_nat, Nat.mod_eq_of_lt (by omega)] at hgt_nat
      omega

theorem within_both_exact (a b : List TextRange) (s : List UInt8)
    (hmul : a.length * b.length ≤ MAX_LISTED.toNat) :
    inRanges (within_both a b) s ↔ (inRanges a s ∧ inRanges b s) := by
  unfold within_both
  have hncap : ¬(listLenU64 a * listLenU64 b > MAX_LISTED) :=
    not_gt_max_listed_of_mul_le a b hmul
  simp only [hncap, ↓reduceIte]
  exact within_both_else_iff a b s

/-! ### Top-level verification contract -/

theorem textSpanFullSpec_proved : TextSpanFullSpec :=
  ⟨no_text_empty,
   followed_spec,
   past_covers_prefix,
   past_exact_of_some,
   starting_covers_prefix,
   within_both_sound,
   within_both_exact⟩

def solution : ProofContract.ExpectedSolution :=
  { hyp := ProofContract.expectedHyp
    sound := fun _ _ => textSpanFullSpec_proved }

end IcebloodVerify.Compiled.TextSpan
