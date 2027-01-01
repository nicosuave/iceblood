/- What the Lean translation of BIR runs on. `none` is a run that doesn't end.

   Blood leaves out checks that its own prover discharged. Here such an operation is `undefined` where the check
   would have failed, so a theorem about a result proves those checks again and doesn't rely on Blood's prover.

   Not modelled: running out of memory. A sequence of 2^64 elements or more can't exist, and making one is `undefined`. -/
namespace Blood

inductive Trap where
  | integerOverflow | divisionByZero | shiftOutOfBounds | boundsCheck | undefined
  | other (kind : Nat)
  deriving DecidableEq, Repr

abbrev Result (α : Type) := ExceptT Trap Option α

def trap {α : Type} (t : Trap) : Result α := throw t

/-- The operands and results of arithmetic are machine integers; `z` is the exact result. -/
class Machine (α : Type) where
  value : α → Int
  wrap : Int → α
  low : Int
  high : Int

instance : Machine UInt8 := ⟨fun x => x.toNat, UInt8.ofInt, 0, 2^8 - 1⟩
instance : Machine UInt16 := ⟨fun x => x.toNat, UInt16.ofInt, 0, 2^16 - 1⟩
instance : Machine UInt32 := ⟨fun x => x.toNat, UInt32.ofInt, 0, 2^32 - 1⟩
instance : Machine UInt64 := ⟨fun x => x.toNat, UInt64.ofInt, 0, 2^64 - 1⟩
instance : Machine Int8 := ⟨Int8.toInt, Int8.ofInt, -2^7, 2^7 - 1⟩
instance : Machine Int16 := ⟨Int16.toInt, Int16.ofInt, -2^15, 2^15 - 1⟩
instance : Machine Int32 := ⟨Int32.toInt, Int32.ofInt, -2^31, 2^31 - 1⟩
instance : Machine Int64 := ⟨Int64.toInt, Int64.ofInt, -2^63, 2^63 - 1⟩

/-- The exact result `z`, or `t` where the type can't hold it. -/
def exact {α : Type} [Machine α] (t : Trap) (z : Int) : Result α :=
  if Machine.low α ≤ z ∧ z ≤ Machine.high α then pure (Machine.wrap z) else trap t

def add {α : Type} [Machine α] (t : Trap) (a b : α) : Result α := exact t (Machine.value a + Machine.value b)
def sub {α : Type} [Machine α] (t : Trap) (a b : α) : Result α := exact t (Machine.value a - Machine.value b)
def mul {α : Type} [Machine α] (t : Trap) (a b : α) : Result α := exact t (Machine.value a * Machine.value b)

/-- A shift amount that has to lie below the width. -/
def shiftBy {α : Type} [Machine α] (t : Trap) (bits : Nat) (b : α) : Result Unit :=
  if 0 ≤ Machine.value b ∧ Machine.value b < bits then pure () else trap t

def index {α : Type} (t : Trap) (xs : List α) (i : UInt64) : Result α :=
  match xs[i.toNat]? with
  | some x => pure x
  | none => trap t

def length {α : Type} (xs : List α) : Result UInt64 :=
  if xs.length < 2^64 then pure (UInt64.ofNat xs.length) else trap .undefined

def push {α : Type} (xs : List α) (x : α) : Result (List α) :=
  if xs.length + 1 < 2^64 then pure (xs ++ [x]) else trap .undefined

end Blood
