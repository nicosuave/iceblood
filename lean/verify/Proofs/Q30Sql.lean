import Spec.JobLightSql
import Proofs.Q30
import Proofs.Bag

/- Q30 as a statement about LeanDB's SQL. -/
namespace JobLight

def env30 (t : S7) (c : S7) (m : S7) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "t.id"⟩, ⟨.integer, "t.production_year"⟩, ⟨.integer, "ci.movie_id"⟩, ⟨.integer, "ci.id"⟩, ⟨.integer, "mc.movie_id"⟩, ⟨.integer, "mc.id"⟩])
    (t.movie.toInt, t.id.toInt, c.movie.toInt, c.id.toInt, m.movie.toInt, m.id.toInt)

theorem mem_output30 (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) (tup : DBTuple (sorts query30)) :
    tup ∈ query30.output (database titles infos ratings casts companies keywords) ↔
      ∃ t ∈ titles, ∃ c ∈ casts, ∃ m ∈ companies, (m.movie = t.movie ∧ c.movie = t.movie ∧ 1990 < t.id.toInt) ∧ row30 ⟨t.movie, c.id, m.id⟩ = tup := by
  rw [Query.mem_output_assignment_iff query30 _ (by decide +kernel) ?rel]
  case rel =>
    intro η dom h a ha
    simp only [query30, satConj] at h
    simp only [query30, Form.atoms, List.append_nil, List.cons_append, List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl | rfl
    · exact h.1
    · exact h.2.1
    · exact h.2.2.1
  constructor
  · rintro ⟨η, h, rfl⟩
    simp only [query30, satConj] at h
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map] at h
    obtain ⟨⟨t, ht, et⟩, ⟨c, hc, ec⟩, ⟨m, hm, em⟩, q0, q1, q2⟩ := h
    have t1 := congrArg Prod.fst et
    have t2 := congrArg Prod.snd et
    have c1 := congrArg Prod.fst ec
    have c2 := congrArg Prod.snd ec
    have m1 := congrArg Prod.fst em
    have m2 := congrArg Prod.snd em
    exact ⟨t, ht, c, hc, m, hm, ⟨Int32.toInt_inj.mp (m1.trans (Eq.trans (Eq.symm q0) t1.symm)), Int32.toInt_inj.mp (c1.trans (Eq.trans (Eq.symm q1) t1.symm)), lt_of_lt_of_eq q2 t2.symm⟩, Prod.ext t1 (Prod.ext c2 (m2))⟩
  · rintro ⟨t, ht, c, hc, m, hm, ⟨q0, q1, q2⟩, rfl⟩
    refine ⟨env30 t c m, ?_, rfl⟩
    simp only [query30, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨t, ht, rfl⟩, ⟨c, hc, rfl⟩, ⟨m, hm, rfl⟩, (congrArg Int32.toInt q0).symm, (congrArg Int32.toInt q1).symm, q2⟩

theorem q30Sql : Q30Sql := by
  intro titles infos ratings casts companies keywords ht hc hm hk ha
  obtain ⟨out, ends, rows⟩ := q30Correct titles casts companies ht hc hm hk ha
  refine ⟨out, ends, ?_⟩
  rw [set_of_bag rows row30]
  ext tup
  refine Iff.trans ?_ (mem_output30 titles infos ratings casts companies keywords tup).symm
  simp only [answer30, List.mem_toFinset, List.mem_map, List.mem_flatMap, List.mem_filter, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq]
  constructor
  · rintro ⟨r, ⟨t, ht, c, hc, m, ⟨hm, h⟩, rfl⟩, rfl⟩
    exact ⟨t, ht, c, hc, m, hm, by simp only [gt_iff_lt] at h; tauto, rfl⟩
  · rintro ⟨t, ht, c, hc, m, hm, h, rfl⟩
    exact ⟨_, ⟨t, ht, c, hc, m, ⟨hm, by simp only [gt_iff_lt]; tauto⟩, rfl⟩, rfl⟩

end JobLight
