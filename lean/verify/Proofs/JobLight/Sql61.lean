import Spec.JobLight
import Proofs.JobLight.Q61

/- The rows of `q61` are those of the SQL query. -/
namespace JobLight.Q61
open Blood JobLight

/-- The conditions of the query. -/
def Meets (t : S7) (mi r : S8) (c mk : S7) : Prop :=
  t.movie.toInt = mi.movie.toInt ∧ t.movie.toInt = r.movie.toInt ∧ t.movie.toInt = c.movie.toInt ∧ t.movie.toInt = mk.movie.toInt ∧
    mi.kind.toInt = 3 ∧ r.kind.toInt = 100

instance (t : S7) (mi r : S8) (c mk : S7) : Decidable (Meets t mi r c mk) := by unfold Meets; infer_instance

/-- The conditions, table by table. -/
theorem meets_iff (t : S7) (mi r : S8) (c mk : S7) : Meets t mi r c mk ↔
    (t.movie == c.movie) = true ∧ (mk.movie == c.movie) = true ∧
      (mi.kind == Int32.ofInt 3 && mi.movie == c.movie) = true ∧ (r.kind == Int32.ofInt 100 && r.movie == c.movie) = true := by
  have three : (Int32.ofInt 3).toInt = 3 := by decide
  have kind : (Int32.ofInt 100).toInt = 100 := by decide
  rw [Meets, Bool.and_eq_true, Bool.and_eq_true]
  simp only [beq_iff_eq, ← Int32.toInt_inj, three, kind]
  constructor
  · rintro ⟨a, b, c, d, e, f⟩
    exact ⟨c, d.symm.trans c, ⟨e, a.symm.trans c⟩, f, b.symm.trans c⟩
  · rintro ⟨c, d, ⟨e, a⟩, f, b⟩
    exact ⟨c.trans a.symm, c.trans b.symm, c, c.trans d.symm, e, f⟩

/-- The answer as nested loops. -/
theorem answer_eq (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) : answer61 titles infos ratings casts keywords =
    titles.flatMap fun t => infos.flatMap fun mi => ratings.flatMap fun r => casts.flatMap fun c => keywords.flatMap fun mk =>
      if Meets t mi r c mk then [(t.movie.toInt, mi.id.toInt, r.id.toInt, c.id.toInt, mk.id.toInt)] else [] := by
  rw [answer61]
  refine congrArg (titles.flatMap ·) (funext fun t => congrArg (infos.flatMap ·) (funext fun mi =>
    congrArg (ratings.flatMap ·) (funext fun r => congrArg (casts.flatMap ·) (funext fun c => ?_))))
  rw [filter_map_eq]
  refine congrArg (keywords.flatMap ·) (funext fun mk => ?_)
  by_cases h : Meets t mi r c mk
  · rw [if_pos h]; exact if_pos (decide_eq_true h)
  · rw [if_neg h]; exact if_neg fun d => h (of_decide_eq_true d)

theorem answer_perm (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) :
    ((rows titles infos ratings casts keywords).map row61).Perm (answer61 titles infos ratings casts keywords) := by
  rw [answer_eq]
  refine List.Perm.trans ?_ (flatMap_fourth titles infos ratings casts _).symm
  refine List.Perm.trans (List.Perm.of_eq ?_)
    (flatMap_congr_perm casts fun c _ => flatMap_congr_perm titles fun t _ => (flatMap_third infos ratings keywords _).symm)
  rw [rows, List.map_flatMap]
  refine congrArg (casts.flatMap ·) (funext fun c => ?_)
  symm
  rw [rowsOf, List.map_flatMap, of]
  refine flatMap_guard titles _ (fun t ht => ?_) (fun t ht => ?_)
  · rw [emitKeywords, List.map_flatMap, of]
    refine flatMap_guard keywords _ (fun mk hk => ?_) (fun mk hk => ?_)
    · rw [emitInfos, List.map_flatMap, flatMap_ofKind]
      refine flatMap_guard infos _ (fun mi hi => ?_) (fun mi hi => ?_)
      · rw [emit, List.map_map, List.map_eq_flatMap, flatMap_ofKind]
        refine flatMap_guard ratings _ (fun r hr => ?_) (fun r hr => ?_)
        · rw [if_pos ((meets_iff t mi r c mk).mpr ⟨ht, hk, hi, hr⟩)]
          simp only [Function.comp, row61, plain, beq_iff_eq.mp ht]
          rfl
        · exact if_neg fun h => Bool.false_ne_true (hr.symm.trans ((meets_iff t mi r c mk).mp h).2.2.2)
      · exact List.flatMap_eq_nil_iff.mpr fun r _ =>
          if_neg fun h => Bool.false_ne_true (hi.symm.trans ((meets_iff t mi r c mk).mp h).2.2.1)
    · exact List.flatMap_eq_nil_iff.mpr fun mi _ => List.flatMap_eq_nil_iff.mpr fun r _ =>
        if_neg fun h => Bool.false_ne_true (hk.symm.trans ((meets_iff t mi r c mk).mp h).2.1)
  · exact List.flatMap_eq_nil_iff.mpr fun mk _ => List.flatMap_eq_nil_iff.mpr fun mi _ => List.flatMap_eq_nil_iff.mpr fun r _ =>
      if_neg fun h => Bool.false_ne_true (ht.symm.trans ((meets_iff t mi r c mk).mp h).1)

theorem mem_answer {titles : List S7} {infos ratings : List S8} {casts keywords : List S7}
    {tup : DBTuple [.integer, .integer, .integer, .integer, .integer]} :
    tup ∈ answer61 titles infos ratings casts keywords ↔ ∃ t ∈ titles, ∃ mi ∈ infos, ∃ r ∈ ratings, ∃ c ∈ casts, ∃ mk ∈ keywords,
      Meets t mi r c mk ∧ (t.movie.toInt, mi.id.toInt, r.id.toInt, c.id.toInt, mk.id.toInt) = tup := by
  simp only [answer61, List.mem_flatMap, List.mem_map, List.mem_filter, decide_eq_true_eq, and_assoc, Meets]
  exact Iff.rfl

/-- The assignment that a row of each table gives. -/
def joined (t : S7) (mi r : S8) (c mk : S7) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "t.id"⟩, ⟨.integer, "t.production_year"⟩,
    ⟨.integer, "mi.movie_id"⟩, ⟨.integer, "mi.id"⟩, ⟨.integer, "mi.info_type_id"⟩,
    ⟨.integer, "mi_idx.movie_id"⟩, ⟨.integer, "mi_idx.id"⟩, ⟨.integer, "mi_idx.info_type_id"⟩,
    ⟨.integer, "ci.movie_id"⟩, ⟨.integer, "ci.id"⟩, ⟨.integer, "mk.movie_id"⟩, ⟨.integer, "mk.id"⟩])
    (t.movie.toInt, t.id.toInt, mi.movie.toInt, mi.id.toInt, mi.kind.toInt, r.movie.toInt, r.id.toInt, r.kind.toInt,
      c.movie.toInt, c.id.toInt, mk.movie.toInt, mk.id.toInt)

theorem mem_output (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) (tup : DBTuple (sorts query61)) :
    tup ∈ query61.output (database titles infos ratings casts companies keywords) ↔
      tup ∈ answer61 titles infos ratings casts keywords := by
  refine (Query.mem_output_assignment_iff query61 _ (by decide) ?rel tup).trans (Iff.trans ?_ mem_answer.symm)
  case rel =>
    intro η dom h a ha
    simp only [query61, satConj] at h
    simp only [query61, Form.atoms, List.append_nil, List.cons_append,
      List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl | rfl | rfl | rfl
    · exact h.1
    · exact h.2.1
    · exact h.2.2.1
    · exact h.2.2.2.1
    · exact h.2.2.2.2.1
  constructor
  · rintro ⟨η, h, rfl⟩
    simp only [query61, satConj] at h
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map] at h
    obtain ⟨⟨t, ht, et⟩, ⟨mi, hmi, emi⟩, ⟨r, hr, er⟩, ⟨c, hc, ec⟩, ⟨mk, hmk, emk⟩, same1, same2, same3, same4, kind1, kind2⟩ := h
    have et1 := congrArg Prod.fst et
    have emi1 := congrArg Prod.fst emi
    have emi2 := congrArg (fun x => x.2.1) emi
    have emi3 := congrArg (fun x => x.2.2) emi
    have er1 := congrArg Prod.fst er
    have er2 := congrArg (fun x => x.2.1) er
    have er3 := congrArg (fun x => x.2.2) er
    have ec1 := congrArg Prod.fst ec
    have ec2 := congrArg Prod.snd ec
    have emk1 := congrArg Prod.fst emk
    have emk2 := congrArg Prod.snd emk
    refine ⟨t, ht, mi, hmi, r, hr, c, hc, mk, hmk, ⟨et1.trans (same1.trans emi1.symm), et1.trans (same2.trans er1.symm),
      et1.trans (same3.trans ec1.symm), et1.trans (same4.trans emk1.symm), emi3.trans kind1, er3.trans kind2⟩, ?_⟩
    exact Prod.ext et1 (Prod.ext emi2 (Prod.ext er2 (Prod.ext ec2 emk2)))
  · rintro ⟨t, ht, mi, hmi, r, hr, c, hc, mk, hmk, ⟨same1, same2, same3, same4, kind1, kind2⟩, rfl⟩
    refine ⟨joined t mi r c mk, ?_, rfl⟩
    simp only [query61, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨t, ht, rfl⟩, ⟨mi, hmi, rfl⟩, ⟨r, hr, rfl⟩, ⟨c, hc, rfl⟩, ⟨mk, hmk, rfl⟩, same1, same2, same3, same4, kind1, kind2⟩

end JobLight.Q61

namespace JobLight

theorem q61Correct : Q61Correct := by
  intro titles infos ratings casts companies keywords ht hi hr hc hk ha
  have same := Q61.answer_perm titles infos ratings casts keywords
  have size := same.length_eq
  rw [List.length_map] at size
  obtain ⟨out, run, perm⟩ := Q61.run_eq titles infos ratings casts keywords ht hi hr hc hk (by rw [size]; exact ha)
  have all := (perm.map row61).trans same
  refine ⟨out, run, all, Finset.ext fun tup => ?_⟩
  exact (List.mem_toFinset.trans all.mem_iff).trans (Q61.mem_output titles infos ratings casts companies keywords tup).symm

end JobLight
