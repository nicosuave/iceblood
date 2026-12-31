/-
  Exact 64-bit / 128-bit integer and lexicographic byte-slice primitives
  matching Blood (`0.0.24`) and `iceblood` (`pkg/exec/wide.blood`).
-/

namespace IcebloodVerify.Blood

/-- Blood `std.i64.MIN` = -2^63. -/
abbrev I64_MIN : Int := -9223372036854775808

/-- Blood `std.i64.MAX` = 2^63 - 1. -/
abbrev I64_MAX : Int := 9223372036854775807

/-- Blood `exec.Wide` signed 128-bit bounds: [-2^127, 2^127 - 1]. -/
abbrev I128_MIN : Int := -(2 ^ 127)
abbrev I128_MAX : Int := (2 ^ 127) - 1

/-- Whether a mathematical integer fits in signed 64-bit two's complement. -/
def fitsI64 (z : Int) : Bool :=
  decide (I64_MIN ≤ z ∧ z ≤ I64_MAX)

/-- Whether a mathematical integer fits in signed 128-bit two's complement (`exec.Wide`). -/
def fitsI128 (z : Int) : Bool :=
  decide (I128_MIN ≤ z ∧ z ≤ I128_MAX)

/-- Blood `Ordering` enum. -/
inductive Ordering where
  | Less
  | Equal
  | Greater
  deriving DecidableEq, Repr

/-- Exact mathematical model of `exec.Wide` (`pkg/exec/wide.blood`), isomorphic to
    integers in `[-2^127, 2^127 - 1]` with overflow returning `none`. -/
structure Wide where
  val : Int
  deriving DecidableEq, Repr

def Wide.ofInt (z : Int) : Option Wide :=
  if fitsI128 z then some ⟨z⟩ else none

def Wide.of (v : Int64) : Wide := ⟨v.toInt⟩

def Wide.narrow (w : Wide) : Option Int64 :=
  if fitsI64 w.val then some (Int64.ofInt w.val) else none

def Wide.cmp (a b : Wide) : Ordering :=
  if a.val < b.val then .Less
  else if a.val > b.val then .Greater
  else .Equal

def Wide.add (a b : Wide) : Option Wide := Wide.ofInt (a.val + b.val)
def Wide.sub (a b : Wide) : Option Wide := Wide.ofInt (a.val - b.val)
def Wide.neg (a : Wide) : Option Wide := Wide.ofInt (-a.val)
def Wide.mul (a b : Wide) : Option Wide := Wide.ofInt (a.val * b.val)

/-- Truncating division toward zero and remainder, matching `Wide.div_rem`
    (`pkg/exec/wide.blood:120-124`). Returns `none` on division by zero or
    `I128_MIN / -1` overflow. -/
def Wide.divRem (a b : Wide) : Option (Wide × Wide) :=
  if b.val == 0 then none
  else
    let q := a.val.tdiv b.val
    let r := a.val.tmod b.val
    match Wide.ofInt q, Wide.ofInt r with
    | some qw, some rw => some (qw, rw)
    | _, _ => none

/-- Lexicographic comparison of byte lists, matching Blood `std.slice.cmp<u8>`. -/
def sliceCmp : List UInt8 → List UInt8 → Ordering
  | [], [] => .Equal
  | [], _ :: _ => .Less
  | _ :: _, [] => .Greater
  | a :: as, b :: bs =>
    if a < b then .Less
    else if a > b then .Greater
    else sliceCmp as bs

def sliceLt (a b : List UInt8) : Prop := sliceCmp a b = .Less
def sliceLe (a b : List UInt8) : Prop := sliceCmp a b ≠ .Greater

instance (a b : List UInt8) : Decidable (sliceLt a b) :=
  inferInstanceAs (Decidable (sliceCmp a b = .Less))

instance (a b : List UInt8) : Decidable (sliceLe a b) :=
  inferInstanceAs (Decidable (sliceCmp a b ≠ .Greater))

theorem fitsI64_iff (z : Int) : fitsI64 z = true ↔ I64_MIN ≤ z ∧ z ≤ I64_MAX := by
  simp [fitsI64]

theorem fitsI128_iff (z : Int) : fitsI128 z = true ↔ I128_MIN ≤ z ∧ z ≤ I128_MAX := by
  simp [fitsI128]

theorem int64_toInt_bounds (x : Int64) : I64_MIN ≤ x.toInt ∧ x.toInt ≤ I64_MAX := by
  have h1 := BitVec.le_toInt x.toBitVec
  have h2 : x.toBitVec.toInt < 2 ^ (64 - 1) := BitVec.toInt_lt
  change I64_MIN ≤ x.toBitVec.toInt ∧ x.toBitVec.toInt ≤ I64_MAX
  simp only [I64_MIN, I64_MAX] at *
  omega

theorem int64_ofInt_toInt_of_fits {z : Int} (hlo : I64_MIN ≤ z) (hhi : z ≤ I64_MAX) :
    (Int64.ofInt z).toInt = z := by
  rw [Int64.toInt_ofInt]
  simp only [I64_MIN, I64_MAX] at hlo hhi
  change Int.bmod z (2 ^ 64) = z
  rw [Int.bmod_eq_of_le_mul_two] <;> omega

theorem int64_lt_iff_toInt (a b : Int64) : a < b ↔ a.toInt < b.toInt :=
  Int64.lt_iff_toInt_lt

theorem int64_le_iff_toInt (a b : Int64) : a ≤ b ↔ a.toInt ≤ b.toInt :=
  Int64.le_iff_toInt_le

theorem int64_eq_iff_toInt (a b : Int64) : a = b ↔ a.toInt = b.toInt :=
  ⟨fun h => h ▸ rfl, Int64.toInt_inj.mp⟩

theorem int64_toInt_neg_iff_msb (x : Int64) : x.toInt < 0 ↔ x.toBitVec.msb = true := by
  rw [Int64.toInt, BitVec.toInt_eq_msb_cond]
  have hlt2 := x.toBitVec.isLt
  cases hmsb : x.toBitVec.msb <;> simp <;> omega

theorem int64_xor_neg_iff (a b : Int64) :
    (a ^^^ b) < 0 ↔ (a.toInt < 0 ↔ ¬(b.toInt < 0)) := by
  rw [Int64.lt_iff_toInt_lt]
  change (a ^^^ b).toInt < 0 ↔ (a.toInt < 0 ↔ ¬(b.toInt < 0))
  rw [int64_toInt_neg_iff_msb (a ^^^ b), int64_toInt_neg_iff_msb a, int64_toInt_neg_iff_msb b]
  change (a.toBitVec ^^^ b.toBitVec).msb = true ↔ (a.toBitVec.msb = true ↔ ¬(b.toBitVec.msb = true))
  rw [BitVec.msb_xor]
  cases a.toBitVec.msb <;> cases b.toBitVec.msb <;> decide

theorem sliceCmp_refl (a : List UInt8) : sliceCmp a a = .Equal := by
  induction a with
  | nil => rfl
  | cons x xs ih =>
    simp [sliceCmp, ih]

private theorem uint8_eq_of_not_lt_not_gt {x y : UInt8} (h1 : ¬(x < y)) (h2 : ¬(x > y)) :
    x = y := by
  have h1' : ¬(x.toNat < y.toNat) := fun h => h1 (UInt8.lt_iff_toNat_lt.mpr h)
  have h2' : ¬(y.toNat < x.toNat) := fun h => h2 (UInt8.lt_iff_toNat_lt.mpr h)
  exact UInt8.toNat_inj.mp (by omega)

theorem sliceCmp_eq_iff (a b : List UInt8) : sliceCmp a b = .Equal ↔ a = b := by
  induction a generalizing b with
  | nil =>
    cases b <;> simp [sliceCmp]
  | cons x xs ih =>
    cases b with
    | nil => simp [sliceCmp]
    | cons y ys =>
      simp only [sliceCmp]
      by_cases hlt : x < y
      · simp [hlt]
        intro h
        exact absurd (h ▸ hlt) (Nat.lt_irrefl _)
      · by_cases hgt : x > y
        · simp [hlt, hgt]
          intro h
          exact absurd (h ▸ hgt) (Nat.lt_irrefl _)
        · have hxy : x = y := uint8_eq_of_not_lt_not_gt hlt hgt
          simp [hxy, ih ys]

theorem sliceCmp_antisymm (a b : List UInt8) :
    sliceCmp a b = .Less ↔ sliceCmp b a = .Greater := by
  induction a generalizing b with
  | nil =>
    cases b <;> simp [sliceCmp]
  | cons x xs ih =>
    cases b with
    | nil => simp [sliceCmp]
    | cons y ys =>
      simp only [sliceCmp]
      by_cases h1 : x < y
      · have h2 : ¬(y < x) := fun h => Nat.lt_asymm (UInt8.lt_iff_toNat_lt.mp h1) (UInt8.lt_iff_toNat_lt.mp h)
        simp [h1, h2]
      · by_cases h2 : x > y
        · simp [h1, h2]
        · simp [h1, h2, ih ys]

theorem sliceCmp_trans {a b c : List UInt8}
    (hab : sliceCmp a b = .Less) (hbc : sliceCmp b c = .Less) :
    sliceCmp a c = .Less := by
  induction a generalizing b c with
  | nil =>
    cases b with
    | nil => simp [sliceCmp] at hab
    | cons y ys =>
      cases c with
      | nil => simp [sliceCmp] at hbc
      | cons z zs => simp [sliceCmp]
  | cons x xs ih =>
    cases b with
    | nil => simp [sliceCmp] at hab
    | cons y ys =>
      cases c with
      | nil => simp [sliceCmp] at hbc
      | cons z zs =>
        simp only [sliceCmp] at hab hbc ⊢
        by_cases hxy : x < y
        · by_cases hyz : y < z
          · have hxz : x < z := UInt8.lt_iff_toNat_lt.mpr
              (Nat.lt_trans (UInt8.lt_iff_toNat_lt.mp hxy) (UInt8.lt_iff_toNat_lt.mp hyz))
            simp [hxz]
          · by_cases hzy : y > z
            · simp [hyz, hzy] at hbc
            · have hyzeq : y = z := uint8_eq_of_not_lt_not_gt hyz hzy
              subst hyzeq; simp [hxy]
        · by_cases hyx : x > y
          · simp [hxy, hyx] at hab
          · have hxyeq : x = y := uint8_eq_of_not_lt_not_gt hxy hyx
            subst hxyeq
            simp at hab
            by_cases hxz : x < z
            · simp [hxz]
            · by_cases hzx : x > z
              · simp [hxz, hzx] at hbc
              · simp [hxz, hzx] at hbc ⊢
                exact ih hab hbc

/-- Blood `xs.len()` returning `u64` (`UInt64`). -/
def listLenU64 {α : Type} (xs : List α) : UInt64 := UInt64.ofNat xs.length

/-- Blood `xs[i]` indexing with `u64` (`UInt64`). -/
def listGetU64 {α : Type} [Inhabited α] (xs : List α) (i : UInt64) : α := xs.getD i.toNat default

/-- Blood `xs[i] = v` indexed update with `u64` (`UInt64`). -/
def listSetU64 {α : Type} (xs : List α) (i : UInt64) (v : α) : List α := xs.set i.toNat v

/-- Blood `xs.truncate(n)` with `u64` (`UInt64`). -/
def listTakeU64 {α : Type} (xs : List α) (n : UInt64) : List α := xs.take n.toNat

/-- Blood `xs[n..]` tail slice with `u64` (`UInt64`). -/
def listDropU64 {α : Type} (xs : List α) (n : UInt64) : List α := xs.drop n.toNat

/-- Blood `a..b` half-open `u64` range. -/
def rangeU64 (a b : UInt64) : List UInt64 :=
  (List.range (b.toNat - a.toNat)).map (fun d => a + UInt64.ofNat d)

instance : Inhabited Wide := ⟨⟨0⟩⟩

/-- Control-flow result for lowered Blood `for` loops that may early-`return`. -/
inductive LoopFlow (α ρ : Type) where
  | next (state : α)
  | done (ret : ρ)
  deriving DecidableEq, Repr

/-- Total structural fold over a list supporting early return (`LoopFlow.done`). -/
def foldLoop {α β ρ : Type} (xs : List β) (init : α)
    (step : α → β → LoopFlow α ρ) : LoopFlow α ρ :=
  match xs with
  | [] => .next init
  | x :: rest =>
    match step init x with
    | .next acc => foldLoop rest acc step
    | .done r => .done r

/-- Blood `.to_i64()` conversion across primitive integer widths. -/
class BloodToI64 (α : Type) where
  toI64 : α → Int64

instance : BloodToI64 UInt8 where
  toI64 x := Int64.ofInt (Int.ofNat x.toNat)

instance : BloodToI64 UInt32 where
  toI64 x := Int64.ofInt (Int.ofNat x.toNat)

instance : BloodToI64 UInt64 where
  toI64 x := x.toInt64

instance : BloodToI64 Int64 where
  toI64 x := x

/-- Blood `.to_u64()` conversion across primitive integer widths. -/
class BloodToU64 (α : Type) where
  toU64 : α → UInt64

instance : BloodToU64 UInt8 where
  toU64 x := x.toUInt64

instance : BloodToU64 UInt32 where
  toU64 x := x.toUInt64

instance : BloodToU64 UInt64 where
  toU64 x := x

instance : BloodToU64 Int64 where
  toU64 x := x.toUInt64

/-- Blood `.to_u32()` conversion across primitive integer widths. -/
class BloodToU32 (α : Type) where
  toU32 : α → UInt32

instance : BloodToU32 UInt64 where
  toU32 x := x.toUInt32

instance : BloodToU32 UInt32 where
  toU32 x := x

/-- Total insertion sort on `List Int64`, modeling Blood `Vec<i64>.sort()`. -/
def insertSorted (x : Int64) : List Int64 → List Int64
  | [] => [x]
  | y :: ys => if x ≤ y then x :: y :: ys else y :: insertSorted x ys

def sortInt64 : List Int64 → List Int64
  | [] => []
  | x :: xs => insertSorted x (sortInt64 xs)

/-- Adjacent deduplication on `List Int64`, modeling Blood `Vec<i64>.dedup()`. -/
def dedupSorted : List Int64 → List Int64
  | [] => []
  | [x] => [x]
  | x :: y :: rest => if x == y then dedupSorted (y :: rest) else x :: dedupSorted (y :: rest)

end IcebloodVerify.Blood

