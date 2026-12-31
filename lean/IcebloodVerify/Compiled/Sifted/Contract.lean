-- Proof solution: IcebloodVerify.Compiled.Sifted.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.Sifted.Spec

namespace IcebloodVerify.Compiled.Sifted.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.Sifted.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => SiftedFullSpec)

end IcebloodVerify.Compiled.Sifted.ProofContract
