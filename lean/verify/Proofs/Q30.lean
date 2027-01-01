import Spec.Q30
import Proofs.Join

namespace JobLight
open Blood

/-- The inner loop of `scan` appends the rows of a bucket that have the movie. -/
theorem scan_inner (seg : List S7) : ∀ (before after : List S7) (out : List S1) (i stop : UInt64) (mask : UInt64) (st : S10) (r : S7)
    (next last : UInt64) (rows : List S7), i.toNat = before.length → stop.toNat = before.length + seg.length →
    out.length + (seg.filter (sameMovie r)).length < 2^64 →
    q30.b6 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ r ⟨out⟩ next last rows =
      q30.b1 next last rows ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ ⟨out ++ (seg.filter (sameMovie r)).map (fun x => (⟨r.movie, r.id, x.id⟩ : S1))⟩ := by
  induction seg with
  | nil =>
    intro before after out i stop mask st r next last rows hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [q30.b6]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.map_nil, List.append_nil]
  | cons x seg ih =>
    intro before after out i stop mask st r next last rows hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have here : ∀ t, index t (before ++ x :: seg ++ after) i = pure x := fun t => index_some (by rw [hi]; simp)
    have shift : before ++ x :: seg ++ after = (before ++ [x]) ++ seg ++ after := by simp
    rw [q30.b6]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here, q30.b14]
    by_cases e : x.movie = r.movie
    · have same : (x.movie == r.movie) = true := by simp [e]
      have kept : (x :: seg).filter (sameMovie r) = x :: seg.filter (sameMovie r) := by simp [sameMovie, e]
      rw [kept] at room ⊢
      simp only [List.length_cons] at room
      simp only [same, if_true, push_eq (show out.length + 1 < 2^64 by omega), pure_bind]
      rw [shift, ih (before ++ [x]) after _ _ stop mask st r next last rows (by rw [up, hi]; simp) (by rw [hs]; simp; omega)
        (by simp only [List.length_append, List.length_cons, List.length_nil]; omega)]
      simp only [List.map_cons, List.append_assoc, List.singleton_append]
    · have other : (x.movie == r.movie) = false := by simp [e]
      have kept : (x :: seg).filter (sameMovie r) = seg.filter (sameMovie r) := by simp [sameMovie, e]
      rw [kept] at room ⊢
      simp only [other, Bool.false_eq_true, if_false]
      rw [shift, ih (before ++ [x]) after _ _ stop mask st r next last rows (by rw [up, hi]; simp) (by rw [hs]; simp; omega) room]

theorem scan_outer (table : List S7) (mask : UInt64) (small : table.length < 2^32) (bits : mask.toNat < 2^26) (n : Nat) :
    ∀ (i : UInt64) (rows : List S7) (out : List S1), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + ((rows.drop i.toNat).flatMap fun r => (found table r).map (fun x => (⟨r.movie, r.id, x.id⟩ : S1))).length < 2^64 →
    q30.b1 i (UInt64.ofNat rows.length) rows (group.grouped table mask) ⟨out⟩ =
      pure ⟨out ++ (rows.drop i.toNat).flatMap fun r => (found table r).map (fun x => (⟨r.movie, r.id, x.id⟩ : S1))⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q30.b1]
    simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
  | succ n ih =>
    intro i rows out h big room
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have get := fun t => index_eq (t := t) here
    rw [List.drop_eq_getElem_cons here, List.flatMap_cons] at room ⊢
    generalize rows[i.toNat] = r at *
    obtain ⟨f, t, before, after, a1, a2, whole, a3, a4⟩ := bucket_place table mask small (bin_le mask r)
    have low := bin_le mask r
    have q30.b1' : (UInt64.ofNat (bin mask r + 1)).toNat = bin mask r + 1 := toNat_ofNat64 (by omega)
    have first : index .boundsCheck (group.starts table mask (mask.toNat + 2))
        ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) = pure f := index_some a1
    have second : index .boundsCheck (group.starts table mask (mask.toNat + 2)) (UInt64.ofNat (bin mask r + 1)) = pure t :=
      index_some (by rw [q30.b1']; exact a2)
    have plus : add .undefined ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) (UInt64.ofInt 1)
        = pure (UInt64.ofNat (bin mask r + 1)) := add_one (show bin mask r + 1 < 2^64 by omega)
    simp only [List.length_append, List.length_map] at room
    have next := ih (UInt64.ofNat (i.toNat + 1)) rows
    rw [up] at next
    rw [q30.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get, bucket_eq, group.grouped, first, plus,
      second, whole]
    rw [scan_inner _ before after _ _ _ _ _ _ _ _ _ (by rw [cast64, a3]) (by rw [cast64, a4]) (by rw [found_segment]; omega),
      found_segment, ← whole]
    have rest := next (out ++ (found table r).map fun x => (⟨r.movie, r.id, x.id⟩ : S1)) (by omega) big (by simp only [List.length_append, List.length_map]; exact (Nat.add_assoc ..).symm ▸ room)
    simpa only [group.grouped, List.append_assoc] using rest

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
def recent (titles : List S7) : List S7 :=
  titles.filter fun t => decide (t.id ≥ Int32.ofInt 1991) && decide (t.id ≤ Int32.ofInt 2147483647)

theorem recent_eq (titles : List S7) : recent titles = titles.filter fun t => decide (t.id.toInt > 1990) := by
  apply List.filter_congr
  intro t _
  have a : (Int32.ofInt 1991).toInt = 1991 := by decide
  have b : (Int32.ofInt 2147483647).toInt = 2147483647 := by decide
  have top := t.id.toInt_lt
  rw [← Bool.decide_and]
  apply decide_eq_decide.mpr
  rw [ge_iff_le, Int32.le_iff_toInt_le, Int32.le_iff_toInt_le, a, b]; omega

/-- The companies of the kept titles, as the program stores them. -/
def stored (titles companies : List S7) : List S7 := (recent titles).flatMap fun t => found companies t

theorem stored_length (titles companies : List S7) : (stored titles companies).length = kept titles companies := by
  simp only [stored, kept, recent_eq, found, List.length_flatMap, List.length_reverse]; rfl

def produced (titles casts companies : List S7) : List S1 :=
  casts.flatMap fun c => (found (stored titles companies) c).map fun x => ⟨c.movie, c.id, x.id⟩

theorem produced_perm (titles casts companies : List S7) : (produced titles casts companies).Perm (answer30 titles casts companies) := by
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
  rw [recent_eq, flatMap_filter, answer30]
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

theorem q30Correct : Q30Correct := by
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
  simp only [q30.run, pure_bind, first, length_eq short, slice_all short, g1, second, length_eq (show (stored titles companies).length < 2^64 by omega),
    slice_all (show (stored titles companies).length < 2^64 by omega), g2, length_eq hc]
  simpa [zero, produced] using third

end JobLight
