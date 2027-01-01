import Proofs.JobLight.Filter

/- Lists as bags: nested loops in another order, and joins after semi-joins. -/
namespace JobLight
open Blood

theorem flatMap_congr_perm {α β : Type} (xs : List α) {f g : α → List β} (h : ∀ x ∈ xs, (f x).Perm (g x)) :
    (xs.flatMap f).Perm (xs.flatMap g) := List.Perm.flatMap_left xs h

/-- Two nested loops in either order give the same bag. -/
theorem flatMap_swap {α β γ : Type} (xs : List α) (ys : List β) (f : α → β → List γ) :
    (xs.flatMap fun x => ys.flatMap fun y => f x y).Perm (ys.flatMap fun y => xs.flatMap fun x => f x y) := by
  rw [← Multiset.coe_eq_coe]
  simp only [← Multiset.coe_bind]
  exact Multiset.bind_bind _ _

/-- The third of three nested loops can be the outermost. -/
theorem flatMap_third {α β γ δ : Type} (xs : List α) (ys : List β) (zs : List γ) (f : α → β → γ → List δ) :
    (xs.flatMap fun x => ys.flatMap fun y => zs.flatMap fun z => f x y z).Perm
      (zs.flatMap fun z => xs.flatMap fun x => ys.flatMap fun y => f x y z) :=
  (flatMap_congr_perm xs fun x _ => flatMap_swap ys zs (f x)).trans (flatMap_swap xs zs _)

/-- The fourth of four nested loops can be the outermost. -/
theorem flatMap_fourth {α β γ δ ε : Type} (ws : List α) (xs : List β) (ys : List γ) (zs : List δ) (f : α → β → γ → δ → List ε) :
    (ws.flatMap fun w => xs.flatMap fun x => ys.flatMap fun y => zs.flatMap fun z => f w x y z).Perm
      (zs.flatMap fun z => ws.flatMap fun w => xs.flatMap fun x => ys.flatMap fun y => f w x y z) :=
  (flatMap_congr_perm ws fun w _ => flatMap_third xs ys zs (f w)).trans (flatMap_swap ws zs _)

/-- A loop over bags that are the same, with bodies that are the same. -/
theorem flatMap_perm {α β : Type} {xs ys : List α} (h : xs.Perm ys) {f g : α → List β} (hf : ∀ x, (f x).Perm (g x)) :
    (xs.flatMap f).Perm (ys.flatMap g) :=
  (h.flatMap_right f).trans (flatMap_congr_perm ys fun x _ => hf x)

/-- A loop whose body gives nothing where `p` is false is a loop over the rows with `p`. -/
theorem flatMap_guard {α β : Type} (xs : List α) (p : α → Bool) {f g : α → List β} (yes : ∀ x, p x = true → f x = g x)
    (no : ∀ x, p x = false → f x = []) : xs.flatMap f = (xs.filter p).flatMap g := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    rw [List.flatMap_cons, List.filter_cons, ih]
    cases h : p x
    · simp [no x h]
    · simp [yes x h]

theorem filter_map_eq {α β : Type} (xs : List α) (p : α → Bool) (g : α → β) :
    (xs.filter p).map g = xs.flatMap fun x => if p x then [g x] else [] := by
  rw [flatMap_guard xs p (g := fun x => [g x]) (fun x h => by simp [h]) (fun x h => by simp [h])]
  exact List.map_eq_flatMap

/-- The rows of a movie. -/
def of (xs : List S7) (m : Int32) : List S7 := xs.filter (·.movie == m)

/-- The rows of one kind, without it. -/
def ofKind (xs : List S8) (kind : Int32) : List S7 := (xs.filter (·.kind == kind)).map plain

/-- The rows whose movie occurs in `ys`. -/
def semi (xs ys : List S7) : List S7 := xs.filter fun x => occurs ys x.movie

theorem of_eq_nil {xs : List S7} {m : Int32} (h : occurs xs m = false) : of xs m = [] := by
  by_contra c
  rw [← Bool.not_eq_true, occurs_iff] at h
  exact h c

theorem of_semi (xs ys : List S7) (m : Int32) : of (semi xs ys) m = if occurs ys m then of xs m else [] := by
  rw [of, semi, List.filter_filter]
  split
  · rename_i h
    refine List.filter_congr fun x _ => ?_
    by_cases same : x.movie = m <;> simp [same, h]
  · rename_i h
    refine List.filter_eq_nil_iff.mpr fun x _ => ?_
    by_cases same : x.movie = m <;> simp [same, h]

theorem occurs_semi (xs ys : List S7) (m : Int32) : occurs (semi xs ys) m = (occurs xs m && occurs ys m) := by
  have e := of_semi xs ys m
  rw [Bool.eq_iff_iff, occurs_iff, Bool.and_eq_true, occurs_iff (xs := xs)]
  rw [of, of] at e
  rw [e]
  split <;> simp_all

theorem ofKind_semi (xs : List S8) (kind : Int32) (ys : List S7) :
    (xs.filter fun x => x.kind == kind && occurs ys x.movie).map plain = semi (ofKind xs kind) ys := by
  rw [semi, ofKind, List.filter_map, List.filter_filter]
  congr 1
  exact List.filter_congr fun x _ => Bool.and_comm _ _

/-- A loop over the rows of one kind and movie. -/
theorem flatMap_ofKind {β : Type} (xs : List S8) (kind m : Int32) (f : S7 → List β) :
    (of (ofKind xs kind) m).flatMap f = (xs.filter fun x => x.kind == kind && x.movie == m).flatMap fun x => f (plain x) := by
  rw [of, ofKind, List.filter_map, List.filter_filter, List.flatMap_map]
  congr 1
  exact List.filter_congr fun x _ => Bool.and_comm _ _

theorem of_filter (xs : List S7) (p : S7 → Bool) (m : Int32) : of (xs.filter p) m = xs.filter fun x => x.movie == m && p x := by
  rw [of, List.filter_filter]

theorem ofKind_length (xs : List S8) (kind : Int32) : (ofKind xs kind).length ≤ xs.length := by
  rw [ofKind, List.length_map]; exact List.length_filter_le _ _

theorem semi_length (xs ys : List S7) : (semi xs ys).length ≤ xs.length := List.length_filter_le _ _

end JobLight
