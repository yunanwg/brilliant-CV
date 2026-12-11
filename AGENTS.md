# Project Instructions

Brilliant CV is a **Typst package** (`@preview/brilliant-cv`) for creating modular, multilingual CVs and cover letters. Published to Typst Universe.

## Before You Start

Run `just link` before any local development. This registers the local package with Typst's resolver. Without it, all imports fail.

## Commands

`just` with no argument lists every recipe. These are the ones you need:

| Command | Use it when | Notes |
|---|---|---|
| `just link` | Once, before anything else | Without it every import fails |
| `just build` | You changed `src/` or `template/` | Compiles both starter entrypoints |
| `just test-fast` | Inner loop | Native, sub-second. Panics + units only — runs **no** visual regression tests |
| `just test` | Before committing | Full suite: tytanic visual, panic smoke, query hooks, extracted-text snapshots, and PDF/UA-1 starter checks. Needs a running Docker daemon |
| `just test-update` | A layout change moved pixels or extracted text on purpose | Regenerates ref PNGs and `tests/text/snapshots/` in Docker; review both diffs before committing |
| `just fmt-check` | Before committing | typstyle gate, same image as CI |
| `just previews` | A change alters page 1 of a starter profile (en, fr, zh) | Regenerates the README previews and `thumbnail.png` in Docker; the Update preview images workflow does the same on the CI runner |
| `just docs-generate` | You changed doc-comments in `src/` | Regenerates `api-reference.md` and copies the component refs into the docs |
| `just verify` | Before opening a PR | Fast local suite: `docs-check`, `test-fast`, and the CI Python contract tests. Runs **no** visual regression tests |
| `just verify-release` | Preparing a release | Full pre-release contract |

## Critical Architecture

**`src/` is the published package. `template/` is the user-facing starter project.** They are separate concerns:
- `src/lib.typ` — Package entry point, exports `cv()` and `letter()`
- `src/cv.typ`, `src/letter.typ` — Component functions (`cv-entry`, `cv-honor`, `cv-skill*`, `cv-publication`, …)
- `template/profile_<name>/metadata.toml` — Each profile is a complete, self-contained CV configuration. v4 has no root `metadata.toml`.
- `template/profile_<name>/*.typ` — Content modules per profile (education, professional, projects, certificates, publications, skills)

Changes to `src/` affect all downstream users. To rename a parameter, keep the old name working through the aliasing approach already used in `src/lib.typ`; to retire a template option, ship a deprecation note in the same PR.

## Things You Will Get Wrong Without Reading This

### Schema migration guards panic, they don't silently fall back
`src/lib.typ:_check-v3-legacy` panics on v3-only fields (`language`, `non_latin_font`, `non_latin_name`, `[lang.*]`). The same applies to v2 inject keys (`inject_ai_prompt`, `inject_keywords`). These panics are **intentional**: the v4 design picks panic-with-migration-message over silent fallback to avoid hiding behavior changes. When one fires, migrate the offending `metadata.toml` to the replacement field the panic message names — leave the guard itself alone.

### Two documentation pages come from source files — edit the source, not the page
- `docs/web/docs/api-reference.md` ← generated from `src/` doc-comments; run `just docs-generate` after you edit them
- `docs/web/docs/configuration.md` ← includes `template/profile_en/metadata.toml` verbatim through a live `pymdownx.snippets` include (profile_en is the canonical reference), so its comments appear on the page without a regeneration step

Every other page under `docs/web/docs/` is hand-written.

### Each profile's metadata.toml is the single source of truth for that profile
All user configuration flows through `template/profile_<name>/metadata.toml`. v4 has no merging or inheritance — one profile = one complete CV configuration. When adding new config options, update the comments in `template/profile_en/metadata.toml` first (the Configuration page shows that file), then mirror to other profiles as needed.

### Starter profile content is read as facts
Users point their own agents at a fresh `typst init` folder, and those agents treat `template/profile_<name>/` as the candidate's real record — they flag or act on every contradiction. Each profile must be internally consistent: header badges, dates, locations, skill tags, bib authorship, and `template/letter.typ` must agree with the entries. Profiles are separate localized personas, so they do not have to match each other. The shared skeleton is:

| Period | Fact |
|---|---|
| 2011–2015 | BSc, Aurora State University |
| 2015–2017 | Master, Aurora State University (header `custom-degree` says Master, not PhD) |
| Summer 2016 and/or 2017 | Internship, PQR Corporation |
| 2017–2020 | Data Analyst, ABC Company |
| 2020–present | XYZ Corporation, located in the profile's header city (`profile_en`: Data Scientist 2020–2022, Director 2022–present) |

John Doe co-authors every entry in `template/assets/publications.bib`. When you edit a date or a role, check every profile that contains it.

### Typst snippets in `docs/` are compile-tested
`just docs-check` compiles every Typst fence under `docs/web/docs/`. Generated examples in `api-reference.md` compile against `minimal-metadata`. Hand-written examples compile as if they lived in `template/`: `metadata` is loaded from `profile_en/metadata.toml`, and `cv-metadata.update` installs it, so paths such as `assets/` and `profile_en/` resolve the way they do in the starter. A fence that is not a program needs `<!-- docs-check: skip -->` as the last non-empty line above it. The v3/v4 migration sample is one. Don't ship code from memory — take every public function name and parameter from the actual signature in `src/`, and match the file you check against the import the snippet uses.

### Visual tests are pixel-deterministic because they run in Docker
Refs are generated in `tests/Dockerfile` on both maintainer machines and CI, so there is no cross-OS noise to absorb. `just test-fast` skipping the visual suite is the main way a regression slips through locally. CJK regression tests use Noto Sans CJK SC (Linux baseline) instead of macOS Heiti SC — Heiti SC visual fidelity is verified manually by the maintainer with `just dev`. See `tests/README.md` for the full layout.

### `template/AGENTS.md` ships to users
It is the instruction file that users' agents read in a freshly initialized starter; it is distinct from this contributor guide. Keep it short and version-independent: rules and workflow only, with the API left to the installed package's doc-comments. Compile-test every command in it against a fresh `typst init` before you change it. `release_contract.py` lists it as a required payload file.

### `typst.toml` `exclude` globs use gitignore semantics
Typst Universe's bundler applies `[package].exclude` like `.gitignore` lines: a pattern without a slash matches at any depth. Anchor repository-only paths with a leading `/` (for example `"/AGENTS.md"`), or a same-named file under `template/` disappears from the published starter. `scripts/release_contract.py` models the same rules, and `just package-check` fails on a mismatch.

### Releases are a PR flow, not a local tag push
From a clean checkout of the latest `origin/main`: `just prepare-release <version>` updates the manifest and current-version examples only, then `just verify-release`. Review and merge that as a normal PR, and only then create the `v<version>` tag on that exact `main` commit. The tag workflow fails closed if the tag, manifest, starter imports, and documentation disagree. Full contract in [`CONTRIBUTING.md` §6](CONTRIBUTING.md).

## Public API Design

Brilliant CV deliberately balances simplicity against flexibility. Before adding a public parameter or configuration field:

- First check whether existing components, content composition, or a documented recipe can express the use case clearly.
- Add new API only for recurring needs that cannot be composed cleanly and have a stable, broadly useful meaning.
- Avoid adding a separate option for every isolated styling preference; each option becomes a compatibility and documentation commitment.
- When new API is justified, keep the surface minimal, preserve backward compatibility, document it, and add a regression test.

See [`CONTRIBUTING.md` §4.2](CONTRIBUTING.md) for the contributor-facing rationale and decision checklist.

## Answering Issues

Most user-side issues repeat: fonts, Typst syntax, an option the user did not find, or a request the package declines. Two pages hold the answers: `docs/web/docs/troubleshooting.md` (problems) and `docs/web/docs/scope.md` (what the configuration already does, and what is not planned).

- Before you draft a reply, look for the answer on those two pages, and link it.
- When an answer is not there yet, add it in the same PR or commit that closes the issue: a troubleshooting entry, or a row in `scope.md`. End a troubleshooting entry with `Related issue: [#N](…)`. This is how the FAQ keeps up with the issues.
- When the confusion comes from an error message, also make the message name the fix, with a panic fixture under `tests/panics/`.
- Draft replies for the maintainer to post. Do not post on an issue in the maintainer's name.

## Documentation Style

The hand-written pages under `docs/web/docs/` follow ASD-STE100 Simplified Technical English, with a fixed terminology table and a rule against rewriting code blocks. Read [`CONTRIBUTING.md` §4.4](CONTRIBUTING.md) before you write prose there — the terminology choices are already applied across the site, and CI does not gate them.

## Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, etc.)
- Run `just build && just test` before committing
- Don't commit PDFs (handled by `.gitignore` and pre-commit hooks)
- Tytanic ref PNGs live next to each `test.typ`; commit intentional regenerations alongside the layout change that caused them
- When fixing a reported issue, add a regression test (tytanic ref or panic shell) that reproduces the reported scenario in the same PR. Skip only when the change is docs-only or policy-only.
- Read `CONTRIBUTING.md` for the full contribution workflow

## Agent operating rules

An agent that changes this repository follows these rules.

- Only open PRs. Never merge, push to `main`, push tags, approve the `release` environment, or change repository settings.
- Never comment or review publicly on issues, discussions, or community PRs. Draft that text in the report instead.
- Every bug fix includes a regression test.
- CI must pass.
- Verify with `just build` and `just verify`, and with the CI checks.
- State in the PR when the Docker/arm64 visual suite (`just test`) was not run locally.
