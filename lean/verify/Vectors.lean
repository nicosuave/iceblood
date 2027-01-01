import Generated.Q1
import Generated.AnyLive
import Generated.PageMayReach
import Generated.JobLight

/- Runs the translations on the inputs that native Blood printed, and compares the results. Not part of a proof: it
   tests what the proofs assume, that the translator and `Blood/Runtime.lean` mean what Blood means. -/
open Blood

def ints (s : String) : List Int := (s.splitOn " ").filterMap String.toInt?

def pairs : List Int → List (Int32 × Int32)
  | a :: b :: rest => (Int32.ofInt a, Int32.ofInt b) :: pairs rest
  | _ => []

def triples : List Int → List JobLight.S8
  | a :: b :: c :: rest => ⟨Int32.ofInt a, Int32.ofInt b, Int32.ofInt c⟩ :: triples rest
  | _ => []

def rowsOf (s : String) : List JobLight.S7 := (pairs (ints s)).map fun p => ⟨p.1, p.2⟩

def gives {α : Type} (r : Result α) (same : α → Bool) : Bool :=
  match r with
  | some (.ok x) => same x
  | _ => false

def agrees (line : String) : Bool :=
  match line.splitOn ";" with
  | [a, b, c] =>
    let want := c.trimAscii.toString
    match (line.splitOn " ").head?, ints a with
    | some "q1", _ =>
      gives (Q1.run ((pairs (ints a)).map fun p => ⟨p.1, p.2⟩) ((pairs (ints b)).map fun p => ⟨p.1, p.2⟩))
        fun out => out.items.map (fun r => (r.imdb_id, r.person_id)) == pairs (ints c)
    | some "any_live", [first, last] =>
      gives (AnyLive.run ((ints b).map UInt64.ofInt) (UInt64.ofInt first) (UInt64.ofInt last)) fun out => toString out == want
    | some "overlap", [min, max, lo, hi] =>
      let but := match ints b with | [v] => .Some (Int64.ofInt v) | _ => .None
      gives (PageMayReach.overlap_ppm.run (Int64.ofInt min) (Int64.ofInt max) (Int64.ofInt lo) (Int64.ofInt hi) but)
        fun out => toString out == want
    | some "real", _ =>
      gives (PageMayReach.real_bits.run ((ints b).map UInt8.ofInt)) fun bits =>
        match bits with
        | .Some v => gives (PageMayReach.real_key.run v) fun key => toString key.toInt == want
        | .None => false
    | _, _ => false
  | [t, i, r, c, m, k, out] =>
    let want := ints out
    match (line.splitOn " ").head? with
    | some "q30" => gives (JobLight.q30.run (rowsOf t) (rowsOf c) (rowsOf m))
        fun o => (o.items.flatMap fun x => [x.a.toInt, x.b.toInt, x.c.toInt]) == want
    | some "q46" => gives (JobLight.q46.run (rowsOf t) (triples (ints i)) (triples (ints r)) (rowsOf c))
        fun o => (o.items.flatMap fun x => [x.a.toInt, x.b.toInt, x.c.toInt, x.d.toInt]) == want
    | some "q61" => gives (JobLight.q61.run (rowsOf t) (triples (ints i)) (triples (ints r)) (rowsOf c) (rowsOf k))
        fun o => (o.items.flatMap fun x => [x.a.toInt, x.b.toInt, x.c.toInt, x.d.toInt, x.e.toInt]) == want
    | _ => false
  | _ => false

def main (args : List String) : IO UInt32 := do
  let lines := (← args.mapM fun p => IO.FS.lines ⟨p⟩).flatMap Array.toList
  let wrong := lines.filter (!agrees ·)
  for l in wrong.take 5 do IO.println s!"differs: {l}"
  IO.println s!"{lines.length} runs, {wrong.length} differ"
  return if lines.isEmpty || !wrong.isEmpty then 1 else 0
