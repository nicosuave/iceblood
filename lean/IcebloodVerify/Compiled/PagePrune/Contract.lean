-- Proof solution: IcebloodVerify.Compiled.PagePrune.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.PagePrune.Spec

namespace IcebloodVerify.Compiled.PagePrune.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.PagePrune.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => PagePruneFullSpec)

end IcebloodVerify.Compiled.PagePrune.ProofContract
