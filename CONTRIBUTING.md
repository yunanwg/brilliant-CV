# Contributing to Brilliant CV

Thanks for helping keep Brilliant CV polished! This document explains how to run the template locally, adapt it to your needs, and submit improvements upstream.

> **Why the extra setup?**
>
> Typst packages are resolved by namespace (`@preview/<name>:<version>`) and normally live inside Typst’s cache/data directories, so the compiler cannot load this template straight from the repository without a link step. The `justfile` automates that link by calling `utpm prj link --force --no-copy preview`, which registers the workspace as the authoritative copy of `@preview/brilliant-cv:<version>` on your machine. See the Typst package repository docs for more background on how package resolution works.
>
> [Typst packages](https://github.com/typst/packages)

---

## 1. Prerequisites

- [Typst](https://github.com/typst/typst) CLI `>= 0.14.0` (matches `typst.toml`)
- [utpm](https://github.com/Thumuss/utpm) (Workspace/package manager used by the automation)
- Fonts used by the template (Roboto, Source Sans 3, Font Awesome 7)
- macOS/Linux shell with `just` (or run the equivalent commands manually)

For running the test suite locally:

- **Docker** (or OrbStack / Colima / Podman) — `just test` builds and runs `tests/Dockerfile`, the same Linux image CI uses. One source of truth for typst / tytanic / typstyle versions and font installation, so visual-regression refs are pixel-deterministic across all machines. First build is ~3 min; later runs are cached.
- [tytanic](https://github.com/typst-community/tytanic) `>= 0.4.1` and [typstyle](https://github.com/typstyle-rs/typstyle) `0.15.0` are **optional** for the native fast-path (`just test-fast` — panic + unit tests, sub-second). Install via `cargo install tytanic --version "^0.4.1"` and `brew install typstyle`. Visual tests always run in Docker.
- A C-locale `bash` is enough for the panic-fixture smoke tests (`tests/panics/run.sh`, used by `just test-fast`).

Optional but helpful:

- `pre-commit`, `typos` (recommended tools already covered in [Getting Started → Step 8](docs/web/docs/getting-started.md))

---

## 2. Local development workflow

1. **Clone the repo**
   ```bash
   git clone https://github.com/yunanwg/brilliant-CV.git
   cd brilliant-CV
   ```

2. **Link the package into Typst**
   ```bash
   just link
   # or run: utpm prj link --force --no-copy preview
   ```
   This step is required before Typst can resolve `#import "@preview/brilliant-cv:<version>"`.

3. **Iterate with watch mode**
   ```bash
   just dev
   ```
   - Starts `typst watch template/cv.typ temp/cv.pdf` so you can edit files while the PDF refreshes.
   - On exit it compiles one last time, unlinks the workspace, and clears temporary artifacts.

4. **One-off builds / preview**
   - `just build` → compile `template/cv.typ` into `temp/cv.pdf`
   - `just open` → build then open the resulting PDF
   - `just watch` → plain `typst watch` without the lifecycle extras
   - `just reset` → a convenience combo of `just unlink` + `just clean`

> **Tip:** If Typst refuses to resolve the package after a reboot, re-run `just link`. The registration lives outside the repo and can be pruned by Typst itself.

---

## 3. Repository layout

- `src/` – core reusable components (`cv`, `letter`, utilities). Keep backward compatibility: prefer adding new parameters instead of breaking existing ones, and mirror the “new + deprecated alias” pattern already in `src/lib.typ`.
- `template/` – the bootstrapped project users receive (`cv.typ`, `letter.typ`, profiles, assets, `metadata.toml`). Any user-facing customization should be expressed here or via metadata defaults.
- `template/profile_<lang>/` – self-contained CV variant: complete `metadata.toml` plus content modules. Add new samples here when you introduce profile-specific features. There is no shared root `metadata.toml` in v4.
- `tests/` – tytanic-driven test suite plus shell-script panic smoke tests. See `tests/README.md` for the full layout. Excluded from the published package via `typst.toml` `exclude`.
- `docs/` – Typst documentation for the API (regenerate if you alter the public surface).
- `justfile` – task runner (see Section 2).

---

## 4. Making changes

### 4.1 Personal customizations

If you simply want to adapt the template to your own profile:

- Edit `template/profile_<name>/metadata.toml` (each profile holds its complete configuration: layout, injection, personal info, localized strings).
- Update the relevant `profile_<name>/*.typ` files with your content.
- Keep `src/` untouched unless you plan to submit the enhancement back.

### 4.2 Public API design

Brilliant CV aims to stay simple to use while remaining flexible enough for varied CVs. Every public parameter and metadata field makes the package more capable, but also adds documentation, testing, and long-term compatibility costs. A request for an isolated styling control does not automatically justify a new option.

Before expanding the public API, ask:

1. Can the use case already be expressed clearly by composing existing components or following a documented recipe?
2. Is the need likely to recur across multiple CVs, rather than representing one document's preference?
3. Does the proposed option describe a stable, general concept instead of exposing an implementation detail?
4. Can its behavior be explained, tested, and maintained without making the common path harder to understand?

If existing composition is clear enough, prefer documenting that approach. If a new API is justified, introduce the smallest backward-compatible surface that solves the general case, and include documentation and regression coverage in the same PR.

### 4.3 Feature / bug-fix contributions

1. **Create a branch** and make your changes in `src/` and/or `template/`.
2. **Document anything user-facing**:
   - Update `README.md` (or `docs/`) for new parameters.
   - Add comments to `metadata.toml` if you introduce new knobs.
   - The hand-written pages under `docs/web/docs/` follow Simplified Technical English, with a fixed terminology table. Read [4.4 Documentation style](#44-documentation-style) before you write prose there.
3. **Keep compatibility**:
   - For renamed parameters, follow the aliasing approach already used in `src/lib.typ`.
   - Don’t remove template options without deprecation notes.
4. **Run the checks**:
   ```bash
   just verify      # fast local suite — docs snippets, compile-only tests, and the CI Python contract tests; no Docker visual suite
   just build       # compile the template once
   just test        # full suite — tytanic visual + panic shell smoke tests (Docker)
   just fmt-check   # typstyle gate (Docker; same image as CI)
   ```
   Tighter inner loops:
   - `just verify` — `docs-check`, `test-fast`, and the Python contract tests CI runs outside Docker
   - `just test-fast` — compile-only tests (panics + units), runs natively, sub-second; needs `tt` + `typst` on PATH
   - `just test-filter 'components/*'` — visual subset, runs in Docker
   - `just test-update` — regenerate ref PNGs in Docker after intentional layout changes; review the new PNGs visually before committing
   - `just test-shell` — drop into a shell inside the test image for debugging

5. **Commit using conventional commits** (the repo follows conventional commit messages for history clarity).
6. **Open a PR** describing the change, how to test it, and screenshots/PDF snippets if the visual output changed.

### 4.4 Documentation style

The hand-written pages under `docs/web/docs/` follow ASD-STE100 Simplified Technical English. Most readers of this project are not native English speakers, and these rules keep the pages short, unambiguous, and easy to translate.

Recommended tool: the `simple-english` skill at <https://github.com/AminBlg/SimpleEnglish>. It carries the 53-rule catalog and a mandatory self-check. Use **pragmatic mode**, which keeps domain vocabulary (Typst, profile, metadata, compile). The skill is not vendored in this repository; install it yourself.

In scope: `index.md`, `getting-started.md`, `troubleshooting.md`, `scope.md`, `recipes.md`, `migration.md`, `components.md`.

Out of scope: `api-reference.md` and `configuration.md` come from source files. To change `api-reference.md`, edit the doc-comments in `src/`, then run `just docs-generate`. `configuration.md` includes `template/profile_en/metadata.toml` verbatim, so edit the comments in that file.

Never rewrite code blocks, inline code, file paths, commands, config keys, or quoted errors. Reflow the prose around them. `just docs-check` compiles the Typst fences on these pages and the generated `api-reference.md`. A fence that is not a program has `<!-- docs-check: skip -->` as the last non-empty line above it. Verify by diffing every code block and link target against the previous revision.

#### Terminology

One term per concept, across every page. These choices are already applied:

| Concept | Use | Not |
|---|---|---|
| Configuration data | `configuration` | `config` |
| The published library | `package` | `framework` |
| The starter project a user copies | `template` | — |
| Filesystem location | `directory` | `folder` |
| Taking something away | `remove` | `delete` |
| What Typst puts on the page | `render` | `display` |
| Making information visible to a reader | `show` | `display` |
| Confirming a state | `make sure that` | `check`, `verify`, `confirm` |

Write `for example` and `that is` instead of `e.g.` and `i.e.` Name the items instead of writing `etc.`

---

## 5. Submitting PRs

Before pushing:

- Ensure `temp/` and generated PDFs are excluded (already covered by `.gitignore`, but double-check).
- Re-run `just link` if CI instructions include `typst compile` steps—missing links are the most common local failure mode.
- If you tweak the automation (`justfile`, `utpm` usage), explain the reasoning in the PR since other contributors rely on this workflow to bypass Typst’s package lookup restrictions.

After CI passes, a maintainer will review. Be ready to:

- Rebase / squash based on review requests.
- Provide snippets of rendered output if the diff touches styles or layouts.

## 6. Release workflow

Releases are reviewable changes, not a local one-shot command. From a fully
clean checkout of the latest `origin/main`, prepare a normal PR with:

```bash
just prepare-release 4.1.0
just verify-release
```

`prepare-release` updates only the manifest and current-version examples.
Historical imports in the migration guide stay historical. It never commits,
tags, or pushes on your behalf. Review and merge the version-bump PR normally,
then create `v4.1.0` on that exact `main` commit.

The tag workflow fails closed unless all of these agree:

- tag, manifest version, starter imports, and current documentation;
- the tag commit and an immutable commit already present on `origin/main`;
- the exact `typst.toml` package payload and its `exclude` contract;
- fresh `typst init` builds of both CV and letter, for every starter profile, on
  Typst 0.14.0 and 0.15.1;
- schema, generated docs, public snippets, visual tests, panic tests, and
  formatting.

`.github/workflows/typst-compat.yaml` repeats that fresh-init compile once a
week. It uses the Typst versions pinned in `.github/workflows/compile.yaml`,
the latest stable Typst release, and the latest prerelease when that
prerelease is newer than the latest stable. The workflow runs on that weekly
schedule and can be started manually. Pull requests and branch pushes do not
run it, so a failure is not a merge check. The run still fails. A scheduled
failure also opens one issue, or updates that issue while it stays open. The
issue names the failing Typst versions and links to the run. It does not
block pull requests. A manual run does not open an issue.

Only that verified payload is uploaded and copied into the Typst Universe
submission. The publish job creates the GitHub Release as its last step.
After publish, the release workflow deploys the documentation site from the
tag. A push to `main` does not change the site, so a documentation fix goes
live with the next release. Configure the `release` environment with
required reviewer protection and a dedicated classic `TYPST_PACKAGES_TOKEN`
limited to the `public_repo` scope. The workflow needs
that cross-repository scope both to update the maintainer fork and to open the
upstream PR. `PAT_TOKEN` remains only as a temporary compatibility fallback;
the normal repository `GITHUB_TOKEN` creates the GitHub Release.

The upstream PR description is rendered from
`.github/typst-packages-pr-body.md`. Keep that checked-in body aligned with the
[Typst Packages submission template](https://github.com/typst/packages/blob/main/.github/pull_request_template.md);
the CI contract rejects missing checklist sections or an inline replacement.

### Reproducible automation

Third-party GitHub Actions are pinned to immutable commit SHAs, with the
corresponding major version in a comment. Dependabot updates those pins weekly;
do not replace them with mutable tags in a feature PR. The Docker test image is
pinned by base-image digest, package versions, and download checksums.

Python tools have reviewed direct pins plus hash-locked transitive dependencies:

```bash
uv pip compile --universal --generate-hashes docs/web/requirements.txt --output-file docs/web/requirements.lock
uv pip compile --universal --generate-hashes scripts/requirements-checks.txt --output-file scripts/requirements-checks.lock
```

Commit each input file and its regenerated lockfile together. Dependabot covers
both Python directories as well as GitHub Actions.

The manually dispatched sponsor refresh uses two separate credentials: a
read-only `SPONSORS_TOKEN` for the Sponsors API and a repository-scoped
`AUTOMATION_PR_TOKEN` that may push only the automation branch and open its PR.
Run it only after both secrets are configured. It never writes directly to
`main`. The manual visual-ref workflow likewise refuses to run on `main`;
dispatch it from the feature branch whose refs you intend to review.

---

Thanks again for contributing! If you hit any setup hurdles, start a discussion or issue before opening a PR so we can keep these docs accurate.
