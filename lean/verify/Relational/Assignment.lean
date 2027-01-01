import Relational.FOLSyntax
import Relational.ActiveDomain
import Mathlib.Data.Finmap
import Mathlib.Data.Finset.Basic

variable [S : Schema]

/-- An assignment is a finite map of free variables to inhabitants of their sort's domain. -/
abbrev Assignment := @Finmap ((s : DBSort) × FV s) (fun ⟨s, _⟩ => s.domain)

@[grind]
def Assignment.domain (η : Assignment) : Finset ((s : DBSort) × FV s) :=
  η.keys

@[grind]
def Assignment.eval (η : Assignment) (x : FV s) : s.domain :=
  (η.lookup ⟨_, x⟩).getD Inhabited.default

@[grind]
def Assignment.evalT (η : Assignment) : TermL ss → DBTuple ss
  | .nil     => ()
  | .const c => c
  | .fvar  x => η.eval x
  | .cons t ts => ⟨η.evalT t, η.evalT ts⟩

@[grind]
def Assignment.evalVars (η : Assignment) : (vars : List ((s:DBSort) × FV s)) → DBTuple (sorts vars)
  | [] =>                  ()
  | [⟨_, x⟩]   =>          η.eval x
  | ⟨_, x⟩ :: t₁ :: t₂ =>  ⟨η.eval x, η.evalVars <| t₁ :: t₂⟩

def Assignment.variant {s : DBSort} (η : Assignment) (x : FV s) (a : s.domain) : Assignment :=
  η.insert ⟨_, x⟩ a

structure AssignmentFor (φ : Form) (D : Database) where
  eta  : Assignment
  hDom : eta.domain = φ.fv
  hIm  : ∀ var ∈ φ.fv, ⟨_, eta.eval var.2⟩ ∈ adom φ D
deriving DecidableEq

open Finmap

def TermL.fvList : TermL ss → List (Σ s, FV s)
  | fvar x      => [⟨_, x⟩]
  | cons t ts   => t.fvList ++ ts.fvList
  | t           => []

def Form.fvList : Form → List (Σ s, FV s)
  | equal t₁ t₂ => t₁.fvList ++ t₂.fvList
  | lt t₁ t₂    => t₁.fvList ++ t₂.fvList
  | rel _ ts    => ts.fvList
  | impl φ ψ    => φ.fvList ++ ψ.fvList
  | bot         => []
  --| all _ φ     => φ.fvList

@[grind =, simp]
lemma TermL.fvListFinset {ts : TermL ss} : ts.fvList.toFinset = ts.fv := by
  induction ts <;> unfold TermL.fvList TermL.fv <;> aesop

@[grind =, simp]
lemma Form.fvListFinset {φ : Form} : φ.fvList.toFinset = φ.fv := by
  induction φ <;> unfold Form.fvList Form.fv <;> aesop

/-- Defines an assignment from an explicit `domain, image` pair.
    Specifically, `vars` is the domain of free variables on which the assignment is defined;
    and `im` is the image of the domain through the assignment.
-/
def Assignment.fromIm {vars : List (Σ s, FV s)} (im : DBTuple (sorts vars)) : Assignment :=
  match vars with
  | [ ]   => ∅
  | [ x ] => singleton x im
  | x :: y :: dom' => insert x im.1 <| @Assignment.fromIm (y :: dom') im.2

lemma Assignment.evalVars_singleton {η : Assignment} {x : (s : DBSort) × FV s} :
    η.evalVars [x] = η.eval x.2 := rfl

lemma Assignment.evalVars_cons {η : Assignment} {x y : (s : DBSort) × FV s} {t} :
    η.evalVars (x :: y :: t) = ⟨η.eval x.2, η.evalVars (y :: t)⟩ := rfl

/-- On its own domain, an assignment looks up exactly the value it evaluates a variable to. -/
lemma Assignment.lookup_eval {η : Assignment} {v : (s : DBSort) × FV s} (h : v ∈ η) :
    η.lookup v = some (η.eval v.2) := by
  obtain ⟨b, hb⟩ := Finmap.mem_iff.mp h
  obtain ⟨s, x⟩ := v
  simp [Assignment.eval, hb]

/-- The assignment reconstructed from the image of `η` on `dom` agrees with `η` on `dom`,
    and is undefined elsewhere. -/
lemma Assignment.lookup_fromIm_evalVars {η : Assignment} :
    ∀ (dom : List ((s : DBSort) × FV s)) (v : (s : DBSort) × FV s),
      (fromIm (η.evalVars dom)).lookup v = if v ∈ dom then some (η.eval v.2) else none := by
  intro dom
  induction dom with
  | nil => intro v; simp [fromIm]
  | cons x rest ih =>
    cases rest with
    | nil =>
      intro v
      by_cases hv : v = x
      · subst hv; simp [fromIm, evalVars_singleton, Finmap.lookup_singleton_eq]
      · simp [fromIm, hv, Finmap.lookup_eq_none.mpr, Finmap.mem_singleton]
    | cons y t =>
      intro v
      rw [evalVars_cons]
      show (Finmap.insert x (η.eval x.2) (fromIm (η.evalVars (y :: t)))).lookup v = _
      by_cases hv : v = x
      · subst hv; simp [Finmap.lookup_insert]
      · rw [Finmap.lookup_insert_of_ne _ hv, ih v]
        simp [hv]

/-- A list of variables enumerating the domain of `η` enumerates exactly the keys of `η`. -/
lemma Assignment.mem_dom_iff {η : Assignment} {dom : List ((s : DBSort) × FV s)}
    (h : dom.toFinset = η.domain) (v) : v ∈ dom ↔ v ∈ η := by
  rw [← List.mem_toFinset, h, Assignment.domain, Finmap.mem_keys]

lemma Assignment.factor {η : Assignment} {dom} (h : dom.toFinset = η.domain) :
    fromIm (η.evalVars dom) = η := by
  apply Finmap.ext_lookup
  intro v
  rw [lookup_fromIm_evalVars]
  by_cases hv : v ∈ dom
  · simp [hv, lookup_eval ((mem_dom_iff h v).mp hv)]
  · simp [hv, Finmap.lookup_eq_none.mpr (fun hc => hv ((mem_dom_iff h v).mpr hc))]

lemma Finmap.insert_keys {k : α} [DecidableEq α] {x : β k} {m : Finmap β} :
  (Finmap.insert k x m).keys = Insert.insert k m.keys := by
  ext a
  simp [Finmap.mem_keys, Finmap.mem_insert]

lemma Assignment.fromImDom {vars} {im : DBTuple (sorts vars)} :
    (fromIm im).domain = vars.toFinset := by
  unfold fromIm ; unfold domain ; split
  · aesop
  · aesop
  next x y dom' im =>
    rw [insert_keys, List.toFinset_cons, ←domain]
    congr
    apply Assignment.fromImDom

lemma Assignment.fromImIm {vars} (im : DBTuple (sorts vars)) (h : var ∈ vars) :
    ∃ val, (fromIm im).lookup var = some val ∧ ⟨_, val⟩ ∈ im.asSet := by
  unfold fromIm ; split
  · aesop
  next im =>
    simp at h
    subst h
    exists im
    simp only [sorts, HasSorts.sorts, DBTuple, FV.toAttr, lookup_singleton_eq, DBTuple.asSet,
      Finset.mem_singleton, and_self] at im ⊢
  next x y dom' im =>
    rw [List.mem_cons] at h
    apply Or.elim h
    · intro h1 ; subst h1 ; clear h
      -- All of these simp lemmas should be auto inserted
      simp [sorts, HasSorts.sorts, DBTuple, FV.toAttr, DBTuple.asSet] at im ⊢
    · intro h1 ; clear h
      have ⟨val, ihL, ihR⟩ := fromImIm im.2 h1
      simp at val
      by_cases heq : var = x
      · subst heq
        exists im.1
        -- All of these simp lemmas should be auto inserted
        simp [sorts, HasSorts.sorts, DBTuple, FV.toAttr, DBTuple.asSet] at im ⊢
      · exists val
        simp [heq, ihL]
        -- All of these simp lemmas should be auto inserted
        simp [sorts, HasSorts.sorts, DBTuple, FV.toAttr, DBTuple.asSet] at im ⊢
        apply Or.inr ihR

/-- Computes all possible database tuples having sorts `sorts`, sampled from a finite domain of elements. -/
def List.allTuples (dom : Finset (Σ s : DBSort, s.domain)) : (sorts : _) → Finset (DBTuple sorts)
  | [ ]     => { () }
  | [ s ]   => dom.biUnion
      (fun ⟨s', a⟩ =>
        if h : s = s' then
          { h ▸ a }
        else
          ∅
      )
  | s :: s₂ :: ss => dom.biUnion
      (fun ⟨s', a⟩ =>
        if h : s = s' then
          ((s₂ :: ss).allTuples dom).map
            ⟨fun tup => ⟨h ▸ a, tup⟩, by simp [Function.Injective]⟩
        else
          ∅
      )

/-- The tuple obtained by evaluating `η` on the variables `dom` is one of the tuples sampled
    from `im` exactly when `η` maps every variable of `dom` into `im`. -/
lemma Assignment.mem_allTuples_iff {η : Assignment} {im : Finset ((s : DBSort) × s.domain)} :
    ∀ dom : List ((s : DBSort) × FV s),
      (∀ x ∈ dom, (⟨x.1, η.eval x.2⟩ : (s : DBSort) × s.domain) ∈ im) ↔
        η.evalVars dom ∈ (sorts dom).allTuples im := by
  intro dom
  induction dom with
  | nil =>
      simp [List.allTuples, Assignment.evalVars, sorts, HasSorts.sorts]
  | cons x dom ih =>
    cases dom with
    | nil =>
      clear ih
      obtain ⟨s, x⟩ := x
      simp [List.allTuples, Assignment.evalVars, sorts, HasSorts.sorts, FV.toAttr]
      apply Iff.intro
      · intro hx
        simp [List.sorts] -- this should NOT be necessary
        apply Finset.mem_biUnion.mpr -- why exactly can't I just `simp`?
        exists ⟨s, η.eval x⟩
        apply And.intro hx
        split
        · apply Finset.mem_singleton.mpr -- why exactly can't I just `simp`?
          rfl
        · contradiction
      · simp [List.sorts] -- this should NOT be necessary
        intro hmem
        replace hmem := Finset.mem_biUnion.mp hmem
        obtain ⟨a, h, hmem⟩ := hmem
        split at hmem
        next heq =>
          subst heq
          convert h
          simp at hmem
          exact Finset.mem_singleton.mp hmem
        · contradiction
    | cons y dom =>
      obtain ⟨s, xv⟩ := x
      obtain ⟨s2, xv2⟩ := y
      simp [List.allTuples, List.sorts, Assignment.evalVars, sorts, HasSorts.sorts, FV.toAttr] at ih ⊢
      apply Iff.intro
      · intro ⟨hmem, h1, h2⟩
        apply Finset.mem_biUnion.mpr
        exists ⟨s, η.eval xv⟩
        apply And.intro hmem
        simp only [↓reduceDIte, Finset.mem_map_mk]
        apply ih.mp
        apply And.intro <;> assumption
      · intro hmem
        replace hmem := Finset.mem_biUnion.mp hmem
        obtain ⟨⟨s', x⟩, hmem, h⟩ := hmem
        split at h
        next heq =>
          simp at heq ; subst heq
          replace h := Finset.mem_map.mp h
          obtain ⟨a, hmem2, h⟩ := h
          simp at h
          obtain ⟨h1, h2⟩ := h ; subst h1 h2
          replace hmem2 := ih.mpr hmem2
          obtain ⟨h3, h4⟩ := hmem2
          exact ⟨hmem, h3, h4⟩
        · contradiction

lemma Assignment.image_incl_changeMe {η : Assignment} {dom : List ((s : DBSort) × FV s)}
  {im : Finset ((s : DBSort) × s.domain)}
  (h : dom.toFinset = η.domain) :
    (∀ x ∈ η.domain, ⟨_, η.eval x.2⟩ ∈ im) ↔
      η.evalVars dom ∈ (sorts dom).allTuples im := by
  rw [← mem_allTuples_iff dom, ← h]
  simp

lemma List.allTuplesSnd {s₁ s₂ ss} {tup : DBTuple (s₁ :: s₂ :: ss)}
  (h : tup ∈ (s₁ :: s₂ :: ss).allTuples dom) :
    tup.2 ∈ (s₂ :: ss).allTuples dom := by
  simp [allTuples] at h
  aesop

lemma List.allTuplesIncl {sorts} {tup : DBTuple sorts}
  (h : tup ∈ sorts.allTuples dom) :
    tup.asSet ⊆ dom := by
  unfold DBTuple.asSet
  split
  · aesop
  next s tup =>
    unfold allTuples at h
    aesop
  next s s₂ ss tup =>
    intro ⟨sx, x⟩ h
    simp at h
    apply Or.elim h
    · intro ⟨h1, h2⟩ ; subst h1 h2 ; clear h
      unfold allTuples at h
      aesop
    · intro h1 ; clear h
      exact allTuplesIncl (allTuplesSnd h) h1

def all_assignments_for (φ : Form) (D : Database) : Finset (AssignmentFor φ D) :=
  Multiset.toFinset <|
    (((sorts φ.fvList).allTuples (adom φ D)).val.map
      Assignment.fromIm).attach.map
    (fun η =>
      { eta  := η.1,
        hDom :=
          have ⟨tup, _, h⟩ := Multiset.mem_map.mp η.2
          h ▸ Form.fvListFinset ▸ Assignment.fromImDom
        hIm := by
          intro ⟨s, x⟩ h
          simp [←Form.fvListFinset] at h
          simp [Assignment.eval]
          have ⟨tup, h2, h3⟩ := Multiset.mem_map.mp η.2
          have ⟨val, h4, h5⟩ := Assignment.fromImIm tup h
          replace h4 := h3 ▸ h4 ; clear h3
          rw [h4] ; clear h4
          replace h2 := Finset.mem_val ▸ h2
          exact List.allTuplesIncl h2 h5
      }
    )

instance instFintypeAssF {φ D} : Fintype (AssignmentFor φ D) where
  elems := all_assignments_for φ D
  complete := by
    intro η
    simp [all_assignments_for]
    exists η.eta
    simp
    exists η.eta.evalVars φ.fvList
    apply And.intro
    · rw [←Assignment.image_incl_changeMe, η.hDom]
      · exact η.hIm
      · rw [η.hDom, Form.fvListFinset]
    · apply Assignment.factor
      rw [Form.fvListFinset]
      symm
      exact η.hDom

section Tests

private def testt : DBTuple [DBSort.integer, DBSort.string, DBSort.string] := ⟨1, "alex", "oltean"⟩
#eval Finset.val <|
  [.integer, .integer, .integer].allTuples
    { ⟨.integer, 0⟩,
      ⟨.string, "alex"⟩,
      ⟨.string, "oltean"⟩,
      ⟨.integer, 1⟩,
      ⟨.integer, 3⟩,
      ⟨.string, "john"⟩,
      ⟨.string, "frusciante"⟩
    }

private inductive TestRel where
  | student
  | teacher
deriving DecidableEq, Fintype

private local instance sc : Schema where
  Rel := TestRel
  attrs
    | .student => [⟨"id", .integer⟩, ⟨"name", .string⟩]
    | .teacher => [⟨"id", .integer⟩, ⟨"name", .string⟩, ⟨"discipline", .string⟩]

private def DB : @Database sc :=
  @Database.mk sc fun
    | TestRel.student => { (0, "Alice"), (1, "Vittorio"), (2, "Sergio"), (3, "Riccardo") }
    | TestRel.teacher => { (161, "Abiteboul", "Databases"), (162, "Hull", "Databases"), (163, "Vianu", "Databases") }

private def φ : Form := Form.not Form.bot

#eval Finset.val <|
  [.string, .integer, .string].allTuples
    (@adom sc (@φ sc) DB)

end Tests
