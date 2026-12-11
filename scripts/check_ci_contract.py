#!/usr/bin/env python3
"""Guard immutable CI inputs and narrow automation boundaries."""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ACTION = re.compile(r"^\s*(?:-\s+)?uses:\s+([^#\s]+)", re.MULTILINE)
SHA = re.compile(r"^[0-9a-f]{40}$")
UPSTREAM_PR_BODY = ".github/typst-packages-pr-body.md"
UPSTREAM_PR_BODY_REQUIRED = (
    "I am submitting",
    "- [ ] a new package",
    "- [x] an update for a package",
    "Description: This update brings brilliant-cv to version {{VERSION}}.",
    "I have read and followed the submission guidelines",
    "selected [a name](",
    "[`typst.toml`](",
    "[`README.md`](",
    "have chosen [a license](",
    "tested my package locally on my system and it worked",
    "[`exclude`d](",
    "template directory without restriction",
)


def action_errors(path: Path, text: str) -> list[str]:
    errors: list[str] = []
    for value in ACTION.findall(text):
        if value.startswith("./"):
            continue
        if "@" not in value:
            errors.append(f"{path}: action has no ref: {value}")
            continue
        _, ref = value.rsplit("@", 1)
        if not SHA.fullmatch(ref):
            errors.append(f"{path}: action ref is mutable: {value}")
    return errors


def docker_errors(text: str) -> list[str]:
    errors: list[str] = []
    first = next((line for line in text.splitlines() if line.startswith("FROM ")), "")
    if not re.search(r"@sha256:[0-9a-f]{64}$", first):
        errors.append("tests/Dockerfile: base image is not pinned by digest")
    downloads = text.count("https://github.com/")
    checksums = text.count("sha256sum -c -")
    if downloads == 0 or downloads != checksums:
        errors.append(
            "tests/Dockerfile: each GitHub download must have one SHA-256 check "
            f"({downloads} downloads, {checksums} checks)"
        )
    return errors


def release_remote_errors(text: str) -> list[str]:
    """Reject fork-clone remote setup that is not safe to repeat."""
    if "gh repo clone" not in text or "git remote add upstream" not in text:
        return []
    if (
        "git remote get-url upstream" in text
        and "git remote set-url upstream" in text
    ):
        return []
    return [
        "release workflow must handle the upstream remote that gh repo clone "
        "may create for forks"
    ]


def upstream_pr_body_errors(template: str | None, release: str) -> list[str]:
    """Keep automated Universe submissions aligned with the upstream template."""
    errors: list[str] = []
    if template is None:
        errors.append(f"missing Typst Packages PR body template: {UPSTREAM_PR_BODY}")
    else:
        for required in UPSTREAM_PR_BODY_REQUIRED:
            if required not in template:
                errors.append(
                    f"{UPSTREAM_PR_BODY}: missing required submission text: {required}"
                )

    if UPSTREAM_PR_BODY not in release or "--body-file" not in release:
        errors.append("release workflow must create the upstream PR from its body file")
    if 'gh pr edit "$OPEN_PR" --body-file "$PR_BODY"' not in release:
        errors.append("release workflow must refresh the body of a reused upstream PR")
    if re.search(r"^\s*--body\s+", release, re.MULTILINE):
        errors.append("release workflow must not replace the upstream template inline")
    return errors


def docs_deploy_errors(docs: str, release: str) -> list[str]:
    """The site documents the released package: deploy it from the release only."""
    errors: list[str] = []
    if re.search(r"^  push:|^on:.*\bpush\b", docs, re.MULTILINE):
        errors.append("documentation workflow must not deploy on push; the release calls it")
    if "if: github.ref_type == 'tag'" not in docs:
        errors.append("documentation deploy job must run only for a release tag")
    if "workflow_call:" not in docs:
        errors.append("documentation workflow must be callable from the release workflow")
    if "uses: ./.github/workflows/documentation.yaml" not in release:
        errors.append("release workflow must deploy the documentation after publish")
    return errors


def on_block(text: str) -> str:
    """Lines belonging to a top-level ``on:`` mapping."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line == "on:"), None)
    if start is None:
        return ""
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line and not line[0].isspace() and not line.startswith("#"):
            break
        block.append(line)
    return "\n".join(block)


def compat_workflow_errors(text: str) -> list[str]:
    """The weekly Typst compile must stay off the pull-request path."""
    errors: list[str] = []
    block = on_block(text)
    if not block:
        errors.append("typst compatibility workflow is missing an on: block")
    elif not re.search(r"(?m)^[ \t]+schedule:\s*$", block) or not re.search(
        r"(?m)^[ \t]+-[ \t]+cron:\s+", block
    ):
        errors.append("typst compatibility workflow must be scheduled with cron")
    if re.search(r"(?m)^[ \t]*pull_request\s*:", text):
        errors.append("typst compatibility workflow must not run on pull_request")
    if re.search(r"(?m)^[ \t]*push\s*:", text):
        errors.append("typst compatibility workflow must not run on push")
    required = (
        "scripts/typst_compat.py versions",
        "--compile-workflow .github/workflows/compile.yaml",
        "scripts/typst_compat.py failure-issue",
        "github.event_name == 'schedule'",
        "scripts/release_contract.py assemble",
        "scripts/release_contract.py smoke",
        "allow-prereleases:",
        "contents: read",
    )
    for snippet in required:
        if snippet not in text:
            errors.append(f"typst compatibility workflow is missing: {snippet}")
    if not re.search(r"(?m)^[ \t]*issues:\s+write\s*$", text):
        errors.append("typst compatibility workflow must grant issues: write")
    if not re.search(r"(?m)^[ \t]*actions:\s+read\s*$", text):
        errors.append("typst compatibility workflow must grant actions: read")
    for scope in re.findall(r"(?m)^[ \t]*([a-z-]+):\s+write\s*$", text):
        if scope != "issues":
            errors.append(f"typst compatibility workflow must not request {scope}: write")
    return errors


def issues_write_scope_errors(workflow_texts: list[tuple[str, str]]) -> list[str]:
    """``issues: write`` stays on the weekly Typst compatibility workflow."""
    errors: list[str] = []
    for name, text in workflow_texts:
        if name == "typst-compat.yaml":
            continue
        if re.search(r"(?m)^[ \t]*issues:\s+write\s*$", text):
            errors.append(
                f"{name}: issues: write belongs only on the Typst compatibility workflow"
            )
    return errors


def policy_errors(root: Path) -> list[str]:
    errors: list[str] = []
    workflows = [*(root / ".github/workflows").glob("*.yaml"), *(root / ".github/workflows").glob("*.yml")]
    workflow_texts: list[tuple[str, str]] = []
    for path in sorted(workflows):
        text = path.read_text()
        workflow_texts.append((path.name, text))
        errors.extend(action_errors(path.relative_to(root), text))
    errors.extend(issues_write_scope_errors(workflow_texts))

    errors.extend(docker_errors((root / "tests/Dockerfile").read_text()))

    release = (root / ".github/workflows/release-and-publish.yaml").read_text()
    errors.extend(release_remote_errors(release))
    upstream_pr_body_path = root / UPSTREAM_PR_BODY
    upstream_pr_body = (
        upstream_pr_body_path.read_text() if upstream_pr_body_path.is_file() else None
    )
    errors.extend(upstream_pr_body_errors(upstream_pr_body, release))
    docs = (root / ".github/workflows/documentation.yaml").read_text()
    errors.extend(docs_deploy_errors(docs, release))
    if "scripts/test_typst_compat.py" not in release:
        errors.append("release workflow must run scripts/test_typst_compat.py")
    compile_workflow = (root / ".github/workflows/compile.yaml").read_text()
    if "scripts/test_typst_compat.py" not in compile_workflow:
        errors.append("compile workflow must run scripts/test_typst_compat.py")
    compat_path = root / ".github/workflows/typst-compat.yaml"
    if not compat_path.is_file():
        errors.append(
            "missing weekly Typst compatibility workflow: .github/workflows/typst-compat.yaml"
        )
    else:
        errors.extend(compat_workflow_errors(compat_path.read_text()))
    for forbidden in ("workflow_dispatch", "git reset --hard", "git push origin main --force"):
        if forbidden in release:
            errors.append(f"release workflow contains forbidden operation: {forbidden}")

    sponsors = (root / ".github/workflows/sponsors.yaml").read_text()
    if "workflow_dispatch:" not in sponsors:
        errors.append("sponsor refresh must remain manually dispatchable")
    if "schedule:" in sponsors:
        errors.append("sponsor refresh must remain manual-only")

    precommit = (root / ".pre-commit-config.yaml").read_text()
    if "delete-all-pdfs" in precommit or 'find . -type f -name "*.pdf" -delete' in precommit:
        errors.append("pre-commit must reject PDFs, not delete workspace files")

    justfile = (root / "justfile").read_text()
    if 'find . -name "*.pdf"' in justfile:
        errors.append("just clean must not search and delete PDFs across the repository")

    for relative in (
        "docs/web/requirements.txt",
        "docs/web/requirements.lock",
        "scripts/requirements-checks.txt",
        "scripts/requirements-checks.lock",
    ):
        if not (root / relative).is_file():
            errors.append(f"missing dependency contract: {relative}")
    return errors


def self_test() -> None:
    assert not action_errors(Path("ok.yaml"), "uses: owner/action@" + "a" * 40)
    assert action_errors(Path("bad.yaml"), "uses: owner/action@v7")
    assert docker_errors("FROM ubuntu:24.04\nRUN curl https://github.com/x\n")
    unsafe_remote = """\
gh repo clone owner/fork universe
git remote add upstream https://github.com/upstream/repo.git
"""
    safe_remote = """\
gh repo clone owner/fork universe
if git remote get-url upstream >/dev/null 2>&1; then
  git remote set-url upstream https://github.com/upstream/repo.git
else
  git remote add upstream https://github.com/upstream/repo.git
fi
"""
    assert release_remote_errors(unsafe_remote)
    assert not release_remote_errors(safe_remote)
    valid_pr_body = "\n".join(UPSTREAM_PR_BODY_REQUIRED)
    valid_release = (
        f"render {UPSTREAM_PR_BODY}\n"
        'gh pr edit "$OPEN_PR" --body-file "$PR_BODY"\n'
        "gh pr create --body-file body.md"
    )
    assert not upstream_pr_body_errors(valid_pr_body, valid_release)
    assert upstream_pr_body_errors(None, valid_release)
    assert upstream_pr_body_errors(valid_pr_body, 'gh pr create --body "short"')
    release_calls_docs = "uses: ./.github/workflows/documentation.yaml"
    docs_ok = "on:\n  pull_request:\n  workflow_call:\n    if: github.ref_type == 'tag'\n"
    assert not docs_deploy_errors(docs_ok, release_calls_docs)
    assert docs_deploy_errors(docs_ok.replace("  pull_request:", "  push:"), release_calls_docs)
    assert docs_deploy_errors("on: [push, workflow_call]\n    if: github.ref_type == 'tag'\n", release_calls_docs)
    assert docs_deploy_errors(docs_ok.replace("'tag'", "'branch'"), release_calls_docs)
    assert docs_deploy_errors(docs_ok, "jobs: {}")
    valid_compat = """\
name: Typst compatibility
on:
  schedule:
    - cron: "17 6 * * 1"
  workflow_dispatch:
permissions:
  contents: read
  actions: read
  issues: write
jobs:
  resolve:
    steps:
      - run: python3 scripts/typst_compat.py versions --compile-workflow .github/workflows/compile.yaml
  compile:
    steps:
      - run: python3 scripts/release_contract.py assemble "$RUNNER_TEMP/package"
      - run: python3 scripts/release_contract.py smoke "$RUNNER_TEMP/package"
        with:
          allow-prereleases: ${{ matrix.prerelease }}
  report:
    if: always() && github.event_name == 'schedule' && needs.compile.result == 'failure'
    steps:
      - run: python3 scripts/typst_compat.py failure-issue --jobs jobs.json
"""
    assert not compat_workflow_errors(valid_compat)
    assert not issues_write_scope_errors([("typst-compat.yaml", "issues: write\n")])
    assert issues_write_scope_errors([("test.yaml", "  issues: write\n")])
    assert not issues_write_scope_errors([("claude.yml", "issues: read\n")])
    assert compat_workflow_errors("name: nope\n")
    assert any(
        "scheduled" in error
        for error in compat_workflow_errors(valid_compat.replace("  schedule:\n", ""))
    )
    assert any(
        "pull_request" in error
        for error in compat_workflow_errors(
            valid_compat.replace("workflow_dispatch:", "pull_request:")
        )
    )
    assert any(
        "push" in error
        for error in compat_workflow_errors(valid_compat.replace("workflow_dispatch:", "push:"))
    )
    assert any(
        "smoke" in error
        for error in compat_workflow_errors(valid_compat.replace("smoke", "compile-only"))
    )
    assert any(
        "contents: write" in error
        for error in compat_workflow_errors(valid_compat.replace("contents: read", "contents: write"))
    )
    assert any(
        "issues: write" in error
        for error in compat_workflow_errors(valid_compat.replace("  issues: write\n", ""))
    )
    assert any(
        "failure-issue" in error
        for error in compat_workflow_errors(valid_compat.replace(" failure-issue", ""))
    )
    assert any(
        "pull-requests: write" in error
        for error in compat_workflow_errors(valid_compat + "\n  pull-requests: write\n")
    )


def main() -> int:
    self_test()
    errors = policy_errors(ROOT)
    if errors:
        print("CI contract failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(
        "CI contract passed: immutable actions, verified downloads, narrow writes, "
        "weekly Typst compat is not a pull request check"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
