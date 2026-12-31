/-
  Frozen specification for `Compiled/RealKey` (`pkg/tabular/types.blood`: `NAN_KEY`, `real_key`, `int_be` — 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.RealKey.Generated

namespace IcebloodVerify.Compiled.RealKey.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.RealKey.Generated

/-- Unsigned magnitude of an IEEE 754 binary64 bit pattern (sign bit cleared). -/
def ieeeMag (bits : Int64) : Nat :=
  (bits.toBitVec &&& (0x7fffffffffffffff#64)).toNat

/-- Sign bit of an IEEE 754 binary64 bit pattern (`true` iff negative). -/
def ieeeSign (bits : Int64) : Bool :=
  bits.toBitVec.msb

/-- Whether an IEEE 754 binary64 bit pattern is NaN (exponent = 0x7ff, mantissa ≠ 0). -/
def isNaN (bits : Int64) : Prop :=
  ieeeMag bits > 0x7ff0000000000000

/-- Whether an IEEE 754 binary64 bit pattern is ±0.0. -/
def isZero (bits : Int64) : Prop :=
  ieeeMag bits = 0

/-- Exact signed rank of a non-NaN IEEE 754 binary64 bit pattern in SQL order. -/
def ieeeOrderRank (bits : Int64) : Int :=
  if ieeeSign bits then -(Int.ofNat (ieeeMag bits)) else Int.ofNat (ieeeMag bits)

def ieeeLt (a b : Int64) : Prop :=
  ¬isNaN a ∧ ¬isNaN b ∧ ieeeOrderRank a < ieeeOrderRank b

def ieeeEq (a b : Int64) : Prop :=
  ¬isNaN a ∧ ¬isNaN b ∧ ieeeOrderRank a = ieeeOrderRank b

/-- Mathematical value of a non-empty big-endian two's-complement byte sequence. -/
def unsignedBE : List UInt8 → Nat
  | [] => 0
  | b :: bs => b.toNat * (256 ^ bs.length) + unsignedBE bs

def signedBE : List UInt8 → Int
  | [] => 0
  | b :: bs =>
    let u : Int := Int.ofNat (unsignedBE (b :: bs))
    if b.toNat ≥ 128 then u - Int.ofNat (256 ^ (bs.length + 1)) else u

/-- Combined specification for AST-compiled `real_key` and `int_be`. -/
def RealKeyFullSpec : Prop :=
  -- 1. Both zeros map to 0
  (real_key (0 : Int64) = 0 ∧ real_key Int64.minValue = 0) ∧
  -- 2. Exact NaN characterization
  (∀ bits : Int64, isNaN bits ↔ real_key bits = NAN_KEY) ∧
  -- 3. Non-NaN strictly below NAN_KEY
  (∀ bits : Int64, ¬isNaN bits → real_key bits < NAN_KEY) ∧
  -- 4. Order preservation for all non-NaN doubles
  (∀ a b : Int64, ¬isNaN a → ¬isNaN b → (ieeeLt a b ↔ real_key a < real_key b)) ∧
  -- 5. Equality preservation for all non-NaN doubles
  (∀ a b : Int64, ¬isNaN a → ¬isNaN b → (ieeeEq a b ↔ real_key a = real_key b)) ∧
  -- 6. Empty byte slice rejected by AST-compiled `int_be`, and arbitrary-length signed big-endian exactness
  --    for all non-empty slices whose length fits in `u64` without `i + 8` wraparound (`b.length + 8 < UInt64.size`).
  (int_be [] = none ∧ ∀ b : List UInt8, b ≠ [] → b.length + 8 < UInt64.size →
    (∀ v : Int64, int_be b = some v → fitsI64 (signedBE b) = true ∧ v.toInt = signedBE b) ∧
    (fitsI64 (signedBE b) = true → ∃ v : Int64, int_be b = some v ∧ v.toInt = signedBE b))

end IcebloodVerify.Compiled.RealKey.Spec
