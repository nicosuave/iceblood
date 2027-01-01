import Proofs.Join

/- The helpers of Q46 and Q61: filters by kind and by the movies of a grouped table, and the marks. -/
namespace JobLight
open Blood

def pairOf (x : S8) : S7 := ⟨x.movie, x.id⟩

theorem mem_segment {table : List S7} {mask : UInt64} {b : Nat} {x : S7} :
    x ∈ group.segment table mask b ↔ x ∈ table ∧ bin mask x = b := by
  simp [group.segment]

/-- Whether a movie has a row. -/
def present (table : List S7) (movie : Int32) : Bool := table.any fun x => x.movie == movie

theorem has_loop (seg : List S7) : ∀ (before after : List S7) (i stop mask : UInt64) (st : S10) (movie : Int32),
    i.toNat = before.length → stop.toNat = before.length + seg.length →
    has.b1 i stop ⟨mask, st, ⟨before ++ seg ++ after⟩⟩ movie = pure (present seg movie) := by
  induction seg with
  | nil =>
    intro before after i stop mask st movie hi hs
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; simp only [List.length_nil] at hs; omega
    rw [has.b1]; simp [no, present]
  | cons x seg ih =>
    intro before after i stop mask st movie hi hs
    have top := stop.toNat_lt
    simp only [List.length_cons] at hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have here : ∀ t, index t (before ++ x :: seg ++ after) i = pure x := fun t => index_some (by rw [hi]; simp)
    rw [has.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), here]
    by_cases e : x.movie = movie
    · simp [e, present]
    · have other : (x.movie == movie) = false := by simp [e]
      simp only [other, Bool.false_eq_true, if_false]
      rw [show before ++ x :: seg ++ after = (before ++ [x]) ++ seg ++ after by simp,
        ih (before ++ [x]) after _ stop mask st movie (by rw [up, hi]; simp) (by rw [hs]; simp; omega)]
      simp [present, other]

theorem has_eq (table : List S7) (mask : UInt64) (small : table.length < 2^32) (bits : mask.toNat < 2^26) (movie : Int32) :
    has.run (group.grouped table mask) movie = pure (present table movie) := by
  obtain ⟨r, hr⟩ : ∃ r : S7, r.movie = movie := ⟨⟨movie, 0⟩, rfl⟩
  subst hr
  have low := bin_le mask r
  obtain ⟨f, t, before, after, a1, a2, whole, a3, a4⟩ := bucket_place table mask small low
  have b1' : (UInt64.ofNat (bin mask r + 1)).toNat = bin mask r + 1 := toNat_ofNat64 (by omega)
  have first : index .boundsCheck (group.starts table mask (mask.toNat + 2))
      ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) = pure f := index_some a1
  have second : index .boundsCheck (group.starts table mask (mask.toNat + 2)) (UInt64.ofNat (bin mask r + 1)) = pure t :=
    index_some (by rw [b1']; exact a2)
  have plus : add .undefined ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) (UInt64.ofInt 1)
      = pure (UInt64.ofNat (bin mask r + 1)) := add_one (show bin mask r + 1 < 2^64 by omega)
  have same : present (group.segment table mask (bin mask r)) r.movie = present table r.movie := by
    rw [Bool.eq_iff_iff]
    simp only [present, List.any_eq_true, mem_segment, beq_iff_eq]
    constructor
    · rintro ⟨x, ⟨h, _⟩, e⟩; exact ⟨x, h, e⟩
    · rintro ⟨x, h, e⟩; exact ⟨x, ⟨h, by rw [bin, bin, e]⟩, e⟩
  simp only [has.run, pure_bind, bucket_eq, group.grouped, first, plus, second, whole]
  rw [has_loop _ before after _ _ _ _ _ (by rw [cast64, a3]) (by rw [cast64, a4]), same]

theorem of_kind_loop {kind : Int32} (n : Nat) : ∀ (i : UInt64) (rows : List S8) (out : List S7), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + n < 2^64 →
    of_kind.b1 i (UInt64.ofNat rows.length) rows kind ⟨out⟩ = pure ⟨out ++ ((rows.drop i.toNat).filter (fun x => x.kind == kind)).map pairOf⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [of_kind.b1]; simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
  | succ n ih =>
    intro i rows out h big room
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have next := fun o (l : o.length + n < 2^64) => ih (UInt64.ofNat (i.toNat + 1)) rows o (by omega) big l
    rw [up] at next
    have get := fun t => index_eq (t := t) here
    rw [of_kind.b1, List.drop_eq_getElem_cons here]
    generalize rows[i.toNat] = x at *
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get,
      push_eq (show out.length + 1 < 2^64 by omega), of_kind.b9]
    have long : (out ++ [pairOf x]).length + n < 2^64 := by simp only [List.length_append, List.length_cons, List.length_nil]; omega
    have keep := next _ long
    have skip := next out (by omega)
    by_cases e : x.kind = kind
    · have same : (x.kind == kind) = true := by simp [e]
      simp only [same, if_true, List.filter_cons, List.map_cons]
      rw [show (⟨x.movie, x.id⟩ : S7) = pairOf x from rfl, keep]; simp only [List.append_assoc, List.singleton_append]
    · have other : (x.kind == kind) = false := by simp [e]
      simp only [other, Bool.false_eq_true, if_false, List.filter_cons]; exact skip

def ofKind (rows : List S8) (kind : Int32) : List S7 := (rows.filter fun x => x.kind == kind).map pairOf

theorem of_kind_eq (rows : List S8) (kind : Int32) (big : rows.length < 2^64) : of_kind.run rows kind = pure ⟨ofKind rows kind⟩ := by
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  simp only [of_kind.run, pure_bind, length_eq big]
  rw [of_kind_loop rows.length _ rows [] (by omega) big (by simpa using big)]; simp [zero, ofKind]

theorem reduced_loop {table : List S7} {mask : UInt64} (small : table.length < 2^32) (bits : mask.toNat < 2^26) (n : Nat) : ∀ (i : UInt64) (rows : List S7) (out : List S7), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + n < 2^64 →
    reduced.b1 i (UInt64.ofNat rows.length) rows (group.grouped table mask) ⟨out⟩ = pure ⟨out ++ ((rows.drop i.toNat).filter (fun x => present table x.movie)).map id⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [reduced.b1]; simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
  | succ n ih =>
    intro i rows out h big room
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have next := fun o (l : o.length + n < 2^64) => ih (UInt64.ofNat (i.toNat + 1)) rows o (by omega) big l
    rw [up] at next
    have get := fun t => index_eq (t := t) here
    rw [reduced.b1, List.drop_eq_getElem_cons here]
    generalize rows[i.toNat] = x at *
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get,
      push_eq (show out.length + 1 < 2^64 by omega), reduced.b9, has_eq table mask small bits]
    have long : (out ++ [id x]).length + n < 2^64 := by simp only [List.length_append, List.length_cons, List.length_nil]; omega
    have keep := next _ long
    have skip := next out (by omega)
    cases e : present table x.movie
    · simp only [Bool.false_eq_true, if_false, List.filter_cons, e]; exact skip
    · simp only [if_true, List.filter_cons, List.map_cons, e]
      simp only [id_eq] at keep ⊢
      rw [keep]; simp only [List.append_assoc, List.singleton_append]

def semi (rows table : List S7) : List S7 := rows.filter fun x => present table x.movie

theorem reduced_eq (rows table : List S7) (mask : UInt64) (small : table.length < 2^32) (bits : mask.toNat < 2^26) (big : rows.length < 2^64) :
    reduced.run rows (group.grouped table mask) = pure ⟨semi rows table⟩ := by
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  simp only [reduced.run, pure_bind, length_eq big]
  rw [reduced_loop small bits rows.length _ rows [] (by omega) big (by simpa using big)]; simp [zero, semi]

theorem reduced_kind_loop {table : List S7} {mask : UInt64} {kind : Int32} (small : table.length < 2^32) (bits : mask.toNat < 2^26) (n : Nat) : ∀ (i : UInt64) (rows : List S8) (out : List S7), i.toNat + n = rows.length → rows.length < 2^64 →
    out.length + n < 2^64 →
    reduced_kind.b1 i (UInt64.ofNat rows.length) rows kind (group.grouped table mask) ⟨out⟩ = pure ⟨out ++ ((rows.drop i.toNat).filter (fun x => x.kind == kind && present table x.movie)).map pairOf⟩ := by
  induction n with
  | zero =>
    intro i rows out h big _
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [reduced_kind.b1]; simp [no, List.drop_eq_nil_of_le (show rows.length ≤ i.toNat by omega)]
  | succ n ih =>
    intro i rows out h big room
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have next := fun o (l : o.length + n < 2^64) => ih (UInt64.ofNat (i.toNat + 1)) rows o (by omega) big l
    rw [up] at next
    have get := fun t => index_eq (t := t) here
    rw [reduced_kind.b1, List.drop_eq_getElem_cons here]
    generalize rows[i.toNat] = x at *
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), get,
      push_eq (show out.length + 1 < 2^64 by omega), reduced_kind.b6, reduced_kind.b11, has_eq table mask small bits]
    have long : (out ++ [pairOf x]).length + n < 2^64 := by simp only [List.length_append, List.length_cons, List.length_nil]; omega
    have keep := next _ long
    have skip := next out (by omega)
    cases k : x.kind == kind
    · simp only [Bool.false_eq_true, if_false, List.filter_cons, k, Bool.false_and]; exact skip
    · cases e : present table x.movie
      · simp only [Bool.false_eq_true, if_false, if_true, List.filter_cons, k, e, Bool.and_false]; exact skip
      · simp only [if_true, List.filter_cons, List.map_cons, k, e, Bool.and_self]
        rw [show (⟨x.movie, x.id⟩ : S7) = pairOf x from rfl, keep]; simp only [List.append_assoc, List.singleton_append]

theorem reduced_kind_eq (rows : List S8) (kind : Int32) (table : List S7) (mask : UInt64) (small : table.length < 2^32)
    (bits : mask.toNat < 2^26) (big : rows.length < 2^64) :
    reduced_kind.run rows kind (group.grouped table mask) = pure ⟨semi (ofKind rows kind) table⟩ := by
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  have same : (rows.filter fun x => x.kind == kind && present table x.movie).map pairOf = semi (ofKind rows kind) table := by
    simp only [semi, ofKind, List.filter_map, List.filter_filter]
    congr 1; apply List.filter_congr; intro x _; simp [pairOf, Bool.and_comm]
  simp only [reduced_kind.run, pure_bind, length_eq big]
  rw [reduced_kind_loop small bits rows.length _ rows [] (by omega) big (by simpa using big)]; simp [zero, same]

end JobLight
