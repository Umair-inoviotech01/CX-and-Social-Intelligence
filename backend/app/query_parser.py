"""Parse boolean listening queries into a parameterised Postgres tsquery.

User text is never interpolated into SQL. The compiler emits a tsquery string
that callers must bind as a query parameter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

TOKEN_RE = re.compile(
    r"""
    \s+
  | (?P<lparen>\()
  | (?P<rparen>\))
  | (?P<phrase>"[^"]*")
  | (?P<word>[A-Za-z0-9]+)
  | (?P<bad>.)
    """,
    re.VERBOSE,
)
SAFE_LEXEME = re.compile(r"^[A-Za-z0-9]+$")
OPERATORS = {"AND", "OR", "NOT"}


class QueryParseError(ValueError):
    """Raised when a listening query cannot be parsed safely."""


@dataclass(frozen=True)
class Term:
    words: tuple[str, ...]


@dataclass(frozen=True)
class Not:
    child: "Node"


@dataclass(frozen=True)
class Bool:
    op: str
    left: "Node"
    right: "Node"


Node = Union[Term, Not, Bool]


@dataclass(frozen=True)
class Token:
    kind: str
    value: str


def tokenize(query: str) -> list[Token]:
    text = (query or "").strip()
    if not text:
        raise QueryParseError("query is required")
    tokens: list[Token] = []
    position = 0
    while position < len(text):
        match = TOKEN_RE.match(text, position)
        if match is None:
            raise QueryParseError("query contains an invalid character")
        position = match.end()
        if match.group(0).isspace():
            continue
        if match.group("lparen"):
            tokens.append(Token("lparen", "("))
            continue
        if match.group("rparen"):
            tokens.append(Token("rparen", ")"))
            continue
        if match.group("phrase"):
            tokens.append(Token("phrase", match.group("phrase")[1:-1]))
            continue
        if match.group("word"):
            value = match.group("word")
            upper = value.upper()
            if upper in OPERATORS:
                tokens.append(Token(upper.lower(), upper))
            else:
                tokens.append(Token("word", value))
            continue
        raise QueryParseError("query contains an invalid character")
    if not tokens:
        raise QueryParseError("query is required")
    return tokens


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.index = 0

    def peek(self) -> Token | None:
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def take(self, kind: str | None = None) -> Token:
        token = self.peek()
        if token is None:
            raise QueryParseError("query ended unexpectedly")
        if kind is not None and token.kind != kind:
            raise QueryParseError(f"expected {kind}")
        self.index += 1
        return token

    def parse(self) -> Node:
        node = self.parse_or()
        if self.peek() is not None:
            raise QueryParseError("unexpected token in query")
        return node

    def parse_or(self) -> Node:
        node = self.parse_and()
        while self.peek() is not None and self.peek().kind == "or":
            self.take("or")
            node = Bool("or", node, self.parse_and())
        return node

    def parse_and(self) -> Node:
        node = self.parse_not()
        while True:
            token = self.peek()
            if token is None or token.kind in {"or", "rparen"}:
                break
            if token.kind == "and":
                self.take("and")
            node = Bool("and", node, self.parse_not())
        return node

    def parse_not(self) -> Node:
        if self.peek() is not None and self.peek().kind == "not":
            self.take("not")
            return Not(self.parse_not())
        return self.parse_primary()

    def parse_primary(self) -> Node:
        token = self.peek()
        if token is None:
            raise QueryParseError("query ended unexpectedly")
        if token.kind == "lparen":
            self.take("lparen")
            node = self.parse_or()
            self.take("rparen")
            return node
        if token.kind == "phrase":
            self.take("phrase")
            return Term(_phrase_words(token.value))
        if token.kind == "word":
            self.take("word")
            return Term((_safe_lexeme(token.value),))
        raise QueryParseError("expected a term, phrase, or parenthesis")


def _safe_lexeme(value: str) -> str:
    if not SAFE_LEXEME.fullmatch(value or ""):
        raise QueryParseError("query terms may only contain letters and digits")
    return value.lower()


def _phrase_words(value: str) -> tuple[str, ...]:
    words = [_safe_lexeme(part) for part in value.split() if part]
    if not words:
        raise QueryParseError("quoted phrases cannot be empty")
    return tuple(words)


def parse_listening_query(query: str) -> Node:
    return _Parser(tokenize(query)).parse()


def compile_tsquery(node: Node) -> str:
    if isinstance(node, Term):
        if len(node.words) == 1:
            return f"'{node.words[0]}'"
        joined = " <-> ".join(f"'{word}'" for word in node.words)
        return f"({joined})"
    if isinstance(node, Not):
        return f"!({compile_tsquery(node.child)})"
    if isinstance(node, Bool):
        operator = "&" if node.op == "and" else "|"
        return f"({compile_tsquery(node.left)} {operator} {compile_tsquery(node.right)})"
    raise QueryParseError("unsupported query node")


def compile_listening_query(query: str) -> str:
    """Return a tsquery string safe to pass as a bound SQL parameter."""
    return compile_tsquery(parse_listening_query(query))
