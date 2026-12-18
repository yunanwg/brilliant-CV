#!/usr/bin/env python3
"""Read the keys of `#let _awesome-colors` without stopping inside `rgb(...)`."""

from __future__ import annotations

import re


_MARKER = "#let _awesome-colors = ("
_KEY = re.compile(r"(?m)^\s*([A-Za-z][A-Za-z0-9_-]*)\s*:")


def awesome_color_block(source: str) -> str | None:
    """Return the dictionary body, parentheses of nested calls included."""
    start = source.find(_MARKER)
    if start < 0:
        return None
    i = start + len(_MARKER)
    depth = 1
    body: list[str] = []
    while i < len(source):
        char = source[i]
        if char == '"':
            j = i + 1
            while j < len(source):
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == '"':
                    j += 1
                    break
                j += 1
            body.append(source[i:j])
            i = j
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return "".join(body)
        body.append(char)
        i += 1
    return None


def awesome_color_keys(source: str) -> list[str]:
    """Color names in source order. Nested `rgb(...)` does not end the list."""
    body = awesome_color_block(source)
    if body is None:
        return []
    return _KEY.findall(body)


def color_name_errors(found: list[str], expected: list[str]) -> list[str]:
    """Empty when the two name lists are the same, in the same order."""
    if not found:
        return ["could not read _awesome-colors"]
    if found != expected:
        return [
            "schema color names differ from _awesome-colors: "
            + ", ".join(found)
            + " vs "
            + ", ".join(expected)
        ]
    return []
