import Proofs.Group

/- The filter on titles, and the lookups in a grouped table. -/
namespace Q30
open Blood

def sameMovie (r : S3) (x : S3) : Bool := x.movie == r.movie

/-- The rows of `table` with the movie of `r`, as a lookup in the grouped table finds them. -/
def found (table : List S3) (r : S3) : List S3 := (table.filter (sameMovie r)).reverse

theorem found_segment (table : List S3) (mask : UInt64) (r : S3) :
    (group.segment table mask (bin mask r)).filter (sameMovie r) = found table r := by
  rw [group.segment, List.filter_reverse, List.filter_filter, found]
  congr 1
  apply List.filter_congr
  intro x _
  by_cases e : x.movie = r.movie
  · simp [sameMovie, e, bin]
  · simp [sameMovie, e]

/-- Where a bucket lies in a grouped table. -/
theorem bucket_place (table : List S3) (mask : UInt64) (small : table.length < 2^32) {b : Nat} (h : b ≤ mask.toNat) :
    ∃ (from_ to_ : UInt32) (before after : List S3),
      (group.starts table mask (mask.toNat + 2))[b]? = some from_ ∧ (group.starts table mask (mask.toNat + 2))[b + 1]? = some to_ ∧
      group.packed table mask (mask.toNat + 1) = before ++ group.segment table mask b ++ after ∧
      from_.toNat = before.length ∧ to_.toNat = before.length + (group.segment table mask b).length := by
  have value : ∀ n, (Blood.cast (UInt64.ofNat (group.packed table mask n).length) : UInt32).toNat = (group.packed table mask n).length := by
    intro n
    have := group.packed_le table mask n
    rw [cast32 (by rw [toNat_ofNat64 (by omega)]; omega), toNat_ofNat64 (by omega)]
  have prefix_ : ∀ n, ∃ after, group.packed table mask (b + 1 + n) = group.packed table mask (b + 1) ++ after := by
    intro n
    induction n with
    | zero => exact ⟨[], by simp⟩
    | succ n ih => obtain ⟨a, e⟩ := ih; exact ⟨a ++ group.segment table mask (b + 1 + n), by rw [← Nat.add_assoc, group.packed_succ, e, List.append_assoc]⟩
  obtain ⟨after, e⟩ := prefix_ (mask.toNat - b)
  rw [show b + 1 + (mask.toNat - b) = mask.toNat + 1 by omega, group.packed_succ table mask b] at e
  refine ⟨Blood.cast (UInt64.ofNat (group.packed table mask b).length), Blood.cast (UInt64.ofNat (group.packed table mask (b + 1)).length),
    group.packed table mask b, after, ?_, ?_, e, value b, ?_⟩
  · simp only [group.starts, List.getElem?_map, List.getElem?_range (show b < mask.toNat + 2 by omega), Option.map_some]
  · simp only [group.starts, List.getElem?_map, List.getElem?_range (show b + 1 < mask.toNat + 2 by omega), Option.map_some]
  · rw [value, group.packed_succ, List.length_append]

theorem between_loop (n : Nat) : ∀ (i : UInt64) (rows out : List S3) (first last : Int32), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + n < 2^64 →
    between.b1 i (UInt64.ofNat rows.length) rows first last ⟨out⟩ =
      pure ⟨out ++ (rows.drop i.toNat).filter fun t => decide (t.id ≥ first) && decide (t.id ≤ last)⟩ := by
  induction n with
  | zero =>
    intro i rows out first last h small _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 small
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [between.b1]
    simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
  | succ n ih =>
    intro i rows out first last h small room
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 small
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    rw [between.b1, List.drop_eq_getElem_cons here]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq here,
      push_eq (show out.length + 1 < 2^64 by omega), between.b6, between.b11]
    have next := fun o (l : o.length + n < 2^64) => ih (UInt64.ofNat (i.toNat + 1)) rows o first last (by omega) small l
    rw [up] at next
    by_cases a : rows[i.toNat].id ≥ first
    · by_cases b : rows[i.toNat].id ≤ last
      · simp only [a, b, decide_true, if_true]
        rw [next _ (by simp only [List.length_append, List.length_cons, List.length_nil]; omega)]
        simp only [List.filter_cons, a, b, decide_true, Bool.and_self, if_true, List.append_assoc, List.singleton_append]
      · simp only [a, b, decide_true, decide_false, Bool.false_eq_true, if_true, if_false]
        rw [next _ (by omega)]; simp only [List.filter_cons, b, decide_false, Bool.and_false, Bool.false_eq_true, if_false]
    · simp only [a, decide_false, Bool.false_eq_true, if_false]
      rw [next _ (by omega)]; simp only [List.filter_cons, a, decide_false, Bool.false_and, Bool.false_eq_true, if_false]

theorem between_eq (rows : List S3) (first last : Int32) (small : rows.length < 2^64) :
    between.run rows first last = pure ⟨rows.filter fun t => decide (t.id ≥ first) && decide (t.id ≤ last)⟩ := by
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  simp only [between.run, pure_bind, length_eq small]
  rw [between_loop rows.length _ rows [] first last (by omega) small (by simpa using small)]
  simp [zero]

/-- The inner loop of `joined` appends the rows of a bucket that have the movie. -/
theorem joined_inner (seg : List S3) : ∀ (before after : List S3) (out : List S3) (i stop : UInt64) (mask : UInt64) (st : S5) (r : S3)
    (next last : UInt64) (rows : List S3), i.toNat = before.length → stop.toNat = before.length + seg.length →
    out.length + (seg.filter (sameMovie r)).length < 2^64 →
    joined.b6 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ r ⟨out⟩ next last rows =
      joined.b1 next last rows ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ ⟨out ++ (seg.filter (sameMovie r)).map id⟩ := by
  induction seg with
  | nil =>
    intro before after out i stop mask st r next last rows hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [joined.b6]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.map_nil, List.append_nil]
  | cons x seg ih =>
    intro before after out i stop mask st r next last rows hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have here : ∀ t, index t (before ++ x :: seg ++ after) i = pure x := fun t => index_some (by rw [hi]; simp)
    have shift : before ++ x :: seg ++ after = (before ++ [x]) ++ seg ++ after := by simp
    rw [joined.b6]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here, joined.b14]
    by_cases e : x.movie = r.movie
    · have same : (x.movie == r.movie) = true := by simp [e]
      have kept : (x :: seg).filter (sameMovie r) = x :: seg.filter (sameMovie r) := by simp [sameMovie, e]
      rw [kept] at room ⊢
      simp only [List.length_cons] at room
      simp only [same, if_true, push_eq (show out.length + 1 < 2^64 by omega), pure_bind]
      rw [shift, ih (before ++ [x]) after _ _ stop mask st r next last rows (by rw [up, hi]; simp) (by rw [hs]; simp; omega)
        (by simp only [List.length_append, List.length_cons, List.length_nil]; omega)]
      simp only [List.map_cons, List.append_assoc, List.singleton_append, id_eq]
    · have other : (x.movie == r.movie) = false := by simp [e]
      have kept : (x :: seg).filter (sameMovie r) = seg.filter (sameMovie r) := by simp [sameMovie, e]
      rw [kept] at room ⊢
      simp only [other, Bool.false_eq_true, if_false]
      rw [shift, ih (before ++ [x]) after _ _ stop mask st r next last rows (by rw [up, hi]; simp) (by rw [hs]; simp; omega) room]

theorem joined_outer (table : List S3) (mask : UInt64) (small : table.length < 2^32) (bits : mask.toNat < 2^26) (n : Nat) :
    ∀ (i : UInt64) (rows : List S3) (out : List S3), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + ((rows.drop i.toNat).flatMap fun r => (found table r).map id).length < 2^64 →
    joined.b1 i (UInt64.ofNat rows.length) rows (group.grouped table mask) ⟨out⟩ =
      pure ⟨out ++ (rows.drop i.toNat).flatMap fun r => (found table r).map id⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [joined.b1]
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
    have b1' : (UInt64.ofNat (bin mask r + 1)).toNat = bin mask r + 1 := toNat_ofNat64 (by omega)
    have first : index .boundsCheck (group.starts table mask (mask.toNat + 2))
        ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) = pure f := index_some a1
    have second : index .boundsCheck (group.starts table mask (mask.toNat + 2)) (UInt64.ofNat (bin mask r + 1)) = pure t :=
      index_some (by rw [b1']; exact a2)
    have plus : add .undefined ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) (UInt64.ofInt 1)
        = pure (UInt64.ofNat (bin mask r + 1)) := add_one (show bin mask r + 1 < 2^64 by omega)
    simp only [List.length_append, List.length_map] at room
    have next := ih (UInt64.ofNat (i.toNat + 1)) rows
    rw [up] at next
    rw [joined.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get, bucket_eq, group.grouped, first, plus,
      second, whole]
    rw [joined_inner _ before after _ _ _ _ _ _ _ _ _ (by rw [cast64, a3]) (by rw [cast64, a4]) (by rw [found_segment]; omega),
      found_segment, ← whole]
    have rest := next (out ++ (found table r).map id) (by omega) big (by simp only [List.length_append, List.length_map]; exact (Nat.add_assoc ..).symm ▸ room)
    simpa only [group.grouped, List.append_assoc] using rest

/-- The inner loop of `scan` appends the rows of a bucket that have the movie. -/
theorem scan_inner (seg : List S3) : ∀ (before after : List S3) (out : List S1) (i stop : UInt64) (mask : UInt64) (st : S5) (r : S3)
    (next last : UInt64) (rows : List S3), i.toNat = before.length → stop.toNat = before.length + seg.length →
    out.length + (seg.filter (sameMovie r)).length < 2^64 →
    b6 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ r ⟨out⟩ next last rows =
      b1 next last rows ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ ⟨out ++ (seg.filter (sameMovie r)).map (fun x => (⟨r.movie, r.id, x.id⟩ : S1))⟩ := by
  induction seg with
  | nil =>
    intro before after out i stop mask st r next last rows hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [b6]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.map_nil, List.append_nil]
  | cons x seg ih =>
    intro before after out i stop mask st r next last rows hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have here : ∀ t, index t (before ++ x :: seg ++ after) i = pure x := fun t => index_some (by rw [hi]; simp)
    have shift : before ++ x :: seg ++ after = (before ++ [x]) ++ seg ++ after := by simp
    rw [b6]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here, b14]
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

theorem scan_outer (table : List S3) (mask : UInt64) (small : table.length < 2^32) (bits : mask.toNat < 2^26) (n : Nat) :
    ∀ (i : UInt64) (rows : List S3) (out : List S1), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + ((rows.drop i.toNat).flatMap fun r => (found table r).map (fun x => (⟨r.movie, r.id, x.id⟩ : S1))).length < 2^64 →
    b1 i (UInt64.ofNat rows.length) rows (group.grouped table mask) ⟨out⟩ =
      pure ⟨out ++ (rows.drop i.toNat).flatMap fun r => (found table r).map (fun x => (⟨r.movie, r.id, x.id⟩ : S1))⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [b1]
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
    have b1' : (UInt64.ofNat (bin mask r + 1)).toNat = bin mask r + 1 := toNat_ofNat64 (by omega)
    have first : index .boundsCheck (group.starts table mask (mask.toNat + 2))
        ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) = pure f := index_some a1
    have second : index .boundsCheck (group.starts table mask (mask.toNat + 2)) (UInt64.ofNat (bin mask r + 1)) = pure t :=
      index_some (by rw [b1']; exact a2)
    have plus : add .undefined ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) (UInt64.ofInt 1)
        = pure (UInt64.ofNat (bin mask r + 1)) := add_one (show bin mask r + 1 < 2^64 by omega)
    simp only [List.length_append, List.length_map] at room
    have next := ih (UInt64.ofNat (i.toNat + 1)) rows
    rw [up] at next
    rw [b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get, bucket_eq, group.grouped, first, plus,
      second, whole]
    rw [scan_inner _ before after _ _ _ _ _ _ _ _ _ (by rw [cast64, a3]) (by rw [cast64, a4]) (by rw [found_segment]; omega),
      found_segment, ← whole]
    have rest := next (out ++ (found table r).map fun x => (⟨r.movie, r.id, x.id⟩ : S1)) (by omega) big (by simp only [List.length_append, List.length_map]; exact (Nat.add_assoc ..).symm ▸ room)
    simpa only [group.grouped, List.append_assoc] using rest

end Q30
