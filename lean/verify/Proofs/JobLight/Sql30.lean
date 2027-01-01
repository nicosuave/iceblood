import Spec.JobLight
import Proofs.JobLight.Q30

/- The rows of `q30` are those of the SQL query. -/
namespace JobLight.Q30
open Blood JobLight

theorem asked_iff (t : S7) : (decide (t.id ≥ Int32.ofInt 1991) && decide (t.id ≤ Int32.ofInt 2147483647)) = true ↔ t.id.toInt > 1990 := by
  have low : (Int32.ofInt 1991).toInt = 1991 := by decide
  have high : (Int32.ofInt 2147483647).toInt = 2147483647 := by decide
  have most := t.id.toInt_lt
  rw [Bool.and_eq_true, decide_eq_true_eq, decide_eq_true_eq, ge_iff_le, Int32.le_iff_toInt_le, Int32.le_iff_toInt_le, low, high]
  omega

theorem answer_perm (titles casts companies : List S7) :
    ((rows titles casts companies).map row30).Perm (answer30 titles casts companies) := by
  refine List.Perm.trans (List.Perm.of_eq ?_) (flatMap_swap titles casts _).symm
  rw [rows, List.map_flatMap]
  refine congrArg (casts.flatMap ·) (funext fun c => ?_)
  symm
  rw [rowsOf, List.map_flatMap, asked, of_filter]
  refine flatMap_guard titles _ (fun t ht => ?_) (fun t ht => ?_)
  · rw [Bool.and_eq_true, asked_iff, beq_iff_eq] at ht
    obtain ⟨same, year⟩ := ht
    rw [emit, List.map_map, of]
    have : (companies.filter fun mc => decide (t.movie.toInt = mc.movie.toInt ∧ t.movie.toInt = c.movie.toInt ∧ t.id.toInt > 1990)) =
        companies.filter (·.movie == c.movie) := by
      refine List.filter_congr fun mc _ => ?_
      rw [Bool.eq_iff_iff, decide_eq_true_eq, beq_iff_eq, Int32.toInt_inj, Int32.toInt_inj, same]
      exact ⟨fun h => h.1.symm, fun h => ⟨h.symm, rfl, year⟩⟩
    rw [this]
    refine List.map_congr_left fun mc _ => ?_
    simp only [Function.comp, row30, same]
  · rw [List.map_eq_nil_iff, List.filter_eq_nil_iff]
    intro mc _ h
    rw [decide_eq_true_eq] at h
    obtain ⟨_, same, year⟩ := h
    rw [(asked_iff t).mpr year, Int32.toInt_inj.mp same] at ht
    simp at ht

theorem mem_answer {titles casts companies : List S7} {tup : DBTuple [.integer, .integer, .integer]} :
    tup ∈ answer30 titles casts companies ↔ ∃ t ∈ titles, ∃ ci ∈ casts, ∃ mc ∈ companies,
      (t.movie.toInt = mc.movie.toInt ∧ t.movie.toInt = ci.movie.toInt ∧ t.id.toInt > 1990) ∧
        (t.movie.toInt, ci.id.toInt, mc.id.toInt) = tup := by
  simp only [answer30, List.mem_flatMap, List.mem_map, List.mem_filter, decide_eq_true_eq, and_assoc]
  exact Iff.rfl

/-- The assignment that a title, a cast and a company give. -/
def triple (t ci mc : S7) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "t.id"⟩, ⟨.integer, "t.production_year"⟩, ⟨.integer, "ci.movie_id"⟩, ⟨.integer, "ci.id"⟩,
    ⟨.integer, "mc.movie_id"⟩, ⟨.integer, "mc.id"⟩])
    (t.movie.toInt, t.id.toInt, ci.movie.toInt, ci.id.toInt, mc.movie.toInt, mc.id.toInt)

theorem mem_output (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) (tup : DBTuple (sorts query30)) :
    tup ∈ query30.output (database titles infos ratings casts companies keywords) ↔ tup ∈ answer30 titles casts companies := by
  refine (Query.mem_output_assignment_iff query30 _ (by decide) ?rel tup).trans (Iff.trans ?_ mem_answer.symm)
  case rel =>
    intro η dom h a ha
    simp only [query30, satConj] at h
    simp only [query30, Form.atoms, List.append_nil, List.cons_append,
      List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl | rfl
    · exact h.1
    · exact h.2.1
    · exact h.2.2.1
  constructor
  · rintro ⟨η, h, rfl⟩
    simp only [query30, satConj] at h
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map] at h
    obtain ⟨⟨t, ht, et⟩, ⟨ci, hci, eci⟩, ⟨mc, hmc, emc⟩, same1, same2, year⟩ := h
    have et1 := congrArg Prod.fst et
    have et2 := congrArg Prod.snd et
    have eci1 := congrArg Prod.fst eci
    have eci2 := congrArg Prod.snd eci
    have emc1 := congrArg Prod.fst emc
    have emc2 := congrArg Prod.snd emc
    refine ⟨t, ht, ci, hci, mc, hmc, ⟨et1.trans (same1.trans emc1.symm), et1.trans (same2.trans eci1.symm), ?_⟩, ?_⟩
    · exact lt_of_lt_of_eq year et2.symm
    · exact Prod.ext et1 (Prod.ext eci2 emc2)
  · rintro ⟨t, ht, ci, hci, mc, hmc, ⟨same1, same2, year⟩, rfl⟩
    refine ⟨triple t ci mc, ?_, rfl⟩
    simp only [query30, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨t, ht, rfl⟩, ⟨ci, hci, rfl⟩, ⟨mc, hmc, rfl⟩, same1, same2, year⟩

end JobLight.Q30

namespace JobLight

theorem q30Correct : Q30Correct := by
  intro titles infos ratings casts companies keywords ht hc hm ha
  have same := Q30.answer_perm titles casts companies
  have size := same.length_eq
  rw [List.length_map] at size
  obtain ⟨out, run, perm⟩ := Q30.run_eq titles casts companies ht hc hm (by rw [size]; exact ha)
  have all := (perm.map row30).trans same
  refine ⟨out, run, all, Finset.ext fun tup => ?_⟩
  exact (List.mem_toFinset.trans all.mem_iff).trans (Q30.mem_output titles infos ratings casts companies keywords tup).symm

end JobLight
