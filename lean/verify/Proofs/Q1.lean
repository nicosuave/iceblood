import Generated.Q1
import Blood.Lemmas
import Mathlib.Tactic

/- The join gives the rows of a nested loop: each, as often as it occurs, and in order. -/
namespace Q1
open Blood

/-- The rows that one `cast_info` gives. -/
def rowsOf (c : S1) (titles : List S2) : List S3 :=
  (titles.filter (·.id == c.movie_id)).map fun t => ⟨t.imdb_id, c.person_id⟩

def rows (casts : List S1) (titles : List S2) : List S3 := casts.flatMap (rowsOf · titles)

theorem toNat_ofNat {n : Nat} (h : n < 2^64) : (UInt64.ofNat n).toNat = n := by
  simp [UInt64.toNat_ofNat']; omega

theorem inner (n : Nat) : ∀ (i : UInt64) (titles all : List S2) (c : S1) (out : S4) (next end_ : UInt64) (casts : List S1),
    i.toNat + n = titles.length → titles.length < 2^64 →
    out.items.length + (rowsOf c (titles.drop i.toNat)).length < 2^64 →
    b6 i (UInt64.ofNat titles.length) titles c out next end_ casts all =
      b1 next end_ casts all ⟨out.items ++ rowsOf c (titles.drop i.toNat)⟩ := by
  induction n with
  | zero =>
    intro i titles all c out next end_ casts hi ht _
    have : ¬ i < UInt64.ofNat titles.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat ht]; omega
    have gone : titles.drop i.toNat = [] := List.drop_eq_nil_of_le (by omega)
    rw [b6]
    simp [this, gone, rowsOf]
  | succ n ih =>
    intro i titles all c out next end_ casts hi ht hout
    have here : i.toNat < titles.length := by omega
    have less : i < UInt64.ofNat titles.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat ht]; exact here
    have step : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat (by omega)
    have split : titles.drop i.toNat = titles[i.toNat] :: titles.drop (i.toNat + 1) := List.drop_eq_getElem_cons here
    rw [b6]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq here]
    rw [split] at hout ⊢
    by_cases same : titles[i.toNat].id = c.movie_id
    · simp only [rowsOf, List.filter_cons, same, beq_self_eq_true, if_true, List.map_cons, List.length_cons] at hout ⊢
      rw [push_eq (by omega)]
      simp only [pure_bind]
      rw [b14]
      simp only [pure_bind]
      rw [ih _ titles all c _ next end_ casts (by omega) ht (by
        simp only [step, rowsOf, List.length_append, List.length_cons, List.length_nil]; omega)]
      simp only [step, rowsOf, List.append_assoc, List.cons_append, List.nil_append]
    · simp only [rowsOf, List.filter_cons, beq_iff_eq, same, if_false] at hout ⊢
      rw [b14]
      simp only [pure_bind]
      rw [ih _ titles all c _ next end_ casts (by omega) ht (by simpa only [step, rowsOf] using hout)]
      simp only [step, rowsOf]

theorem outer (n : Nat) : ∀ (i : UInt64) (casts : List S1) (titles : List S2) (out : S4),
    i.toNat + n = casts.length → casts.length < 2^64 → titles.length < 2^64 →
    out.items.length + (rows (casts.drop i.toNat) titles).length < 2^64 →
    b1 i (UInt64.ofNat casts.length) casts titles out = pure ⟨out.items ++ rows (casts.drop i.toNat) titles⟩ := by
  induction n with
  | zero =>
    intro i casts titles out hi hc _ _
    have : ¬ i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat hc]; omega
    have gone : casts.drop i.toNat = [] := List.drop_eq_nil_of_le (by omega)
    rw [b1]
    simp [this, gone, rows]
  | succ n ih =>
    intro i casts titles out hi hc ht hout
    have here : i.toNat < casts.length := by omega
    have less : i < UInt64.ofNat casts.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat hc]; exact here
    have step : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat (by omega)
    have split : casts.drop i.toNat = casts[i.toNat] :: casts.drop (i.toNat + 1) := List.drop_eq_getElem_cons here
    have zero : (UInt64.ofInt 0).toNat = 0 := by decide
    rw [split] at hout ⊢
    simp only [rows, List.flatMap_cons, List.length_append] at hout ⊢
    rw [b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq here, length_eq ht]
    rw [inner titles.length _ titles titles _ _ _ _ _ (by omega) ht (by simp only [zero, List.drop_zero]; omega)]
    simp only [zero, List.drop_zero]
    rw [ih _ casts titles _ (by omega) hc ht (by simp only [step, rows, List.length_append]; omega)]
    simp only [step, rows, List.append_assoc]

/-- No trap, no endless loop, and these rows. -/
theorem run_eq (casts : List S1) (titles : List S2) (hc : casts.length < 2^64) (ht : titles.length < 2^64)
    (hr : (rows casts titles).length < 2^64) : run casts titles = pure ⟨rows casts titles⟩ := by
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  rw [run]
  simp only [pure_bind, length_eq hc]
  rw [outer casts.length _ casts titles _ (by omega) hc ht (by simpa [zero] using hr)]
  simp [zero]

end Q1
