# Verification

Property, differential and model tests built on Blood's [`pkg/verify`](https://github.com/anomalyco/blood/tree/v0.0.19/pkg/verify). They run with `blood test pkg/NAME` and in CI on Linux, macOS and Windows.

## Setup

- **Dependency:** `cd pkg/NAME && blood pkg add verify --test` adds `verify` to the package's `test_deps`. `package.lock` pins its commit. It is not linked into any binary, but Blood verifies the lock on every build, so a new clone needs `blood pkg fetch` first.
- **File names:** property and differential tests are in `*_props_tests.blood`, reference implementations in `naive_tests.blood`.
- **Seeds:** every property has a fixed seed, so CI failures reproduce locally. Change `seed` or raise `trials` to search further.
- **Seeded bugs:** `verify.breaks` runs the generator of a property against an implementation with a known bug and fails if the bug goes undetected.

## Concurrency protocols

A model lists the states of a protocol and its atomic steps. `explore` visits every state within the bounds and checks the invariants and the absence of deadlocks; `liveness` checks that every fair execution terminates. Models are in `*_model_tests.blood` beside the code they describe.

| Protocol | Properties | Bounds | Tie to the code | Seeded bugs |
|---|---|---|---|---|
| Fetch claims in the memory shared by a server's engines (`pkg/objstore/disk.blood`) | Deadlock freedom, at most one fetch of a range in flight, no claim outlives its query, termination | 3 processes, 3 ranges, 2 passes per unit, 1 crash, 1 early end (388,519 states) | Every transition of 2 processes and 2 ranges replayed on `Cache` instances sharing a directory | Claim held until the unit is done, claim left by an ended query, ignored claims, bytes not stored |
| Reads and writes of that memory (`pkg/objstore/cache.blood`) | Linearizability of `Cache.look` and `Cache.publish`, and the bytes returned | 5 histories, each of 4 threads and 4,000 calls on 100 ranges, without eviction (sampled) | Histories recorded from the implementation | Miss after a completed hit |

> [!NOTE]
> Results hold within these bounds and at the granularity of the modelled steps. Models have no clock: a claim expires only once its owner has crashed, so a wait that only a timeout ends counts as a deadlock.
