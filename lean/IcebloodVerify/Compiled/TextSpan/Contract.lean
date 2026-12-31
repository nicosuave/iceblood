-- Proof solution: IcebloodVerify.Compiled.TextSpan.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.TextSpan.Spec

namespace IcebloodVerify.Compiled.TextSpan.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.TextSpan.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => TextSpanFullSpec)

end IcebloodVerify.Compiled.TextSpan.ProofContract
