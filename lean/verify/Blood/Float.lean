/- IEEE 754 binary floating point, exactly: a finite number is its sign and its size, and an operation rounds the exact
   result to the nearest number, ties to even. NaN has no payload here, so reading a NaN's bits is not modelled. -/
namespace Blood

/-- `digits` of significand with the leading one; `low` is the exponent of the least positive number, `high` that of overflow. -/
structure Format where
  width : Nat
  digits : Nat
  low : Int
  high : Int

def binary32 : Format := ⟨32, 24, -149, 128⟩
def binary64 : Format := ⟨64, 53, -1074, 1024⟩

inductive Fp (f : Format) where
  | nan
  | inf (negative : Bool)
  | finite (negative : Bool) (size : Rat)
  deriving DecidableEq, Repr

abbrev F32 := Fp binary32
abbrev F64 := Fp binary64

def two (e : Int) : Rat := (2 : Rat) ^ e

/-- The `e` with `2^e ≤ q < 2^(e+1)`, for a positive `q`. -/
def exponent (q : Rat) : Int :=
  let e : Int := (q.num.toNat.log2 : Int) - q.den.log2
  if q < two e then e - 1 else e

/-- The nearest integer to a `q` that isn't negative, ties to even. -/
def nearest (q : Rat) : Int :=
  let n := q.floor
  let rest := q - n
  if rest < 1/2 then n else if 1/2 < rest then n + 1 else if n % 2 = 0 then n else n + 1

namespace Fp
variable {f : Format}

/-- The exponent of the last digit of numbers of size `q`. -/
def last (f : Format) (q : Rat) : Int := max (exponent q - (f.digits - 1)) f.low

def round (negative : Bool) (q : Rat) : Fp f :=
  if q = 0 then .finite negative 0 else
  let size := (nearest (q / two (last f q)) : Rat) * two (last f q)
  if two f.high ≤ size then .inf negative else .finite negative size

def signed (negative : Bool) (q : Rat) : Rat := if negative then -q else q

/-- The float nearest to an exact value, for which zero is positive. -/
def ofExact (q : Rat) : Fp f := if q < 0 then round true (-q) else round false q

def neg : Fp f → Fp f
  | .nan => .nan
  | .inf s => .inf !s
  | .finite s q => .finite (!s) q

def add : Fp f → Fp f → Fp f
  | .nan, _ | _, .nan => .nan
  | .inf s, .inf t => if s = t then .inf s else .nan
  | .inf s, _ | _, .inf s => .inf s
  | .finite s a, .finite t b =>
    if signed s a + signed t b = 0 then .finite (s && t) 0 else ofExact (signed s a + signed t b)

def sub (a b : Fp f) : Fp f := add a (neg b)

def mul : Fp f → Fp f → Fp f
  | .nan, _ | _, .nan => .nan
  | .inf s, .inf t => .inf (s != t)
  | .inf s, .finite t q | .finite t q, .inf s => if q = 0 then .nan else .inf (s != t)
  | .finite s a, .finite t b => round (s != t) (a * b)

def div : Fp f → Fp f → Fp f
  | .nan, _ | _, .nan => .nan
  | .inf _, .inf _ => .nan
  | .inf s, .finite t _ => .inf (s != t)
  | .finite s _, .inf t => .finite (s != t) 0
  | .finite s a, .finite t b => if b = 0 then (if a = 0 then .nan else .inf (s != t)) else round (s != t) (a / b)

def lt : Fp f → Fp f → Bool
  | .nan, _ | _, .nan => false
  | .inf s, .inf t => s && !t
  | .inf s, _ => s
  | _, .inf t => !t
  | .finite s a, .finite t b => decide (signed s a < signed t b)

def eq : Fp f → Fp f → Bool
  | .nan, _ | _, .nan => false
  | .inf s, .inf t => s == t
  | .finite s a, .finite t b => decide (signed s a = signed t b)
  | _, _ => false

def le (a b : Fp f) : Bool := lt a b || eq a b

def ofInt (z : Int) : Fp f := ofExact z

def ofBits (f : Format) (bits : Nat) : Fp f :=
  let m := bits % 2^(f.digits - 1)
  let e := bits / 2^(f.digits - 1) % 2^(f.width - f.digits)
  let s := bits / 2^(f.width - 1) % 2 == 1
  if e = 2^(f.width - f.digits) - 1 then (if m = 0 then .inf s else .nan)
  else if e = 0 then .finite s (m * two f.low)
  else .finite s ((2^(f.digits - 1) + m : Nat) * two (e - 1 + f.low))

/-- The bits of a number, and nothing for NaN. -/
def toBits : Fp f → Option Nat
  | .nan => none
  | .inf s => some (s.toNat * 2^(f.width - 1) + (2^(f.width - f.digits) - 1) * 2^(f.digits - 1))
  | .finite s q =>
    let m := (q / two (last f q)).floor.toNat
    let size := if q = 0 then 0 else (last f q - f.low).toNat * 2^(f.digits - 1) + m
    some (s.toNat * 2^(f.width - 1) + size)

def convert {g : Format} : Fp f → Fp g
  | .nan => .nan
  | .inf s => .inf s
  | .finite s q => round s q

/-- Towards zero, and the nearest end of `low..high` for what is outside. -/
def toInt (low high : Int) : Fp f → Int
  | .nan => 0
  | .inf s => if s then low else high
  | .finite s q => max low (min high (if s then -q.floor else q.floor))

end Fp
end Blood
