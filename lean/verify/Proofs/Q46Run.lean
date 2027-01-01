import Proofs.Semi
import Proofs.Marks

/- What the loops of Q46 produce. -/
namespace JobLight
open Blood

/-- The bounds of a movie's bucket, as the program reads them. -/
theorem lookup (table : List S7) (mask : UInt64) (small : table.length < 2^32) (bits : mask.toNat < 2^26) (r : S7) :
    ∃ (f t : UInt32) (before after : List S7),
      index .boundsCheck (group.starts table mask (mask.toNat + 2)) ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) = pure f ∧
      add .undefined ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) (UInt64.ofInt 1) = pure (UInt64.ofNat (bin mask r + 1)) ∧
      index .boundsCheck (group.starts table mask (mask.toNat + 2)) (UInt64.ofNat (bin mask r + 1)) = pure t ∧
      group.packed table mask (mask.toNat + 1) = before ++ group.segment table mask (bin mask r) ++ after ∧
      (Blood.cast f : UInt64).toNat = before.length ∧
      (Blood.cast t : UInt64).toNat = before.length + (group.segment table mask (bin mask r)).length := by
  have low := bin_le mask r
  obtain ⟨f, t, before, after, a1, a2, whole, a3, a4⟩ := bucket_place table mask small low
  have up : (UInt64.ofNat (bin mask r + 1)).toNat = bin mask r + 1 := toNat_ofNat64 (by omega)
  exact ⟨f, t, before, after, index_some a1, add_one (show bin mask r + 1 < 2^64 by omega), index_some (by rw [up]; exact a2), whole,
    by rw [cast64, a3], by rw [cast64, a4]⟩

def emit46 (c y x : S7) : S3 := ⟨c.movie, y.id, x.id, c.id⟩

theorem q46_inner (seg : List S7) : ∀ (before after : List S7) (out : List S3) (i stop mask k : UInt64) (st : S10) (c y : S7) (g : S11)
    (a b d e : UInt64) (rows : List S7) (m : S13), g.rows.items[k.toNat]? = some y →
    i.toNat = before.length → stop.toNat = before.length + seg.length → out.length + (seg.filter (sameMovie c)).length < 2^64 →
    q46.b18 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ c k g ⟨out⟩ a b d e rows m =
      q46.b28 () a b g c ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ ⟨out ++ (seg.filter (sameMovie c)).map (emit46 c y)⟩ d e rows m := by
  induction seg with
  | nil =>
    intro before after out i stop mask k st c y g a b d e rows m hy hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [q46.b18]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.map_nil, List.append_nil]
  | cons x seg ih =>
    intro before after out i stop mask k st c y g a b d e rows m hy hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have here : ∀ t, index t (before ++ x :: seg ++ after) i = pure x := fun t => index_some (by rw [hi]; simp)
    have other_ : index .undefined g.rows.items k = pure y := index_some hy
    have shift : before ++ x :: seg ++ after = (before ++ [x]) ++ seg ++ after := by simp
    rw [q46.b18]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here, other_, q46.b26]
    by_cases same : x.movie = c.movie
    · have yes : (x.movie == c.movie) = true := by simp [same]
      have kept : (x :: seg).filter (sameMovie c) = x :: seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [List.length_cons] at room
      simp only [yes, if_true, push_eq (show out.length + 1 < 2^64 by omega), pure_bind]
      rw [shift, ih (before ++ [x]) after _ _ stop mask k st c y g a b d e rows m hy (by rw [up, hi]; simp) (by rw [hs]; simp; omega)
        (by simp only [List.length_append, List.length_cons, List.length_nil]; omega)]
      simp only [List.map_cons, List.append_assoc, List.singleton_append, emit46]
    · have nope : (x.movie == c.movie) = false := by simp [same]
      have kept : (x :: seg).filter (sameMovie c) = seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [nope, Bool.false_eq_true, if_false]
      rw [shift, ih (before ++ [x]) after _ _ stop mask k st c y g a b d e rows m hy (by rw [up, hi]; simp) (by rw [hs]; simp; omega) room]

theorem q46_middle (table : List S7) (mx : UInt64) (small : table.length < 2^32) (bits : mx.toNat < 2^26) (seg : List S7) :
    ∀ (before after : List S7) (out : List S3) (i stop mask : UInt64) (st : S10) (c : S7) (a b : UInt64) (rows : List S7) (m : S13),
    i.toNat = before.length → stop.toNat = before.length + seg.length →
    out.length + ((seg.filter (sameMovie c)).flatMap fun y => (found table c).map (emit46 c y)).length < 2^64 →
    q46.b10 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ c (group.grouped table mx) ⟨out⟩ a b rows m =
      q46.b4 a b rows m ⟨mask, st, ⟨before ++ seg ++ after⟩⟩
        ⟨out ++ (seg.filter (sameMovie c)).flatMap fun y => (found table c).map (emit46 c y)⟩ (group.grouped table mx) := by
  induction seg with
  | nil =>
    intro before after out i stop mask st c a b rows m hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [q46.b10]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.flatMap_nil, List.append_nil]
  | cons y seg ih =>
    intro before after out i stop mask st c a b rows m hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have at_y : (before ++ y :: seg ++ after)[i.toNat]? = some y := by rw [hi]; simp
    have here : ∀ t, index t (before ++ y :: seg ++ after) i = pure y := fun t => index_some at_y
    have shift : before ++ y :: seg ++ after = (before ++ [y]) ++ seg ++ after := by simp
    have next := fun o l => ih (before ++ [y]) after o (UInt64.ofNat (i.toNat + 1)) stop mask st c a b rows m (by rw [up, hi]; simp)
      (by rw [hs]; simp; omega) l
    rw [← shift] at next
    rw [q46.b10]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here]
    by_cases same : y.movie = c.movie
    · have yes : (y.movie == c.movie) = true := by simp [same]
      have kept : (y :: seg).filter (sameMovie c) = y :: seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept, List.flatMap_cons] at room ⊢
      simp only [List.length_append, List.length_map] at room
      obtain ⟨f, t, b1, a1, first, plus, second, whole, lo, hi'⟩ := lookup table mx small bits c
      simp only [yes, if_true, bucket_eq, pure_bind, group.grouped, first, plus, second, whole]
      rw [q46_inner _ b1 a1 _ _ _ _ _ _ c y _ _ _ _ _ _ _ at_y lo hi' (by rw [found_segment]; omega), found_segment, ← whole, q46.b28]
      simp only [pure_bind]
      have rest := next (out ++ (found table c).map (emit46 c y)) (by simp only [List.length_append, List.length_map]; omega)
      simpa only [group.grouped, List.append_assoc] using rest
    · have nope : (y.movie == c.movie) = false := by simp [same]
      have kept : (y :: seg).filter (sameMovie c) = seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [nope, Bool.false_eq_true, if_false, q46.b28, pure_bind]
      exact next out room

/-- The answer's rows for one cast. -/
def rows46 (infos table : List S7) (c : S7) : List S3 := (found infos c).flatMap fun y => (found table c).map (emit46 c y)

theorem q46_outer (infos table : List S7) (mi mx : UInt64) (si : infos.length < 2^32) (bi : mi.toNat < 2^26) (sx : table.length < 2^32)
    (bx : mx.toNat < 2^26) (m : S13) (hm : ∀ c : S7, ∃ b, marked.run m c.movie = pure b ∧ (b = false → ∀ r ∈ infos, r.movie ≠ c.movie))
    (n : Nat) : ∀ (i : UInt64) (rows : List S7) (out : List S3), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + ((rows.drop i.toNat).flatMap (rows46 infos table)).length < 2^64 →
    q46.b1 i (UInt64.ofNat rows.length) rows m ⟨out⟩ (group.grouped infos mi) (group.grouped table mx) =
      pure ⟨out ++ (rows.drop i.toNat).flatMap (rows46 infos table)⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q46.b1]; simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
  | succ n ih =>
    intro i rows out h big room
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have get := fun t => index_eq (t := t) here
    have next := fun o l => ih (UInt64.ofNat (i.toNat + 1)) rows o (by omega) big l
    rw [up] at next
    rw [List.drop_eq_getElem_cons here, List.flatMap_cons] at room ⊢
    generalize rows[i.toNat] = c at *
    simp only [List.length_append] at room
    obtain ⟨b, hb, off⟩ := hm c
    rw [q46.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get, hb]
    cases b
    · have none : rows46 infos table c = [] := by
        have : infos.filter (sameMovie c) = [] := by
          rw [List.filter_eq_nil_iff]; intro r hr; simpa [sameMovie] using off rfl r hr
        simp [rows46, found, this]
      rw [none] at room ⊢
      simp only [Bool.not_false, if_true, q46.b4, pure_bind, List.nil_append]
      exact next out (by simpa using room)
    · obtain ⟨f, t, b1, a1, first, plus, second, whole, lo, hi'⟩ := lookup infos mi si bi c
      have seg := found_segment infos mi c
      simp only [Bool.not_true, Bool.false_eq_true, if_false, bucket_eq, pure_bind]
      simp only [show (group.grouped infos mi) = ⟨mi, ⟨group.starts infos mi (mi.toNat + 2)⟩, ⟨group.packed infos mi (mi.toNat + 1)⟩⟩ from rfl,
        first, plus, second, whole, pure_bind]
      rw [q46_middle table mx sx bx _ b1 a1 _ _ _ _ _ c _ _ _ _ lo hi' (by rw [seg]; simp only [rows46] at room; omega), seg, ← whole, q46.b4]
      simp only [pure_bind]
      have rest := next (out ++ rows46 infos table c) (by simp only [List.length_append]; omega)
      simpa only [group.grouped, rows46, List.append_assoc] using rest

end JobLight
