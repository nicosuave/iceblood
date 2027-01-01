import Generated.Q30

/- What `joblight.q30` has to compute, said as plainly as possible: try every title with every cast and every company.
   A row of `titles` holds the title's id in `movie` and its year in `id`. -/
namespace Q30

def answer (titles casts companies : List S3) : List S1 :=
  titles.flatMap fun t => casts.flatMap fun c =>
    (companies.filter fun m => decide (t.id.toInt > 1990) && (c.movie == t.movie) && (m.movie == t.movie)).map fun m => ⟨t.movie, c.id, m.id⟩

/-- The companies of titles after 1990, which the program stores on its way. -/
def kept (titles companies : List S3) : Nat :=
  ((titles.filter fun t => decide (t.id.toInt > 1990)).flatMap fun t => companies.filter fun m => m.movie == t.movie).length

/-- The program ends without a trap, with exactly the rows of the answer, each as often as there. -/
def Correct : Prop :=
  ∀ titles casts companies, titles.length < 2^64 → casts.length < 2^64 → companies.length < 2^32 → kept titles companies < 2^32 →
    (answer titles casts companies).length < 2^64 →
    ∃ out, run titles casts companies = pure out ∧ out.items.Perm (answer titles casts companies)

end Q30
