"""Whether two runs of a query agree, for gate.py and random_queries.py: rows in the order that its ORDER BY asks for, and errors by what they say.

Rows that tie on all sort keys may change places. `python3 same_rows.py` checks the functions below.
"""
import csv, re


def top_level(sql):
    """`sql` with everything in parentheses and quotes blanked, so that places stay the same."""
    out, depth, quote = [], 0, ''
    for c in sql:
        if quote: out.append(' '); quote = '' if c == quote else quote; continue
        if c in '\'"': quote = c; out.append(' '); continue
        depth -= c == ')'
        out.append(c if depth == 0 and c not in '()' else ' ')
        depth += c == '('
    return ''.join(out)


def sort_columns(sql, header):
    """Where the sort keys of `sql` are among the columns `header`. None without an ORDER BY, and [] if a key isn't a column of the result."""
    flat = top_level(sql)
    found = list(re.finditer(r'\border\s+by\b', flat, re.I))
    if not found: return None
    start = found[-1].end()
    stop = re.search(r'\b(?:limit|offset|fetch)\b|;', flat[start:], re.I)
    end = start + stop.start() if stop else len(flat)
    cuts = [start, *(start + m.start() + 1 for m in re.finditer(',', flat[start:end])), end + 1]
    names, out = [h.lower() for h in header], []
    for a, b in zip(cuts, cuts[1:]):
        key = re.sub(r'(?:\s+(?:asc|desc))?(?:\s+nulls\s+(?:first|last))?\s*$', '', sql[a:min(b - 1, end)].strip(), flags=re.I).strip().lower()
        name = key.split('.')[-1].strip('"')
        if key.isdigit() and 0 < int(key) <= len(names): out.append(int(key) - 1)
        elif names.count(name) == 1: out.append(names.index(name))
        else: return []
    return out


def rows_of(text):
    """The header and the rows of an answer as CSV, without the times of --stats."""
    rows = list(csv.reader(l for l in text.splitlines() if not l.startswith('time_us=')))
    return (rows[0], rows[1:]) if rows else ([], [])


def keys_of(rows, at): return [tuple(r[k] for k in at) for r in rows]


def same_order(sql, want, got):
    """Whether the sort keys of two answers of `sql` follow each other alike. Keys that can't be seen allow no other order at all."""
    (header, a), (_, b) = rows_of(want), rows_of(got)
    at = sort_columns(sql, header)
    if at is None: return True
    return keys_of(a, at) == keys_of(b, at) if at else a == b


def same_rows(sql, want, got):
    (h, a), (g, b) = rows_of(want), rows_of(got)
    return h == g and sorted(a) == sorted(b) and same_order(sql, want, got)


def reason(stderr):
    """What an error says, without who says it, where in the statement, and with which values: these may depend on which row is met first."""
    lines = [l for l in stderr.splitlines() if re.search(r'\berror\b|^iceblood:', l, re.I)] or stderr.splitlines()[-1:]
    text = lines[-1].lower() if lines else ''
    while True:
        less = re.sub(r'^\s*(?:iceblood|error|distributed worker|worker|query failed|[a-z ]*error)\s*:\s*', '', text)
        if less == text: break
        text = less
    return re.sub(r"'[^']*'|-?\d+(?:\.\d+)?|\bat line\b.*", '?', text).strip()


def same_errors(want, got): return reason(want) == reason(got) != ''


def check():
    q = "SELECT a, (SELECT max(x) FROM u ORDER BY 1) AS b FROM t WHERE c = 'order by z' ORDER BY b DESC NULLS LAST, t.a LIMIT 3"
    assert sort_columns(q, ['a', 'b']) == [1, 0]
    assert sort_columns('SELECT a FROM (SELECT a FROM t ORDER BY a)', ['a']) is None
    assert sort_columns('SELECT a FROM t ORDER BY a + 1', ['a']) == [] and sort_columns('SELECT a FROM t ORDER BY 1;', ['a']) == [0]
    one, tied, back = 'k,v\n1,x\n1,y\n2,z\n', 'k,v\n1,y\n1,x\n2,z\n', 'k,v\n2,z\n1,x\n1,y\n'
    assert same_rows('select k, v from t order by k', one, tied) and not same_rows('select k, v from t order by k', one, back)
    assert same_rows('select k, v from t', one, back) and not same_rows('select k, v from t order by k + 0', one, tied)
    assert not same_rows('select k, v from t', one, 'k,v\n1,x\n2,z\n')
    assert same_errors("iceblood: division by zero in row 3", "iceblood: distributed worker: division by zero in row 9")
    assert not same_errors("iceblood: division by zero", "iceblood: distributed worker: connection lost") and not same_errors('', '')


if __name__ == '__main__': check(); print('ok')
