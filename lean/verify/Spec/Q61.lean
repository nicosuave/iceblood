import Generated.JobLight

/- What `joblight.q61` has to compute: try every combination of a title, an info, a rating, a cast and a keyword. -/
namespace JobLight

def answer61 (titles : List S7) (infos ratings : List S8) (casts keywords : List S7) : List S5 :=
  titles.flatMap fun t => infos.flatMap fun i => ratings.flatMap fun r => casts.flatMap fun c =>
    (keywords.filter fun k => (i.kind.toInt == 3) && (r.kind.toInt == 100) &&
      (i.movie == t.movie) && (r.movie == t.movie) && (c.movie == t.movie) && (k.movie == t.movie)).map
        fun k => ⟨t.movie, i.id, r.id, c.id, k.id⟩

/-- The ratings of titles, which the program stores on its way. -/
def kept61 (titles : List S7) (ratings : List S8) : Nat :=
  (titles.flatMap fun t => ratings.filter fun r => (r.movie == t.movie) && (r.kind.toInt == 100)).length

/-- The program ends without a trap, with exactly the rows of the answer, each as often as there. -/
def Q61Correct : Prop :=
  ∀ titles infos ratings casts keywords, titles.length < 2^64 → casts.length < 2^64 → infos.length < 2^32 → ratings.length < 2^32 →
    keywords.length < 2^32 → kept61 titles ratings < 2^32 → (answer61 titles infos ratings casts keywords).length < 2^64 →
    ∃ out, q61.run titles infos ratings casts keywords = pure out ∧ out.items.Perm (answer61 titles infos ratings casts keywords)

end JobLight
