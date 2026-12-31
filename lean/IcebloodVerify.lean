/-
  Root module for IcebloodVerify: Lean 4 formal verification of iceblood query engine kernels
  following the LeanDB post-hoc decoupled verification methodology.

  Every target in `IcebloodVerify.Compiled.*` is 100% mechanically AST-compiled from live
  `pkg/**/*.blood` declarations via `lean/scripts/blood2lean.py` (`n_ast == len(decls)`).
-/
import IcebloodVerify.Core.Contract
import IcebloodVerify.Core.Int64Ops

import IcebloodVerify.Compiled.RealKey.Correctness
import IcebloodVerify.Compiled.Interval.Correctness
import IcebloodVerify.Compiled.TopKey.Correctness
import IcebloodVerify.Compiled.TextSpan.Correctness
import IcebloodVerify.Compiled.Sifted.Correctness
import IcebloodVerify.Compiled.PagePrune.Correctness
import IcebloodVerify.Compiled.DeleteScope.Correctness
