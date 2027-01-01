import Proofs.Group

/- The marks: a movie that isn't marked has no row. -/
namespace JobLight
open Blood

theorem bit_or {a b : UInt64} {k : Nat} : bit (a ||| b) k = (bit a k || bit b k) := by
  simp [bit, UInt64.toNat_or, Nat.testBit_or]

theorem bit_one_shl {s : UInt64} (h : s.toNat < 64) : bit (UInt64.ofInt 1 <<< s) s.toNat = true := by
  have one : (UInt64.ofInt 1).toNat = 2^1 - 1 := by decide
  simp only [bit, UInt64.toNat_shiftLeft, one, Nat.mod_eq_of_lt h, Nat.testBit_mod_two_pow, Nat.testBit_shiftLeft, Nat.testBit_two_pow_sub_one]
  simp [h]

theorem bit_test {w s : UInt64} (h : s.toNat < 64) : ((w >>> s) &&& UInt64.ofInt 1 == UInt64.ofInt 1) = bit w s.toNat := by
  have one : (UInt64.ofInt 1).toNat = 1 := by decide
  rw [Bool.eq_iff_iff, beq_iff_eq, ← UInt64.toNat_inj, UInt64.toNat_and, one, UInt64.toNat_shiftRight, Nat.mod_eq_of_lt h, bit,
    Nat.testBit_eq_decide_div_mod_eq, Nat.shiftRight_eq_div_pow, Nat.and_one_is_mod, decide_eq_true_eq]

def Marked (words : List UInt64) (b : Nat) : Prop := ∃ w, words[b / 64]? = some w ∧ bit w (b % 64) = true

/-- The bucket of a movie as the program computes it. -/
def place (mask : UInt64) (r : S7) : UInt64 := (Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask

theorem place_word (x : UInt64) : (x >>> UInt64.ofInt 6).toNat = x.toNat / 64 := by
  rw [UInt64.toNat_shiftRight, show (UInt64.ofInt 6).toNat = 6 by decide, Nat.shiftRight_eq_div_pow]
theorem place_bit (x : UInt64) : (x &&& UInt64.ofInt 63).toNat = x.toNat % 64 := by
  rw [UInt64.toNat_and, show (UInt64.ofInt 63).toNat = 63 by decide]; exact Nat.and_two_pow_sub_one_eq_mod x.toNat 6

theorem set_marks {words : List UInt64} {b c : Nat} {w v : UInt64} (get : words[b / 64]? = some w) (hv : bit v (b % 64) = true) :
    (Marked words c ∨ c = b) → Marked (words.set (b / 64) (w ||| v)) c := by
  have inside := (List.getElem?_eq_some_iff.mp get).1
  rintro (⟨x, h, hx⟩ | rfl)
  · by_cases e : b / 64 = c / 64
    · rw [← e, get] at h
      obtain rfl := Option.some.inj h
      exact ⟨_, by rw [← e, List.getElem?_set_self inside], by rw [bit_or, hx]; rfl⟩
    · exact ⟨x, by rw [List.getElem?_set_ne e]; exact h, hx⟩
  · exact ⟨_, List.getElem?_set_self inside, by rw [bit_or, hv, Bool.or_true]⟩

theorem mark_loop (mask : UInt64) (n : Nat) : ∀ (i : UInt64) (rows : List S7) (words : List UInt64), i.toNat + n = rows.length →
    rows.length < 2^64 → words.length = mask.toNat / 64 + 1 → (∀ r ∈ rows.take i.toNat, Marked words (bin mask r)) →
    ∃ words', marks.b13 i (UInt64.ofNat rows.length) rows mask ⟨words⟩ = pure ⟨mask, ⟨words'⟩⟩ ∧
      words'.length = mask.toNat / 64 + 1 ∧ ∀ r ∈ rows, Marked words' (bin mask r) := by
  have six : (UInt64.ofInt 6).toNat < 64 := by decide
  induction n with
  | zero =>
    intro i rows words h big size done
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    rw [marks.b13]
    exact ⟨words, by simp [no], size, by rwa [List.take_of_length_le (by omega)] at done⟩
  | succ n ih =>
    intro i rows words h big size done
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have low := bin_le mask rows[i.toNat]
    have inside : bin mask rows[i.toNat] / 64 < words.length := by rw [size]; have := Nat.div_le_div_right (c := 64) low; omega
    have word : (place mask rows[i.toNat] >>> UInt64.ofInt 6).toNat = bin mask rows[i.toNat] / 64 := place_word _
    have amount : (place mask rows[i.toNat] &&& UInt64.ofInt 63).toNat = bin mask rows[i.toNat] % 64 := place_bit _
    have shift : (place mask rows[i.toNat] &&& UInt64.ofInt 63).toNat < 64 := by rw [amount]; omega
    have get : index .boundsCheck words (place mask rows[i.toNat] >>> UInt64.ofInt 6) = pure words[bin mask rows[i.toNat] / 64] :=
      index_some (by rw [word, List.getElem?_eq_getElem inside])
    have put : ∀ v, store .boundsCheck words (place mask rows[i.toNat] >>> UInt64.ofInt 6) v = pure (words.set (bin mask rows[i.toNat] / 64) v) :=
      fun v => by rw [store_eq (by rw [word]; exact inside), word]
    simp only [place] at get put shift amount
    have one := bit_one_shl shift
    rw [amount] at one
    have mark := fun c => set_marks (c := c) (List.getElem?_eq_getElem inside) one
    rw [marks.b13]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq here, bucket_eq,
      shiftBy_eq six, shiftBy_eq shift, get, put]
    refine ih _ rows _ (by omega) big (by rw [List.length_set]; exact size) ?_
    rw [up, List.take_succ_eq_append_getElem here]
    intro r hr
    rw [List.mem_append, List.mem_singleton] at hr
    rcases hr with hr | rfl
    · exact mark _ (.inl (done r hr))
    · exact mark _ (.inr rfl)

theorem clear_loop (n : Nat) : ∀ (i stop mask : UInt64) (words : List UInt64) (rows : List S7), i.toNat + n = stop.toNat →
    words.length = i.toNat → rows.length < 2^64 →
    ∃ words', words'.length = stop.toNat ∧ marks.b7 i stop ⟨words⟩ rows mask = marks.b13 (UInt64.ofInt 0) (UInt64.ofNat rows.length) rows mask ⟨words'⟩ := by
  induction n with
  | zero =>
    intro i stop mask words rows h size big
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    exact ⟨words, by omega, by rw [marks.b7]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, length_eq big]⟩
  | succ n ih =>
    intro i stop mask words rows h size big
    have top := stop.toNat_lt
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    rw [marks.b7]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), push_eq (show words.length + 1 < 2^64 by omega)]
    exact ih _ stop mask _ rows (by omega) (by rw [up, ← size]; simp) big

theorem marks_start (n : Nat) : ∀ (i m : UInt64) (rows : List S7), i.toNat + n = rows.length → rows.length < 2^64 →
    ∃ mask, mask.toNat < 2^26 ∧ marks.b1 i (UInt64.ofNat rows.length) rows m rows =
      marks.b7 (UInt64.ofInt 0) (UInt64.ofNat (mask.toNat / 64 + 1)) ⟨[]⟩ rows mask := by
  induction n with
  | zero =>
    intro i m rows h big
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    obtain ⟨mask, hm, low⟩ := spread_lt m
    refine ⟨mask, low, ?_⟩
    rw [marks.b1]
    simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, hm, shiftBy_eq (show (UInt64.ofInt 6).toNat < 64 by decide)]
    rw [add_one (by rw [place_word]; omega), place_word]; rfl
  | succ n ih =>
    intro i m rows h big
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 big
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    rw [marks.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq (show i.toNat < rows.length by omega)]
    exact ih _ _ rows (by omega) big

/-- The marks end without a trap, and a movie that isn't marked has no row. -/
theorem marks_eq (rows : List S7) (big : rows.length < 2^64) :
    ∃ m, marks.run rows = pure m ∧ ∀ c : S7, ∃ b, marked.run m c.movie = pure b ∧ (b = false → ∀ r ∈ rows, r.movie ≠ c.movie) := by
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  obtain ⟨mask, low, first⟩ := marks_start rows.length (UInt64.ofInt 0) (UInt64.ofInt 0) rows (by omega) big
  have stop : (UInt64.ofNat (mask.toNat / 64 + 1)).toNat = mask.toNat / 64 + 1 := toNat_ofNat64 (by omega)
  obtain ⟨words, size, second⟩ := clear_loop (mask.toNat / 64 + 1) (UInt64.ofInt 0) (UInt64.ofNat (mask.toNat / 64 + 1)) mask [] rows
    (by omega) (by rw [zero]; rfl) big
  obtain ⟨words', third, size', all⟩ := mark_loop mask rows.length (UInt64.ofInt 0) rows words (by omega) big (by omega) (by rw [zero]; simp)
  refine ⟨⟨mask, ⟨words'⟩⟩, by simp only [marks.run, pure_bind, length_eq big]; rw [first, second, third], fun c => ?_⟩
  have inside : bin mask c / 64 < words'.length := by rw [size']; have := Nat.div_le_div_right (c := 64) (bin_le mask c); omega
  have word : (place mask c >>> UInt64.ofInt 6).toNat = bin mask c / 64 := place_word _
  have amount : (place mask c &&& UInt64.ofInt 63).toNat = bin mask c % 64 := place_bit _
  have shift : (place mask c &&& UInt64.ofInt 63).toNat < 64 := by rw [amount]; omega
  have get : index .boundsCheck words' (place mask c >>> UInt64.ofInt 6) = pure words'[bin mask c / 64] :=
    index_some (by rw [word, List.getElem?_eq_getElem inside])
  simp only [place] at get shift amount
  refine ⟨bit words'[bin mask c / 64] (bin mask c % 64), ?_, fun off r hr same => ?_⟩
  · simp only [marked.run, pure_bind, bucket_eq, shiftBy_eq (show (UInt64.ofInt 6).toNat < 64 by decide), shiftBy_eq shift, get, bit_test shift, amount]
  · obtain ⟨w, hw, on⟩ := all r hr
    have e : bin mask r = bin mask c := by simp [bin, same]
    rw [e, List.getElem?_eq_getElem inside] at hw
    rw [e, ← Option.some.inj hw, off] at on
    exact absurd on (by decide)

end JobLight
