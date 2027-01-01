import Proofs.JobLight.Base

/- `group` packs rows by bucket: chains through `heads` and `next`, then the cells one after another. -/
namespace JobLight
open Blood

/-- The rows of bucket `b`, in the order in which a chain gives them: last first. -/
def cell (xs : List S7) (mask : UInt64) (b : Nat) : List S7 := (xs.filter fun x => (bkt x.movie mask).toNat == b).reverse

/-- The rows of the first `k` buckets. -/
def cells (xs : List S7) (mask : UInt64) (k : Nat) : List S7 := (List.range k).flatMap (cell xs mask)

theorem cells_succ (xs : List S7) (mask : UInt64) (k : Nat) : cells xs mask (k + 1) = cells xs mask k ++ cell xs mask k := by
  simp [cells, List.range_succ]

theorem cells_length (xs : List S7) (mask : UInt64) (k : Nat) :
    (cells xs mask k).length = (xs.filter fun x => decide ((bkt x.movie mask).toNat < k)).length := by
  induction k with
  | zero => simp [cells]
  | succ k ih =>
    rw [cells_succ, List.length_append, ih, cell, List.length_reverse]
    clear ih
    induction xs with
    | nil => rfl
    | cons x xs ih =>
      simp only [List.filter_cons, beq_iff_eq, decide_eq_true_eq]
      split_ifs <;> (try simp only [List.length_cons]) <;> omega

theorem cells_length_le (xs : List S7) (mask : UInt64) (k : Nat) : (cells xs mask k).length ≤ xs.length := by
  rw [cells_length]; exact List.length_filter_le _ _

theorem cells_prefix (xs : List S7) (mask : UInt64) {j k : Nat} (h : j ≤ k) : ∃ rest, cells xs mask k = cells xs mask j ++ rest := by
  induction k, h using Nat.le_induction with
  | base => exact ⟨[], by simp⟩
  | succ k _ ih => obtain ⟨rest, e⟩ := ih; exact ⟨rest ++ cell xs mask k, by rw [cells_succ, e, List.append_assoc]⟩

/-- Following `next` from position `p`, counted from 1, passes these rows and ends at 0. -/
inductive Chain (next : List UInt64) (xs : List S7) : UInt64 → List S7 → Prop where
  | stop : Chain next xs 0 []
  | link {p q : UInt64} {x : S7} {l : List S7} : p ≠ 0 → xs[p.toNat - 1]? = some x → next[p.toNat - 1]? = some q →
      Chain next xs q l → Chain next xs p (x :: l)

theorem Chain.append {next : List UInt64} {xs : List S7} {p : UInt64} {l : List S7} (h : Chain next xs p l) (y : UInt64) :
    Chain (next ++ [y]) xs p l := by
  induction h with
  | stop => exact .stop
  | link a b c _ ih =>
    refine .link a b ?_ ih
    rw [List.getElem?_append_left (List.getElem?_eq_some_iff.mp c).1]; exact c

/-- The first loop fills `heads` with zeros. -/
theorem fill_loop (n : Nat) : ∀ (i size : UInt64) (xs : List S7) (mask : UInt64), i.toNat + n = size.toNat → xs.length < 2^64 →
    group.b1 i size ⟨List.replicate i.toNat 0⟩ xs mask =
      group.b7 (UInt64.ofInt 0) (UInt64.ofNat xs.length) xs mask ⟨List.replicate size.toNat 0⟩ ⟨[]⟩ := by
  induction n with
  | zero =>
    intro i size xs mask hi hx
    have done : ¬ i < size := by rw [UInt64.lt_iff_toNat_lt]; omega
    have same : i.toNat = size.toNat := by omega
    rw [group.b1]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, length_eq hx, same]
  | succ n ih =>
    intro i size xs mask hi hx
    have less : i < size := by rw [UInt64.lt_iff_toNat_lt]; omega
    have bound := size.toNat_lt
    have none : UInt64.ofInt 0 = 0 := by decide
    rw [group.b1]
    simp only [pure_bind, less, decide_true, if_true, add_step less]
    rw [push_eq (by rw [List.length_replicate]; omega)]
    simp only [pure_bind]
    rw [← ih (UInt64.ofNat (i.toNat + 1)) size xs mask (by rw [step_eq less]; omega) hx, step_eq less, none, ← List.replicate_succ']

/-- What `heads` and `next` hold after `i` rows. -/
structure Linked (xs : List S7) (mask : UInt64) (i : Nat) (heads next : List UInt64) : Prop where
  heads_length : heads.length = mask.toNat + 1
  next_length : next.length = i
  chain : ∀ b ≤ mask.toNat, ∃ h, heads[b]? = some h ∧ Chain next xs h (cell (xs.take i) mask b)

theorem Linked.step {xs : List S7} {mask : UInt64} {i : Nat} {heads next : List UInt64} (l : Linked xs mask i heads next)
    (hi : i < xs.length) (hx : xs.length < 2^64) {h : UInt64} (hh : heads[(bkt xs[i].movie mask).toNat]? = some h) :
    Linked xs mask (i + 1) (heads.set (bkt xs[i].movie mask).toNat (UInt64.ofNat (i + 1))) (next ++ [h]) := by
  refine ⟨by rw [List.length_set]; exact l.heads_length, by simp [l.next_length], fun b hb => ?_⟩
  obtain ⟨h', eh, c⟩ := l.chain b hb
  have more : xs.take (i + 1) = xs.take i ++ [xs[i]] := by rw [List.take_add_one, List.getElem?_eq_getElem hi]; rfl
  by_cases same : (bkt xs[i].movie mask).toNat = b
  · subst same
    have pos : (UInt64.ofNat (i + 1)).toNat = i + 1 := toNat_ofNat64 (by omega)
    obtain rfl : h' = h := by rw [eh] at hh; exact Option.some.inj hh
    refine ⟨UInt64.ofNat (i + 1), ?_, ?_⟩
    · rw [List.getElem?_set_self (by rw [l.heads_length]; omega)]
    · have : cell (xs.take (i + 1)) mask (bkt xs[i].movie mask).toNat = xs[i] :: cell (xs.take i) mask (bkt xs[i].movie mask).toNat := by
        rw [cell, more, List.filter_append, List.reverse_append, List.filter_cons, if_pos (by simp)]; rfl
      rw [this]
      refine .link (fun e => ?_) ?_ ?_ (c.append _)
      · rw [e] at pos; simp at pos
      · rw [pos]; exact List.getElem?_eq_getElem hi
      · rw [pos]; simp [← l.next_length]
  · refine ⟨h', ?_, ?_⟩
    · rw [List.getElem?_set_ne same]; exact eh
    · have : cell (xs.take (i + 1)) mask b = cell (xs.take i) mask b := by
        rw [cell, more, List.filter_append, List.reverse_append, List.filter_cons, if_neg (by simpa using same)]; rfl
      rw [this]; exact c.append _

/-- The second loop links every row into its bucket's chain. -/
theorem link_loop (n : Nat) : ∀ (i size : UInt64) (xs : List S7) (mask : UInt64) (heads next : List UInt64),
    i.toNat + n = xs.length → xs.length < 2^64 → add .undefined mask (UInt64.ofInt 1) = pure size →
    Linked xs mask i.toNat heads next → ∃ heads' next', Linked xs mask xs.length heads' next' ∧
      group.b7 i (UInt64.ofNat xs.length) xs mask ⟨heads⟩ ⟨next⟩ =
        group.b13 (UInt64.ofInt 0) size ⟨[]⟩ ⟨[]⟩ ⟨heads'⟩ xs ⟨next'⟩ mask := by
  induction n with
  | zero =>
    intro i size xs mask heads next hi hx hs l
    have done : ¬ i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have same : i.toNat = xs.length := by omega
    refine ⟨heads, next, same ▸ l, ?_⟩
    rw [group.b7]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, hs]
  | succ n ih =>
    intro i size xs mask heads next hi hx hs l
    have less : i < UInt64.ofNat xs.length := by rw [UInt64.lt_iff_toNat_lt, toNat_ofNat64 hx]; omega
    have here : i.toNat < xs.length := by omega
    have inside := bkt_le xs[i.toNat].movie mask
    obtain ⟨h, eh, _⟩ := l.chain _ inside
    obtain ⟨heads', next', l', e⟩ := ih (UInt64.ofNat (i.toNat + 1)) size xs mask _ _ (by rw [step_eq less]; omega) hx hs
      (by rw [step_eq less]; exact l.step here hx eh)
    refine ⟨heads', next', l', ?_⟩
    rw [group.b7]
    simp only [pure_bind, less, decide_true, if_true, add_step less, index_eq here, bucket_eq, index_some eh]
    rw [push_eq (by rw [l.next_length]; omega)]
    simp only [pure_bind]
    rw [store_eq (by rw [l.heads_length]; omega)]
    simp only [pure_bind]
    exact e

/-- Following a chain appends its rows. -/
theorem chain_loop {xs : List S7} {next : List UInt64} {p : UInt64} {l : List S7} (c : Chain next xs p l) :
    ∀ (rows : List S7) (k size : UInt64) (starts heads : S10) (mask : UInt64), rows.length + l.length < 2^64 →
    group.b18 p xs ⟨rows⟩ ⟨next⟩ k size starts heads mask = group.b13 k size ⟨rows ++ l⟩ starts heads xs ⟨next⟩ mask := by
  have none : UInt64.ofInt 0 = 0 := by decide
  induction c with
  | stop =>
    intro rows k size starts heads mask _
    rw [group.b18]
    simp only [pure_bind, none, bne_self_eq_false, Bool.false_eq_true, if_false, List.append_nil]
  | @link p q x l nz hx hn _ ih =>
    intro rows k size starts heads mask bound
    have pos : p.toNat ≠ 0 := fun e => nz (UInt64.toNat_inj.mp e)
    have one : (UInt64.ofInt 1).toNat = 1 := by decide
    have small := p.toNat_lt
    have back : (UInt64.ofNat (p.toNat - 1)).toNat = p.toNat - 1 := toNat_ofNat64 (by omega)
    rw [List.length_cons] at bound
    have go : (p != 0) = true := by simpa using nz
    rw [group.b18]
    simp only [pure_bind, none, go, if_true]
    rw [sub_eq (by rw [one]; omega)]
    simp only [pure_bind, one]
    rw [index_some (by rw [back]; exact hx), index_some (by rw [back]; exact hn)]
    simp only [pure_bind]
    rw [push_eq (by omega)]
    simp only [pure_bind]
    rw [ih _ _ _ _ _ _ (by rw [List.length_append, List.length_singleton]; omega), List.append_assoc, List.singleton_append]

/-- Where the buckets below `k` start. -/
def offsets (xs : List S7) (mask : UInt64) (k : Nat) : List UInt64 := (List.range k).map fun j => UInt64.ofNat (cells xs mask j).length

theorem offsets_succ (xs : List S7) (mask : UInt64) (k : Nat) :
    offsets xs mask (k + 1) = offsets xs mask k ++ [UInt64.ofNat (cells xs mask k).length] := by simp [offsets, List.range_succ]

/-- The third loop packs the chains. -/
theorem pack_loop (n : Nat) : ∀ (k size : UInt64) (xs : List S7) (mask : UInt64) (heads next : List UInt64),
    k.toNat + n = size.toNat → size.toNat = mask.toNat + 1 → size.toNat + 1 < 2^64 → xs.length < 2^64 →
    Linked xs mask xs.length heads next →
    group.b13 k size ⟨cells xs mask k.toNat⟩ ⟨offsets xs mask k.toNat⟩ ⟨heads⟩ xs ⟨next⟩ mask =
      pure ⟨mask, ⟨offsets xs mask (size.toNat + 1)⟩, ⟨cells xs mask size.toNat⟩⟩ := by
  have len (xs mask k) : (offsets xs mask k).length = k := by simp [offsets]
  induction n with
  | zero =>
    intro k size xs mask heads next hk hm hs hx l
    have done : ¬ k < size := by rw [UInt64.lt_iff_toNat_lt]; omega
    have same : k.toNat = size.toNat := by omega
    have fits := cells_length_le xs mask size.toNat
    rw [group.b13]
    simp only [pure_bind, done, decide_false, Bool.false_eq_true, if_false, same]
    rw [length_eq (by omega)]
    simp only [pure_bind]
    rw [push_eq (by rw [len]; exact hs), offsets_succ]
    simp only [pure_bind]
  | succ n ih =>
    intro k size xs mask heads next hk hm hs hx l
    have less : k < size := by rw [UInt64.lt_iff_toNat_lt]; omega
    have fits := cells_length_le xs mask k.toNat
    have fits' := cells_length_le xs mask (k.toNat + 1)
    obtain ⟨h, eh, c⟩ := l.chain k.toNat (by omega)
    rw [List.take_length] at c
    rw [group.b13]
    simp only [pure_bind, less, decide_true, if_true, add_step less]
    rw [length_eq (by omega)]
    simp only [pure_bind]
    rw [push_eq (by rw [len]; omega)]
    simp only [pure_bind, index_some eh]
    rw [chain_loop c _ _ _ _ _ _ (by rw [cells_succ, List.length_append] at fits'; omega), ← cells_succ, ← offsets_succ]
    have := ih (UInt64.ofNat (k.toNat + 1)) size xs mask heads next (by rw [step_eq less]; omega) hm hs hx l
    rwa [step_eq less] at this

/-- Where the bucket of a movie starts. -/
def first (g : S11) (m : Int32) : UInt64 := g.starts.items.getD (bkt m g.mask).toNat 0

/-- Where the bucket of a movie ends. -/
def last (g : S11) (m : Int32) : UInt64 := g.starts.items.getD ((bkt m g.mask).toNat + 1) 0

/-- The rows in the bucket of a movie. -/
def part (g : S11) (m : Int32) : List S7 := seg g.rows.items (first g m).toNat (last g m).toNat

/-- `g` holds the rows `xs`, and a bucket has all rows of its movies. -/
structure Grouped (g : S11) (xs : List S7) : Prop where
  first_eq : ∀ m, index .boundsCheck g.starts.items (bkt m g.mask) = pure (first g m)
  next_eq : ∀ m, add .undefined (bkt m g.mask) (UInt64.ofInt 1) = pure (UInt64.ofNat ((bkt m g.mask).toNat + 1))
  last_eq : ∀ m, index .boundsCheck g.starts.items (UInt64.ofNat ((bkt m g.mask).toNat + 1)) = pure (last g m)
  last_le : ∀ m, (last g m).toNat ≤ g.rows.items.length
  rows : ∀ m, ((part g m).filter (·.movie == m)).Perm (xs.filter (·.movie == m))

theorem grouped (xs : List S7) (mask : UInt64) (hm : mask.toNat < 2^26) (hx : xs.length < 2^64) :
    Grouped ⟨mask, ⟨offsets xs mask (mask.toNat + 1 + 1)⟩, ⟨cells xs mask (mask.toNat + 1)⟩⟩ xs := by
  have at_ (j : Nat) (h : j ≤ mask.toNat + 1) :
      (offsets xs mask (mask.toNat + 1 + 1))[j]? = some (UInt64.ofNat (cells xs mask j).length) := by
    rw [offsets, List.getElem?_map, List.getElem?_range (by omega)]; rfl
  have size (j : Nat) : (UInt64.ofNat (cells xs mask j).length).toNat = (cells xs mask j).length :=
    toNat_ofNat64 (lt_of_le_of_lt (cells_length_le xs mask j) hx)
  have inside (m : Int32) := bkt_le m mask
  have start (m : Int32) : first ⟨mask, ⟨offsets xs mask (mask.toNat + 1 + 1)⟩, ⟨cells xs mask (mask.toNat + 1)⟩⟩ m =
      UInt64.ofNat (cells xs mask (bkt m mask).toNat).length := by
    have := inside m
    simp only [first, List.getD_eq_getElem?_getD, at_ (bkt m mask).toNat (by omega), Option.getD_some]
  have stop (m : Int32) : last ⟨mask, ⟨offsets xs mask (mask.toNat + 1 + 1)⟩, ⟨cells xs mask (mask.toNat + 1)⟩⟩ m =
      UInt64.ofNat (cells xs mask ((bkt m mask).toNat + 1)).length := by
    have := inside m
    simp only [last, List.getD_eq_getElem?_getD, at_ ((bkt m mask).toNat + 1) (by omega), Option.getD_some]
  have next (m : Int32) : (UInt64.ofNat ((bkt m mask).toNat + 1)).toNat = (bkt m mask).toNat + 1 := by
    have := inside m
    exact toNat_ofNat64 (by omega)
  refine ⟨fun m => ?_, fun m => ?_, fun m => ?_, fun m => ?_, fun m => ?_⟩
  · have := inside m
    rw [start]; exact index_some (at_ (bkt m mask).toNat (by omega))
  · have := inside m
    exact add_one (show (bkt m mask).toNat + 1 < 2^64 by omega)
  · have := inside m
    rw [stop]; refine index_some ?_
    simp only [next]; exact at_ ((bkt m mask).toNat + 1) (by omega)
  · have := inside m
    rw [stop, size]
    obtain ⟨rest, e⟩ := cells_prefix xs mask (show (bkt m mask).toNat + 1 ≤ mask.toNat + 1 by omega)
    simp only [e, List.length_append]; omega
  · have := inside m
    obtain ⟨rest, e⟩ := cells_prefix xs mask (show (bkt m mask).toNat + 1 ≤ mask.toNat + 1 by omega)
    have own : part ⟨mask, ⟨offsets xs mask (mask.toNat + 1 + 1)⟩, ⟨cells xs mask (mask.toNat + 1)⟩⟩ m = cell xs mask (bkt m mask).toNat := by
      rw [part, start, stop, size, size, seg]
      simp only [e, List.take_left', cells_succ, List.drop_left']
    have only : (xs.filter fun x => (bkt x.movie mask).toNat == (bkt m mask).toNat).filter (·.movie == m) = xs.filter (·.movie == m) := by
      rw [List.filter_filter]
      refine List.filter_congr fun x _ => ?_
      by_cases same : x.movie = m <;> simp [same]
    rw [own, cell, List.filter_reverse, only]
    exact List.reverse_perm _

/-- `group` ends without a trap and groups its rows. -/
theorem group_eq (xs : List S7) (hx : xs.length < 2^64) : ∃ g, group.run xs = pure g ∧ Grouped g xs := by
  obtain ⟨mask, em, hm⟩ := mask_of_eq xs hx
  have add_ (t : Trap) : add t mask (UInt64.ofInt 1) = pure (UInt64.ofNat (mask.toNat + 1)) := add_one (by omega)
  have size : (UInt64.ofNat (mask.toNat + 1)).toNat = mask.toNat + 1 := toNat_ofNat64 (by omega)
  have empty : Linked xs mask (UInt64.ofInt 0).toNat (List.replicate (UInt64.ofNat (mask.toNat + 1)).toNat 0) [] := by
    rw [size, zero64]
    refine ⟨by simp, rfl, fun b hb => ⟨0, ?_, by simpa [cell] using Chain.stop⟩⟩
    rw [List.getElem?_replicate, if_pos (by omega)]
  obtain ⟨heads, next, l, e⟩ := link_loop xs.length _ _ xs mask _ _ (by rw [zero64]; omega) hx (add_ _) empty
  refine ⟨_, ?_, grouped xs mask hm hx⟩
  have fill := fill_loop (mask.toNat + 1) (UInt64.ofInt 0) (UInt64.ofNat (mask.toNat + 1)) xs mask (by rw [zero64, size]; omega) hx
  have pack := pack_loop (mask.toNat + 1) (UInt64.ofInt 0) (UInt64.ofNat (mask.toNat + 1)) xs mask heads next
    (by rw [zero64, size]; omega) size (by rw [size]; omega) hx l
  rw [size] at pack
  rw [zero64] at fill pack
  unfold group.run
  simp only [pure_bind, em, add_]
  exact fill.trans (e.trans pack)

end JobLight
