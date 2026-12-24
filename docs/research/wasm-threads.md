# WebAssembly threads: what Blood is missing

As of 24 December 2026, from the source of Blood v0.0.22. The WebAssembly module runs one thread per session. Browsers can share one linear memory between workers on cross-origin isolated pages, and LLVM and `wasm-ld` can compile for that. Blood 0.0.22 can't, and its documentation says so: "WASM32: single-threaded (`Tasks.width() == 1`; `PoolTasks` runs inline with no OS threads)" (`skills/blood/references/language.md`). A package can't add the missing parts from outside.

## What is missing

| Part | Needed | Blood 0.0.22 |
|---|---|---|
| Target features | `+atomics`. Without it LLVM lowers atomic operations to plain loads and stores, and `wasm-ld` refuses shared memory | `emit_wasm_feature_attr` (`compiler/emit/cc/stage.blood`) knows `simd128`, `bulk-memory`, `mutable-globals`, `sign-ext` and `nontrapping-fptoint` only |
| Linking | `--shared-memory --import-memory --max-memory=N`, and exports of `__stack_pointer`, `__tls_base`, `__tls_size` and `__wasm_init_tls` | `link_wasm_args` (`compiler/drive_core/link_policy.blood`) passes none of them. A package's `ld_flags` may be `--export-memory`, `--allow-undefined`, `-L` |
| Allocator | A lock, or bins per thread | `push_freestanding_alloc_globals` (`compiler/llvm/runtime/freestanding.blood`) keeps the heap top, the free bins and their bitmap in plain globals without one |
| Waiting | `memory.atomic.wait32` and `memory.atomic.notify` behind the futex that `Mutex`, `Semaphore` and task parking use | Neither instruction occurs in the compiler, its runtime or `std` |
| Scheduler | `PoolTasks` that starts carriers through a host import, as [wasi-threads](https://github.com/WebAssembly/wasi-threads) does with `thread-spawn`, and a `width()` that the host sets | Runs forks inline |

The first four belong in the compiler and its runtime. A `Tasks` layer in `apps/web` could stand in for the last one, since the engine takes `std.tasks.Tasks` as an effect, but not without the others.

## What the module would need then

- **Isolation**: `SharedArrayBuffer` needs `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp` or `credentialless` on the page. Others keep the single-threaded module, so there would be two builds.
- **Network**: `fetch` responses arrive on the worker that asked, and `Atomics.wait` blocks that worker's event loop. JSPI can only suspend a worker that isn't parked in a lock. The event loops need workers of their own, or a worker that fetches for all and copies bodies into shared memory.
- **Memory**: one 4 GB address space for all workers, so spilled data should move out of it first, to JavaScript's heap or OPFS.

## The alternative without shared memory

Several module instances, each with its own memory, can read different files side by side. The engine has no plan that spans processes, so this needs partial aggregation and exchange between instances first: the same work as running on several machines.

## DuckDB-Wasm's threaded bundle

`duckdb-coi.wasm` 1.33.1-dev57.0 can't read Parquet, so there is nothing to compare with yet. It loads `parquet.duckdb_extension.wasm` for `wasm_threads` from extensions.duckdb.org, and instantiating that fails: `LinkError: Import "env" "memory": mismatch in shared state of memory, declared = 0, imported = 1`. `tests/wasm/run.py --engine duckdb --bundle coi` shows whether a later version can.

## Sources

[WebAssembly threads proposal](https://github.com/WebAssembly/threads/blob/main/proposals/threads/Overview.md), [Using WebAssembly threads from C, C++ and Rust](https://web.dev/articles/webassembly-threads), [Emscripten Wasm Workers](https://emscripten.org/docs/api_reference/wasm_workers.html), Blood v0.0.22.
