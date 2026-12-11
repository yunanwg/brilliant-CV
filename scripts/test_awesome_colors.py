#!/usr/bin/env python3
"""The awesome-color parser reads every key, and a drifted key fails."""

from __future__ import annotations

from pathlib import Path

import awesome_colors


ROOT = Path(__file__).resolve().parent.parent
# cv.typ imports this dictionary; the five names are written here.
STYLES = ROOT / "src" / "utils" / "styles.typ"
EXPECTED = ["skyblue", "red", "nephritis", "concrete", "darknight"]


def main() -> None:
    test_real_dictionary_has_every_key()
    test_nested_rgb_does_not_truncate()
    test_missing_key_fails()
    test_extra_key_fails()


def test_real_dictionary_has_every_key() -> None:
    keys = awesome_colors.awesome_color_keys(STYLES.read_text(encoding="utf-8"))
    assert keys == EXPECTED
    assert awesome_colors.color_name_errors(keys, EXPECTED) == []


def test_nested_rgb_does_not_truncate() -> None:
    source = """
#let _awesome-colors = (
  skyblue: rgb("#0395DE"),
  red: rgb(
    "#DC3522",
  ),
  nephritis: rgb("#27AE60"),
  concrete: rgb("#95A5A6"),
  darknight: rgb("#131A28"),
)
"""
    assert awesome_colors.awesome_color_keys(source) == EXPECTED


def test_missing_key_fails() -> None:
    found = [key for key in EXPECTED if key != "red"]
    assert awesome_colors.color_name_errors(found, EXPECTED)


def test_extra_key_fails() -> None:
    assert awesome_colors.color_name_errors([*EXPECTED, "teal"], EXPECTED)


if __name__ == "__main__":
    main()
