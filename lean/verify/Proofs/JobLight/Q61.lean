import Proofs.JobLight.Bag

/- The loops of `q61`: for every cast the titles in its bucket, for these the keywords in theirs, then the infos, then the ratings. -/
namespace JobLight.Q61
open Blood JobLight

/-- The rows for one cast, one keyword, one info and some ratings. -/
def emit (c mk mi : S7) (ratings : List S7) : List S5 := (of ratings c.movie).map fun r => ⟨c.movie, mi.id, r.id, c.id, mk.id⟩

/-- The rows for one cast, one keyword, some infos and some ratings. -/
def emitInfos (c mk : S7) (infos ratings : List S7) : List S5 := (of infos c.movie).flatMap fun mi => emit c mk mi ratings

/-- The rows for one cast, some keywords, some infos and some ratings. -/
def emitKeywords (c : S7) (keywords infos ratings : List S7) : List S5 :=
  (of keywords c.movie).flatMap fun mk => emitInfos c mk infos ratings

/-- The rows for one cast and some rows of the other tables. -/
def rowsOf (c : S7) (titles keywords infos ratings : List S7) : List S5 :=
  (of titles c.movie).flatMap fun _ => emitKeywords c keywords infos ratings

/-- The ratings in the bucket, for one cast, one keyword and one info. -/
theorem rating_loop (n : Nat) {gi gk : S11} {j l : UInt64} {mi mk : S7} (hj : ∀ t, index t gi.rows.items j = pure mi)
    (hl : ∀ t, index t gk.rows.items l = pure mk) : ∀ (i stop : UInt64) (gr : S11) (c : S7) (out : List S5) (a b d e f g : UInt64) (gt : S11)
    (k kstop : UInt64) (casts : List S7),
    stop.toNat - i.toNat = n → stop.toNat ≤ gr.rows.items.length →
    out.length + (emit c mk mi (seg gr.rows.items i.toNat stop.toNat)).length < 2^64 →
    q61.b30 i stop gr c j gi l gk ⟨out⟩ a b d e f g gt k kstop casts =
      q61.b22 a b gi c gr l gk ⟨out ++ emit c mk mi (seg gr.rows.items i.toNat stop.toNat)⟩ d e f g gt k kstop casts := by
  induction n with
  | zero =>
    intro i stop gr c out a b d e f g gt k kstop casts hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q61.b30, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q61.b40, emit, of, List.filter_nil, List.map_nil, List.append_nil]
  | succ n ih =>
    intro i stop gr c out a b d e f g gt k kstop casts hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gr.rows.items.length := by omega
    have next (out' : List S5) := ih (UInt64.ofNat (i.toNat + 1)) stop gr c out' a b d e f g gt k kstop casts (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q61.b30]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q61.b38]
    by_cases same : (gr.rows.items[i.toNat].movie == c.movie) = true
    · simp only [emit, of, List.filter_cons, same, if_true, List.map_cons, List.length_cons] at ho next ⊢
      simp only [hj, hl, pure_bind]
      rw [push_eq (by omega)]
      simp only [pure_bind]
      rw [next _ (by rw [List.length_append, List.length_singleton]; omega), List.append_assoc, List.singleton_append]
    · simp only [emit, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The infos in the bucket, for one cast and one keyword. -/
theorem info_loop (n : Nat) {gr gk : S11} {ratings : List S7} (hr : Grouped gr ratings) {l : UInt64} {mk : S7}
    (hl : ∀ t, index t gk.rows.items l = pure mk) : ∀ (i stop : UInt64) (gi : S11) (c : S7) (out : List S5) (d e f g : UInt64) (gt : S11)
    (k kstop : UInt64) (casts : List S7),
    stop.toNat - i.toNat = n → stop.toNat ≤ gi.rows.items.length →
    out.length + (emitInfos c mk (seg gi.rows.items i.toNat stop.toNat) (part gr c.movie)).length < 2^64 →
    q61.b22 i stop gi c gr l gk ⟨out⟩ d e f g gt k kstop casts =
      q61.b14 d e gk c gi gr ⟨out ++ emitInfos c mk (seg gi.rows.items i.toNat stop.toNat) (part gr c.movie)⟩ f g gt k kstop casts := by
  induction n with
  | zero =>
    intro i stop gi c out d e f g gt k kstop casts hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q61.b22, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q61.b42, emitInfos, of, List.filter_nil, List.flatMap_nil,
      List.append_nil]
  | succ n ih =>
    intro i stop gi c out d e f g gt k kstop casts hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gi.rows.items.length := by omega
    have next (out' : List S5) := ih (UInt64.ofNat (i.toNat + 1)) stop gi c out' d e f g gt k kstop casts (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q61.b22]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q61.b40]
    by_cases same : (gi.rows.items[i.toNat].movie == c.movie) = true
    · simp only [emitInfos, of, List.filter_cons, same, if_true, List.flatMap_cons, List.length_append] at ho next ⊢
      simp only [bucket_eq, hr.first_eq, hr.next_eq, hr.last_eq, pure_bind]
      rw [rating_loop _ (fun t => index_eq here) hl _ _ gr c out _ _ _ _ _ _ _ _ _ _ rfl (hr.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]
    · simp only [emitInfos, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The keywords in the bucket, for one cast. -/
theorem keyword_loop (n : Nat) {gi gr : S11} {infos ratings : List S7} (hi' : Grouped gi infos) (hr : Grouped gr ratings) :
    ∀ (i stop : UInt64) (gk : S11) (c : S7)
    (out : List S5) (f g : UInt64) (gt : S11) (k kstop : UInt64) (casts : List S7),
    stop.toNat - i.toNat = n → stop.toNat ≤ gk.rows.items.length →
    out.length + (emitKeywords c (seg gk.rows.items i.toNat stop.toNat) (part gi c.movie) (part gr c.movie)).length < 2^64 →
    q61.b14 i stop gk c gi gr ⟨out⟩ f g gt k kstop casts =
      q61.b6 f g gt c gk gi gr ⟨out ++ emitKeywords c (seg gk.rows.items i.toNat stop.toNat) (part gi c.movie) (part gr c.movie)⟩ k kstop casts := by
  induction n with
  | zero =>
    intro i stop gk c out f g gt k kstop casts hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q61.b14, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q61.b44, emitKeywords, of, List.filter_nil, List.flatMap_nil,
      List.append_nil]
  | succ n ih =>
    intro i stop gk c out f g gt k kstop casts hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gk.rows.items.length := by omega
    have next (out' : List S5) := ih (UInt64.ofNat (i.toNat + 1)) stop gk c out' f g gt k kstop casts (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q61.b14]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q61.b42]
    by_cases same : (gk.rows.items[i.toNat].movie == c.movie) = true
    · simp only [emitKeywords, of, List.filter_cons, same, if_true, List.flatMap_cons, List.length_append] at ho next ⊢
      simp only [bucket_eq, hi'.first_eq, hi'.next_eq, hi'.last_eq, pure_bind]
      rw [info_loop _ hr (fun t => index_eq here) _ _ gi c out _ _ _ _ _ _ _ _ rfl (hi'.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]
    · simp only [emitKeywords, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The titles in the bucket, for one cast. -/
theorem title_loop (n : Nat) {gk gi gr : S11} {keywords infos ratings : List S7} (hk : Grouped gk keywords) (hi' : Grouped gi infos)
    (hr : Grouped gr ratings) : ∀ (i stop : UInt64) (gt : S11) (c : S7) (out : List S5) (k kstop : UInt64) (casts : List S7),
    stop.toNat - i.toNat = n → stop.toNat ≤ gt.rows.items.length →
    out.length + (rowsOf c (seg gt.rows.items i.toNat stop.toNat) (part gk c.movie) (part gi c.movie) (part gr c.movie)).length < 2^64 →
    q61.b6 i stop gt c gk gi gr ⟨out⟩ k kstop casts =
      q61.b1 k kstop casts gt gk gi gr ⟨out ++ rowsOf c (seg gt.rows.items i.toNat stop.toNat) (part gk c.movie)
        (part gi c.movie) (part gr c.movie)⟩ := by
  induction n with
  | zero =>
    intro i stop gt c out k kstop casts hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q61.b6, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, rowsOf, of, List.filter_nil, List.flatMap_nil, List.append_nil]
  | succ n ih =>
    intro i stop gt c out k kstop casts hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gt.rows.items.length := by omega
    have next (out' : List S5) := ih (UInt64.ofNat (i.toNat + 1)) stop gt c out' k kstop casts (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q61.b6]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q61.b44]
    by_cases same : (gt.rows.items[i.toNat].movie == c.movie) = true
    · simp only [rowsOf, of, List.filter_cons, same, if_true, List.flatMap_cons, List.length_append] at ho next ⊢
      simp only [bucket_eq, hk.first_eq, hk.next_eq, hk.last_eq, pure_bind]
      rw [keyword_loop _ hi' hr _ _ gk c out _ _ _ _ _ _ rfl (hk.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]
    · simp only [rowsOf, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The casts. -/
theorem cast_loop (n : Nat) {gt gk gi gr : S11} {titles keywords infos ratings : List S7} (ht : Grouped gt titles) (hk : Grouped gk keywords)
    (hi' : Grouped gi infos) (hr : Grouped gr ratings) : ∀ (i : UInt64) (casts : List S7) (out : List S5),
    i.toNat + n = casts.length → casts.length < 2^64 →
    out.length + ((seg casts i.toNat casts.length).flatMap fun c =>
      rowsOf c (part gt c.movie) (part gk c.movie) (part gi c.movie) (part gr c.movie)).length < 2^64 →
    q61.b1 i (UInt64.ofNat casts.length) casts gt gk gi gr ⟨out⟩ = pure ⟨out ++ (seg casts i.toNat casts.length).flatMap fun c =>
      rowsOf c (part gt c.movie) (part gk c.movie) (part gi c.movie) (part gr c.movie)⟩ := by
  induction n with
  | zero =>
    intro i casts out hi hx _
    have done : ¬ i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [q61.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, List.flatMap_nil, List.append_nil]
  | succ n ih =>
    intro i casts out hi hx ho
    have less : i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < casts.length := by omega
    have next (out' : List S5) := ih (UInt64.ofNat (i.toNat + 1)) casts out' (by rw [step_eq less]; omega) hx
    simp only [step_eq less] at next
    rw [seg_cons here (le_refl _)] at ho ⊢
    simp only [List.flatMap_cons, List.length_append] at ho ⊢
    rw [q61.b1]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, bucket_eq, ht.first_eq, ht.next_eq, ht.last_eq]
    rw [title_loop _ hk hi' hr _ _ gt _ out _ _ _ rfl (ht.last_le _) (by rw [← part]; omega), ← part,
      next _ (by rw [List.length_append]; omega), List.append_assoc]

/-- The rows for one cast, as a join of the tables themselves. -/
theorem rows_perm {gt gk gi gr : S11} {titles keywords infos ratings : List S7} (hr : Grouped gr (semi ratings titles))
    (hi : Grouped gi (semi infos (semi ratings titles))) (hk : Grouped gk (semi keywords (semi infos (semi ratings titles))))
    (ht : Grouped gt (semi titles (semi keywords (semi infos (semi ratings titles))))) (c : S7) :
    (rowsOf c (part gt c.movie) (part gk c.movie) (part gi c.movie) (part gr c.movie)).Perm (rowsOf c titles keywords infos ratings) := by
  have a : (rowsOf c (part gt c.movie) (part gk c.movie) (part gi c.movie) (part gr c.movie)).Perm
      (rowsOf c (semi titles (semi keywords (semi infos (semi ratings titles)))) (semi keywords (semi infos (semi ratings titles)))
        (semi infos (semi ratings titles)) (semi ratings titles)) :=
    flatMap_perm (ht.rows _) fun _ => flatMap_perm (hk.rows _) fun _ => flatMap_perm (hi.rows _) fun _ => (hr.rows _).map _
  refine a.trans (List.Perm.of_eq ?_)
  simp only [rowsOf, emitKeywords, emitInfos, emit, of_semi, occurs_semi]
  cases ot : occurs titles c.movie
  · simp [of_eq_nil ot]
  · cases ok : occurs keywords c.movie
    · simp [of_eq_nil ok]
    · cases oi : occurs infos c.movie
      · simp [of_eq_nil oi]
      · cases or : occurs ratings c.movie
        · simp [of_eq_nil or]
        · simp

/-- The join's rows, for every cast. -/
def rows (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) : List S5 :=
  casts.flatMap fun c => rowsOf c titles keywords (ofKind infos (Int32.ofInt 3)) (ofKind ratings (Int32.ofInt 100))

/-- `q61` ends without a trap, with the bag of the join's rows. -/
theorem run_eq (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) (ht : titles.length < 2^64)
    (hi : infos.length < 2^64) (hr : ratings.length < 2^64) (hc : casts.length < 2^64) (hk : keywords.length < 2^64)
    (ho : (rows titles infos ratings casts keywords).length < 2^64) :
    ∃ out, q61.run titles infos ratings casts keywords = pure out ∧ out.items.Perm (rows titles infos ratings casts keywords) := by
  generalize eR : semi (ofKind ratings (Int32.ofInt 100)) titles = R
  have lr : R.length < 2^64 := by rw [← eR]; exact lt_of_le_of_lt ((semi_length _ _).trans (ofKind_length _ _)) hr
  generalize eI : semi (ofKind infos (Int32.ofInt 3)) R = I
  have li : I.length < 2^64 := by rw [← eI]; exact lt_of_le_of_lt ((semi_length _ _).trans (ofKind_length _ _)) hi
  generalize eK : semi keywords I = K
  have lk : K.length < 2^64 := by rw [← eK]; exact lt_of_le_of_lt (semi_length _ _) hk
  generalize eT : semi titles K = T
  have lt : T.length < 2^64 := by rw [← eT]; exact lt_of_le_of_lt (semi_length _ _) ht
  obtain ⟨g, eg, hg⟩ := group_eq _ ht
  obtain ⟨gr, egr, hgr⟩ := group_eq _ lr
  obtain ⟨gi, egi, hgi⟩ := group_eq _ li
  obtain ⟨gk, egk, hgk⟩ := group_eq _ lk
  obtain ⟨gt, egt, hgt⟩ := group_eq _ lt
  have same : (casts.flatMap fun c => rowsOf c (part gt c.movie) (part gk c.movie) (part gi c.movie) (part gr c.movie)).Perm
      (rows titles infos ratings casts keywords) :=
    flatMap_congr_perm casts fun c _ => by subst eR eI eK eT; exact rows_perm hgr hgi hgk hgt c
  refine ⟨⟨casts.flatMap fun c => rowsOf c (part gt c.movie) (part gk c.movie) (part gi c.movie) (part gr c.movie)⟩, ?_, same⟩
  unfold q61.run
  simp only [pure_bind, eg, reduced_kind_eq hg _ ratings hr, ofKind_semi, eR]
  rw [length_eq lr]
  simp only [pure_bind, slice_all lr, egr, reduced_kind_eq hgr _ infos hi, ofKind_semi, eI]
  rw [length_eq li]
  simp only [pure_bind, slice_all li, egi, reduced_eq hgi _ hk]
  rw [← semi, eK, length_eq lk]
  simp only [pure_bind, slice_all lk, egk, reduced_eq hgk _ ht]
  rw [← semi, eT, length_eq lt]
  simp only [pure_bind, slice_all lt, egt, length_eq hc]
  rw [cast_loop casts.length hgt hgk hgi hgr _ casts [] (by rw [zero64]; omega) hc
    (by rw [zero64, seg_all, same.length_eq]; simpa using ho), zero64, seg_all, List.nil_append]

end JobLight.Q61
