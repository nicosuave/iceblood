"""Takes SQL text apart into statements, for a server, which runs one for each request."""

import re
from typing import List, NamedTuple

TOKEN = re.compile(
    r"""
      (?P<blank> \s+ | --[^\n]* | /\*.*?\*/ )
    | [eE]'(?: [^'\\] | \\. | '' )*'
    | '(?: [^'] | '' )*'
    | "(?: [^"] | "" )*"
    | \$(?P<tag> (?: [A-Za-z_]\w* )? )\$ .*? \$(?P=tag)\$
    | (?P<end> ; )
    | (?P<word> \w+ )
    | .
    """,
    re.VERBOSE | re.DOTALL,
)
# After these the next word says what is changed.
OBJECT_VERBS = ("CREATE", "ALTER", "DROP", "COMMENT")
FILLER = ("OR", "REPLACE", "TEMP", "TEMPORARY", "ON")


class Statement(NamedTuple):
    sql: str
    # `INSERT`, `CREATE TABLE`
    verb: str


def split(text: str) -> List[Statement]:
    """The statements of `text`, without the semicolons. Each keeps its place in lines, for the positions in errors."""
    found = []
    start, words, empty = 0, [], True

    def finish(end):
        if not empty:
            before = text.count("\n", 0, start)
            verb = words[:2] if words and words[0] in OBJECT_VERBS else words[:1]
            found.append(Statement("\n" * before + text[start:end], " ".join(verb)))

    for token in TOKEN.finditer(text):
        if token["end"]:
            finish(token.start())
            start, words, empty = token.end(), [], True
        elif token["blank"] is None:
            empty = False
            if token["word"] and len(words) < 2 and (word := token["word"].upper()) not in FILLER:
                words.append(word)
    finish(len(text))
    return found
