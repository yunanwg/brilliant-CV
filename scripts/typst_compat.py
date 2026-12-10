#!/usr/bin/env python3
"""Choose Typst versions for the weekly compatibility compile.

Pinned versions are the ``typst-version`` list in
``.github/workflows/compile.yaml``. Stable and prerelease versions come from
a typst/typst GitHub releases payload passed on the command line. This module
does not fetch.

Drafts are ignored. A tag is a prerelease when it has a semver suffix
(``-rc.1``, ``-rc1``) or the GitHub release is marked prerelease. Otherwise a
``MAJOR.MINOR.PATCH`` tag is stable. The result is the pinned versions, then
the latest stable when it is not already pinned, then the latest prerelease
when that prerelease is newer than the latest stable. Each item is
``{"version", "prerelease"}`` with ``prerelease`` set to ``"true"`` or
``"false"`` for ``typst-community/setup-typst``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


class CompatError(Exception):
    """The release payload or the pinned-version list cannot be used."""


_TAG = re.compile(
    r"^v?(?P<core>\d+\.\d+\.\d+)(?:-(?P<pre>[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*))?$"
)
_PINNED = re.compile(r"typst-version:\s*\[([^\]]+)\]")


def version_key(tag: str) -> tuple | None:
    """Comparable semver key, or None when tag is not a Typst release tag.

    A release sorts after a prerelease of the same core version.
    """
    match = _TAG.fullmatch(tag.strip())
    if not match:
        return None
    core = tuple(int(part) for part in match.group("core").split("."))
    pre = match.group("pre")
    if pre is None:
        return (core, 1, ())
    idents: list[tuple] = []
    for ident in pre.split("."):
        if ident.isdigit():
            idents.append((0, int(ident)))
        else:
            idents.append((1, ident))
    return (core, 0, tuple(idents))


def version_label(tag: str) -> str:
    """Strip a single leading ``v`` so setup-typst receives ``0.15.1``."""
    stripped = tag.strip()
    if stripped.startswith("v"):
        return stripped[1:]
    return stripped


def pinned_versions(compile_workflow: str) -> list[str]:
    """The one ``typst-version: [...]`` list in the compile workflow."""
    found = _PINNED.findall(compile_workflow)
    if len(found) != 1:
        raise CompatError(
            "compile workflow must declare exactly one typst-version matrix list"
        )
    versions = re.findall(r"""['"]([^'"]+)['"]""", found[0])
    if not versions:
        raise CompatError("compile workflow typst-version matrix is empty")
    for version in versions:
        if version_key(version) is None:
            raise CompatError(f"pinned Typst version is not a release version: {version}")
    return versions


def flatten_releases(payload: object) -> list[dict]:
    """Accept one releases page or the list of pages from ``gh api --slurp``."""
    if (
        isinstance(payload, list)
        and payload
        and all(isinstance(page, list) for page in payload)
    ):
        flat: list = []
        for page in payload:
            flat.extend(page)
        payload = flat
    if not isinstance(payload, list):
        raise CompatError("releases payload must be a JSON list")
    for item in payload:
        if not isinstance(item, dict):
            raise CompatError("releases payload must contain release objects")
    return payload


def _entry(version: str, prerelease: bool) -> dict[str, str]:
    return {"version": version, "prerelease": "true" if prerelease else "false"}


def select_versions(releases: list[dict], pinned: list[str]) -> list[dict[str, str]]:
    """Pinned versions, latest stable, and a newer prerelease when one exists."""
    stable_key: tuple | None = None
    stable_label = ""
    pre_key: tuple | None = None
    pre_label = ""

    for release in releases:
        if release.get("draft"):
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        key = version_key(tag)
        if key is None:
            continue
        label = version_label(tag)
        is_pre = bool(release.get("prerelease")) or key[1] == 0
        if is_pre:
            if pre_key is None or key > pre_key:
                pre_key = key
                pre_label = label
            continue
        if stable_key is None or key > stable_key:
            stable_key = key
            stable_label = label

    if stable_key is None:
        raise CompatError("typst/typst releases include no stable version")

    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    for version in pinned:
        if version in seen:
            continue
        seen.add(version)
        pin_key = version_key(version)
        selected.append(_entry(version, pin_key is not None and pin_key[1] == 0))
    if stable_label not in seen:
        selected.append(_entry(stable_label, False))
        seen.add(stable_label)
    if pre_label and pre_key is not None and pre_key > stable_key and pre_label not in seen:
        selected.append(_entry(pre_label, True))
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    versions = commands.add_parser("versions")
    versions.add_argument("--releases", type=Path, required=True)
    versions.add_argument("--compile-workflow", type=Path, required=True)
    args = parser.parse_args()

    try:
        if args.command == "versions":
            payload = json.loads(args.releases.read_text(encoding="utf-8"))
            selected = select_versions(
                flatten_releases(payload),
                pinned_versions(args.compile_workflow.read_text(encoding="utf-8")),
            )
            print(json.dumps(selected, separators=(",", ":")))
    except (CompatError, OSError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
