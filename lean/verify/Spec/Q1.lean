import Relational.QueryOutput
import Relational.SQLNotation
import Generated.Q1

/- What `q1.join` has to compute: the query, and how Blood's arrays stand for its tables. -/
namespace Q1

inductive Table where
  | castInfo | title
deriving DecidableEq, Fintype

instance : Schema where
  Rel := Table
  attrs
    | .castInfo => [⟨"person_id", .integer⟩, ⟨"movie_id", .integer⟩]
    | .title => [⟨"id", .integer⟩, ⟨"imdb_id", .integer⟩]

abbrev cast_info : Table := .castInfo
abbrev title : Table := .title

def query : Query :=
  sql⟦ SELECT t.imdb_id, c.person_id FROM cast_info c, title t WHERE t.id = c.movie_id ⟧

def castRow (c : S3) : DBTuple [.integer, .integer] := (c.person_id.toInt, c.movie_id.toInt)
def titleRow (t : S4) : DBTuple [.integer, .integer] := (t.id.toInt, t.imdb_id.toInt)
def outRow (r : S1) : DBTuple [.integer, .integer] := (r.imdb_id.toInt, r.person_id.toInt)

def database (casts : List S3) (titles : List S4) : Database where
  fact
    | .castInfo => (casts.map castRow).toFinset
    | .title => (titles.map titleRow).toFinset

/-- The join ends without a trap, and its rows are the query's output. -/
def Correct : Prop :=
  ∀ casts titles, casts.length < 2^64 → titles.length < 2^64 → casts.length * titles.length < 2^64 →
    ∃ out, run casts titles = pure out ∧ (out.items.map outRow).toFinset = query.output (database casts titles)

end Q1
