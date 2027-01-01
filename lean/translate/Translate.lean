import Oath.BIR.Generic.Decode

/- Translates a function of a linked BIR module, and all that it calls, to pure Lean, over `lean/verify/Blood/Runtime.lean`.

   A basic block becomes a function of the registers and slots that are live where it starts. A block with one
   predecessor is put where it is jumped to. What isn't listed here is an error, never a guess. -/
open Oath.BIR.Generic.V31 Oath.BIR.Generic

abbrev M := Except String

def text (b : Bytes) : String := String.fromUTF8! (ByteArray.mk (b.map UInt8.ofNat).toArray)

def need (o : Option α) (why : String) : M α := o.elim (throw why) pure

/-- Names of the module's structs, enums and functions, in the order in which the translation meets them. -/
structure Names where
  types : List (Kind × String)
  functions : List (Nat × String)

structure Env where
  m : Module
  f : Function
  names : Names

def scalar (t : Integer) : M String :=
  if [8,16,32,64].contains t.bits then pure s!"{if t.signed then "Int" else "UInt"}{t.bits}"
  else throw s!"integer of {t.bits} bits"

partial def leanType (m : Module) (names : Names) (t : Nat) : M String := do
  match ← need (nth m.types t) s!"no type {t}" with
  | .unit => pure "Unit"
  | .boolean => pure "Bool"
  | .number i => scalar i
  | .float 32 => pure "F32"
  | .float 64 => pure "F64"
  | .text => pure "(List UInt8)"
  | .slice e | .buffer e => return s!"(List {← leanType m names e})"
  | .tuple ts => return s!"({" × ".intercalate (← ts.mapM (leanType m names))})"
  | k => need (names.types.lookup k) s!"type {t}"

def recordOf (m : Module) (id : Nat) : M StructDef := do
  let d ← need (m.structs.find? (·.id == id)) s!"no struct {id}"
  if d.linear || d.interior then throw s!"struct {id} is linear or changes behind a shared reference"
  return d

def enumOf (m : Module) (id : Nat) : M EnumDef := do
  let d ← need (m.enums.find? (·.id == id)) s!"no enum {id}"
  if d.linear then throw s!"enum {id} is linear"
  return d

def quoted (b : Bytes) : String := s!"«{text b}»"

def fieldName (d : StructDef) (i : Nat) : M String := do
  return quoted (← need (nth d.fields.items i) s!"no field {i}").name

def variantOf (d : EnumDef) (v : Nat) : M (String × List Nat) := do
  let (name, fields) ← need (nth d.variants v) s!"no variant {v}"
  return (quoted name, fields.types)

/-- The structs and enums of type `t`, each after those in it. -/
partial def typesIn (m : Module) (above : List Kind) (seen : List Kind) (t : Nat) : M (List Kind) := do
  let k ← need (nth m.types t) s!"no type {t}"
  if above.contains k then throw s!"type {t} contains itself"
  let inside ← match k with
    | .slice e | .buffer e => return ← typesIn m above seen e
    | .tuple ts => return ← ts.foldlM (typesIn m above) seen
    | .record id => pure (← recordOf m id).fields.types
    | .enumeration id => pure ((← enumOf m id).variants.flatMap (·.2.types))
    | _ => return seen
  if seen.contains k then return seen
  return (← inside.foldlM (typesIn m (k :: above)) seen) ++ [k]

/-- Field `i` of a tuple of `n`. -/
def tupleField (n i : Nat) : String :=
  String.join (List.replicate i ".2") ++ (if i + 1 < n then ".1" else "")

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
    | .field i u, .tuple ts =>
      value := s!"{value}{tupleField ts.length i}"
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
  | .scalar (.float 64) bits => return s!"(Fp.ofBits binary64 {bits} : F64)"
  | .scalar (.float 32) bits => return s!"(Fp.ofBits binary32 {bits} : F32)"
  | .scalar .. => throw "literal of another type"

def binary (t : Kind) (op : Nat) (a b : String) : M String := do
  let compares := [(21,"=="),(22,"!="),(23,"<"),(24,"≤"),(25,">"),(26,"≥")]
  match t, op with
  | .boolean, 21 | .boolean, 22 | .number _, 21 | .number _, 22 => return s!"pure ({a} {(compares.lookup op).get!} {b})"
  | .number _, 23 | .number _, 24 | .number _, 25 | .number _, 26 =>
    return s!"pure (decide ({a} {(compares.lookup op).get!} {b}))"
  | .float _, 16 => return s!"pure (Fp.add {a} {b})"
  | .float _, 17 => return s!"pure (Fp.sub {a} {b})"
  | .float _, 18 => return s!"pure (Fp.mul {a} {b})"
  | .float _, 19 => return s!"pure (Fp.div {a} {b})"
  | .float _, 21 => return s!"pure (Fp.eq {a} {b})"
  | .float _, 22 => return s!"pure (!Fp.eq {a} {b})"
  | .float _, 23 => return s!"pure (Fp.lt {a} {b})"
  | .float _, 24 => return s!"pure (Fp.le {a} {b})"
  | .float _, 25 => return s!"pure (Fp.lt {b} {a})"
  | .float _, 26 => return s!"pure (Fp.le {b} {a})"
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

def castTo (a b : Kind) (kind : Nat) (x : String) : M String := do
  match a, b, kind with
  | .number t, .number u, 0 => if t.signed && t.bits < u.bits then return s!"pure (cast {x} : {← scalar u})" else throw "sign extension"
  | .number t, .number u, 1 => if !t.signed && t.bits < u.bits then return s!"pure (cast {x} : {← scalar u})" else throw "zero extension"
  | .number t, .number u, 2 => if u.bits < t.bits then return s!"pure (cast {x} : {← scalar u})" else throw "truncation"
  | .number t, .number u, 9 => if t.bits == u.bits then return s!"pure (cast {x} : {← scalar u})" else throw "bit cast"
  | .number t, .float w, 3 => if t.signed then return s!"pure (Fp.ofInt (Machine.value {x}) : F{w})" else throw "integer to float"
  | .number t, .float w, 4 => if !t.signed then return s!"pure (Fp.ofInt (Machine.value {x}) : F{w})" else throw "integer to float"
  | .float _, .number u, 5 => if u.signed then return s!"pure (floatToInt {x} : {← scalar u})" else throw "float to integer"
  | .float _, .number u, 6 => if !u.signed then return s!"pure (floatToInt {x} : {← scalar u})" else throw "float to integer"
  | .float 32, .float 64, 7 => return s!"pure (Fp.convert {x} : F64)"
  | .float 64, .float 32, 8 => return s!"pure (Fp.convert {x} : F32)"
  | .number t, .float w, 9 =>
    if t.bits == w then return s!"pure (Fp.ofBits binary{w} (Machine.value {x} % 2^{w}).toNat)" else throw "bit cast"
  | .float w, .number t, 9 =>
    if t.bits == w then return s!"do pure (Machine.wrap (← floatBits {x}) : {← scalar t})" else throw "bit cast"
  | _, _, k => throw s!"cast {k}"

/-- Rows that only say who owns or reads a value. Loans that can change one aren't among them. -/
def ownershipIsPlain : Option Ownership → Bool
  | none | some (.read ..) | some (.take ..) | some (.copy ..) | some (.fill ..) | some (.replace ..) | some (.drop ..) | some (.reg ..) | some (.lend _ _ false _)
  | some (.lendValue ..) | some (.endLoan ..) | some (.dropValue ..) | some (.scopeEnd ..) => true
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
    | .enumeration t, .enumeration u variant [] =>
      unless u == t do throw s!"constant {id} of another type"
      bind d [] s!"pure (.{quoted variant} : {← leanType e.m e.names c.ty})"
    | _, _ => throw s!"constant {id} isn't a scalar"
  | .Copy d a => bind d [reg a] s!"pure {reg a}"
  | .Binary d t op a b => bind d [reg a, reg b] (← binary (← need (nth e.m.types t) "no type") op.1 (reg a) (reg b))
  | .Unary d t op a =>
    match ← need (nth e.m.types t) "no type", op.1 with
    | .boolean, 3 => bind d [reg a] s!"pure (!{reg a})"
    | .number i, 0 => bind d [reg a] s!"sub .integerOverflow ({← scalar i}.ofInt 0) {reg a}"
    | .number _, 1 => bind d [reg a] s!"pure (-{reg a})"
    | .number i, 9 => bind d [reg a] s!"sub .undefined ({← scalar i}.ofInt 0) {reg a}"
    | .number _, 4 => bind d [reg a] s!"pure (~~~{reg a})"
    | _, n => throw s!"unary operation {n}"
  | .MakeStruct d id fields =>
    let s ← recordOf e.m id
    let parts ← fields.zipIdx.mapM fun (r,i) => return s!"{← fieldName s i} := {reg r}"
    unless fields.length == s.fields.items.length do throw "struct with other fields"
    bind d (fields.map reg) s!"pure (\{ {", ".intercalate parts} } : {← need (e.names.types.lookup (.record id)) "struct"})"
  | .ExtractField d t a i =>
    match ← need (nth e.m.types t) "no type" with
    | .record id => bind d [reg a] s!"pure {reg a}.{← fieldName (← recordOf e.m id) i}"
    | .tuple ts => bind d [reg a] s!"pure {reg a}{tupleField ts.length i}"
    | _ => throw "field of something else"
  | .MakeTuple d _ items => bind d (items.map reg) s!"pure ({", ".intercalate (items.map reg)})"
  | .MakeEnum d id v fields =>
    let (name, types) ← variantOf (← enumOf e.m id) v
    unless types.length == fields.length do throw "variant with other fields"
    bind d (fields.map reg) s!"pure ({" ".intercalate (s!".{name}" :: fields.map reg)} : {← need (e.names.types.lookup (.enumeration id)) "enum"})"
  | .ExtractEnumTag d _ a => bind d [reg a] s!"pure {reg a}.tag"
  | .ExtractEnumField d id v i a =>
    let (name, types) ← variantOf (← enumOf e.m id) v
    let holes := (List.range types.length).map fun k => if k == i then "x" else "_"
    bind d [reg a] s!"(match {reg a} with | {" ".intercalate (s!".{name}" :: holes)} => pure x{if (← enumOf e.m id).variants.length > 1 then " | _ => trap .undefined" else ""})"
  | .Cast d a b k x =>
    bind d [reg x] (← castTo (← need (nth e.m.types a) "no type") (← need (nth e.m.types b) "no type") k (reg x))
  | .LoadLe d wide x i mode =>
    let t := if wide then "UInt64" else "UInt32"
    bind d [reg x, reg i] s!"do pure ({t}.ofNat (← load {← unproved mode} {if wide then 8 else 4} {reg x} {reg i}))"
  | .BufGet d (.place p) i mode false =>
    let (value, regs) ← readPlace e p
    bind d (slot p.slot :: reg i :: regs) s!"do index {← unproved mode.1} {value} {reg i}"
  | .BufSlice d _ p a b false mode =>
    let (value, regs) ← readPlace e p
    bind d (slot p.slot :: reg a :: reg b :: regs) s!"do slice {← unproved mode} {value} {reg a} {reg b}"
  | .Call d f args =>
    let name ← need (e.names.functions.lookup f) s!"no function {f}"
    let given ← args.mapM fun a => do
      match a with
      | .value r 0 | .value r 2 => pure (reg r, [reg r])
      | .place p 0 | .place p 2 =>
        let (value, regs) ← readPlace e p
        pure (s!"{value}", slot p.slot :: regs)
      | _ => throw "a `mut` argument"
    bind d (given.flatMap Prod.snd) s!"do {" ".intercalate (s!"{name}.run" :: given.map Prod.fst)}"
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
  | .BufSet p i a mode false =>
    let (value, regs) ← readPlace e p
    unless regs.isEmpty do throw "a store through an index"
    let new ← updated e (← slotType p.slot) (slot p.slot) s!"(← store {← unproved mode.1} {value} {reg i} {reg a})" p.path
    return some ⟨[slot p.slot, reg i, reg a], [slot p.slot], s!"let {slot p.slot} := {new}"⟩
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
  leanType e.m e.names (← need (if v.startsWith "r" then nth e.f.regs n else nth (e.f.slots.map Slot.ty) n) v)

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
    | .switch r t cases d =>
      let tests ← cases.mapM fun (k,b) => do
        return [s!"{pad}if {reg r} == {← literal (.scalar (.number t) k)} then"] ++ (← goTo b (pad ++ "  ")) ++ [s!"{pad}else"]
      pure (tests.flatten ++ (← goTo d pad))
    | .interrupt _ => throw "interrupt"
  return body.steps.map (pad ++ ·.text) ++ exit

/-- The functions that `id` calls, directly or not, each after those that it calls. -/
partial def called (m : Module) (above : List Nat) (seen : List Nat) (id : Nat) : M (List Nat) := do
  if above.contains id then throw "recursion"
  if seen.contains id then return seen
  let some frame := m.frames.find? (·.fn.id == id) | throw s!"no function {id}"
  let calls := frame.fn.blocks.flatMap fun b => b.rows.filterMap fun r => match r.op with | .Call _ f _ => some f | _ => none
  return (← calls.eraseDups.foldlM (called m (id :: above)) seen) ++ [id]

def sourceName (m : Module) (id : Nat) : String :=
  let full := ((((m.names.lookup id).elim "" text).splitOn "#").headD "")
  let last := (((full.splitOn ":").getLastD "").splitOn ".").getLastD ""
  if last.isEmpty || !last.all (fun c => c.isAlphanum || c == '_') then "function" else last

def nameFunctions (m : Module) (ids : List Nat) : List (Nat × String) :=
  ids.foldl (fun done id =>
    let name := sourceName m id
    let same := (done.filter fun d => sourceName m d.1 == name).length
    done ++ [(id, if same == 0 then name else s!"{name}_{same + 1}")]) []

def declaration (m : Module) (names : Names) (k : Kind) (name : String) : M (List String) := do
  match k with
  | .record id =>
    let d ← recordOf m id
    let fields ← d.fields.items.zipIdx.mapM fun (fd,i) => return s!"  {← fieldName d i} : {← leanType m names fd.ty}"
    return [s!"structure {name} where"] ++ fields ++ ["  deriving DecidableEq, Repr", ""]
  | .enumeration id =>
    let d ← enumOf m id
    let variants ← (List.range d.variants.length).mapM fun i => variantOf d i
    let cases ← variants.mapM fun (v,types) => do
      return s!"  | {v}{String.join (← types.zipIdx.mapM fun (t,i) => return s!" (x{i} : {← leanType m names t})")}"
    let tags := variants.zipIdx.map fun ((v,types),i) => s!"  | .{v}{String.join (types.map fun _ => " _")} => {i}"
    return [s!"inductive {name} where"] ++ cases ++ ["  deriving DecidableEq, Repr", "", s!"def {name}.tag : {name} → UInt8"] ++ tags ++ [""]
  | _ => throw "declaration"

def translateFunction (e : Env) (name : String) : M (List String) := do
  let f := e.f
  unless f.tail.clean do throw s!"{name} has effects, fails or uses an arena"
  let bodies ← f.blocks.mapM fun b => do
    return (⟨← b.rows.filterMapM fun r => (step e r).mapError (s!"{name}, block {b.id}: " ++ ·), b.terminator⟩ : BlockCode)
  let live := liveness bodies (bodies.map fun _ => [])
  let jumps := bodies.flatMap (targets ·.exit)
  let own := fun b => jumps.count b ≥ 2
  if jumps.contains 0 then throw "a jump to the first block"
  let params ← f.params.mapM fun (p : Parameter) => do
    unless p.convention == 0 || p.convention == 2 do throw "a `mut` parameter"
    return slot p.slot
  for v in live.getD 0 [] do unless params.contains v do throw s!"{v} is read before it is set"
  let result ← leanType e.m e.names f.result
  let signature (vars : List String) : M String :=
    return String.join (← vars.mapM fun v => return s!" ({v} : {← varType e v})")
  let heads := (List.range bodies.length).filter own
  let blocks ← heads.mapM fun b => do
    return [s!"def b{b}{← signature (live.getD b [])} : Result {result} := do"] ++ (← emit e bodies live own "  " b) ++ ["partial_fixpoint", ""]
  let run := [s!"def run{← signature params} : Result {result} := do"] ++ (← emit e bodies live own "  " 0) ++ [""]
  return (if heads.isEmpty then [] else ["mutual", ""] ++ blocks.flatten ++ ["end", ""]) ++ run

def translate (m : Module) (name ns : String) : M String := do
  let ids ← called m [] [] m.entry
  let fns ← ids.mapM fun id => need ((m.frames.find? (·.fn.id == id)).map (·.fn)) "no function"
  let kinds ← (fns.reverse.flatMap fun f => f.result :: f.slots.map Slot.ty ++ f.regs).foldlM (typesIn m []) []
  let names : Names := ⟨kinds.zipIdx.map fun (k,i) => (k, match k with | .record _ => s!"S{i+1}" | _ => s!"E{i+1}"), nameFunctions m ids⟩
  let types ← names.types.mapM fun (k,n) => declaration m names k n
  let bodies ← fns.mapM fun f => do
    let own := ((names.functions.lookup f.id).getD "")
    let code ← translateFunction ⟨m, f, names⟩ own
    return if f.id == m.entry then code else [s!"namespace {own}", ""] ++ code ++ [s!"end {own}", ""]
  return "\n".intercalate ([s!"/- Generated by lean/translate from the BIR of `{name}`. Don't edit. -/", "import Blood.Runtime",
    "set_option linter.unusedVariables false", "open Blood", "", s!"namespace {ns}", ""] ++ types.flatten ++ bodies.flatten ++ [s!"end {ns}", ""])

def main (args : List String) : IO Unit := do
  let [path, name, ns] := args | throw (.userError "usage: translate FILE.bir FUNCTION NAMESPACE")
  let bytes := (← IO.FS.readBinFile path).toList.map UInt8.toNat
  let some m := decodeModule bytes | throw (.userError "not a linked BIR v33 module")
  let found := (m.names.lookup m.entry).elim "" text
  unless found.endsWith (":" ++ name) do throw (.userError s!"the entry is {found}")
  match translate m name ns with
  | .ok s => IO.print s
  | .error why => throw (.userError why)
