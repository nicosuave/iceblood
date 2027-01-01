import Spec.Q46
import Proofs.Q46Run
import Proofs.Bag

namespace JobLight
open Blood

def years (titles : List S7) : List S7 := titles.filter fun t => decide (t.id ≥ Int32.ofInt 2009) && decide (t.id ≤ Int32.ofInt 2013)

theorem years_eq (titles : List S7) : years titles = titles.filter fun t => decide (t.id.toInt > 2008 ∧ t.id.toInt < 2014) := by
  apply List.filter_congr
  intro t _
  have a : (Int32.ofInt 2009).toInt = 2009 := by decide
  have b : (Int32.ofInt 2013).toInt = 2013 := by decide
  rw [← Bool.decide_and]
  apply decide_eq_decide.mpr
  rw [ge_iff_le, Int32.le_iff_toInt_le, Int32.le_iff_toInt_le, a, b]; omega

theorem kind_eq (k : Int32) (z : Int) (h : (Int32.ofInt z).toInt = z) : (k == Int32.ofInt z) = (k.toInt == z) := by
  rw [Bool.eq_iff_iff, beq_iff_eq, beq_iff_eq, ← Int32.toInt_inj, h]

def rated46 (titles : List S7) (ratings : List S8) : List S7 := (years titles).flatMap fun t => found (ofKind ratings (Int32.ofInt 101)) t

theorem rated46_length (titles : List S7) (ratings : List S8) : (rated46 titles ratings).length = kept46 titles ratings := by
  simp only [rated46, kept46, years_eq, found, List.length_flatMap, List.length_reverse, ofKind, List.filter_map, List.length_map,
    List.filter_filter, kind_eq _ 101 (by decide)]
  rfl

def produced46 (titles : List S7) (infos ratings : List S8) (casts : List S7) : List S3 :=
  casts.flatMap (rows46 (semi (ofKind infos (Int32.ofInt 3)) (rated46 titles ratings)) (rated46 titles ratings))

theorem produced46_perm (titles : List S7) (infos ratings : List S8) (casts : List S7) :
    (produced46 titles infos ratings casts).Perm (answer46 titles infos ratings casts) := by
  -- The rows of one combination, whichever loop is the outer one.
  let one (c : S7) (i : S8) (t : S7) (r : S8) : List S3 :=
    if i.kind == Int32.ofInt 3 && i.movie == c.movie then
      if decide (t.id.toInt > 2008 ∧ t.id.toInt < 2014) then
        if r.kind == Int32.ofInt 101 && (r.movie == t.movie && r.movie == c.movie) then [emit46 c (pairOf i) (pairOf r)] else []
      else []
    else []
  have left : (produced46 titles infos ratings casts).Perm
      (casts.flatMap fun c => infos.flatMap fun i => titles.flatMap fun t => ratings.flatMap fun r => one c i t r) := by
    refine flat_congr fun c _ => ?_
    refine (semi_flat _ _ c _ fun h y => by rw [found_none h]; rfl).trans ?_
    rw [ofKind, List.flatMap_map, flatMap_filter]
    refine flat_congr fun i _ => ?_
    simp only [one]
    cases a : i.kind == Int32.ofInt 3 <;> cases b : i.movie == c.movie <;> simp only [pairOf, a, b, Bool.false_eq_true, if_false, if_true,
      Bool.and_false, Bool.false_and, Bool.and_self, List.flatMap_nil] <;> try simp
    refine (rated_flat (years titles) ratings _ c _).trans (List.Perm.of_eq ?_)
    rw [years_eq, flatMap_filter]
    congr 1; funext t
    rw [if_flatMap]; simp [pairOf]
  refine left.trans ?_
  refine (flatMap_swap _ _ _).trans ?_
  refine (flat_congr fun i _ => (flatMap_swap _ _ _).trans (flat_congr fun t _ => flatMap_swap _ _ _)).trans ?_
  refine (flatMap_swap _ _ _).trans ?_
  refine flat_congr fun t _ => flat_congr fun i _ => flat_congr fun r _ => List.Perm.of_eq ?_
  rw [filter_map_flat]
  congr 1; funext c
  simp only [one, kind_eq _ 3 (by decide), kind_eq _ 101 (by decide), emit46, pairOf]
  by_cases m : c.movie = t.movie
  · rw [m]
    cases (i.kind.toInt == 3) <;> cases (r.kind.toInt == 101) <;> cases (i.movie == t.movie) <;> cases (r.movie == t.movie) <;>
      cases decide (t.id.toInt > 2008 ∧ t.id.toInt < 2014) <;> simp
  · have no : ∀ x : Int32, (x == t.movie && x == c.movie) = false := by
      intro x; by_contra h
      simp only [Bool.not_eq_false, Bool.and_eq_true, beq_iff_eq] at h
      exact m (h.2.symm.trans h.1)
    simp [no, m]

theorem q46Correct : Q46Correct := by
  intro titles infos ratings casts ht hc hi hr hk ha
  have size : (produced46 titles infos ratings casts).length < 2^64 := by rw [(produced46_perm ..).length_eq]; exact ha
  have few : (rated46 titles ratings).length < 2^32 := by rw [rated46_length]; exact hk
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  have short : (years titles).length < 2^64 := lt_of_le_of_lt (List.length_filter_le _ _) ht
  have lessOf : ∀ (xs : List S8) k, (ofKind xs k).length ≤ xs.length := fun xs k => by
    simp only [ofKind, List.length_map]; exact List.length_filter_le _ _
  have sr : (ofKind ratings (Int32.ofInt 101)).length < 2^32 := lt_of_le_of_lt (lessOf _ _) hr
  have si : (semi (ofKind infos (Int32.ofInt 3)) (rated46 titles ratings)).length < 2^32 :=
    lt_of_le_of_lt ((List.length_filter_le _ _).trans (lessOf _ _)) hi
  obtain ⟨m1, b1', g1⟩ := group_eq _ sr
  obtain ⟨m2, b2', g2⟩ := group_eq _ few
  obtain ⟨m3, b3', g3⟩ := group_eq _ si
  obtain ⟨mk, hmk, off⟩ := marks_eq (semi (ofKind infos (Int32.ofInt 3)) (rated46 titles ratings)) (by omega)
  have first : between.run titles (Int32.ofInt 2009) (Int32.ofInt 2013) = pure ⟨years titles⟩ := between_eq titles _ _ ht
  have join : joined.run (years titles) (group.grouped (ofKind ratings (Int32.ofInt 101)) m1) = pure ⟨rated46 titles ratings⟩ := by
    simp only [joined.run, pure_bind, length_eq short]
    have := joined_outer _ m1 sr b1' (years titles).length (UInt64.ofInt 0) (years titles) [] (by omega) short
      (by simpa [zero, rated46] using (by omega : (rated46 titles ratings).length < 2^64))
    simpa [zero, rated46] using this
  have last := q46_outer _ _ m3 m2 si b3' few b2' mk off casts.length (UInt64.ofInt 0) casts [] (by omega) hc
    (by simpa [zero, produced46] using size)
  refine ⟨⟨produced46 titles infos ratings casts⟩, ?_, produced46_perm titles infos ratings casts⟩
  simp only [q46.run, pure_bind, first, length_eq short, slice_all short, of_kind_eq ratings _ (show ratings.length < 2^64 by omega),
    length_eq (show (ofKind ratings (Int32.ofInt 101)).length < 2^64 by omega), slice_all (show (ofKind ratings (Int32.ofInt 101)).length < 2^64 by omega),
    g1, join, length_eq (show (rated46 titles ratings).length < 2^64 by omega), slice_all (show (rated46 titles ratings).length < 2^64 by omega), g2,
    reduced_kind_eq infos _ _ m2 few b2' (show infos.length < 2^64 by omega),
    length_eq (show (semi (ofKind infos (Int32.ofInt 3)) (rated46 titles ratings)).length < 2^64 by omega),
    slice_all (show (semi (ofKind infos (Int32.ofInt 3)) (rated46 titles ratings)).length < 2^64 by omega), hmk, g3, length_eq hc]
  simpa [zero, produced46] using last

end JobLight
