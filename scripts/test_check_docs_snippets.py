#!/usr/bin/env python3
"""Extractor checks for the docs snippet compiler. No Typst required.

Update EXPECTED when a hand-written page gains or loses a ```typ fence.
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_docs_snippets as docs


# (fences, skipped). api-reference.md is generated and checked separately.
EXPECTED = {
    "components.md": (15, 0),
    "configuration.md": (0, 0),
    "getting-started.md": (1, 0),
    "index.md": (0, 0),
    "migration.md": (3, 1),
    "recipes.md": (10, 0),
    "scope.md": (0, 0),
    "troubleshooting.md": (4, 0),
}


def main() -> int:
    check_pages()
    check_markers()
    check_sources()
    check_diagnostics()
    print("docs snippet extractor checks passed")
    return 0


def check_pages() -> None:
    paths = docs.handwritten_paths()
    assert {path.name for path in paths} == set(EXPECTED)
    total = 0
    skipped = 0
    for path in paths:
        snippets = docs.load_snippets(path)
        fence_count, skip_count = EXPECTED[path.name]
        assert len(snippets) == fence_count, path.name
        assert sum(snippet.skip for snippet in snippets) == skip_count, path.name
        total += fence_count
        skipped += skip_count
    assert total == 33
    assert skipped == 1

    recipes = docs.load_snippets(docs.DOCS / "recipes.md")
    icon = next(snippet for snippet in recipes if "my-icon.png" in snippet.body)
    assert icon.body.startswith("#show: cv.with(")
    assert not icon.skip

    migration = docs.load_snippets(docs.DOCS / "migration.md")
    marked = [snippet for snippet in migration if snippet.skip]
    assert len(marked) == 1
    assert "./metadata.toml" in marked[0].body
    assert marked[0].index == 1

    api = docs.load_snippets(docs.API_REFERENCE)
    assert len(api) == 9
    assert not any(snippet.skip for snippet in api)


def check_markers() -> None:
    text = """\
<!-- docs-check: skip -->

```typ
#let metadata = toml("./metadata.toml")
```

See the next sample.

```typ
#import "@preview/brilliant-cv:4.1.1": cv
#cv-section("Kept")
```

- List item:

    ```typ
    #show: cv.with(
      metadata,
    )
    ```
"""
    snippets = docs.extract_snippets(text, docs.ROOT / "example.md")
    assert len(snippets) == 3
    assert snippets[0].skip
    assert "./metadata.toml" in snippets[0].body
    assert not snippets[1].skip
    assert snippets[1].body.startswith('#import "@preview/brilliant-cv:4.1.1": cv')
    assert not snippets[2].skip
    assert snippets[2].body.startswith("#show: cv.with(")

    separated = """\
<!-- docs-check: skip -->
This sentence keeps the fence below in the check.

```typ
#cv-section("Kept")
```
"""
    kept = docs.extract_snippets(separated, docs.ROOT / "example.md")
    assert len(kept) == 1
    assert not kept[0].skip


def check_sources() -> None:
    api = docs.api_source(
        '#import "@preview/brilliant-cv:4.1.1": cv\n#cv-section("X")\n'
    )
    assert "@preview/brilliant-cv" not in api
    assert "#show: cv.with(minimal-metadata, header-info: none)" in api
    assert "#let _metadata = minimal-metadata" in api

    hand = docs.handwritten_source(
        '#import "@preview/brilliant-cv:4.1.1": cv, h-bar\n'
        '#import "@preview/fontawesome:0.6.2": fa-github\n'
        '#cv-section("Education")\n'
    )
    assert "@preview/brilliant-cv" not in hand
    assert '@preview/fontawesome:0.6.2' in hand
    assert 'toml("profile_en/metadata.toml")' in hand
    assert "#cv-metadata.update(metadata)" in hand


def check_diagnostics() -> None:
    snippet = docs.Snippet(
        docs.ROOT / "docs/web/docs/recipes.md",
        5,
        125,
        "body",
        False,
    )
    dest = docs.ROOT / "template" / ".docs-snippet-test.typ"
    shift = docs.HAND_PREAMBLE.count("\n")
    generated = shift + 4
    stderr = f"error: unknown variable\n  ┌─ {dest.relative_to(docs.ROOT)}:{generated}:4\n"
    relocated = docs.relocate_diagnostics(stderr, dest, snippet, docs.HAND_PREAMBLE)
    assert "docs/web/docs/recipes.md:129:4" in relocated
    assert ".docs-snippet-test" not in relocated

    preamble_error = f"┌─ {dest}:2:1\n"
    relocated = docs.relocate_diagnostics(
        preamble_error, dest, snippet, docs.HAND_PREAMBLE
    )
    assert "checker preamble" in relocated
    assert ".docs-snippet-test" not in relocated


if __name__ == "__main__":
    raise SystemExit(main())
