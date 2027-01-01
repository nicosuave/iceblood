import Generated.JobLight

/- What `joblight.q46` has to compute: try every combination of a title, an info, a rating and a cast. -/
namespace JobLight

def answer46 (titles : List S7) (infos ratings : List S8) (casts : List S7) : List S3 :=
  titles.flatMap fun t => infos.flatMap fun i => ratings.flatMap fun r =>
    (casts.filter fun c => decide (t.id.toInt > 2008 ∧ t.id.toInt < 2014) && (i.kind.toInt == 3) && (r.kind.toInt == 101) &&
      (i.movie == t.movie) && (r.movie == t.movie) && (c.movie == t.movie)).map fun c => ⟨t.movie, i.id, r.id, c.id⟩

/-- The ratings of titles of these years, which the program stores on its way. -/
def kept46 (titles : List S7) (ratings : List S8) : Nat :=
  ((titles.filter fun t => decide (t.id.toInt > 2008 ∧ t.id.toInt < 2014)).flatMap fun t =>
    ratings.filter fun r => (r.movie == t.movie) && (r.kind.toInt == 101)).length

/-- The program ends without a trap, with exactly the rows of the answer, each as often as there. -/
def Q46Correct : Prop :=
  ∀ titles infos ratings casts, titles.length < 2^64 → casts.length < 2^64 → infos.length < 2^32 → ratings.length < 2^32 →
    kept46 titles ratings < 2^32 → (answer46 titles infos ratings casts).length < 2^64 →
    ∃ out, q46.run titles infos ratings casts = pure out ∧ out.items.Perm (answer46 titles infos ratings casts)

end JobLight
