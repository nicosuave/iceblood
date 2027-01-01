import Relational.QueryOutput
import Relational.SQLNotation
import Spec.Q30
import Spec.Q46
import Spec.Q61

/- The JOB-light queries as SQL, in LeanDB's notation, and how Blood's arrays stand for the tables. LeanDB's outputs are sets; that each row
   comes as often as it should is what `Q30Correct`, `Q46Correct` and `Q61Correct` add. -/
namespace JobLight

inductive Table where
  | title | movieInfo | movieInfoIdx | castInfo | movieCompanies | movieKeyword
deriving DecidableEq, Fintype

instance : Schema where
  Rel := Table
  attrs
    | .title => [⟨"id", .integer⟩, ⟨"production_year", .integer⟩]
    | .movieInfo | .movieInfoIdx => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩, ⟨"info_type_id", .integer⟩]
    | .castInfo | .movieCompanies | .movieKeyword => [⟨"movie_id", .integer⟩, ⟨"id", .integer⟩]

abbrev title : Table := .title
abbrev movie_info : Table := .movieInfo
abbrev movie_info_idx : Table := .movieInfoIdx
abbrev cast_info : Table := .castInfo
abbrev movie_companies : Table := .movieCompanies
abbrev movie_keyword : Table := .movieKeyword

def query30 : Query :=
  sql⟦ SELECT t.id, ci.id, mc.id FROM title t, cast_info ci, movie_companies mc
       WHERE t.id = mc.movie_id AND t.id = ci.movie_id AND t.production_year > 1990 ⟧

def query46 : Query :=
  sql⟦ SELECT t.id, mi.id, mi_idx.id, ci.id FROM title t, movie_info mi, movie_info_idx mi_idx, cast_info ci
       WHERE t.id = mi.movie_id AND t.id = mi_idx.movie_id AND t.id = ci.movie_id AND mi.info_type_id = 3
         AND mi_idx.info_type_id = 101 AND t.production_year > 2008 AND t.production_year < 2014 ⟧

def query61 : Query :=
  sql⟦ SELECT t.id, mi.id, mi_idx.id, ci.id, mk.id
       FROM title t, movie_info mi, movie_info_idx mi_idx, cast_info ci, movie_keyword mk
       WHERE t.id = mi.movie_id AND t.id = mi_idx.movie_id AND t.id = ci.movie_id AND t.id = mk.movie_id
         AND mi.info_type_id = 3 AND mi_idx.info_type_id = 100 ⟧

def pairRow (x : S7) : DBTuple [.integer, .integer] := (x.movie.toInt, x.id.toInt)
def infoRow (x : S8) : DBTuple [.integer, .integer, .integer] := (x.movie.toInt, x.id.toInt, x.kind.toInt)
def row30 (r : S1) : DBTuple [.integer, .integer, .integer] := (r.a.toInt, r.b.toInt, r.c.toInt)
def row46 (r : S3) : DBTuple [.integer, .integer, .integer, .integer] := (r.a.toInt, r.b.toInt, r.c.toInt, r.d.toInt)
def row61 (r : S5) : DBTuple [.integer, .integer, .integer, .integer, .integer] := (r.a.toInt, r.b.toInt, r.c.toInt, r.d.toInt, r.e.toInt)

def database (titles : List S7) (infos ratings : List S8) (casts companies keywords : List S7) : Database where
  fact
    | .title => (titles.map pairRow).toFinset
    | .movieInfo => (infos.map infoRow).toFinset
    | .movieInfoIdx => (ratings.map infoRow).toFinset
    | .castInfo => (casts.map pairRow).toFinset
    | .movieCompanies => (companies.map pairRow).toFinset
    | .movieKeyword => (keywords.map pairRow).toFinset

/-- The programs end without a trap, and their rows are the queries' outputs, whatever the tables that a query doesn't name hold. -/
def Q30Sql : Prop :=
  ∀ titles infos ratings casts companies keywords, titles.length < 2^64 → casts.length < 2^64 → companies.length < 2^32 →
    kept titles companies < 2^32 → (answer30 titles casts companies).length < 2^64 →
    ∃ out, q30.run titles casts companies = pure out ∧
      (out.items.map row30).toFinset = query30.output (database titles infos ratings casts companies keywords)

def Q46Sql : Prop :=
  ∀ titles infos ratings casts companies keywords, titles.length < 2^64 → casts.length < 2^64 → infos.length < 2^32 → ratings.length < 2^32 →
    kept46 titles ratings < 2^32 → (answer46 titles infos ratings casts).length < 2^64 →
    ∃ out, q46.run titles infos ratings casts = pure out ∧
      (out.items.map row46).toFinset = query46.output (database titles infos ratings casts companies keywords)

def Q61Sql : Prop :=
  ∀ titles infos ratings casts companies keywords, titles.length < 2^64 → casts.length < 2^64 → infos.length < 2^32 → ratings.length < 2^32 →
    keywords.length < 2^32 → kept61 titles ratings < 2^32 → (answer61 titles infos ratings casts keywords).length < 2^64 →
    ∃ out, q61.run titles infos ratings casts keywords = pure out ∧
      (out.items.map row61).toFinset = query61.output (database titles infos ratings casts companies keywords)

end JobLight
