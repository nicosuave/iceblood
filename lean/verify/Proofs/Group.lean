import Generated.JobLight
import Blood.Lemmas

/- `group`: each bucket of the result holds the rows of that bucket, as often as they occur. -/
namespace JobLight
open Blood

/-- The bucket of a row. -/
def bin (mask : UInt64) (r : S7) : Nat := ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask).toNat

theorem bucket_eq (r : S7) (mask : UInt64) :
    bucket.run r.movie mask = pure ((Blood.cast (Blood.cast r.movie : Int64) : UInt64) &&& mask) := by
  simp [bucket.run]

theorem bin_le (mask : UInt64) (r : S7) : bin mask r ≤ mask.toNat := by
  rw [bin, UInt64.toNat_and]; exact Nat.and_le_right

namespace group

/-- Following `next` from `v`, which counts from 1, visits these rows. Each link goes to an earlier row. -/
inductive Chain (next : List UInt32) : Nat → List Nat → Prop
  | stop : Chain next 0 []
  | step {i : Nat} {v : UInt32} {l : List Nat} : next[i]? = some v → v.toNat ≤ i → Chain next v.toNat l → Chain next (i + 1) (i :: l)

theorem Chain.append {next : List UInt32} {v : Nat} {l : List Nat} (x : UInt32) (h : Chain next v l) : Chain (next ++ [x]) v l := by
  induction h with
  | stop => exact .stop
  | step a b _ ih =>
    refine .step ?_ b ih
    rw [List.getElem?_append_left (List.getElem?_eq_some_iff.mp a).1]; exact a

/-- The first `k` rows that are in bucket `b`, latest first. -/
def latest (rows : List S7) (mask : UInt64) (k b : Nat) : List Nat :=
  ((List.range k).filter fun i => (rows[i]?.map (bin mask)) == some b).reverse

theorem latest_succ {rows : List S7} {mask : UInt64} {k : Nat} (h : k < rows.length) (b : Nat) :
    latest rows mask (k + 1) b = if bin mask rows[k] = b then k :: latest rows mask k b else latest rows mask k b := by
  simp only [latest, List.range_succ, List.filter_append, List.reverse_append]
  by_cases e : bin mask rows[k] = b <;> simp [List.getElem?_eq_getElem h, e]

/-- The chains after `k` rows. -/
structure Linked (rows : List S7) (mask : UInt64) (k : Nat) (heads next : List UInt32) : Prop where
  width : heads.length = mask.toNat + 1
  size : next.length = k
  chain : ∀ b (v : UInt32), heads[b]? = some v → Chain next v.toNat (latest rows mask k b) ∧ v.toNat ≤ k

/-- The first loop fills `heads` with zeros. -/
theorem zeros (n : Nat) : ∀ (i stop : UInt64) (heads : List UInt32) (rows : List S7) (mask : UInt64),
    i.toNat + n = stop.toNat → heads = List.replicate i.toNat 0 → rows.length < 2^32 →
    b1 i stop ⟨heads⟩ rows mask = b7 (UInt64.ofInt 0) (UInt64.ofNat rows.length) rows mask ⟨List.replicate stop.toNat 0⟩ ⟨[]⟩ := by
  induction n with
  | zero =>
    intro i stop heads rows mask h e small
    have no : ¬ i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have same : i.toNat = stop.toNat := by omega
    rw [b1]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, length_eq (show rows.length < 2^64 by omega), e, same]
  | succ n ih =>
    intro i stop heads rows mask h e small
    have top := stop.toNat_lt
    have less : i < stop := by rw [UInt64.lt_iff_toNat_lt]; omega
    have one : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have len : heads.length + 1 < 2^64 := by rw [e, List.length_replicate]; omega
    rw [b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), push_eq len]
    refine ih _ stop _ rows mask (by omega) ?_ small
    rw [one, e, List.replicate_succ']; rfl

/-- The second loop links the rows. -/
theorem link (n : Nat) : ∀ (i : UInt64) (rows : List S7) (mask : UInt64) (heads next : List UInt32),
    i.toNat + n = rows.length → rows.length < 2^32 → mask.toNat < 2^26 → Linked rows mask i.toNat heads next →
    ∃ heads' next', Linked rows mask rows.length heads' next' ∧
      b7 i (UInt64.ofNat rows.length) rows mask ⟨heads⟩ ⟨next⟩ =
        b13 (UInt64.ofInt 0) (UInt64.ofNat (mask.toNat + 1)) ⟨[]⟩ ⟨[]⟩ ⟨heads'⟩ rows ⟨next'⟩ mask := by
  induction n with
  | zero =>
    intro i rows mask heads next h small bits l
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 (by omega)
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    refine ⟨heads, next, by rw [show rows.length = i.toNat by omega]; exact l, ?_⟩
    rw [b7]; simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, add_one (show mask.toNat + 1 < 2^64 by omega)]
  | succ n ih =>
    intro i rows mask heads next h small bits l
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 (by omega)
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have here : i.toNat < rows.length := by omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    have inside : bin mask rows[i.toNat] < heads.length := by have := bin_le mask rows[i.toNat]; have := l.width; omega
    have room : next.length + 1 < 2^64 := by have := l.size; omega
    rw [b7]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq here, bucket_eq,
      index_eq (show _ < heads.length from inside), push_eq room, store_eq (show _ < heads.length from inside)]
    have link32 : (Blood.cast (UInt64.ofNat (i.toNat + 1)) : UInt32).toNat = i.toNat + 1 := by rw [cast32 (by omega), up]
    have step : Linked rows mask (UInt64.ofNat (i.toNat + 1)).toNat
        (heads.set (bin mask rows[i.toNat]) (Blood.cast (UInt64.ofNat (i.toNat + 1)))) (next ++ [heads[bin mask rows[i.toNat]]]) := by
      rw [up]
      refine ⟨by rw [List.length_set]; exact l.width, by rw [List.length_append, l.size]; rfl, fun b v hv => ?_⟩
      rw [latest_succ here]
      by_cases e : bin mask rows[i.toNat] = b
      · subst e
        rw [List.getElem?_set_self inside] at hv
        obtain rfl := Option.some.inj hv
        obtain ⟨c, low⟩ := l.chain _ _ (List.getElem?_eq_getElem inside)
        rw [if_pos rfl, link32]
        refine ⟨.step (v := heads[bin mask rows[i.toNat]]) ?_ low (c.append _), le_refl _⟩
        have size := l.size
        rw [List.getElem?_append_right (by omega)]; simp [size]
      · rw [List.getElem?_set_ne e] at hv
        obtain ⟨c, low⟩ := l.chain b v hv
        rw [if_neg e]; exact ⟨c.append _, by omega⟩
    exact ih _ rows mask _ _ (by omega) small bits step

/-- The rows at the places of a chain. -/
def at_ (rows : List S7) (l : List Nat) : List S7 := l.filterMap (rows[·]?)

/-- The inner loop appends the rows of a chain. -/
theorem walk {rows : List S7} {next : List UInt32} {v : Nat} {l : List Nat} (c : Chain next v l) :
    ∀ (s : UInt32) (packed : List S7) (b stop : UInt64) (starts heads : S10) (mask : UInt64), s.toNat = v → v ≤ rows.length →
      rows.length < 2^32 → packed.length + l.length < 2^64 →
      b18 s rows ⟨packed⟩ ⟨next⟩ b stop starts heads mask = b13 b stop ⟨packed ++ at_ rows l⟩ starts heads rows ⟨next⟩ mask := by
  have zero : (UInt32.ofInt 0).toNat = 0 := by decide
  induction c with
  | stop =>
    intro s packed b stop starts heads mask hs _ _ _
    have : s = UInt32.ofInt 0 := UInt32.toNat_inj.mp (by rw [hs, zero])
    rw [b18]; simp [this, at_]
  | @step i w l get low c ih =>
    intro s packed b stop starts heads mask hs hv small room
    have ne : (s != UInt32.ofInt 0) = true := by
      rw [bne_iff_ne]; intro e; rw [e, zero] at hs; omega
    have here : i < rows.length := by omega
    have one : (UInt64.ofInt 1).toNat = 1 := by decide
    have s64 : (Blood.cast s : UInt64).toNat = i + 1 := by rw [cast64, hs]
    have place : (UInt64.ofNat i).toNat = i := toNat_ofNat64 (by omega)
    have down : sub .undefined (Blood.cast s : UInt64) (UInt64.ofInt 1) = pure (UInt64.ofNat i) := by
      rw [sub_eq (by omega), one, s64]; rfl
    have row : index .boundsCheck rows (UInt64.ofNat i) = pure rows[i] := index_some (by rw [place, List.getElem?_eq_getElem here])
    have link : index .boundsCheck next (UInt64.ofNat i) = pure w := index_some (by rw [place, get])
    simp only [List.length_cons] at room
    rw [b18]
    simp only [pure_bind, ne, if_true, down, row, link, push_eq (show packed.length + 1 < 2^64 by omega)]
    rw [ih w _ b stop starts heads mask rfl (by omega) small (by simp only [List.length_append, List.length_cons, List.length_nil]; omega)]
    simp [at_, List.getElem?_eq_getElem here]

/-- Bucket `b`: its rows, latest first. -/
def segment (rows : List S7) (mask : UInt64) (b : Nat) : List S7 := (rows.filter fun r => bin mask r == b).reverse

theorem at_latest (rows : List S7) (mask : UInt64) (b : Nat) : at_ rows (latest rows mask rows.length b) = segment rows mask b := by
  have upTo : ∀ k ≤ rows.length, at_ rows (latest rows mask k b) = segment (rows.take k) mask b := by
    intro k
    induction k with
    | zero => intro _; simp [latest, at_, segment]
    | succ k ih =>
      intro h
      have here : k < rows.length := by omega
      have before := ih (by omega)
      rw [latest_succ here]
      simp only [segment, List.take_succ_eq_append_getElem here, List.filter_append, List.reverse_append] at before ⊢
      by_cases e : bin mask rows[k] = b
      · simp only [e, if_true, at_, List.filterMap_cons, List.getElem?_eq_getElem here] at before ⊢
        rw [before]; simp [e]
      · simp only [e, if_false]; rw [before]; simp [e]
  have := upTo rows.length (le_refl _); rwa [List.take_length] at this

/-- The buckets before `b`, one after the other. -/
def packed (rows : List S7) (mask : UInt64) (b : Nat) : List S7 := (List.range b).flatMap (segment rows mask)

theorem packed_succ (rows : List S7) (mask : UInt64) (b : Nat) :
    packed rows mask (b + 1) = packed rows mask b ++ segment rows mask b := by
  simp [packed, List.range_succ]

theorem packed_length (rows : List S7) (mask : UInt64) (b : Nat) :
    (packed rows mask b).length = rows.countP fun r => decide (bin mask r < b) := by
  induction b with
  | zero => simp [packed]
  | succ b ih =>
    rw [packed_succ, List.length_append, ih, segment, List.length_reverse, ← List.countP_eq_length_filter]
    clear ih
    induction rows with
    | nil => rfl
    | cons r rs ih =>
      simp only [List.countP_cons, beq_iff_eq, decide_eq_true_eq] at ih ⊢
      split_ifs <;> omega

theorem packed_le (rows : List S7) (mask : UInt64) (b : Nat) : (packed rows mask b).length ≤ rows.length := by
  rw [packed_length]; exact List.countP_le_length

/-- Where each bucket starts. -/
def starts (rows : List S7) (mask : UInt64) (n : Nat) : List UInt32 :=
  (List.range n).map fun b => Blood.cast (UInt64.ofNat (packed rows mask b).length)

def grouped (rows : List S7) (mask : UInt64) : S11 :=
  ⟨mask, ⟨starts rows mask (mask.toNat + 2)⟩, ⟨packed rows mask (mask.toNat + 1)⟩⟩

/-- The third loop packs the buckets. -/
theorem pack {rows : List S7} {mask : UInt64} {heads next : List UInt32} (small : rows.length < 2^32) (bits : mask.toNat < 2^26)
    (l : Linked rows mask rows.length heads next) (n : Nat) : ∀ b : UInt64, b.toNat + n = mask.toNat + 1 →
      b13 b (UInt64.ofNat (mask.toNat + 1)) ⟨packed rows mask b.toNat⟩ ⟨starts rows mask b.toNat⟩ ⟨heads⟩ rows ⟨next⟩ mask =
        pure (grouped rows mask) := by
  have stop : (UInt64.ofNat (mask.toNat + 1)).toNat = mask.toNat + 1 := toNat_ofNat64 (by omega)
  have size : ∀ b, (packed rows mask b).length < 2^64 := fun b => by have := packed_le rows mask b; omega
  have width : ∀ b, (starts rows mask b).length = b := fun b => by simp [starts]
  have next_start : ∀ b, starts rows mask b ++ [Blood.cast (UInt64.ofNat (packed rows mask b).length)] = starts rows mask (b + 1) :=
    fun b => by simp [starts, List.range_succ]
  induction n with
  | zero =>
    intro b h
    have no : ¬ b < UInt64.ofNat (mask.toNat + 1) := by rw [UInt64.lt_iff_toNat_lt]; omega
    have last : b.toNat = mask.toNat + 1 := by omega
    rw [b13]
    simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, length_eq (size _), last,
      push_eq (show (starts rows mask (mask.toNat + 1)).length + 1 < 2^64 by rw [width]; omega), next_start]
    rfl
  | succ n ih =>
    intro b h
    have less : b < UInt64.ofNat (mask.toNat + 1) := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (b.toNat + 1)).toNat = b.toNat + 1 := toNat_ofNat64 (by omega)
    have inside : b.toNat < heads.length := by rw [l.width]; omega
    obtain ⟨c, low⟩ := l.chain _ _ (List.getElem?_eq_getElem inside)
    have few : (latest rows mask rows.length b.toNat).length ≤ rows.length := by
      simp only [latest, List.length_reverse]
      exact (List.length_filter_le _ _).trans (by simp)
    have before := packed_le rows mask b.toNat
    rw [b13]
    simp only [pure_bind, less, decide_true, if_true, add_one (show b.toNat + 1 < 2^64 by omega), length_eq (size _),
      push_eq (show (starts rows mask b.toNat).length + 1 < 2^64 by rw [width]; omega), next_start, index_eq inside]
    rw [walk c _ _ _ _ _ _ _ rfl low small (by omega), at_latest, ← packed_succ]
    have := ih (UInt64.ofNat (b.toNat + 1)) (by omega)
    rwa [up] at this

end group

theorem spread_lt (x : UInt64) : ∃ m, spread.run x = pure m ∧ m.toNat < 2^26 := by
  have amount : ∀ k : Int, k = 1 ∨ k = 2 ∨ k = 4 ∨ k = 8 ∨ k = 16 → (UInt64.ofInt k).toNat < 64 := by
    rintro k (rfl | rfl | rfl | rfl | rfl) <;> decide
  simp only [spread.run, pure_bind, shiftBy_eq (amount 1 (by simp)), shiftBy_eq (amount 2 (by simp)), shiftBy_eq (amount 4 (by simp)),
    shiftBy_eq (amount 8 (by simp)), shiftBy_eq (amount 16 (by simp))]
  refine ⟨_, rfl, ?_⟩
  have top : (UInt64.ofInt 67108863).toNat = 2^26 - 1 := by decide
  rw [UInt64.toNat_and, top]
  exact lt_of_le_of_lt Nat.and_le_right (by decide)

theorem mask_loop (n : Nat) : ∀ (i m : UInt64) (rows : List S7), i.toNat + n = rows.length → rows.length < 2^32 →
    ∃ mask, mask_of.b1 i (UInt64.ofNat rows.length) rows m rows = pure mask ∧ mask.toNat < 2^26 := by
  induction n with
  | zero =>
    intro i m rows h small
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 (by omega)
    have no : ¬ i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    obtain ⟨a, ha, la⟩ := spread_lt m
    obtain ⟨b, hb, _⟩ := spread_lt (UInt64.ofNat rows.length <<< UInt64.ofInt 3)
    rw [mask_of.b1]
    simp only [pure_bind, no, decide_false, Bool.false_eq_true, if_false, length_eq (show rows.length < 2^64 by omega), ha, hb,
      shiftBy_eq (show (UInt64.ofInt 3).toNat < 64 by decide)]
    exact ⟨_, rfl, by rw [UInt64.toNat_and]; exact lt_of_le_of_lt Nat.and_le_left la⟩
  | succ n ih =>
    intro i m rows h small
    have stop : (UInt64.ofNat rows.length).toNat = rows.length := toNat_ofNat64 (by omega)
    have less : i < UInt64.ofNat rows.length := by rw [UInt64.lt_iff_toNat_lt]; omega
    have up : (UInt64.ofNat (i.toNat + 1)).toNat = i.toNat + 1 := toNat_ofNat64 (by omega)
    rw [mask_of.b1]
    simp only [pure_bind, less, decide_true, if_true, add_one (show i.toNat + 1 < 2^64 by omega), index_eq (show i.toNat < rows.length by omega)]
    exact ih _ _ rows (by omega) small

/-- `group` ends without a trap. Its rows are the buckets one after the other, and bucket `b` is every row of bucket `b`. -/
theorem group_eq (rows : List S7) (small : rows.length < 2^32) :
    ∃ mask : UInt64, mask.toNat < 2^26 ∧ group.run rows = pure (group.grouped rows mask) := by
  obtain ⟨mask, run, bits⟩ := mask_loop rows.length (UInt64.ofInt 0) (UInt64.ofInt 0) rows (by simp [UInt64.ofInt]) small
  have zero : (UInt64.ofInt 0).toNat = 0 := by decide
  have stop : (UInt64.ofNat (mask.toNat + 1)).toNat = mask.toNat + 1 := toNat_ofNat64 (by omega)
  refine ⟨mask, bits, ?_⟩
  have start : group.Linked rows mask (UInt64.ofInt 0).toNat (List.replicate (mask.toNat + 1) 0) [] := by
    rw [zero]
    refine ⟨by simp, rfl, fun b v h => ?_⟩
    rw [List.getElem?_replicate] at h
    split at h
    · obtain rfl := Option.some.inj h; exact ⟨by simpa [group.latest] using group.Chain.stop, by simp⟩
    · cases h
  obtain ⟨heads, next, linked, second⟩ := group.link rows.length (UInt64.ofInt 0) rows mask _ _ (by omega) small bits start
  have third := group.pack small bits linked (mask.toNat + 1) (UInt64.ofInt 0) (by omega)
  have first := group.zeros (mask.toNat + 1) (UInt64.ofInt 0) (UInt64.ofNat (mask.toNat + 1)) [] rows mask (by omega) (by rw [zero]; rfl) small
  rw [stop] at first
  have masked : mask_of.run rows = pure mask := by
    simp only [mask_of.run, pure_bind, length_eq (show rows.length < 2^64 by omega)]; exact run
  simp only [group.run, masked, pure_bind, add_one (show mask.toNat + 1 < 2^64 by omega)]
  rw [first, second]
  simpa [zero, group.packed, group.starts] using third

end JobLight
