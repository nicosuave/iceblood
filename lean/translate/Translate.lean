import Oath.BIR.Generic.Decode

/- Translates one function of a linked BIR module to pure Lean, over `lean/verify/Blood/Runtime.lean`.

   A basic block becomes a function of the registers and slots that are live where it starts. A block with one
   predecessor is put where it is jumped to. What isn't listed here is an error, never a guess. -/
open Oath.BIR.Generic.V31 Oath.BIR.Generic

abbrev M := Except String

def text (b : Bytes) : String := String.fromUTF8! (ByteArray.mk (b.map UInt8.ofNat).toArray)

def need (o : Option α) (why : String) : M α := o.elim (throw why) pure

structure Env where
  m : Module
  f : Function

def scalar (t : Integer) : M String :=
  if [8,16,32,64].contains t.bits then pure s!"{if t.signed then "Int" else "UInt"}{t.bits}"
  else throw s!"integer of {t.bits} bits"

def recordName (m : Module) (id : Nat) : String :=
  let name := (m.names.lookup id).elim "" text
  let last := ((name.splitOn "<").headD "" |>.splitOn ".").getLastD ""
  if last.isEmpty || !last.all (fun c => c.isAlphanum || c == '_') then s!"S{id}" else s!"{last}_{id}"

partial def leanType (m : Module) (t : Nat) : M String := do
  match ← need (nth m.types t) s!"no type {t}" with
  | .unit => pure "Unit"
  | .boolean => pure "Bool"
  | .number i => scalar i
  | .slice e | .buffer e => return s!"(List {← leanType m e})"
  | .record id => pure (recordName m id)
  | _ => throw s!"type {t}"

def recordOf (m : Module) (id : Nat) : M StructDef := do
  let d ← need (m.structs.find? (·.id == id)) s!"no struct {id}"
  if d.linear || d.interior then throw s!"struct {id} is linear or changes behind a shared reference"
  return d

def fieldName (d : StructDef) (i : Nat) : M String := do
  return s!"«{text (← need (nth d.fields.items i) s!"no field {i}").name}»"

partial def recordsIn (m : Module) (t : Nat) (seen : List Nat) : M (List Nat) := do
  match ← need (nth m.types t) s!"no type {t}" with
  | .slice e | .buffer e => recordsIn m e seen
  | .record id =>
    if seen.contains id then return seen
    let inner ← (← recordOf m id).fields.types.foldlM (fun s u => recordsIn m u s) seen
    return inner ++ [id]
  | _ => pure seen

/-- One step: what it reads, what it writes, and its text. -/
structure Step where
  reads : List String
  writes : List String
  text : String

def reg (r : Nat) := s!"r{r}"
def slot (s : Nat) := s!"s{s}"

def unproved : Oath.BIR.Bounds → M String
  | .checked => pure ".boundsCheck"
  | .proved => pure ".undefined"
  | .indexMax _ => throw "index with a maximum"

/-- The value at a place: its text, which may run steps, and the registers it reads. -/
def readPlace (e : Env) (p : Place) : M (String × List String) := do
  let mut ty ← need (nth (e.f.slots.map Slot.ty) p.slot) s!"no slot {p.slot}"
  let mut value := slot p.slot
  let mut regs := []
  for q in p.path do
    match q, ← need (nth e.m.types ty) s!"no type {ty}" with
    | .field i u, .record id =>
      value := s!"{value}.{← fieldName (← recordOf e.m id) i}"
      ty := u
    | .index ix, .slice elem | .index ix, .buffer elem =>
      if ix.elem != elem then throw "index into another element type"
      value := s!"(← index {← unproved ix.mode} {value} {reg ix.reg})"
      regs := regs ++ [reg ix.reg]
      ty := elem
    | _, _ => throw "projection of a place"
  return (value, regs)

/-- The value of a slot after `new` is stored at `path` in it. Only fields. -/
def updated (e : Env) (ty : Nat) (value new : String) : List Projection → M String
  | [] => pure new
  | .field i u :: rest => do
    let .record id ← need (nth e.m.types ty) s!"no type {ty}" | throw "field of something else"
    let name ← fieldName (← recordOf e.m id) i
    return s!"\{ {value} with {name} := {← updated e u s!"{value}.{name}" new rest} }"
  | _ => throw "store through a projection that isn't a field"

def literal (l : Literal) : M String := do
  match l with
  | .unit => pure "()"
  | .boolean b => pure (toString b)
  | .scalar (.number t) bits => return s!"({← scalar t}.ofInt ({t.value (bits % t.modulus)}))"
  | .scalar .. => throw "literal that isn't an integer"

def binary (t : Kind) (op : Nat) (a b : String) : M String := do
  let compares := [(21,"=="),(22,"!="),(23,"<"),(24,"≤"),(25,">"),(26,"≥")]
  match t, op with
  | .boolean, 21 | .boolean, 22 | .number _, 21 | .number _, 22 => return s!"pure ({a} {(compares.lookup op).get!} {b})"
  | .number _, 23 | .number _, 24 | .number _, 25 | .number _, 26 =>
    return s!"pure (decide ({a} {(compares.lookup op).get!} {b}))"
  | .number _, 0 => return s!"add .integerOverflow {a} {b}"
  | .number _, 1 => return s!"sub .integerOverflow {a} {b}"
  | .number _, 2 => return s!"mul .integerOverflow {a} {b}"
  | .number _, 27 => return s!"add .undefined {a} {b}"
  | .number _, 28 => return s!"sub .undefined {a} {b}"
  | .number _, 29 => return s!"mul .undefined {a} {b}"
  | .number _, 5 => return s!"pure ({a} + {b})"
  | .number _, 6 => return s!"pure ({a} - {b})"
  | .number _, 7 => return s!"pure ({a} * {b})"
  | .number _, 9 => return s!"pure ({a} &&& {b})"
  | .number _, 10 => return s!"pure ({a} ||| {b})"
  | .number _, 11 => return s!"pure ({a} ^^^ {b})"
  | .number _, 34 => return s!"pure ({a} <<< {b})"
  | .number _, 35 => return s!"pure ({a} >>> {b})"
  | .number i, 12 => return s!"do shiftBy .shiftOutOfBounds {i.bits} {b}; pure ({a} <<< {b})"
  | .number i, 13 => return s!"do shiftBy .shiftOutOfBounds {i.bits} {b}; pure ({a} >>> {b})"
  | .number i, 32 => return s!"do shiftBy .undefined {i.bits} {b}; pure ({a} <<< {b})"
  | .number i, 33 => return s!"do shiftBy .undefined {i.bits} {b}; pure ({a} >>> {b})"
  | _, _ => throw s!"binary operation {op}"

def ownershipIsPlain : Option Ownership → Bool
  | none | some (.read ..) | some (.take ..) | some (.copy ..) | some (.fill ..) | some (.replace ..) | some (.drop ..) => true
  | _ => false

def step (e : Env) (row : Row) : M (Option Step) := do
  unless ownershipIsPlain row.ownership do throw "ownership row"
  let slotType (s : Nat) := need (nth (e.f.slots.map Slot.ty) s) s!"no slot {s}"
  let bind (d : Nat) (reads : List String) (value : String) : M (Option Step) :=
    pure (some ⟨reads, [reg d], s!"let {reg d} ← {value}"⟩)
  match row.op with
  | .Const d l => bind d [] s!"pure {← literal l}"
  | .LoadConstDef d id =>
    -- The compiler has evaluated it. Only scalars.
    let c ← need (e.m.consts.find? (·.id == id)) s!"no constant {id}"
    let some (.value root) := c.baked | throw s!"constant {id} has no value"
    match ← need (nth e.m.types c.ty) "no type", ← need (nth e.m.pool root) "no constant node" with
    | .boolean, .boolean b => bind d [] s!"pure {b}"
    | .number t, .scalar u bits =>
      unless u == .number t do throw s!"constant {id} of another type"
      bind d [] s!"pure {← literal (.scalar (.number t) bits)}"
    | _, _ => throw s!"constant {id} isn't a scalar"
  | .Copy d a => bind d [reg a] s!"pure {reg a}"
  | .Binary d t op a b => bind d [reg a, reg b] (← binary (← need (nth e.m.types t) "no type") op.1 (reg a) (reg b))
  | .Unary d t op a =>
    match ← need (nth e.m.types t) "no type", op.1 with
    | .boolean, 3 => bind d [reg a] s!"pure (!{reg a})"
    | .number _, 4 => bind d [reg a] s!"pure (~~~{reg a})"
    | _, n => throw s!"unary operation {n}"
  | .MakeStruct d id fields =>
    let s ← recordOf e.m id
    let parts ← fields.zipIdx.mapM fun (r,i) => return s!"{← fieldName s i} := {reg r}"
    unless fields.length == s.fields.items.length do throw "struct with other fields"
    bind d (fields.map reg) s!"pure (\{ {", ".intercalate parts} } : {recordName e.m id})"
  | .ExtractField d t a i =>
    let .record id ← need (nth e.m.types t) "no type" | throw "field of something else"
    bind d [reg a] s!"pure {reg a}.{← fieldName (← recordOf e.m id) i}"
  | .LoadPlace d p =>
    let (value, regs) ← readPlace e p
    bind d (slot p.slot :: regs) s!"pure {value}"
  | .StorePlace p a =>
    let value ← updated e (← slotType p.slot) (slot p.slot) (reg a) p.path
    return some ⟨reg a :: (if p.path.isEmpty then [] else [slot p.slot]), [slot p.slot], s!"let {slot p.slot} := {value}"⟩
  | .TakeSlot d s => bind d [slot s] s!"pure {slot s}"
  | .DropSlot _ => return none
  | .BufNew d _ => bind d [] "pure []"
  | .SliceLen d p | .BufLen d (.place p) =>
    let (value, regs) ← readPlace e p
    bind d (slot p.slot :: regs) s!"length {value}"
  | .BufPush p a =>
    let (value, regs) ← readPlace e p
    unless regs.isEmpty do throw "push through an index"
    let new ← updated e (← slotType p.slot) (slot p.slot) s!"(← push {value} {reg a})" p.path
    return some ⟨[reg a, slot p.slot], [slot p.slot], s!"let {slot p.slot} := {new}"⟩
  | op => throw s!"operation {op.ctorIdx}"

structure BlockCode where
  steps : List Step
  exit : Terminator

def exitReads : Terminator → List String
  | .branch c .. => [reg c]
  | .ret r _ => [reg r]
  | .switch d .. => [reg d]
  | _ => []

def targets : Terminator → List Nat
  | .jump t => [t]
  | .branch _ y n _ => [y, n]
  | .switch _ _ cases d => cases.map Prod.snd ++ [d]
  | _ => []

/-- What is live where each block starts, as a fixpoint. -/
partial def liveness (bodies : List BlockCode) (live : List (List String)) : List (List String) :=
  let next := bodies.map fun b =>
    let out := ((targets b.exit).flatMap fun t => live.getD t []) ++ exitReads b.exit
    (b.steps.foldr (fun s l => s.reads ++ l.filter (!s.writes.contains ·)) out).eraseDups
  if next.map List.length == live.map List.length then next else liveness bodies next

def varType (e : Env) (v : String) : M String := do
  let n ← need (v.drop 1).toString.toNat? v
  leanType e.m (← need (if v.startsWith "r" then nth e.f.regs n else nth (e.f.slots.map Slot.ty) n) v)

partial def emit (e : Env) (bodies : List BlockCode) (live : List (List String)) (own : Nat → Bool) (pad : String) (b : Nat) :
    M (List String) := do
  let body ← need bodies[b]? "no block"
  let goTo (t : Nat) (pad : String) : M (List String) :=
    if own t then return [s!"{pad}{" ".intercalate (s!"b{t}" :: live.getD t [])}"] else emit e bodies live own pad t
  let exit ← match body.exit with
    | .jump t => goTo t pad
    | .branch c y n _ =>
      pure ([s!"{pad}if {reg c} then"] ++ (← goTo y (pad ++ "  ")) ++ [s!"{pad}else"] ++ (← goTo n (pad ++ "  ")))
    | .ret r _ => pure [s!"{pad}pure {reg r}"]
    | .trap k _ => pure [s!"{pad}trap {match k with
        | 0 => ".integerOverflow" | 1 => ".divisionByZero" | 2 => ".shiftOutOfBounds" | 3 => ".boundsCheck" | n => s!"(.other {n})"}"]
    | _ => throw "terminator"
  return body.steps.map (pad ++ ·.text) ++ exit

def translate (m : Module) (f : Function) (name ns : String) : M String := do
  unless f.tail.clean do throw "the function has effects, fails or uses an arena"
  let e : Env := ⟨m, f⟩
  let bodies ← f.blocks.mapM fun b => do
    return (⟨← b.rows.filterMapM fun r => (step e r).mapError (s!"{name}, block {b.id}: " ++ ·), b.terminator⟩ : BlockCode)
  let live := liveness bodies (bodies.map fun _ => [])
  let jumps := bodies.flatMap (targets ·.exit)
  let own := fun b => jumps.count b ≥ 2
  if jumps.contains 0 then throw "a jump to the first block"
  let params ← f.params.mapM fun (p : Parameter) => do
    unless p.convention == 0 || p.convention == 2 do throw "a `mut` parameter"
    return (slot p.slot, text p.name)
  for v in live.getD 0 [] do unless params.any (·.1 == v) do throw s!"{v} is read before it is set"
  let result ← leanType m f.result
  let signature (vars : List String) : M String :=
    return String.join (← vars.mapM fun v => return s!" ({v} : {← varType e v})")
  let records ← (f.result :: f.slots.map Slot.ty ++ f.regs).foldlM (fun s t => recordsIn m t s) []
  let mut out := [s!"/- Generated by lean/translate from the BIR of `{name}`. Don't edit. -/", "import Blood.Runtime",
    "set_option linter.unusedVariables false", "open Blood", "", s!"namespace {ns}", ""]
  for id in records do
    let d ← recordOf m id
    out := out ++ [s!"structure {recordName m id} where"]
    for (fd,i) in d.fields.items.zipIdx do out := out ++ [s!"  {← fieldName d i} : {← leanType m fd.ty}"]
    out := out ++ ["  deriving DecidableEq, Repr", ""]
  let heads := (List.range bodies.length).filter own
  unless heads.isEmpty do out := out ++ ["mutual", ""]
  for b in heads do
    out := out ++ [s!"def b{b}{← signature (live.getD b [])} : Result {result} := do"] ++ (← emit e bodies live own "  " b)
      ++ ["partial_fixpoint", ""]
  unless heads.isEmpty do out := out ++ ["end", ""]
  out := out ++ [s!"def run{← signature (params.map Prod.fst)} : Result {result} := do"] ++ (← emit e bodies live own "  " 0)
  return "\n".intercalate (out ++ ["", s!"end {ns}", ""])

def main (args : List String) : IO Unit := do
  let [path, name, ns] := args | throw (.userError "usage: translate FILE.bir FUNCTION NAMESPACE")
  let bytes := (← IO.FS.readBinFile path).toList.map UInt8.toNat
  let some m := decodeModule bytes | throw (.userError "not a linked BIR v33 module")
  let some frame := m.frames.find? (·.fn.id == m.entry) | throw (.userError "no entry")
  let found := (m.names.lookup m.entry).elim "" text
  unless found.endsWith (":" ++ name) do throw (.userError s!"the entry is {found}")
  match translate m frame.fn name ns with
  | .ok s => IO.print s
  | .error why => throw (.userError why)
