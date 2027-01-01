import Proofs.JobLight.Bag
import Proofs.JobLight.Marks

/- The loops of `q46`: for every marked cast the titles in its bucket, for these the infos in theirs, and for these the ratings. -/
namespace JobLight.Q46
open Blood JobLight

/-- The rows for one cast, one info and some ratings. -/
def emit (c mi : S7) (ratings : List S7) : List S3 := (of ratings c.movie).map fun r => ⟨c.movie, mi.id, r.id, c.id⟩

/-- The rows for one cast, some infos and some ratings. -/
def emitInfos (c : S7) (infos ratings : List S7) : List S3 := (of infos c.movie).flatMap fun mi => emit c mi ratings

/-- The rows for one cast, some titles, some infos and some ratings. -/
def rowsOf (c : S7) (titles infos ratings : List S7) : List S3 := (of titles c.movie).flatMap fun _ => emitInfos c infos ratings

/-- The ratings in the bucket, for one cast and one info. -/
theorem rating_loop (n : Nat) {gi : S11} {j : UInt64} {mi : S7} (hj : ∀ t, index t gi.rows.items j = pure mi) :
    ∀ (i stop : UInt64) (gr : S11) (c : S7) (out : List S3) (a b d e : UInt64) (gt : S11) (k kstop : UInt64) (casts : List S7) (s : S12),
    stop.toNat - i.toNat = n → stop.toNat ≤ gr.rows.items.length →
    out.length + (emit c mi (seg gr.rows.items i.toNat stop.toNat)).length < 2^64 →
    q46.b26 i stop gr c j gi ⟨out⟩ a b d e gt k kstop casts s =
      q46.b18 a b gi c gr ⟨out ++ emit c mi (seg gr.rows.items i.toNat stop.toNat)⟩ d e gt k kstop casts s := by
  induction n with
  | zero =>
    intro i stop gr c out a b d e gt k kstop casts s hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q46.b26, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q46.b36, emit, of, List.filter_nil, List.map_nil, List.append_nil]
  | succ n ih =>
    intro i stop gr c out a b d e gt k kstop casts s hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gr.rows.items.length := by omega
    have next (out' : List S3) := ih (UInt64.ofNat (i.toNat + 1)) stop gr c out' a b d e gt k kstop casts s (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q46.b26]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q46.b34]
    by_cases same : (gr.rows.items[i.toNat].movie == c.movie) = true
    · simp only [emit, of, List.filter_cons, same, if_true, List.map_cons, List.length_cons] at ho next ⊢
      simp only [hj, pure_bind]
      rw [push_eq (by omega)]
      simp only [pure_bind]
      rw [next _ (by rw [List.length_append, List.length_singleton]; omega), List.append_assoc, List.singleton_append]
    · simp only [emit, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The infos in the bucket, for one cast. -/
theorem info_loop (n : Nat) {gr : S11} {ratings : List S7} (hr : Grouped gr ratings) :
    ∀ (i stop : UInt64) (gi : S11) (c : S7) (out : List S3) (d e : UInt64) (gt : S11) (k kstop : UInt64) (casts : List S7) (s : S12),
    stop.toNat - i.toNat = n → stop.toNat ≤ gi.rows.items.length →
    out.length + (emitInfos c (seg gi.rows.items i.toNat stop.toNat) (part gr c.movie)).length < 2^64 →
    q46.b18 i stop gi c gr ⟨out⟩ d e gt k kstop casts s =
      q46.b10 d e gt c gi gr ⟨out ++ emitInfos c (seg gi.rows.items i.toNat stop.toNat) (part gr c.movie)⟩ k kstop casts s := by
  induction n with
  | zero =>
    intro i stop gi c out d e gt k kstop casts s hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q46.b18, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q46.b38, emitInfos, of, List.filter_nil, List.flatMap_nil,
      List.append_nil]
  | succ n ih =>
    intro i stop gi c out d e gt k kstop casts s hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gi.rows.items.length := by omega
    have next (out' : List S3) := ih (UInt64.ofNat (i.toNat + 1)) stop gi c out' d e gt k kstop casts s (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q46.b18]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q46.b36]
    by_cases same : (gi.rows.items[i.toNat].movie == c.movie) = true
    · simp only [emitInfos, of, List.filter_cons, same, if_true, List.flatMap_cons, List.length_append] at ho next ⊢
      simp only [bucket_eq, hr.first_eq, hr.next_eq, hr.last_eq, pure_bind]
      rw [rating_loop _ (fun t => index_eq here) _ _ gr c out _ _ _ _ _ _ _ _ _ rfl (hr.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]
    · simp only [emitInfos, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The titles in the bucket, for one cast. -/
theorem title_loop (n : Nat) {gi gr : S11} {infos ratings : List S7} (hi' : Grouped gi infos) (hr : Grouped gr ratings) :
    ∀ (i stop : UInt64) (gt : S11) (c : S7) (out : List S3) (k kstop : UInt64) (casts : List S7) (s : S12),
    stop.toNat - i.toNat = n → stop.toNat ≤ gt.rows.items.length →
    out.length + (rowsOf c (seg gt.rows.items i.toNat stop.toNat) (part gi c.movie) (part gr c.movie)).length < 2^64 →
    q46.b10 i stop gt c gi gr ⟨out⟩ k kstop casts s =
      q46.b1 k kstop casts s ⟨out ++ rowsOf c (seg gt.rows.items i.toNat stop.toNat) (part gi c.movie) (part gr c.movie)⟩ gt gi gr := by
  induction n with
  | zero =>
    intro i stop gt c out k kstop casts s hi _ _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [q46.b10, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, q46.b4, rowsOf, of, List.filter_nil, List.flatMap_nil, List.append_nil]
  | succ n ih =>
    intro i stop gt c out k kstop casts s hi hs ho
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < gt.rows.items.length := by omega
    have next (out' : List S3) := ih (UInt64.ofNat (i.toNat + 1)) stop gt c out' k kstop casts s (by rw [step_eq less]; omega) hs
    simp only [step_eq less] at next
    rw [seg_cons (by omega) hs] at ho ⊢
    rw [q46.b10]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, q46.b38]
    by_cases same : (gt.rows.items[i.toNat].movie == c.movie) = true
    · simp only [rowsOf, of, List.filter_cons, same, if_true, List.flatMap_cons, List.length_append] at ho next ⊢
      simp only [bucket_eq, hi'.first_eq, hi'.next_eq, hi'.last_eq, pure_bind]
      rw [info_loop _ hr _ _ gi c out _ _ _ _ _ _ _ rfl (hi'.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]
    · simp only [rowsOf, of, List.filter_cons, same, if_false, Bool.false_eq_true] at ho next ⊢
      exact next _ ho

/-- The casts. One whose bit is clear has no title, so no row. -/
theorem cast_loop (n : Nat) {gt gi gr : S11} {s : S12} {titles infos ratings : List S7} (ht : Grouped gt titles) (hi' : Grouped gi infos)
    (hr : Grouped gr ratings) (hm : Marked s titles) : ∀ (i : UInt64) (casts : List S7) (out : List S3),
    i.toNat + n = casts.length → casts.length < 2^64 →
    out.length + ((seg casts i.toNat casts.length).flatMap fun c =>
      rowsOf c (part gt c.movie) (part gi c.movie) (part gr c.movie)).length < 2^64 →
    q46.b1 i (UInt64.ofNat casts.length) casts s ⟨out⟩ gt gi gr = pure ⟨out ++ (seg casts i.toNat casts.length).flatMap fun c =>
      rowsOf c (part gt c.movie) (part gi c.movie) (part gr c.movie)⟩ := by
  induction n with
  | zero =>
    intro i casts out hi hx _
    have done : ¬ i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [q46.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, List.flatMap_nil, List.append_nil]
  | succ n ih =>
    intro i casts out hi hx ho
    have less : i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < casts.length := by omega
    have next (out' : List S3) := ih (UInt64.ofNat (i.toNat + 1)) casts out' (by rw [step_eq less]; omega) hx
    simp only [step_eq less] at next
    rw [seg_cons here (le_refl _)] at ho ⊢
    simp only [List.flatMap_cons, List.length_append] at ho ⊢
    obtain ⟨b, eb, hb⟩ := marked_eq hm casts[i.toNat].movie
    rw [q46.b1]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, eb]
    cases b
    · have none : of (part gt casts[i.toNat].movie) casts[i.toNat].movie = [] := by
        have p := ht.rows casts[i.toNat].movie
        have gone : of titles casts[i.toNat].movie = [] := of_eq_nil (by simpa using hb)
        rw [← of, ← of, gone] at p
        exact p.eq_nil
      simp only [Bool.not_false, if_true, q46.b4, rowsOf, none, List.flatMap_nil, List.nil_append, pure_bind, List.length_nil, Nat.zero_add] at ho ⊢
      exact next _ ho
    · simp only [Bool.not_true, Bool.false_eq_true, if_false, bucket_eq, ht.first_eq, ht.next_eq, ht.last_eq, pure_bind]
      rw [title_loop _ hi' hr _ _ gt _ out _ _ _ _ rfl (ht.last_le _) (by rw [← part]; omega), ← part,
        next _ (by rw [List.length_append]; omega), List.append_assoc]

/-- The titles that the query asks for. -/
def asked (titles : List S7) : List S7 := titles.filter fun x => decide (x.id ≥ Int32.ofInt 2009) && decide (x.id ≤ Int32.ofInt 2013)

/-- The rows for one cast, as a join of the tables themselves. -/
theorem rows_perm {gt gi gr : S11} {titles infos ratings : List S7} (hr : Grouped gr (semi ratings titles))
    (hi : Grouped gi (semi infos (semi ratings titles))) (ht : Grouped gt (semi titles (semi infos (semi ratings titles)))) (c : S7) :
    (rowsOf c (part gt c.movie) (part gi c.movie) (part gr c.movie)).Perm (rowsOf c titles infos ratings) := by
  have a : (rowsOf c (part gt c.movie) (part gi c.movie) (part gr c.movie)).Perm
      (rowsOf c (semi titles (semi infos (semi ratings titles))) (semi infos (semi ratings titles)) (semi ratings titles)) :=
    flatMap_perm (ht.rows _) fun _ => flatMap_perm (hi.rows _) fun _ => (hr.rows _).map _
  refine a.trans (List.Perm.of_eq ?_)
  simp only [rowsOf, emitInfos, emit, of_semi, occurs_semi]
  cases ot : occurs titles c.movie
  · simp [of_eq_nil ot]
  · cases oi : occurs infos c.movie
    · simp [of_eq_nil oi]
    · cases or : occurs ratings c.movie
      · simp [of_eq_nil or]
      · simp

/-- The join's rows, for every cast. -/
def rows (titles : List S7) (infos ratings : List S8) (casts : List S7) : List S3 :=
  casts.flatMap fun c => rowsOf c (asked titles) (ofKind infos (Int32.ofInt 3)) (ofKind ratings (Int32.ofInt 101))

/-- `q46` ends without a trap, with the bag of the join's rows. -/
theorem run_eq (titles : List S7) (infos ratings : List S8) (casts : List S7) (ht : titles.length < 2^64) (hi : infos.length < 2^64)
    (hr : ratings.length < 2^64) (hc : casts.length < 2^64) (ho : (rows titles infos ratings casts).length < 2^64) :
    ∃ out, q46.run titles infos ratings casts = pure out ∧ out.items.Perm (rows titles infos ratings casts) := by
  have lt : (asked titles).length < 2^64 := lt_of_le_of_lt (List.length_filter_le _ _) ht
  generalize eR : semi (ofKind ratings (Int32.ofInt 101)) (asked titles) = R
  have lr : R.length < 2^64 := by rw [← eR]; exact lt_of_le_of_lt ((semi_length _ _).trans (ofKind_length _ _)) hr
  generalize eI : semi (ofKind infos (Int32.ofInt 3)) R = I
  have li : I.length < 2^64 := by rw [← eI]; exact lt_of_le_of_lt ((semi_length _ _).trans (ofKind_length _ _)) hi
  generalize eT : semi (asked titles) I = T
  have lt' : T.length < 2^64 := by rw [← eT]; exact lt_of_le_of_lt (semi_length _ _) lt
  obtain ⟨g, eg, hg⟩ := group_eq _ lt
  obtain ⟨gr, egr, hgr⟩ := group_eq _ lr
  obtain ⟨gi, egi, hgi⟩ := group_eq _ li
  obtain ⟨gt, egt, hgt⟩ := group_eq _ lt'
  obtain ⟨s, es, hs⟩ := marks_eq _ lt'
  have same : (casts.flatMap fun c => rowsOf c (part gt c.movie) (part gi c.movie) (part gr c.movie)).Perm (rows titles infos ratings casts) :=
    flatMap_congr_perm casts fun c _ => by subst eR eI eT; exact rows_perm hgr hgi hgt c
  refine ⟨⟨casts.flatMap fun c => rowsOf c (part gt c.movie) (part gi c.movie) (part gr c.movie)⟩, ?_, same⟩
  unfold q46.run
  simp only [pure_bind, between_eq titles _ _ ht]
  rw [← asked, length_eq lt]
  simp only [pure_bind, slice_all lt, eg, reduced_kind_eq hg _ ratings hr, ofKind_semi, eR]
  rw [length_eq lr]
  simp only [pure_bind, slice_all lr, egr, reduced_kind_eq hgr _ infos hi, ofKind_semi, eI]
  rw [length_eq li]
  simp only [pure_bind, slice_all li, egi, reduced_eq hgi _ lt]
  rw [← semi, eT, length_eq lt']
  simp only [pure_bind, slice_all lt', egt, es, length_eq hc]
  rw [cast_loop casts.length hgt hgi hgr hs _ casts [] (by rw [zero64]; omega) hc
    (by rw [zero64, seg_all, same.length_eq]; simpa using ho), zero64, seg_all, List.nil_append]

end JobLight.Q46
