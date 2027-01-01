import Spec.JobLight
import Proofs.JobLight.Q46

/- The rows of `q46` are those of the SQL query. -/
namespace JobLight.Q46
open Blood JobLight

theorem asked_iff (t : S7) : (decide (t.id ≥ Int32.ofInt 2009) && decide (t.id ≤ Int32.ofInt 2013)) = true ↔
    t.id.toInt > 2008 ∧ t.id.toInt < 2014 := by
  have low : (Int32.ofInt 2009).toInt = 2009 := by decide
  have high : (Int32.ofInt 2013).toInt = 2013 := by decide
  rw [Bool.and_eq_true, decide_eq_true_eq, decide_eq_true_eq, ge_iff_le, Int32.le_iff_toInt_le, Int32.le_iff_toInt_le, low, high]
  omega

/-- The conditions of the query. -/
def Meets (t : S7) (mi r : S8) (c : S7) : Prop :=
  t.movie.toInt = mi.movie.toInt ∧ t.movie.toInt = r.movie.toInt ∧ t.movie.toInt = c.movie.toInt ∧ mi.kind.toInt = 3 ∧
    r.kind.toInt = 101 ∧ t.id.toInt > 2008 ∧ t.id.toInt < 2014

instance (t : S7) (mi r : S8) (c : S7) : Decidable (Meets t mi r c) := by unfold Meets; infer_instance

/-- The conditions, table by table. -/
theorem meets_iff (t : S7) (mi r : S8) (c : S7) : Meets t mi r c ↔
    (t.movie == c.movie && (decide (t.id ≥ Int32.ofInt 2009) && decide (t.id ≤ Int32.ofInt 2013))) = true ∧
      (mi.kind == Int32.ofInt 3 && mi.movie == c.movie) = true ∧ (r.kind == Int32.ofInt 101 && r.movie == c.movie) = true := by
  have three : (Int32.ofInt 3).toInt = 3 := by decide
  have kind : (Int32.ofInt 101).toInt = 101 := by decide
  rw [Meets, Bool.and_eq_true, Bool.and_eq_true (_ == _) (_ == _), Bool.and_eq_true (_ == _) (_ == _), asked_iff]
  simp only [beq_iff_eq, ← Int32.toInt_inj, three, kind]
  constructor
  · rintro ⟨a, b, c, d, e, f⟩
    exact ⟨⟨c, f⟩, ⟨d, a.symm.trans c⟩, e, b.symm.trans c⟩
  · rintro ⟨⟨c, f⟩, ⟨d, a⟩, e, b⟩
    exact ⟨c.trans a.symm, c.trans b.symm, c, d, e, f⟩

/-- The answer as nested loops. -/
theorem answer_eq (titles : List S7) (infos ratings : List S8) (casts : List S7) : answer46 titles infos ratings casts =
    titles.flatMap fun t => infos.flatMap fun mi => ratings.flatMap fun r => casts.flatMap fun c =>
      if Meets t mi r c then [(t.movie.toInt, mi.id.toInt, r.id.toInt, c.id.toInt)] else [] := by
  rw [answer46]
  refine congrArg (titles.flatMap ·) (funext fun t => congrArg (infos.flatMap ·) (funext fun mi =>
    congrArg (ratings.flatMap ·) (funext fun r => ?_)))
  rw [filter_map_eq]
  refine congrArg (casts.flatMap ·) (funext fun c => ?_)
  by_cases h : Meets t mi r c
  · rw [if_pos h]; exact if_pos (decide_eq_true h)
  · rw [if_neg h]; exact if_neg fun d => h (of_decide_eq_true d)

theorem answer_perm (titles : List S7) (infos ratings : List S8) (casts : List S7) :
    ((rows titles infos ratings casts).map row46).Perm (answer46 titles infos ratings casts) := by
  rw [answer_eq]
  refine List.Perm.trans (List.Perm.of_eq ?_) (flatMap_fourth titles infos ratings casts _).symm
  rw [rows, List.map_flatMap]
  refine congrArg (casts.flatMap ·) (funext fun c => ?_)
  symm
  rw [rowsOf, List.map_flatMap, asked, of_filter]
  refine flatMap_guard titles _ (fun t ht => ?_) (fun t ht => ?_)
  · rw [emitInfos, List.map_flatMap, flatMap_ofKind]
    refine flatMap_guard infos _ (fun mi hi => ?_) (fun mi hi => ?_)
    · rw [emit, List.map_map, List.map_eq_flatMap, flatMap_ofKind]
      have same : t.movie = c.movie := by
        rw [Bool.and_eq_true] at ht; exact beq_iff_eq.mp ht.1
      refine flatMap_guard ratings _ (fun r hr => ?_) (fun r hr => ?_)
      · rw [if_pos ((meets_iff t mi r c).mpr ⟨ht, hi, hr⟩)]
        simp only [Function.comp, row46, plain, same]
        rfl
      · exact if_neg fun h => Bool.false_ne_true (hr.symm.trans ((meets_iff t mi r c).mp h).2.2)
    · exact List.flatMap_eq_nil_iff.mpr fun r _ => if_neg fun h => Bool.false_ne_true (hi.symm.trans ((meets_iff t mi r c).mp h).2.1)
  · exact List.flatMap_eq_nil_iff.mpr fun mi _ => List.flatMap_eq_nil_iff.mpr fun r _ =>
      if_neg fun h => Bool.false_ne_true (ht.symm.trans ((meets_iff t mi r c).mp h).1)

theorem mem_answer {titles : List S7} {infos ratings : List S8} {casts : List S7} {tup : DBTuple [.integer, .integer, .integer, .integer]} :
    tup ∈ answer46 titles infos ratings casts ↔ ∃ t ∈ titles, ∃ mi ∈ infos, ∃ r ∈ ratings, ∃ c ∈ casts,
      Meets t mi r c ∧ (t.movie.toInt, mi.id.toInt, r.id.toInt, c.id.toInt) = tup := by
  simp only [answer46, List.mem_flatMap, List.mem_map, List.mem_filter, decide_eq_true_eq, and_assoc, Meets]
  exact Iff.rfl

/-- The assignment that a row of each table gives. -/
def joined (t : S7) (mi r : S8) (c : S7) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "t.id"⟩, ⟨.integer, "t.production_year"⟩,
    ⟨.integer, "mi.movie_id"⟩, ⟨.integer, "mi.id"⟩, ⟨.integer, "mi.info_type_id"⟩,
    ⟨.integer, "mi_idx.movie_id"⟩, ⟨.integer, "mi_idx.id"⟩, ⟨.integer, "mi_idx.info_type_id"⟩,
    ⟨.integer, "ci.movie_id"⟩, ⟨.integer, "ci.id"⟩])
    (t.movie.toInt, t.id.toInt, mi.movie.toInt, mi.id.toInt, mi.kind.toInt, r.movie.toInt, r.id.toInt, r.kind.toInt,
      c.movie.toInt, c.id.toInt)

theorem mem_output (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) (tup : DBTuple (sorts query46)) :
    tup ∈ query46.output (database titles infos ratings casts companies keywords) ↔ tup ∈ answer46 titles infos ratings casts := by
  refine (Query.mem_output_assignment_iff query46 _ (by decide) ?rel tup).trans (Iff.trans ?_ mem_answer.symm)
  case rel =>
    intro η dom h a ha
    simp only [query46, satConj] at h
    simp only [query46, Form.atoms, List.append_nil, List.cons_append,
      List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl | rfl | rfl
    · exact h.1
    · exact h.2.1
    · exact h.2.2.1
    · exact h.2.2.2.1
  constructor
  · rintro ⟨η, h, rfl⟩
    simp only [query46, satConj] at h
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map] at h
    obtain ⟨⟨t, ht, et⟩, ⟨mi, hmi, emi⟩, ⟨r, hr, er⟩, ⟨c, hc, ec⟩, same1, same2, same3, kind1, kind2, low, high⟩ := h
    have et1 := congrArg Prod.fst et
    have et2 := congrArg Prod.snd et
    have emi1 := congrArg Prod.fst emi
    have emi2 := congrArg (fun x => x.2.1) emi
    have emi3 := congrArg (fun x => x.2.2) emi
    have er1 := congrArg Prod.fst er
    have er2 := congrArg (fun x => x.2.1) er
    have er3 := congrArg (fun x => x.2.2) er
    have ec1 := congrArg Prod.fst ec
    have ec2 := congrArg Prod.snd ec
    have idr : r.id.toInt = η.evalT (@TermL.fvar .integer "mi_idx.id") := er2
    have idc : c.id.toInt = η.evalT (@TermL.fvar .integer "ci.id") := ec2
    have year1 : t.id.toInt > 2008 := lt_of_lt_of_eq low et2.symm
    have year2 : t.id.toInt < 2014 := lt_of_eq_of_lt et2 high
    have meets : Meets t mi r c := ⟨et1.trans (same1.trans emi1.symm), et1.trans (same2.trans er1.symm),
      et1.trans (same3.trans ec1.symm), emi3.trans kind1, er3.trans kind2, year1, year2⟩
    refine ⟨t, ht, mi, hmi, r, hr, c, hc, meets, ?_⟩
    refine Prod.ext et1 ?_
    refine Prod.ext emi2 ?_
    exact Prod.ext idr idc
  · rintro ⟨t, ht, mi, hmi, r, hr, c, hc, ⟨same1, same2, same3, kind1, kind2, low, high⟩, rfl⟩
    refine ⟨joined t mi r c, ?_, rfl⟩
    simp only [query46, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨t, ht, rfl⟩, ⟨mi, hmi, rfl⟩, ⟨r, hr, rfl⟩, ⟨c, hc, rfl⟩, same1, same2, same3, kind1, kind2, low, high⟩

end JobLight.Q46

namespace JobLight

theorem q46Correct : Q46Correct := by
  intro titles infos ratings casts companies keywords ht hi hr hc ha
  have same := Q46.answer_perm titles infos ratings casts
  have size := same.length_eq
  rw [List.length_map] at size
  obtain ⟨out, run, perm⟩ := Q46.run_eq titles infos ratings casts ht hi hr hc (by rw [size]; exact ha)
  have all := (perm.map row46).trans same
  refine ⟨out, run, all, Finset.ext fun tup => ?_⟩
  exact (List.mem_toFinset.trans all.mem_iff).trans (Q46.mem_output titles infos ratings casts companies keywords tup).symm

end JobLight
