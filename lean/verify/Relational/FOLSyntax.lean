import Relational.Basic

variable [S : Schema]

abbrev FV (_ : DBSort) := String
def FV.toAttr (x : FV s) : Attribute := Attribute.mk x s

inductive TermL : List DBSort → Type where
  | nil       : TermL []
  | const : s.domain → TermL [s]
  | fvar  : FV s → TermL [s]
  | cons : TermL [s₁] → TermL (s₂ :: ss) → TermL (s₁ :: s₂ :: ss)
deriving DecidableEq

abbrev Term (s : DBSort) : Type := TermL [s]

inductive Form where
  | equal : Term s → Term s → Form
  | lt : Term .integer → Term .integer → Form
  | rel : (R : S.Rel) → TermL (S.sorts R) → Form
  | impl : Form → Form → Form
  | bot  : Form
deriving DecidableEq

@[match_pattern]
def Form.not (φ : Form) : Form := impl φ bot
@[match_pattern]
def Form.and (φ ψ : Form) : Form := not (impl φ (not ψ))

def Form.isConjunctive : Form → Prop
  | .rel _ _   => True
  | .and φ ψ   => φ.isConjunctive ∧ ψ.isConjunctive
  | _  => False

instance instDecidableConj {φ : Form} : Decidable (φ.isConjunctive) := by
  unfold Form.isConjunctive ; split
  · exact isTrue True.intro
  next φ ψ =>
    have := @instDecidableConj φ
    have := @instDecidableConj ψ
    infer_instance
  · apply isFalse not_false

def TermL.fv : TermL ss → Finset (Σ s, FV s)
  | fvar x      => { ⟨_, x⟩ }
  | cons t ts   => t.fv ∪ ts.fv
  | t           => { }
def Form.fv : Form → Finset (Σ s, FV s)
  | equal t₁ t₂ => t₁.fv ∪ t₂.fv
  | lt t₁ t₂    => t₁.fv ∪ t₂.fv
  | rel _ ts    => ts.fv
  | impl φ ψ    => φ.fv ∪ ψ.fv
  | bot         => { }

/-- A relational atom `R(t₁, …, tₙ)`. -/
structure Atom where
  rel : S.Rel
  terms : TermL (S.sorts rel)

/-- The relational atoms of a conjunction, left to right. -/
def Form.atoms : Form → List Atom
  | .rel R ts => [⟨R, ts⟩]
  | .and φ ψ  => φ.atoms ++ ψ.atoms
  | _         => []

/-- The variables occurring in relational atoms. -/
def Form.atomVars (φ : Form) : Finset (Σ s, FV s) :=
  φ.atoms.foldr (fun a acc => a.terms.fv ∪ acc) ∅

/-- A query `{ vars | form }`. Every output variable must occur in a relational atom. -/
structure Query where
  form : Form
  vars : List (Σ s, FV s)
  vars_bound : vars.toFinset ⊆ form.atomVars := by decide

abbrev List.toAttr : List (Σ s, FV s) → List Attribute
  | [] => []
  | ⟨_, x⟩ :: fvs => x.toAttr :: fvs.toAttr

abbrev List.toFV : List Attribute → List (Σ s, FV s)
  | [] => []
  | ⟨x, s⟩ :: attrs => ⟨s, x⟩ :: attrs.toFV

instance : HasSorts (List (Σ s, FV s)) where
  sorts fvs := HasSorts.sorts fvs.toAttr
instance : HasSorts Query where
  sorts q := HasSorts.sorts q.vars.toAttr
