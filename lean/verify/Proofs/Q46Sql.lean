import Spec.JobLightSql
import Proofs.Q46
import Proofs.Bag

/- Q46 as a statement about LeanDB's SQL. -/
namespace JobLight

def env46 (t : S7) (i : S8) (r : S8) (c : S7) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "t.id"⟩, ⟨.integer, "t.production_year"⟩, ⟨.integer, "mi.movie_id"⟩, ⟨.integer, "mi.id"⟩, ⟨.integer, "mi.info_type_id"⟩, ⟨.integer, "mi_idx.movie_id"⟩, ⟨.integer, "mi_idx.id"⟩, ⟨.integer, "mi_idx.info_type_id"⟩, ⟨.integer, "ci.movie_id"⟩, ⟨.integer, "ci.id"⟩])
    (t.movie.toInt, t.id.toInt, i.movie.toInt, i.id.toInt, i.kind.toInt, r.movie.toInt, r.id.toInt, r.kind.toInt, c.movie.toInt, c.id.toInt)

theorem mem_output46 (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) (tup : DBTuple (sorts query46)) :
    tup ∈ query46.output (database titles infos ratings casts companies keywords) ↔
      ∃ t ∈ titles, ∃ i ∈ infos, ∃ r ∈ ratings, ∃ c ∈ casts, (i.movie = t.movie ∧ r.movie = t.movie ∧ c.movie = t.movie ∧ i.kind.toInt = 3 ∧ r.kind.toInt = 101 ∧ 2008 < t.id.toInt ∧ t.id.toInt < 2014) ∧ row46 ⟨t.movie, i.id, r.id, c.id⟩ = tup := by
  rw [Query.mem_output_assignment_iff query46 _ (by decide +kernel) ?rel]
  case rel =>
    intro η dom h a ha
    simp only [query46, satConj] at h
    simp only [query46, Form.atoms, List.append_nil, List.cons_append, List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl | rfl | rfl
    · exact h.1
    · exact h.2.1
    · exact h.2.2.1
    · exact h.2.2.2.1
  constructor
  · rintro ⟨η, h, rfl⟩
    simp only [query46, satConj] at h
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map] at h
    obtain ⟨⟨t, ht, et⟩, ⟨i, hi, ei⟩, ⟨r, hr, er⟩, ⟨c, hc, ec⟩, q0, q1, q2, q3, q4, q5, q6⟩ := h
    have t1 := congrArg Prod.fst et
    have t2 := congrArg Prod.snd et
    have i1 := congrArg Prod.fst ei
    have i2 := congrArg (fun p => p.2.1) ei
    have i3 := congrArg (fun p => p.2.2) ei
    have r1 := congrArg Prod.fst er
    have r2 := congrArg (fun p => p.2.1) er
    have r3 := congrArg (fun p => p.2.2) er
    have c1 := congrArg Prod.fst ec
    have c2 := congrArg Prod.snd ec
    have a : t.movie.toInt = (η.eval (s := .integer) "t.id" : Int) := t1
    have b : i.id.toInt = (η.eval (s := .integer) "mi.id" : Int) := i2
    have d : r.id.toInt = (η.eval (s := .integer) "mi_idx.id" : Int) := r2
    have e : c.id.toInt = (η.eval (s := .integer) "ci.id" : Int) := c2
    have row : (t.movie.toInt, i.id.toInt, r.id.toInt, c.id.toInt) = ((η.eval (s := .integer) "t.id" : Int),
      (η.eval (s := .integer) "mi.id" : Int), (η.eval (s := .integer) "mi_idx.id" : Int), (η.eval (s := .integer) "ci.id" : Int)) :=
      congrArg₂ Prod.mk a (congrArg₂ Prod.mk b (congrArg₂ Prod.mk d e))
    exact ⟨t, ht, i, hi, r, hr, c, hc, ⟨Int32.toInt_inj.mp (i1.trans (Eq.trans (Eq.symm q0) t1.symm)), Int32.toInt_inj.mp (r1.trans (Eq.trans (Eq.symm q1) t1.symm)), Int32.toInt_inj.mp (c1.trans (Eq.trans (Eq.symm q2) t1.symm)), i3.trans q3, r3.trans q4, lt_of_lt_of_eq q5 t2.symm, lt_of_eq_of_lt t2 q6⟩, row⟩
  · rintro ⟨t, ht, i, hi, r, hr, c, hc, ⟨q0, q1, q2, q3, q4, q5, q6⟩, rfl⟩
    refine ⟨env46 t i r c, ?_, rfl⟩
    simp only [query46, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨t, ht, rfl⟩, ⟨i, hi, rfl⟩, ⟨r, hr, rfl⟩, ⟨c, hc, rfl⟩, (congrArg Int32.toInt q0).symm, (congrArg Int32.toInt q1).symm, (congrArg Int32.toInt q2).symm, q3, q4, q5, q6⟩

theorem q46Sql : Q46Sql := by
  intro titles infos ratings casts companies keywords ht hc hi hr hk ha
  obtain ⟨out, ends, rows⟩ := q46Correct titles infos ratings casts ht hc hi hr hk ha
  refine ⟨out, ends, ?_⟩
  rw [set_of_bag rows row46]
  ext tup
  refine Iff.trans ?_ (mem_output46 titles infos ratings casts companies keywords tup).symm
  simp only [answer46, List.mem_toFinset, List.mem_map, List.mem_flatMap, List.mem_filter, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq]
  constructor
  · rintro ⟨r, ⟨t, ht, i, hi, r, hr, c, ⟨hc, h⟩, rfl⟩, rfl⟩
    exact ⟨t, ht, i, hi, r, hr, c, hc, by obtain ⟨⟨⟨⟨⟨⟨p, q⟩, ik⟩, rk⟩, im⟩, rm⟩, cm⟩ := h; exact ⟨im, rm, cm, ik, rk, p, q⟩, rfl⟩
  · rintro ⟨t, ht, i, hi, r, hr, c, hc, h, rfl⟩
    exact ⟨_, ⟨t, ht, i, hi, r, hr, c, ⟨hc, by obtain ⟨im, rm, cm, ik, rk, p, q⟩ := h; exact ⟨⟨⟨⟨⟨⟨p, q⟩, ik⟩, rk⟩, im⟩, rm⟩, cm⟩⟩, rfl⟩, rfl⟩

end JobLight
