import Generated.JobLight
import Blood.Lemmas
import Mathlib.Tactic

/- Parts of lists, and the small functions: `bucket`, `spread` and `mask_of`. -/
namespace JobLight
open Blood

/-- The elements from position `i` up to position `j`. -/
def seg {α : Type} (xs : List α) (i j : Nat) : List α := (xs.take j).drop i

theorem seg_nil {α : Type} {xs : List α} {i j : Nat} (h : j ≤ i) : seg xs i j = [] :=
  List.drop_eq_nil_of_le ((List.length_take_le _ _).trans h)

theorem seg_cons {α : Type} {xs : List α} {i j : Nat} (h : i < j) (hj : j ≤ xs.length) :
    seg xs i j = xs[i] :: seg xs (i + 1) j := by
  have here : i < (xs.take j).length := by rw [List.length_take]; omega
  rw [seg, List.drop_eq_getElem_cons here, List.getElem_take, seg]

theorem seg_all {α : Type} (xs : List α) : seg xs 0 xs.length = xs := by simp [seg]

theorem zero64 : (UInt64.ofInt 0).toNat = 0 := by decide

/-- One step of a loop's counter that hasn't reached its end. -/
theorem step_eq {i hi : UInt64} (h : i < hi) : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := by
  rw [UInt64.lt_iff_toNat_lt] at h
  have := hi.toNat_lt
  exact toNat_ofNat64 (by omega)

theorem add_step {t : Trap} {i hi : UInt64} (h : i < hi) : add t i (UInt64.ofInt 1) = pure (UInt64.ofNat (i.toNat + 1)) := by
  rw [UInt64.lt_iff_toNat_lt] at h
  have := hi.toNat_lt
  exact add_one (by omega)

/-- The bucket of a movie. -/
def bkt (m : Int32) (mask : UInt64) : UInt64 := (Blood.cast (Blood.cast m : Int64) : UInt64) &&& mask

theorem bucket_eq (m : Int32) (mask : UInt64) : bucket.run m mask = pure (bkt m mask) := by
  simp only [bucket.run, pure_bind, bkt]

theorem bkt_le (m : Int32) (mask : UInt64) : (bkt m mask).toNat ≤ mask.toNat := by
  rw [bkt, UInt64.toNat_and]; exact Nat.and_le_right

/-- `spread` gives some mask below `2^26`. -/
theorem spread_eq (x : UInt64) : ∃ r, spread.run x = pure r ∧ r.toNat < 2^26 := by
  unfold spread.run
  simp only [pure_bind, shiftBy_eq (show (UInt64.ofInt 1).toNat < 64 by decide), shiftBy_eq (show (UInt64.ofInt 2).toNat < 64 by decide),
    shiftBy_eq (show (UInt64.ofInt 4).toNat < 64 by decide), shiftBy_eq (show (UInt64.ofInt 8).toNat < 64 by decide),
    shiftBy_eq (show (UInt64.ofInt 16).toNat < 64 by decide)]
  refine ⟨_, rfl, ?_⟩
  rw [UInt64.toNat_and]
  exact lt_of_le_of_lt Nat.and_le_right (by decide)

theorem mask_loop (n : Nat) : ∀ (i : UInt64) (xs all : List S7) (s : UInt64), i.toNat + n = xs.length → xs.length < 2^64 →
    all.length < 2^64 → ∃ r, mask_of.b1 i (UInt64.ofNat xs.length) xs s all = pure r ∧ r.toNat < 2^26 := by
  induction n with
  | zero =>
    intro i xs all s hi hx ha
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    obtain ⟨a, ea, _⟩ := spread_eq s
    obtain ⟨b, eb, hb⟩ := spread_eq (UInt64.ofNat all.length <<< UInt64.ofInt 3)
    rw [mask_of.b1]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, ea, length_eq ha,
      shiftBy_eq (show (UInt64.ofInt 3).toNat < 64 by decide), eb]
    refine ⟨_, rfl, ?_⟩
    rw [UInt64.toNat_and]
    exact lt_of_le_of_lt Nat.and_le_right hb
  | succ n ih =>
    intro i xs all s hi hx ha
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [mask_of.b1]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq (show i.toNat < xs.length by omega)]
    exact ih _ xs all _ (by rw [step_eq less]; omega) hx ha

/-- `mask_of` gives some mask below `2^26`. -/
theorem mask_of_eq (xs : List S7) (h : xs.length < 2^64) : ∃ r, mask_of.run xs = pure r ∧ r.toNat < 2^26 := by
  unfold mask_of.run
  simp only [pure_bind, length_eq h]
  exact mask_loop xs.length _ xs xs _ (by rw [zero64]; omega) h h

end JobLight
