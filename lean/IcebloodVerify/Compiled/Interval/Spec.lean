/-
  Frozen specification for `Compiled/Interval` (`pkg/engine/interval.blood` — 33/33 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.Interval.Generated

namespace IcebloodVerify.Compiled.Interval.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.Interval.Generated

def wfInterval (iv : Interval) : Prop :=
  iv.empty = false →
    ∀ l h : Int64, iv.lo = some l → iv.hi = some h → l ≤ h

def boolIntervalContains (bi : BoolInterval) (b : Bool) : Prop :=
  match bi with
  | .False => b = false
  | .True => b = true
  | .Any => True

def checkedNeg (x : Int64) : Option Int64 := opt_neg (some x)
def checkedAdd (x y : Int64) : Option Int64 := opt_add (some x) (some y)
def checkedSub (x y : Int64) : Option Int64 := opt_sub (some x) (some y)
def checkedMul (x y : Int64) : Option Int64 := opt_mul (some x) (some y)
def checkedDiv (x y : Int64) : Option Int64 := opt_div_trunc x y

def IntervalFullSpec : Prop :=
  (∀ a b : Interval, ∀ v : Int64,
    (a.intersect b).contains v = (a.contains v && b.contains v)) ∧
  (∀ a b : Interval, ∀ v : Int64,
    (a.contains v = true ∨ b.contains v = true) → (a.union b).contains v = true) ∧
  (∀ a : Interval, ∀ x r : Int64,
    a.contains x = true → checkedNeg x = some r → (interval_neg a).contains r = true) ∧
  (∀ a b : Interval, ∀ x y r : Int64,
    a.contains x = true → b.contains y = true → checkedAdd x y = some r →
    (interval_add a b).contains r = true) ∧
  (∀ a b : Interval, ∀ x y r : Int64,
    a.contains x = true → b.contains y = true → checkedSub x y = some r →
    (interval_sub a b).contains r = true) ∧
  (∀ a b : Interval, ∀ x y r : Int64,
    a.contains x = true → b.contains y = true → checkedMul x y = some r →
    (interval_mul a b).contains r = true) ∧
  (∀ a b : Interval, ∀ x y r : Int64,
    a.contains x = true → b.contains y = true → checkedDiv x y = some r →
    (interval_div a b).contains r = true) ∧
  (∀ target other : Interval, ∀ x y r : Int64,
    wfInterval other → other.contains y = true → checkedMul x y = some r → target.contains r = true →
    (interval_mul_inv target other).contains x = true) ∧
  (∀ target divisor : Interval, ∀ x k r : Int64,
    wfInterval divisor → divisor.contains k = true → checkedDiv x k = some r → target.contains r = true →
    (interval_div_inv target divisor).contains x = true) ∧
  (∀ bi : BoolInterval, ∀ b : Bool, boolIntervalContains bi b → boolIntervalContains bi.not (!b)) ∧
  (∀ ba bb : BoolInterval, ∀ a b : Bool,
    boolIntervalContains ba a → boolIntervalContains bb b → boolIntervalContains (ba.and bb) (a && b)) ∧
  (∀ ba bb : BoolInterval, ∀ a b : Bool,
    boolIntervalContains ba a → boolIntervalContains bb b → boolIntervalContains (ba.or bb) (a || b))

end IcebloodVerify.Compiled.Interval.Spec
