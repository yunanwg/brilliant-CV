#!/usr/bin/env python3
"""Choose Typst versions for the weekly compatibility compile.

Pinned versions are the ``typst-version`` list in
``.github/workflows/compile.yaml``. Stable and prerelease versions come from
a typst/typst GitHub releases payload passed on the command line. This module
does not fetch.

``failure-issue`` plans one issue for a failed run from job and issue JSON
passed on the command line. It writes a plan and a body file. It does not
call GitHub.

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
_STARTER_JOB = re.compile(r"^starters \((?P<version>[^)]+)\)(?: \([^)]+\))?$")
_FAILING_CONCLUSIONS = {"failure", "timed_out"}

ISSUE_TITLE = "Typst compatibility compile failed"
ISSUE_MARKER = "brilliant-cv-typst-compat"
RESOLVE_JOB_NAME = "Resolve Typst versions"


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


def flatten_jobs(payload: object) -> list[dict]:
    """Accept one jobs page, slurp pages, or a bare list of job objects."""
    if isinstance(payload, dict):
        if "jobs" not in payload:
            raise CompatError("jobs payload must be a JSON list")
        payload = [payload]
    if not isinstance(payload, list):
        raise CompatError("jobs payload must be a JSON list")
    if payload and all(isinstance(page, dict) and "jobs" in page for page in payload):
        flat: list = []
        for page in payload:
            jobs = page["jobs"]
            if not isinstance(jobs, list):
                raise CompatError("jobs payload pages must contain a jobs list")
            flat.extend(jobs)
        payload = flat
    for item in payload:
        if not isinstance(item, dict):
            raise CompatError("jobs payload must contain job objects")
    return payload


def _job_stamp(job: dict) -> tuple:
    attempt = job.get("run_attempt")
    started = job.get("started_at")
    ident = job.get("id")
    return (
        attempt if isinstance(attempt, int) else 0,
        started if isinstance(started, str) else "",
        ident if isinstance(ident, int) else 0,
    )


def _latest_jobs(jobs: list[dict]) -> list[dict]:
    """First-seen name order, keeping the latest attempt of each job name."""
    chosen: dict[str, tuple[tuple, dict]] = {}
    order: list[str] = []
    for job in jobs:
        name = job.get("name")
        if not isinstance(name, str):
            continue
        name = name.strip()
        stamp = _job_stamp(job)
        current = chosen.get(name)
        if current is None:
            order.append(name)
            chosen[name] = (stamp, job)
        elif stamp >= current[0]:
            chosen[name] = (stamp, job)
    latest: list[dict] = []
    for name in order:
        recorded = dict(chosen[name][1])
        recorded["name"] = name
        latest.append(recorded)
    return latest


def failing_versions(jobs: list[dict]) -> list[str]:
    """Typst versions whose latest starter job failed or timed out.

    A later successful attempt of the same version is not a failure.
    GitHub sometimes appends the matrix values again, as in
    ``starters (0.16.0) (0.16.0)``; the version is the first parenthetical.
    """
    versions: list[str] = []
    for job in _latest_jobs(jobs):
        if job.get("conclusion") not in _FAILING_CONCLUSIONS:
            continue
        match = _STARTER_JOB.fullmatch(job["name"])
        if match is None:
            continue
        version = match.group("version")
        if version not in versions:
            versions.append(version)
    return versions


def resolution_failed(jobs: list[dict]) -> bool:
    """True when the latest version-resolution job failed or timed out."""
    for job in _latest_jobs(jobs):
        if job.get("name") != RESOLVE_JOB_NAME:
            continue
        return job.get("conclusion") in _FAILING_CONCLUSIONS
    return False


def issue_body(versions: list[str], run_url: str, *, resolution_failed: bool) -> str:
    """Issue body for one scheduled failure. The marker identifies the issue."""
    lines = [
        f"<!-- {ISSUE_MARKER} -->",
        "",
        "The weekly Typst compatibility compile failed.",
        "This issue does not block pull requests.",
        "",
    ]
    if versions:
        lines.append("Failing Typst versions:")
        lines.append("")
        lines.extend(f"- {version}" for version in versions)
        lines.append("")
    if resolution_failed:
        lines.append("Version resolution failed before a starter compile ran.")
        lines.append("")
    lines.append(f"Run: {run_url}")
    return "\n".join(lines) + "\n"


def _open_compat_issues(issues: object) -> list[dict]:
    if not isinstance(issues, list):
        raise CompatError("issues payload must be a JSON list")
    matched: list[dict] = []
    for issue in issues:
        if not isinstance(issue, dict):
            raise CompatError("issues payload must contain issue objects")
        if issue.get("state", "open") != "open":
            continue
        body = issue.get("body")
        if not isinstance(body, str) or ISSUE_MARKER not in body:
            continue
        number = issue.get("number")
        if not isinstance(number, int) or isinstance(number, bool):
            raise CompatError("open compatibility issue is missing a number")
        matched.append(issue)
    matched.sort(key=lambda item: item["number"])
    return matched


def plan_failure_issue(jobs: list[dict], issues: object, run_url: str) -> dict:
    """Create a new issue, or update the oldest open one with the marker.

    A closed issue is left closed. The body lists this run's failing versions
    and replaces any previous run link. The payload must contain a starter
    failure or a resolution failure.
    """
    if not isinstance(run_url, str) or not run_url.strip():
        raise CompatError("run url is required")
    versions = failing_versions(jobs)
    resolve_failed = resolution_failed(jobs)
    if not versions and not resolve_failed:
        raise CompatError(
            "scheduled failure did not identify a failing Typst version "
            "or a resolution failure"
        )
    plan = {
        "action": "create",
        "title": ISSUE_TITLE,
        "body": issue_body(
            versions,
            run_url.strip(),
            resolution_failed=resolve_failed and not versions,
        ),
    }
    matches = _open_compat_issues(issues)
    if matches:
        plan["action"] = "update"
        plan["number"] = matches[0]["number"]
    return plan


def write_failure_plan(plan: dict, body_file: Path, plan_file: Path) -> None:
    """Write the body and a three-line plan the workflow shell can apply."""
    body_file.write_text(plan["body"], encoding="utf-8")
    number = plan.get("number", "")
    plan_file.write_text(
        f"action={plan['action']}\nnumber={number}\ntitle={plan['title']}\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    versions = commands.add_parser("versions")
    versions.add_argument("--releases", type=Path, required=True)
    versions.add_argument("--compile-workflow", type=Path, required=True)
    failure = commands.add_parser("failure-issue")
    failure.add_argument("--jobs", type=Path, required=True)
    failure.add_argument("--issues", type=Path, required=True)
    failure.add_argument("--run-url", required=True)
    failure.add_argument("--body-file", type=Path, required=True)
    failure.add_argument("--plan-file", type=Path, required=True)
    args = parser.parse_args()

    try:
        if args.command == "versions":
            payload = json.loads(args.releases.read_text(encoding="utf-8"))
            selected = select_versions(
                flatten_releases(payload),
                pinned_versions(args.compile_workflow.read_text(encoding="utf-8")),
            )
            print(json.dumps(selected, separators=(",", ":")))
        elif args.command == "failure-issue":
            jobs = flatten_jobs(json.loads(args.jobs.read_text(encoding="utf-8")))
            issues = json.loads(args.issues.read_text(encoding="utf-8"))
            plan = plan_failure_issue(jobs, issues, args.run_url)
            write_failure_plan(plan, args.body_file, args.plan_file)
    except (CompatError, OSError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
