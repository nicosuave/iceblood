/-
  Frozen specification for `Compiled/TextSpan`
  (`pkg/tabular/{shape,types}.blood`, `pkg/engine/{span,text_span}.blood` — 8/8 100% AST-compiled).
-/
import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.TextSpan.Generated

namespace IcebloodVerify.Compiled.TextSpan.Spec

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.TextSpan.Generated

/-- Membership of byte string `s` in half-open interval `[r.lo, r.end)`. -/
def inRange (r : TextRange) (s : List UInt8) : Prop :=
  sliceLe r.lo s ∧ match r.«end» with | none => True | some e => sliceLt s e

/-- Membership in a union of half-open text ranges. -/
def inRanges (rs : List TextRange) (s : List UInt8) : Prop :=
  ∃ r ∈ rs, inRange r s

/-- Full specification for AST-compiled `NO_TEXT`, `followed`, `past`, `starting`, and `within_both`. -/
def TextSpanFullSpec : Prop :=
  -- 1. `NO_TEXT` contains no byte string
  (∀ s : List UInt8, ¬inRange NO_TEXT s) ∧
  -- 2. `followed b` is the exact immediate lexicographic successor of `b`
  (∀ b s : List UInt8, sliceLt s (followed b) ↔ sliceLe s b) ∧
  -- 3. `past b` returns `none` iff `b` is empty or ends with `255`, and when `past b = some e`,
  --    `[b, e)` matches `s` iff `b` is a prefix of `s`
  (∀ b rest : List UInt8, b.length < UInt64.size →
    inRange { lo := b, «end» := past b } (b ++ rest)) ∧
  (∀ b e s : List UInt8, b.length < UInt64.size → past b = some e →
    (inRange { lo := b, «end» := some e } s ↔ ∃ rest, s = b ++ rest)) ∧
  -- 4. `starting str` covers every UTF-8 byte extension of `bytes_of str`
  (∀ (str : String) (rest : List UInt8), (bytes_of str).length < UInt64.size →
    inRange (starting str) (bytes_of str ++ rest)) ∧
  -- 5. `within_both` is ALWAYS a sound over-approximation of intersection (including the `MAX_LISTED` cap!)
  (∀ a b : List TextRange, ∀ s : List UInt8,
    a.length < UInt64.size → b.length < UInt64.size → a.length * b.length < UInt64.size →
    inRanges a s → inRanges b s → inRanges (within_both a b) s) ∧
  -- 6. Within `MAX_LISTED`, `within_both` is the EXACT intersection of range unions
  (∀ a b : List TextRange, ∀ s : List UInt8,
    a.length * b.length ≤ MAX_LISTED.toNat →
    (inRanges (within_both a b) s ↔ (inRanges a s ∧ inRanges b s)))

end IcebloodVerify.Compiled.TextSpan.Spec
