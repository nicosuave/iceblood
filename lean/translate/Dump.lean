import Oath.BIR.Generic.Decode

/- Prints the functions of a linked BIR module whose name contains a given text, op by op. -/
namespace Oath.BIR.Generic.V31
deriving instance Repr for Integer, Kind, Bounds, Index, Projection, Place, Literal, BufferRead, Argument,
  Access, ValueUse, Ownership, Terminator
deriving instance Repr for Target, LayoutQuery, ForkStep, CParam, CRet, Callback, CSignature, Operation
end Oath.BIR.Generic.V31

open Oath.BIR.Generic.V31

def text (b : Bytes) : String := String.fromUTF8! (ByteArray.mk (b.map UInt8.ofNat).toArray)

def oneLine (f : Std.Format) : String := f.pretty 1000000 |>.replace "Oath.BIR.Generic.V31." "" |>.replace "Oath.BIR." ""

def showFunction (m : Module) (name : String) (f : Function) : IO Unit := do
  IO.println s!"\nfn {name} #{f.id} -> t{f.result}"
  for p in f.params do IO.println s!"  param {text p.name} s{p.slot} t{p.ty} convention {p.convention}"
  for s in f.slots do IO.println s!"  slot s{s.id} {text s.name} t{s.ty} kind {s.kind}"
  IO.println s!"  regs {f.regs}"
  for b in f.blocks do
    IO.println s!" b{b.id} ({text b.label})"
    for r in b.rows do
      IO.println s!"    {oneLine (repr r.op)}"
      if let some o := r.ownership then IO.println s!"      own {oneLine (repr o)}"
    IO.println s!"    => {oneLine (repr b.terminator)}"
  let used := (f.regs ++ f.slots.map Slot.ty).eraseDups
  for t in used do IO.println s!"  t{t} = {oneLine (repr (nth m.types t))}"

def main (args : List String) : IO Unit := do
  let path :: want := args | throw (.userError "usage: Dump FILE.bir [NAME...]")
  let bytes := (← IO.FS.readBinFile path).toList.map UInt8.toNat
  let some m := decodeModule bytes | throw (.userError "not a linked BIR v33 module")
  for f in m.frames do
    let name := (m.names.lookup f.fn.id).elim "?" text
    match want with
    | [] => IO.println s!"{f.fn.id} {name}"
    | _ => if want.any fun w => (name.splitOn w).length > 1 then showFunction m name f.fn
