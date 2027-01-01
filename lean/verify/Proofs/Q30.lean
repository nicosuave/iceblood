import Spec.Q30
import Proofs.Join

namespace Q30
open Blood

theorem flatMap_swap {α β γ : Type} (xs : List α) (ys : List β) (f : α → β → List γ) :
    (xs.flatMap fun a => ys.flatMap fun b => f a b).Perm (ys.flatMap fun b => xs.flatMap fun a => f a b) := by
  rw [← Multiset.coe_eq_coe]
  simp only [← Multiset.coe_bind]
  exact Multiset.bind_bind _ _

theorem flatMap_filter {α β : Type} (xs : List α) (p : α → Bool) (f : α → List β) :
    (xs.filter p).flatMap f = xs.flatMap fun a => if p a then f a else [] := by
  induction xs with
  | nil => rfl
  | cons x xs ih => by_cases h : p x <;> simp [h, ih]

/-- The titles that the program keeps. -/
def recent (titles : List S3) : List S3 :=
  titles.filter fun t => decide (t.id ≥ Int32.ofInt 1991) && decide (t.id ≤ Int32.ofInt 2147483647)

theorem recent_eq (titles : List S3) : recent titles = titles.filter fun t => decide (t.id.toInt > 1990) := by
  apply List.filter_congr
  intro t _
  have a : (Int32.ofInt 1991).toInt = 1991 := by decide
  have b : (Int32.ofInt 2147483647).toInt = 2147483647 := by decide
  have top := t.id.toInt_lt
  rw [← Bool.decide_and]
  apply decide_eq_decide.mpr
  rw [ge_iff_le, Int32.le_iff_toInt_le, Int32.le_iff_toInt_le, a, b]; omega

/-- The companies of the kept titles, as the program stores them. -/
def stored (titles companies : List S3) : List S3 := (recent titles).flatMap fun t => found companies t

theorem stored_length (titles companies : List S3) : (stored titles companies).length = kept titles companies := by
  simp only [stored, kept, recent_eq, found, List.length_flatMap, List.length_reverse]; rfl

def produced (titles casts companies : List S3) : List S1 :=
  casts.flatMap fun c => (found (stored titles companies) c).map fun x => ⟨c.movie, c.id, x.id⟩

theorem produced_perm (titles casts companies : List S3) : (produced titles casts companies).Perm (answer titles casts companies) := by
  have one : (produced titles casts companies).Perm
      (casts.flatMap fun c => (recent titles).flatMap fun t => ((found companies t).filter (sameMovie c)).map fun x => (⟨c.movie, c.id, x.id⟩ : S1)) := by
    refine List.Perm.flatMap_left _ fun c _ => ?_
    have := ((stored titles companies).filter (sameMovie c)).reverse_perm.map fun x => (⟨c.movie, c.id, x.id⟩ : S1)
    rw [found]
    have split : (stored titles companies).filter (sameMovie c) = (recent titles).flatMap fun t => (found companies t).filter (sameMovie c) :=
      List.filter_flatMap ..
    rw [split] at this ⊢
    rw [List.map_flatMap] at this
    exact this
  refine one.trans ((flatMap_swap _ _ _).trans ?_)
  rw [recent_eq, flatMap_filter, answer]
  refine List.Perm.flatMap_left _ fun t _ => ?_
  by_cases year : t.id.toInt > 1990
  · simp only [year, decide_true, if_true, Bool.true_and]
    refine List.Perm.flatMap_left _ fun c _ => ?_
    rw [found, List.filter_reverse, List.filter_filter]
    refine ((List.reverse_perm _).map _).trans (List.Perm.of_eq ?_)
    by_cases e : c.movie = t.movie
    · rw [e]; congr 1
      apply List.filter_congr; intro m _; simp [sameMovie, e]
    · have none : ∀ m ∈ companies, (sameMovie c m && sameMovie t m) = false := by
        intro m _; by_contra h
        simp only [sameMovie, Bool.not_eq_false, Bool.and_eq_true, beq_iff_eq] at h
        exact e (h.1.symm.trans h.2)
      rw [List.filter_eq_nil_iff.mpr (by simpa using none), List.filter_eq_nil_iff.mpr (by simp [e])]
      rfl
  · simp [year]

theorem correct : Correct := by
  intro titles casts companies ht hc hm hk ha
  have size : (produced titles casts companies).length < 2^64 := by rw [(produced_perm ..).length_eq]; exact ha
  have few : (stored titles companies).length < 2^32 := by rw [stored_length]; exact hk
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  have short : (recent titles).length < 2^64 := lt_of_le_of_lt (List.length_filter_le _ _) ht
  obtain ⟨m1, b1', g1⟩ := group_eq companies hm
  obtain ⟨m2, b2', g2⟩ := group_eq (stored titles companies) few
  have first : between.run titles (Int32.ofInt 1991) (Int32.ofInt 2147483647) = pure ⟨recent titles⟩ := between_eq titles _ _ ht
  have second : joined.run (recent titles) (group.grouped companies m1) = pure ⟨stored titles companies⟩ := by
    simp only [joined.run, pure_bind, length_eq short]
    have := joined_outer companies m1 hm b1' (recent titles).length (UInt64.ofInt 0) (recent titles) [] (by omega) short
      (by simpa [zero, stored] using (by omega : (stored titles companies).length < 2^64))
    simpa [zero, stored] using this
  have third := scan_outer (stored titles companies) m2 few b2' casts.length (UInt64.ofInt 0) casts [] (by omega) hc
    (by simpa [zero, produced] using size)
  refine ⟨⟨produced titles casts companies⟩, ?_, produced_perm titles casts companies⟩
  simp only [run, pure_bind, first, length_eq short, slice_all short, g1, second, length_eq (show (stored titles companies).length < 2^64 by omega),
    slice_all (show (stored titles companies).length < 2^64 by omega), g2, length_eq hc]
  simpa [zero, produced] using third

end Q30
