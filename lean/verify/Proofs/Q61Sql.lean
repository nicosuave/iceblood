import Spec.JobLightSql
import Proofs.Q61
import Proofs.Bag

/- Q61 as a statement about LeanDB's SQL. -/
namespace JobLight

def env61 (t : S7) (i : S8) (r : S8) (c : S7) (k : S7) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "t.id"⟩, ⟨.integer, "t.production_year"⟩, ⟨.integer, "mi.movie_id"⟩, ⟨.integer, "mi.id"⟩, ⟨.integer, "mi.info_type_id"⟩, ⟨.integer, "mi_idx.movie_id"⟩, ⟨.integer, "mi_idx.id"⟩, ⟨.integer, "mi_idx.info_type_id"⟩, ⟨.integer, "ci.movie_id"⟩, ⟨.integer, "ci.id"⟩, ⟨.integer, "mk.movie_id"⟩, ⟨.integer, "mk.id"⟩])
    (t.movie.toInt, t.id.toInt, i.movie.toInt, i.id.toInt, i.kind.toInt, r.movie.toInt, r.id.toInt, r.kind.toInt, c.movie.toInt, c.id.toInt, k.movie.toInt, k.id.toInt)

theorem mem_output61 (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) (tup : DBTuple (sorts query61)) :
    tup ∈ query61.output (database titles infos ratings casts companies keywords) ↔
      ∃ t ∈ titles, ∃ i ∈ infos, ∃ r ∈ ratings, ∃ c ∈ casts, ∃ k ∈ keywords, (i.movie = t.movie ∧ r.movie = t.movie ∧ c.movie = t.movie ∧ k.movie = t.movie ∧ i.kind.toInt = 3 ∧ r.kind.toInt = 100) ∧ row61 ⟨t.movie, i.id, r.id, c.id, k.id⟩ = tup := by
  rw [Query.mem_output_assignment_iff query61 _ (by decide +kernel) ?rel]
  case rel =>
    intro η dom h a ha
    simp only [query61, satConj] at h
    simp only [query61, Form.atoms, List.append_nil, List.cons_append, List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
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
    obtain ⟨⟨t, ht, et⟩, ⟨i, hi, ei⟩, ⟨r, hr, er⟩, ⟨c, hc, ec⟩, ⟨k, hk, ek⟩, q0, q1, q2, q3, q4, q5⟩ := h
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
    have k1 := congrArg Prod.fst ek
    have k2 := congrArg Prod.snd ek
    exact ⟨t, ht, i, hi, r, hr, c, hc, k, hk, ⟨Int32.toInt_inj.mp (i1.trans (Eq.trans (Eq.symm q0) t1.symm)), Int32.toInt_inj.mp (r1.trans (Eq.trans (Eq.symm q1) t1.symm)), Int32.toInt_inj.mp (c1.trans (Eq.trans (Eq.symm q2) t1.symm)), Int32.toInt_inj.mp (k1.trans (Eq.trans (Eq.symm q3) t1.symm)), i3.trans q4, r3.trans q5⟩, Prod.ext t1 (Prod.ext i2 (Prod.ext r2 (Prod.ext c2 (k2))))⟩
  · rintro ⟨t, ht, i, hi, r, hr, c, hc, k, hk, ⟨q0, q1, q2, q3, q4, q5⟩, rfl⟩
    refine ⟨env61 t i r c k, ?_, rfl⟩
    simp only [query61, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨t, ht, rfl⟩, ⟨i, hi, rfl⟩, ⟨r, hr, rfl⟩, ⟨c, hc, rfl⟩, ⟨k, hk, rfl⟩, (congrArg Int32.toInt q0).symm, (congrArg Int32.toInt q1).symm, (congrArg Int32.toInt q2).symm, (congrArg Int32.toInt q3).symm, q4, q5⟩

theorem q61Sql : Q61Sql := by
  intro titles infos ratings casts companies keywords ht hc hi hr hw hk ha
  obtain ⟨out, ends, rows⟩ := q61Correct titles infos ratings casts keywords ht hc hi hr hw hk ha
  refine ⟨out, ends, ?_⟩
  rw [set_of_bag rows row61]
  ext tup
  refine Iff.trans ?_ (mem_output61 titles infos ratings casts companies keywords tup).symm
  simp only [answer61, List.mem_toFinset, List.mem_map, List.mem_flatMap, List.mem_filter, Bool.and_eq_true, decide_eq_true_eq, beq_iff_eq]
  constructor
  · rintro ⟨r, ⟨t, ht, i, hi, r, hr, c, hc, k, ⟨hk, h⟩, rfl⟩, rfl⟩
    exact ⟨t, ht, i, hi, r, hr, c, hc, k, hk, by obtain ⟨⟨⟨⟨⟨ik, rk⟩, im⟩, rm⟩, cm⟩, km⟩ := h; exact ⟨im, rm, cm, km, ik, rk⟩, rfl⟩
  · rintro ⟨t, ht, i, hi, r, hr, c, hc, k, hk, h, rfl⟩
    exact ⟨_, ⟨t, ht, i, hi, r, hr, c, hc, k, ⟨hk, by obtain ⟨im, rm, cm, km, ik, rk⟩ := h; exact ⟨⟨⟨⟨⟨ik, rk⟩, im⟩, rm⟩, cm⟩, km⟩⟩, rfl⟩, rfl⟩

end JobLight
