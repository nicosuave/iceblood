import Spec.Q1
import Proofs.Q1

namespace Q1

theorem rows_length (casts : List S3) (titles : List S4) :
    (rows casts titles).length ≤ casts.length * titles.length := by
  induction casts with
  | nil => simp [rows]
  | cons c cs ih =>
    have one : (rowsOf c titles).length ≤ titles.length := by
      simpa [rowsOf] using List.length_filter_le _ titles
    simp only [rows, List.flatMap_cons, List.length_append, List.length_cons] at ih ⊢
    rw [Nat.add_mul]; omega

theorem mem_rows {casts : List S3} {titles : List S4} {r : S1} :
    r ∈ rows casts titles ↔ ∃ c ∈ casts, ∃ t ∈ titles, t.id = c.movie_id ∧ (⟨t.imdb_id, c.person_id⟩ : S1) = r := by
  simp [rows, rowsOf, List.mem_flatMap, and_assoc]

/-- The assignment that a pair of rows gives. -/
def pair (c : S3) (t : S4) : Assignment :=
  Assignment.fromIm (vars := [⟨.integer, "c.person_id"⟩, ⟨.integer, "c.movie_id"⟩, ⟨.integer, "t.id"⟩, ⟨.integer, "t.imdb_id"⟩])
    (c.person_id.toInt, c.movie_id.toInt, t.id.toInt, t.imdb_id.toInt)

theorem mem_output (casts : List S3) (titles : List S4) (tup : DBTuple (sorts query)) :
    tup ∈ query.output (database casts titles) ↔
      ∃ c ∈ casts, ∃ t ∈ titles, t.id = c.movie_id ∧ (t.imdb_id.toInt, c.person_id.toInt) = tup := by
  rw [Query.mem_output_assignment_iff query (database casts titles) (by decide) ?rel]
  case rel =>
    intro η dom h a ha
    simp only [query, satConj] at h
    simp only [query, Form.atoms, List.append_nil, List.cons_append,
      List.nil_append, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with rfl | rfl
    · exact h.1
    · exact h.2.1
  constructor
  · rintro ⟨η, h, rfl⟩
    simp only [query, satConj] at h
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map] at h
    obtain ⟨⟨c, hc, ec⟩, ⟨t, ht, et⟩, same⟩ := h
    have ec1 := congrArg Prod.fst ec
    have ec2 := congrArg Prod.snd ec
    have et1 := congrArg Prod.fst et
    have et2 := congrArg Prod.snd et
    refine ⟨c, hc, t, ht, Int32.toInt_inj.mp ?_, Prod.ext et2 ec1⟩
    exact et1.trans (same.trans ec2.symm)
  · rintro ⟨c, hc, t, ht, same, rfl⟩
    refine ⟨pair c t, ?_, rfl⟩
    simp only [query, satConj]
    simp only [Form.sat', database, List.mem_toFinset, List.mem_map]
    exact ⟨⟨c, hc, rfl⟩, ⟨t, ht, rfl⟩, congrArg Int32.toInt same⟩

theorem correct : Correct := by
  intro casts titles hc ht hp
  refine ⟨_, run_eq casts titles hc ht (lt_of_le_of_lt (rows_length casts titles) hp), ?_⟩
  ext tup
  refine Iff.trans ?_ (mem_output casts titles tup).symm
  simp only [List.mem_toFinset, List.mem_map, mem_rows]
  constructor
  · rintro ⟨r, ⟨c, hc, t, ht, same, rfl⟩, rfl⟩
    exact ⟨c, hc, t, ht, same, rfl⟩
  · rintro ⟨c, hc, t, ht, same, rfl⟩
    exact ⟨_, ⟨c, hc, t, ht, same, rfl⟩, rfl⟩

end Q1

