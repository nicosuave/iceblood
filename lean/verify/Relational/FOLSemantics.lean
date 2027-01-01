import Relational.ActiveDomain
import Relational.Assignment

variable [S : Schema]

def Form.sat' (D : Database) (η : Assignment) (dom : Finset ((s : DBSort) × s.domain)) : Form → Prop
  | equal t₁ t₂ => η.evalT t₁ = η.evalT t₂
  | lt t₁ t₂    => (η.evalT t₁) < (η.evalT t₂)
  | rel R ts    => η.evalT ts ∈ D.fact R
  | impl φ ψ    => φ.sat' D η dom → ψ.sat' D η dom
  | bot         => False

instance instDecidableSat : (φ : _) → (D : _) → (η : _) → (dom : _) → Decidable (Form.sat' D η dom φ)
  | .equal t₁ t₂ => by
      intros
      unfold Form.sat'
      infer_instance
  | .lt t₁ t₂    => by
      intros
      unfold Form.sat'
      infer_instance
  | .rel R ts    => by
      intros
      unfold Form.sat'
      infer_instance
  | .impl φ ψ    => by
      intros
      unfold Form.sat'
      have := instDecidableSat φ
      have := instDecidableSat ψ
      infer_instance
  | .bot         => by
      intros
      unfold Form.sat'
      infer_instance

lemma satConj {φ ψ : Form} :
  (φ.and ψ).sat' D η dom ↔ (φ.sat' D η dom ∧ ψ.sat' D η dom) := by
  simp [Form.and, Form.not, Form.sat']

def Form.sat (φ : Form) (D : Database) (η : AssignmentFor φ D) : Prop :=
  φ.sat' D η.eta (D.domain ∪ φ.domain)
deriving Decidable

def DBTuple.satQuery (q : Query) (D : Database) (tup : DBTuple <| sorts q) : Prop :=
    ∃ η : AssignmentFor q.form D, q.form.sat D η ∧ η.eta.evalVars q.vars = tup
deriving Decidable

def Query.resultSet (q : Query) (D : Database) : Set (DBTuple <| sorts q) :=
  { tup | tup.satQuery q D }

def Query.outputCombinatorial (q : Query) (D : Database) : Relation <| sorts q :=
  (@instFintypeAssF _ q.form D).elems.biUnion
    (fun η => if q.form.sat D η then { η.eta.evalVars q.vars } else { })

lemma DBTuple.satQuery_iff {q : Query} {D : Database} (tup : DBTuple <| sorts q) :
    tup.satQuery q D ↔ tup ∈ q.outputCombinatorial D := by
  apply Iff.intro
  · intro ⟨η, hSat, hEval⟩
    simp [Query.outputCombinatorial, Fintype.elems]
    exists η
    simp [hSat, hEval] ; clear hSat hEval
    have := instFintypeAssF.complete η
    simp [Fintype.elems] at this
    assumption
  · simp [Query.outputCombinatorial, Fintype.elems]
    intro η h1 h2
    split at h2
    next h3 =>
      replace h2 := Finset.mem_singleton.mp h2
      exists η
      grind
    · contradiction

def combinatorial_toLogic {q : Query} {D : Database} : ↑(q.outputCombinatorial D) ↪ ↑(q.resultSet D) where
  toFun x := ⟨x.1, x.1.satQuery_iff.mpr x.2⟩
  inj'    := by simp [Function.Injective]

instance {q : Query} {D : Database} : Fintype (q.resultSet D) where
  elems := (q.outputCombinatorial D).attach.map combinatorial_toLogic
  complete x := by
    have hMem := x.2
    simp [-Subtype.coe_prop, Query.resultSet, DBTuple.satQuery_iff] at hMem
    simp [combinatorial_toLogic]
    exists x.1
    exists hMem

def Query.output (q : Query) (D : Database) : Relation <| sorts q :=
  (q.resultSet D).toFinset
