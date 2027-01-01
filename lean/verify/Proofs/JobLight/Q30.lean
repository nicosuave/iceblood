import Proofs.JobLight.Bag

/- The loops of `q30`: for every cast the titles in its bucket, and for these the companies in theirs. -/
namespace JobLight.Q30
open Blood JobLight

/-- The rows for one cast and some companies. -/
def emit (c : S7) (companies : List S7) : List S1 := (of companies c.movie).map fun mc => ⟨c.movie, c.id, mc.id⟩

/-- The rows for one cast, some titles and some companies. -/
def rowsOf (c : S7) (titles companies : List S7) : List S1 := (of titles c.movie).flatMap fun _ => emit c companies

theorem company_loop (n : Nat) : ∀ (i stop : UInt64) (gc : S11) (c : S7) (out : List S1) (j jstop : UInt64) (gt : S11)
    (k kstop : UInt64) (casts : List S7), stop.toNat - i.toNat = n → stop.toNat ≤ gc.rows.items.length →
    out.length + (emit c (seg gc.rows.items i.toNat stop.toNat)).length < 2^64 →
    q30.b14 i stop gc c ⟨out⟩ j jstop gt k kstop casts =
      q30.b6 j jstop gt c gc ⟨out ++ emit c (seg gc.rows.items i.toNat stop.toNat)⟩ k kstop casts := by
  induction n with
  | zero =>
    intro i stop gc c out j jstop gt k kstop casts hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q30.b14, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q30.b24, emit, of, List.filter_nil, List.map_nil, List.append_nil]
  | succ n ih =>
    intro i stop gc c out j jstop gt k kstop casts hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gc.rows.items.length := by omega
    have next (out' : List S1) := ih (UInt64.ofNat (i.toNat + 1)) stop gc c out' j jstop gt k kstop casts (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q30.b14]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q30.b22]
    by_cases same : (gc.rows.items[i.toNat].movie == c.movie) = true
    · simp only [emit, of, List.filter_cons, same, if_true, List.map_cons, List.length_cons] at ho next ⊢
      rw [push_eq (by omega)]
      simp only [pure_bind]
      rw [next _ (by rw [List.length_append, List.length_singleton]; omega), List.append_assoc, List.singleton_append]
    · simp only [emit, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

theorem title_loop (n : Nat) {gc : S11} {companies : List S7} (hc : Grouped gc companies) : ∀ (i stop : UInt64) (gt : S11) (c : S7)
    (out : List S1) (k kstop : UInt64) (casts : List S7), stop.toNat - i.toNat = n → stop.toNat ≤ gt.rows.items.length →
    out.length + (rowsOf c (seg gt.rows.items i.toNat stop.toNat) (part gc c.movie)).length < 2^64 →
    q30.b6 i stop gt c gc ⟨out⟩ k kstop casts =
      q30.b1 k kstop casts gt gc ⟨out ++ rowsOf c (seg gt.rows.items i.toNat stop.toNat) (part gc c.movie)⟩ := by
  induction n with
  | zero =>
    intro i stop gt c out k kstop casts hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q30.b6, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, rowsOf, of, List.filter_nil, List.flatMap_nil, List.append_nil]
  | succ n ih =>
    intro i stop gt c out k kstop casts hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gt.rows.items.length := by omega
    have next (out' : List S1) := ih (UInt64.ofNat (i.toNat + 1)) stop gt c out' k kstop casts (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q30.b6]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q30.b24]
    by_cases same : (gt.rows.items[i.toNat].movie == c.movie) = true
    · simp only [rowsOf, of, List.filter_cons, same, if_true, List.flatMap_cons, List.length_append] at ho next ⊢
      simp only [bucket_eq, hc.first_eq, hc.next_eq, hc.last_eq, pure_bind]
      rw [company_loop _ _ _ gc c out _ _ _ _ _ _ rfl (hc.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]
    · simp only [rowsOf, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

theorem cast_loop (n : Nat) {gt gc : S11} {titles companies : List S7} (ht : Grouped gt titles) (hc : Grouped gc companies) :
    ∀ (i : UInt64) (casts : List S7) (out : List S1), i.toNat + n = casts.length → casts.length < 2^64 →
    out.length + ((seg casts i.toNat casts.length).flatMap fun c => rowsOf c (part gt c.movie) (part gc c.movie)).length < 2^64 →
    q30.b1 i (UInt64.ofNat casts.length) casts gt gc ⟨out⟩ =
      pure ⟨out ++ (seg casts i.toNat casts.length).flatMap fun c => rowsOf c (part gt c.movie) (part gc c.movie)⟩ := by
  induction n with
  | zero =>
    intro i casts out hi hx _
    have done : ¬ i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [q30.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, List.flatMap_nil, List.append_nil]
  | succ n ih =>
    intro i casts out hi hx ho
    have less : i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < casts.length := by omega
    have next (out' : List S1) := ih (UInt64.ofNat (i.toNat + 1)) casts out' (by rw [step_eq less]; omega) hx
    simp only [step_eq less] at next
    rw [seg_cons here (le_refl _)] at ho ⊢
    simp only [List.flatMap_cons, List.length_append] at ho ⊢
    rw [q30.b1]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, bucket_eq, ht.first_eq, ht.next_eq, ht.last_eq]
    rw [title_loop _ hc _ _ gt _ out _ _ _ rfl (ht.last_le _) (by rw [← part]; omega), ← part,
      next _ (by rw [List.length_append]; omega), List.append_assoc]

/-- The titles that the query asks for. -/
def asked (titles : List S7) : List S7 := titles.filter fun x => decide (x.id ≥ Int32.ofInt 1991) && decide (x.id ≤ Int32.ofInt 2147483647)

/-- The rows for one cast, as a join of the tables themselves. -/
theorem rows_perm {gt gc : S11} {titles companies : List S7} (hc : Grouped gc (semi companies titles))
    (ht : Grouped gt (semi titles (semi companies titles))) (c : S7) :
    (rowsOf c (part gt c.movie) (part gc c.movie)).Perm (rowsOf c titles companies) := by
  have a : (rowsOf c (part gt c.movie) (part gc c.movie)).Perm (rowsOf c (semi titles (semi companies titles)) (semi companies titles)) :=
    flatMap_perm (ht.rows _) fun _ => (hc.rows _).map _
  refine a.trans (List.Perm.of_eq ?_)
  simp only [rowsOf, emit, of_semi, occurs_semi]
  cases ot : occurs titles c.movie
  · simp [of_eq_nil ot]
  · cases oc : occurs companies c.movie
    · simp [of_eq_nil oc]
    · simp

/-- The join's rows, for every cast. -/
def rows (titles casts companies : List S7) : List S1 := casts.flatMap fun c => rowsOf c (asked titles) companies

/-- `q30` ends without a trap, with the bag of the join's rows. -/
theorem run_eq (titles casts companies : List S7) (ht : titles.length < 2^64) (hc : casts.length < 2^64) (hm : companies.length < 2^64)
    (hr : (rows titles casts companies).length < 2^64) :
    ∃ out, q30.run titles casts companies = pure out ∧ out.items.Perm (rows titles casts companies) := by
  have lt : (asked titles).length < 2^64 := lt_of_le_of_lt (List.length_filter_le _ _) ht
  have lm : (semi companies (asked titles)).length < 2^64 := lt_of_le_of_lt (semi_length _ _) hm
  have lt' : (semi (asked titles) (semi companies (asked titles))).length < 2^64 := lt_of_le_of_lt (semi_length _ _) lt
  obtain ⟨g, eg, hg⟩ := group_eq _ lt
  obtain ⟨gc, egc, hgc⟩ := group_eq _ lm
  obtain ⟨gt, egt, hgt⟩ := group_eq _ lt'
  have same : (casts.flatMap fun c => rowsOf c (part gt c.movie) (part gc c.movie)).Perm (rows titles casts companies) :=
    flatMap_congr_perm casts fun c _ => rows_perm hgc hgt c
  refine ⟨⟨casts.flatMap fun c => rowsOf c (part gt c.movie) (part gc c.movie)⟩, ?_, same⟩
  unfold q30.run
  simp only [pure_bind, between_eq titles _ _ ht]
  rw [← asked, length_eq lt]
  simp only [pure_bind, slice_all lt, eg, reduced_eq hg companies hm]
  rw [← semi, length_eq lm]
  simp only [pure_bind, slice_all lm, egc, reduced_eq hgc _ lt]
  rw [← semi, length_eq lt']
  simp only [pure_bind, slice_all lt', egt, length_eq hc]
  rw [cast_loop casts.length hgt hgc _ casts [] (by rw [zero64]; omega) hc
    (by rw [zero64, seg_all, same.length_eq]; simpa using hr), zero64, seg_all, List.nil_append]

end JobLight.Q30
