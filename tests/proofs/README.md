# Proofs

Proves that pruning by metadata never drops a matching row, for all values and not only for samples.
[docs/verification.md](../../docs/verification.md#proofs-of-pruning) lists what is proved, what is bounded and what isn't covered.

```sh
apt-get install llvm-18        # llvm-link and opt, on the PATH
pip install -r tests/requirements.txt
tests/proofs/prove.py          # 5 minutes on 4 cores
tests/proofs/prove.py --breaks # 2 minutes
```

| File | What it is |
|---|---|
| `theorems/NAME.blood` | Theorems about `pkg/NAME`. `prove_*` returns whether a property holds for its arguments. `check_*` runs through a finite domain itself |
| `prove.py` | Copies the package, adds the theorems, compiles both to LLVM IR and proves each theorem. `-k PART` selects, `--list` lists |
| `symbolic.py` | Executes LLVM IR on symbolic values: every path, with Z3 deciding which branches are possible. Traps, accesses out of bounds, use after free and violated `llvm.assume` are failures |
| `integers.py` | Restates questions about divisions by constants over the integers, where Z3 is much faster than on bit vectors |
| `breaks.txt` | Seeded bugs in the production code. `--breaks` fails if the theorems still hold with one of them |

A theorem is stated in terms of a row's value: if `v` satisfies the filter and lies within a file's bounds, `may_match` must be true. It
calls the production function itself, so a change of the code changes what is proved. A counterexample is replayed on the compiled program:
`false` there is a bug, `true` means that the executor or an abstraction is at fault.

`/// Cases: k 0 1 2` above a theorem proves it once for each value of `k` and once for all others, which is faster and leaves nothing out.

Some functions are replaced by what other theorems establish about them (`GROWING`, `ORDERED` and `ANY` in `prove.py`): that the partition value
of a time never decreases, and nothing at all about the steps of a hash.

What the proofs assume: `symbolic.py` and Z3 are right, the machine code does what the IR after `opt -O1` says, and allocations are fresh memory.
Signed and unsigned overflow wraps, `nsw` and `nuw` flags are ignored.
