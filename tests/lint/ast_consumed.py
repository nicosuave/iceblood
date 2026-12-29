#!/usr/bin/env python3
"""Static AST consumption lint for pkg/sql/*.blood.

Parses every `pub struct` (pub fields) and `pub enum` (variants and struct-variant
fields) declared in `pkg/sql/*.blood` and verifies that each item is actually
consumed (read or matched without `..`/`_`) outside `pkg/sql/` — primarily in
`pkg/engine/`.

Usage:
    python3 tests/lint/ast_consumed.py [--all] [--verbose]
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import pathlib
import sys
from typing import Dict, List, Optional, Set, Tuple

ROOT = pathlib.Path(__file__).resolve().parents[2]
SQL_DIR = ROOT / "pkg" / "sql"
ENGINE_DIR = ROOT / "pkg" / "engine"

# Explicitly ignored items: ONLY genuinely unused location metadata, internal
# `pkg/sql` lowering/rewriting structs/flags consumed by `Filling`/`Swap`/`Parser`,
# or negation-represented enum variants verified against source code.
# NEVER add real parsed SQL clauses, flags, or options here unless they are
# genuinely lowered before `pkg/engine` sees the AST!
IGNORED: Dict[str, str] = {
    # --- Location metadata (`at: u64` byte offsets not read by pkg/engine) ---
    "Conflict.at": "byte-offset location metadata (remapped in pkg/sql/filled.blood, not read by pkg/engine)",
    "CreateTrigger.at": "byte-offset location metadata (set in pkg/sql/trigger.blood:79, never read)",
    "Keeping.Option.at": "byte-offset location metadata (skipped via `..` in pkg/engine/kept.blood)",
    "Keeping.ResetOption.at": "byte-offset location metadata (skipped via `..` in pkg/engine/kept.blood)",
    "Keeping.CreateMacro.at": "byte-offset location metadata (skipped via `..` in pkg/engine/kept.blood)",
    "Keeping.CreateType.at": "byte-offset location metadata (skipped via `..` in pkg/engine/kept.blood)",
    "Keeping.CreateSequence.at": "byte-offset location metadata (skipped via `..` in pkg/engine/numbered.blood)",
    "SessionStep.CreateSecret.at": "byte-offset location metadata (skipped via `..` in pkg/engine/attach.blood:156)",
    # --- Lowered in pkg/sql/filled.blood before pkg/engine sees the AST ---
    "Call.built_in": "consumed in pkg/sql/filled.blood to bypass macro expansion for system.main.f()",
    "OrderItem.usual": "consumed in pkg/sql/filled.blood to apply default_order when ASC/DESC omitted",
    "Dividing.loose": "consumed in pkg/sql/dividing.blood & filled.blood to rewrite / when error_on_division_by_zero=false",
    "Dividing.strict": "consumed in pkg/sql/dividing.blood & filled.blood to rewrite / when ieee_floating_point_ops=false",
    "Dividing.whole": "consumed in pkg/sql/dividing.blood & filled.blood to rewrite / when integer_division=true",
    "NullOrder.First": "consumed in pkg/sql/filled.blood to apply default_null_order",
    "NullOrder.AsLeast": "consumed in pkg/sql/filled.blood to apply default_null_order",
    "NullOrder.AsGreatest": "complement of First/AsLeast in pkg/sql/filled.blood:152,416 when Option<NullOrder> is .Some",
    "Kept.database": "consumed in pkg/sql/filled.blood for current_database()",
    "Kept.schema": "consumed in pkg/sql/filled.blood & kept_names.blood for current_schema()",
    "Kept.schemas": "consumed in pkg/sql/filled.blood for current_schemas()",
    "Kept.asked": "consumed in pkg/sql/filled.blood for current_query()",
    "Macro.forms": "consumed in pkg/sql/filled.blood, kept.blood & session_views.blood",
    "MacroForm.params": "consumed in pkg/sql/filled.blood, macro_checks.blood & session_views.blood",
    "MacroForm.value": "consumed in pkg/sql/filled.blood & macro_checks.blood",
    "MacroForm.query": "consumed in pkg/sql/filled.blood, kept.blood & session_views.blood",
    "MacroForm.text": "consumed in pkg/sql/session_views.blood:39 for duckdb_functions() macro_definition",
    "MacroParam.name": "consumed in pkg/sql/filled.blood, macro_checks.blood & session_views.blood",
    "MacroParam.typ": "consumed in pkg/sql/filled.blood & session_views.blood",
    "MacroParam.usual": "consumed in pkg/sql/filled.blood & macro_checks.blood",
    # --- Internal pkg/sql rewriter/parser helper structs ---
    "Filling.filled": "internal pkg/sql/filled.blood dirty flag tracking whether expansion modified the tree",
    "Creation.temp": "parser-internal helper struct passed from Parser.create to Parser.create_sequence (pkg/sql/sequences.blood)",
    "Creation.replace": "parser-internal helper struct passed from Parser.create to Parser.create_sequence (pkg/sql/sequences.blood)",
    "Swap.one": "consumed by pkg/sql/reworded.blood Swap.over() called from pkg/engine",
    "Swap.all": "consumed by pkg/sql/reworded.blood Swap.over() called from pkg/engine",
    "Swap.called": "consumed by pkg/sql/reworded.blood Swap.over() called from pkg/engine",
    "Swap.calls": "consumed by pkg/sql/reworded.blood Swap.over() called from pkg/engine",
    "Swap.aside": "consumed by pkg/sql/reworded.blood Swap.over() called from pkg/engine",
    # --- Negation-represented enum variant in pkg/engine ---
    "MatchRows.Some": "ALL ROWS PER MATCH represented by one=false, empty=false, unmatched=false in pkg/engine/match.blood:128",
}

# ---------------------------------------------------------------------------
# Tokenizer (handles comments, char literals, and string interpolation `${...}`)
# ---------------------------------------------------------------------------

Token = Tuple[str, str, int]  # (kind, text, line)

TWO_CHAR_OPS = {"..", "=>", "==", "!=", "<=", ">=", "&&", "||", "->", "??", "::", "+=", "-=", "*=", "/="}


def tokenize(source: str) -> List[Token]:
    """Tokenize Blood source, recursively tokenizing `${...}` inside strings."""
    tokens: List[Token] = []
    n = len(source)
    i = 0
    line = 1

    def scan(stop_on_rbrace: bool = False) -> None:
        nonlocal i, line
        brace_depth = 0
        while i < n:
            c = source[i]
            if c == "\n":
                line += 1
                i += 1
                continue
            if c in " \t\r":
                i += 1
                continue
            # Line comment
            if c == "/" and i + 1 < n and source[i + 1] == "/":
                i += 2
                while i < n and source[i] != "\n":
                    i += 1
                continue
            # Block comment (nested)
            if c == "/" and i + 1 < n and source[i + 1] == "*":
                depth = 1
                i += 2
                while i < n and depth > 0:
                    if source[i] == "\n":
                        line += 1
                        i += 1
                    elif source[i] == "/" and i + 1 < n and source[i + 1] == "*":
                        depth += 1
                        i += 2
                    elif source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                        depth -= 1
                        i += 2
                    else:
                        i += 1
                continue
            # String literal (with ${...} interpolation)
            if c == '"':
                start_line = line
                i += 1
                buf = ['"']
                while i < n and source[i] != '"':
                    ch = source[i]
                    if ch == "\\" and i + 1 < n:
                        buf.append(source[i : i + 2])
                        if source[i + 1] == "\n":
                            line += 1
                        i += 2
                        continue
                    if ch == "$" and i + 1 < n and source[i + 1] == "{":
                        # Flush partial string, emit synthetic interpolation tokens
                        tokens.append(("STRING", "".join(buf) + '"', start_line))
                        buf = ['"']
                        i += 2
                        tokens.append(("SYM", "(", line))
                        scan(stop_on_rbrace=True)
                        tokens.append(("SYM", ")", line))
                        continue
                    if ch == "$" and i + 1 < n and (source[i + 1].isalpha() or source[i + 1] == "_"):
                        # Simple `$ident` interpolation in Blood strings!
                        j = i + 1
                        while j < n and (source[j].isalnum() or source[j] == "_"):
                            j += 1
                        ident = source[i + 1 : j]
                        tokens.append(("STRING", "".join(buf) + '"', start_line))
                        buf = ['"']
                        tokens.append(("SYM", "(", line))
                        tokens.append(("IDENT", ident, line))
                        tokens.append(("SYM", ")", line))
                        i = j
                        continue
                    if ch == "\n":
                        line += 1
                    buf.append(ch)
                    i += 1
                if i < n and source[i] == '"':
                    i += 1
                buf.append('"')
                tokens.append(("STRING", "".join(buf), start_line))
                continue
            # Char literal
            if c == "'":
                start_line = line
                i += 1
                buf = ["'"]
                while i < n and source[i] != "'":
                    if source[i] == "\\" and i + 1 < n:
                        buf.append(source[i : i + 2])
                        i += 2
                    else:
                        if source[i] == "\n":
                            line += 1
                        buf.append(source[i])
                        i += 1
                if i < n and source[i] == "'":
                    i += 1
                buf.append("'")
                tokens.append(("CHAR", "".join(buf), start_line))
                continue
            # Identifier / keyword
            if c.isalpha() or c == "_":
                j = i + 1
                while j < n and (source[j].isalnum() or source[j] == "_"):
                    j += 1
                tokens.append(("IDENT", source[i:j], line))
                i = j
                continue
            # Number
            if c.isdigit():
                j = i + 1
                while j < n and (source[j].isalnum() or source[j] == "_"):
                    j += 1
                tokens.append(("NUMBER", source[i:j], line))
                i = j
                continue
            # Braces for interpolation termination
            if stop_on_rbrace:
                if c == "{":
                    brace_depth += 1
                elif c == "}":
                    if brace_depth == 0:
                        i += 1
                        return
                    brace_depth -= 1
            # Two-char symbols
            if i + 1 < n and source[i : i + 2] in TWO_CHAR_OPS:
                tokens.append(("SYM", source[i : i + 2], line))
                i += 2
                continue
            tokens.append(("SYM", c, line))
            i += 1

    scan(stop_on_rbrace=False)
    return tokens


# ---------------------------------------------------------------------------
# AST Declaration Parsing for pkg/sql/*.blood
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class FieldDecl:
    name: str
    typ: str
    file: str
    line: int


@dataclasses.dataclass
class StructDecl:
    name: str
    fields: Dict[str, FieldDecl]
    file: str
    line: int


@dataclasses.dataclass
class VariantDecl:
    name: str
    kind: str  # "unit", "tuple", "struct"
    tuple_types: List[str]
    fields: Dict[str, FieldDecl]
    file: str
    line: int


@dataclasses.dataclass
class EnumDecl:
    name: str
    variants: Dict[str, VariantDecl]
    file: str
    line: int


def find_matching(tokens: List[Token], start: int, open_sym: str, close_sym: str) -> int:
    depth = 0
    for idx in range(start, len(tokens)):
        if tokens[idx][0] == "SYM":
            if tokens[idx][1] == open_sym:
                depth += 1
            elif tokens[idx][1] == close_sym:
                depth -= 1
                if depth == 0:
                    return idx
    return len(tokens) - 1


def parse_type_tokens(tokens: List[Token], i: int, stop_syms: Set[str]) -> Tuple[str, int]:
    """Read a Blood type expression starting at index i."""
    parts: List[str] = []
    angle = 0
    paren = 0
    bracket = 0
    while i < len(tokens):
        kind, text, _ = tokens[i]
        if angle == 0 and paren == 0 and bracket == 0:
            if kind == "SYM" and text in stop_syms:
                break
            if kind == "IDENT" and text in ("fails", "needs", "where", "if", "pub", "priv"):
                break
        if kind == "SYM":
            if text == "<":
                angle += 1
            elif text == ">":
                if angle == 0 and ">" in stop_syms:
                    break
                angle = max(0, angle - 1)
            elif text == "(":
                paren += 1
            elif text == ")":
                if paren == 0:
                    break
                paren -= 1
            elif text == "[":
                bracket += 1
            elif text == "]":
                if bracket == 0:
                    break
                bracket -= 1
            elif text == "}" and angle == 0 and paren == 0 and bracket == 0:
                break
        parts.append(text)
        i += 1
    return "".join(parts), i


def skip_default_expr(tokens: List[Token], i: int, end: int) -> int:
    """Skip `= <default_expr>` until `,` or `}` at depth 0."""
    p = b = k = 0
    while i < end:
        kind, text, _ = tokens[i]
        if kind == "SYM":
            if text == "(":
                p += 1
            elif text == ")":
                p = max(0, p - 1)
            elif text == "[":
                b += 1
            elif text == "]":
                b = max(0, b - 1)
            elif text == "{":
                k += 1
            elif text == "}":
                if p == 0 and b == 0 and k == 0:
                    break
                k = max(0, k - 1)
            elif text == "," and p == 0 and b == 0 and k == 0:
                return i + 1
        i += 1
    return i


def parse_struct_fields(
    tokens: List[Token], start: int, end: int, rel_file: str, only_pub: bool = True
) -> Dict[str, FieldDecl]:
    fields: Dict[str, FieldDecl] = {}
    i = start
    while i < end:
        kind, text, line = tokens[i]
        if kind == "SYM" and text == ",":
            i += 1
            continue
        vis = None
        if kind == "IDENT" and text in ("pub", "priv"):
            vis = text
            i += 1
            if i >= end:
                break
            kind, text, line = tokens[i]
        if kind == "IDENT" and i + 1 < end and tokens[i + 1] == ("SYM", ":", tokens[i + 1][2]):
            fname = text
            fline = line
            i += 2
            typ, i = parse_type_tokens(tokens, i, {",", "=", "}"})
            if i < end and tokens[i][0] == "SYM" and tokens[i][1] == "=":
                i = skip_default_expr(tokens, i + 1, end)
            elif i < end and tokens[i][0] == "SYM" and tokens[i][1] == ",":
                i += 1
            if not only_pub or vis == "pub":
                fields[fname] = FieldDecl(name=fname, typ=typ, file=rel_file, line=fline)
        else:
            i += 1
    return fields


def parse_enum_variants(tokens: List[Token], start: int, end: int, rel_file: str) -> Dict[str, VariantDecl]:
    variants: Dict[str, VariantDecl] = {}
    i = start
    while i < end:
        kind, text, line = tokens[i]
        if kind == "SYM" and text == ",":
            i += 1
            continue
        if kind == "IDENT":
            vname = text
            vline = line
            i += 1
            if i < end and tokens[i][0] == "SYM" and tokens[i][1] == "{":
                close = find_matching(tokens, i, "{", "}")
                vfields = parse_struct_fields(tokens, i + 1, close, rel_file, only_pub=False)
                variants[vname] = VariantDecl(
                    name=vname, kind="struct", tuple_types=[], fields=vfields, file=rel_file, line=vline
                )
                i = close + 1
            elif i < end and tokens[i][0] == "SYM" and tokens[i][1] == "(":
                close = find_matching(tokens, i, "(", ")")
                ttypes: List[str] = []
                j = i + 1
                while j < close:
                    t, j = parse_type_tokens(tokens, j, {",", ")"})
                    if t:
                        ttypes.append(t)
                    if j < close and tokens[j][0] == "SYM" and tokens[j][1] == ",":
                        j += 1
                variants[vname] = VariantDecl(
                    name=vname, kind="tuple", tuple_types=ttypes, fields={}, file=rel_file, line=vline
                )
                i = close + 1
            else:
                variants[vname] = VariantDecl(
                    name=vname, kind="unit", tuple_types=[], fields={}, file=rel_file, line=vline
                )
            if i < end and tokens[i][0] == "SYM" and tokens[i][1] == ",":
                i += 1
        else:
            i += 1
    return variants


def parse_sql_decls() -> Tuple[Dict[str, StructDecl], Dict[str, EnumDecl]]:
    structs: Dict[str, StructDecl] = {}
    enums: Dict[str, EnumDecl] = {}
    for path in sorted(SQL_DIR.glob("*.blood")):
        if path.name.endswith("_tests.blood") or path.name == "package.blood":
            continue
        rel = str(path.relative_to(ROOT))
        tokens = tokenize(path.read_text())
        i = 0
        n = len(tokens)
        depth = 0
        while i < n:
            kind, text, line = tokens[i]
            if kind == "SYM" and text == "{":
                depth += 1
                i += 1
                continue
            if kind == "SYM" and text == "}":
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth == 0 and kind == "IDENT" and text == "pub" and i + 2 < n:
                nxt = tokens[i + 1][1]
                if nxt in ("struct", "enum") and tokens[i + 2][0] == "IDENT":
                    name = tokens[i + 2][1]
                    decl_line = tokens[i + 2][2]
                    j = i + 3
                    while j < n and not (tokens[j][0] == "SYM" and tokens[j][1] == "{"):
                        j += 1
                    if j < n:
                        close = find_matching(tokens, j, "{", "}")
                        if nxt == "struct":
                            fields = parse_struct_fields(tokens, j + 1, close, rel, only_pub=True)
                            structs[name] = StructDecl(name=name, fields=fields, file=rel, line=decl_line)
                        else:
                            variants = parse_enum_variants(tokens, j + 1, close, rel)
                            enums[name] = EnumDecl(name=name, variants=variants, file=rel, line=decl_line)
                        i = close + 1
                        continue
            i += 1
    return structs, enums


# ---------------------------------------------------------------------------
# Lightweight Type Representation & Package Index
# ---------------------------------------------------------------------------

# Normalized type:
#   ("sql", TypeName)
#   ("local", PkgName, TypeName)
#   ("Vec", inner)
#   ("Option", inner)
#   ("Tuple", (t1, t2, ...))
#   None (unknown / primitive)
TypeObj = Optional[tuple]


def split_top_level(s: str, sep: str) -> List[str]:
    out: List[str] = []
    cur: List[str] = []
    a = p = b = 0
    for ch in s:
        if ch == "<":
            a += 1
        elif ch == ">":
            a = max(0, a - 1)
        elif ch == "(":
            p += 1
        elif ch == ")":
            p = max(0, p - 1)
        elif ch == "[":
            b += 1
        elif ch == "]":
            b = max(0, b - 1)
        if ch == sep and a == 0 and p == 0 and b == 0:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        out.append("".join(cur).strip())
    return out


def parse_type_obj(
    tstr: str,
    pkg_name: str,
    sql_types: Set[str],
    local_structs: Set[str],
) -> TypeObj:
    s = tstr.strip()
    for prefix in ("view", "mut", "move"):
        if s.startswith(prefix) and len(s) > len(prefix) and (s[len(prefix)].isupper() or s[len(prefix)] in ("(", "[")):
            # Tokenizer joined `viewsql.Match` or `viewExpr`
            s = s[len(prefix) :]
        elif s.startswith(prefix + " "):
            s = s[len(prefix) + 1 :].strip()
    if s.startswith("view") and s[4:].startswith("sql."):
        s = s[4:]
    if not s:
        return None
    if s.startswith("(") and s.endswith(")"):
        parts = split_top_level(s[1:-1], ",")
        if len(parts) > 1:
            return ("Tuple", tuple(parse_type_obj(p, pkg_name, sql_types, local_structs) for p in parts))
        if len(parts) == 1:
            return parse_type_obj(parts[0], pkg_name, sql_types, local_structs)
    if s.startswith("Vec<") and s.endswith(">"):
        return ("Vec", parse_type_obj(s[4:-1], pkg_name, sql_types, local_structs))
    if s.startswith("Option<") and s.endswith(">"):
        return ("Option", parse_type_obj(s[7:-1], pkg_name, sql_types, local_structs))
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].split(";")[0]
        return ("Vec", parse_type_obj(inner, pkg_name, sql_types, local_structs))
    if s.startswith("sql."):
        tname = s[4:]
        if tname in sql_types:
            return ("sql", tname)
    if pkg_name == "sql" and s in sql_types:
        return ("sql", s)
    if s in local_structs:
        return ("local", pkg_name, s)
    return None


@dataclasses.dataclass
class UsageStats:
    # item_key -> set of "file:line" where item is genuinely consumed (read/matched)
    consumed: Dict[str, Set[str]] = dataclasses.field(default_factory=lambda: collections.defaultdict(set))
    # item_key -> set of "file:line" where item was explicitly skipped via `..` or `field: _`
    skipped_in_pattern: Dict[str, Set[str]] = dataclasses.field(default_factory=lambda: collections.defaultdict(set))
    # item_key -> set of "file:line" where pattern bound variable appeared unused in arm
    bound_unused: Dict[str, Set[str]] = dataclasses.field(default_factory=lambda: collections.defaultdict(set))
    # sql helper calls observed: "sql.fn_name" or "Struct.method" -> set of "file:line"
    sql_calls: Dict[str, Set[str]] = dataclasses.field(default_factory=lambda: collections.defaultdict(set))


class PackageIndex:
    """Indexes local struct field types and function return types for a package."""

    def __init__(self, pkg_name: str, files: List[pathlib.Path], sql_types: Set[str]):
        self.pkg_name = pkg_name
        self.sql_types = sql_types
        self.local_struct_raw: Dict[str, Dict[str, str]] = {}
        self.fn_ret_raw: Dict[str, str] = {}
        self.method_ret_raw: Dict[Tuple[str, str], str] = {}
        self.file_tokens: Dict[pathlib.Path, List[Token]] = {}

        for path in files:
            toks = tokenize(path.read_text())
            self.file_tokens[path] = toks
            self._index_file(toks, str(path.relative_to(ROOT)))

        self.local_structs: Set[str] = set(self.local_struct_raw.keys())
        self.local_struct_fields: Dict[str, Dict[str, TypeObj]] = {
            sname: {fname: parse_type_obj(ft, pkg_name, sql_types, self.local_structs) for fname, ft in flds.items()}
            for sname, flds in self.local_struct_raw.items()
        }
        self.fn_ret: Dict[str, TypeObj] = {
            fn: parse_type_obj(rt, pkg_name, sql_types, self.local_structs) for fn, rt in self.fn_ret_raw.items()
        }
        self.method_ret: Dict[Tuple[str, str], TypeObj] = {
            k: parse_type_obj(rt, pkg_name, sql_types, self.local_structs) for k, rt in self.method_ret_raw.items()
        }

    def _index_file(self, tokens: List[Token], rel: str) -> None:
        i = 0
        n = len(tokens)
        depth = 0
        while i < n:
            kind, text, _ = tokens[i]
            if kind == "SYM" and text == "{":
                depth += 1
                i += 1
                continue
            if kind == "SYM" and text == "}":
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth == 0 and kind == "IDENT" and text in ("pub", "priv", "struct", "fn"):
                j = i
                if tokens[j][1] in ("pub", "priv"):
                    j += 1
                if j >= n:
                    break
                if tokens[j][1] == "struct" and j + 1 < n and tokens[j + 1][0] == "IDENT":
                    sname = tokens[j + 1][1]
                    k = j + 2
                    while k < n and not (tokens[k][0] == "SYM" and tokens[k][1] == "{"):
                        k += 1
                    if k < n:
                        close = find_matching(tokens, k, "{", "}")
                        flds = parse_struct_fields(tokens, k + 1, close, rel, only_pub=False)
                        self.local_struct_raw[sname] = {fn: fd.typ for fn, fd in flds.items()}
                        i = close + 1
                        continue
                elif tokens[j][1] == "fn" and j + 1 < n and tokens[j + 1][0] == "IDENT":
                    k = j + 1
                    recv = None
                    fname = tokens[k][1]
                    if k + 2 < n and tokens[k + 1][0] == "SYM" and tokens[k + 1][1] == "." and tokens[k + 2][0] == "IDENT":
                        recv = fname
                        fname = tokens[k + 2][1]
                        k += 3
                    else:
                        k += 1
                    if k < n and tokens[k][0] == "SYM" and tokens[k][1] == "(":
                        close = find_matching(tokens, k, "(", ")")
                        k = close + 1
                        if k < n and tokens[k][0] == "SYM" and tokens[k][1] == "->":
                            rt, k = parse_type_tokens(tokens, k + 1, {"{"})
                            if recv:
                                self.method_ret_raw[(recv, fname)] = rt
                            else:
                                self.fn_ret_raw[fname] = rt
            i += 1


# ---------------------------------------------------------------------------
# Type-aware Consumption Analyzer
# ---------------------------------------------------------------------------


class Analyzer:
    def __init__(
        self,
        structs: Dict[str, StructDecl],
        enums: Dict[str, EnumDecl],
        sql_index: PackageIndex,
    ):
        self.structs = structs
        self.enums = enums
        self.sql_types: Set[str] = set(structs.keys()) | set(enums.keys())
        self.sql_index = sql_index

        # Precompute resolved types for sql struct fields and enum variant fields
        self.sql_struct_fields: Dict[str, Dict[str, TypeObj]] = {}
        for sname, sdecl in structs.items():
            self.sql_struct_fields[sname] = {
                fn: parse_type_obj(fd.typ, "sql", self.sql_types, set()) for fn, fd in sdecl.fields.items()
            }
        self.sql_variant_fields: Dict[Tuple[str, str], Dict[str, TypeObj]] = {}
        self.sql_variant_tuples: Dict[Tuple[str, str], List[TypeObj]] = {}
        self.variant_to_enums: Dict[str, List[str]] = collections.defaultdict(list)
        for ename, edecl in enums.items():
            for vname, vdecl in edecl.variants.items():
                self.variant_to_enums[vname].append(ename)
                self.sql_variant_fields[(ename, vname)] = {
                    fn: parse_type_obj(fd.typ, "sql", self.sql_types, set()) for fn, fd in vdecl.fields.items()
                }
                self.sql_variant_tuples[(ename, vname)] = [
                    parse_type_obj(tt, "sql", self.sql_types, set()) for tt in vdecl.tuple_types
                ]

    def analyze_package(
        self,
        pkg_name: str,
        files: List[pathlib.Path],
        fn_filter=None,
    ) -> UsageStats:
        idx = self.sql_index if pkg_name == "sql" else PackageIndex(pkg_name, files, self.sql_types)
        stats = UsageStats()
        for path in files:
            rel = str(path.relative_to(ROOT))
            tokens = idx.file_tokens[path]
            self._scan_file(tokens, rel, pkg_name, idx, stats, fn_filter=fn_filter)
        return stats

    def _field_type(self, base_type: TypeObj, field: str, idx: PackageIndex) -> TypeObj:
        if not base_type:
            return None
        tag = base_type[0]
        if tag == "sql":
            sname = base_type[1]
            if sname in self.sql_struct_fields and field in self.sql_struct_fields[sname]:
                return self.sql_struct_fields[sname][field]
            if idx.pkg_name == "sql" and sname in idx.local_struct_fields and field in idx.local_struct_fields[sname]:
                return idx.local_struct_fields[sname][field]
            if (sname, field) in self.sql_index.method_ret:
                return self.sql_index.method_ret[(sname, field)]
            if field == "clone":
                return base_type
        elif tag == "local":
            _, _, sname = base_type
            if sname in idx.local_struct_fields and field in idx.local_struct_fields[sname]:
                return idx.local_struct_fields[sname][field]
            if (sname, field) in idx.method_ret:
                return idx.method_ret[(sname, field)]
            if field == "clone":
                return base_type
        elif tag == "Tuple":
            if field.isdigit():
                k = int(field)
                elems = base_type[1]
                if 0 <= k < len(elems):
                    return elems[k]
        elif tag in ("Vec", "Option") and field == "clone":
            return base_type
        return None

    def _infer_expr_type(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        env: Dict[str, TypeObj],
        idx: PackageIndex,
    ) -> TypeObj:
        """Infer the type of a simple expression slice tokens[start:end]."""
        i = start
        while i < end and tokens[i][0] == "IDENT" and tokens[i][1] in ("move", "mut", "view"):
            i += 1
        if i >= end:
            return None
        # Parenthesized expression
        if tokens[i] == ("SYM", "(", tokens[i][2]):
            close = find_matching(tokens, i, "(", ")")
            if close == end - 1:
                # Could be tuple `(a, b)` or grouped `(a)`
                parts: List[Tuple[int, int]] = []
                p_start = i + 1
                d = 0
                for k in range(i + 1, close):
                    if tokens[k][0] == "SYM":
                        if tokens[k][1] in ("(", "[", "{"):
                            d += 1
                        elif tokens[k][1] in (")", "]", "}"):
                            d = max(0, d - 1)
                        elif tokens[k][1] == "," and d == 0:
                            parts.append((p_start, k))
                            p_start = k + 1
                if parts:
                    parts.append((p_start, close))
                    return ("Tuple", tuple(self._infer_expr_type(tokens, a, b, env, idx) for a, b in parts))
                return self._infer_expr_type(tokens, i + 1, close, env, idx)

        cur: TypeObj = None
        if tokens[i][0] == "IDENT":
            name = tokens[i][1]
            # sql.fn(...) or sql.Type
            if name == "sql" and i + 2 < end and tokens[i + 1][1] == "." and tokens[i + 2][0] == "IDENT":
                sub = tokens[i + 2][1]
                if sub in self.sql_types:
                    cur = ("sql", sub)
                    i += 3
                elif sub in self.sql_index.fn_ret:
                    cur = self.sql_index.fn_ret[sub]
                    i += 3
                    if i < end and tokens[i][1] == "(":
                        i = find_matching(tokens, i, "(", ")") + 1
                else:
                    i += 3
            elif name in env:
                cur = env[name]
                i += 1
            elif name in idx.fn_ret and i + 1 < end and tokens[i + 1][1] == "(":
                cur = idx.fn_ret[name]
                i = find_matching(tokens, i + 1, "(", ")") + 1
            elif idx.pkg_name == "sql" and name in self.sql_types:
                cur = ("sql", name)
                i += 1
            else:
                return None
        else:
            return None

        # Follow postfix chains: `.field`, `.method(...)`, `[idx]`, `?`
        while i < end and cur is not None:
            kind, text, _ = tokens[i]
            if kind == "SYM" and text == ".":
                if i + 1 < end and tokens[i + 1][0] in ("IDENT", "NUMBER"):
                    member = tokens[i + 1][1]
                    i += 2
                    if i < end and tokens[i][1] == "(":
                        close = find_matching(tokens, i, "(", ")")
                        cur = self._field_type(cur, member, idx)
                        i = close + 1
                    else:
                        cur = self._field_type(cur, member, idx)
                    continue
                break
            if kind == "SYM" and text == "[":
                close = find_matching(tokens, i, "[", "]")
                if cur[0] == "Vec":
                    # Slice `[a..b]` stays Vec, index `[k]` unwraps element
                    is_slice = any(tokens[k][1] == ".." for k in range(i + 1, close))
                    if not is_slice:
                        cur = cur[1]
                i = close + 1
                continue
            if kind == "SYM" and text == "?":
                i += 1
                continue
            if kind == "SYM" and text == "??":
                if cur[0] == "Option":
                    cur = cur[1]
                break
            break
        return cur

    def _scan_file(
        self,
        tokens: List[Token],
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        stats: UsageStats,
        fn_filter=None,
    ) -> None:
        i = 0
        n = len(tokens)
        depth = 0
        while i < n:
            kind, text, _ = tokens[i]
            if kind == "SYM" and text == "{":
                depth += 1
                i += 1
                continue
            if kind == "SYM" and text == "}":
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth == 0 and kind == "IDENT" and text in ("pub", "priv", "fn"):
                j = i
                if tokens[j][1] in ("pub", "priv"):
                    j += 1
                if j < n and tokens[j][1] == "fn":
                    fn_name, params_env, body_start, body_end = self._parse_fn_header(tokens, j + 1, pkg_name, idx)
                    if body_start is not None and body_end is not None:
                        if fn_filter is None or fn_filter(rel, fn_name):
                            self._scan_block(tokens, body_start + 1, body_end, rel, pkg_name, idx, dict(params_env), stats)
                        i = body_end + 1
                        continue
            i += 1

    def _parse_fn_header(
        self, tokens: List[Token], k: int, pkg_name: str, idx: PackageIndex
    ) -> Tuple[str, Dict[str, TypeObj], Optional[int], Optional[int]]:
        n = len(tokens)
        if k >= n or tokens[k][0] != "IDENT":
            return "", {}, None, None
        fn_name = tokens[k][1]
        k += 1
        if k + 1 < n and tokens[k][1] == "." and tokens[k + 1][0] == "IDENT":
            fn_name = f"{fn_name}.{tokens[k + 1][1]}"
            k += 2
        if k >= n or tokens[k][1] != "(":
            return fn_name, {}, None, None
        close_p = find_matching(tokens, k, "(", ")")
        env = self._parse_param_list(tokens, k + 1, close_p, pkg_name, idx)
        j = close_p + 1
        while j < n and not (tokens[j][0] == "SYM" and tokens[j][1] == "{"):
            # Skip `needs { ... }` and `fails { ... }`
            if tokens[j][0] == "IDENT" and tokens[j][1] in ("needs", "fails"):
                j += 1
                if j < n and tokens[j][1] == "{":
                    j = find_matching(tokens, j, "{", "}") + 1
                    continue
            j += 1
        if j >= n:
            return fn_name, env, None, None
        body_end = find_matching(tokens, j, "{", "}")
        return fn_name, env, j, body_end

    def _parse_param_list(
        self, tokens: List[Token], start: int, end: int, pkg_name: str, idx: PackageIndex
    ) -> Dict[str, TypeObj]:
        env: Dict[str, TypeObj] = {}
        i = start
        while i < end:
            if tokens[i][0] == "IDENT" and tokens[i][1] in ("mut", "move", "view"):
                i += 1
                continue
            if tokens[i][0] == "IDENT" and i + 1 < end and tokens[i + 1][1] == ":":
                pname = tokens[i][1]
                typ_s, next_i = parse_type_tokens(tokens, i + 2, {",", "=", ")"})
                env[pname] = parse_type_obj(typ_s, pkg_name, self.sql_types, idx.local_structs)
                i = next_i
                if i < end and tokens[i][1] == "=":
                    i = skip_default_expr(tokens, i + 1, end)
                elif i < end and tokens[i][1] == ",":
                    i += 1
                continue
            i += 1
        return env

    def _scan_block(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> None:
        i = start
        while i < end:
            kind, text, line = tokens[i]

            # 1. `let` binding (typed, untyped, tuple, or pattern `let .Var { ... } = expr`)
            if kind == "IDENT" and text == "let":
                i = self._handle_let(tokens, i + 1, end, rel, pkg_name, idx, env, stats)
                continue

            # 2. `for x in expr { ... }` / `for (a, b) in expr { ... }`
            if kind == "IDENT" and text == "for":
                i = self._handle_for(tokens, i + 1, end, rel, pkg_name, idx, env, stats)
                continue

            # 3. `match expr { ... }`
            if kind == "IDENT" and text == "match":
                i = self._handle_match(tokens, i + 1, end, rel, pkg_name, idx, env, stats)
                continue

            # 4. `catch { pattern => ... }`
            if kind == "IDENT" and text == "catch" and i + 1 < end and tokens[i + 1][1] == "{":
                close = find_matching(tokens, i + 1, "{", "}")
                self._handle_catch(tokens, i + 2, close, rel, pkg_name, idx, env, stats)
                i = close + 1
                continue

            # 5. Closure `|a: T, b: U| ...`
            if kind == "SYM" and text == "|" and self._looks_like_closure(tokens, i, end):
                i = self._handle_closure(tokens, i, end, rel, pkg_name, idx, env, stats)
                continue

            # 6. `expr is <pattern>` (can introduce bindings into following `&& ...` and `{ ... }`)
            if kind == "IDENT" and text == "is":
                i = self._handle_is(tokens, i, start, end, rel, pkg_name, idx, env, stats)
                continue

            # 6b. List comprehension `[ body for x in iter (if cond)? ]`: bind loop var before scanning body
            if kind == "SYM" and text == "[":
                close = find_matching(tokens, i, "[", "]")
                for_idx = self._find_ident_at_depth0(tokens, i + 1, close, "for")
                if for_idx is not None:
                    in_idx = self._find_ident_at_depth0(tokens, for_idx + 1, close, "in")
                    if in_idx is not None:
                        if_idx = self._find_ident_at_depth0(tokens, in_idx + 1, close, "if")
                        iter_end = if_idx if if_idx is not None else close
                        iter_ty = self._infer_expr_type(tokens, in_idx + 1, iter_end, env, idx)
                        self._scan_block(tokens, in_idx + 1, iter_end, rel, pkg_name, idx, env, stats)
                        elem_ty = iter_ty[1] if (iter_ty and iter_ty[0] == "Vec") else None
                        comp_env = dict(env)
                        if for_idx + 1 < in_idx and tokens[for_idx + 1][1] == "(":
                            cp = find_matching(tokens, for_idx + 1, "(", ")")
                            names = [tokens[k][1] for k in range(for_idx + 2, cp) if tokens[k][0] == "IDENT"]
                            if elem_ty and elem_ty[0] == "Tuple":
                                for vn, vt in zip(names, elem_ty[1]):
                                    if vn != "_":
                                        comp_env[vn] = vt
                        elif for_idx + 1 < in_idx and tokens[for_idx + 1][0] == "IDENT" and tokens[for_idx + 1][1] != "_":
                            comp_env[tokens[for_idx + 1][1]] = elem_ty
                        self._scan_block(tokens, i + 1, for_idx, rel, pkg_name, idx, comp_env, stats)
                        if if_idx is not None:
                            self._scan_block(tokens, if_idx + 1, close, rel, pkg_name, idx, comp_env, stats)
                        i = close + 1
                        continue

            # 7. Nested `{ ... }` block (scope isolation, skip struct literals handled via expressions)
            if kind == "SYM" and text == "{":
                close = find_matching(tokens, i, "{", "}")
                self._scan_block(tokens, i + 1, close, rel, pkg_name, idx, dict(env), stats)
                i = close + 1
                continue

            # 8. `== .Variant` or `!= .Variant`
            if kind == "SYM" and text in ("==", "!=") and i + 2 < end and tokens[i + 1][1] == "." and tokens[i + 2][0] == "IDENT":
                lhs_start = self._find_expr_start_before(tokens, start, i)
                lhs_ty = self._infer_expr_type(tokens, lhs_start, i, env, idx)
                vname = tokens[i + 2][1]
                if lhs_ty and lhs_ty[0] == "sql" and lhs_ty[1] in self.enums:
                    ename = lhs_ty[1]
                    if vname in self.enums[ename].variants:
                        stats.consumed[f"{ename}.{vname}"].add(f"{rel}:{tokens[i + 2][2]}")
                i += 3
                continue

            # 9. Member access `expr.field` or `sql.fn(...)`
            if kind == "SYM" and text == "." and i + 1 < end and tokens[i + 1][0] == "IDENT":
                member = tokens[i + 1][1]
                mline = tokens[i + 1][2]
                # Check if `sql.<ident>`
                if i - 1 >= start and tokens[i - 1][0] == "IDENT" and tokens[i - 1][1] == "sql":
                    if i + 2 < end and tokens[i + 2][1] == "(":
                        stats.sql_calls[f"sql.{member}"].add(f"{rel}:{mline}")
                    i += 2
                    continue
                # Otherwise, find receiver expression right before `.`
                recv_start = self._find_postfix_start_before(tokens, start, i)
                if recv_start < i:
                    recv_ty = self._infer_expr_type(tokens, recv_start, i, env, idx)
                    if recv_ty and recv_ty[0] == "sql":
                        tname = recv_ty[1]
                        is_call = i + 2 < end and tokens[i + 2][1] == "("
                        if is_call:
                            if (tname, member) in self.sql_index.method_ret or member not in self.structs.get(tname, StructDecl("", {}, "", 0)).fields:
                                if member != "clone":
                                    stats.sql_calls[f"{tname}.{member}"].add(f"{rel}:{mline}")
                        elif tname in self.structs and member in self.structs[tname].fields:
                            # Ignore plain assignment write `x.field = ...` (only reads consume!)
                            is_plain_write = i + 2 < end and tokens[i + 2][1] == "="
                            if not is_plain_write:
                                stats.consumed[f"{tname}.{member}"].add(f"{rel}:{mline}")
                i += 2
                continue

            # 10. Direct `sql.StructName { ... }` or `StructName { ... }` struct literal:
            # Skip field names before `:` so they aren't misread, but scan field value expressions!
            if kind == "IDENT" and text in self.structs and i + 1 < end and tokens[i + 1][1] == "{":
                close = find_matching(tokens, i + 1, "{", "}")
                self._scan_struct_literal_values(tokens, i + 2, close, rel, pkg_name, idx, env, stats)
                i = close + 1
                continue

            i += 1

    def _scan_struct_literal_values(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> None:
        """Scan expressions inside a struct literal `{ f: expr, ..base }`."""
        i = start
        while i < end:
            if tokens[i][1] == "..":
                # Struct update `..other.clone()` — scan expr after `..`, does NOT consume other's fields individually
                val_end = self._find_comma_or_end(tokens, i + 1, end)
                self._scan_block(tokens, i + 1, val_end, rel, pkg_name, idx, env, stats)
                i = val_end + 1
                continue
            if tokens[i][0] == "IDENT" and i + 1 < end and tokens[i + 1][1] == ":":
                val_end = self._find_comma_or_end(tokens, i + 2, end)
                self._scan_block(tokens, i + 2, val_end, rel, pkg_name, idx, env, stats)
                i = val_end + 1
                continue
            i += 1

    def _find_comma_or_end(self, tokens: List[Token], start: int, end: int) -> int:
        p = b = k = 0
        for i in range(start, end):
            t = tokens[i][1]
            if tokens[i][0] == "SYM":
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    k = max(0, k - 1)
                elif t == "," and p == 0 and b == 0 and k == 0:
                    return i
        return end

    def _find_postfix_start_before(self, tokens: List[Token], limit: int, dot_idx: int) -> int:
        """Walk backward from `.` to find the start of the postfix chain `a.b[0].c`."""
        j = dot_idx - 1
        while j >= limit:
            kind, text, _ = tokens[j]
            if kind in ("IDENT", "NUMBER"):
                if j - 1 >= limit and tokens[j - 1][1] == ".":
                    j -= 2
                    continue
                return j
            if kind == "SYM" and text in (")", "]"):
                open_s = "(" if text == ")" else "["
                d = 1
                j -= 1
                while j >= limit and d > 0:
                    if tokens[j][0] == "SYM":
                        if tokens[j][1] == text:
                            d += 1
                        elif tokens[j][1] == open_s:
                            d -= 1
                    j -= 1
                # Keep walking if preceded by ident (call/index) or `.`
                if j >= limit and (tokens[j][0] == "IDENT" or tokens[j][1] == "."):
                    continue
                return j + 1
            if kind == "SYM" and text == "?":
                j -= 1
                continue
            return j + 1
        return limit

    def _find_expr_start_before(self, tokens: List[Token], limit: int, op_idx: int) -> int:
        """Walk backward from `is` / `==` / `!=` to find the start of the LHS expression."""
        return self._find_postfix_start_before(tokens, limit, op_idx)

    def _handle_let(
        self,
        tokens: List[Token],
        i: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> int:
        # Find `=` at depth 0
        eq = i
        p = b = k = 0
        while eq < end:
            if tokens[eq][0] == "SYM":
                t = tokens[eq][1]
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    k = max(0, k - 1)
                elif t == "=" and p == 0 and b == 0 and k == 0:
                    break
            eq += 1
        if eq >= end:
            return i

        # Find end of RHS (line break isn't tracked as stmt end, so infer simple RHS up to next stmt/else)
        rhs_start = eq + 1
        rhs_end = self._find_simple_expr_end(tokens, rhs_start, end)
        rhs_ty = self._infer_expr_type(tokens, rhs_start, rhs_end, env, idx)

        # Case A: `let .Variant { ... } = expr else { ... }` or `let .Some(x) = expr`
        if tokens[i][1] == "." or (i + 1 < eq and tokens[i + 1][1] == "." and tokens[i][0] == "IDENT"):
            self._process_pattern(tokens, i, eq, rhs_ty, rel, idx, env, stats, body_slice=(rhs_end, end))
            return rhs_start

        # Case B: `let name: Type = expr`
        if tokens[i][0] == "IDENT" and i + 1 < eq and tokens[i + 1][1] == ":":
            vname = tokens[i][1]
            typ_s, _ = parse_type_tokens(tokens, i + 2, {"="})
            ty = parse_type_obj(typ_s, pkg_name, self.sql_types, idx.local_structs)
            env[vname] = ty if ty is not None else rhs_ty
            return rhs_start

        # Case C: `let (a, b): (T1, T2) = expr` or `let (a, b) = expr`
        if tokens[i][1] == "(":
            close_p = find_matching(tokens, i, "(", ")")
            names = [tokens[k][1] for k in range(i + 1, close_p) if tokens[k][0] == "IDENT"]
            if close_p + 1 < eq and tokens[close_p + 1][1] == ":":
                typ_s, _ = parse_type_tokens(tokens, close_p + 2, {"="})
                ty = parse_type_obj(typ_s, pkg_name, self.sql_types, idx.local_structs)
            else:
                ty = rhs_ty
            if ty and ty[0] == "Tuple":
                for vn, vt in zip(names, ty[1]):
                    if vn != "_":
                        env[vn] = vt
            return rhs_start

        # Case D: `let name = expr`
        if tokens[i][0] == "IDENT":
            vname = tokens[i][1]
            if vname != "_":
                env[vname] = rhs_ty
            return rhs_start

        return rhs_start

    def _find_simple_expr_end(self, tokens: List[Token], start: int, end: int) -> int:
        """Find end of a postfix/call expression for type inference."""
        i = start
        if i < end and tokens[i][0] == "IDENT" and tokens[i][1] in ("move", "mut", "view"):
            i += 1
        if i >= end:
            return start
        if tokens[i][1] == "(":
            i = find_matching(tokens, i, "(", ")") + 1
        elif tokens[i][0] == "IDENT":
            i += 1
        else:
            return start
        while i < end:
            t = tokens[i][1]
            if tokens[i][0] == "SYM":
                if t == "." and i + 1 < end and tokens[i + 1][0] in ("IDENT", "NUMBER"):
                    i += 2
                    continue
                if t == "(":
                    i = find_matching(tokens, i, "(", ")") + 1
                    continue
                if t == "[":
                    i = find_matching(tokens, i, "[", "]") + 1
                    continue
                if t == "?":
                    i += 1
                    continue
            break
        return i

    def _handle_for(
        self,
        tokens: List[Token],
        i: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> int:
        # Find `in`
        in_idx = i
        while in_idx < end and not (tokens[in_idx][0] == "IDENT" and tokens[in_idx][1] == "in"):
            in_idx += 1
        if in_idx >= end:
            return i
        # Find `{` of loop body (or `]` for list comprehension `[... for x in xs]`)
        body_open = in_idx + 1
        p = b = 0
        while body_open < end:
            t = tokens[body_open][1]
            if tokens[body_open][0] == "SYM":
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    if b == 0:
                        break
                    b -= 1
                elif t == "{" and p == 0 and b == 0:
                    break
            body_open += 1
        iter_ty = self._infer_expr_type(tokens, in_idx + 1, body_open, env, idx)
        # Scan iterable expression itself for field accesses
        self._scan_block(tokens, in_idx + 1, body_open, rel, pkg_name, idx, env, stats)

        elem_ty = iter_ty[1] if (iter_ty and iter_ty[0] == "Vec") else None
        loop_env = dict(env)
        if tokens[i][1] == "(":
            close_p = find_matching(tokens, i, "(", ")")
            names = [tokens[k][1] for k in range(i + 1, close_p) if tokens[k][0] == "IDENT"]
            if elem_ty and elem_ty[0] == "Tuple":
                for vn, vt in zip(names, elem_ty[1]):
                    if vn != "_":
                        loop_env[vn] = vt
        elif tokens[i][0] == "IDENT" and tokens[i][1] != "_":
            loop_env[tokens[i][1]] = elem_ty

        if body_open < end and tokens[body_open][1] == "{":
            close = find_matching(tokens, body_open, "{", "}")
            self._scan_block(tokens, body_open + 1, close, rel, pkg_name, idx, loop_env, stats)
            return close + 1
        # List comprehension: propagate loop_env into outer env for any trailing `if` filter
        env.update(loop_env)
        return body_open

    def _looks_like_closure(self, tokens: List[Token], i: int, end: int) -> bool:
        # Look for `| ident : ... |` or `||`
        if i + 1 < end and tokens[i + 1][1] == "|":
            return False
        j = i + 1
        if j < end and tokens[j][0] == "IDENT" and j + 1 < end and tokens[j + 1][1] == ":":
            return True
        if j < end and tokens[j][0] == "IDENT" and tokens[j][1] in ("mut", "move") and j + 2 < end and tokens[j + 2][1] == ":":
            return True
        return False

    def _handle_closure(
        self,
        tokens: List[Token],
        i: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> int:
        # Find closing `|`
        j = i + 1
        a = p = b = 0
        while j < end:
            t = tokens[j][1]
            if tokens[j][0] == "SYM":
                if t == "<":
                    a += 1
                elif t == ">":
                    a = max(0, a - 1)
                elif t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "|" and a == 0 and p == 0 and b == 0:
                    break
            j += 1
        if j >= end:
            return i + 1
        cenv = dict(env)
        cenv.update(self._parse_param_list(tokens, i + 1, j, pkg_name, idx))
        k = j + 1
        if k < end and tokens[k][1] == "->":
            _, k = parse_type_tokens(tokens, k + 1, {"{"})
        if k < end and tokens[k][1] == "{":
            close = find_matching(tokens, k, "{", "}")
            self._scan_block(tokens, k + 1, close, rel, pkg_name, idx, cenv, stats)
            return close + 1
        return j + 1

    def _handle_catch(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> None:
        # Scan `catch { sql.SyntaxError { at, what } => ... }`
        i = start
        while i < end:
            # Find `=>` at depth 0
            arrow = self._find_at_depth0(tokens, i, end, "=>")
            if arrow is None:
                self._scan_block(tokens, i, end, rel, pkg_name, idx, env, stats)
                return
            pat_env = dict(env)
            body_start = arrow + 1
            body_end = self._find_arm_body_end(tokens, body_start, end)
            self._process_struct_pattern(tokens, i, arrow, rel, pat_env, stats, (body_start, body_end))
            self._scan_block(tokens, body_start, body_end, rel, pkg_name, idx, pat_env, stats)
            i = body_end
            if i < end and tokens[i][1] == ",":
                i += 1

    def _handle_match(
        self,
        tokens: List[Token],
        i: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> int:
        # Find `{` starting the match arms
        brace = i
        p = b = 0
        while brace < end:
            t = tokens[brace][1]
            if tokens[brace][0] == "SYM":
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{" and p == 0 and b == 0:
                    break
            brace += 1
        if brace >= end:
            return i
        scrutinee_ty = self._infer_expr_type(tokens, i, brace, env, idx)
        # Scan scrutinee itself for any struct field reads (e.g. `match make.kind`)
        self._scan_block(tokens, i, brace, rel, pkg_name, idx, env, stats)
        close = find_matching(tokens, brace, "{", "}")
        # Parse match arms inside brace+1 .. close
        arm_i = brace + 1
        while arm_i < close:
            arrow = self._find_at_depth0(tokens, arm_i, close, "=>")
            if arrow is None:
                break
            # Check for `if <guard>` at depth 0 between arm_i and arrow
            guard_if = self._find_ident_at_depth0(tokens, arm_i, arrow, "if")
            pat_end = guard_if if guard_if is not None else arrow
            body_start = arrow + 1
            body_end = self._find_arm_body_end(tokens, body_start, close)
            arm_env = dict(env)
            use_span = (guard_if + 1 if guard_if is not None else body_start, body_end)
            self._process_pattern(tokens, arm_i, pat_end, scrutinee_ty, rel, idx, arm_env, stats, body_slice=use_span)
            if guard_if is not None:
                self._scan_block(tokens, guard_if + 1, arrow, rel, pkg_name, idx, arm_env, stats)
            self._scan_block(tokens, body_start, body_end, rel, pkg_name, idx, arm_env, stats)
            arm_i = body_end
            if arm_i < close and tokens[arm_i][1] == ",":
                arm_i += 1
        return close + 1

    def _handle_is(
        self,
        tokens: List[Token],
        is_idx: int,
        block_start: int,
        end: int,
        rel: str,
        pkg_name: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
    ) -> int:
        lhs_start = self._find_expr_start_before(tokens, block_start, is_idx)
        lhs_ty = self._infer_expr_type(tokens, lhs_start, is_idx, env, idx)
        # Pattern runs until `{`, `&&`, `||`, `)`, `,`, `;`, `=>`, or newline-terminated expression
        pat_start = is_idx + 1
        pat_end = pat_start
        p = b = k = 0
        while pat_end < end:
            kind, t, _ = tokens[pat_end]
            if p == 0 and b == 0 and k == 0:
                if kind == "SYM" and t in ("&&", "||", ")", "]", ",", ";", "=>"):
                    break
                if kind == "SYM" and t == "{":
                    # Distinguish `.Variant { fields }` from `if x is .Unit { body }`!
                    prev_is_variant = pat_end > pat_start and tokens[pat_end - 1][0] == "IDENT"
                    if prev_is_variant and self._looks_like_pattern_fields(tokens, pat_end, end, lhs_ty, tokens[pat_end - 1][1]):
                        k += 1
                        pat_end += 1
                        continue
                    break
                if kind == "IDENT" and t in ("else", "then", "return", "break", "continue", "let", "if", "for", "while", "match"):
                    break
            if kind == "SYM":
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    if k == 0:
                        break
                    k -= 1
            pat_end += 1

        # Scope of bindings introduced by `is`: the rest of the condition + following `{ ... }` block
        body_end = end
        # Find nearest `{ ... }` after pat_end to check variable uses
        self._process_pattern(tokens, pat_start, pat_end, lhs_ty, rel, idx, env, stats, body_slice=(pat_end, body_end))
        return pat_end

    def _looks_like_pattern_fields(
        self, tokens: List[Token], brace_idx: int, end: int, enum_ty: TypeObj, vname: str
    ) -> bool:
        """Return True if `{ ... }` right after `.Variant` is struct-variant fields, not an `if` body."""
        if enum_ty and enum_ty[0] == "sql" and enum_ty[1] in self.enums:
            vdecl = self.enums[enum_ty[1]].variants.get(vname)
            if vdecl is not None:
                return vdecl.kind == "struct"
        # Heuristic if enum_ty is unknown: look at first token inside `{`
        if brace_idx + 1 >= end:
            return False
        t1 = tokens[brace_idx + 1]
        if t1[1] == "..":
            return True
        if t1[0] == "IDENT" and t1[1] not in ("let", "if", "for", "while", "match", "return", "fail", "break", "continue"):
            if brace_idx + 2 < end and tokens[brace_idx + 2][1] in (",", ":", "}"):
                return True
        return False

    def _find_at_depth0(self, tokens: List[Token], start: int, end: int, sym: str) -> Optional[int]:
        p = b = k = 0
        for i in range(start, end):
            if tokens[i][0] == "SYM":
                t = tokens[i][1]
                if t == sym and p == 0 and b == 0 and k == 0:
                    return i
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    k = max(0, k - 1)
        return None

    def _find_ident_at_depth0(self, tokens: List[Token], start: int, end: int, word: str) -> Optional[int]:
        p = b = k = 0
        for i in range(start, end):
            if tokens[i][0] == "SYM":
                t = tokens[i][1]
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    k = max(0, k - 1)
            elif tokens[i][0] == "IDENT" and tokens[i][1] == word and p == 0 and b == 0 and k == 0:
                return i
        return None

    def _find_arm_body_end(self, tokens: List[Token], start: int, end: int) -> int:
        """Find end of a match arm body (stops at `,` at depth 0, or after `{ ... }` block)."""
        if start >= end:
            return end
        if tokens[start][1] == "{":
            close = find_matching(tokens, start, "{", "}")
            return close + 1
        p = b = k = 0
        i = start
        while i < end:
            if tokens[i][0] == "SYM":
                t = tokens[i][1]
                if t == "," and p == 0 and b == 0 and k == 0:
                    return i
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    k = max(0, k - 1)
            i += 1
        return end

    def _process_struct_pattern(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        rel: str,
        env: Dict[str, TypeObj],
        stats: UsageStats,
        body_slice: Tuple[int, int],
    ) -> None:
        """Handle `sql.SyntaxError { at, what }` in catch patterns."""
        i = start
        while i < end:
            sname = None
            brace = None
            if (
                tokens[i][0] == "IDENT"
                and tokens[i][1] == "sql"
                and i + 3 < end
                and tokens[i + 1][1] == "."
                and tokens[i + 2][0] == "IDENT"
                and tokens[i + 2][1] in self.structs
                and tokens[i + 3][1] == "{"
            ):
                sname = tokens[i + 2][1]
                brace = i + 3
            elif tokens[i][0] == "IDENT" and tokens[i][1] in self.structs and i + 1 < end and tokens[i + 1][1] == "{":
                sname = tokens[i][1]
                brace = i + 1
            if sname is not None and brace is not None:
                close = find_matching(tokens, brace, "{", "}")
                self._process_field_pattern_list(
                    tokens,
                    brace + 1,
                    close,
                    sname,
                    self.structs[sname].fields,
                    self.sql_struct_fields[sname],
                    rel,
                    env,
                    stats,
                    body_slice,
                )
                i = close + 1
                continue
            i += 1

    def _process_pattern(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        ty: TypeObj,
        rel: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
        body_slice: Tuple[int, int],
    ) -> None:
        # Split OR-patterns `pat1 | pat2` at depth 0
        alts: List[Tuple[int, int]] = []
        cur = start
        p = b = k = 0
        for j in range(start, end):
            if tokens[j][0] == "SYM":
                t = tokens[j][1]
                if t == "(":
                    p += 1
                elif t == ")":
                    p = max(0, p - 1)
                elif t == "[":
                    b += 1
                elif t == "]":
                    b = max(0, b - 1)
                elif t == "{":
                    k += 1
                elif t == "}":
                    k = max(0, k - 1)
                elif t == "|" and p == 0 and b == 0 and k == 0:
                    alts.append((cur, j))
                    cur = j + 1
        alts.append((cur, end))
        for a, b_end in alts:
            self._process_single_pattern(tokens, a, b_end, ty, rel, idx, env, stats, body_slice)

    def _process_single_pattern(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        ty: TypeObj,
        rel: str,
        idx: PackageIndex,
        env: Dict[str, TypeObj],
        stats: UsageStats,
        body_slice: Tuple[int, int],
    ) -> None:
        while start < end and tokens[start][0] == "IDENT" and tokens[start][1] in ("move", "mut"):
            start += 1
        if start >= end:
            return

        # Tuple pattern `(p1, p2)`
        if tokens[start][1] == "(":
            close = find_matching(tokens, start, "(", ")")
            parts: List[Tuple[int, int]] = []
            cur = start + 1
            d = 0
            for j in range(start + 1, close):
                if tokens[j][0] == "SYM":
                    if tokens[j][1] in ("(", "[", "{"):
                        d += 1
                    elif tokens[j][1] in (")", "]", "}"):
                        d = max(0, d - 1)
                    elif tokens[j][1] == "," and d == 0:
                        parts.append((cur, j))
                        cur = j + 1
            parts.append((cur, close))
            if ty and ty[0] == "Tuple":
                for (pa, pb), pt in zip(parts, ty[1]):
                    self._process_pattern(tokens, pa, pb, pt, rel, idx, env, stats, body_slice)
            else:
                for pa, pb in parts:
                    self._process_pattern(tokens, pa, pb, None, rel, idx, env, stats, body_slice)
            return

        # Option `.Some(sub)`
        if tokens[start][1] == "." and start + 1 < end and tokens[start + 1][1] == "Some":
            if start + 2 < end and tokens[start + 2][1] == "(":
                close = find_matching(tokens, start + 2, "(", ")")
                inner_ty = ty[1] if (ty and ty[0] == "Option") else None
                self._process_pattern(tokens, start + 3, close, inner_ty, rel, idx, env, stats, body_slice)
            return

        # Identify enum variant pattern: `.Var`, `Enum.Var`, `sql.Enum.Var`
        ename: Optional[str] = None
        vname: Optional[str] = None
        vline: int = tokens[start][2]
        after: int = start

        if tokens[start][1] == "." and start + 1 < end and tokens[start + 1][0] == "IDENT":
            vname = tokens[start + 1][1]
            vline = tokens[start + 1][2]
            after = start + 2
            if ty and ty[0] == "sql" and ty[1] in self.enums:
                ename = ty[1]
        elif (
            tokens[start][0] == "IDENT"
            and tokens[start][1] == "sql"
            and start + 4 < end
            and tokens[start + 1][1] == "."
            and tokens[start + 2][0] == "IDENT"
            and tokens[start + 3][1] == "."
            and tokens[start + 4][0] == "IDENT"
        ):
            if tokens[start + 2][1] in self.enums:
                ename = tokens[start + 2][1]
                vname = tokens[start + 4][1]
                vline = tokens[start + 4][2]
                after = start + 5
        elif (
            tokens[start][0] == "IDENT"
            and tokens[start][1] in self.enums
            and start + 2 < end
            and tokens[start + 1][1] == "."
            and tokens[start + 2][0] == "IDENT"
        ):
            ename = tokens[start][1]
            vname = tokens[start + 2][1]
            vline = tokens[start + 2][2]
            after = start + 3
        elif tokens[start][0] == "IDENT" and start + 1 == end:
            # Plain variable binding
            bn = tokens[start][1]
            if bn != "_" and ty is not None:
                env[bn] = ty
            return

        if ename is None or vname is None or ename not in self.enums:
            return
        vdecl = self.enums[ename].variants.get(vname)
        if vdecl is None:
            return

        stats.consumed[f"{ename}.{vname}"].add(f"{rel}:{vline}")

        # Struct variant fields `{ f1, f2: sub, .. }`
        if vdecl.kind == "struct" and after < end and tokens[after][1] == "{":
            close = find_matching(tokens, after, "{", "}")
            self._process_field_pattern_list(
                tokens,
                after + 1,
                close,
                f"{ename}.{vname}",
                vdecl.fields,
                self.sql_variant_fields[(ename, vname)],
                rel,
                env,
                stats,
                body_slice,
            )
        # Tuple variant `(p1, p2)`
        elif vdecl.kind == "tuple" and after < end and tokens[after][1] == "(":
            close = find_matching(tokens, after, "(", ")")
            parts = []
            cur = after + 1
            d = 0
            for j in range(after + 1, close):
                if tokens[j][0] == "SYM":
                    if tokens[j][1] in ("(", "[", "{"):
                        d += 1
                    elif tokens[j][1] in (")", "]", "}"):
                        d = max(0, d - 1)
                    elif tokens[j][1] == "," and d == 0:
                        parts.append((cur, j))
                        cur = j + 1
            parts.append((cur, close))
            for (pa, pb), pt in zip(parts, self.sql_variant_tuples[(ename, vname)]):
                self._process_pattern(tokens, pa, pb, pt, rel, idx, env, stats, body_slice)

    def _process_field_pattern_list(
        self,
        tokens: List[Token],
        start: int,
        end: int,
        prefix: str,
        declared_fields: Dict[str, FieldDecl],
        field_types: Dict[str, TypeObj],
        rel: str,
        env: Dict[str, TypeObj],
        stats: UsageStats,
        body_slice: Tuple[int, int],
    ) -> None:
        seen: Set[str] = set()
        has_dotdot = False
        dotdot_line = tokens[start][2] if start < end else 0
        body_idents = {tokens[k][1] for k in range(body_slice[0], body_slice[1]) if tokens[k][0] == "IDENT"}

        i = start
        while i < end:
            if tokens[i][1] == ",":
                i += 1
                continue
            if tokens[i][1] == "..":
                has_dotdot = True
                dotdot_line = tokens[i][2]
                i += 1
                continue
            if tokens[i][0] == "IDENT" and tokens[i][1] in ("move", "mut"):
                i += 1
                continue
            if tokens[i][0] == "IDENT":
                fname = tokens[i][1]
                fline = tokens[i][2]
                seen.add(fname)
                fty = field_types.get(fname)
                if i + 1 < end and tokens[i + 1][1] == ":":
                    val_end = self._find_comma_or_end(tokens, i + 2, end)
                    # Check if explicitly ignored `field: _`
                    if val_end == i + 3 and tokens[i + 2][0] == "IDENT" and tokens[i + 2][1] == "_":
                        stats.skipped_in_pattern[f"{prefix}.{fname}"].add(f"{rel}:{fline}")
                    else:
                        # Check if simple rename `field: local_name` (excluding bool literals `true`/`false`)
                        if val_end == i + 3 and tokens[i + 2][0] == "IDENT" and tokens[i + 2][1] not in ("true", "false"):
                            local = tokens[i + 2][1]
                            if fty is not None:
                                env[local] = fty
                            if local in body_idents:
                                stats.consumed[f"{prefix}.{fname}"].add(f"{rel}:{fline}")
                            else:
                                stats.bound_unused[f"{prefix}.{fname}"].add(f"{rel}:{fline}")
                        else:
                            # Matching a literal or nested pattern (e.g. `temp: true`, `open: .Some(e)`)
                            stats.consumed[f"{prefix}.{fname}"].add(f"{rel}:{fline}")
                            self._process_pattern(tokens, i + 2, val_end, fty, rel, self.sql_index, env, stats, body_slice)
                    i = val_end + 1
                    continue
                else:
                    # Shorthand binding `{ fname }`
                    if fty is not None:
                        env[fname] = fty
                    if fname in body_idents:
                        stats.consumed[f"{prefix}.{fname}"].add(f"{rel}:{fline}")
                    else:
                        stats.bound_unused[f"{prefix}.{fname}"].add(f"{rel}:{fline}")
                    i += 1
                    continue
            i += 1

        if has_dotdot:
            for fname in declared_fields:
                if fname not in seen:
                    stats.skipped_in_pattern[f"{prefix}.{fname}"].add(f"{rel}:{dotdot_line}")


# ---------------------------------------------------------------------------
# Main Lint Runner
# ---------------------------------------------------------------------------


def collect_blood_files(directory: pathlib.Path, recursive: bool = False) -> List[pathlib.Path]:
    pattern = "**/*.blood" if recursive else "*.blood"
    out = []
    for p in sorted(directory.glob(pattern)):
        if not p.is_file():  # `.blood`, the tool's own store
            continue
        if p.name.endswith("_tests.blood") or p.name == "package.blood":
            continue
        out.append(p)
    return out


def collect_other_packages() -> Dict[str, List[pathlib.Path]]:
    pkgs: Dict[str, List[pathlib.Path]] = {}
    for pkg_dir in sorted((ROOT / "pkg").iterdir()):
        if not pkg_dir.is_dir() or pkg_dir.name in ("sql", "engine"):
            continue
        files = collect_blood_files(pkg_dir, recursive=True)
        if files:
            pkgs[f"pkg/{pkg_dir.name}"] = files
    apps_dir = ROOT / "apps"
    if apps_dir.is_dir():
        for app_dir in sorted(apps_dir.iterdir()):
            if not app_dir.is_dir():
                continue
            files = collect_blood_files(app_dir, recursive=True)
            if files:
                pkgs[f"apps/{app_dir.name}"] = files
    return pkgs


def main() -> int:
    ap = argparse.ArgumentParser(description="Static AST consumption lint for pkg/sql/*.blood")
    ap.add_argument("--all", action="store_true", help="Print status for every declared item, not only unconsumed ones")
    ap.add_argument("--show-ignored", action="store_true", help="List explicitly ignored items and their rationales")
    ap.add_argument("--verbose", "-v", action="store_true", help="Include source locations")
    args = ap.parse_args()

    structs, enums = parse_sql_decls()
    sql_types = set(structs.keys()) | set(enums.keys())
    sql_files = collect_blood_files(SQL_DIR)
    sql_index = PackageIndex("sql", sql_files, sql_types)
    analyzer = Analyzer(structs, enums, sql_index)

    # 1. Analyze pkg/engine
    engine_files = collect_blood_files(ENGINE_DIR)
    engine_stats = analyzer.analyze_package("engine", engine_files)

    # 2. Analyze other non-sql packages
    other_consumed: Dict[str, Set[str]] = collections.defaultdict(set)
    for pkg_name, files in collect_other_packages().items():
        st = analyzer.analyze_package(pkg_name, files)
        for k, locs in st.consumed.items():
            other_consumed[k].update(locs)

    # 3. Analyze pkg/sql itself (non-parser helper/rewrite files) to provide provenance
    #    for items consumed during sql lowering/serialization vs truly dead anywhere.
    sql_self_stats = analyzer.analyze_package(
        "sql",
        sql_files,
        fn_filter=lambda rel, fn: not fn.startswith("Parser.") and not fn.startswith("parse_"),
    )

    # Build full inventory of AST items
    all_items: List[Tuple[str, str, str]] = []  # (key, kind, decl_loc)
    for sname in sorted(structs):
        sd = structs[sname]
        for fname, fd in sd.fields.items():
            all_items.append((f"{sname}.{fname}", "struct_field", f"{fd.file}:{fd.line}"))
    for ename in sorted(enums):
        ed = enums[ename]
        for vname, vd in ed.variants.items():
            all_items.append((f"{ename}.{vname}", "enum_variant", f"{vd.file}:{vd.line}"))
            for fname, fd in vd.fields.items():
                all_items.append((f"{ename}.{vname}.{fname}", "variant_field", f"{fd.file}:{fd.line}"))

    n_engine = 0
    n_other = 0
    n_ignored = 0
    unconsumed: List[Tuple[str, str, str, str]] = []
    declared_keys = {k for k, _, _ in all_items}

    for key, kind, decl_loc in all_items:
        in_engine = engine_stats.consumed.get(key, set())
        in_other = other_consumed.get(key, set())
        in_sql_post = sql_self_stats.consumed.get(key, set())
        skipped = engine_stats.skipped_in_pattern.get(key, set())
        unused_bind = engine_stats.bound_unused.get(key, set())

        if in_engine:
            n_engine += 1
            if args.all:
                print(f"OK [engine:{len(in_engine)}] {key} ({decl_loc})")
            continue

        if in_other:
            n_other += 1
            if args.all:
                pkgs = sorted({loc.split("/")[0] + "/" + loc.split("/")[1] for loc in in_other})
                print(f"OK [other:{','.join(pkgs)}:{len(in_other)}] {key} ({decl_loc})")
            continue

        if key in IGNORED:
            n_ignored += 1
            if args.all or args.show_ignored:
                print(f"IGNORED [{kind:13s}] {key:36s} ({decl_loc}) -- {IGNORED[key]}")
            continue

        notes: List[str] = []
        if in_sql_post:
            files = sorted({pathlib.Path(loc.split(":")[0]).name for loc in in_sql_post})
            notes.append(f"sql_post={','.join(files)}({len(in_sql_post)})")
        if skipped:
            notes.append(f"engine_skipped_with_dotdot_or_underscore={len(skipped)}")
        if unused_bind:
            notes.append(f"engine_bound_unused={len(unused_bind)}")
        if not notes:
            notes.append("NOWHERE_CONSUMED")

        unconsumed.append((key, kind, decl_loc, "; ".join(notes)))

    stale_ignored = sorted(k for k in IGNORED if k not in declared_keys or k in engine_stats.consumed or k in other_consumed)

    print(
        f"Checked {len(all_items)} pkg/sql AST items "
        f"({len(structs)} pub structs, {len(enums)} pub enums): "
        f"{n_engine} consumed in pkg/engine, "
        f"{n_other} consumed in other packages, "
        f"{n_ignored} explicitly ignored, "
        f"{len(unconsumed)} unconsumed."
    )
    if stale_ignored:
        print(f"WARNING: {len(stale_ignored)} stale IGNORED entries: {', '.join(stale_ignored)}")
    if unconsumed:
        print()
        for key, kind, decl_loc, note in unconsumed:
            print(f"  [{kind:13s}] {key:42s} ({decl_loc}) -> {note}")
            if args.verbose:
                for loc in sorted(engine_stats.skipped_in_pattern.get(key, set()))[:5]:
                    print(f"      skipped at {loc}")
                for loc in sorted(engine_stats.bound_unused.get(key, set()))[:5]:
                    print(f"      bound-unused at {loc}")
                for loc in sorted(sql_self_stats.consumed.get(key, set()))[:5]:
                    print(f"      sql_post at {loc}")

    return 1 if unconsumed else 0


if __name__ == "__main__":
    sys.exit(main())
