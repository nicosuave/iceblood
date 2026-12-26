"""Compares the sort keys of every collation with DuckDB's, byte for byte: `icu_sort_key(text, collation)`.

    collation_keys.py BINARY [SEED] [TEXTS]

First every character alone, by every collation, then TEXTS random texts of each: letters of many scripts, the characters and pairs
that languages change, and marks in any order. Then language tags with every setting. Exits with 1 if a key differs.
"""
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

binary, seed, count = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 400
rng = random.Random(seed)
duck = duckdb.connect()
duck.execute("load icu")
OWN = ("nocase", "noaccent", "nfc", "icu_noaccent", "nso_x")
names = [r[0] for r in duck.execute("select collation_name from pragma_collations() t(collation_name) order by 1").fetchall() if r[0] not in OWN]
# What languages write as one letter, or sort apart.
GROUPS = "ch ll lj nj dž dz dzs cs sz zs gy ny ty ly rr ng aa ae oe ue ss th dd ff nn mb nd nj ts tʻ ij IJ ʼn d' l' gb kp ɓ ƙ ŋ ẹ ọ ṣ å ä ö ü æ ø œ ß ı İ ğ ş ç ñ č š ž đ ć ł ż ź ő ű ț ş ă â î ê ô ơ ư ậ ể ở й ё ў ґ є і ї ђ ј љ њ ћ џ ҕ қ ө ү ұ һ ә ӏ α ά ἄ ΐ ϋ ώ Ω א שׁ בּ ك ی ي ى ة ه ە ۀ ں ٹ پ چ ژ گ क क़ ष ज्ञ क्ष ं ः ড় য় ৎ ਸ਼ ஔ க் க்ஷ ಕ್ಷ ക്‍ ൾ ක් ක්ෂ ก เก แก ไก่ ເກ ທ ក្ក ក៏ က္က ကွ ཀྵ ག། აბ ა ա ու և ሀ ሐ あ ア ァ ー カー が か゛ ゝ ゞ ｶﾞ 가 각 ㄱ 한 中 国 國 龍 龙 𠀀 㐀 一 丁 ㊥ ﬁ ² ½ ™ № € $ - ' ’ _ . , ! 😀 👩‍👩‍👧 1 ٣ ३ ".split()
MARKS = "\u0300\u0301\u0302\u0303\u0304\u0306\u0307\u0308\u0309\u030a\u030c\u0316\u031b\u0323\u0327\u0328\u0331\u0338\u0345\u05b8\u064b\u0651\u093c\u094d\u0e48\u3099\u200d\u200c"


def text():
    out = []
    for _ in range(rng.randrange(9)):
        k = rng.random()
        if k < .3: s = rng.choice("abcdefghijklmnopqrstuvwxyz ABCNOSZ-")
        elif k < .75: s = rng.choice(GROUPS)
        elif k < .9: s = "".join(rng.choices(MARKS, k=rng.randrange(1, 4)))
        else: s = chr(rng.choice([rng.randrange(0x20, 0x3000), rng.randrange(0x3000, 0xd800), rng.randrange(0xe000, 0x32000)]))
        out.append(rng.choice([str, str, str.upper, str.title])(s))
    s = "".join(out) * (rng.randrange(20, 60) if rng.random() < .02 else 1)
    return s.replace("\0", "")


def ours(sql):
    r = subprocess.run([binary, "--no-init", sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[:500])
    return r.stdout.split("\n")[1:-1]


bad = 0


def compare(what, collations, source, name):
    """Compares the keys of the rows of `source`, first a digest for each part of them."""
    global bad
    grid = "(" + " union all ".join(f"select '{c}' as c, i, s, icu_sort_key(s, '{c}') as k from {source}" for c in collations) + ")"
    parts = f"select c || ' ' || (i // 4096) as part, md5(string_agg(k, ',' order by i)) as d from {grid} group by all order by all"
    mine, theirs = ours(parts), [f"{a},{b}" for a, b in duck.execute(parts).fetchall()]
    wrong = [b.rsplit(",", 1)[0] for a, b in zip(mine, theirs) if a != b]
    for p in wrong[:6]:
        c, k = p.split(" ")
        rows = f"select '{c} ' || i || ' ' || icu_sort_key(s, '{c}') from {source} where i // 4096 = {k} order by i"
        for a, (b,) in list(p for p in zip(ours(rows), duck.execute(rows).fetchall()) if p[0] != p[1][0])[:3]:
            s = duck.execute(f"select s from {source} where i = {b.split(' ')[1]}").fetchone()[0]
            print(f"{what} {c}: {s!r} {[hex(ord(x)) for x in s]}\n    ours   {a.split(' ')[2]}\n    DuckDB {b.split(' ')[2]}")
    bad += len(wrong) + abs(len(mine) - len(theirs))
    print(f"{what}: {len(collations)} collations, {len(theirs)} digests of {name}, {len(wrong)} differ")


chars = "(select i, chr(i::integer) as s from range(1, 205000) t(i) where i not between 55296 and 57343) chars"
compare("characters", names, chars, "all characters")
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "texts.parquet"
    duck.execute("create table texts (i bigint, s varchar)")
    duck.executemany("insert into texts values (?, ?)", list(enumerate(text() for _ in range(count * 20))))
    duck.execute(f"copy texts to '{path}'")
    compare("texts", names, f"'{path}' texts", f"{count * 20} random texts")
    settings = {"ka": ["shifted", "noignore"], "ks": ["level1", "level2", "level3", "level4", "identic"], "kf": ["upper", "lower", "false"], "kv": ["space", "punct", "symbol", "currency"], "kc": ["true", "false"], "kb": ["true", "false"], "kk": ["true", "false"]}
    tags = set()
    while len(tags) < 120:
        keys = rng.sample(sorted(settings), rng.randrange(1, 6))
        tags.add(rng.choice(["und", "en", "de", "sv-SE", "fr-CA", "da", "ja", "zh", "hu", "el", "cu", "th"]) + "-u-" + "-".join(f"{k}-{rng.choice(settings[k])}" for k in keys))
    compare("tags", sorted(tags), f"'{path}' texts", f"{count * 20} random texts")
sys.exit(1 if bad else 0)
