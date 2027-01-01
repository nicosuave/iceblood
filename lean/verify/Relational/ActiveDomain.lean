import Relational.FOLSyntax

section Defs

variable [S : Schema]

def Database.domain (D : Database) : Finset (Σ s : DBSort, s.domain) :=
  Finset.univ.biUnion fun R => (D.fact R).biUnion fun f => f.asSet

def TermL.domain : TermL ss → Finset (Σ s : DBSort, s.domain)
  | const a     => { ⟨_, a⟩ }
  | cons t₁ ts  => t₁.domain ∪ ts.domain
  | _           => { }

def Form.domain : Form → Finset (Σ s : DBSort, s.domain)
  | equal t₁ t₂ => t₁.domain ∪ t₂.domain
  | lt t₁ t₂    => t₁.domain ∪ t₂.domain
  | rel _ ts    => ts.domain
  | impl φ ψ    => φ.domain ∪ ψ.domain
  | bot         => { }
  --| all _ φ     => φ.domain

def adom (φ : Form) (D : Database) := φ.domain ∪ D.domain

theorem Database.mem_activeDomain (D : Database) :
    x ∈ D.domain ↔ ∃ R : S.Rel, ∃ f ∈ D.fact R, x ∈ f.asSet := by
  simp [Database.domain]

/-- Every value occurring in a tuple of the database belongs to its active domain. -/
theorem Database.asSet_subset_domain {D : Database} {R : S.Rel} {f : DBTuple (S.sorts R)}
    (h : f ∈ D.fact R) : f.asSet ⊆ D.domain :=
  fun _ hx => (Database.mem_activeDomain D).mpr ⟨R, f, h, hx⟩

end Defs
