-- Proof solution: IcebloodVerify.Compiled.RealKey.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.RealKey.Spec

namespace IcebloodVerify.Compiled.RealKey.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.RealKey.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => RealKeyFullSpec)

end IcebloodVerify.Compiled.RealKey.ProofContract
