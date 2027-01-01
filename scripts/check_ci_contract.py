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


ISSUES_WRITE_WORKFLOWS = frozenset({"typst-compat.yaml", "stale.yaml"})
STALE_EXEMPT_LABELS = (
    "pinned,security,keep-open,help wanted,dependencies,upstream update pending"
)


def issues_write_scope_errors(workflow_texts: list[tuple[str, str]]) -> list[str]:
    """``issues: write`` stays on Typst compatibility and the stale workflow."""
    errors: list[str] = []
    for name, text in workflow_texts:
        if name in ISSUES_WRITE_WORKFLOWS:
            continue
        if re.search(r"(?m)^[ \t]*issues:\s+write\s*$", text):
            errors.append(
                f"{name}: issues: write belongs only on the Typst compatibility "
                "and stale workflows"
            )
    return errors


def stale_workflow_errors(text: str) -> list[str]:
    """The stale workflow stays scheduled, narrowly permissioned, and explicit."""
    errors: list[str] = []
    block = on_block(text)
    if not block:
        errors.append("stale workflow is missing an on: block")
    else:
        if not re.search(r"(?m)^[ \t]+schedule:\s*$", block) or not re.search(
            r"(?m)^[ \t]+-[ \t]+cron:\s+", block
        ):
            errors.append("stale workflow must be scheduled with cron")
        if "workflow_dispatch:" not in block:
            errors.append("stale workflow must remain manually dispatchable")
    if re.search(r"(?m)^[ \t]*pull_request\s*:", text):
        errors.append("stale workflow must not run on pull_request")
    if re.search(r"(?m)^[ \t]*push\s*:", text):
        errors.append("stale workflow must not run on push")
    required = (
        "days-before-issue-stale: 60",
        "days-before-pr-stale: 60",
        "days-before-issue-close: 14",
        "days-before-pr-close: 14",
        f'exempt-issue-labels: "{STALE_EXEMPT_LABELS}"',
        f'exempt-pr-labels: "{STALE_EXEMPT_LABELS}"',
        "exempt-draft-pr: true",
        "exempt-all-assignees: true",
        "stale-issue-message:",
        "stale-pr-message:",
        "close-issue-message:",
        "close-pr-message:",
        "issues: write",
        "pull-requests: write",
    )
    for snippet in required:
        if snippet not in text:
            errors.append(f"stale workflow is missing: {snippet}")
    if not re.search(r"uses:\s+actions/stale@[0-9a-f]{40}\b", text):
        errors.append("stale workflow must pin actions/stale to a commit SHA")
    if re.search(r"(?m)^[ \t]*delete-branch:\s+true\s*$", text):
        errors.append("stale workflow must not delete branches")
    granted = {
        (scope, access)
        for scope, access in re.findall(
            r"(?m)^[ \t]*([a-z-]+):\s+(read|write|none)\s*$", text
        )
    }
    allowed = {("issues", "write"), ("pull-requests", "write")}
    extra = sorted(granted - allowed)
    missing = sorted(allowed - granted)
    for scope, access in extra:
        errors.append(f"stale workflow must not request {scope}: {access}")
    for scope, access in missing:
        errors.append(f"stale workflow must grant {scope}: {access}")
    return errors


RELEASE_WORKFLOW = ".github/workflows/release-and-publish.yaml"
PUBLIC_COMMENT_WORKFLOW = ".github/workflows/claude-code-review.yml"
ISSUES_WRITE_WORKFLOW = ".github/workflows/typst-compat.yaml"
STALE_WORKFLOW = ".github/workflows/stale.yaml"
ISSUES_WRITE_PATHS = frozenset({ISSUES_WRITE_WORKFLOW, STALE_WORKFLOW})
PULL_REQUESTS_WRITE_PATHS = frozenset({PUBLIC_COMMENT_WORKFLOW, STALE_WORKFLOW})
PROTECTED_PUSH = re.compile(
    r"(?:^|[/:\s\"'=])(?:main|master)(?:$|[\s\"'])|--tags\b|refs/tags"
)
# Commands the pull-request workflows must keep. `just verify` is the fast
# local subset; test.yaml is the arm64 visual suite that subset does not run.
PR_SUITE = {
    ".github/workflows/compile.yaml": (
        "pull_request:",
        "scripts/release_contract.py check-version",
        "scripts/test_release_contract.py",
        "scripts/test_check_docs_snippets.py",
        "scripts/test_typst_compat.py",
        "scripts/check_ci_contract.py",
        "scripts/release_contract.py assemble",
        "scripts/release_contract.py smoke",
    ),
    ".github/workflows/test.yaml": (
        "pull_request:",
        "ubuntu-24.04-arm",
        "bash tests/guards.sh",
        "tt run --no-fail-fast",
        "bash tests/panics/run.sh",
        "bash tests/query/run.sh",
        "bash tests/text/run.sh",
        "bash tests/pdfua/run.sh",
        "typstyle --check src template tests",
    ),
    ".github/workflows/documentation.yaml": (
        "pull_request:",
        "scripts/check_metadata_schema.py",
        "docs/web/generate-api-reference.py",
        "scripts/test_check_docs_snippets.py",
        "scripts/check_docs_snippets.py",
    ),
}


def logical_lines(text: str) -> list[str]:
    """Join backslash-continued lines so one shell command is one check."""
    joined: list[str] = []
    pending = ""
    for line in text.splitlines():
        if pending:
            line = pending + line.lstrip()
            pending = ""
        if line.rstrip().endswith("\\"):
            pending = line.rstrip()[:-1] + " "
            continue
        joined.append(line)
    if pending:
        joined.append(pending)
    return joined


def recipe_text(justfile: str, name: str) -> str | None:
    """A just recipe from its header through the indented body."""
    lines = justfile.splitlines()
    for index, line in enumerate(lines):
        if not re.match(rf"^{re.escape(name)}(?:\s|:)", line):
            continue
        chunk = [line]
        for follower in lines[index + 1 :]:
            if follower and not follower[0].isspace():
                break
            chunk.append(follower)
        return "\n".join(chunk)
    return None


def workflow_boundary_errors(path: str, text: str) -> list[str]:
    """Workflows may open PRs. They must not merge, push main or tags, or change settings."""
    errors: list[str] = []
    pushes_dispatched_ref = False
    for line in logical_lines(text):
        if re.search(r"\bgh\s+pr\s+merge\b", line):
            errors.append(f"{path}: must not merge pull requests")
        if re.search(r"\bgh\s+pr\s+review\b", line):
            errors.append(f"{path}: must not review pull requests")
        if re.search(r"\bgh\s+issue\s+comment\b", line):
            errors.append(f"{path}: must not comment on issues")
        if re.search(r"\bgh\s+pr\s+comment\b", line) and path != PUBLIC_COMMENT_WORKFLOW:
            errors.append(f"{path}: must not comment on pull requests")
        if re.search(r"\bgh\s+repo\s+edit\b", line):
            errors.append(f"{path}: must not change repository settings")
        if re.search(r"\bgh\s+api\b", line) and re.search(
            r"(?:--method|-X)\s+(?:PUT|PATCH|POST|DELETE)\b", line, re.IGNORECASE
        ):
            errors.append(f"{path}: must not change repository settings")
        if re.search(r"\bgit\s+tag\b", line):
            errors.append(f"{path}: must not create tags")
        if re.search(r"\bgit\s+push\b", line):
            if PROTECTED_PUSH.search(line):
                errors.append(f"{path}: must not push main or tags")
            if "GITHUB_REF" in line:
                pushes_dispatched_ref = True
    if pushes_dispatched_ref and (
        'GITHUB_REF_NAME" == "main"' not in text or "refs/heads/*" not in text
    ):
        errors.append(f"{path}: a push of GITHUB_REF must refuse main and tags")
    if re.search(r"(?m)^[ \t]*administration\s*:", text):
        errors.append(f"{path}: must not request administration permission")
    if path not in ISSUES_WRITE_PATHS and re.search(
        r"(?m)^[ \t]*issues\s*:\s*write\b", text
    ):
        errors.append(f"{path}: must not request issues: write")
    if re.search(r"(?m)^[ \t]*discussions\s*:\s*write\b", text):
        errors.append(f"{path}: must not request discussions: write")
    if path not in PULL_REQUESTS_WRITE_PATHS and re.search(
        r"(?m)^[ \t]*pull-requests\s*:\s*write\b", text
    ):
        errors.append(f"{path}: must not request pull-requests: write")
    if path != RELEASE_WORKFLOW and re.search(r"(?m)^[ \t]*environment\s*:", text):
        errors.append(f"{path}: must not use a deployment environment")
    return errors


def release_environment_errors(text: str) -> list[str]:
    """Only the tag-triggered publish job may name the release environment."""
    errors: list[str] = []
    environments = re.findall(
        r"(?m)^[ \t]*environment\s*:\s*(\S+)\s*(?:#.*)?$", text
    )
    if environments != ["release"]:
        errors.append(
            "release workflow must target the release environment exactly once"
        )
    block = on_block(text)
    if re.search(r"(?m)^[ \t]*pull_request\s*:", block):
        errors.append("release workflow must not run on pull_request")
    if not re.search(r"(?m)^[ \t]*tags\s*:", block):
        errors.append("release workflow must run on version tags")
    return errors


def pr_suite_errors(workflows: dict[str, str]) -> list[str]:
    """Pull-request CI keeps the fast contract suite and the arm64 visual suite."""
    errors: list[str] = []
    for relative, snippets in PR_SUITE.items():
        text = workflows.get(relative)
        if text is None:
            errors.append(f"missing pull-request workflow: {relative}")
            continue
        for snippet in snippets:
            if snippet not in text:
                errors.append(f"{relative}: pull-request CI is missing: {snippet}")
    return errors


def verify_recipe_errors(justfile: str) -> list[str]:
    """`just verify` stays the fast local suite, and `just build` compiles both starters."""
    errors: list[str] = []
    verify = recipe_text(justfile, "verify")
    if verify is None:
        errors.append("justfile is missing the verify recipe")
    else:
        deps = verify.split("\n", 1)[0].split(":", 1)[1].split()
        for required in (
            "docs-check",
            "test-fast",
            "check-version",
            "release-contract-self-test",
            "ci-contract-check",
        ):
            if required not in deps:
                errors.append(f"just verify must run {required}")
        if "test" in deps or "fmt-check" in deps:
            errors.append("just verify must not run the Docker visual suite")
    build = recipe_text(justfile, "build")
    if build is None:
        errors.append("justfile is missing the build recipe")
    else:
        for entry in ("template/cv.typ", "template/letter.typ"):
            if entry not in build:
                errors.append(f"just build must compile {entry}")
    return errors


def policy_errors(root: Path) -> list[str]:
    errors: list[str] = []
    workflows = [*(root / ".github/workflows").glob("*.yaml"), *(root / ".github/workflows").glob("*.yml")]
    workflow_text: dict[str, str] = {}
    workflow_texts: list[tuple[str, str]] = []
    for path in sorted(workflows):
        rel = path.relative_to(root).as_posix()
        text = path.read_text()
        workflow_text[rel] = text
        workflow_texts.append((path.name, text))
        errors.extend(action_errors(path.relative_to(root), text))
        errors.extend(workflow_boundary_errors(rel, text))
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
    errors.extend(release_environment_errors(release))
    errors.extend(pr_suite_errors(workflow_text))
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
    stale_path = root / ".github/workflows/stale.yaml"
    if not stale_path.is_file():
        errors.append("missing stale workflow: .github/workflows/stale.yaml")
    else:
        errors.extend(stale_workflow_errors(stale_path.read_text()))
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
    errors.extend(verify_recipe_errors(justfile))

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
    valid_stale = """\
name: Close stale issues and pull requests
on:
  schedule:
    - cron: "23 7 * * *"
  workflow_dispatch:
permissions:
  issues: write
  pull-requests: write
jobs:
  stale:
    steps:
      - uses: actions/stale@4391f3da665fdf50b6810c1a66712fb9ba21aa93
        with:
          days-before-issue-stale: 60
          days-before-pr-stale: 60
          days-before-issue-close: 14
          days-before-pr-close: 14
          exempt-issue-labels: "pinned,security,keep-open,help wanted,dependencies,upstream update pending"
          exempt-pr-labels: "pinned,security,keep-open,help wanted,dependencies,upstream update pending"
          exempt-draft-pr: true
          exempt-all-assignees: true
          stale-issue-message: This issue is stale.
          stale-pr-message: This pull request is stale.
          close-issue-message: This issue is closed.
          close-pr-message: This pull request is closed.
"""
    assert not stale_workflow_errors(valid_stale)
    assert not issues_write_scope_errors([("typst-compat.yaml", "issues: write\n")])
    assert not issues_write_scope_errors([("stale.yaml", "issues: write\n")])
    assert issues_write_scope_errors([("test.yaml", "  issues: write\n")])
    assert not issues_write_scope_errors([("claude.yml", "issues: read\n")])
    assert stale_workflow_errors("name: nope\n")
    assert any(
        "scheduled" in error
        for error in stale_workflow_errors(valid_stale.replace("  schedule:\n", ""))
    )
    assert any(
        "dispatchable" in error
        for error in stale_workflow_errors(
            valid_stale.replace("  workflow_dispatch:\n", "")
        )
    )
    assert any(
        "pull_request" in error
        for error in stale_workflow_errors(
            valid_stale.replace("workflow_dispatch:", "pull_request:")
        )
    )
    assert any(
        "push" in error
        for error in stale_workflow_errors(valid_stale.replace("workflow_dispatch:", "push:"))
    )
    assert any(
        "days-before-issue-close: 14" in error
        for error in stale_workflow_errors(
            valid_stale.replace("days-before-issue-close: 14", "days-before-issue-close: 7")
        )
    )
    assert any(
        "exempt-draft-pr: true" in error
        for error in stale_workflow_errors(
            valid_stale.replace("exempt-draft-pr: true", "exempt-draft-pr: false")
        )
    )
    assert any(
        "commit SHA" in error
        for error in stale_workflow_errors(
            valid_stale.replace(
                "actions/stale@4391f3da665fdf50b6810c1a66712fb9ba21aa93",
                "actions/stale@v11",
            )
        )
    )
    assert any(
        "contents: read" in error
        for error in stale_workflow_errors(
            valid_stale.replace("permissions:\n", "permissions:\n  contents: read\n")
        )
    )
    assert any(
        "delete branches" in error
        for error in stale_workflow_errors(valid_stale + "          delete-branch: true\n")
    )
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
    assert not workflow_boundary_errors(
        ISSUES_WRITE_WORKFLOW,
        "permissions:\n  issues: write\n",
    )
    assert not workflow_boundary_errors(
        STALE_WORKFLOW,
        "permissions:\n  issues: write\n  pull-requests: write\n",
    )
    assert any(
        "issues: write" in error
        for error in workflow_boundary_errors("ci.yaml", "permissions:\n  issues: write\n")
    )
    safe_branch_push = """\
if [[ "$GITHUB_REF" != refs/heads/* || "$GITHUB_REF_NAME" == "main" ]]; then
  exit 1
fi
git push origin "HEAD:${GITHUB_REF_NAME}"
"""
    assert not workflow_boundary_errors(".github/workflows/regen-refs.yaml", safe_branch_push)
    assert any(
        "refuse main" in error
        for error in workflow_boundary_errors(
            ".github/workflows/regen-refs.yaml",
            safe_branch_push.replace('"$GITHUB_REF_NAME" == "main"', '"$GITHUB_REF_NAME" == "trunk"'),
        )
    )
    assert any("merge" in error for error in workflow_boundary_errors("ci.yaml", "gh pr merge 1\n"))
    assert any(
        "push main or tags" in error
        for error in workflow_boundary_errors("ci.yaml", "git push origin main\n")
    )
    assert any(
        "push main or tags" in error
        for error in workflow_boundary_errors("ci.yaml", "git push origin --tags\n")
    )
    assert any("create tags" in error for error in workflow_boundary_errors("ci.yaml", "git tag v1.2.3\n"))
    assert any(
        "administration" in error
        for error in workflow_boundary_errors("ci.yaml", "permissions:\n  administration: write\n")
    )
    assert any(
        "pull-requests: write" in error
        for error in workflow_boundary_errors("ci.yaml", "permissions:\n  pull-requests: write\n")
    )
    assert not workflow_boundary_errors(
        PUBLIC_COMMENT_WORKFLOW,
        "permissions:\n  pull-requests: write\n  gh pr comment 1 --body hi\n",
    )
    assert any(
        "comment on issues" in error
        for error in workflow_boundary_errors(PUBLIC_COMMENT_WORKFLOW, "gh issue comment 1 --body hi\n")
    )
    assert any(
        "comment on pull requests" in error
        for error in workflow_boundary_errors("ci.yaml", "gh pr comment 1 --body hi\n")
    )
    assert not workflow_boundary_errors(
        "sponsors.yaml",
        'gh pr create --base main --head "$BRANCH_NAME"\n'
        'git push origin "HEAD:refs/heads/$BRANCH_NAME"\n',
    )
    assert not workflow_boundary_errors(
        "release.yaml",
        'git push \\\n'
        '  --force-with-lease="refs/heads/$BRANCH:$REMOTE_SHA" \\\n'
        '  origin "$BRANCH"\n',
    )
    assert any(
        "repository settings" in error
        for error in workflow_boundary_errors("ci.yaml", "gh api --method PATCH repos/o/r\n")
    )
    good_release = (
        "on:\n  push:\n    tags:\n      - 'v*.*.*'\n"
        "jobs:\n  publish:\n    environment: release\n"
    )
    assert not release_environment_errors(good_release)
    assert release_environment_errors(good_release.replace("environment: release", "environment: prod"))
    assert any(
        "pull_request" in error
        for error in release_environment_errors(
            "on:\n  pull_request:\n    tags:\njobs:\n  publish:\n    environment: release\n"
        )
    )
    ok_just = (
        "build: link\n"
        "    @typst compile template/cv.typ temp/cv.pdf\n"
        "    @typst compile template/letter.typ temp/letter.pdf\n"
        "\n"
        "verify: docs-check test-fast check-version release-contract-self-test ci-contract-check\n"
    )
    assert not verify_recipe_errors(ok_just)
    assert any(
        "Docker" in error
        for error in verify_recipe_errors(
            ok_just.replace(
                "verify: docs-check test-fast",
                "verify: docs-check test-fast test",
            )
        )
    )
    assert any(
        "letter" in error
        for error in verify_recipe_errors(ok_just.replace("template/letter.typ", "template/note.typ"))
    )
    suite = {path: "\n".join(snippets) for path, snippets in PR_SUITE.items()}
    assert not pr_suite_errors(suite)
    suite[".github/workflows/test.yaml"] = suite[".github/workflows/test.yaml"].replace(
        "ubuntu-24.04-arm", "ubuntu-latest"
    )
    assert any("ubuntu-24.04-arm" in error for error in pr_suite_errors(suite))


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
        "weekly Typst compat is not a pull request check, "
        "stale workflow stays scheduled with narrow writes, "
        "agent writes stay on pull requests"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
