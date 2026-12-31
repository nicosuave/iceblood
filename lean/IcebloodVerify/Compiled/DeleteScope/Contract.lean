-- Proof solution: IcebloodVerify.Compiled.DeleteScope.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.DeleteScope.Spec

namespace IcebloodVerify.Compiled.DeleteScope.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.DeleteScope.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => DeleteScopeFullSpec)

end IcebloodVerify.Compiled.DeleteScope.ProofContract
