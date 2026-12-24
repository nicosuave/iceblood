# measure_bounds.py PARQUET [COLUMN]: what a BM25 top 10 has to read of its words' lists, by how block bounds are made and which lists are read whole.
# Needs only numpy and pyarrow. PARQUET is a file of texts, such as 4,000,000 comments of hn.py's table in one file. Words are runs of ASCII
# letters and digits, and bytes are estimates: rows and counts of a block of 128 at its widest number of bits.
import sys, concurrent.futures as cf
import numpy as np, pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq
BLOCK, WINDOW, PIECE, K1, B = 128, 4096, 65_536, 1.2, .75
QUERIES = ['garbage collector', 'the best database', 'python async performance', 'how to learn rust', 'postgres vacuum', 'the', 'what is the best way to store time series data']
texts = pq.read_table(sys.argv[1], columns=[sys.argv[2] if len(sys.argv) > 2 else 'text']).column(0); N = len(texts)

def count(pattern):
    some = [texts.slice(i, 125_000) for i in range(0, N, 125_000)]
    with cf.ThreadPoolExecutor(4) as p: return np.concatenate(list(p.map(lambda t: pc.fill_null(pc.count_substring_regex(t, pattern), 0).to_numpy(), some))).astype(np.int64)

def bits(x): return np.ceil(np.log2(np.maximum(x, 1) + 1))

length = count('[a-zA-Z0-9]+'); flat, slope = K1 * (1 - B), K1 * B / length.mean()
words = {w: count(rf'(?i)\b{w}\b') for w in sorted({w for q in QUERIES for w in q.split()})}

class List:
    def __init__(s, w):
        s.rows = np.flatnonzero(words[w]); n = words[w][s.rows]; size = length[s.rows]; idf = np.log(1 + (N - len(s.rows) + .5) / (len(s.rows) + .5))
        at = np.arange(0, len(s.rows), BLOCK); score = lambda n, size: idf - idf / (1 + n / (flat + slope * size))
        s.scores = score(n, size); s.true = np.maximum.reduceat(s.scores, at)
        s.loose = score(np.maximum.reduceat(n, at), np.minimum.reduceat(size, at))  # highest count with shortest text
        s.bytes = (np.maximum.reduceat(bits(np.diff(s.rows, prepend=-1)), at) + np.maximum.reduceat(bits(n), at)) * BLOCK / 8
        s.first, s.last = s.rows[at] // WINDOW, s.rows[np.minimum(at + BLOCK, len(s.rows)) - 1] // WINDOW

for q in QUERIES:
    lists = sorted((List(w) for w in q.split()), key=lambda l: l.scores.max()); total = np.zeros(N)
    for l in lists: total[l.rows] += l.scores
    bar = np.partition(total, -10)[-10]; whole = sum(l.bytes.sum() for l in lists)
    # Windows whose bounds reach the bar, had it been known from the start.
    top = np.zeros((len(lists), (N + WINDOW - 1) // WINDOW))
    for t, l in zip(top, lists):
        for a, b, x in zip(l.first, l.last, l.loose): t[a:b + 1] = np.maximum(t[a:b + 1], x)
    hot = top.sum(0) >= bar; before = np.concatenate([[0], np.cumsum(hot)])
    skipped = sum(l.bytes[before[l.last + 1] > before[l.first]].sum() for l in lists)
    # Lists that alone can't lift a row over the bar, read only in the blocks of rows that the others leave open.
    most = np.cumsum([l.scores.max() for l in lists]); few = int((most < bar).sum()); some = np.zeros(N)
    for l in lists[few:]: some[l.rows] += l.scores
    rows = np.flatnonzero((some > 0) & (some + (most[few - 1] if few else 0) >= bar))
    rest = sum(l.bytes[np.unique(np.minimum(np.searchsorted(l.rows, rows), len(l.rows) - 1) // BLOCK)].sum() for l in lists[:few])
    print(f'{q!r}: lists {whole / 1e3:,.0f} KB; blocks in windows that reach the bar {skipped / 1e3:,.0f} KB; '
          f'{few} lists only at {len(rows):,} candidates {(whole - sum(l.bytes.sum() for l in lists[:few])) / 1e3:,.0f} + {rest / 1e3:,.0f} KB; '
          f'pieces of lengths {len(np.unique(np.flatnonzero(hot) * WINDOW // PIECE))} of {-(-N // PIECE)}', end='')
    print(f'; blocks that reach it, by (highest count, shortest text) {(lists[0].loose >= bar).mean():.4f}, by their true best {(lists[0].true >= bar).mean():.4f}' if len(lists) == 1 else '', flush=True)
