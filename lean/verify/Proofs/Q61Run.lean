import Proofs.Q46Run

/- What the loops of Q61 produce. -/
namespace JobLight
open Blood

def emit61 (c z y x : S7) : S5 := ⟨c.movie, y.id, x.id, c.id, z.id⟩

theorem q61_inner (seg : List S7) : ∀ (before after : List S7) (out : List S5) (i stop mask k : UInt64) (st : S10) (c y z : S7) (g g' : S11) (k' : UInt64)
    (a b d e p q : UInt64) (rows : List S7), g.rows.items[k.toNat]? = some y → g'.rows.items[k'.toNat]? = some z →
    i.toNat = before.length → stop.toNat = before.length + seg.length → out.length + (seg.filter (sameMovie c)).length < 2^64 →
    q61.b22 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ c k g k' g' ⟨out⟩ a b d e p q rows =
      q61.b32 () a b g c ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ k' g' ⟨out ++ (seg.filter (sameMovie c)).map (emit61 c z y)⟩ d e p q rows := by
  induction seg with
  | nil =>
    intro before after out i stop mask k st c y z g g' k' a b d e p q rows hy hz hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [q61.b22]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.map_nil, List.append_nil]
  | cons x seg ih =>
    intro before after out i stop mask k st c y z g g' k' a b d e p q rows hy hz hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have here : ∀ t, index t (before ++ x :: seg ++ after) i = pure x := fun t => index_some (by rw [hi]; simp)
    have other_ : index .undefined g.rows.items k = pure y := index_some hy
    have third_ : index .undefined g'.rows.items k' = pure z := index_some hz
    have shift : before ++ x :: seg ++ after = (before ++ [x]) ++ seg ++ after := by simp
    rw [q61.b22]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here, other_, third_, q61.b30]
    by_cases same : x.movie = c.movie
    · have yes : (x.movie == c.movie) = true := by simp [same]
      have kept : (x :: seg).filter (sameMovie c) = x :: seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [List.length_cons] at room
      simp only [yes, if_true, push_eq (show out.length + 1 < 2^64 by omega), pure_bind]
      rw [shift, ih (before ++ [x]) after _ _ stop mask k st c y z g g' k' a b d e p q rows hy hz (by rw [up, hi]; simp) (by rw [hs]; simp; omega)
        (by simp only [List.length_append, List.length_cons, List.length_nil]; omega)]
      simp only [List.map_cons, List.append_assoc, List.singleton_append, emit61]
    · have nope : (x.movie == c.movie) = false := by simp [same]
      have kept : (x :: seg).filter (sameMovie c) = seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [nope, Bool.false_eq_true, if_false]
      rw [shift, ih (before ++ [x]) after _ _ stop mask k st c y z g g' k' a b d e p q rows hy hz (by rw [up, hi]; simp) (by rw [hs]; simp; omega) room]

theorem q61_middle (table : List S7) (mx : UInt64) (small : table.length < 2^32) (bits : mx.toNat < 2^26) (seg : List S7) :
    ∀ (before after : List S7) (out : List S5) (i stop mask : UInt64) (st : S10) (c z : S7) (g' : S11) (k' : UInt64) (a b d e : UInt64) (rows : List S7), g'.rows.items[k'.toNat]? = some z →
    i.toNat = before.length → stop.toNat = before.length + seg.length →
    out.length + ((seg.filter (sameMovie c)).flatMap fun y => (found table c).map (emit61 c z y)).length < 2^64 →
    q61.b14 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ c (group.grouped table mx) k' g' ⟨out⟩ a b d e rows =
      q61.b34 () a b g' c ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ (group.grouped table mx)
        ⟨out ++ (seg.filter (sameMovie c)).flatMap fun y => (found table c).map (emit61 c z y)⟩ d e rows := by
  induction seg with
  | nil =>
    intro before after out i stop mask st c z g' k' a b d e rows hz hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [q61.b14]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.flatMap_nil, List.append_nil]
  | cons y seg ih =>
    intro before after out i stop mask st c z g' k' a b d e rows hz hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have at_y : (before ++ y :: seg ++ after)[i.toNat]? = some y := by rw [hi]; simp
    have here : ∀ t, index t (before ++ y :: seg ++ after) i = pure y := fun t => index_some at_y
    have shift : before ++ y :: seg ++ after = (before ++ [y]) ++ seg ++ after := by simp
    have next := fun o l => ih (before ++ [y]) after o (UInt64.ofNat (i.toNat + 1)) stop mask st c z g' k' a b d e rows hz (by rw [up, hi]; simp)
      (by rw [hs]; simp; omega) l
    rw [← shift] at next
    rw [q61.b14]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here]
    by_cases same : y.movie = c.movie
    · have yes : (y.movie == c.movie) = true := by simp [same]
      have kept : (y :: seg).filter (sameMovie c) = y :: seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept, List.flatMap_cons] at room ⊢
      simp only [List.length_append, List.length_map] at room
      obtain ⟨f, t, b1, a1, first, plus, second, whole, lo, hi'⟩ := lookup table mx small bits c
      simp only [yes, if_true, bucket_eq, pure_bind, group.grouped, first, plus, second, whole]
      rw [q61_inner _ b1 a1 _ _ _ _ _ _ c y z _ g' k' _ _ _ _ _ _ _ at_y hz lo hi' (by rw [found_segment]; omega), found_segment, ← whole, q61.b32]
      simp only [pure_bind]
      have rest := next (out ++ (found table c).map (emit61 c z y)) (by simp only [List.length_append, List.length_map]; omega)
      simpa only [group.grouped, List.append_assoc] using rest
    · have nope : (y.movie == c.movie) = false := by simp [same]
      have kept : (y :: seg).filter (sameMovie c) = seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [nope, Bool.false_eq_true, if_false, q61.b32, pure_bind]
      exact next out room

/-- The answer's rows for one cast and one of its keywords. -/
def part61 (infos table : List S7) (c z : S7) : List S5 := (found infos c).flatMap fun y => (found table c).map (emit61 c z y)

theorem q61_third (infos table : List S7) (mi mx : UInt64) (si : infos.length < 2^32) (bi : mi.toNat < 2^26) (sx : table.length < 2^32)
    (bx : mx.toNat < 2^26) (seg : List S7) :
    ∀ (before after : List S7) (out : List S5) (i stop mask : UInt64) (st : S10) (c : S7) (a b : UInt64) (rows : List S7),
    i.toNat = before.length → stop.toNat = before.length + seg.length →
    out.length + ((seg.filter (sameMovie c)).flatMap (part61 infos table c)).length < 2^64 →
    q61.b6 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ c (group.grouped infos mi) (group.grouped table mx) ⟨out⟩ a b rows =
      q61.b1 a b rows ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ (group.grouped infos mi) (group.grouped table mx)
        ⟨out ++ (seg.filter (sameMovie c)).flatMap (part61 infos table c)⟩ := by
  induction seg with
  | nil =>
    intro before after out i stop mask st c a b rows hi hs _
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [q61.b6]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.flatMap_nil, List.append_nil]
  | cons z seg ih =>
    intro before after out i stop mask st c a b rows hi hs room
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have at_z : (before ++ z :: seg ++ after)[i.toNat]? = some z := by rw [hi]; simp
    have here : ∀ t, index t (before ++ z :: seg ++ after) i = pure z := fun t => index_some at_z
    have shift : before ++ z :: seg ++ after = (before ++ [z]) ++ seg ++ after := by simp
    have next := fun o l => ih (before ++ [z]) after o (UInt64.ofNat (i.toNat + 1)) stop mask st c a b rows (by rw [up, hi]; simp)
      (by rw [hs]; simp; omega) l
    rw [← shift] at next
    rw [q61.b6]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here]
    by_cases same : z.movie = c.movie
    · have yes : (z.movie == c.movie) = true := by simp [same]
      have kept : (z :: seg).filter (sameMovie c) = z :: seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept, List.flatMap_cons] at room ⊢
      simp only [List.length_append] at room
      obtain ⟨f, t, b1, a1, first, plus, second, whole, lo, hi'⟩ := lookup infos mi si bi c
      have found_ := found_segment infos mi c
      simp only [yes, if_true, bucket_eq, pure_bind]
      simp only [show (group.grouped infos mi) = ⟨mi, ⟨group.starts infos mi (mi.toNat + 2)⟩, ⟨group.packed infos mi (mi.toNat + 1)⟩⟩ from rfl,
        first, plus, second, whole, pure_bind]
      rw [q61_middle table mx sx bx _ b1 a1 _ _ _ _ _ c z _ _ _ _ _ _ _ at_z lo hi'
        (by rw [found_]; simp only [part61] at room; omega), found_, ← whole, q61.b34]
      simp only [pure_bind]
      have rest := next (out ++ part61 infos table c z) (by simp only [List.length_append]; omega)
      simpa only [group.grouped, part61, List.append_assoc] using rest
    · have nope : (z.movie == c.movie) = false := by simp [same]
      have kept : (z :: seg).filter (sameMovie c) = seg.filter (sameMovie c) := by simp [sameMovie, same]
      rw [kept] at room ⊢
      simp only [nope, Bool.false_eq_true, if_false, q61.b34, pure_bind]
      exact next out room

/-- The answer's rows for one cast. -/
def rows61 (words infos table : List S7) (c : S7) : List S5 := (found words c).flatMap (part61 infos table c)

theorem q61_outer (words infos table : List S7) (mw mi mx : UInt64) (sw : words.length < 2^32) (bw : mw.toNat < 2^26)
    (si : infos.length < 2^32) (bi : mi.toNat < 2^26) (sx : table.length < 2^32) (bx : mx.toNat < 2^26) (n : Nat) :
    ∀ (i : UInt64) (rows : List S7) (out : List S5), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + ((rows.drop i.toNat).flatMap (rows61 words infos table)).length < 2^64 →
    q61.b1 i (UInt64.ofNat rows.length) rows (group.grouped words mw) (group.grouped infos mi) (group.grouped table mx) ⟨out⟩ =
      pure ⟨out ++ (rows.drop i.toNat).flatMap (rows61 words infos table)⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q61.b1]; simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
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
    obtain ⟨f, t, b1, a1, first, plus, second, whole, lo, hi'⟩ := lookup words mw sw bw c
    have seg := found_segment words mw c
    rw [q61.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get, bucket_eq]
    simp only [show (group.grouped words mw) = ⟨mw, ⟨group.starts words mw (mw.toNat + 2)⟩, ⟨group.packed words mw (mw.toNat + 1)⟩⟩ from rfl,
      first, plus, second, whole, pure_bind]
    rw [q61_third infos table mi mx si bi sx bx _ b1 a1 _ _ _ _ _ c _ _ _ lo hi' (by rw [seg]; simp only [rows61] at room; omega), seg, ← whole]
    have rest := next (out ++ rows61 words infos table c) (by simp only [List.length_append]; omega)
    simpa only [group.grouped, rows61, List.append_assoc] using rest

end JobLight
