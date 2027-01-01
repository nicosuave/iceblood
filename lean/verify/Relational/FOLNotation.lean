import Lean
import Relational.FOLSyntax
import Relational.FOLSemantics

open Lean Macro

/-! # Macros for First-Order Logic -/

declare_syntax_cat sort
declare_syntax_cat typed_var
declare_syntax_cat fol_term
declare_syntax_cat termL
declare_syntax_cat FOL

syntax "int" : sort
syntax "string" : sort
syntax ident (" : " sort)? : typed_var

partial def sort_macro : Syntax → MacroM Term
  | `(sort| int)    =>  `(term| DBSort.integer)
  | `(sort| string) =>  `(term| DBSort.string)
  | _ =>  throwUnsupported

partial def var_macro : Syntax → MacroM Term
  | `(typed_var| $x:ident) => do
      `(term| TermL.fvar $(quote x.getId.toString))
  | `(typed_var| $x:ident : $sort) => do
      `(term| @TermL.fvar $(←sort_macro sort) $(quote x.getId.toString))
  | _ =>  throwUnsupported

syntax str : fol_term
syntax num : fol_term
syntax "-" noWs num : fol_term
syntax typed_var : fol_term
/-- A constant that is a Lean term of the outer scope, such as `(n)` for a variable `n : ℤ`. -/
syntax (name := folParam) "(" term ")" : fol_term

partial def fol_term_macro : Syntax → MacroM Term
  | `(fol_term| $x:str) =>
      `(term| TermL.const $x)
  | `(fol_term| $x:num) =>
      `(term| TermL.const $x)
  | `(fol_term| -$x:num) =>
      `(term| TermL.const (-$x))
  | `(fol_term| $x:typed_var) =>
      var_macro x
  | `(fol_term| ($t:term)) =>
      `(term| TermL.const $t)
  | _ =>  throwUnsupported

syntax "( " fol_term,+ " )" : termL
partial def termL_macro : Syntax → MacroM Term
  | `(termL| ($x)) => fol_term_macro x
  | `(termL| ($x, $xs,*)) => do
      let t ← fol_term_macro x
      let ts ← termL_macro (← `(termL| ($xs,*)))
      `(term| TermL.cons $t $ts )
  | _ =>  throwUnsupported

macro "trm⟦ " t:termL "⟧" : term => do `($(⟨← termL_macro t⟩))

syntax ident termL  : FOL
syntax fol_term " = " fol_term  : FOL
syntax fol_term " < " fol_term  : FOL
syntax fol_term " > " fol_term  : FOL
syntax FOL " ∧ " FOL  : FOL

partial def form_macro : Syntax → MacroM Term
  | `(FOL| $R:ident $ts:termL) => do
      let args ← termL_macro ts
      `(term| Form.rel $R $args)
  | `(FOL| $t1:fol_term = $t2) => do
      `(term| Form.equal
          $(← fol_term_macro t1)
          $(← fol_term_macro t2))
  | `(FOL| $t1:fol_term < $t2) => do
      `(term| Form.lt
          $(← fol_term_macro t1)
          $(← fol_term_macro t2))
  | `(FOL| $t1:fol_term > $t2) => do
      `(term| Form.lt
          $(← fol_term_macro t2)
          $(← fol_term_macro t1))
  | `(FOL| $f1 ∧ $f2) => do
      `(term| Form.and
          $(← form_macro f1)
          $(← form_macro f2))
  | _ => throwUnsupported

macro "fol⟦ " f:FOL " ⟧" : term => do `(term| $(← form_macro f))

/-! # Macros for First-Order Queries -/

partial def var_name_macro : Syntax → MacroM Term
  | `(typed_var| $x:ident) => do
      `(term| $(quote x.getId.toString))
  | `(typed_var| $x:ident : $_) => do
      `(term| $(quote x.getId.toString))
  | _ =>  throwUnsupported

partial def var_sort_macro : Syntax → MacroM Term
  | `(typed_var| $_:ident : $sort) => sort_macro sort
  | `(typed_var| $_:ident) => do sort_macro (← `(sort| int))
  | _ =>  throwUnsupported

declare_syntax_cat var_list
syntax "(" typed_var,* ")" : var_list
partial def var_list_macro : Syntax → MacroM Term
  | `(var_list| ($[$xs],*)) => do
      let vars ← xs.mapM (fun x => do `(term| ⟨$(←var_sort_macro x), $(←var_name_macro x)⟩))
      `([$vars,*])
  | _ => throwUnsupported

macro "{{" vars:var_list " | " q:FOL "}}" : term => do
  -- `decide` rejects a goal with free variables, so a query with a Lean term as a constant
  -- proves `vars_bound` by reduction of the decision procedure. The reduction does not read
  -- the constants.
  if (q.raw.find? (·.isOfKind ``folParam)).isSome then
    `(Query.mk (vars := $(←var_list_macro vars)) (form := $(←form_macro q))
        (vars_bound := of_decide_eq_true rfl))
  else
    `(Query.mk (vars := $(←var_list_macro vars)) (form := $(←form_macro q)) )

#check of_decide_eq_true

section Tests

/-! # Tests for macros -/

inductive ImdbRel where
  | castInfo
  | title
deriving DecidableEq, Fintype

local instance : Schema where
  Rel := ImdbRel
  attrs
    | .castInfo =>
      [ ⟨"id", .integer⟩,
        ⟨"person_id", .integer⟩,
        ⟨"movie_id", .integer⟩,
        ⟨"person_role_id", .integer⟩,
        ⟨"note", .string⟩,
        ⟨"nr_order", .integer⟩,
        ⟨"role_id", .integer⟩ ]
    | .title =>
      [ ⟨"id", .integer⟩,
        ⟨"title", .string⟩,
        ⟨"imdb_index", .string⟩,
        ⟨"kind_id", .integer⟩,
        ⟨"production_year", .integer⟩,
        ⟨"imdb_id", .integer⟩,
        ⟨"phonetic_code", .string⟩,
        ⟨"episode_of_id", .integer⟩,
        ⟨"season_nr", .integer⟩,
        ⟨"episode_nr", .integer⟩,
        ⟨"series_years", .string⟩,
        ⟨"md5sum", .string⟩ ]

abbrev CastInfo : ImdbRel := .castInfo
abbrev Title : ImdbRel := .title

/--
info: (Form.equal (TermL.const 2) (TermL.const (-6))).and (Form.equal (TermL.fvar "x") (TermL.fvar "y")) : Form
-/
#guard_msgs in
#check fol⟦ 2 = -6 ∧ x = y ⟧

/--
info: Form.rel CastInfo
  ((TermL.const 1).cons
    ((TermL.const (-2)).cons
      ((TermL.const 16).cons
        ((TermL.const 4).cons ((TermL.const "test").cons ((TermL.fvar "x").cons (TermL.fvar "y"))))))) : Form
-/
#guard_msgs in
#check fol⟦ CastInfo(1, -2, 16, 4, "test", x, y ) ⟧

/--
error: Application type mismatch: The argument
  "4"
has type
  String
but is expected to have type
  DBSort.integer.domain
in the application
  TermL.const "4"
---
info: Form.rel CastInfo
  ((TermL.const 1).cons
    ((TermL.const (-2)).cons
      ((TermL.const 16).cons
        ((TermL.const sorry).cons ((TermL.const "test").cons ((TermL.fvar "x").cons (TermL.fvar "y"))))))) : Form
-/
#guard_msgs in
#check fol⟦ CastInfo(1, -2, 16, "4", "test", x, y ) ⟧

/--
info: Form.rel CastInfo
  ((TermL.fvar "x1").cons
    ((TermL.fvar "x2").cons
      ((TermL.fvar "x3").cons
        ((TermL.fvar "x4").cons ((TermL.fvar "y").cons ((TermL.fvar "x1").cons (TermL.fvar "x2"))))))) : Form
-/
#guard_msgs in
#check fol⟦ CastInfo(x1, x2, x3, x4, y, x1, x2 ) ⟧

#guard_msgs in
def q1 : Query := {{ () | t.id: int = ci.movie_id }}

/--
info: def q1 : Query :=
{ form := Form.equal (TermL.fvar "t.id") (TermL.fvar "ci.movie_id"), vars := [], vars_bound := q1._proof_1 }
-/
#guard_msgs in
#print q1

/--
error: could not synthesize default value for parameter 'vars_bound' using tactics
---
error: Expected type must not contain metavariables
  [].toFinset ⊆ (Form.equal (TermL.fvar "t.id") (TermL.fvar "ci.movie_id")).atomVars
-/
#guard_msgs in
def q2 : Query := {{ () | t.id = ci.movie_id }}

#guard_msgs in
def q3 : Query :=
  {{ (t.imdb_id, ci.person_id, t.imdb_id) |
      CastInfo(ci.id,
        ci.person_id, ci.movie_id, ci.person_role_id,
        ci.note, ci.nr_order, ci.role_id) ∧
      Title(t.id,
           t.title, t.imdb_index, t.kind_id,
           t.production_year, t.imdb_id, t.phonetic_code,
           t.episode_of_id, t.season_nr, t.episode_nr,
           t.series_years, t.md5sum) ∧
      t.id = ci.movie_id: int }}

/--
info: def q3 : Query :=
{
  form :=
    (Form.rel CastInfo
          ((TermL.fvar "ci.id").cons
            ((TermL.fvar "ci.person_id").cons
              ((TermL.fvar "ci.movie_id").cons
                ((TermL.fvar "ci.person_role_id").cons
                  ((TermL.fvar "ci.note").cons ((TermL.fvar "ci.nr_order").cons (TermL.fvar "ci.role_id")))))))).and
      ((Form.rel Title
            ((TermL.fvar "t.id").cons
              ((TermL.fvar "t.title").cons
                ((TermL.fvar "t.imdb_index").cons
                  ((TermL.fvar "t.kind_id").cons
                    ((TermL.fvar "t.production_year").cons
                      ((TermL.fvar "t.imdb_id").cons
                        ((TermL.fvar "t.phonetic_code").cons
                          ((TermL.fvar "t.episode_of_id").cons
                            ((TermL.fvar "t.season_nr").cons
                              ((TermL.fvar "t.episode_nr").cons
                                ((TermL.fvar "t.series_years").cons (TermL.fvar "t.md5sum"))))))))))))).and
        (Form.equal (TermL.fvar "t.id") (TermL.fvar "ci.movie_id"))),
  vars := [⟨DBSort.integer, "t.imdb_id"⟩, ⟨DBSort.integer, "ci.person_id"⟩, ⟨DBSort.integer, "t.imdb_id"⟩],
  vars_bound := q3._proof_1 }
-/
#guard_msgs in
#print q3

#guard_msgs in
def q4 : Query :=
  {{ (t.imdb_id, ci.person_id, t.imdb_id) |
      CastInfo(ci.id,
        ci.person_id, ci.movie_id, ci.person_role_id,
        ci.note, ci.nr_order, ci.role_id) ∧
      Title(t.id,
           t.title, t.imdb_index, t.kind_id,
           t.production_year, t.imdb_id, t.phonetic_code,
           t.episode_of_id, t.season_nr, t.episode_nr,
           t.series_years, t.md5sum) ∧
      t.id = ci.movie_id: int }}

/--
info: def q4 : Query :=
{
  form :=
    (Form.rel CastInfo
          ((TermL.fvar "ci.id").cons
            ((TermL.fvar "ci.person_id").cons
              ((TermL.fvar "ci.movie_id").cons
                ((TermL.fvar "ci.person_role_id").cons
                  ((TermL.fvar "ci.note").cons ((TermL.fvar "ci.nr_order").cons (TermL.fvar "ci.role_id")))))))).and
      ((Form.rel Title
            ((TermL.fvar "t.id").cons
              ((TermL.fvar "t.title").cons
                ((TermL.fvar "t.imdb_index").cons
                  ((TermL.fvar "t.kind_id").cons
                    ((TermL.fvar "t.production_year").cons
                      ((TermL.fvar "t.imdb_id").cons
                        ((TermL.fvar "t.phonetic_code").cons
                          ((TermL.fvar "t.episode_of_id").cons
                            ((TermL.fvar "t.season_nr").cons
                              ((TermL.fvar "t.episode_nr").cons
                                ((TermL.fvar "t.series_years").cons (TermL.fvar "t.md5sum"))))))))))))).and
        (Form.equal (TermL.fvar "t.id") (TermL.fvar "ci.movie_id"))),
  vars := [⟨DBSort.integer, "t.imdb_id"⟩, ⟨DBSort.integer, "ci.person_id"⟩, ⟨DBSort.integer, "t.imdb_id"⟩],
  vars_bound := q3._proof_1 }
-/
#guard_msgs in
#print q4

end Tests

section Tests2

inductive UniRel where
  | student
  | teacher
deriving DecidableEq, Fintype

local instance sc : Schema where
  Rel := UniRel
  attrs
    | .student => [⟨"id", .integer⟩, ⟨"name", .string⟩]
    | .teacher => [⟨"id", .integer⟩, ⟨"name", .string⟩, ⟨"discipline", .string⟩]

abbrev Student : UniRel := .student
abbrev Teacher : UniRel := .teacher

def DB : Database where
  fact
    | UniRel.student => { (0, "Alice"), (1, "Vittorio"), (2, "Sergio"), (3, "Riccardo"), (4, "Alice") }
    | UniRel.teacher => { (161, "Sergio", "Databases"), (162, "Hull", "Databases"), (163, "Vianu", "Databases") }

def q : Query :=
  {{ (nm: string) | Student(id, nm)}}

#eval q.output DB

def q' : Query :=
  {{ (nm: string, nm: string, id: int) | Student(id, nm)}}

#eval q'.output DB

def q'' : Query :=
  {{ (nm: string, discipline: string) | Student(id, nm) ∧ Teacher(id, nm, discipline)}}

--#eval q''.output DB

end Tests2
