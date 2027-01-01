import Generated.Q1
import Generated.AnyLive

/- Runs the translations on the inputs that native Blood printed, and compares the results. Not part of a proof: it
   tests what the proofs assume, that the translator and `Blood/Runtime.lean` mean what Blood means. -/
def ints (s : String) : List Int := (s.splitOn " ").filterMap String.toInt?

def pairs : List Int → List (Int32 × Int32)
  | a :: b :: rest => (Int32.ofInt a, Int32.ofInt b) :: pairs rest
  | _ => []

def agrees (line : String) : Bool :=
  match line.splitOn ";" with
  | [a, b, c] =>
    if line.startsWith "q1" then
      match Q1.run ((pairs (ints a)).map fun p => ⟨p.1, p.2⟩) ((pairs (ints b)).map fun p => ⟨p.1, p.2⟩) with
      | some (.ok out) => out.items.map (fun r => (r.imdb_id, r.person_id)) == pairs (ints c)
      | _ => false
    else match ints a with
      | [first, last] =>
        match AnyLive.run ((ints b).map UInt64.ofInt) (UInt64.ofInt first) (UInt64.ofInt last) with
        | some (.ok out) => toString out == c.trimAscii.toString
        | _ => false
      | _ => false
  | _ => false

def main (args : List String) : IO UInt32 := do
  let lines := (← args.mapM fun p => IO.FS.lines ⟨p⟩).flatMap Array.toList
  let wrong := lines.filter (!agrees ·)
  for l in wrong.take 5 do IO.println s!"differs: {l}"
  IO.println s!"{lines.length} runs, {wrong.length} differ"
  return if lines.isEmpty || !wrong.isEmpty then 1 else 0
