import Proofs.Overlap

namespace PageMayReach
open Blood

theorem skipCorrect : SkipCorrect := by
  intro index page leaf plain nulls nans range h
  have last : b1 index page plain nans leaf range = pure false →
      (index.null_pages.items[page.toNat]? = some true) ∨
      (index.null_pages.items[page.toNat]? = some false ∧ plain = true ∧
        ∃ min max least greatest, index.mins.items[page.toNat]? = some min ∧ index.maxs.items[page.toNat]? = some max ∧
          ends_of.run min.items max.items leaf nans = pure (.Some (least, greatest)) ∧
          ∀ v, least ≤ v → v ≤ greatest → ¬ (range.lo ≤ v ∧ v ≤ range.hi)) := by
    intro h
    simp only [b1, pure_bind] at h
    obtain ⟨null, e, h⟩ := of_bind h
    cases null
    swap
    · exact .inl (of_index e)
    refine .inr ⟨of_index e, ?_⟩
    cases plain
    · simp at h; exact absurd (pure_inj h) (by decide)
    refine ⟨rfl, ?_⟩
    simp only [Bool.false_eq_true, if_false, Bool.not_true] at h
    obtain ⟨min, e1, h⟩ := of_bind h
    obtain ⟨n1, l1, h⟩ := of_bind h
    obtain ⟨b1, s1, h⟩ := of_bind h
    obtain ⟨max, e2, h⟩ := of_bind h
    obtain ⟨n2, l2, h⟩ := of_bind h
    obtain ⟨b2, s2, h⟩ := of_bind h
    obtain ⟨ends, e3, h⟩ := of_bind h
    have whole : ∀ {xs ys : List UInt8} {n}, length xs = pure n → slice .undefined xs (UInt64.ofInt 0) n = pure ys → ys = xs := by
      intro xs ys n l s
      by_cases small : xs.length < 2^64
      · rw [length_eq small] at l; rw [← pure_inj l, slice_all small] at s; exact (pure_inj s).symm
      · rw [length, if_neg small] at l; exact absurd l trap_ne
    rw [whole l1 s1, whole l2 s2] at e3
    rcases ends with _ | ⟨least, greatest⟩
    · have : ((.None : E14).tag == UInt8.ofInt 1) = false := by decide
      simp only [this, Bool.false_eq_true, if_false] at h; exact absurd (pure_inj h) (by decide)
    refine ⟨min, max, least, greatest, of_index e1, of_index e2, e3, fun v a b ⟨c, d⟩ => ?_⟩
    obtain ⟨n, run, pos⟩ := overlapCorrect least greatest range.lo range.hi .None v a b c d (by simp)
    have : ((.Some (least, greatest) : E14).tag == UInt8.ofInt 1) = true := rfl
    have zero : UInt64.ofInt 0 = 0 := by decide
    simp only [this, if_true, pure_bind, run, zero] at h
    have := pure_inj h
    simp only [decide_eq_false_iff_not] at this
    exact this pos
  have top : ∀ {b}, b9 b index page plain nans leaf range = pure false → b = false ∧ b1 index page plain nans leaf range = pure false := by
    intro b h
    cases b
    · exact ⟨rfl, by simpa [b9] using h⟩
    · simp [b9] at h; exact absurd (pure_inj h) (by decide)
  have never : b4 index page plain nans leaf range ≠ pure false := fun h => by
    simp only [b4, pure_bind] at h; exact absurd (top h).1 (by decide)
  simp only [run, pure_bind] at h
  cases o : range.or_null
  · simp only [o, Bool.false_eq_true, if_false] at h
    rcases last h with a | a
    · exact .inl ⟨a, rfl⟩
    · exact .inr ⟨a.1, by simp, a.2⟩
  · simp only [o, if_true] at h
    cases nulls
    swap
    · simp only [if_true] at h; exact absurd h never
    simp only [Bool.false_eq_true, if_false] at h
    obtain ⟨null, e, h⟩ := of_bind h
    cases null
    swap
    · simp only [if_true] at h; exact absurd h never
    simp only [Bool.false_eq_true, if_false] at h
    have known := of_index e
    rcases last (top h).2 with a | a
    · rw [known] at a; exact absurd a (by simp)
    · exact .inr ⟨a.1, by simp, a.2⟩

theorem index_some {α : Type} {t : Trap} {xs : List α} {i : UInt64} {a : α} (h : xs[i.toNat]? = some a) : index t xs i = pure a := by
  simp [index, h]

/-- An INT64 bound is read as written, or as nothing if it is negative in a column without signs. -/
theorem int64_bound {bytes : List UInt8} {v : Int64} {leaf : S11} (kind : leaf.phys_type = .Int64) (h : Int64Bytes bytes v) :
    whole_bound.run bytes leaf = pure (.Some v) ∨ whole_bound.run bytes leaf = pure .None := by
  obtain ⟨size, rfl⟩ := h
  have length : Blood.length bytes = pure (UInt64.ofInt 8) := by rw [length_eq (by omega), size]; rfl
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  have load : load_i64_le.run bytes (UInt64.ofInt 0) = pure (Int64.ofInt (littleEndian bytes)) := by
    have all : bytes.take 8 = bytes := List.take_of_length_le (by omega)
    simp only [load_i64_le.run, pure_bind, Blood.load, zero, size, Nat.zero_add, le_refl, if_true, List.drop_zero, all, Blood.cast,
      Machine.value, Machine.wrap]
    congr 1
    apply Int64.toInt_inj.mp
    simp only [UInt64.toNat_ofNat', Int64.toInt_ofInt, Int64.size]
    push_cast
    exact Int.emod_bmod _ 18446744073709551616
  have read : int_bound.run bytes .Int64 = pure (.Some (Int64.ofInt (littleEndian bytes))) := by
    have a : Eq_for_PhysicalType.run .Int64 .Int32 = pure false := rfl
    have b : Eq_for_PhysicalType.run .Int64 .Int64 = pure true := rfl
    simp only [int_bound.run, int_bound.b1, pure_bind, a, b, Bool.false_eq_true, if_false, if_true, length, beq_self_eq_true, load]
  generalize Int64.ofInt (littleEndian bytes) = v at read ⊢
  have none : ((.Some v : E12).tag == UInt8.ofInt 0) = false := rfl
  have some : ((.Some v : E12).tag == UInt8.ofInt 1) = true := rfl
  simp only [whole_bound.run, whole_bound.b3, whole_bound.b8, kind, read, pure_bind, none, some, Bool.false_eq_true, if_false, if_true]
  cases leaf.is_unsigned
  · simp
  · by_cases n : v < Int64.ofInt 0
    · right; simp only [n, decide_true, if_true]
    · left; simp only [n, decide_false, Bool.false_eq_true, if_false, if_true]

theorem int64Correct : Int64Correct := by
  intro index page leaf plain nulls nans range min max least greatest v kind notNull e1 e2 m1 m2 h1 h2 h3 h4
  have some : ∀ v, ((.Some v : E12).tag == UInt8.ofInt 1) = true := fun _ => rfl
  have none : ((.None : E12).tag == UInt8.ofInt 1) = false := rfl
  have ends : ends_of.run min.items max.items leaf nans = pure (.Some (least, greatest)) ∨
      ends_of.run min.items max.items leaf nans = pure .None := by
    have a : ((.Int64 : E6).tag == UInt8.ofInt 4) = false := by decide
    have b : ((.Int64 : E6).tag == UInt8.ofInt 5) = false := by decide
    simp only [ends_of.run, ends_of.b7, pure_bind, kind, a, b, Bool.false_eq_true, if_false, Bool.not_false, if_true]
    rcases int64_bound kind m1 with x | x <;> rcases int64_bound kind m2 with y | y <;>
      simp only [x, y, pure_bind, some, none, if_true, Bool.false_eq_true, if_false, true_or, or_true]
  have block : b1 index page plain nans leaf range = pure true := by
    have l1 : min.items.length < 2^64 := by rw [m1.1]; decide
    have l2 : max.items.length < 2^64 := by rw [m2.1]; decide
    cases plain
    · simp [b1, index_some notNull]
    simp only [b1, pure_bind, index_some notNull, index_some e1, index_some e2, length_eq l1, length_eq l2, slice_all l1, slice_all l2,
      Bool.false_eq_true, if_false, Bool.not_true]
    rcases ends with e | e
    · obtain ⟨n, run, pos⟩ := overlapCorrect least greatest range.lo range.hi .None v h1 h2 h3 h4 (by simp)
      have tag : ((.Some (least, greatest) : E14).tag == UInt8.ofInt 1) = true := rfl
      have zero : UInt64.ofInt 0 = 0 := by decide
      have pos' : n > 0 := pos
      simp only [e, pure_bind, tag, if_true, run, zero, pos', decide_true]
    · have tag : ((.None : E14).tag == UInt8.ofInt 1) = false := rfl
      simp only [e, pure_bind, tag, Bool.false_eq_true, if_false]
  simp only [run, pure_bind, b4, b9, index_some notNull, block]
  cases range.or_null <;> cases nulls <;> simp

end PageMayReach
