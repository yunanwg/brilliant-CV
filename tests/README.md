# Tests

Test suite for `brilliant-cv`, powered by [tytanic](https://github.com/typst-community/tytanic). All visual tests run inside a pinned Linux Docker image (`tests/Dockerfile`) on **both** maintainer machines and CI. Persistent fixtures use fonts verified stable across those ARM hosts. Tolerance is `max-delta=1, max-deviations=0` (perfect match required).

## Layout

```
tests/
  Dockerfile                    # Test environment (typst, tytanic, typstyle, fonts)
  docker-entrypoint.sh          # Registers /workspace as @preview/brilliant-cv:<v>
  common.typ                    # Shared fixtures (not a tytanic test)
  style-parts.typ               # Shared fixtures for the style-parts tests
  panics/                       # Shell-script smoke tests (not tytanic)
  query/                        # Shell test for the experimental layout hooks (needs --input, so not tytanic)
  text/                         # Extracted-text snapshots (pdftotext) — what ATS/LLM parsers read
  pdfua/                        # Starter CV + letter compile as PDF/UA-1 (accessibility, alt text)
    <name>/fixture.typ          # Invalid API input or legacy metadata fixture
    run.sh                      # Iterate fixtures, assert non-zero exit + stderr substring
  units/<name>/test.typ         # Tytanic compile-only — assert.eq() on pure helpers
  components/<name>/test.typ    # Tytanic persistent — micro-fixture per public function
  regression/<name>/test.typ    # Tytanic persistent — full-profile snapshots
```

Tytanic discovers tests by walking `tests/` for files literally named `test.typ`. Anything else (`common.typ`, `style-parts.typ`, `panics/*/fixture.typ`, `panics/run.sh`, `Dockerfile`) is invisible to `tt list` / `tt run`.

## Running

| Command                       | Where                  | What it does                                                    |
| ----------------------------- | ---------------------- | --------------------------------------------------------------- |
| `just test`                   | Docker (`linux/arm64`) | Full suite — tytanic visual + panic smoke + query hooks + text snapshots |
| `just test-fast`              | native (host shell)    | Panic + unit tests only (compile-only, sub-second)              |
| `just test-panics`            | native                 | Just the panic-fixture shell script                             |
| `just test-filter '<glob>'`   | Docker                 | Visual tests matching a tytanic glob, e.g. `'components/*'`     |
| `just test-update`            | Docker                 | Regenerate ref PNGs after intentional layout changes            |
| `just test-image`             | (docker build)         | Build / refresh the test image (cached after first run)         |
| `just test-shell`             | Docker (interactive)   | Drop into a shell inside the image for debugging                |
| `just fmt-check`              | Docker                 | typstyle gate (matches CI version pin exactly)                  |
| `just schema-check`           | native (`uv`)          | Strict schema, all profiles, and positive/negative contracts    |

The first `just test` invocation builds the Docker image (~3 min — typst + tytanic + typstyle + fonts). Subsequent runs use the cached image (~2 s container startup overhead).

### Why Docker?

macOS and Linux render text with different antialiasing engines (CoreText vs freetype/harfbuzz). Without containerization, you have two bad options:

1. **Loose tolerance** to absorb cross-OS noise (we tried this — see git log, max-delta=50 was needed). 25× looser than ideal, hides real regressions.
2. **Per-OS refs** with `ref/`, `ref-macos/`, `ref-linux/` — tytanic doesn't natively support multiple ref dirs, requires hacky path swapping.

Docker gives **one pinned toolchain**. CPU-specific rasterization can still differ between Apple Silicon and GitHub-hosted ARM runners, so persistent snapshots use Source Sans 3 for Latin text. Production profiles still default to Roboto; its visual fidelity is checked manually with `just dev`. Together this keeps `max-delta=1, max-deviations=0` meaningful without changing user-facing font defaults.

## CJK profile tests

`profile_zh` ships with `Heiti SC` (macOS-default, not freely redistributable). The Linux Docker image installs `fonts-noto-cjk` instead, and the test fixtures (`regression/cv-zh/test.typ`, `regression/letter-zh/test.typ`) override `[layout.fonts]` to use Noto Sans CJK SC. The tests verify "mixed-script profile renders without errors and the layout is stable" — they do not verify "Heiti SC visually matches" (that's a font-choice concern, checked by the maintainer manually with `just dev`).

## Panic-contract tests are not tytanic tests

Tytanic has no `expect-panic` annotation — a panicking test is reported as failed. Public API validation and schema-migration panic fixtures live in `tests/panics/<name>/fixture.typ` and are exercised by `tests/panics/run.sh`:

1. Runs `typst compile --root . <fixture>`
2. Asserts compile fails (non-zero exit)
3. Asserts stderr contains the expected v4 migration substring

The expected substring is encoded in each fixture's first-line comment as `// expected: <substring>`. Panic tests run native (not in Docker) because they only exercise typst error messages — no rendering involved, OS-independent.

## Machine guards (`tests/guards.sh`)

A few cross-cutting invariants are cheap to check mechanically and easy to lose track of as prose. `tests/guards.sh` (bash + python3 stdlib only — no typst, no tytanic, no Docker) checks:

- **Determinism** — fails if `datetime.today` appears in any `tests/**/test.typ` or `tests/**/fixture.typ` (see "Things that flap pixel diffs" below; comments merely *mentioning* the pattern, e.g. explaining why a fixture pins `date:`, don't count).
- **Profile parity** — fails if any `template/profile_*/metadata.toml` key path doesn't also exist in `profile_en`, the canonical, docs-driving profile (see AGENTS.md), unless it's in the script's small explicit allowlist of legitimate per-locale keys (e.g. `profile_zh`'s real `personal.display_name` vs. `profile_en`'s commented-out example of the same key).
- **Starter persona** — fails if an entry in `template/assets/publications.bib` does not list "Doe, John" as an author (see "Starter profile content is read as facts" in AGENTS.md).
- **Thumbnail** — fails if `thumbnail.png` is not byte-identical to `docs/previews/cv-en.png`, or breaks the Typst Universe rules (longer edge ≥ 1080 px, ≤ 3 MiB). `just previews` regenerates both.

`just test`, `just test-fast`, and CI all run `bash tests/guards.sh` after the tytanic/panic suites. `just verify` runs `just test-fast`, so it runs the same script. It needs bash, python3, and git, and no typst, tytanic, or Docker, so it's the cheapest thing to run first when chasing a failure. The script runs `python3 scripts/test_visual_diff_report.py` and `python3 scripts/test_awesome_colors.py`; either failure fails the script, and so the pull request.

A guard that parses `.typ`, `.toml`, or nested syntax lives in Python under `scripts/`, with a positive case and a negative case (a drifted or mutated input). `tests/guards.sh` stays for simple file and command checks, and calls those Python tests so every pull request runs them.

## Visual diffs in CI

The Test workflow writes a review report in two cases:

- tytanic saved difference images under `tests/<id>/diff/` because a visual test failed
- a pull request changes a `tests/**/ref/*.png` file, including when the tests pass

The job summary lists each page. The `visual-diffs` artifact contains `index.html`, with the two pages and the difference side by side. Failure rows copy tytanic's PNGs unchanged. `tt run` also writes a difference image for a page that matched; a blank one (nothing past `max-delta`) is left out. Reference rows use the same absolute-difference blend tytanic uses: unchanged pixels are black, and a size mismatch is aligned to the top left. The report does not fail the job. On a clean run the summary says there is nothing to review, and no artifact is uploaded. The raw `tytanic-diffs` artifact is still uploaded when the job fails.

## Adding a test

1. Pick the category — `units` (pure helpers), `components` (one public function), `regression` (full profile), `panics` (schema migration).
2. Visual test? `just test-shell` then inside the container `tt new <category>/<name> --persistent --no-template`. Compile-only? `tt new <category>/<name> --compile-only`.
3. Edit `test.typ`. Use `#import "/src/lib.typ": ...` (root-relative) and `#import "/tests/common.typ": minimal-metadata` for fixtures.
4. For visual regressions, `just test-update` to generate `ref/*.png`. Inspect manually — if it matches expectation, commit.
5. Run `just test` once before pushing.

## Things that flap pixel diffs

- **`datetime.today()`** — never in test fixtures. The `letter()` `date:` arg defaults to today's date; tests must override (`date: "2026-01-01"`).
- **Profile photo `assets/avatar.png`** — bytes change → rasterization changes → diff flips without layout changes. Component + regression tests omit `profile-photo:`.
- **Roboto Bold in persistent refs** — it rasterizes differently on Apple and GitHub-hosted ARM CPUs even in the same container. Use Source Sans 3 in snapshots; verify the production Roboto default manually with `just dev`.
- **Dockerfile changes** — bumping a font / binary version changes rendering. Always regenerate refs (`just test-update`) in the same commit.

## Native-only inner loop

If you have `tytanic` and `typstyle` installed natively (`cargo install tytanic --version "^0.4.1"` + `brew install typstyle`), `just test-fast` exercises the OS-independent subset (panics + units + guards) at sub-second speed — useful while iterating. Visual tests still need Docker.

x86_64 contributors: visual refs can only be regenerated or verified on arm64 (see "Why Docker?" above), so there's no local equivalent of `just test` for you. Run `just test-fast` locally for the fast, OS-independent feedback loop, and let CI verify visuals on its arm64 runner.
