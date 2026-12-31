/-
  Core verification contract types, adapted from LeanDB (`alexoltean61/leandb`,
  `VerifiedBespoke/Correctness.lean`).

  Every verified iceblood target separates:
    1. `Generated.lean` — mechanically extracted from live `pkg/**/*.blood`
    2. `Spec.lean`      — declarative semantic specification (frozen)
    3. `Contract.lean`  — `ProofContract.ExpectedSolution` (frozen)
    4. `Correctness.lean` (+ optional `Auxs/`) — proof artifact checked against
       `ProofContract.ExpectedSolution` and audited with `#print axioms`.
-/

namespace IcebloodVerify

/-- Generic refinement contract between an extracted implementation and a
    declarative specification, under explicit hypotheses `hyp`. -/
structure CorrectnessSolution {α β : Type} (impl : α → β) (spec : α → β → Prop) where
  hyp : α → Prop
  refines : ∀ x : α, hyp x → spec x (impl x)

/-- Set-level refinement contract for relational query/operator implementations,
    mirroring LeanDB's `CorrectnessSolution` over abstracted database instances. -/
structure QueryCorrectnessSolution {δ α β : Type}
    (impl : δ → List α) (spec : δ → List β) (abs : α → β) where
  hyp : δ → Prop
  refines : ∀ db : δ, hyp db → ∀ t : β, t ∈ (impl db).map abs ↔ t ∈ spec db

/-- Bag-level (exact multiplicity) refinement contract for SQL operators that
    must preserve duplicate counts (such as aggregates and non-DISTINCT scans). -/
structure BagCorrectnessSolution {δ α β : Type} [DecidableEq β]
    (impl : δ → List α) (spec : δ → List β) (abs : α → β) where
  hyp : δ → Prop
  refines : ∀ db : δ, hyp db → ∀ t : β,
    ((impl db).map abs).count t = (spec db).count t

/-- Predicate-soundness contract for a pruning or filter-derivation pass:
    every row satisfying the original filter must satisfy the derived filter. -/
structure SoundnessSolution {α : Type} (P : α → Prop) where
  hyp : α → Prop
  sound : ∀ x : α, hyp x → P x

end IcebloodVerify
