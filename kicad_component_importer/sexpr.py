"""Tiny S-expression parser for KiCad files.

Every node remembers its character offsets in the source text, so changes can
be spliced into the original text instead of re-serialising the whole file.
"""
from __future__ import annotations

import re


class SexprError(ValueError):
    pass


_TOKEN = re.compile(r'\s+|\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', re.S)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}


def unquote(raw: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), raw[1:-1], flags=re.S)


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


class Atom:
    __slots__ = ("raw", "start", "end")

    def __init__(self, raw: str, start: int, end: int):
        self.raw, self.start, self.end = raw, start, end

    @property
    def value(self) -> str:
        return unquote(self.raw) if self.raw.startswith('"') else self.raw


class Node:
    __slots__ = ("items", "start", "end")

    def __init__(self, start: int):
        self.items: list[Atom | Node] = []
        self.start = start
        self.end = -1

    @property
    def head(self) -> str | None:
        if self.items and isinstance(self.items[0], Atom):
            return self.items[0].value
        return None

    def children(self, head: str | None = None):
        for item in self.items:
            if isinstance(item, Node) and (head is None or item.head == head):
                yield item

    def first(self, head: str) -> Node | None:
        return next(self.children(head), None)

    def value(self, index: int) -> str | None:
        if index < len(self.items) and isinstance(self.items[index], Atom):
            return self.items[index].value
        return None


def parse(text: str) -> Node:
    """Parse text into a synthetic root node whose children are the top-level lists."""
    root = Node(0)
    stack = [root]
    pos, n = 0, len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            raise SexprError(f"unterminated string near offset {pos}")
        tok = m.group()
        if tok == "(":
            node = Node(pos)
            stack[-1].items.append(node)
            stack.append(node)
        elif tok == ")":
            if len(stack) == 1:
                raise SexprError(f"unbalanced ')' at offset {pos}")
            stack.pop().end = m.end()
        elif not tok[0].isspace():
            stack[-1].items.append(Atom(tok, pos, m.end()))
        pos = m.end()
    if len(stack) != 1:
        raise SexprError("unexpected end of file (unbalanced parentheses)")
    root.end = n
    return root


def splice(text: str, edits: list[tuple[int, int, str]]) -> str:
    """Apply (start, end, replacement) edits; edits must not overlap."""
    for start, end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:start] + replacement + text[end:]
    return text
