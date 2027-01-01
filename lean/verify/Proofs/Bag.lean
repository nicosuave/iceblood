import Proofs.Semi
import Proofs.Q30

/- Nested loops as bags: a filter is a condition on the innermost row, and loops change places. -/
namespace JobLight
open Blood

theorem filter_map_flat {α β : Type} (xs : List α) (p : α → Bool) (f : α → β) :
    (xs.filter p).map f = xs.flatMap fun x => if p x then [f x] else [] := by
  rw [← flatMap_filter]; induction xs.filter p with
  | nil => rfl
  | cons x xs ih => simp [ih]

theorem if_flatMap {α β : Type} (p : Bool) (xs : List α) (f : α → List β) :
    (if p then xs.flatMap f else []) = xs.flatMap fun x => if p then f x else [] := by
  cases p <;> simp

theorem flat_congr {α β : Type} {xs : List α} {f g : α → List β} (h : ∀ x ∈ xs, (f x).Perm (g x)) : (xs.flatMap f).Perm (xs.flatMap g) :=
  List.Perm.flatMap_left _ h

theorem flat_nil {α β : Type} (xs : List α) : (xs.flatMap fun _ => ([] : List β)) = [] := by
  induction xs with
  | nil => rfl
  | cons x xs ih => rw [List.flatMap_cons, ih]; rfl

/-- A lookup, whose rows come latest first, as a condition. -/
theorem found_flat {β : Type} (table : List S7) (c : S7) (f : S7 → β) :
    ((found table c).map f).Perm (table.flatMap fun x => if x.movie == c.movie then [f x] else []) := by
  rw [← filter_map_flat]; exact (List.reverse_perm _).map _

/-- Leaving out rows without a partner changes nothing where a partner is looked up next. -/
theorem semi_flat {β : Type} (rows table : List S7) (c : S7) (f : S7 → List β) (none : present table c.movie = false → ∀ y, f y = []) :
    ((found (semi rows table) c).flatMap f).Perm (rows.flatMap fun y => if y.movie == c.movie then f y else []) := by
  rw [← flatMap_filter]
  cases e : present table c.movie
  · have empty : f = fun _ => [] := funext (none e)
    rw [empty, flat_nil, flat_nil]
  · have same : (semi rows table).filter (sameMovie c) = rows.filter fun y => y.movie == c.movie := by
      rw [semi, List.filter_filter]
      apply List.filter_congr; intro y _
      by_cases h : y.movie = c.movie <;> simp [sameMovie, h, e]
    rw [found, same]; exact (List.reverse_perm _).flatMap_right _

theorem found_none {table : List S7} {c : S7} (h : present table c.movie = false) : found table c = [] := by
  simp only [present, List.any_eq_false] at h
  simp only [found, List.reverse_eq_nil_iff, List.filter_eq_nil_iff]
  exact h

/-- Ratings of one kind joined to titles, looked up by a cast. -/
theorem rated_flat {β : Type} (titles : List S7) (ratings : List S8) (kind : Int32) (c : S7) (f : S7 → β) :
    ((found (titles.flatMap fun t => found (ofKind ratings kind) t) c).map f).Perm
      (titles.flatMap fun t => ratings.flatMap fun r => if r.kind == kind && (r.movie == t.movie && r.movie == c.movie) then [f (pairOf r)] else []) := by
  refine (found_flat _ c f).trans ?_
  rw [List.flatMap_assoc]
  refine flat_congr fun t _ => ?_
  rw [found]
  refine ((List.reverse_perm _).flatMap_right _).trans (List.Perm.of_eq ?_)
  rw [flatMap_filter, ofKind, List.flatMap_map, flatMap_filter]
  congr 1; funext r
  cases a : r.kind == kind <;> cases b : r.movie == t.movie <;> simp [pairOf, sameMovie, a, b]

theorem kind_eq (k : Int32) (z : Int) (h : (Int32.ofInt z).toInt = z) : (k == Int32.ofInt z) = (k.toInt == z) := by
  rw [Bool.eq_iff_iff, beq_iff_eq, beq_iff_eq, ← Int32.toInt_inj, h]

theorem set_of_bag {α β : Type} [DecidableEq β] {xs ys : List α} (h : xs.Perm ys) (f : α → β) : (xs.map f).toFinset = (ys.map f).toFinset :=
  List.toFinset_eq_of_perm _ _ (h.map f)

end JobLight
