# Writing Blood here

How we write Blood in this repository, and the ways around what the compiler doesn't do yet. For everyone who changes the
engine, people and agents alike. Blood's own guides come first: `blood guide list` names them, `blood guide traps` has the
refusals, and its [style guide](https://github.com/anomalyco/blood/blob/v0.0.19/docs/blood-style.md) has the reasons.
Checked against Blood v0.0.19.

## Habits

- **Copy only on purpose.** `.clone()` is where we stray most from Blood's own code. Before writing one: a parameter already
  borrows; `if move x is .Some(v)` and `match move x` hand on what you own; `std.mem.take(mut x.list)` and
  `std.mem.replace` take a field out; `m.get_view(k)`, `v[i]` and `v[a..b]` read without copying.
- **Drop a failure only on purpose.** `catch { _ => .. }` is right for text that may not parse and for a fallback that is
  safe. Say in a comment why it is safe. If the caller would get fewer rows, or an error without a reason, pass the failure on.
- **Failures are enums, absence is `Option`.** Not 0, -1 or an empty text. Kernels may use a sentinel where an `Option` costs
  time, with a comment at the constant.
- **Mark everything `pub` or `priv`.** A bare function is public today and will be private in a later Blood.
- **Say what a function needs and how it fails** in its signature. `provide` belongs in `main` and in tests.
- **Loops:** `for x in xs`, and `for x in mut xs` to change them. An index only in kernels, or when it is used for more.
- **Kernels** may use indexes, `@overflow(wrap)` and `requires`. Everything else keeps checked arithmetic.
- **Look in `std` first**: base64, hex, hashes, dates, compression and SIMD search are there.
- **Types are left out** where the context gives them in Blood's own code. Ours mostly writes them. Follow the file you are in.
- **Functions over 60 lines** are usually one large `match`: split it by kinds of cases.

## Mistakes that compile

- **Integer conversions never trap.** `(-1i64).to_u64()` is a huge number. Check the sign before converting anything read from a file.
- **A pattern can bind a copy.** `if c.items is .Some(list) { list.push(x) }` changes the copy and loses the change. Later
  versions of Blood refuse it. Take the value out, change it and put it back.
- **`f(p, g(mut p))`** may show `f` the changed `p`. Compute `g` first.
- **`"$a.b"`** prints `a` and then `.b`. Write `"${a.b}"`.
- **`@inline` is a hint.** Whether LLVM follows it, or inlines a function of `std` such as `std.i64.div_floor`, depends on the rest
  of the program, so an unrelated change can turn it into a call, and a division by a constant into an `idiv`. Mark small functions
  in loops over rows `@inline(always)`. `valgrind --tool=callgrind --trace-children=yes` with `--workers 1` counts instructions
  to about 0.1% and finds such changes.
- **`Map` and `Set` have no random seed.** For keys that a stranger chooses, use `std.SecureMap`.

## What the compiler refuses, and what to do

| What you see | What to do |
|---|---|
| "unverified BIR proof (index bounds)", in a release build only | A function indexes the same vector again and again across early returns, or several vectors in one loop. Read the element once into a local, or move the indexing to a small function. |
| A private method isn't found from another file, or a `std` method of that name is | `priv fn Type.method` works with a dot only in its own file. Write a free `priv fn`, which the whole package sees. |
| `service_wiring` in a helper | A helper can't `provide` a machine's service. Declare it in `needs`, and let `main` or the test provide it. |
| `linear_not_consumed` at an `assert` | Outside tests, a linear value can't be open across an `assert`. Open and close it in the test, and lend it to the helper with `mut`. |
| "host effects require native execution" for a test with a seed | A test with `(seed: u64)` can't use the real machine. Loop over seeds inside a plain test: `std.tape.fresh(seed)`. |
| A trait method can't have `needs` | Pass what it needs as a value, or use a plain function. |
| A trap inside a function that C calls returns 0 | See `pkg/adbc`: each call goes through a second function whose answer is never 0. |
| C functions in a library | See `pkg/objstore/machine.blood`: `ffi` in both packages, `allow_ffi` on the dependency, and `main` provides it. |
| No 128-bit integers | `exec.Wide`, and `std.u64.mul_wide`. |
| `view_escapes` for a view of an enum's payload | A function can return one for a small enum, not for a large one such as `Plan`. Match where the payload is used, or clone it. |
| "unsupported link: bad_callback", in a release build only | A function that takes a callback was called recursively from a callback. `Vec.any` and the like may be, our own may not: write the recursion out. |

## Tests

- A test's name is a sentence that says what holds: `test "a store that asks for time gets it"`.
- **The network without a network:** `pkg/objstore/faults_tests.blood` runs the real loop on `std.sim`'s simulated network
  and clock. Stalls of seconds take no time, and each run is the same. Use it for anything that waits, retries or times out.
- **A disk that fails:** wrap `std.sys.Fs` in a layer that overrides one function and passes on the rest with `..`.
- Temporary files go in `std.sys.temp_dir()`, and paths may have backslashes: the tests run on Windows too.
- A new area gets a test file of its own beside the code, not more tests at the end of `sql_run_tests.blood`.
- Random comparisons with other engines are in [tests/](../tests/README.md).

## Working at the same time

Many pull requests are open at once, and one that conflicts with main gets no checks. So keep new work in files of its own: an
enum, its cases and its tests together, with one line where the rest of the engine meets it. Never put a generated page, such as
the [function index](functions-list.md), in the same pull request as code. A list that everyone adds to has one entry a line.

## Before a pull request

```sh
blood test pkg/NAME              # the packages you changed
python3 tests/lint/run.py        # fails on findings of Blood's linter that weren't there before
```

## Worth knowing about builds

`--release` is already the highest level of optimization. Link-time optimization gained nothing on TPC-H. Builds trained on
TPC-H were about 7% faster on TPC-H and no faster on TPC-DS (SF3 and SF2, local, 4 cores), so we don't use them.
