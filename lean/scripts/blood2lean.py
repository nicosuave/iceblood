#!/usr/bin/env python3
"""Real Blood-subset tokenizer, recursive-descent parser, and Lean 4 compiler.

Mechanically parses live `.blood` declarations (`const`, `struct`, `enum`, `fn`)
into an AST and compiles them directly to executable Lean 4 definitions — with
no hardcoded function bodies. Any edit to an operator, guard, branch, or
expression in a compiled `.blood` function mechanically changes the emitted
Lean 4 code and re-tests the corresponding Lean proof.

Supported Blood language subset:
  - Top-level: `const`, `struct` (with default fields), `enum` (unit & payload),
    `fn` (free functions and `Type.method` associated functions, optional
    `mut`/`move`/`view` parameter modifiers, `@derive`/`@inline`/`@overflow`
    attributes, `requires` clauses).
  - Types: `i64`, `u64`, `i32`, `u32`, `u8`, `bool`, `f64`, `str`, `Ordering`,
    `Option<T>`, `Vec<T>`, `[T]`, `(T1, T2, ...)`, qualified/user types.
  - Statements: `let pat [: Type] = expr`, `let pat = expr else { ... }`,
    assignments (`=`, `+=`, `-=`, `|=`, `&=`), `if ... { ... } else ...`
    (including `if x is .Pat(...) && ...` pattern guards), `match ... { ... }`,
    `return [expr]`, `while cond { ... }` (fuel/recursion-lowered), expression
    statements, early returns (CPS-lowered to pure Lean expressions).
  - Expressions: integer/hex/bool/string/list/tuple/struct literals, unary
    (`-`, `!`, `~`), binary arithmetic/bitwise/comparison/logical ops, `?`
    Option propagation, `.Variant(...)` enum shorthand, method calls,
    field access, indexing, `move x`, `mut x`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Token:
  kind: str
  text: str
  line: int
  col: int


KEYWORDS = {
    "pub", "priv", "fn", "struct", "enum", "const", "let", "mut", "move",
    "view", "if", "else", "is", "match", "return", "while", "for", "in",
    "break", "continue", "true", "false", "requires", "needs", "fails",
    "namespace", "impl", "as",
}

MULTI_OPS = [
    "..", "==", "!=", "<=", ">=", "&&", "||", "<<", ">>", "->", "=>", "??",
    "+=", "-=", "|=", "&=", "^=", "::",
]

SINGLE_CHARS = set("+-*/%&|^~!<>=(){}[],:;.?")


def tokenize(source: str, start_line: int = 1) -> list[Token]:
  tokens: list[Token] = []
  i = 0
  n = len(source)
  line = start_line
  col = 1

  while i < n:
    c = source[i]
    if c in " \t\r":
      i += 1
      col += 1
      continue
    if c == "\n":
      i += 1
      line += 1
      col = 1
      continue
    if c == "/" and i + 1 < n and source[i + 1] == "/":
      while i < n and source[i] != "\n":
        i += 1
      continue
    if c == "@":
      # Attribute like @derive(...), @inline, @overflow(wrap)
      j = i + 1
      while j < n and (source[j].isalnum() or source[j] == "_"):
        j += 1
      if j < n and source[j] == "(":
        depth = 1
        j += 1
        while j < n and depth > 0:
          if source[j] == "(":
            depth += 1
          elif source[j] == ")":
            depth -= 1
          j += 1
      tokens.append(Token("ATTR", source[i:j], line, col))
      col += j - i
      i = j
      continue
    if c == '"':
      j = i + 1
      while j < n:
        if source[j] == "\\" and j + 1 < n:
          j += 2
          continue
        if source[j] == '"':
          j += 1
          break
        j += 1
      tokens.append(Token("STR", source[i:j], line, col))
      col += j - i
      i = j
      continue
    if c == "'":
      j = i + 1
      while j < n:
        if source[j] == "\\" and j + 1 < n:
          j += 2
          continue
        if source[j] == "'":
          j += 1
          break
        j += 1
      tokens.append(Token("CHAR", source[i:j], line, col))
      col += j - i
      i = j
      continue
    if c.isdigit():
      j = i
      if source[j : j + 2] in ("0x", "0X"):
        j += 2
        while j < n and (source[j] in "0123456789abcdefABCDEF_"):
          j += 1
      else:
        while j < n and (source[j].isdigit() or source[j] == "_"):
          j += 1
        if j < n and source[j] == "." and j + 1 < n and source[j + 1].isdigit():
          j += 1
          while j < n and (source[j].isdigit() or source[j] == "_"):
            j += 1
      # Optional numeric suffix like u64, i64, u8, u32, i32, f64
      k = j
      if k < n and source[k] in "iuIf":
        while k < n and (source[k].isalnum()):
          k += 1
        if source[j:k] in ("i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "f32", "f64"):
          j = k
      tokens.append(Token("NUM", source[i:j], line, col))
      col += j - i
      i = j
      continue
    if c.isalpha() or c == "_":
      j = i + 1
      while j < n and (source[j].isalnum() or source[j] == "_"):
        j += 1
      word = source[i:j]
      kind = word if word in KEYWORDS else "IDENT"
      tokens.append(Token(kind, word, line, col))
      col += j - i
      i = j
      continue
    matched_multi = False
    for op in MULTI_OPS:
      if source.startswith(op, i):
        tokens.append(Token(op, op, line, col))
        i += len(op)
        col += len(op)
        matched_multi = True
        break
    if matched_multi:
      continue
    if c in SINGLE_CHARS:
      tokens.append(Token(c, c, line, col))
      i += 1
      col += 1
      continue
    raise SyntaxError(f"Unexpected character {c!r} at line {line}:{col}")

  tokens.append(Token("EOF", "", line, col))
  return tokens


# ---------------------------------------------------------------------------
# AST Nodes
# ---------------------------------------------------------------------------

@dataclass
class TypeRef:
  name: str
  args: list[TypeRef] = field(default_factory=list)
  is_slice: bool = False
  is_tuple: bool = False


@dataclass
class FieldDef:
  name: str
  typ: TypeRef
  default: Any = None


@dataclass
class StructDecl:
  name: str
  fields: list[FieldDef]


@dataclass
class EnumVariant:
  name: str
  fields: list[TypeRef] = field(default_factory=list)


@dataclass
class EnumDecl:
  name: str
  variants: list[EnumVariant]


@dataclass
class ConstDecl:
  name: str
  typ: TypeRef
  value: Any


@dataclass
class Param:
  name: str
  typ: TypeRef
  is_mut: bool = False
  is_move: bool = False
  is_view: bool = False
  default: Any = None


@dataclass
class FnDecl:
  name: str  # e.g. "real_key" or "Interval.intersect"
  params: list[Param]
  ret_type: TypeRef | None
  body: Block
  overflow_wrap: bool = False


@dataclass
class Block:
  stmts: list[Any]
  tail: Any = None  # Optional trailing expression


# Statements
@dataclass
class LetStmt:
  pattern: Any
  typ: TypeRef | None
  value: Any
  else_block: Block | None = None


@dataclass
class AssignStmt:
  target: Any  # VarExpr | FieldExpr | IndexExpr
  op: str  # "=", "+=", "-=", "|=", "&="
  value: Any


@dataclass
class ReturnStmt:
  value: Any | None


@dataclass
class WhileStmt:
  cond: Any
  body: Block


@dataclass
class ForStmt:
  var: Any
  iterable: Any
  body: Block


@dataclass
class ContinueStmt:
  pass


@dataclass
class BreakStmt:
  pass


@dataclass
class ExprStmt:
  expr: Any


# Patterns
@dataclass
class VarPat:
  name: str


@dataclass
class WildPat:
  pass


@dataclass
class VariantPat:
  name: str
  args: list[Any] = field(default_factory=list)


@dataclass
class TuplePat:
  items: list[Any]


@dataclass
class OrPat:
  options: list[Any]


# Expressions
@dataclass
class NumLit:
  raw: str


@dataclass
class BoolLit:
  val: bool


@dataclass
class StrLit:
  raw: str


@dataclass
class CharLit:
  raw: str


@dataclass
class VarExpr:
  name: str


@dataclass
class VariantExpr:
  name: str
  args: list[Any] = field(default_factory=list)


@dataclass
class FieldExpr:
  obj: Any
  field: str


@dataclass
class IndexExpr:
  obj: Any
  idx: Any


@dataclass
class CallExpr:
  callee: Any
  args: list[Any]


@dataclass
class StructLit:
  name: str
  fields: list[tuple[str, Any]]
  spread: Any = None


@dataclass
class ListLit:
  items: list[Any]


@dataclass
class TupleLit:
  items: list[Any]


@dataclass
class UnaryExpr:
  op: str
  expr: Any


@dataclass
class BinExpr:
  op: str
  left: Any
  right: Any


@dataclass
class IsExpr:
  expr: Any
  pattern: Any


@dataclass
class TryExpr:
  expr: Any


@dataclass
class IfExpr:
  cond: Any
  then_block: Block
  else_branch: Any = None  # Block | IfExpr | None


@dataclass
class MatchArm:
  pattern: Any
  guard: Any | None
  body: Any


@dataclass
class MatchExpr:
  scrutinee: Any
  arms: list[MatchArm]


@dataclass
class RangeExpr:
  start: Any
  end: Any


# ---------------------------------------------------------------------------
# Recursive-Descent Parser
# ---------------------------------------------------------------------------

class Parser:
  def __init__(self, tokens: list[Token]):
    self.tokens = tokens
    self.pos = 0

  def peek(self, offset: int = 0) -> Token:
    idx = min(self.pos + offset, len(self.tokens) - 1)
    return self.tokens[idx]

  def at(self, *kinds: str) -> bool:
    return self.peek().kind in kinds

  def consume(self, expected: str | None = None) -> Token:
    tok = self.peek()
    if expected is not None and tok.kind != expected:
      raise SyntaxError(
          f"Expected {expected!r} but got {tok.kind!r} ({tok.text!r}) at line {tok.line}:{tok.col}"
      )
    self.pos += 1
    return tok

  def match_tok(self, kind: str) -> Token | None:
    if self.at(kind):
      return self.consume()
    return None

  def parse_decl(self) -> StructDecl | EnumDecl | ConstDecl | FnDecl:
    overflow_wrap = False
    while self.at("ATTR"):
      attr = self.consume().text
      if "overflow(wrap)" in attr:
        overflow_wrap = True
    if self.at("pub", "priv"):
      self.consume()
    if self.at("const"):
      return self.parse_const()
    if self.at("struct"):
      return self.parse_struct()
    if self.at("enum"):
      return self.parse_enum()
    if self.at("fn"):
      return self.parse_fn(overflow_wrap=overflow_wrap)
    tok = self.peek()
    raise SyntaxError(f"Expected declaration at line {tok.line}:{tok.col}, got {tok.text!r}")

  def parse_type(self) -> TypeRef:
    if self.at("view"):
      self.consume()
    if self.match_tok("["):
      inner = self.parse_type()
      self.consume("]")
      return TypeRef("List", [inner], is_slice=True)
    if self.match_tok("("):
      items: list[TypeRef] = []
      if not self.at(")"):
        items.append(self.parse_type())
        while self.match_tok(","):
          if self.at(")"):
            break
          items.append(self.parse_type())
      self.consume(")")
      return TypeRef("Tuple", items, is_tuple=True)
    parts = [self.consume("IDENT").text]
    while self.match_tok("."):
      parts.append(self.consume("IDENT").text)
    name = ".".join(parts)
    args: list[TypeRef] = []
    if self.match_tok("<"):
      args.append(self.parse_type())
      while self.match_tok(","):
        args.append(self.parse_type())
      if self.at(">>"):
        tok = self.tokens[self.pos]
        self.tokens[self.pos : self.pos + 1] = [
            Token(">", ">", tok.line, tok.col),
            Token(">", ">", tok.line, tok.col + 1),
        ]
      self.consume(">")
    return TypeRef(name, args)

  def parse_const(self) -> ConstDecl:
    self.consume("const")
    name = self.consume("IDENT").text
    self.consume(":")
    typ = self.parse_type()
    self.consume("=")
    val = self.parse_expr()
    return ConstDecl(name, typ, val)

  def parse_struct(self) -> StructDecl:
    self.consume("struct")
    name = self.consume("IDENT").text
    self.consume("{")
    fields: list[FieldDef] = []
    while not self.at("}", "EOF"):
      if self.at("pub", "priv"):
        self.consume()
      fname = self.consume("IDENT").text
      self.consume(":")
      ftyp = self.parse_type()
      default = None
      if self.match_tok("="):
        default = self.parse_expr()
      self.match_tok(",")
      fields.append(FieldDef(fname, ftyp, default))
    self.consume("}")
    return StructDecl(name, fields)

  def parse_enum(self) -> EnumDecl:
    self.consume("enum")
    name = self.consume("IDENT").text
    self.consume("{")
    variants: list[EnumVariant] = []
    while not self.at("}", "EOF"):
      vname = self.consume("IDENT").text
      vfields: list[TypeRef] = []
      if self.match_tok("("):
        if not self.at(")"):
          vfields.append(self.parse_type())
          while self.match_tok(","):
            vfields.append(self.parse_type())
        self.consume(")")
      self.match_tok(",")
      variants.append(EnumVariant(vname, vfields))
    self.consume("}")
    return EnumDecl(name, variants)

  def parse_fn(self, overflow_wrap: bool = False) -> FnDecl:
    self.consume("fn")
    name = self.consume("IDENT").text
    if self.match_tok("."):
      name = f"{name}.{self.consume('IDENT').text}"
    if self.match_tok("<"):
      depth = 1
      while depth > 0 and not self.at("EOF"):
        if self.at("<"):
          depth += 1
        elif self.at(">"):
          depth -= 1
        self.consume()
    self.consume("(")
    params: list[Param] = []
    while not self.at(")", "EOF"):
      is_mut = bool(self.match_tok("mut"))
      is_move = bool(self.match_tok("move"))
      is_view = bool(self.match_tok("view"))
      pname = self.consume("IDENT").text
      self.consume(":")
      ptyp = self.parse_type()
      default = None
      if self.match_tok("="):
        default = self.parse_expr()
      params.append(Param(pname, ptyp, is_mut=is_mut, is_move=is_move, is_view=is_view, default=default))
      if not self.match_tok(","):
        break
    self.consume(")")
    ret_type = None
    if self.match_tok("->"):
      ret_type = self.parse_type()
    # Skip optional `requires ...`, `needs { ... }`, `fails { ... }` before `{`
    while not self.at("{", "EOF"):
      if self.at("needs", "fails"):
        self.consume()
        if self.match_tok("{"):
          depth = 1
          while depth > 0 and not self.at("EOF"):
            if self.at("{"):
              depth += 1
            elif self.at("}"):
              depth -= 1
            self.consume()
      elif self.at("requires"):
        self.consume()
        self.parse_expr()
      else:
        break
    body = self.parse_block()
    return FnDecl(name, params, ret_type, body, overflow_wrap=overflow_wrap)

  def parse_block(self) -> Block:
    self.consume("{")
    stmts: list[Any] = []
    tail = None
    while not self.at("}", "EOF"):
      if self.at("let"):
        stmts.append(self.parse_let())
        self.match_tok(";")
        continue
      if self.at("return"):
        self.consume()
        if self.at("}", ";"):
          val = None
        else:
          val = self.parse_expr()
        stmts.append(ReturnStmt(val))
        self.match_tok(";")
        continue
      if self.at("while"):
        stmts.append(self.parse_while())
        self.match_tok(";")
        continue
      if self.at("for"):
        stmts.append(self.parse_for())
        self.match_tok(";")
        continue
      if self.at("continue"):
        self.consume()
        stmts.append(ContinueStmt())
        self.match_tok(";")
        continue
      if self.at("break"):
        self.consume()
        stmts.append(BreakStmt())
        self.match_tok(";")
        continue
      expr = self.parse_expr()
      if self.at("=", "+=", "-=", "|=", "&=", "^="):
        op = self.consume().kind
        rhs = self.parse_expr()
        stmts.append(AssignStmt(expr, op, rhs))
        self.match_tok(";")
        continue
      if self.match_tok(";"):
        stmts.append(ExprStmt(expr))
        continue
      if self.at("}"):
        tail = expr
        break
      stmts.append(ExprStmt(expr))
    self.consume("}")
    return Block(stmts, tail)

  def parse_let(self) -> LetStmt:
    self.consume("let")
    pat = self.parse_pattern()
    typ = None
    if self.match_tok(":"):
      typ = self.parse_type()
    self.consume("=")
    val = self.parse_expr()
    else_blk = None
    if self.match_tok("else"):
      else_blk = self.parse_block()
    return LetStmt(pat, typ, val, else_blk)

  def parse_while(self) -> WhileStmt:
    self.consume("while")
    cond = self.parse_expr(no_struct=True)
    body = self.parse_block()
    return WhileStmt(cond, body)

  def parse_for(self) -> ForStmt:
    self.consume("for")
    var = self.parse_pattern()
    self.consume("in")
    it = self.parse_expr(no_struct=True)
    body = self.parse_block()
    return ForStmt(var, it, body)

  def parse_pattern(self) -> Any:
    first = self.parse_atom_pattern()
    if self.at("|"):
      opts = [first]
      while self.match_tok("|"):
        opts.append(self.parse_atom_pattern())
      return OrPat(opts)
    return first

  def parse_atom_pattern(self) -> Any:
    if self.match_tok("."):
      vname = self.consume("IDENT").text
      args: list[Any] = []
      if self.match_tok("("):
        if not self.at(")"):
          args.append(self.parse_pattern())
          while self.match_tok(","):
            if self.at(")"):
              break
            args.append(self.parse_pattern())
        self.consume(")")
      return VariantPat(vname, args)
    if self.match_tok("("):
      items: list[Any] = []
      if not self.at(")"):
        items.append(self.parse_pattern())
        while self.match_tok(","):
          if self.at(")"):
            break
          items.append(self.parse_pattern())
      self.consume(")")
      return TuplePat(items)
    tok = self.consume("IDENT")
    if tok.text == "_":
      return WildPat()
    return VarPat(tok.text)

  # Precedence-climbing expression parser
  def parse_expr(self, no_struct: bool = False) -> Any:
    return self.parse_coalesce(no_struct)

  def parse_coalesce(self, no_struct: bool) -> Any:
    left = self.parse_or(no_struct)
    while self.match_tok("??"):
      right = self.parse_or(no_struct)
      left = BinExpr("??", left, right)
    return left

  def parse_or(self, no_struct: bool) -> Any:
    left = self.parse_and(no_struct)
    while self.match_tok("||"):
      right = self.parse_and(no_struct)
      left = BinExpr("||", left, right)
    return left

  def parse_and(self, no_struct: bool) -> Any:
    left = self.parse_cmp(no_struct)
    while self.match_tok("&&"):
      right = self.parse_cmp(no_struct)
      left = BinExpr("&&", left, right)
    return left

  def parse_cmp(self, no_struct: bool) -> Any:
    left = self.parse_bitor(no_struct)
    if self.match_tok("is"):
      pat = self.parse_pattern()
      return IsExpr(left, pat)
    if self.at("==", "!=", "<", "<=", ">", ">="):
      op = self.consume().kind
      right = self.parse_bitor(no_struct)
      return BinExpr(op, left, right)
    return left

  def parse_bitor(self, no_struct: bool) -> Any:
    left = self.parse_bitxor(no_struct)
    while self.match_tok("|"):
      right = self.parse_bitxor(no_struct)
      left = BinExpr("|", left, right)
    return left

  def parse_bitxor(self, no_struct: bool) -> Any:
    left = self.parse_bitand(no_struct)
    while self.match_tok("^"):
      right = self.parse_bitand(no_struct)
      left = BinExpr("^", left, right)
    return left

  def parse_bitand(self, no_struct: bool) -> Any:
    left = self.parse_shift(no_struct)
    while self.match_tok("&"):
      right = self.parse_shift(no_struct)
      left = BinExpr("&", left, right)
    return left

  def parse_shift(self, no_struct: bool) -> Any:
    left = self.parse_range(no_struct)
    while self.at("<<", ">>"):
      op = self.consume().kind
      right = self.parse_range(no_struct)
      left = BinExpr(op, left, right)
    return left

  def parse_range(self, no_struct: bool) -> Any:
    left = self.parse_add(no_struct)
    if self.match_tok(".."):
      if self.at("]", ")", ",", ";", "}"):
        return RangeExpr(left, None)
      right = self.parse_add(no_struct)
      return RangeExpr(left, right)
    return left

  def parse_add(self, no_struct: bool) -> Any:
    left = self.parse_mul(no_struct)
    while self.at("+", "-"):
      op = self.consume().kind
      right = self.parse_mul(no_struct)
      left = BinExpr(op, left, right)
    return left

  def parse_mul(self, no_struct: bool) -> Any:
    left = self.parse_unary(no_struct)
    while self.at("*", "/", "%"):
      op = self.consume().kind
      right = self.parse_unary(no_struct)
      left = BinExpr(op, left, right)
    return left

  def parse_unary(self, no_struct: bool) -> Any:
    if self.at("-", "!", "~"):
      op = self.consume().kind
      return UnaryExpr(op, self.parse_unary(no_struct))
    if self.at("move", "mut"):
      self.consume()
      return self.parse_unary(no_struct)
    return self.parse_postfix(no_struct)

  def parse_postfix(self, no_struct: bool) -> Any:
    expr = self.parse_primary(no_struct)
    while True:
      if self.at(".") and not (
          self.peek().line > self.tokens[self.pos - 1].line
          and (isinstance(expr, (IfExpr, MatchExpr))
               or (self.peek(1).kind == "IDENT" and self.peek(1).text[:1].isupper()))
      ):
        self.consume(".")
        fld = self.consume("IDENT").text if self.at("IDENT") else self.consume("NUM").text
        expr = FieldExpr(expr, fld)
      elif self.match_tok("("):
        args: list[Any] = []
        if not self.at(")"):
          args.append(self.parse_expr())
          while self.match_tok(","):
            if self.at(")"):
              break
            args.append(self.parse_expr())
        self.consume(")")
        expr = CallExpr(expr, args)
      elif self.match_tok("["):
        idx = self.parse_expr()
        self.consume("]")
        expr = IndexExpr(expr, idx)
      elif self.match_tok("?"):
        expr = TryExpr(expr)
      elif not no_struct and self.at("{") and isinstance(expr, (VarExpr, FieldExpr)):
        # Struct literal `Name { f: v, ... }` — only when name starts uppercase
        name = _dotted_name(expr)
        if name and name.split(".")[-1][0].isupper():
          expr = self.parse_struct_lit(name)
        else:
          break
      else:
        break
    return expr

  def parse_struct_lit(self, name: str) -> StructLit:
    self.consume("{")
    fields: list[tuple[str, Any]] = []
    spread = None
    while not self.at("}", "EOF"):
      if self.match_tok(".."):
        spread = self.parse_expr()
        self.match_tok(",")
        break
      fname = self.consume("IDENT").text
      self.consume(":")
      fval = self.parse_expr()
      fields.append((fname, fval))
      if not self.match_tok(","):
        break
    self.consume("}")
    return StructLit(name, fields, spread)

  def parse_primary(self, no_struct: bool) -> Any:
    if self.at("if"):
      return self.parse_if()
    if self.at("match"):
      return self.parse_match()
    if self.at("NUM"):
      return NumLit(self.consume().text)
    if self.at("true"):
      self.consume()
      return BoolLit(True)
    if self.at("false"):
      self.consume()
      return BoolLit(False)
    if self.at("STR"):
      return StrLit(self.consume().text)
    if self.at("CHAR"):
      return CharLit(self.consume().text)
    if self.match_tok("."):
      vname = self.consume("IDENT").text
      args: list[Any] = []
      if self.match_tok("("):
        if not self.at(")"):
          args.append(self.parse_expr())
          while self.match_tok(","):
            if self.at(")"):
              break
            args.append(self.parse_expr())
        self.consume(")")
      return VariantExpr(vname, args)
    if self.match_tok("["):
      items: list[Any] = []
      if not self.at("]"):
        items.append(self.parse_expr())
        while self.match_tok(","):
          if self.at("]"):
            break
          items.append(self.parse_expr())
      self.consume("]")
      return ListLit(items)
    if self.match_tok("("):
      if self.match_tok(")"):
        return TupleLit([])
      first = self.parse_expr()
      if self.match_tok(","):
        items = [first]
        if not self.at(")"):
          items.append(self.parse_expr())
          while self.match_tok(","):
            if self.at(")"):
              break
            items.append(self.parse_expr())
        self.consume(")")
        return TupleLit(items)
      self.consume(")")
      return first
    if self.at("IDENT"):
      return VarExpr(self.consume().text)
    tok = self.peek()
    raise SyntaxError(f"Unexpected token {tok.kind!r} ({tok.text!r}) at line {tok.line}:{tok.col}")

  def parse_if(self) -> IfExpr:
    self.consume("if")
    cond = self.parse_expr(no_struct=True)
    then_blk = self.parse_block()
    else_branch = None
    if self.match_tok("else"):
      if self.at("if"):
        else_branch = self.parse_if()
      else:
        else_branch = self.parse_block()
    return IfExpr(cond, then_blk, else_branch)

  def parse_match(self) -> MatchExpr:
    self.consume("match")
    scrut = self.parse_expr(no_struct=True)
    self.consume("{")
    arms: list[MatchArm] = []
    while not self.at("}", "EOF"):
      pat = self.parse_pattern()
      guard = None
      if self.match_tok("if"):
        guard = self.parse_expr(no_struct=True)
      self.consume("=>")
      if self.at("{"):
        body: Any = self.parse_block()
      else:
        body = self.parse_expr()
      self.match_tok(",")
      arms.append(MatchArm(pat, guard, body))
    self.consume("}")
    return MatchExpr(scrut, arms)


def _dotted_name(expr: Any) -> str | None:
  if isinstance(expr, VarExpr):
    return expr.name
  if isinstance(expr, FieldExpr):
    p = _dotted_name(expr.obj)
    return f"{p}.{expr.field}" if p else None
  return None


def parse_blood_decl(raw_source: str, start_line: int = 1) -> StructDecl | EnumDecl | ConstDecl | FnDecl:
  tokens = tokenize(raw_source, start_line=start_line)
  parser = Parser(tokens)
  decl = parser.parse_decl()
  return decl


# ---------------------------------------------------------------------------
# Lean 4 Code Generator (AST -> Lean 4)
# ---------------------------------------------------------------------------

TYPE_MAP = {
    "i64": "Int64",
    "u64": "UInt64",
    "i32": "Int32",
    "u32": "UInt32",
    "u8": "UInt8",
    "bool": "Bool",
    "f64": "Float",
    "str": "String",
    "Ordering": "Ordering",
    "exec.Wide": "Wide",
    "tabular.TextRange": "TextRange",
    "scan.IntRange": "IntRange",
}

LEAN_RESERVED = {"end", "in", "by", "do", "match", "with", "if", "then", "else", "let", "fun", "from", "where", "empty"}


def lean_ident(name: str, *, allow_empty: bool = False) -> str:
  if name == "empty" and allow_empty:
    return "empty"
  if name in ("end", "where", "from", "match", "in", "open", "meta"):
    return f"«{name}»"
  return name


def emit_type(t: TypeRef) -> str:
  if t.is_tuple:
    return " × ".join(emit_type(a) for a in t.args) if t.args else "Unit"
  if t.is_slice or t.name == "Vec":
    return f"List ({emit_type(t.args[0])})"
  if t.name == "Option":
    return f"Option ({emit_type(t.args[0])})"
  base = TYPE_MAP.get(t.name, t.name.split(".")[-1])
  if t.args:
    return f"{base} " + " ".join(f"({emit_type(a)})" for a in t.args)
  return base


def _clean_num(raw: str) -> tuple[str, str | None]:
  for suf in ("u64", "i64", "u32", "i32", "u8", "i8", "u16", "i16", "f64", "f32"):
    if raw.endswith(suf) and len(raw) > len(suf):
      return raw[: -len(suf)].replace("_", ""), suf
  return raw.replace("_", ""), None


def _expr_contains_try(node: Any) -> bool:
  if isinstance(node, TryExpr):
    return True
  if isinstance(node, (BinExpr,)):
    return _expr_contains_try(node.left) or _expr_contains_try(node.right)
  if isinstance(node, UnaryExpr):
    return _expr_contains_try(node.expr)
  if isinstance(node, CallExpr):
    return _expr_contains_try(node.callee) or any(_expr_contains_try(a) for a in node.args)
  if isinstance(node, FieldExpr):
    return _expr_contains_try(node.obj)
  if isinstance(node, IndexExpr):
    return _expr_contains_try(node.obj) or _expr_contains_try(node.idx)
  if isinstance(node, VariantExpr):
    return any(_expr_contains_try(a) for a in node.args)
  if isinstance(node, TupleLit):
    return any(_expr_contains_try(a) for a in node.items)
  if isinstance(node, ListLit):
    return any(_expr_contains_try(a) for a in node.items)
  if isinstance(node, StructLit):
    return any(_expr_contains_try(v) for _, v in node.fields)
  if isinstance(node, IfExpr):
    return (_expr_contains_try(node.cond) or _block_contains_try(node.then_block) or
            (node.else_branch is not None and (
                _block_contains_try(node.else_branch) if isinstance(node.else_branch, Block)
                else _expr_contains_try(node.else_branch))))
  if isinstance(node, MatchExpr):
    return _expr_contains_try(node.scrutinee) or any(
        _block_contains_try(a.body) if isinstance(a.body, Block) else _expr_contains_try(a.body)
        for a in node.arms
    )
  return False


def _block_contains_try(blk: Block) -> bool:
  for s in blk.stmts:
    if isinstance(s, LetStmt):
      if _expr_contains_try(s.value) or (s.else_block and _block_contains_try(s.else_block)):
        return True
    elif isinstance(s, AssignStmt):
      if _expr_contains_try(s.value):
        return True
    elif isinstance(s, ReturnStmt):
      if s.value and _expr_contains_try(s.value):
        return True
    elif isinstance(s, ExprStmt):
      if _expr_contains_try(s.expr):
        return True
    elif isinstance(s, WhileStmt):
      if _expr_contains_try(s.cond) or _block_contains_try(s.body):
        return True
    elif isinstance(s, ForStmt):
      if _expr_contains_try(s.iterable) or _block_contains_try(s.body):
        return True
  return blk.tail is not None and _expr_contains_try(blk.tail)


def _flatten_and(expr: Any) -> list[Any]:
  if isinstance(expr, BinExpr) and expr.op == "&&":
    return _flatten_and(expr.left) + _flatten_and(expr.right)
  return [expr]


MUTATING_VEC_METHODS = {"push", "append_copy", "sort", "dedup", "clear", "truncate"}


def _root_var_name(expr: Any) -> str | None:
  if isinstance(expr, VarExpr):
    return expr.name
  if isinstance(expr, FieldExpr):
    return _root_var_name(expr.obj)
  if isinstance(expr, IndexExpr):
    return _root_var_name(expr.obj)
  return None


def _pattern_var_names(pat: Any) -> list[str]:
  if isinstance(pat, VarPat):
    return [pat.name]
  if isinstance(pat, TuplePat):
    out: list[str] = []
    for p in pat.items:
      out.extend(_pattern_var_names(p))
    return out
  if isinstance(pat, VariantPat):
    out = []
    for a in pat.args:
      out.extend(_pattern_var_names(a))
    return out
  if isinstance(pat, OrPat):
    return _pattern_var_names(pat.options[0]) if pat.options else []
  return []


def _mutated_vars_block(blk: Block, outer_scope: set[str], out: list[str]) -> None:
  local_bound: set[str] = set()
  for stmt in blk.stmts:
    if isinstance(stmt, LetStmt):
      if stmt.else_block is not None:
        _mutated_vars_block(stmt.else_block, outer_scope - local_bound, out)
      for v in _pattern_var_names(stmt.pattern):
        local_bound.add(v)
    elif isinstance(stmt, AssignStmt):
      rv = _root_var_name(stmt.target)
      if rv and rv in outer_scope and rv not in local_bound and rv not in out:
        out.append(rv)
    elif isinstance(stmt, ExprStmt):
      e = stmt.expr
      if isinstance(e, CallExpr) and isinstance(e.callee, FieldExpr) and e.callee.field in MUTATING_VEC_METHODS:
        rv = _root_var_name(e.callee.obj)
        if rv and rv in outer_scope and rv not in local_bound and rv not in out:
          out.append(rv)
      elif isinstance(e, IfExpr):
        _mutated_vars_if(e, outer_scope - local_bound, out)
    elif isinstance(stmt, ForStmt):
      inner_scope = (outer_scope - local_bound) - set(_pattern_var_names(stmt.var))
      _mutated_vars_block(stmt.body, inner_scope, out)
    elif isinstance(stmt, WhileStmt):
      _mutated_vars_block(stmt.body, outer_scope - local_bound, out)
  if isinstance(blk.tail, IfExpr):
    _mutated_vars_if(blk.tail, outer_scope - local_bound, out)
  elif isinstance(blk.tail, CallExpr) and isinstance(blk.tail.callee, FieldExpr) and blk.tail.callee.field in MUTATING_VEC_METHODS:
    rv = _root_var_name(blk.tail.callee.obj)
    if rv and rv in outer_scope and rv not in local_bound and rv not in out:
      out.append(rv)


def _mutated_vars_if(ife: IfExpr, outer_scope: set[str], out: list[str]) -> None:
  _mutated_vars_block(ife.then_block, outer_scope, out)
  if isinstance(ife.else_branch, Block):
    _mutated_vars_block(ife.else_branch, outer_scope, out)
  elif isinstance(ife.else_branch, IfExpr):
    _mutated_vars_if(ife.else_branch, outer_scope, out)


def _mutated_vars(node: Any, outer_scope: set[str]) -> list[str]:
  out: list[str] = []
  if isinstance(node, Block):
    _mutated_vars_block(node, outer_scope, out)
  elif isinstance(node, IfExpr):
    _mutated_vars_if(node, outer_scope, out)
  return out


def _block_has_return(blk: Block) -> bool:
  for s in blk.stmts:
    if isinstance(s, ReturnStmt):
      return True
    if isinstance(s, LetStmt) and s.else_block and _block_has_return(s.else_block):
      return True
    if isinstance(s, ExprStmt) and isinstance(s.expr, IfExpr) and _if_has_return(s.expr):
      return True
    if isinstance(s, ForStmt) and _block_has_return(s.body):
      return True
    if isinstance(s, WhileStmt) and _block_has_return(s.body):
      return True
  return isinstance(blk.tail, IfExpr) and _if_has_return(blk.tail)


def _if_has_return(ife: IfExpr) -> bool:
  if _block_has_return(ife.then_block):
    return True
  if isinstance(ife.else_branch, Block):
    return _block_has_return(ife.else_branch)
  if isinstance(ife.else_branch, IfExpr):
    return _if_has_return(ife.else_branch)
  return False


def _block_has_control_flow(blk: Block) -> bool:
  for s in blk.stmts:
    if isinstance(s, (ReturnStmt, ContinueStmt, BreakStmt)):
      return True
    if isinstance(s, LetStmt) and s.else_block and _block_has_control_flow(s.else_block):
      return True
    if isinstance(s, ExprStmt) and isinstance(s.expr, IfExpr) and _if_has_control_flow(s.expr):
      return True
    if isinstance(s, ForStmt) and _block_has_return(s.body):
      return True
  return isinstance(blk.tail, IfExpr) and _if_has_control_flow(blk.tail)


def _if_has_control_flow(ife: IfExpr) -> bool:
  if _block_has_control_flow(ife.then_block):
    return True
  if isinstance(ife.else_branch, Block):
    return _block_has_control_flow(ife.else_branch)
  if isinstance(ife.else_branch, IfExpr):
    return _if_has_control_flow(ife.else_branch)
  return False


def _format_state_tuple(var_names: list[str]) -> tuple[str, str]:
  """Return `(pattern, expr)` for a list of mutated state variables."""
  if not var_names:
    return "_", "()"
  if len(var_names) == 1:
    ident = lean_ident(var_names[0])
    return ident, ident
  tup = "(" + ", ".join(lean_ident(v) for v in var_names) + ")"
  return tup, tup


@dataclass
class EmitCtx:
  """Context for lowering a Blood AST module to Lean 4."""
  # Map Blood names like "Interval.empty" -> "Interval.emptyVal" where Lean clashes
  rename_fns: dict[str, str] = field(default_factory=dict)
  # Known struct types and their field types, for smart codegen
  struct_fields: dict[str, list[FieldDef]] = field(default_factory=dict)
  # Known enum names
  enum_names: set[str] = field(default_factory=set)
  # Known variable types inside current function
  var_types: dict[str, TypeRef] = field(default_factory=dict)
  # Current function return type
  ret_type: TypeRef | None = None
  # Optional single `mut` receiver parameter name and whether the Blood fn has no return type
  mut_param: str | None = None
  mut_void: bool = False
  # Active loop lowering context ("foldl" | "foldLoop" | None) and state expression
  in_loop: str | None = None
  loop_state: str | None = None
  # Optional custom method lowering hooks
  method_hooks: dict[str, Any] = field(default_factory=dict)
  # Counter for fresh temps
  tmp_id: int = 0

  def fresh(self, prefix: str = "_t") -> str:
    self.tmp_id += 1
    return f"{prefix}{self.tmp_id}"

  def clone_scope(self) -> EmitCtx:
    return EmitCtx(
        rename_fns=self.rename_fns,
        struct_fields=self.struct_fields,
        enum_names=self.enum_names,
        var_types=dict(self.var_types),
        ret_type=self.ret_type,
        mut_param=self.mut_param,
        mut_void=self.mut_void,
        in_loop=self.in_loop,
        loop_state=self.loop_state,
        method_hooks=self.method_hooks,
        tmp_id=self.tmp_id,
    )


class BloodToLeanCompiler:
  def __init__(self, ctx: EmitCtx | None = None):
    self.ctx = ctx or EmitCtx()

  def emit_struct(self, d: StructDecl) -> str:
    self.ctx.struct_fields[d.name] = d.fields
    lines = [f"structure {d.name} where"]
    for f in d.fields:
      fname = lean_ident(f.name, allow_empty=True)
      ft = emit_type(f.typ)
      if f.default is not None:
        dv = self.emit_expr(f.default, self.ctx)
        lines.append(f"  {fname} : {ft} := {dv}")
      else:
        lines.append(f"  {fname} : {ft}")
    lines.append("  deriving DecidableEq, Repr")
    return "\n".join(lines)

  def emit_enum(self, d: EnumDecl) -> str:
    self.ctx.enum_names.add(d.name)
    lines = [f"inductive {d.name} where"]
    for v in d.variants:
      if v.fields:
        lines.append(f"  | {v.name} : " + " → ".join(emit_type(ft) for ft in v.fields) + f" → {d.name}")
      else:
        lines.append(f"  | {v.name}")
    lines.append("  deriving DecidableEq, Repr")
    return "\n".join(lines)

  def emit_const(self, d: ConstDecl) -> str:
    t = emit_type(d.typ)
    v = self.emit_expr(d.value, self.ctx)
    return f"def {d.name} : {t} := {v}"

  def emit_fn(self, d: FnDecl) -> str:
    fn_name = self.ctx.rename_fns.get(d.name, d.name)
    fctx = self.ctx.clone_scope()
    fctx.ret_type = d.ret_type
    mut_params = [p for p in d.params if p.is_mut]
    if len(mut_params) == 1:
      fctx.mut_param = mut_params[0].name
      fctx.mut_void = (d.ret_type is None)
    param_strs: list[str] = []
    for p in d.params:
      fctx.var_types[p.name] = p.typ
      pname = lean_ident(p.name)
      pt = emit_type(p.typ)
      if p.default is not None:
        dv = self.emit_expr(p.default, fctx)
        param_strs.append(f"({pname} : {pt} := {dv})")
      else:
        param_strs.append(f"({pname} : {pt})")
    if fctx.mut_param is not None:
      mp = mut_params[0]
      if d.ret_type is None:
        ret_s = f" : {emit_type(mp.typ)}"
      else:
        ret_s = f" : {emit_type(mp.typ)} × {emit_type(d.ret_type)}"
    else:
      ret_s = f" : {emit_type(d.ret_type)}" if d.ret_type else ""
    params_part = (" " + " ".join(param_strs)) if param_strs else ""

    use_do = (
        fctx.mut_param is None
        and d.ret_type is not None
        and d.ret_type.name == "Option"
        and _block_contains_try(d.body)
    )
    if use_do:
      body_code = self.emit_option_do_block(d.body, fctx, indent=2)
      return f"def {fn_name}{params_part}{ret_s} := do\n{body_code}"
    body_code = self.emit_block(d.body, fctx, indent=2, is_fn_tail=True)
    return f"def {fn_name}{params_part}{ret_s} :=\n{body_code}"

  # -- Option-do block (for functions using `?`) ----------------------------

  def emit_option_do_block(self, blk: Block, ctx: EmitCtx, indent: int, pure_tail: bool = False) -> str:
    pad = " " * indent
    lines: list[str] = []
    for stmt in blk.stmts:
      if isinstance(stmt, LetStmt):
        if stmt.else_block is not None and isinstance(stmt.pattern, VariantPat) and stmt.pattern.name == "Some":
          bind_pat = self.emit_pattern(stmt.pattern.args[0])
          val_s = self.emit_expr_do(stmt.value, ctx, lines, pad)
          lines.append(f"{pad}let {bind_pat} ← {val_s}")
        elif isinstance(stmt.value, IfExpr) and _expr_contains_try(stmt.value):
          pat_s = self.emit_pattern(stmt.pattern)
          val_s = self.emit_expr_do(stmt.value, ctx, lines, pad, pure_branches=True)
          if stmt.typ is not None and isinstance(stmt.pattern, VarPat):
            ctx.var_types[stmt.pattern.name] = stmt.typ
            lines.append(f"{pad}let {pat_s} : {emit_type(stmt.typ)} ← {val_s}")
          else:
            lines.append(f"{pad}let {pat_s} ← {val_s}")
        else:
          pat_s = self.emit_pattern(stmt.pattern)
          val_s = self.emit_expr_do(stmt.value, ctx, lines, pad)
          if stmt.typ is not None and isinstance(stmt.pattern, VarPat):
            ctx.var_types[stmt.pattern.name] = stmt.typ
            lines.append(f"{pad}let {pat_s} : {emit_type(stmt.typ)} := {val_s}")
          else:
            lines.append(f"{pad}let {pat_s} := {val_s}")
      elif isinstance(stmt, ReturnStmt):
        v = self.emit_expr_do(stmt.value, ctx, lines, pad)
        lines.append(f"{pad}return {v}")
      else:
        raise NotImplementedError(f"Unsupported statement in Option-do block: {stmt}")
    if blk.tail is not None:
      t = self.emit_expr_do(blk.tail, ctx, lines, pad)
      lines.append(f"{pad}pure ({t})" if pure_tail else f"{pad}{t}")
    return "\n".join(lines)

  def emit_expr_do(self, expr: Any, ctx: EmitCtx, lines: list[str], pad: str, pure_branches: bool = False) -> str:
    if isinstance(expr, TryExpr):
      inner = self.emit_expr_do(expr.expr, ctx, lines, pad)
      tmp = ctx.fresh("_opt")
      lines.append(f"{pad}let {tmp} ← {inner}")
      return tmp
    if isinstance(expr, CallExpr):
      if isinstance(expr.callee, FieldExpr) and _expr_contains_try(expr.callee.obj):
        obj_s = self.emit_expr_do(expr.callee.obj, ctx, lines, pad)
        fake = CallExpr(FieldExpr(VarExpr(obj_s), expr.callee.field), expr.args)
        return self.emit_expr_do(fake, ctx, lines, pad)
      new_args = [
          VarExpr(self.emit_expr_do(a, ctx, lines, pad)) if _expr_contains_try(a) else a
          for a in expr.args
      ]
      return self.emit_expr(CallExpr(expr.callee, new_args), ctx)
    if isinstance(expr, IfExpr) and _expr_contains_try(expr):
      cond_s = self.emit_expr(expr.cond, ctx)
      then_s = self.emit_option_do_block(expr.then_block, ctx.clone_scope(), len(pad) + 2, pure_tail=pure_branches)
      if isinstance(expr.else_branch, Block):
        else_s = self.emit_option_do_block(expr.else_branch, ctx.clone_scope(), len(pad) + 2, pure_tail=pure_branches)
      else:
        ev = self.emit_expr(expr.else_branch, ctx)
        else_s = f"{pad}  pure ({ev})" if pure_branches else f"{pad}  {ev}"
      return f"(if {cond_s} then do\n{then_s}\n{pad}else do\n{else_s})"
    return self.emit_expr(expr, ctx)

  # -- Pure CPS / Loop / Mutation block lowering ----------------------------

  def _wrap_return_value(self, val_code: str | None, ctx: EmitCtx) -> str:
    if ctx.mut_param is not None:
      mp = lean_ident(ctx.mut_param)
      inner = mp if (ctx.mut_void or val_code is None) else f"({mp}, {val_code})"
    else:
      inner = val_code if val_code is not None else "()"
    if ctx.in_loop == "foldLoop":
      return f"LoopFlow.done ({inner})"
    return inner

  def _emit_update(self, target: Any, rhs_code: str, rest_code: str, ctx: EmitCtx, indent: int) -> str:
    pad = " " * indent
    if isinstance(target, VarExpr):
      vname = lean_ident(target.name)
      return f"{pad}let {vname} := {rhs_code}\n{rest_code}"
    if isinstance(target, FieldExpr) and isinstance(target.obj, VarExpr):
      sname = lean_ident(target.obj.name)
      fname = lean_ident(target.field, allow_empty=True)
      return f"{pad}let {sname} := {{ {sname} with {fname} := {rhs_code} }}\n{rest_code}"
    if isinstance(target, IndexExpr) and isinstance(target.obj, VarExpr):
      vname = lean_ident(target.obj.name)
      idx_s = self.emit_expr(target.idx, ctx, indent)
      return f"{pad}let {vname} := listSetU64 ({vname}) ({idx_s}) ({rhs_code})\n{rest_code}"
    if isinstance(target, IndexExpr) and isinstance(target.obj, FieldExpr) and isinstance(target.obj.obj, VarExpr):
      sname = lean_ident(target.obj.obj.name)
      fname = lean_ident(target.obj.field, allow_empty=True)
      idx_s = self.emit_expr(target.idx, ctx, indent)
      return f"{pad}let {sname} := {{ {sname} with {fname} := listSetU64 (({sname}).{fname}) ({idx_s}) ({rhs_code}) }}\n{rest_code}"
    raise NotImplementedError(f"Unsupported mutation target: {target}")

  def _emit_vec_mutation(self, call: CallExpr, rest_code: str, ctx: EmitCtx, indent: int) -> str:
    assert isinstance(call.callee, FieldExpr)
    target = call.callee.obj
    method = call.callee.field
    cur = self.emit_expr(target, ctx, indent)
    args = [self.emit_expr(a, ctx, indent) for a in call.args]
    if method == "push":
      rhs = f"({cur} ++ [{args[0]}])"
    elif method == "append_copy":
      rhs = f"({cur} ++ {args[0]})"
    elif method == "sort":
      rhs = f"(sortInt64 ({cur}))"
    elif method == "dedup":
      rhs = f"(dedupSorted ({cur}))"
    elif method == "clear":
      rhs = "[]"
    elif method == "truncate":
      rhs = f"(listTakeU64 ({cur}) ({args[0]}))"
    else:
      raise NotImplementedError(f"Unsupported mutating Vec method: {method}")
    return self._emit_update(target, rhs, rest_code, ctx, indent)

  def emit_block(self, blk: Block, ctx: EmitCtx, indent: int,
                 cont_code: str | None = None, is_fn_tail: bool = False) -> str:
    return self._emit_stmts(blk.stmts, blk.tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)

  def _emit_stmts(self, stmts: list[Any], tail: Any, ctx: EmitCtx, indent: int,
                  cont_code: str | None = None, is_fn_tail: bool = False) -> str:
    pad = " " * indent
    if not stmts:
      if tail is None:
        if cont_code is not None:
          return cont_code
        if is_fn_tail and ctx.mut_param is not None and ctx.mut_void:
          return f"{pad}{lean_ident(ctx.mut_param)}"
        return f"{pad}()"
      if isinstance(tail, CallExpr) and isinstance(tail.callee, FieldExpr) and tail.callee.field in MUTATING_VEC_METHODS:
        next_c = cont_code if cont_code is not None else (f"{pad}{lean_ident(ctx.mut_param)}" if (is_fn_tail and ctx.mut_param is not None and ctx.mut_void) else f"{pad}()")
        return self._emit_vec_mutation(tail, next_c, ctx, indent)
      if isinstance(tail, IfExpr) and tail.else_branch is None and cont_code is not None:
        return self._emit_if_stmt(tail, [], None, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
      tail_s = self.emit_expr(tail, ctx, indent)
      if is_fn_tail and ctx.mut_param is not None and not ctx.mut_void:
        return f"{pad}({lean_ident(ctx.mut_param)}, {tail_s})"
      return f"{pad}{tail_s}"

    stmt = stmts[0]
    rest = stmts[1:]

    if isinstance(stmt, ReturnStmt):
      val_s = self.emit_expr(stmt.value, ctx, indent) if stmt.value is not None else None
      return f"{pad}{self._wrap_return_value(val_s, ctx)}"

    if isinstance(stmt, ContinueStmt):
      if ctx.in_loop == "foldLoop":
        return f"{pad}LoopFlow.next ({ctx.loop_state})"
      if ctx.in_loop == "foldl":
        return f"{pad}{ctx.loop_state}"
      raise NotImplementedError("`continue` outside supported `for` loop")

    if isinstance(stmt, LetStmt):
      if stmt.else_block is not None:
        val_s = self.emit_expr(stmt.value, ctx, indent)
        pat_s = self.emit_pattern(stmt.pattern)
        c2 = ctx.clone_scope()
        self._bind_pattern_types(stmt.pattern, stmt.typ, c2)
        then_s = self._emit_stmts(rest, tail, c2, indent + 2, cont_code=cont_code, is_fn_tail=is_fn_tail)
        else_s = self.emit_block(stmt.else_block, ctx.clone_scope(), indent + 2, cont_code=cont_code, is_fn_tail=is_fn_tail)
        return f"{pad}match {val_s} with\n{pad}| {pat_s} =>\n{then_s}\n{pad}| _ =>\n{else_s}"
      val_s = self.emit_expr(stmt.value, ctx, indent)
      pat_s = self.emit_pattern(stmt.pattern)
      c2 = ctx.clone_scope()
      self._bind_pattern_types(stmt.pattern, stmt.typ, c2)
      rest_s = self._emit_stmts(rest, tail, c2, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
      if stmt.typ is not None and isinstance(stmt.pattern, VarPat):
        return f"{pad}let {pat_s} : {emit_type(stmt.typ)} := {val_s}\n{rest_s}"
      return f"{pad}let {pat_s} := {val_s}\n{rest_s}"

    if isinstance(stmt, AssignStmt):
      rhs = self.emit_expr(stmt.value, ctx, indent)
      if stmt.op == "=":
        val = rhs
      else:
        bop = stmt.op[:-1]
        cur = self.emit_expr(stmt.target, ctx, indent)
        val = self.emit_binop(bop, cur, rhs, ctx)
      rest_s = self._emit_stmts(rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
      return self._emit_update(stmt.target, val, rest_s, ctx, indent)

    if isinstance(stmt, ForStmt):
      return self._emit_for(stmt, rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)

    if isinstance(stmt, ExprStmt):
      e = stmt.expr
      if isinstance(e, CallExpr) and isinstance(e.callee, FieldExpr) and e.callee.field in MUTATING_VEC_METHODS:
        rest_s = self._emit_stmts(rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
        return self._emit_vec_mutation(e, rest_s, ctx, indent)
      if isinstance(e, IfExpr):
        return self._emit_if_stmt(e, rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
      e_s = self.emit_expr(e, ctx, indent)
      rest_s = self._emit_stmts(rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
      return f"{pad}let _ := {e_s}\n{rest_s}"

    raise NotImplementedError(f"Unsupported statement in pure block: {stmt}")

  def _emit_for(self, stmt: ForStmt, rest: list[Any], tail: Any, ctx: EmitCtx, indent: int,
                cont_code: str | None = None, is_fn_tail: bool = False) -> str:
    pad = " " * indent
    if isinstance(stmt.iterable, RangeExpr) and stmt.iterable.end is not None:
      s_code = self.emit_expr(stmt.iterable.start, ctx, indent)
      e_code = self.emit_expr(stmt.iterable.end, ctx, indent)
      iter_code = f"rangeU64 ({s_code}) ({e_code})"
    else:
      iter_code = self.emit_expr(stmt.iterable, ctx, indent)

    var_pat = self.emit_pattern(stmt.var)
    mut_vars = _mutated_vars(stmt.body, set(ctx.var_types.keys()))
    state_pat, state_expr = _format_state_tuple(mut_vars)
    has_ret = _block_has_return(stmt.body)

    loop_ctx = ctx.clone_scope()
    self._bind_pattern_types(stmt.var, None, loop_ctx)
    loop_ctx.loop_state = state_expr

    if has_ret:
      loop_ctx.in_loop = "foldLoop"
      loop_cont = f"{' ' * (indent + 2)}LoopFlow.next ({state_expr})"
      body_code = self.emit_block(stmt.body, loop_ctx, indent + 2, cont_code=loop_cont, is_fn_tail=False)
      rest_s = self._emit_stmts(rest, tail, ctx, indent + 2, cont_code=cont_code, is_fn_tail=is_fn_tail)
      done_rhs = "LoopFlow.done _ret" if ctx.in_loop == "foldLoop" else "_ret"
      return (
          f"{pad}match foldLoop ({iter_code}) ({state_expr}) (fun {state_pat} {var_pat} =>\n"
          f"{body_code}\n"
          f"{pad}) with\n"
          f"{pad}| .done _ret => {done_rhs}\n"
          f"{pad}| .next {state_pat} =>\n"
          f"{rest_s}"
      )

    loop_ctx.in_loop = "foldl"
    loop_cont = f"{' ' * (indent + 2)}{state_expr}"
    body_code = self.emit_block(stmt.body, loop_ctx, indent + 2, cont_code=loop_cont, is_fn_tail=False)
    rest_s = self._emit_stmts(rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
    return (
        f"{pad}let {state_pat} := ({iter_code}).foldl (fun {state_pat} {var_pat} =>\n"
        f"{body_code}\n"
        f"{pad}) {state_expr}\n"
        f"{rest_s}"
    )

  def _bind_pattern_types(self, pat: Any, typ: TypeRef | None, ctx: EmitCtx) -> None:
    if isinstance(pat, VarPat):
      ctx.var_types[pat.name] = typ if typ is not None else TypeRef("_")
    elif isinstance(pat, TuplePat):
      args = typ.args if (typ is not None and typ.is_tuple) else [None] * len(pat.items)
      for p, t in zip(pat.items, args):
        self._bind_pattern_types(p, t, ctx)
    elif isinstance(pat, VariantPat):
      for a in pat.args:
        self._bind_pattern_types(a, None, ctx)

  def _emit_if_stmt(self, ife: IfExpr, rest: list[Any], tail: Any, ctx: EmitCtx, indent: int,
                    cont_code: str | None = None, is_fn_tail: bool = False) -> str:
    """Lower statement-level `if` — pure state update when no return/continue, else CPS."""
    pad = " " * indent
    if not _if_has_control_flow(ife):
      mut_vars = _mutated_vars(ife, set(ctx.var_types.keys()))
      if mut_vars:
        state_pat, state_expr = _format_state_tuple(mut_vars)
        upd_ctx = ctx.clone_scope()
        upd_ctx.in_loop = None
        upd_ctx.loop_state = None
        fallthrough = f"{' ' * (indent + 4)}{state_expr}"
        then_code = self.emit_block(ife.then_block, upd_ctx.clone_scope(), indent + 4, cont_code=fallthrough, is_fn_tail=False)
        if ife.else_branch is None:
          else_code = fallthrough
        elif isinstance(ife.else_branch, Block):
          else_code = self.emit_block(ife.else_branch, upd_ctx.clone_scope(), indent + 4, cont_code=fallthrough, is_fn_tail=False)
        else:
          else_code = self._emit_if_stmt(ife.else_branch, [], None, upd_ctx.clone_scope(), indent + 4, cont_code=fallthrough, is_fn_tail=False)
        guard_code = self._emit_guard_chain(_flatten_and(ife.cond), then_code, else_code, upd_ctx, indent + 2)
        rest_s = self._emit_stmts(rest, tail, ctx, indent, cont_code=cont_code, is_fn_tail=is_fn_tail)
        return f"{pad}let {state_pat} :=\n{guard_code}\n{rest_s}"
    conjuncts = _flatten_and(ife.cond)
    else_code = self._emit_stmts(rest, tail, ctx.clone_scope(), indent + 2, cont_code=cont_code, is_fn_tail=is_fn_tail)
    then_code = self.emit_block(ife.then_block, ctx.clone_scope(), indent + 2, cont_code=else_code, is_fn_tail=is_fn_tail)
    return self._emit_guard_chain(conjuncts, then_code, else_code, ctx, indent)

  def _indent_block(self, code: str, target_indent: int) -> str:
    lines = code.splitlines()
    non_empty = [l for l in lines if l.strip()]
    if not non_empty:
      return code
    cur = min(len(l) - len(l.lstrip(" ")) for l in non_empty)
    if cur >= target_indent:
      return code
    extra = " " * (target_indent - cur)
    return "\n".join((extra + l) if l.strip() else l for l in lines)

  def _emit_guard_chain(self, conjuncts: list[Any], then_code: str, else_code: str,
                        ctx: EmitCtx, indent: int) -> str:
    pad = " " * indent
    if not conjuncts:
      return self._indent_block(then_code, indent)
    head = conjuncts[0]
    more = conjuncts[1:]
    indented_else = self._indent_block(else_code, indent + 2)
    if isinstance(head, IsExpr):
      scrut = self.emit_expr(head.expr, ctx, indent)
      if isinstance(head.pattern, OrPat):
        arms = " | ".join(self.emit_pattern(o) for o in head.pattern.options)
        cond_s = f"(match {scrut} with | {arms} => true | _ => false)"
        inner = self._emit_guard_chain(more, then_code, else_code, ctx, indent + 2)
        return f"{pad}if {cond_s} then\n{inner}\n{pad}else\n{indented_else}"
      pat_s = self.emit_pattern(head.pattern)
      c2 = ctx.clone_scope()
      self._bind_pattern_types(head.pattern, None, c2)
      inner = self._emit_guard_chain(more, then_code, else_code, c2, indent + 2)
      return f"{pad}match {scrut} with\n{pad}| {pat_s} =>\n{inner}\n{pad}| _ =>\n{indented_else}"
    cond_s = self.emit_expr(head, ctx, indent)
    inner = self._emit_guard_chain(more, then_code, else_code, ctx, indent + 2)
    return f"{pad}if {cond_s} then\n{inner}\n{pad}else\n{indented_else}"

  def emit_pattern(self, pat: Any) -> str:
    if isinstance(pat, WildPat):
      return "_"
    if isinstance(pat, VarPat):
      return lean_ident(pat.name)
    if isinstance(pat, TuplePat):
      return "(" + ", ".join(self.emit_pattern(p) for p in pat.items) + ")"
    if isinstance(pat, VariantPat):
      if pat.name == "None":
        return "none"
      if pat.name == "Some":
        return f"some {self.emit_pattern(pat.args[0])}"
      if pat.args:
        return f".{pat.name} " + " ".join(self.emit_pattern(a) for a in pat.args)
      return f".{pat.name}"
    if isinstance(pat, OrPat):
      return " | ".join(self.emit_pattern(o) for o in pat.options)
    raise NotImplementedError(f"Unsupported pattern: {pat}")

  def emit_binop(self, op: str, l: str, r: str, ctx: EmitCtx) -> str:
    op_map = {
        "+": "+", "-": "-", "*": "*", "/": "/", "%": "%",
        "&": "&&&", "|": "|||", "^": "^^^", "<<": "<<<", ">>": ">>>",
        "==": "==", "!=": "!=", "<": "<", "<=": "≤", ">": ">", ">=": "≥",
        "&&": "&&", "||": "||",
    }
    if op == "??":
      return f"({l}).getD ({r})"
    return f"({l} {op_map[op]} {r})"

  def emit_expr(self, expr: Any, ctx: EmitCtx, indent: int = 2) -> str:
    if isinstance(expr, NumLit):
      num, suf = _clean_num(expr.raw)
      if suf == "u64":
        return f"({num} : UInt64)"
      if suf == "i64":
        return f"({num} : Int64)"
      if suf == "u8":
        return f"({num} : UInt8)"
      if suf == "u32":
        return f"({num} : UInt32)"
      return num
    if isinstance(expr, BoolLit):
      return "true" if expr.val else "false"
    if isinstance(expr, StrLit):
      return expr.raw
    if isinstance(expr, CharLit):
      ch = expr.raw[1:-1]
      return f"({ord(ch)} : UInt8)"
    if isinstance(expr, VarExpr):
      return lean_ident(expr.name)
    if isinstance(expr, VariantExpr):
      if expr.name == "None":
        return "none"
      if expr.name == "Some":
        return f"some ({self.emit_expr(expr.args[0], ctx, indent)})"
      if not expr.args and expr.name in ("Less", "Equal", "Greater"):
        return f"Ordering.{expr.name}"
      if expr.args:
        args_s = " ".join(f"({self.emit_expr(a, ctx, indent)})" for a in expr.args)
        return f".{expr.name} {args_s}"
      return f".{expr.name}"
    if isinstance(expr, ListLit):
      return "[" + ", ".join(self.emit_expr(x, ctx, indent) for x in expr.items) + "]"
    if isinstance(expr, TupleLit):
      if not expr.items:
        return "()"
      return "(" + ", ".join(self.emit_expr(x, ctx, indent) for x in expr.items) + ")"
    if isinstance(expr, StructLit):
      tname = expr.name.split(".")[-1]
      parts = [f"{lean_ident(k, allow_empty=True)} := {self.emit_expr(v, ctx, indent)}" for k, v in expr.fields]
      if expr.spread is not None:
        return "{ " + self.emit_expr(expr.spread, ctx, indent) + " with " + ", ".join(parts) + " }"
      return "{ " + ", ".join(parts) + " : " + tname + " }"
    if isinstance(expr, UnaryExpr):
      inner = self.emit_expr(expr.expr, ctx, indent)
      if expr.op == "-":
        return f"(-({inner}))"
      if expr.op == "!":
        if _is_prop_expr(expr.expr):
          inner = f"decide {inner}"
        return f"(!({inner}))"
      if expr.op == "~":
        return f"(~~~({inner}))"
      raise NotImplementedError(expr.op)
    if isinstance(expr, IsExpr):
      scrut = self.emit_expr(expr.expr, ctx, indent)
      pat = self.emit_pattern(expr.pattern)
      return f"(match {scrut} with | {pat} => true | _ => false)"
    if isinstance(expr, BinExpr):
      l = self.emit_expr(expr.left, ctx, indent)
      r = self.emit_expr(expr.right, ctx, indent)
      # In Lean 4, `&&`, `||`, `==`, `!=` expect `Bool`, while `<`, `<=`, `>`, `>=` return `Prop`.
      if expr.op in ("&&", "||", "==", "!="):
        if _is_prop_expr(expr.left):
          l = f"decide {l}"
        if _is_prop_expr(expr.right):
          r = f"decide {r}"
      return self.emit_binop(expr.op, l, r, ctx)
    if isinstance(expr, FieldExpr):
      dn = _dotted_name(expr)
      if dn == "std.i64.MIN":
        return "Int64.minValue"
      if dn == "std.i64.MAX":
        return "Int64.maxValue"
      if dn == "std.u64.MAX":
        return "(0xffffffffffffffff : UInt64)"
      if dn == "std.u32.MAX":
        return "(0xffffffff : UInt32)"
      if dn == "tabular.NAN_KEY":
        return "NAN_KEY"
      obj_s = self.emit_expr(expr.obj, ctx, indent)
      if expr.field.isdigit():
        return f"({obj_s}).{int(expr.field) + 1}"
      return f"({obj_s}).{lean_ident(expr.field, allow_empty=True)}"
    if isinstance(expr, IndexExpr):
      obj_s = self.emit_expr(expr.obj, ctx, indent)
      if isinstance(expr.idx, RangeExpr):
        start_s = self.emit_expr(expr.idx.start, ctx, indent)
        if expr.idx.end is None:
          return f"(listDropU64 ({obj_s}) ({start_s}))"
        end_s = self.emit_expr(expr.idx.end, ctx, indent)
        return f"(listTakeU64 (listDropU64 ({obj_s}) ({start_s})) (({end_s}) - ({start_s})))"
      idx_s = self.emit_expr(expr.idx, ctx, indent)
      return f"(listGetU64 ({obj_s}) ({idx_s}))"
    if isinstance(expr, CallExpr):
      return self.emit_call(expr, ctx, indent)
    if isinstance(expr, IfExpr):
      conjuncts = _flatten_and(expr.cond)
      then_code = self.emit_block(expr.then_block, ctx.clone_scope(), indent + 2, is_fn_tail=False)
      if isinstance(expr.else_branch, Block):
        else_code = self.emit_block(expr.else_branch, ctx.clone_scope(), indent + 2, is_fn_tail=False)
      elif isinstance(expr.else_branch, IfExpr):
        else_code = " " * (indent + 2) + self.emit_expr(expr.else_branch, ctx.clone_scope(), indent + 2)
      else:
        else_code = " " * (indent + 2) + "()"
      return "(\n" + self._emit_guard_chain(conjuncts, then_code, else_code, ctx, indent + 2) + "\n" + " " * indent + ")"
    if isinstance(expr, MatchExpr):
      return self.emit_match(expr, ctx, indent)
    raise NotImplementedError(f"Unsupported expression: {expr}")

  def emit_call(self, expr: CallExpr, ctx: EmitCtx, indent: int) -> str:
    dn = _dotted_name(expr.callee)
    args = [self.emit_expr(a, ctx, indent) for a in expr.args]

    if dn in ("std.num.min",):
      return f"(if {args[0]} ≤ {args[1]} then {args[0]} else {args[1]})"
    if dn in ("std.num.max",):
      return f"(if {args[0]} ≥ {args[1]} then {args[0]} else {args[1]})"
    if dn == "std.u64.saturating_sub":
      return f"(if {args[0]} ≥ {args[1]} then ({args[0]} - {args[1]}) else (0 : UInt64))"
    if dn == "std.slice.cmp":
      return f"(sliceCmp ({args[0]}) ({args[1]}))"
    if dn == "exec.Wide.of":
      return f"(Wide.of ({args[0]}))"
    if dn == "tabular.real_key":
      return f"(real_key ({args[0]}))"
    if dn == "tabular.real_bits":
      return f"(real_bits ({args[0]}))"
    if dn == "parquet.int_bound":
      return f"(int_bound ({args[0]}) ({args[1]}))"

    if dn and dn in ctx.rename_fns:
      fn_s = ctx.rename_fns[dn]
      return f"({fn_s} " + " ".join(f"({a})" for a in args) + ")" if args else fn_s

    if isinstance(expr.callee, FieldExpr):
      method = expr.callee.field
      obj = expr.callee.obj
      obj_dn = _dotted_name(obj)
      if obj_dn in ctx.struct_fields or obj_dn in ctx.enum_names or obj_dn in ("Interval", "BoolInterval", "Wide", "Sifted", "TopCutoff", "KeySet"):
        qual = f"{obj_dn}.{method}"
        qual = ctx.rename_fns.get(qual, qual)
        return f"({qual} " + " ".join(f"({a})" for a in args) + ")" if args else qual
      obj_s = self.emit_expr(obj, ctx, indent)
      if method == "len" and not args:
        return f"(listLenU64 ({obj_s}))"
      if method == "clone" and not args:
        return obj_s
      if method == "to_u64" and not args:
        return f"(BloodToU64.toU64 ({obj_s}))"
      if method == "to_i64" and not args:
        return f"(BloodToI64.toI64 ({obj_s}))"
      if method == "to_u32" and not args:
        return f"(BloodToU32.toU32 ({obj_s}))"
      if method == "div_rem":
        return f"(Wide.divRem ({obj_s}) ({args[0]}))"
      if method in ctx.method_hooks:
        return ctx.method_hooks[method](obj_s, args)
      if args:
        return f"({obj_s}).{method} " + " ".join(f"({a})" for a in args)
      return f"({obj_s}).{method}"

    callee_s = self.emit_expr(expr.callee, ctx, indent)
    callee_s = ctx.rename_fns.get(callee_s, callee_s)
    if args:
      return f"({callee_s} " + " ".join(f"({a})" for a in args) + ")"
    return callee_s

  def emit_match(self, expr: MatchExpr, ctx: EmitCtx, indent: int) -> str:
    pad = " " * indent
    scrut = self.emit_expr(expr.scrutinee, ctx, indent)
    lines = [f"(match {scrut} with"]
    i = 0
    arms = expr.arms
    while i < len(arms):
      arm = arms[i]
      if arm.guard is not None:
        if i + 1 < len(arms) and arms[i + 1].guard is None and arms[i + 1].pattern == arm.pattern:
          pat_s = self.emit_pattern(arm.pattern)
          g_s = self.emit_expr(arm.guard, ctx, indent + 4)
          b1 = self._emit_arm_body(arm.body, ctx, indent + 4)
          b2 = self._emit_arm_body(arms[i + 1].body, ctx, indent + 4)
          lines.append(f"{pad}| {pat_s} => if {g_s} then {b1} else {b2}")
          i += 2
          continue
      b = self._emit_arm_body(arm.body, ctx, indent + 2)
      if isinstance(arm.pattern, OrPat):
        for opt in arm.pattern.options:
          lines.append(f"{pad}| {self.emit_pattern(opt)} => {b}")
      else:
        pat_s = self.emit_pattern(arm.pattern)
        lines.append(f"{pad}| {pat_s} => {b}")
      i += 1
    lines.append(f"{pad})")
    return "\n".join(lines)

  def _emit_arm_body(self, body: Any, ctx: EmitCtx, indent: int) -> str:
    if isinstance(body, Block):
      return "(\n" + self.emit_block(body, ctx.clone_scope(), indent + 2, is_fn_tail=False) + "\n" + " " * indent + ")"
    return self.emit_expr(body, ctx, indent)


def _is_prop_expr(expr: Any) -> bool:
  return isinstance(expr, BinExpr) and expr.op in ("<", "<=", ">", ">=")


def compile_decl(raw_source: str, ctx: EmitCtx | None = None, start_line: int = 1) -> str:
  decl = parse_blood_decl(raw_source, start_line=start_line)
  compiler = BloodToLeanCompiler(ctx)
  if isinstance(decl, StructDecl):
    return compiler.emit_struct(decl)
  if isinstance(decl, EnumDecl):
    return compiler.emit_enum(decl)
  if isinstance(decl, ConstDecl):
    return compiler.emit_const(decl)
  if isinstance(decl, FnDecl):
    return compiler.emit_fn(decl)
  raise TypeError(f"Unexpected decl: {decl}")

