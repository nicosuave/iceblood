-- Proof solution: IcebloodVerify.Compiled.TopKey.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.TopKey.Spec

namespace IcebloodVerify.Compiled.TopKey.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.TopKey.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => TopKeyFullSpec)

end IcebloodVerify.Compiled.TopKey.ProofContract
