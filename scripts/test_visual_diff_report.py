#!/usr/bin/env python3
"""Unit tests for the visual diff report. Python stdlib and git only."""

from __future__ import annotations

import contextlib
import io
import re
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

import visual_diff_report as report


ROOT = Path(__file__).resolve().parent.parent
SIG = b"\x89PNG\r\n\x1a\n"


def main() -> None:
    test_roundtrip_and_filters()
    test_difference_matches_tytanic_geometry()
    test_failure_reuses_tytanic_bytes()
    test_reference_changes_and_renames()
    test_missing_base_keeps_failures()
    test_empty_tree_does_not_write_a_report()
    test_summary_is_appended()
    test_rejects_a_bad_revision()
    test_refuses_to_replace_tracked_trees()
    test_shipped_references_decode()
    test_max_delta_matches_manifest()


def test_max_delta_matches_manifest() -> None:
    text = (ROOT / "typst.toml").read_text(encoding="utf-8")
    match = re.search(r"(?m)^default\.max-delta = (\d+)\s*$", text)
    assert match is not None
    assert report._MAX_DELTA == int(match.group(1))


def test_roundtrip_and_filters() -> None:
    image = report.Image(2, 1, bytes((10, 20, 30, 255, 13, 20, 30, 255)))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "round.png"
        report.write_png(path, image)
        assert report.read_png(path).rgba == image.rgba

    # Filter Sub: second pixel stored as the delta from the first.
    decoded = report.read_png_bytes(_png(2, 1, 2, bytes((1, 10, 20, 30, 3, 0, 0))))
    assert decoded.rgba[:4] == bytes((10, 20, 30, 255))
    assert decoded.rgba[4:8] == bytes((13, 20, 30, 255))

    # Filter Up: stored 5 on top of 10 reconstructs 15.
    decoded = report.read_png_bytes(_png(1, 2, 2, bytes((0, 10, 0, 0, 2, 5, 0, 0))))
    assert decoded.rgba[4] == 15

    # Filter Average: predictor (0 + 10) // 2 = 5, stored 3 reconstructs 8.
    decoded = report.read_png_bytes(_png(1, 2, 2, bytes((0, 10, 0, 0, 3, 3, 0, 0))))
    assert decoded.rgba[4] == 8

    # Filter Paeth: predictor is the pixel above, so a stored 0 stays 10.
    decoded = report.read_png_bytes(_png(1, 2, 2, bytes((0, 10, 0, 0, 4, 0, 0, 0))))
    assert decoded.rgba[4] == 10

    palette = _chunk(b"PLTE", bytes((255, 0, 0, 0, 0, 255)))
    decoded = report.read_png_bytes(_png(1, 1, 3, bytes((0, 1)), palette))
    assert decoded.rgba == bytes((0, 0, 255, 255))

    decoded = report.read_png_bytes(_png(1, 1, 0, bytes((0, 40))))
    assert decoded.rgba == bytes((40, 40, 40, 255))

    decoded = report.read_png_bytes(_png(1, 1, 6, bytes((0, 1, 2, 3, 4))))
    assert decoded.rgba == bytes((1, 2, 3, 4))


def test_difference_matches_tytanic_geometry() -> None:
    white = (255, 255, 255, 255)
    red = (255, 0, 0, 255)
    base = report.Image(10, 10, bytes(white) * 100)
    change = report.Image(15, 5, bytes(red) * 75)
    diff, changes = report.difference(base, change)
    assert (diff.width, diff.height, changes) == (15, 10, 50)
    assert _pixel(diff, 0, 0) == (0, 255, 255, 255)
    assert _pixel(diff, 9, 4) == (0, 255, 255, 255)
    assert _pixel(diff, 0, 5) == white
    assert _pixel(diff, 9, 9) == white
    assert _pixel(diff, 10, 0) == red
    assert _pixel(diff, 14, 4) == red
    assert _pixel(diff, 10, 5) == (0, 0, 0, 0)
    assert _pixel(diff, 14, 9) == (0, 0, 0, 0)

    same = report.Image(2, 1, bytes((1, 2, 3, 255, 4, 5, 6, 255)))
    diff, changes = report.difference(same, same)
    assert changes == 0
    assert diff.rgba == bytes((0, 0, 0, 255, 0, 0, 0, 255))


def test_failure_reuses_tytanic_bytes() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        diff = root / "tests/components/sample/diff/1.png"
        diff.parent.mkdir(parents=True)
        original = b"tytanic-diff-bytes"
        diff.write_bytes(original)
        report.write_png(root / "tests/components/sample/ref/1.png", _solid(2, 1, (255, 255, 255, 255)))
        report.write_png(root / "tests/components/sample/out/1.png", _solid(2, 1, (255, 0, 0, 255)))
        output = root / "report"
        text = report.build_report(root, output)
        copied = output / "failures/components/sample/1/diff.png"
        assert copied.read_bytes() == original
        html = (output / "index.html").read_text(encoding="utf-8")
        assert "Difference from tytanic" in html
        assert "failures/components/sample/1/reference.png" in html
        assert "failures/components/sample/1/output.png" in html
        assert "failures/components/sample/1/diff.png" in html
        assert "`components/sample`" in text
        assert "n/a" in text

        blank = root / "tests/components/blank/diff/1.png"
        blank.parent.mkdir(parents=True)
        report.write_png(blank, _solid(2, 1, (0, 0, 0, 255)))
        within = root / "tests/components/within/diff/1.png"
        within.parent.mkdir(parents=True)
        report.write_png(within, report.Image(1, 1, bytes((1, 0, 0, 255))))
        real = root / "tests/components/real/diff/1.png"
        real.parent.mkdir(parents=True)
        report.write_png(real, _solid(1, 1, (255, 0, 0, 255)))
        real_bytes = real.read_bytes()

        junk = root / "tests/components/other/diff/1.png"
        junk.parent.mkdir(parents=True)
        junk.write_bytes(b"not a png")
        text = report.build_report(root, output)
        assert (output / "failures/components/other/1/diff.png").read_bytes() == b"not a png"
        assert not (output / "failures/components/blank").exists()
        assert not (output / "failures/components/within").exists()
        assert (output / "failures/components/real/1/diff.png").read_bytes() == real_bytes
        assert "`components/real`" in text
        assert "| 1 |" in text


def test_reference_changes_and_renames() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        _git_repo(root)
        white = _solid(2, 1, (255, 255, 255, 255))
        _write(root / "tests/components/sample/ref/1.png", white)
        _write(root / "tests/components/gone/ref/1.png", _solid(1, 1, (0, 0, 0, 255)))
        _commit(root, "base")
        changed = report.Image(2, 1, bytes((255, 255, 255, 255, 255, 0, 0, 255)))
        _write(root / "tests/components/sample/ref/1.png", changed)
        _write(root / "tests/components/sample/ref/2.png", _solid(1, 1, (0, 0, 255, 255)))
        (root / "tests/components/gone/ref/1.png").unlink()
        _run(root, "add", "-A")
        _commit(root, "head")
        output = root / "report"
        text = report.build_report(root, output, "HEAD~1")
        diff = report.read_png(output / "reference-changes/components/sample/1/diff.png")
        assert _pixel(diff, 0, 0) == (0, 0, 0, 255)
        assert _pixel(diff, 1, 0) == (0, 255, 255, 255)
        assert (output / "reference-changes/components/sample/2/head.png").is_file()
        assert not (output / "reference-changes/components/sample/2/base.png").exists()
        assert (output / "reference-changes/components/gone/1/base.png").is_file()
        assert "added" in text and "removed" in text
        assert "| 1 |" in text

        moved = root / "tests/components/moved/ref/1.png"
        moved.parent.mkdir(parents=True)
        _run(root, "mv", "tests/components/sample/ref/2.png", str(moved.relative_to(root)))
        _commit(root, "rename")
        text = report.build_report(root, output, "HEAD~1")
        assert "renamed" in text
        assert (output / "reference-changes/components/moved/1/diff.png").is_file()
        renamed = report.read_png(output / "reference-changes/components/moved/1/diff.png")
        assert renamed.rgba == bytes((0, 0, 0, 255))


def test_missing_base_keeps_failures() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        diff = root / "tests/components/sample/diff/1.png"
        diff.parent.mkdir(parents=True)
        diff.write_bytes(b"tytanic-diff-bytes")
        text = report.build_report(root, root / "report", "abcdef1")
        assert "not in this checkout" in text
        assert (root / "report/failures/components/sample/1/diff.png").read_bytes() == b"tytanic-diff-bytes"


def test_empty_tree_does_not_write_a_report() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        output = root / "report"
        text = report.build_report(root, output)
        assert not output.exists()
        assert "No tytanic difference images and no reference PNG changes." in text


def test_summary_is_appended() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        summary = Path(directory) / "summary.md"
        summary.write_text("existing\n", encoding="utf-8")
        code, output, _error = _quiet_main(
            ["--root", str(root), "--output", "report", "--summary", str(summary)]
        )
        assert code == 0
        assert "No tytanic difference images" in output
        text = summary.read_text(encoding="utf-8")
        assert text.startswith("existing\n## Visual diffs\n")


def test_rejects_a_bad_revision() -> None:
    assert report.valid_rev("HEAD~1")
    assert report.valid_rev("a" * 40)
    assert report.valid_rev("origin/main")
    assert not report.valid_rev("origin/../main")
    assert not report.valid_rev("HEAD;touch")
    code, _output, error = _quiet_main(["--base", "HEAD;touch", "--root", "."])
    assert code == 2
    assert "invalid --base" in error


def test_refuses_to_replace_tracked_trees() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        marker = root / "tests/keep.txt"
        marker.parent.mkdir(parents=True)
        marker.write_text("keep", encoding="utf-8")
        try:
            report.build_report(root, Path("tests"))
        except SystemExit as exc:
            assert "refusing" in str(exc)
        else:
            raise AssertionError("expected a refusal")
        assert marker.read_text(encoding="utf-8") == "keep"


def test_shipped_references_decode() -> None:
    """Decode one real file of each color type Typst writes into the refs."""
    paths = sorted((ROOT / "tests").glob("**/ref/*.png"))
    assert len(paths) >= 40
    chosen: dict[int, Path] = {}
    for path in paths:
        with path.open("rb") as handle:
            color = handle.read(26)[25]
        # Byte 25 is the IHDR color type. Prefer the smallest file of each type.
        if color not in chosen or path.stat().st_size < chosen[color].stat().st_size:
            chosen[color] = path
    assert {0, 2, 3} <= set(chosen)
    for path in chosen.values():
        image = report.read_png(path)
        assert image.width > 0 and image.height > 0
        assert len(image.rgba) == image.width * image.height * 4


def _png(width: int, height: int, color: int, raw: bytes, extra: bytes = b"") -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color, 0, 0, 0)
    return SIG + _chunk(b"IHDR", ihdr) + extra + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")


def _chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _pixel(image: report.Image, x: int, y: int) -> tuple[int, int, int, int]:
    i = (y * image.width + x) * 4
    return (image.rgba[i], image.rgba[i + 1], image.rgba[i + 2], image.rgba[i + 3])


def _solid(width: int, height: int, pixel: tuple[int, int, int, int]) -> report.Image:
    return report.Image(width, height, bytes(pixel) * (width * height))


def _write(path: Path, image: report.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    report.write_png(path, image)


def _git_repo(root: Path) -> None:
    _run(root, "init", "-q")
    _run(root, "config", "user.email", "visual-diff@example.invalid")
    _run(root, "config", "user.name", "visual-diff-test")
    _run(root, "config", "commit.gpgsign", "false")


def _commit(root: Path, message: str) -> None:
    _run(root, "add", "-A")
    _run(root, "commit", "-q", "-m", message)


def _quiet_main(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = report.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def _run(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


if __name__ == "__main__":
    main()
