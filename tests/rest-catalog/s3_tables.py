"""s3_tables.py BIN: a table of Amazon S3 Tables that was loaded before is asked for by the place of its metadata, and only the ends of a new
metadata file are read. Runs a session and `iceblood serve` against ../writes/rest_catalog.py with the paths of S3 Tables, while other processes
change its tables. Ends with an error if an answer is old, if a table was loaded more often than it should have been, or if a refusal of that call
isn't the last one."""
import json, os, subprocess, sys, urllib.request
import unchanged
from unchanged import World, check, earlier, race, store

ARN = 'arn:aws:s3tables:us-east-1:123456789012:bucket/lake'


class Tables(World):
    """The same catalog behind the paths and signatures of S3 Tables."""
    def __init__(w, *a, uri='/iceberg', **mode):
        w.uri = uri
        super().__init__(*a, **mode)

    def attach(w):
        w.env |= {'AWS_ACCESS_KEY_ID': 'test', 'AWS_SECRET_ACCESS_KEY': 'test'}
        return (f"ATTACH '{ARN}' AS prod (TYPE iceberg, URI 'http://127.0.0.1:{w.cat}{w.uri}', AUTHORIZATION_TYPE 'sigv4', "
                "SIGV4_SERVICE 's3tables', SIGV4_REGION 'us-east-1')")

    def counts(w):
        d = json.load(urllib.request.urlopen(f'http://127.0.0.1:{w.cat}/iceberg/v1/stats'))
        return d['sent'], d['unchanged'], d['places'], d['refused']

    def during(w, do):
        """How often tables were loaded, found unchanged by their ETag, asked for by place, and that refused, while `do` ran."""
        a = w.counts(); do(); b = w.counts()
        return tuple(y - x for x, y in zip(a, b))

    def ranges(w, sql):
        """How many requests for metadata files the statements after the first of `sql` make, and the bytes of their answers."""
        out = w.home + '/profile.json'
        r = subprocess.run([w.binary, '--profile-output', out, sql], env=w.env, capture_output=True, text=True, timeout=60)
        if r.returncode: sys.exit(r.stderr)
        got = [int(x['http.response.body.size']) for line in list(open(out))[1:] for x in attributes(json.loads(line)) if x.get('url.full', '').endswith('.metadata.json')]
        return len(got), sum(got)


def attributes(s):
    if 'attributes' in s: yield s['attributes']
    for x in s.get('spans', []): yield from attributes(x)


def tables(w, name):
    count = 'select count(*) as n from t'
    w.run('create table t (a int); insert into t values (1), (2)')
    check(f'{name}: session', w.during(lambda: check('rows', w.run('; '.join([count] * 5)), ['n', '2'] * 5)), (1, 0, 4, 0))
    w.ask(count)
    check(f'{name}: server', w.during(lambda: [w.ask(count) for _ in range(5)]), (0, 0, 5, 0))
    for i in range(3, 6):
        w.run(f'insert into t values ({i})')
        # The answer that names another file is also what the query goes on with.
        check(f'{name}: after a change', w.during(lambda: check(f'{name}: rows after a change', w.ask(count), i)), (0, 0, 1, 0))
        check(f'{name}: and then', w.during(lambda: check(f'{name}: the same rows', w.ask(count), i)), (0, 0, 1, 0))
    w.run('alter table t add column b int; insert into t values (6, 7)')
    check(f'{name}: a new column', w.during(lambda: check(f'{name}: its value', w.ask('select max(b) from t'), 7)), (0, 0, 1, 0))
    # So much before the snapshots that the first bytes don't reach them. The middle is read too, and more of the ends next time.
    for i in (1, 2):
        w.run(f"alter table t add column {'c' * 90000}{i} int; insert into t (a, b) values (6, {7 + i})")
        check(f'{name}: a longer schema', w.during(lambda: check(f'{name}: its value', w.ask('select max(b) from t'), 7 + i)), (0, 0, 1, 0))
    w.run("drop table t; create table t (a varchar); insert into t values ('new')")
    check(f'{name}: a new table of the same name', w.during(lambda: check('its value', w.ask('select max(a) from t'), 'new')), (1, 0, 1, 0))
    check(f'{name}: it goes by its place too', w.during(lambda: w.ask('select max(a) from t')), (0, 0, 1, 0))
    w.run('drop table t')
    try: w.ask(count); check(f'{name}: a dropped table', 'answered', 'refused')
    except unchanged.urllib.error.HTTPError as e: check(f'{name}: a dropped table', b'no table' in e.read().lower() or 'said', True)


def ends(w):
    """A session that sees another's commits reads the two ends of each new metadata file."""
    w.run('create table e2 (a int); insert into e2 values (1)')
    n, read = w.ranges('select sum(a) from e2; insert into e2 values (2); select sum(a) from e2')
    # The file has 2,000 snapshots and more than a megabyte.
    check('ends: requests and whether they are small', (n, read < 200_000), (2, True))


def refused(w, name, asked):
    """The first refusal is the last. The tables are loaded as from any catalog."""
    count = 'select count(*) as n from t'
    w.run('create table t (a int); insert into t values (1), (2)')
    w.ask(count)
    before = w.counts()
    for i in range(3, 10):
        w.run(f'insert into t values ({i})')
        for _ in range(2): check(f'{name}: rows', w.ask(count), i)
    after = w.counts()
    check(f'{name}: refusals', after[3] - before[3], asked)


def main():
    with store() as at:
        for name, mode in (('small', {}), ('many snapshots', {'SNAPSHOTS': '1000'})):
            w = Tables(at, os.path.abspath(sys.argv[1]), S3TABLES='yes', **mode)
            try: tables(w, name); earlier(w, name); race(w); name == 'small' or ends(w)
            finally: w.close()
        for name, mode, uri, asked in (('refused at once', 'refused', '/iceberg', 1), ('refused later', '4', '/iceberg', 1), ('another address', 'yes', '/other', 0)):
            w = Tables(at, os.path.abspath(sys.argv[1]), uri=uri, S3TABLES=mode)
            try: refused(w, name, asked)
            finally: w.close()
    print('wrong:', unchanged.bad); sys.exit(unchanged.bad > 0)


if __name__ == '__main__': main()
