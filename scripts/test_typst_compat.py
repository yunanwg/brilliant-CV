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

import check_ci_contract
import release_contract
import typst_compat


RUN = "https://github.com/yunanwg/brilliant-CV/actions/runs/42"


def release(tag: str, prerelease: bool = False, draft: bool = False) -> dict:
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft}


def job(
    name: str,
    conclusion: str,
    attempt: int = 1,
    started: str = "2026-12-07T06:17:00Z",
    ident: int = 1,
) -> dict:
    return {
        "name": name,
        "conclusion": conclusion,
        "run_attempt": attempt,
        "started_at": started,
        "id": ident,
    }


def issue(number: int, body: str, state: str = "open", title: str | None = None) -> dict:
    return {
        "number": number,
        "title": title or typst_compat.ISSUE_TITLE,
        "body": body,
        "state": state,
    }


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


def _expect_error(func, text: str) -> None:
    try:
        func()
    except typst_compat.CompatError as error:
        assert text in str(error)
    else:
        raise AssertionError(text)


def test_failing_versions_keep_first_seen_order() -> None:
    jobs = [
        job("starters (0.16.0)", "failure", ident=1),
        job("starters (0.14.0)", "success", ident=2),
        job("starters (0.15.1)", "failure", ident=3),
        job("starters (0.16.0-rc.1) (0.16.0-rc.1)", "timed_out", ident=4),
    ]
    assert typst_compat.failing_versions(jobs) == ["0.16.0", "0.15.1", "0.16.0-rc.1"]


def test_latest_attempt_wins() -> None:
    jobs = [
        job("starters (0.16.0)", "failure", attempt=1, ident=1),
        job("starters (0.16.0)", "success", attempt=2, ident=2),
        job("starters (0.15.1)", "success", attempt=1, ident=3),
        job(
            "starters (0.15.1)",
            "timed_out",
            attempt=1,
            started="2026-12-07T07:00:00Z",
            ident=4,
        ),
    ]
    assert typst_compat.failing_versions(jobs) == ["0.15.1"]


def test_job_pages_and_bad_payload() -> None:
    pages = [
        {"total_count": 2, "jobs": [job("starters (0.14.0)", "failure", ident=1)]},
        {"total_count": 2, "jobs": [job("starters (0.15.1)", "failure", ident=2)]},
    ]
    assert typst_compat.failing_versions(typst_compat.flatten_jobs(pages)) == [
        "0.14.0",
        "0.15.1",
    ]
    assert typst_compat.flatten_jobs(pages[0])[0]["name"] == "starters (0.14.0)"
    _expect_error(lambda: typst_compat.flatten_jobs({"unexpected": True}), "JSON list")
    _expect_error(lambda: typst_compat.flatten_jobs("nope"), "JSON list")


def test_failure_issue_create_lists_versions_and_run() -> None:
    jobs = [
        job(typst_compat.RESOLVE_JOB_NAME, "success", ident=1),
        job("starters (0.14.0)", "success", ident=2),
        job("starters (0.15.1)", "failure", ident=3),
        job("starters (0.16.0-rc.1)", "failure", ident=4),
    ]
    plan = typst_compat.plan_failure_issue(jobs, [], RUN)
    assert plan["action"] == "create"
    assert "number" not in plan
    assert plan["title"] == typst_compat.ISSUE_TITLE
    assert plan["body"] == (
        "<!-- brilliant-cv-typst-compat -->\n"
        "\n"
        "The weekly Typst compatibility compile failed.\n"
        "This issue does not block pull requests.\n"
        "\n"
        "Failing Typst versions:\n"
        "\n"
        "- 0.15.1\n"
        "- 0.16.0-rc.1\n"
        "\n"
        f"Run: {RUN}\n"
    )
    assert typst_compat.ISSUE_MARKER in plan["body"]


def test_failure_issue_updates_oldest_open_issue() -> None:
    previous = typst_compat.issue_body(["0.14.0"], "https://example.test/old", resolution_failed=False)
    jobs = [job("starters (0.16.0)", "failure")]
    plan = typst_compat.plan_failure_issue(
        jobs,
        [
            issue(9, previous),
            issue(4, previous, state="closed"),
            issue(3, "A font question", title="Fonts"),
            issue(7, previous),
        ],
        RUN,
    )
    assert plan["action"] == "update"
    assert plan["number"] == 7
    assert "- 0.16.0\n" in plan["body"]
    assert "0.14.0" not in plan["body"]
    assert RUN in plan["body"]
    assert "https://example.test/old" not in plan["body"]
    assert plan["title"] == typst_compat.ISSUE_TITLE


def test_closed_issue_and_copied_title_do_not_match() -> None:
    previous = typst_compat.issue_body(["0.14.0"], "https://example.test/old", resolution_failed=False)
    jobs = [job("starters (0.16.0)", "failure")]
    closed = typst_compat.plan_failure_issue(jobs, [issue(4, previous, state="closed")], RUN)
    assert closed["action"] == "create"
    assert "number" not in closed
    copied = typst_compat.plan_failure_issue(
        jobs,
        [issue(5, "The compile failed yesterday.", title=typst_compat.ISSUE_TITLE)],
        RUN,
    )
    assert copied["action"] == "create"
    assert "number" not in copied


def test_resolution_failure_has_run_link_and_no_version_list() -> None:
    plan = typst_compat.plan_failure_issue(
        [
            job(typst_compat.RESOLVE_JOB_NAME, "failure"),
            job("starters (0.14.0)", "skipped"),
        ],
        [],
        f"  {RUN}  ",
    )
    assert plan["action"] == "create"
    assert "Failing Typst versions:" not in plan["body"]
    assert "0.14.0" not in plan["body"]
    assert "Version resolution failed before a starter compile ran." in plan["body"]
    assert f"Run: {RUN}\n" in plan["body"]
    assert "does not block pull requests" in plan["body"]


def test_success_and_cancel_do_not_plan_an_issue() -> None:
    _expect_error(
        lambda: typst_compat.plan_failure_issue(
            [
                job(typst_compat.RESOLVE_JOB_NAME, "success"),
                job("starters (0.14.0)", "success"),
            ],
            [],
            RUN,
        ),
        "did not identify",
    )
    _expect_error(
        lambda: typst_compat.plan_failure_issue([job("starters (0.16.0)", "cancelled")], [], RUN),
        "did not identify",
    )
    _expect_error(
        lambda: typst_compat.plan_failure_issue([job("starters (0.16.0)", "failure")], [], "  "),
        "run url",
    )


def _failure_issue_cli(
    root: Path, jobs_payload: object, issues_payload: object
) -> subprocess.CompletedProcess[str]:
    jobs_path = root / "jobs.json"
    issues_path = root / "issues.json"
    jobs_path.write_text(json.dumps(jobs_payload), encoding="utf-8")
    issues_path.write_text(json.dumps(issues_payload), encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/typst_compat.py"),
            "failure-issue",
            "--jobs",
            str(jobs_path),
            "--issues",
            str(issues_path),
            "--run-url",
            RUN,
            "--body-file",
            str(root / "body.md"),
            "--plan-file",
            str(root / "plan.txt"),
        ],
        check=False,
        text=True,
        capture_output=True,
    )


def test_failure_issue_cli_writes_plan_without_github() -> None:
    jobs = [job("starters (0.16.0)", "failure")]
    issues = [
        issue(
            8,
            typst_compat.issue_body(["0.14.0"], "https://example.test/old", resolution_failed=False),
        )
    ]
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        result = _failure_issue_cli(root, [{"jobs": jobs}], issues)
        assert result.returncode == 0, result.stderr
        assert result.stdout == ""
        plan = typst_compat.plan_failure_issue(jobs, issues, RUN)
        assert (root / "body.md").read_text(encoding="utf-8") == plan["body"]
        assert (root / "plan.txt").read_text(encoding="utf-8") == (
            f"action=update\nnumber=8\ntitle={typst_compat.ISSUE_TITLE}\n"
        )
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        success = _failure_issue_cli(root, [job("starters (0.14.0)", "success")], [])
        assert success.returncode == 1
        assert "did not identify" in success.stderr
        assert not (root / "body.md").exists()
        assert not (root / "plan.txt").exists()


def test_planner_does_not_call_github() -> None:
    source = (ROOT / "scripts/typst_compat.py").read_text(encoding="utf-8")
    for forbidden in ("api.github.com", "gh issue", "urllib", "import requests", "subprocess"):
        assert forbidden not in source, forbidden


def test_workflow_reports_scheduled_failure_only() -> None:
    text = (ROOT / ".github/workflows/typst-compat.yaml").read_text(encoding="utf-8")
    errors = check_ci_contract.compat_workflow_errors(text)
    assert errors == [], errors
    assert f"name: {typst_compat.RESOLVE_JOB_NAME}" in text
    assert "name: starters (${{ matrix.version }})" in text
    assert "gh issue create" in text
    assert "gh issue edit" in text
    assert "needs.resolve.result == 'failure'" in text
    assert "needs.compile.result == 'failure'" in text
    assert "contents: write" not in text
    assert "pull_request" not in text
    workflows = ROOT / ".github/workflows"
    for path in workflows.iterdir():
        if path.name in check_ci_contract.ISSUES_WRITE_WORKFLOWS:
            continue
        assert "issues: write" not in path.read_text(encoding="utf-8"), path.name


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
    test_failing_versions_keep_first_seen_order()
    test_latest_attempt_wins()
    test_job_pages_and_bad_payload()
    test_failure_issue_create_lists_versions_and_run()
    test_failure_issue_updates_oldest_open_issue()
    test_closed_issue_and_copied_title_do_not_match()
    test_resolution_failure_has_run_link_and_no_version_list()
    test_success_and_cancel_do_not_plan_an_issue()
    test_failure_issue_cli_writes_plan_without_github()
    test_planner_does_not_call_github()
    test_workflow_reports_scheduled_failure_only()
    test_starter_profiles()
    print("typst compat tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
