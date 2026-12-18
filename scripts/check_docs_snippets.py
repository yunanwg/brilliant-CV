#!/usr/bin/env python3
"""Compile Typst examples in the docs against the local package.

Generated examples in ``api-reference.md`` compile with ``minimal-metadata``.
Hand-written fences under ``docs/web/docs/`` compile as if the file lived in
``template/``: ``metadata`` is ``profile_en/metadata.toml``, and
``cv-metadata.update`` installs it, so ``assets/`` and ``profile_en/`` resolve
the way they do in the starter.

A fence that is not a program (the v3/v4 migration sample is one) is skipped
when ``<!-- docs-check: skip -->`` is the last non-empty line above it. Blank
lines between that comment and the fence are ignored.

The custom-icon recipe refers to ``assets/my-icon.png``, which the starter
does not ship. While those fences compile, the checker copies
``assets/avatar.png`` to that path and removes the copy before it exits.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "web" / "docs"
API_REFERENCE = DOCS / "api-reference.md"
TEMPLATE = ROOT / "template"
PLACEHOLDER = TEMPLATE / "assets" / "my-icon.png"
PLACEHOLDER_SOURCE = TEMPLATE / "assets" / "avatar.png"
PLACEHOLDER_TOKEN = "assets/my-icon.png"

FENCE = re.compile(
    r"^(?P<indent>[ ]*)```typ(?![A-Za-z0-9_-])[^\n]*\n"
    r"(?P<body>.*?)\n(?P=indent)```[ \t]*$",
    re.MULTILINE | re.DOTALL,
)
PACKAGE_IMPORT = re.compile(
    r'^#import\s+"@preview/brilliant-cv:[^"]+"[^\n]*\n?', re.MULTILINE
)
SKIP_MARKER = re.compile(r"<!--\s*docs-check:\s*skip\s*-->")

API_PREAMBLE = """\
#import "/src/lib.typ": *
#import "/tests/common.typ": minimal-metadata
#let _metadata = minimal-metadata
#show: cv.with(minimal-metadata, header-info: none)

"""

HAND_PREAMBLE = """\
#import "/src/lib.typ": *
#import "/src/cv.typ": cv-metadata
#let metadata = toml("profile_en/metadata.toml")
#cv-metadata.update(metadata)

"""


@dataclass(frozen=True)
class Snippet:
    path: Path
    index: int
    line: int
    body: str
    skip: bool


def handwritten_paths() -> list[Path]:
    return sorted(path for path in DOCS.glob("*.md") if path.name != API_REFERENCE.name)


def extract_snippets(text: str, path: Path = API_REFERENCE) -> list[Snippet]:
    snippets: list[Snippet] = []
    for index, match in enumerate(FENCE.finditer(text), start=1):
        indent = match.group("indent")
        snippets.append(
            Snippet(
                path=path,
                index=index,
                line=text[: match.start()].count("\n") + 1,
                body=_dedent(match.group("body"), indent),
                skip=_skip_before(text, match.start()),
            )
        )
    return snippets


def load_snippets(path: Path) -> list[Snippet]:
    return extract_snippets(path.read_text(), path)


def api_source(body: str) -> str:
    return API_PREAMBLE + PACKAGE_IMPORT.sub("", body) + "\n"


def handwritten_source(body: str) -> str:
    return HAND_PREAMBLE + PACKAGE_IMPORT.sub("", body).rstrip() + "\n"


def relocate_diagnostics(
    stderr: str, dest: Path, snippet: Snippet, preamble: str
) -> str:
    """Point Typst locations at the Markdown fence instead of the temp file."""
    shift = preamble.count("\n")
    try:
        display = snippet.path.relative_to(ROOT).as_posix()
    except ValueError:
        display = str(snippet.path)
    names = [str(dest)]
    try:
        names.append(dest.relative_to(ROOT).as_posix())
    except ValueError:
        pass
    names = sorted(set(names), key=len, reverse=True)

    def location(generated_line: int) -> str:
        if generated_line > shift:
            return f"{display}:{snippet.line + (generated_line - shift)}"
        return f"{display} (checker preamble):{generated_line}"

    for name in names:
        pattern = re.compile(re.escape(name) + r":(\d+):(\d+)")

        def replace(match: re.Match[str]) -> str:
            return f"{location(int(match.group(1)))}:{match.group(2)}"

        stderr = pattern.sub(replace, stderr)
    return stderr


def main() -> int:
    failures: list[str] = []
    api_snippets = load_snippets(API_REFERENCE)
    if not api_snippets:
        raise SystemExit(f"no Typst snippets found in {API_REFERENCE}")
    failures.extend(_compile_all(api_snippets, API_PREAMBLE, api_source, ROOT))

    pages = [snippet for path in handwritten_paths() for snippet in load_snippets(path)]
    if not pages:
        raise SystemExit(f"no Typst snippets found under {DOCS}")
    compiled = [snippet for snippet in pages if not snippet.skip]
    if not compiled:
        raise SystemExit(f"no compilable Typst snippets found under {DOCS}")
    with _custom_icon_fixture(compiled):
        failures.extend(
            _compile_all(compiled, HAND_PREAMBLE, handwritten_source, TEMPLATE)
        )

    if failures:
        print("\n\n".join(failures))
        return 1

    print(f"compiled {len(api_snippets)} generated API snippets")
    print(
        f"compiled {len(compiled)} hand-written snippets, skipped {len(pages) - len(compiled)}"
    )
    for snippet in pages:
        if snippet.skip:
            rel = snippet.path.relative_to(ROOT)
            print(f"skipped {rel} snippet {snippet.index} (fence line {snippet.line})")
    return 0


def _compile_all(
    snippets: list[Snippet],
    preamble: str,
    source_for,
    directory: Path,
) -> list[str]:
    failures: list[str] = []
    # Hand-written paths such as assets/ are relative to the source file, so
    # those checks write the temp file directly in template/. API examples
    # only use root imports and compile from a temp directory.
    if directory == TEMPLATE:
        for snippet in snippets:
            fd, name = tempfile.mkstemp(
                prefix=".docs-snippet-", suffix=".typ", dir=TEMPLATE
            )
            os.close(fd)
            failures.extend(_compile_one(snippet, Path(name), preamble, source_for))
        return failures

    with tempfile.TemporaryDirectory(prefix=".docs-snippets-", dir=directory) as tmp:
        parent = Path(tmp)
        for snippet in snippets:
            dest = parent / f"api-{snippet.index}.typ"
            failures.extend(_compile_one(snippet, dest, preamble, source_for))
    return failures


def _compile_one(
    snippet: Snippet, dest: Path, preamble: str, source_for
) -> list[str]:
    pdf = dest.with_suffix(".pdf")
    try:
        dest.write_text(source_for(snippet.body))
        result = subprocess.run(
            ["typst", "compile", "--root", str(ROOT), str(dest), str(pdf)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            return []
        detail = (
            result.stderr.strip()
            or result.stdout.strip()
            or f"typst exited {result.returncode}"
        )
        rel = snippet.path.relative_to(ROOT)
        relocated = relocate_diagnostics(detail, dest, snippet, preamble)
        return [
            f"{rel} snippet {snippet.index} "
            f"(fence line {snippet.line}) failed:\n{relocated}"
        ]
    finally:
        dest.unlink(missing_ok=True)
        pdf.unlink(missing_ok=True)


@contextmanager
def _custom_icon_fixture(snippets: list[Snippet]) -> Iterator[None]:
    needed = any(PLACEHOLDER_TOKEN in snippet.body for snippet in snippets)
    created = False
    if needed and not PLACEHOLDER.exists():
        shutil.copyfile(PLACEHOLDER_SOURCE, PLACEHOLDER)
        created = True
    try:
        yield
    finally:
        if created:
            PLACEHOLDER.unlink(missing_ok=True)


def _dedent(body: str, indent: str) -> str:
    if not indent:
        return body
    width = len(indent)
    lines = []
    for line in body.split("\n"):
        if line.startswith(indent):
            lines.append(line[width:])
        else:
            lines.append(line)
    return "\n".join(lines)


def _skip_before(text: str, fence_start: int) -> bool:
    prefix = text[:fence_start].rstrip(" \t\n")
    if not prefix:
        return False
    return bool(SKIP_MARKER.fullmatch(prefix.splitlines()[-1].strip()))


if __name__ == "__main__":
    raise SystemExit(main())
