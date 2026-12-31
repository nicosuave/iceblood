-- Proof solution: IcebloodVerify.Compiled.Interval.solution
import IcebloodVerify.Core.Contract
import IcebloodVerify.Compiled.Interval.Spec

namespace IcebloodVerify.Compiled.Interval.ProofContract

open IcebloodVerify
open IcebloodVerify.Compiled.Interval.Spec

def expectedHyp : Unit → Prop := fun _ => True

abbrev ExpectedSolution :=
  SoundnessSolution (fun (_ : Unit) => IntervalFullSpec)

end IcebloodVerify.Compiled.Interval.ProofContract
