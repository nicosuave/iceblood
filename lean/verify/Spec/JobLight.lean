/- Written by lean/queries/joblight/spec.py from queries.sql. Don't edit it: check.sh compares. -/
import Relational.QueryOutput
import Relational.SQLNotation
import Generated.JobLight

namespace JobLight

inductive Table where
  | title | movieInfo | movieInfoIdx | castInfo | movieCompanies | movieKeyword
deriving DecidableEq, Fintype

instance : Schema where
  Rel := Table
  attrs
    | .title => [⟨"id", .integer⟩, ⟨"production_year", .integer⟩]
    | .movieInfo => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩, ⟨"info_type_id", .integer⟩]
    | .movieInfoIdx => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩, ⟨"info_type_id", .integer⟩]
    | .castInfo => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩]
    | .movieCompanies => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩]
    | .movieKeyword => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩]

abbrev title : Table := .title
abbrev movie_info : Table := .movieInfo
abbrev movie_info_idx : Table := .movieInfoIdx
abbrev cast_info : Table := .castInfo
abbrev movie_companies : Table := .movieCompanies
abbrev movie_keyword : Table := .movieKeyword

def database (titles : List S7) (infos : List S8) (ratings : List S8) (casts : List S7) (companies : List S7) (keywords : List S7) : Database where
  fact
    | .title => (titles.map fun x => ((x.movie.toInt, x.id.toInt) : DBTuple [.integer, .integer])).toFinset
    | .movieInfo => (infos.map fun x => ((x.movie.toInt, x.id.toInt, x.kind.toInt) : DBTuple [.integer, .integer, .integer])).toFinset
    | .movieInfoIdx => (ratings.map fun x => ((x.movie.toInt, x.id.toInt, x.kind.toInt) : DBTuple [.integer, .integer, .integer])).toFinset
    | .castInfo => (casts.map fun x => ((x.movie.toInt, x.id.toInt) : DBTuple [.integer, .integer])).toFinset
    | .movieCompanies => (companies.map fun x => ((x.movie.toInt, x.id.toInt) : DBTuple [.integer, .integer])).toFinset
    | .movieKeyword => (keywords.map fun x => ((x.movie.toInt, x.id.toInt) : DBTuple [.integer, .integer])).toFinset

def query30 : Query :=
  sql⟦ SELECT t.id, ci.id, mc.id
       FROM title t, cast_info ci, movie_companies mc
       WHERE t.id = mc.movie_id AND t.id = ci.movie_id AND t.production_year > 1990 ⟧

/-- A row of the program's result. -/
def row30 (r : S1) : DBTuple [.integer, .integer, .integer] := (r.a.toInt, r.b.toInt, r.c.toInt)

/-- The rows of the SQL query with duplicates: every combination of rows that meets the conditions. -/
def answer30 (titles : List S7) (casts : List S7) (companies : List S7) : List (DBTuple [.integer, .integer, .integer]) :=
  titles.flatMap fun t =>
  casts.flatMap fun ci =>
  (companies.filter fun mc => decide (t.movie.toInt = mc.movie.toInt ∧ t.movie.toInt = ci.movie.toInt ∧ t.id.toInt > 1990)).map fun mc =>
    (t.movie.toInt, ci.id.toInt, mc.id.toInt)

/-- If the inputs and the answer fit in memory, the program ends without a trap, returns exactly the rows of the answer, each as often
    as there, and as a set they are the query's output in LeanDB's semantics. -/
def Q30Correct : Prop :=
  ∀ titles infos ratings casts companies keywords, titles.length < 2^64 → casts.length < 2^64 → companies.length < 2^64 →
    (answer30 titles casts companies).length < 2^64 →
    ∃ out, q30.run titles casts companies = pure out ∧ (out.items.map row30).Perm (answer30 titles casts companies) ∧
      (out.items.map row30).toFinset = query30.output (database titles infos ratings casts companies keywords)

def query46 : Query :=
  sql⟦ SELECT t.id, mi.id, mi_idx.id, ci.id
       FROM title t, movie_info mi, movie_info_idx mi_idx, cast_info ci
       WHERE t.id = mi.movie_id AND t.id = mi_idx.movie_id AND t.id = ci.movie_id AND mi.info_type_id = 3 AND mi_idx.info_type_id = 101 AND t.production_year > 2008 AND t.production_year < 2014 ⟧

/-- A row of the program's result. -/
def row46 (r : S3) : DBTuple [.integer, .integer, .integer, .integer] := (r.a.toInt, r.b.toInt, r.c.toInt, r.d.toInt)

/-- The rows of the SQL query with duplicates: every combination of rows that meets the conditions. -/
def answer46 (titles : List S7) (infos : List S8) (ratings : List S8) (casts : List S7) : List (DBTuple [.integer, .integer, .integer, .integer]) :=
  titles.flatMap fun t =>
  infos.flatMap fun mi =>
  ratings.flatMap fun mi_idx =>
  (casts.filter fun ci => decide (t.movie.toInt = mi.movie.toInt ∧ t.movie.toInt = mi_idx.movie.toInt ∧ t.movie.toInt = ci.movie.toInt ∧ mi.kind.toInt = 3 ∧ mi_idx.kind.toInt = 101 ∧ t.id.toInt > 2008 ∧ t.id.toInt < 2014)).map fun ci =>
    (t.movie.toInt, mi.id.toInt, mi_idx.id.toInt, ci.id.toInt)

/-- If the inputs and the answer fit in memory, the program ends without a trap, returns exactly the rows of the answer, each as often
    as there, and as a set they are the query's output in LeanDB's semantics. -/
def Q46Correct : Prop :=
  ∀ titles infos ratings casts companies keywords, titles.length < 2^64 → infos.length < 2^64 → ratings.length < 2^64 → casts.length < 2^64 →
    (answer46 titles infos ratings casts).length < 2^64 →
    ∃ out, q46.run titles infos ratings casts = pure out ∧ (out.items.map row46).Perm (answer46 titles infos ratings casts) ∧
      (out.items.map row46).toFinset = query46.output (database titles infos ratings casts companies keywords)

def query61 : Query :=
  sql⟦ SELECT t.id, mi.id, mi_idx.id, ci.id, mk.id
       FROM title t, movie_info mi, movie_info_idx mi_idx, cast_info ci, movie_keyword mk
       WHERE t.id = mi.movie_id AND t.id = mi_idx.movie_id AND t.id = ci.movie_id AND t.id = mk.movie_id AND mi.info_type_id = 3 AND mi_idx.info_type_id = 100 ⟧

/-- A row of the program's result. -/
def row61 (r : S5) : DBTuple [.integer, .integer, .integer, .integer, .integer] := (r.a.toInt, r.b.toInt, r.c.toInt, r.d.toInt, r.e.toInt)

/-- The rows of the SQL query with duplicates: every combination of rows that meets the conditions. -/
def answer61 (titles : List S7) (infos : List S8) (ratings : List S8) (casts : List S7) (keywords : List S7) : List (DBTuple [.integer, .integer, .integer, .integer, .integer]) :=
  titles.flatMap fun t =>
  infos.flatMap fun mi =>
  ratings.flatMap fun mi_idx =>
  casts.flatMap fun ci =>
  (keywords.filter fun mk => decide (t.movie.toInt = mi.movie.toInt ∧ t.movie.toInt = mi_idx.movie.toInt ∧ t.movie.toInt = ci.movie.toInt ∧ t.movie.toInt = mk.movie.toInt ∧ mi.kind.toInt = 3 ∧ mi_idx.kind.toInt = 100)).map fun mk =>
    (t.movie.toInt, mi.id.toInt, mi_idx.id.toInt, ci.id.toInt, mk.id.toInt)

/-- If the inputs and the answer fit in memory, the program ends without a trap, returns exactly the rows of the answer, each as often
    as there, and as a set they are the query's output in LeanDB's semantics. -/
def Q61Correct : Prop :=
  ∀ titles infos ratings casts companies keywords, titles.length < 2^64 → infos.length < 2^64 → ratings.length < 2^64 → casts.length < 2^64 → keywords.length < 2^64 →
    (answer61 titles infos ratings casts keywords).length < 2^64 →
    ∃ out, q61.run titles infos ratings casts keywords = pure out ∧ (out.items.map row61).Perm (answer61 titles infos ratings casts keywords) ∧
      (out.items.map row61).toFinset = query61.output (database titles infos ratings casts companies keywords)

end JobLight
