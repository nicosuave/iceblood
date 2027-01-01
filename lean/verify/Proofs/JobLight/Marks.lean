import Proofs.JobLight.Filter

/- `marks` sets a bit for the bucket of every row, so a movie whose bit is clear has no row. -/
namespace JobLight
open Blood

/-- The word that holds the bit of bucket `b`. -/
def wordOf (b : UInt64) : UInt64 := b >>> UInt64.ofInt 6

/-- The place of the bit of bucket `b` in its word. -/
def bitOf (b : UInt64) : UInt64 := b &&& UInt64.ofInt 63

theorem wordOf_toNat (b : UInt64) : (wordOf b).toNat = b.toNat / 64 := by
  rw [wordOf, UInt64.toNat_shiftRight, show (UInt64.ofInt 6).toNat % 64 = 6 by decide, Nat.shiftRight_eq_div_pow]

theorem bitOf_lt (b : UInt64) : (bitOf b).toNat < 64 := by
  rw [bitOf, UInt64.toNat_and]
  exact lt_of_le_of_lt Nat.and_le_right (by decide)

theorem bit_or (a b : UInt64) (k : Nat) : bit (a ||| b) k = (bit a k || bit b k) := by
  simp [bit, UInt64.toNat_or, Nat.testBit_or]

theorem bit_one_shl {k : UInt64} (h : k.toNat < 64) : bit (UInt64.ofInt 1 <<< k) k.toNat = true := by
  rw [bit, UInt64.toNat_shiftLeft, show (UInt64.ofInt 1).toNat = 1 by decide, Nat.mod_eq_of_lt h, Nat.testBit_mod_two_pow,
    Nat.testBit_shiftLeft]
  simp [h]

theorem shr_and_one {w k : UInt64} (h : k.toNat < 64) : (w >>> k &&& UInt64.ofInt 1 == UInt64.ofInt 1) = bit w k.toNat := by
  rw [Bool.eq_iff_iff, beq_iff_eq, ← UInt64.toNat_inj, UInt64.toNat_and, UInt64.toNat_shiftRight, Nat.mod_eq_of_lt h,
    show (UInt64.ofInt 1).toNat = 1 by decide, Nat.and_one_is_mod, bit, Nat.testBit_eq_decide_div_mod_eq, Nat.shiftRight_eq_div_pow,
    decide_eq_true_eq]

/-- The bit of bucket `b` is set. -/
def Set_ (words : List UInt64) (b : UInt64) : Prop := ∃ w, words[(wordOf b).toNat]? = some w ∧ bit w (bitOf b).toNat = true

/-- Setting a bit keeps those that are set. -/
theorem Set_.mono {words : List UInt64} {b c old : UInt64} (h : Set_ words b) (ho : words[(wordOf c).toNat]? = some old) (more : UInt64) :
    Set_ (words.set (wordOf c).toNat (old ||| more)) b := by
  obtain ⟨w, ew, hw⟩ := h
  by_cases same : (wordOf c).toNat = (wordOf b).toNat
  · have inside := (List.getElem?_eq_some_iff.mp ho).1
    obtain rfl : old = w := by rw [same, ew] at ho; exact (Option.some.inj ho).symm
    exact ⟨old ||| more, by rw [← same, List.getElem?_set_self inside], by rw [bit_or, hw, Bool.true_or]⟩
  · exact ⟨w, by rw [List.getElem?_set_ne same]; exact ew, hw⟩

/-- `s` has a word for every bucket and the bit of every row. -/
structure Marked (s : S12) (xs : List S7) : Prop where
  size : s.words.items.length = s.mask.toNat / 64 + 1
  bits : ∀ x ∈ xs, Set_ s.words.items (bkt x.movie s.mask)

theorem mark_loop (n : Nat) : ∀ (i : UInt64) (xs : List S7) (mask : UInt64) (words : List UInt64), i.toNat + n = xs.length →
    xs.length < 2^64 → Marked ⟨mask, ⟨words⟩⟩ (xs.take i.toNat) →
    ∃ s, marks.b13 i (UInt64.ofNat xs.length) xs mask ⟨words⟩ = pure s ∧ Marked s xs := by
  induction n with
  | zero =>
    intro i xs mask words hi hx h
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [List.take_of_length_le (by omega)] at h
    refine ⟨_, ?_, h⟩
    rw [marks.b13]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false]
  | succ n ih =>
    intro i xs mask words hi hx h
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < xs.length := by omega
    have size : words.length = mask.toNat / 64 + 1 := h.size
    have inside : (wordOf (bkt xs[i.toNat].movie mask)).toNat < words.length := by
      have := bkt_le xs[i.toNat].movie mask
      rw [wordOf_toNat, size]; omega
    have small := bitOf_lt (bkt xs[i.toNat].movie mask)
    have old := List.getElem?_eq_getElem inside
    have bits : ∀ x ∈ xs.take i.toNat, Set_ words (bkt x.movie mask) := h.bits
    rw [marks.b13]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, bucket_eq,
      shiftBy_eq (show (UInt64.ofInt 6).toNat < 64 by decide)]
    rw [← bitOf, ← wordOf, shiftBy_eq small, index_eq inside]
    simp only [pure_bind]
    rw [store_eq inside]
    simp only [pure_bind]
    refine ih _ xs mask _ (by rw [step_eq less]; omega) hx ⟨by simpa only [List.length_set] using size, ?_⟩
    rw [step_eq less, List.take_add_one, List.getElem?_eq_getElem here]
    intro x hx
    rcases List.mem_append.mp hx with hx | hx
    · exact (bits x hx).mono old _
    · obtain rfl : x = xs[i.toNat] := by simpa using hx
      exact ⟨_, List.getElem?_set_self inside, by rw [bit_or, bit_one_shl small, Bool.or_true]⟩

theorem clear_loop (n : Nat) : ∀ (i size : UInt64) (xs : List S7) (mask : UInt64), i.toNat + n = size.toNat → xs.length < 2^64 →
    marks.b7 i size ⟨List.replicate i.toNat 0⟩ xs mask =
      marks.b13 (UInt64.ofInt 0) (UInt64.ofNat xs.length) xs mask ⟨List.replicate size.toNat 0⟩ := by
  induction n with
  | zero =>
    intro i size xs mask hi hx
    have done : ¬ i < size := by rw [UInt64.lt_iff_toNat_lt]; omega
    have same : i.toNat = size.toNat := by omega
    rw [marks.b7]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, length_eq hx, same]
  | succ n ih =>
    intro i size xs mask hi hx
    have less : i < size := by rw [UInt64.lt_iff_toNat_lt]; omega
    have bound := size.toNat_lt
    have none : UInt64.ofInt 0 = 0 := by decide
    rw [marks.b7]
    simp only [pure_bind, less, decide_true, if_true, add_step less]
    rw [push_eq (by rw [List.length_replicate]; omega)]
    simp only [pure_bind]
    rw [← ih (UInt64.ofNat (i.toNat + 1)) size xs mask (by rw [step_eq less]; omega) hx, step_eq less, none, ← List.replicate_succ']

theorem gather_loop (n : Nat) : ∀ (i : UInt64) (xs all : List S7) (sum : UInt64), i.toNat + n = xs.length → xs.length < 2^64 →
    all.length < 2^64 → ∃ s, marks.b1 i (UInt64.ofNat xs.length) xs sum all = pure s ∧ Marked s all := by
  induction n with
  | zero =>
    intro i xs all sum hi hx ha
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    obtain ⟨mask, em, hm⟩ := spread_eq sum
    have word := wordOf_toNat mask
    have size : (UInt64.ofNat ((wordOf mask).toNat + 1)).toNat = mask.toNat / 64 + 1 := by rw [word]; exact toNat_ofNat64 (by omega)
    have clear := clear_loop (mask.toNat / 64 + 1) (UInt64.ofInt 0) (UInt64.ofNat ((wordOf mask).toNat + 1)) all mask
      (by rw [zero64, size]; omega) ha
    obtain ⟨s, es, hs⟩ := mark_loop all.length (UInt64.ofInt 0) all mask (List.replicate (mask.toNat / 64 + 1) 0)
      (by rw [zero64]; omega) ha ⟨by simp, by rw [zero64]; simp⟩
    refine ⟨s, ?_, hs⟩
    rw [marks.b1]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, em, shiftBy_eq (show (UInt64.ofInt 6).toNat < 64 by decide)]
    rw [← wordOf, add_one (by omega)]
    rw [size, zero64] at clear
    exact clear.trans es
  | succ n ih =>
    intro i xs all sum hi hx ha
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    rw [marks.b1]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq (show i.toNat < xs.length by omega)]
    exact ih _ xs all _ (by rw [step_eq less]; omega) hx ha

/-- `marks` ends without a trap and has the bit of every row. -/
theorem marks_eq (xs : List S7) (hx : xs.length < 2^64) : ∃ s, marks.run xs = pure s ∧ Marked s xs := by
  unfold marks.run
  simp only [pure_bind, length_eq hx]
  exact gather_loop xs.length _ xs xs _ (by rw [zero64]; omega) hx hx

/-- `marked` ends without a trap, and is true for every movie that has a row. -/
theorem marked_eq {s : S12} {xs : List S7} (h : Marked s xs) (m : Int32) :
    ∃ b, marked.run s m = pure b ∧ (occurs xs m = true → b = true) := by
  have inside : (wordOf (bkt m s.mask)).toNat < s.words.items.length := by
    have := bkt_le m s.mask
    rw [wordOf_toNat, h.size]; omega
  have small := bitOf_lt (bkt m s.mask)
  refine ⟨bit s.words.items[(wordOf (bkt m s.mask)).toNat] (bitOf (bkt m s.mask)).toNat, ?_, fun o => ?_⟩
  · unfold marked.run
    simp only [pure_bind, bucket_eq, shiftBy_eq (show (UInt64.ofInt 6).toNat < 64 by decide)]
    rw [← bitOf, ← wordOf, shiftBy_eq small, index_eq inside]
    simp only [pure_bind, shr_and_one small]
  · obtain ⟨x, hx, same⟩ := List.any_eq_true.mp o
    obtain ⟨w, ew, hw⟩ := h.bits x hx
    rw [beq_iff_eq.mp same, List.getElem?_eq_getElem inside] at ew
    rw [Option.some.inj ew, ← beq_iff_eq.mp same]; exact hw

end JobLight
