import Proofs.JobLight.Group

/- The scans that keep some rows: by range, and by whether the movie occurs in a grouped table. -/
namespace JobLight
open Blood

/-- Whether a movie has a row. -/
def occurs (xs : List S7) (m : Int32) : Bool := xs.any (·.movie == m)

theorem occurs_iff {xs : List S7} {m : Int32} : occurs xs m = true ↔ xs.filter (·.movie == m) ≠ [] := by
  simp [occurs, List.filter_eq_nil_iff]

theorem between_loop (n : Nat) : ∀ (i : UInt64) (xs : List S7) (low high : Int32) (out : List S7),
    i.toNat + n = xs.length → xs.length < 2^64 → out.length + n < 2^64 →
    between.b1 i (UInt64.ofNat xs.length) xs low high ⟨out⟩ =
      pure ⟨out ++ (seg xs i.toNat xs.length).filter fun x => decide (x.id ≥ low) && decide (x.id ≤ high)⟩ := by
  induction n with
  | zero =>
    intro i xs low high out hi hx _
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [between.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.append_nil]
  | succ n ih =>
    intro i xs low high out hi hx ho
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < xs.length := by omega
    have next (out' : List S7) (h : out'.length ≤ out.length + 1) :=
      ih (UInt64.ofNat (i.toNat + 1)) xs low high out' (by rw [step_eq less]; omega) hx (by omega)
    simp only [step_eq less] at next
    rw [between.b1, seg_cons here (le_refl _), List.filter_cons]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, between.b6, between.b11]
    by_cases a : xs[i.toNat].id ≥ low
    · by_cases b : xs[i.toNat].id ≤ high
      · simp only [a, b, decide_true, if_true, Bool.and_self]
        rw [push_eq (by omega)]
        simp only [pure_bind]
        rw [next _ (by simp), List.append_assoc, List.singleton_append]
      · simp only [a, b, decide_true, decide_false, if_true, Bool.and_false, Bool.false_eq_true, if_false]
        exact next _ (by omega)
    · simp only [a, decide_false, Bool.false_and, Bool.false_eq_true, if_false]
      exact next _ (by omega)

theorem between_eq (xs : List S7) (low high : Int32) (hx : xs.length < 2^64) :
    between.run xs low high = pure ⟨xs.filter fun x => decide (x.id ≥ low) && decide (x.id ≤ high)⟩ := by
  unfold between.run
  simp only [pure_bind, length_eq hx]
  rw [between_loop xs.length _ xs low high [] (by rw [zero64]; omega) hx (by simpa using hx), zero64, seg_all, List.nil_append]

theorem has_loop (n : Nat) : ∀ (i stop : UInt64) (g : S11) (m : Int32), stop.toNat - i.toNat = n →
    stop.toNat ≤ g.rows.items.length → has.b1 i stop g m = pure (occurs (seg g.rows.items i.toNat stop.toNat) m) := by
  induction n with
  | zero =>
    intro i stop g m hi _
    have done : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [has.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, occurs, List.any_nil]
  | succ n ih =>
    intro i stop g m hi hs
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < g.rows.items.length := by omega
    have next := ih (UInt64.ofNat (i.toNat + 1)) stop g m (by rw [step_eq less]; omega) hs
    rw [step_eq less] at next
    rw [has.b1, seg_cons (by omega) hs, occurs, List.any_cons]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here]
    by_cases same : (g.rows.items[i.toNat].movie == m) = true
    · simp only [same, if_true, Bool.true_or]
    · simp only [same, if_false, Bool.false_or, Bool.false_eq_true]
      exact next

/-- `has` tells whether a movie has a row among the grouped ones. -/
theorem has_eq {g : S11} {xs : List S7} (h : Grouped g xs) (m : Int32) : has.run g m = pure (occurs xs m) := by
  unfold has.run
  simp only [pure_bind, bucket_eq, h.first_eq, h.next_eq, h.last_eq]
  rw [has_loop _ _ _ g m rfl (h.last_le m)]
  congr 1
  rw [Bool.eq_iff_iff, occurs_iff, occurs_iff]
  have p := h.rows m
  rw [part] at p
  exact not_congr ⟨fun e => by rw [e] at p; exact p.nil_eq.symm, fun e => by rw [e] at p; exact p.eq_nil⟩

theorem reduced_loop (n : Nat) {g : S11} {ys : List S7} (h : Grouped g ys) : ∀ (i : UInt64) (xs out : List S7),
    i.toNat + n = xs.length → xs.length < 2^64 → out.length + n < 2^64 →
    reduced.b1 i (UInt64.ofNat xs.length) xs g ⟨out⟩ = pure ⟨out ++ (seg xs i.toNat xs.length).filter fun x => occurs ys x.movie⟩ := by
  induction n with
  | zero =>
    intro i xs out hi hx _
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [reduced.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.append_nil]
  | succ n ih =>
    intro i xs out hi hx ho
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < xs.length := by omega
    have next (out' : List S7) (h : out'.length ≤ out.length + 1) :=
      ih (UInt64.ofNat (i.toNat + 1)) xs out' (by rw [step_eq less]; omega) hx (by omega)
    simp only [step_eq less] at next
    rw [reduced.b1, seg_cons here (le_refl _), List.filter_cons]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, has_eq h, reduced.b9]
    by_cases a : occurs ys xs[i.toNat].movie = true
    · simp only [a, if_true]
      rw [push_eq (by omega)]
      simp only [pure_bind]
      rw [next _ (by simp), List.append_assoc, List.singleton_append]
    · simp only [a, if_false, Bool.false_eq_true]
      exact next _ (by omega)

/-- `reduced` keeps the rows whose movie occurs among the grouped ones. -/
theorem reduced_eq {g : S11} {ys : List S7} (h : Grouped g ys) (xs : List S7) (hx : xs.length < 2^64) :
    reduced.run xs g = pure ⟨xs.filter fun x => occurs ys x.movie⟩ := by
  unfold reduced.run
  simp only [pure_bind, length_eq hx]
  rw [reduced_loop xs.length h _ xs [] (by rw [zero64]; omega) hx (by simpa using hx), zero64, seg_all, List.nil_append]

/-- A row without its kind. -/
def plain (x : S8) : S7 := ⟨x.movie, x.id⟩

theorem reduced_kind_loop (n : Nat) {g : S11} {ys : List S7} (h : Grouped g ys) (kind : Int32) :
    ∀ (i : UInt64) (xs : List S8) (out : List S7), i.toNat + n = xs.length → xs.length < 2^64 → out.length + n < 2^64 →
    reduced_kind.b1 i (UInt64.ofNat xs.length) xs kind g ⟨out⟩ =
      pure ⟨out ++ ((seg xs i.toNat xs.length).filter fun x => x.kind == kind && occurs ys x.movie).map plain⟩ := by
  induction n with
  | zero =>
    intro i xs out hi hx _
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [reduced_kind.b1, seg_nil (by omega)]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, List.filter_nil, List.map_nil, List.append_nil]
  | succ n ih =>
    intro i xs out hi hx ho
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < xs.length := by omega
    have next (out' : List S7) (h : out'.length ≤ out.length + 1) :=
      ih (UInt64.ofNat (i.toNat + 1)) xs out' (by rw [step_eq less]; omega) hx (by omega)
    simp only [step_eq less] at next
    rw [reduced_kind.b1, seg_cons here (le_refl _), List.filter_cons]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, has_eq h, reduced_kind.b6, reduced_kind.b11]
    by_cases a : (xs[i.toNat].kind == kind) = true
    · by_cases b : occurs ys xs[i.toNat].movie = true
      · simp only [a, b, if_true, Bool.and_self, List.map_cons]
        rw [push_eq (by omega)]
        simp only [pure_bind]
        rw [next _ (by simp), List.append_assoc, List.singleton_append, plain]
      · simp only [a, b, if_true, Bool.and_false, Bool.false_eq_true, if_false]
        exact next _ (by omega)
    · simp only [a, Bool.false_and, Bool.false_eq_true, if_false]
      exact next _ (by omega)

/-- `reduced_kind` keeps the rows of one kind whose movie occurs among the grouped ones. -/
theorem reduced_kind_eq {g : S11} {ys : List S7} (h : Grouped g ys) (kind : Int32) (xs : List S8) (hx : xs.length < 2^64) :
    reduced_kind.run xs kind g = pure ⟨(xs.filter fun x => x.kind == kind && occurs ys x.movie).map plain⟩ := by
  unfold reduced_kind.run
  simp only [pure_bind, length_eq hx]
  rw [reduced_kind_loop xs.length h kind _ xs [] (by rw [zero64]; omega) hx (by simpa using hx), zero64, seg_all, List.nil_append]

end JobLight
