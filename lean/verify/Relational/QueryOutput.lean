import Relational.FOLSemantics

/-! # The output of a query, in terms of assignments

    `Query.output` quantifies over `AssignmentFor q.form D`: an assignment whose domain is
    exactly the free variables of the formula, and whose values lie in the active domain.
    `Query.mem_output_assignment_iff` removes both side conditions, for a query whose
    variables are all bound by relational atoms. A tuple is then in the output exactly when
    some assignment satisfies the formula and evaluates the output variables to the tuple.

    Everything here is stated with `Assignment`, `Assignment.evalT`, `Assignment.evalVars`
    and `Form.sat'`, the definitions of the semantics itself.
-/

variable [S : Schema]

omit S in
/-- The value of a term list depends only on the values of its variables. -/
theorem Assignment.evalT_congr (η ξ : Assignment) {ss : List DBSort} (ts : TermL ss)
    (h : ∀ v ∈ ts.fv, η.eval v.2 = ξ.eval v.2) : η.evalT ts = ξ.evalT ts := by
  induction ts with
  | nil => rfl
  | const => rfl
  | fvar x => exact h ⟨_, x⟩ (by simp [TermL.fv])
  | cons t ts iht ihts =>
    exact Prod.ext (iht (by intros; apply h; simp_all [TermL.fv]))
      (ihts (by intros; apply h; simp_all [TermL.fv]))

omit S in
/-- The values of a list of variables depend only on the values of these variables. -/
theorem Assignment.evalVars_congr (η ξ : Assignment) : (vars : List (Σ s, FV s)) →
    (∀ v ∈ vars, η.eval v.2 = ξ.eval v.2) → η.evalVars vars = ξ.evalVars vars
  | [],                     _ => rfl
  | [⟨_, x⟩],               h => h ⟨_, x⟩ (by simp)
  | ⟨_, x⟩ :: w :: vars,    h =>
      Prod.ext (h ⟨_, x⟩ (by simp))
        (Assignment.evalVars_congr η ξ (w :: vars) (fun v hv => h v (List.mem_cons_of_mem _ hv)))

omit S in
/-- The value of a variable of a term list is a component of the value of the term list. -/
theorem Assignment.mem_asSet_evalT (η : Assignment) {ss : List DBSort} (ts : TermL ss)
    {v : Σ s, FV s} (hv : v ∈ ts.fv) :
    (⟨v.1, η.eval v.2⟩ : Σ s : DBSort, s.domain) ∈ (η.evalT ts).asSet := by
  induction ts with
  | nil => simp [TermL.fv] at hv
  | const c => simp [TermL.fv] at hv
  | fvar x =>
    obtain rfl : v = ⟨_, x⟩ := by simpa [TermL.fv] using hv
    simp [Assignment.evalT, DBTuple.asSet]
  | cons t ts iht ihts =>
    rcases Finset.mem_union.mp (by simpa [TermL.fv] using hv) with h | h
    · have := iht h
      simp only [DBTuple.asSet, Finset.mem_singleton] at this
      simp only [Assignment.evalT, DBTuple.asSet]
      exact Finset.mem_insert.mpr (Or.inl this)
    · simp only [Assignment.evalT, DBTuple.asSet]
      exact Finset.mem_insert.mpr (Or.inr (ihts h))

/-- The restriction of `η` to the variables `dom` agrees with `η` on `dom`. -/
theorem Assignment.eval_fromIm_evalVars (η : Assignment) {dom : List (Σ s, FV s)}
    {v : Σ s, FV s} (h : v ∈ dom) : (fromIm (η.evalVars dom)).eval v.2 = η.eval v.2 := by
  obtain ⟨s, x⟩ := v
  unfold Assignment.eval
  rw [Assignment.lookup_fromIm_evalVars dom ⟨s, x⟩, if_pos h]
  rfl

/-- Satisfaction depends only on the values of the free variables. For the formulas of this
    development, which have no quantifier, it does not depend on the domain either. -/
theorem Form.sat'_congr (φ : Form) (D : Database)
    (η ξ : Assignment) (dom dom' : Finset ((s : DBSort) × s.domain))
    (h : ∀ v ∈ φ.fv, η.eval v.2 = ξ.eval v.2) :
    φ.sat' D η dom ↔ φ.sat' D ξ dom' := by
  induction φ with
  | equal t u =>
    simp only [Form.sat']
    rw [Assignment.evalT_congr η ξ t (by intros; apply h; simp_all [Form.fv]),
      Assignment.evalT_congr η ξ u (by intros; apply h; simp_all [Form.fv])]
  | lt t u =>
    simp only [Form.sat']
    rw [Assignment.evalT_congr η ξ t (by intros; apply h; simp_all [Form.fv]),
      Assignment.evalT_congr η ξ u (by intros; apply h; simp_all [Form.fv])]
  | rel R ts =>
    simp only [Form.sat']
    rw [Assignment.evalT_congr η ξ ts h]
  | impl φ ψ ihφ ihψ =>
    simp only [Form.sat']
    rw [ihφ (by intros; apply h; simp_all [Form.fv]),
      ihψ (by intros; apply h; simp_all [Form.fv])]
  | bot => rfl

/-- A variable occurs in a relational atom when it is a variable of one of the atoms. -/
theorem Form.mem_atomVars_iff {φ : Form} {v : Σ s, FV s} :
    v ∈ φ.atomVars ↔ ∃ a ∈ φ.atoms, v ∈ a.terms.fv := by
  unfold Form.atomVars
  generalize φ.atoms = atoms
  induction atoms with
  | nil => simp
  | cons a rest ih => simp [ih]

/-- The output of a query whose variables are all bound by relational atoms: the values of
    the output variables, under the assignments that satisfy the formula.

    `hrel` says that a satisfying assignment sends every relational atom to a fact. It holds
    when the atoms are conjuncts of the formula. The formula can have other conjuncts, such
    as comparisons. -/
theorem Query.mem_output_assignment_iff (q : Query) (D : Database)
    (hfv : q.form.fv = q.form.atomVars)
    (hrel : ∀ η dom, q.form.sat' D η dom →
      ∀ a ∈ q.form.atoms, η.evalT a.terms ∈ D.fact a.rel)
    (tup : DBTuple (sorts q)) :
    tup ∈ q.output D ↔ ∃ η : Assignment, q.form.sat' D η ∅ ∧ η.evalVars q.vars = tup := by
  simp only [Query.output, Set.mem_toFinset, Query.resultSet, Set.mem_setOf_eq,
    DBTuple.satQuery, Form.sat]
  constructor
  · rintro ⟨η, hs, ht⟩
    exact ⟨η.eta, (Form.sat'_congr q.form D η.eta η.eta _ _ (by simp)).mp hs, ht⟩
  · rintro ⟨η, hs, ht⟩
    let ξ := Assignment.fromIm (η.evalVars q.form.fvList)
    have heval : ∀ v ∈ q.form.fv, ξ.eval v.2 = η.eval v.2 := fun v hv =>
      Assignment.eval_fromIm_evalVars η (by simpa [← Form.fvListFinset] using hv)
    refine ⟨⟨ξ, ?_, ?_⟩, ?_, ?_⟩
    · exact Assignment.fromImDom.trans Form.fvListFinset
    · intro v hv
      obtain ⟨a, ha, hva⟩ := Form.mem_atomVars_iff.mp (hfv ▸ hv)
      apply Finset.mem_union_right
      apply Database.asSet_subset_domain (hrel η ∅ hs a ha)
      rw [heval v hv]
      exact Assignment.mem_asSet_evalT η a.terms hva
    · exact (Form.sat'_congr q.form D ξ η _ _ heval).mpr hs
    · rw [← ht]
      apply Assignment.evalVars_congr
      intro v hv
      apply heval
      rw [hfv]
      exact q.vars_bound (by simpa using hv)
