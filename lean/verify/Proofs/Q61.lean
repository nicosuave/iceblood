import Spec.Q61
import Proofs.Q61Run
import Proofs.Bag

namespace JobLight
open Blood

def rated61 (titles : List S7) (ratings : List S8) : List S7 := titles.flatMap fun t => found (ofKind ratings (Int32.ofInt 100)) t

theorem rated61_length (titles : List S7) (ratings : List S8) : (rated61 titles ratings).length = kept61 titles ratings := by
  simp only [rated61, kept61, found, List.length_flatMap, List.length_reverse, ofKind, List.filter_map, List.length_map,
    List.filter_filter, kind_eq _ 100 (by decide)]
  rfl

/-- Infos and ratings of one kind each, joined to titles and looked up by a cast. -/
theorem pairs_flat {β : Type} (titles : List S7) (infos ratings : List S8) (one two : Int32) (c : S7) (f : S7 → S7 → β) :
    ((found (semi (ofKind infos one) (titles.flatMap fun t => found (ofKind ratings two) t)) c).flatMap fun y =>
      (found (titles.flatMap fun t => found (ofKind ratings two) t) c).map (f y)).Perm
      (infos.flatMap fun i => titles.flatMap fun t => ratings.flatMap fun r =>
        if i.kind == one && i.movie == c.movie then
          if r.kind == two && (r.movie == t.movie && r.movie == c.movie) then [f (pairOf i) (pairOf r)] else []
        else []) := by
  refine (semi_flat _ _ c _ fun h y => by rw [found_none h]; rfl).trans ?_
  rw [show ofKind infos one = (infos.filter fun x => x.kind == one).map pairOf from rfl, List.flatMap_map, flatMap_filter]
  refine flat_congr fun i _ => ?_
  cases a : i.kind == one
  · simp
  · cases b : i.movie == c.movie
    · simp [pairOf, b]
    · simpa [pairOf, b] using rated_flat titles ratings two c (f (pairOf i))

def infos61 (titles : List S7) (infos ratings : List S8) : List S7 := semi (ofKind infos (Int32.ofInt 3)) (rated61 titles ratings)

def produced61 (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) : List S5 :=
  casts.flatMap (rows61 (semi keywords (infos61 titles infos ratings)) (infos61 titles infos ratings) (rated61 titles ratings))

theorem produced61_perm (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) :
    (produced61 titles infos ratings casts keywords).Perm (answer61 titles infos ratings casts keywords) := by
  -- The rows of one combination, whichever loop is the outer one.
  let one (c k : S7) (i : S8) (t : S7) (r : S8) : List S5 :=
    if k.movie == c.movie then
      if i.kind == Int32.ofInt 3 && i.movie == c.movie then
        if r.kind == Int32.ofInt 100 && (r.movie == t.movie && r.movie == c.movie) then [emit61 c k (pairOf i) (pairOf r)] else []
      else []
    else []
  have left : (produced61 titles infos ratings casts keywords).Perm
      (casts.flatMap fun c => keywords.flatMap fun k => infos.flatMap fun i => titles.flatMap fun t => ratings.flatMap fun r => one c k i t r) := by
    refine flat_congr fun c _ => ?_
    refine (semi_flat _ _ c _ fun h z => by rw [part61, found_none h]; rfl).trans ?_
    refine flat_congr fun k _ => ?_
    simp only [one]
    cases a : k.movie == c.movie
    · simp
    · simp only [if_true]
      exact pairs_flat titles infos ratings _ _ c (emit61 c k)
  refine left.trans ?_
  refine (flat_congr fun c _ => (flatMap_swap _ _ _).trans (flat_congr fun i _ => (flatMap_swap _ _ _).trans
    (flat_congr fun t _ => flatMap_swap _ _ _))).trans ?_
  refine (flatMap_swap _ _ _).trans ?_
  refine (flat_congr fun i _ => (flatMap_swap _ _ _).trans (flat_congr fun t _ => flatMap_swap _ _ _)).trans ?_
  refine (flatMap_swap _ _ _).trans ?_
  refine flat_congr fun t _ => flat_congr fun i _ => flat_congr fun r _ => flat_congr fun c _ => List.Perm.of_eq ?_
  rw [filter_map_flat]
  congr 1; funext k
  simp only [one, kind_eq _ 3 (by decide), kind_eq _ 100 (by decide), emit61, pairOf]
  by_cases m : c.movie = t.movie
  · rw [m]
    cases (i.kind.toInt == 3) <;> cases (r.kind.toInt == 100) <;> cases (i.movie == t.movie) <;> cases (r.movie == t.movie) <;>
      cases (k.movie == t.movie) <;> simp
  · have no : ∀ x : Int32, (x == t.movie && x == c.movie) = false := by
      intro x; by_contra h
      simp only [Bool.not_eq_false, Bool.and_eq_true, beq_iff_eq] at h
      exact m (h.2.symm.trans h.1)
    simp [no, m]

theorem q61Correct : Q61Correct := by
  intro titles infos ratings casts keywords ht hc hi hr hw hk ha
  have size : (produced61 titles infos ratings casts keywords).length < 2^64 := by rw [(produced61_perm ..).length_eq]; exact ha
  have few : (rated61 titles ratings).length < 2^32 := by rw [rated61_length]; exact hk
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  have lessOf : ∀ (xs : List S8) k, (ofKind xs k).length ≤ xs.length := fun xs k => by
    simp only [ofKind, List.length_map]; exact List.length_filter_le _ _
  have sr : (ofKind ratings (Int32.ofInt 100)).length < 2^32 := lt_of_le_of_lt (lessOf _ _) hr
  have si : (infos61 titles infos ratings).length < 2^32 := lt_of_le_of_lt ((List.length_filter_le _ _).trans (lessOf _ _)) hi
  have sw : (semi keywords (infos61 titles infos ratings)).length < 2^32 := lt_of_le_of_lt (List.length_filter_le _ _) hw
  obtain ⟨m1, b1', g1⟩ := group_eq _ sr
  obtain ⟨m2, b2', g2⟩ := group_eq _ few
  obtain ⟨m3, b3', g3⟩ := group_eq _ si
  obtain ⟨m4, b4', g4⟩ := group_eq _ sw
  have join : joined.run titles (group.grouped (ofKind ratings (Int32.ofInt 100)) m1) = pure ⟨rated61 titles ratings⟩ := by
    simp only [joined.run, pure_bind, length_eq ht]
    have := joined_outer _ m1 sr b1' titles.length (UInt64.ofInt 0) titles [] (by omega) ht
      (by simpa [zero, rated61] using (by omega : (rated61 titles ratings).length < 2^64))
    simpa [zero, rated61] using this
  have third : reduced_kind.run infos (Int32.ofInt 3) (group.grouped (rated61 titles ratings) m2) = pure ⟨infos61 titles infos ratings⟩ :=
    reduced_kind_eq infos _ _ m2 few b2' (by omega)
  have last := q61_outer _ _ _ m4 m3 m2 sw b4' si b3' few b2' casts.length (UInt64.ofInt 0) casts [] (by omega) hc
    (by simpa [zero, produced61] using size)
  refine ⟨⟨produced61 titles infos ratings casts keywords⟩, ?_, produced61_perm titles infos ratings casts keywords⟩
  simp only [q61.run, pure_bind, of_kind_eq ratings _ (show ratings.length < 2^64 by omega),
    length_eq (show (ofKind ratings (Int32.ofInt 100)).length < 2^64 by omega), slice_all (show (ofKind ratings (Int32.ofInt 100)).length < 2^64 by omega),
    g1, join, length_eq (show (rated61 titles ratings).length < 2^64 by omega), slice_all (show (rated61 titles ratings).length < 2^64 by omega), g2,
    third, length_eq (show (infos61 titles infos ratings).length < 2^64 by omega), slice_all (show (infos61 titles infos ratings).length < 2^64 by omega), g3,
    reduced_eq keywords _ m3 si b3' (show keywords.length < 2^64 by omega),
    length_eq (show (semi keywords (infos61 titles infos ratings)).length < 2^64 by omega),
    slice_all (show (semi keywords (infos61 titles infos ratings)).length < 2^64 by omega), g4, length_eq hc]
  simpa [zero, produced61] using last

end JobLight
