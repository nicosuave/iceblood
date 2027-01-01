import Lean
import Relational.FOLNotation

open Lean Elab Term Meta

/-! # SQL notation

    `sql⟦ SELECT … FROM … WHERE … ⟧` unfolds a SQL query into a first-order `Query` term.
    The query

    ```
    sql⟦ SELECT c₁, …, cₖ FROM R₁ a₁, …, Rₙ aₙ WHERE e₁ AND … AND eₘ ⟧
    ```

    unfolds into the term that the first-order notation of `FOLNotation` gives for

    ```
    {{ (c₁: s₁, …, cₖ: sₖ) | R₁(a₁.x₁, …) ∧ … ∧ Rₙ(aₙ.x₁, …) ∧ e₁ ∧ … ∧ eₘ }}
    ```

    Differences from SQL:

    * A `Query` gives a set of tuples, so `SELECT` behaves as `SELECT DISTINCT`.
    * There are no `NULL` values.
    * There are no aggregates (`COUNT(*)`), no `OR`, no `<=`, `>=` or `<>`, and no subqueries.
-/

declare_syntax_cat sql_table
declare_syntax_cat sql_cols
declare_syntax_cat sql_term
declare_syntax_cat sql_cond

syntax ident (ppSpace ident)? : sql_table

syntax "*" : sql_cols
syntax ident,+ : sql_cols

syntax ident : sql_term
syntax str : sql_term
syntax num : sql_term
syntax "-" noWs num : sql_term
syntax "(" term ")" : sql_term

syntax sql_term " = " sql_term : sql_cond
syntax sql_term " < " sql_term : sql_cond
syntax sql_term " > " sql_term : sql_cond

syntax (name := sqlQuery)
  "sql⟦ " "SELECT " sql_cols " FROM " sql_table,+ (" WHERE " sepBy1(sql_cond, " AND "))? " ⟧" : term

namespace SQLNotation

/-- A table of the `FROM` clause, with the attributes of its relation. -/
structure Table where
  rel   : Ident
  qual  : Name
  attrs : Array (String × DBSort)

/-- Read a list of literal attributes from an expression of type `List Attribute`. -/
partial def attrsOfExpr (ref : Syntax) (e : Expr) : MetaM (Array (String × DBSort)) := do
  let e ← whnf e
  match_expr e with
  | List.nil _ => return #[]
  | List.cons _ a rest =>
    let a ← whnf a
    let_expr Attribute.mk n s := a
      | throwErrorAt ref "cannot read the attribute{indentExpr a}"
    let .lit (.strVal attr) ← whnf n
      | throwErrorAt ref "the attribute name is not a string literal:{indentExpr n}"
    let s ← whnf s
    let sort ← match_expr s with
      | DBSort.integer => pure DBSort.integer
      | DBSort.string  => pure DBSort.string
      | _ => throwErrorAt ref "cannot read the sort{indentExpr s}"
    return #[(attr, sort)] ++ (← attrsOfExpr ref rest)
  | _ => throwErrorAt ref "cannot read the attribute list{indentExpr e}"

def elabTable : TSyntax `sql_table → TermElabM Table
  | `(sql_table| $rel:ident $[$qual?:ident]?) => do
    let e ← elabTerm (← `(Schema.attrs $rel)) none
    synthesizeSyntheticMVarsNoPostponing
    let attrs ← attrsOfExpr rel (← instantiateMVars e)
    if attrs.isEmpty then
      throwErrorAt rel "the relation '{rel}' has no attributes"
    let qual := (qual?.getD rel).getId.eraseMacroScopes
    return { rel, qual, attrs }
  | stx => throwErrorAt stx "unsupported table"

def sortTerm : DBSort → Term
  | .integer => mkCIdent ``DBSort.integer
  | .string  => mkCIdent ``DBSort.string

/-- The name of the first-order variable of the attribute `attr` of the table `t`. -/
def Table.varName (t : Table) (attr : String) : String :=
  (Name.str t.qual attr).toString

/-- The term `TermL.fvar x` at the given sort. -/
def varTerm (x : String) (sort : DBSort) : MacroM Term :=
  `(@TermL.fvar $(sortTerm sort) $(quote x))

/-- Find the table and the sort of a column, and give the name of its first-order variable.
    The result is `none` if the name is not a column but a Lean term of the outer scope. -/
def resolveColumn? (tables : Array Table) (col : Ident) : TermElabM (Option (String × DBSort)) := do
  let isParam : TermElabM Bool := return (← resolveId? col (withInfo := false)).isSome
  match col.getId.eraseMacroScopes with
  | .str .anonymous attr =>
    match tables.filter (·.attrs.any (·.1 == attr)) with
    | #[t] =>
      let some (_, sort) := t.attrs.find? (·.1 == attr) | unreachable!
      return some (t.varName attr, sort)
    | #[] =>
      if ← isParam then return none
      throwErrorAt col "unknown column or parameter '{attr}'"
    | ts => throwErrorAt col "ambiguous column '{attr}': it is in the tables {ts.map (·.qual)}"
  | .str qual attr =>
    let some t := tables.find? (·.qual == qual)
      | if ← isParam then return none
        throwErrorAt col "unknown table '{qual}'"
    let some (_, sort) := t.attrs.find? (·.1 == attr)
      | throwErrorAt col "the table '{qual}' has no column '{attr}'"
    return some (t.varName attr, sort)
  | _ => throwErrorAt col "unsupported column"

/-- An operand of a comparison. -/
inductive Operand where
  /-- A column or a literal: a first-order term of a known sort. -/
  | known (term : Term) (sort : DBSort)
  /-- A Lean term of the outer scope. Its sort comes from the comparison. -/
  | param (value : Term)

def Operand.sort? : Operand → Option DBSort
  | .known _ sort => some sort
  | .param _      => none

/-- The first-order term of an operand that the comparison uses at the given sort. -/
def Operand.term (sort : DBSort) : Operand → MacroM Term
  | .known term _ => pure term
  | .param value  => `(@TermL.const $(sortTerm sort) $value)

def elabOperand (tables : Array Table) : TSyntax `sql_term → TermElabM Operand
  | `(sql_term| $col:ident) => do
    let some (x, sort) ← resolveColumn? tables col | return .param col
    return .known (← liftMacroM <| varTerm x sort) sort
  | `(sql_term| $s:str)  => return .known (← `(@TermL.const DBSort.string $s)) .string
  | `(sql_term| $n:num)  => return .known (← `(@TermL.const DBSort.integer $n)) .integer
  | `(sql_term| -$n:num) => return .known (← `(@TermL.const DBSort.integer (-$n))) .integer
  | `(sql_term| ($t:term)) => return .param t
  | stx => throwErrorAt stx "unsupported operand"

def elabCond (tables : Array Table) : TSyntax `sql_cond → TermElabM Term
  | `(sql_cond| $l:sql_term = $r:sql_term) => do
    let l' ← elabOperand tables l
    let r' ← elabOperand tables r
    let sort ← match l'.sort?, r'.sort? with
      | none, none => throwErrorAt r "one side of '=' must be a column or a literal"
      | some sl, some sr =>
        unless sl == sr do throwErrorAt r "the two sides of '=' have different sorts"
        pure sl
      | some sort, none | none, some sort => pure sort
    liftMacroM do `(Form.equal $(← l'.term sort) $(← r'.term sort))
  | `(sql_cond| $l:sql_term < $r:sql_term) => do
    `(Form.lt $(← integer l) $(← integer r))
  | `(sql_cond| $l:sql_term > $r:sql_term) => do
    `(Form.lt $(← integer r) $(← integer l))
  | stx => throwErrorAt stx "unsupported condition"
where
  integer (t : TSyntax `sql_term) : TermElabM Term := do
    let t' ← elabOperand tables t
    unless t'.sort?.getD .integer == .integer do
      throwErrorAt t "'<' and '>' compare integers only"
    liftMacroM <| t'.term .integer

/-- The relational atom `R(a.x₁, …, a.xₙ)` of a table `R a`. -/
def Table.atom (t : Table) : MacroM Term := do
  let args ← t.attrs.mapM fun (attr, sort) => varTerm (t.varName attr) sort
  let args ← args.pop.foldrM (fun arg acc => `(TermL.cons $arg $acc)) args.back!
  `(Form.rel $(t.rel) $args)

@[term_elab sqlQuery] def elabSQL : TermElab := fun stx expectedType? => do
  match stx with
  | `(sql⟦ SELECT $cols FROM $tables,* $[WHERE $conds AND*]? ⟧) =>
    let tables ← tables.getElems.mapM elabTable
    for h : i in [0:tables.size] do
      if (tables.extract 0 i).any (·.qual == tables[i].qual) then
        throwErrorAt tables[i].rel "the table name '{tables[i].qual}' occurs twice"
    let vars ← match cols with
      | `(sql_cols| *) =>
        pure <| tables.flatMap fun t => t.attrs.map fun (attr, sort) => (t.varName attr, sort)
      | `(sql_cols| $cols:ident,*) =>
        cols.getElems.mapM fun col => do
          let some var ← resolveColumn? tables col | throwErrorAt col "'{col}' is not a column"
          pure var
      | _ => throwUnsupportedSyntax
    let vars ← vars.mapM fun (x, sort) => `(⟨$(sortTerm sort), $(quote x)⟩)
    let atoms ← tables.mapM fun t => liftMacroM t.atom
    let conds ← match conds with
      | some conds => conds.getElems.mapM (elabCond tables)
      | none => pure #[]
    let atoms := atoms ++ conds
    let form ← atoms.pop.foldrM (fun f acc => `(Form.and $f $acc)) atoms.back!
    -- Each output variable is a column of a table of the `FROM` clause, so `vars_bound`
    -- holds. `decide` rejects a goal with free variables, and a parameter is a free variable.
    -- The proof reduces the decision procedure instead. The reduction does not read the
    -- constants of the query.
    let query ← `(Query.mk (form := $form) (vars := [$vars,*]) (vars_bound := of_decide_eq_true rfl))
    withMacroExpansion stx query <| elabTerm query expectedType?
  | _ => throwUnsupportedSyntax

end SQLNotation

/-! # Tests for the SQL notation -/

namespace SQLNotation.Tests

/-- A part of the IMDB schema that the JOB-light queries use. -/
inductive JobRel where
  | title
  | movieCompanies
  | movieInfoIdx
deriving DecidableEq, Fintype

local instance : Schema where
  Rel := JobRel
  attrs
    | .title =>
      [ ⟨"id", .integer⟩,
        ⟨"title", .string⟩,
        ⟨"kind_id", .integer⟩,
        ⟨"production_year", .integer⟩ ]
    | .movieCompanies =>
      [ ⟨"id", .integer⟩,
        ⟨"movie_id", .integer⟩,
        ⟨"company_id", .integer⟩,
        ⟨"company_type_id", .integer⟩,
        ⟨"note", .string⟩ ]
    | .movieInfoIdx =>
      [ ⟨"id", .integer⟩,
        ⟨"movie_id", .integer⟩,
        ⟨"info_type_id", .integer⟩,
        ⟨"info", .string⟩ ]

abbrev title : JobRel := .title
abbrev movie_companies : JobRel := .movieCompanies
abbrev movie_info_idx : JobRel := .movieInfoIdx

/-- JOB-light query 2, without the aggregate. -/
def job2 : Query :=
  sql⟦ SELECT mc.id, t.id, mi_idx.id
       FROM movie_companies mc, title t, movie_info_idx mi_idx
       WHERE t.id=mc.movie_id AND t.id=mi_idx.movie_id AND mi_idx.info_type_id=113
         AND mc.company_type_id=2 AND t.production_year>2005 AND t.production_year<2010 ⟧

/-- The SQL notation unfolds into this first-order query. -/
example : job2 =
    {{ (mc.id: int, t.id: int, mi_idx.id: int) |
        movie_companies(mc.id, mc.movie_id, mc.company_id, mc.company_type_id, mc.note) ∧
        title(t.id, t.title, t.kind_id, t.production_year) ∧
        movie_info_idx(mi_idx.id, mi_idx.movie_id, mi_idx.info_type_id, mi_idx.info) ∧
        t.id: int = mc.movie_id ∧
        t.id: int = mi_idx.movie_id ∧
        mi_idx.info_type_id: int = 113 ∧
        mc.company_type_id: int = 2 ∧
        t.production_year > 2005 ∧
        t.production_year < 2010 }} := rfl

/--
info: def SQLNotation.Tests.job2 : Query :=
{
  form :=
    (Form.rel movie_companies
          ((TermL.fvar "mc.id").cons
            ((TermL.fvar "mc.movie_id").cons
              ((TermL.fvar "mc.company_id").cons ((TermL.fvar "mc.company_type_id").cons (TermL.fvar "mc.note")))))).and
      ((Form.rel title
            ((TermL.fvar "t.id").cons
              ((TermL.fvar "t.title").cons ((TermL.fvar "t.kind_id").cons (TermL.fvar "t.production_year"))))).and
        ((Form.rel movie_info_idx
              ((TermL.fvar "mi_idx.id").cons
                ((TermL.fvar "mi_idx.movie_id").cons
                  ((TermL.fvar "mi_idx.info_type_id").cons (TermL.fvar "mi_idx.info"))))).and
          ((Form.equal (TermL.fvar "t.id") (TermL.fvar "mc.movie_id")).and
            ((Form.equal (TermL.fvar "t.id") (TermL.fvar "mi_idx.movie_id")).and
              ((Form.equal (TermL.fvar "mi_idx.info_type_id") (TermL.const 113)).and
                ((Form.equal (TermL.fvar "mc.company_type_id") (TermL.const 2)).and
                  ((Form.lt (TermL.const 2005) (TermL.fvar "t.production_year")).and
                    (Form.lt (TermL.fvar "t.production_year") (TermL.const 2010))))))))),
  vars := [⟨DBSort.integer, "mc.id"⟩, ⟨DBSort.integer, "t.id"⟩, ⟨DBSort.integer, "mi_idx.id"⟩],
  vars_bound := job2._proof_1 }
-/
#guard_msgs in
#print job2

/-! A table without an alias, a column without a table, and a string constant. -/
example :
    sql⟦ SELECT kind_id, title.id FROM title WHERE title = "Brazil" AND -1 < kind_id ⟧ =
    {{ (title.kind_id: int, title.id: int) |
        title(title.id, title.title, title.kind_id, title.production_year) ∧
        title.title: string = "Brazil" ∧
        -1 < title.kind_id }} := rfl

/-! `SELECT *` gives all the columns, and the `WHERE` clause is optional. -/
example :
    sql⟦ SELECT * FROM title t, movie_info_idx mi ⟧ =
    {{ (t.id: int, t.title: string, t.kind_id: int, t.production_year: int,
        mi.id: int, mi.movie_id: int, mi.info_type_id: int, mi.info: string) |
        title(t.id, t.title, t.kind_id, t.production_year) ∧
        movie_info_idx(mi.id, mi.movie_id, mi.info_type_id, mi.info) }} := rfl

/-! A self-join uses the same relation with two aliases. -/
example :
    sql⟦ SELECT t1.id, t2.id FROM title t1, title t2 WHERE t1.title = t2.title ⟧ =
    {{ (t1.id: int, t2.id: int) |
        title(t1.id, t1.title, t1.kind_id, t1.production_year) ∧
        title(t2.id, t2.title, t2.kind_id, t2.production_year) ∧
        t1.title: string = t2.title }} := rfl

/-! Parameters: names and terms of the scope around the query become constants. -/

/-- JOB-light query 1, generic in its two constants as `joblight::q1::query`. -/
def job1 (MI_IDX_INFO_TYPE_ID MC_COMPANY_TYPE_ID : ℤ) : Query :=
  sql⟦ SELECT mc.id, t.id, mi_idx.id
       FROM movie_companies mc, title t, movie_info_idx mi_idx
       WHERE t.id=mc.movie_id AND t.id=mi_idx.movie_id
         AND mi_idx.info_type_id=MI_IDX_INFO_TYPE_ID AND mc.company_type_id=MC_COMPANY_TYPE_ID ⟧

example : job1 113 2 =
    {{ (mc.id: int, t.id: int, mi_idx.id: int) |
        movie_companies(mc.id, mc.movie_id, mc.company_id, mc.company_type_id, mc.note) ∧
        title(t.id, t.title, t.kind_id, t.production_year) ∧
        movie_info_idx(mi_idx.id, mi_idx.movie_id, mi_idx.info_type_id, mi_idx.info) ∧
        t.id: int = mc.movie_id ∧
        t.id: int = mi_idx.movie_id ∧
        mi_idx.info_type_id: int = 113 ∧
        mc.company_type_id: int = 2 }} := rfl

/-! A parameter becomes a constant of the formula. -/
example (a : ℤ) :
    sql⟦ SELECT t.id FROM title t WHERE t.kind_id = a ⟧.form =
    .and
      (.rel title
        (.cons (.fvar "t.id")
          (.cons (.fvar "t.title") (.cons (.fvar "t.kind_id") (.fvar "t.production_year")))))
      (.equal (.fvar "t.kind_id") (.const (s := .integer) a)) := rfl

/-! A term in parentheses, a string parameter, and a parameter on each side of `<`. -/
def recent (YEAR : ℤ) (nm : String) : Query :=
  sql⟦ SELECT t.id FROM title t
       WHERE t.title = nm AND (YEAR - 10) < t.production_year AND t.production_year < YEAR ⟧

example : recent 2000 "Brazil" =
    {{ (t.id: int) |
        title(t.id, t.title, t.kind_id, t.production_year) ∧
        t.title: string = "Brazil" ∧
        1990 < t.production_year ∧
        t.production_year < 2000 }} := rfl

/-! A column hides a variable of the same name. -/
set_option linter.unusedVariables false in
example (kind_id : ℤ) :
    sql⟦ SELECT t.id FROM title t WHERE kind_id = 1 ⟧ =
    {{ (t.id: int) | title(t.id, t.title, t.kind_id, t.production_year) ∧ t.kind_id: int = 1 }} :=
  rfl

/-- error: unknown column or parameter 'YEAR' -/
#guard_msgs in
example : Query := sql⟦ SELECT t.id FROM title t WHERE t.production_year = YEAR ⟧

/-- error: one side of '=' must be a column or a literal -/
#guard_msgs in
example (a b : ℤ) : Query := sql⟦ SELECT t.id FROM title t WHERE a = b ⟧

/-- error: 'YEAR' is not a column -/
#guard_msgs in
example (YEAR : ℤ) : Query := sql⟦ SELECT YEAR FROM title t ⟧

/-- error: ambiguous column 'id': it is in the tables [t, mc] -/
#guard_msgs in
example : Query := sql⟦ SELECT id FROM title t, movie_companies mc ⟧

/-- error: the table 't' has no column 'note' -/
#guard_msgs in
example : Query := sql⟦ SELECT t.note FROM title t ⟧

/-- error: unknown table 'mc' -/
#guard_msgs in
example : Query := sql⟦ SELECT t.id FROM title t WHERE mc.movie_id = t.id ⟧

/-- error: the table name 't' occurs twice -/
#guard_msgs in
example : Query := sql⟦ SELECT t.id FROM title t, movie_companies t ⟧

/-- error: the two sides of '=' have different sorts -/
#guard_msgs in
example : Query := sql⟦ SELECT t.id FROM title t WHERE t.title = 1994 ⟧

/-- error: '<' and '>' compare integers only -/
#guard_msgs in
example : Query := sql⟦ SELECT t.id FROM title t WHERE t.title < "M" ⟧

end SQLNotation.Tests
