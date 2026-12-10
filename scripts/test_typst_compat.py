#!/usr/bin/env python3
"""Regression tests for weekly Typst version selection and starter profiles."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import release_contract
import typst_compat


def release(tag: str, prerelease: bool = False, draft: bool = False) -> dict:
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft}


def versions(releases: list[dict], pinned: list[str]) -> list[dict[str, str]]:
    return typst_compat.select_versions(releases, pinned)


def labels(selected: list[dict[str, str]]) -> list[str]:
    return [item["version"] for item in selected]


def test_version_order() -> None:
    assert typst_compat.version_key("v0.15.1") == typst_compat.version_key("0.15.1")
    assert typst_compat.version_key("0.15.0-rc.1") < typst_compat.version_key("0.15.0-rc.2")
    assert typst_compat.version_key("0.15.0-rc.2") < typst_compat.version_key("0.15.0")
    assert typst_compat.version_key("0.15.0-rc.2") < typst_compat.version_key("0.15.0-rc.10")
    assert typst_compat.version_key("0.13.0-rc1") < typst_compat.version_key("0.14.0-rc.1")
    assert typst_compat.version_key("nightly") is None
    assert typst_compat.version_label("v0.15.0-rc.1") == "0.15.0-rc.1"


def test_current_typst_shape() -> None:
    """0.15.1 is stable and 0.15.0-rc.1 is older, so the prerelease is omitted."""
    selected = versions(
        [
            release("v0.15.1"),
            release("v0.15.0"),
            release("v0.15.0-rc.1", prerelease=True),
            release("v0.14.0"),
            release("nightly"),
            release("v0.99.0", draft=True),
        ],
        ["0.14.0", "0.15.1"],
    )
    assert selected == [
        {"version": "0.14.0", "prerelease": "false"},
        {"version": "0.15.1", "prerelease": "false"},
    ]


def test_newer_prerelease_and_unpinned_stable() -> None:
    selected = versions(
        [
            release("v0.16.0-rc.1", prerelease=True),
            release("v0.16.0-rc.2", prerelease=True),
            release("v0.15.1"),
            release("v0.13.0-rc1", prerelease=True),
        ],
        ["0.14.0"],
    )
    assert labels(selected) == ["0.14.0", "0.15.1", "0.16.0-rc.2"]
    assert selected[-1]["prerelease"] == "true"
    assert selected[1]["prerelease"] == "false"


def test_prerelease_of_the_stable_version_is_older() -> None:
    selected = versions(
        [release("v0.16.0"), release("v0.16.0-rc.2", prerelease=True)],
        ["0.14.0"],
    )
    assert labels(selected) == ["0.14.0", "0.16.0"]


def test_no_prerelease_objects() -> None:
    selected = versions([release("v0.15.1"), release("v0.14.0")], ["0.14.0"])
    assert labels(selected) == ["0.14.0", "0.15.1"]


def test_highest_newer_prerelease_wins() -> None:
    selected = versions(
        [
            release("v0.16.0-rc.1", prerelease=True),
            release("v0.16.1-rc.1", prerelease=True),
            release("v0.15.1"),
        ],
        ["0.14.0", "0.15.1"],
    )
    assert labels(selected) == ["0.14.0", "0.15.1", "0.16.1-rc.1"]


def test_slurp_pages_and_missing_stable() -> None:
    pages = [
        [release("v0.15.0-rc.1", prerelease=True)],
        [release("v0.15.1")],
    ]
    assert typst_compat.flatten_releases(pages)[1]["tag_name"] == "v0.15.1"
    try:
        versions([release("v0.16.0", draft=True), release("not-a-version")], ["0.14.0"])
    except typst_compat.CompatError as error:
        assert "no stable" in str(error)
    else:
        raise AssertionError("draft-only payload must fail")


def test_pinned_parser() -> None:
    assert typst_compat.pinned_versions("typst-version: ['0.14.0', '0.15.1']\n") == [
        "0.14.0",
        "0.15.1",
    ]
    assert typst_compat.pinned_versions('job:\n  typst-version: ["0.14.0"]\n') == ["0.14.0"]
    invalid = (
        "typst-version: 0.14.0\n",
        "typst-version: ['0.14.0']\ntypst-version: ['0.15.1']\n",
        "typst-version: []\n",
        "typst-version: ['latest']\n",
    )
    for text in invalid:
        try:
            typst_compat.pinned_versions(text)
        except typst_compat.CompatError:
            continue
        raise AssertionError(text)


def test_cli_matches_selector() -> None:
    releases = [
        release("v0.15.1"),
        release("v0.16.0-rc.1", prerelease=True),
    ]
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        payload = root / "releases.json"
        workflow = root / "compile.yaml"
        payload.write_text(json.dumps([releases]), encoding="utf-8")
        workflow.write_text("typst-version: ['0.14.0', '0.15.1']\n", encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/typst_compat.py"),
                "versions",
                "--releases",
                str(payload),
                "--compile-workflow",
                str(workflow),
            ],
            check=True,
            text=True,
            capture_output=True,
        )
    assert json.loads(result.stdout) == versions(releases, ["0.14.0", "0.15.1"])
    assert "\n" not in result.stdout.strip()


def test_live_pins_include_compiler_floor() -> None:
    manifest = (ROOT / "typst.toml").read_text(encoding="utf-8")
    floor = ""
    for line in manifest.splitlines():
        if line.startswith('compiler = "'):
            floor = line.split('"', 2)[1]
    assert floor
    pinned = typst_compat.pinned_versions(
        (ROOT / ".github/workflows/compile.yaml").read_text(encoding="utf-8")
    )
    assert floor in pinned
    assert all(typst_compat.version_key(version) is not None for version in pinned)


def test_starter_profiles() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name in ("zeta", "alpha"):
            profile = root / f"profile_{name}"
            profile.mkdir()
            (profile / "metadata.toml").write_text("ok\n", encoding="utf-8")
        (root / "profile_empty").mkdir()
        (root / "profile_file").write_text("nope\n", encoding="utf-8")
        (root / "notes").mkdir()
        assert release_contract.starter_profiles(root) == ["alpha", "zeta"]
        empty = root / "empty"
        empty.mkdir()
        try:
            release_contract.starter_profiles(empty)
        except release_contract.ContractError as error:
            assert "no starter profiles" in str(error)
        else:
            raise AssertionError("empty starter tree must fail")
    assert release_contract.starter_profiles(ROOT / "template") == [
        "de",
        "en",
        "fr",
        "it",
        "zh",
    ]


def main() -> int:
    test_version_order()
    test_current_typst_shape()
    test_newer_prerelease_and_unpinned_stable()
    test_prerelease_of_the_stable_version_is_older()
    test_no_prerelease_objects()
    test_highest_newer_prerelease_wins()
    test_slurp_pages_and_missing_stable()
    test_pinned_parser()
    test_cli_matches_selector()
    test_live_pins_include_compiler_floor()
    test_starter_profiles()
    print("typst compat tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
