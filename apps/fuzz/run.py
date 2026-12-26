"""run.py TARGET.. [--seconds N] [--jobs N] [--asan] [--no-build] [--work DIR], or run.py TARGET FILE: README.md explains both."""
import argparse, collections, concurrent.futures, os, pathlib, re, resource, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
TARGETS = ['parquet', 'table_parquet', 'table_orc', 'table_avro', 'position_deletes', 'equality_deletes', 'vector', 'list_of_manifests', 'one_manifest', 'table_metadata',
           'sql_text', 'sql_run', 'accents_text', 'accents_run', 'csv', 'json', 'arrow', 'http', 'answers', 'catalog', 'changes', 'copies', 'commits', 'adbc']
# These are in packages of their own, without the engine.
CODECS = ['snappy', 'lz4', 'zstd']
PROTOCOL = ['mcp', 'edits', 'notebook', 'tokens', 'http2', 'hpack']
# An input of a few kilobytes needs none of these.
LIMITS = ['-timeout=10', '-rss_limit_mb=2500', '-malloc_limit_mb=1500']

def program(work, target): return work / ('fuzz_codecs' if target in CODECS else 'fuzz_protocol' if target in PROTOCOL else 'fuzz')

def build(work, package, asan):
    """Links `package` with libFuzzer. The store is apart, since its objects have coverage counters in them."""
    store, lib = work / 'store', work / f'lib{package}.a'
    subprocess.run(['blood', 'build', package, '--release', '--emit', 'staticlib', '--db', store, '-o', lib] + ['--asan'] * asan, cwd=ROOT, env={**os.environ, 'BLOOD_CC': str(HERE / 'cc.sh')}, check=True)
    subprocess.run(['clang', '-fsanitize=fuzzer' + ',address' * asan, lib, '-lm', '-lpthread', '-ldl', '-o', work / package], check=True)

def environment(work, target):
    return {**os.environ, 'FUZZ_TARGET': target, 'FUZZ_FIXTURE': str(work / f'{target}.seeds.fixture'), 'ASAN_OPTIONS': 'detect_leaks=0:allocator_may_return_null=0'}

def seeds(work, target):
    subprocess.run([sys.executable, HERE / 'seeds.py', target, work / f'{target}.seeds'], check=True, stdout=subprocess.DEVNULL)

def failure(work, target, file):
    """The first line that says why `file` fails, or None."""
    try: done = subprocess.run([program(work, target), *LIMITS, file], env=environment(work, target), capture_output=True, timeout=60)
    except subprocess.TimeoutExpired: return 'no end within 60 s'
    if done.returncode == 0: return None
    for line in done.stderr.decode(errors='replace').splitlines():
        # A trap comes before the abort that it causes.
        if re.match(r'trap|.*ERROR: (libFuzzer|AddressSanitizer)', line): return re.sub(r'==\d+==|0x[0-9a-f]+|: (Success|No such file or directory)$', '', line).strip()
    return f'exit status {done.returncode}'

def hunt(work, target, seconds, jobs):
    """Fuzzes `target` on from what earlier runs found, and gives a line and whether any input failed."""
    corpus, found = work / f'{target}.corpus', work / f'{target}.found'
    for d in (corpus, found): d.mkdir(exist_ok=True)
    how = [f'-dict={work / f"{target}.seeds.dict"}'] if (work / f'{target}.seeds.dict').exists() else []
    log = work / f'{target}.log'
    with open(log, 'w') as out:
        # Each child is a process of its own, so that one failure doesn't end the run.
        subprocess.run([program(work, target), corpus, work / f'{target}.seeds', f'-fork={jobs}', '-ignore_crashes=1', '-ignore_timeouts=1', '-ignore_ooms=1', '-print_funcs=0', f'-max_total_time={seconds}', f'-artifact_prefix={found}/', *how, *LIMITS],
                       env=environment(work, target), stdout=out, stderr=out)
    runs = re.findall(r'^#(\d+): cov: (\d+)', log.read_text(errors='replace'), re.M)
    kinds = collections.defaultdict(list)
    for f in sorted(found.iterdir(), key=lambda f: f.stat().st_size)[:200]:
        why = failure(work, target, f)
        if why: kinds[why].append(f)
    # A run that never started has no such line.
    return '\n'.join([f'{"FAILED" if kinds or not runs else "ok"} {target}: ' + (f'{runs[-1][0]} inputs, {runs[-1][1]} edges' if runs else f'nothing ran, see {log}')] + [f'  {len(fs)} x {why}\n    {fs[0]}' for why, fs in kinds.items()]), bool(kinds) or not runs

def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('what', nargs='+', help='targets, or `all`, or a target and one input to run again')
    a.add_argument('--seconds', type=int, default=60)
    a.add_argument('--jobs', type=int, default=os.cpu_count(), help='processes: divided over the targets')
    a.add_argument('--asan', action='store_true', help='also find reads and writes outside of memory')
    a.add_argument('--no-build', action='store_true')
    a.add_argument('--work', type=pathlib.Path, default=pathlib.Path(os.environ.get('TMPDIR', '/tmp')) / 'iceblood-fuzz')
    o = a.parse_args()
    again = o.what[1] if len(o.what) == 2 and o.what[1] not in TARGETS + CODECS + PROTOCOL else None
    targets = TARGETS + CODECS + PROTOCOL if o.what == ['all'] else o.what[:1] if again else o.what
    if unknown := set(targets) - set(TARGETS + CODECS + PROTOCOL): sys.exit(f'no target {", ".join(unknown)}; there are {", ".join(TARGETS + CODECS + PROTOCOL)}')
    # Coverage counters and AddressSanitizer make frames several times as large, and what limits the depth of nesting goes by the usual ones.
    soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
    for want in (128 << 20, 64 << 20):
        if soft >= want: break
        try:
            resource.setrlimit(resource.RLIMIT_STACK, (want if hard == resource.RLIM_INFINITY else min(want, hard), hard))
            break
        except ValueError:
            pass
    work = o.work.resolve() / ('asan' if o.asan else 'plain')
    work.mkdir(parents=True, exist_ok=True)
    for package in dict.fromkeys(program(work, t).name for t in targets):
        if not o.no_build: build(work, package, o.asan)
    for t in targets: seeds(work, t)
    if again:
        sys.exit(subprocess.run([program(work, targets[0]), *LIMITS, again], env={**environment(work, targets[0]), 'FUZZ_SHOW': '1'}).returncode)
    bad = False
    with concurrent.futures.ThreadPoolExecutor(min(o.jobs, len(targets))) as pool:
        for done in concurrent.futures.as_completed([pool.submit(hunt, work, t, o.seconds, max(1, o.jobs // len(targets))) for t in targets]):
            line, failed = done.result()
            print(line, flush=True)
            bad |= failed
    sys.exit(bad)

if __name__ == '__main__': main()
