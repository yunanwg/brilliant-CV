#!/usr/bin/env python3
"""Build a review page for tytanic visual diffs and reference PNG updates.

Tytanic exports ``tests/<id>/diff/<page>.png`` for every persistent test.
A passing page is blank (channel values of at most 1, the package's
``max-delta``). Only a page with a stronger difference is listed, and that
PNG is copied unchanged. A pull request that updates
``tests/**/ref/*.png`` can still pass, so those pages are differenced here
with the same absolute-difference blend tytanic uses (unchanged pixels are
black; a size mismatch is aligned to the top left).

The script exits 0 when there is nothing to show. It does not decide whether
the tests passed.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_REF_PNG = re.compile(r"^tests(?:/[^/]+)+/ref/([^/]+)\.png$")
_REV = re.compile(r"^(?:[0-9a-fA-F]{7,64}|HEAD(?:~\d+)?|origin/[A-Za-z0-9._/-]+)$")
_PAGE = re.compile(r"[A-Za-z0-9._-]+")
_MAX_PIXELS = 40_000_000
# typst.toml default.max-delta: a channel distance of 1 is not a failure.
_MAX_DELTA = 1


class PngError(ValueError):
    """A PNG this report can show but not decode."""


@dataclass(frozen=True)
class Image:
    width: int
    height: int
    rgba: bytes


@dataclass(frozen=True)
class Page:
    test_id: str
    page: str
    note: str
    left_caption: str
    right_caption: str
    reference_rel: str | None
    output_rel: str | None
    diff_rel: str | None
    diff_caption: str
    overlap_changes: int | None
    reference_size: tuple[int, int] | None
    output_size: tuple[int, int] | None


@dataclass(frozen=True)
class Report:
    warning: str
    failures: tuple[Page, ...]
    references: tuple[Page, ...]


def valid_rev(rev: str) -> bool:
    return bool(_REV.fullmatch(rev)) and ".." not in rev


def read_png_bytes(data: bytes) -> Image:
    """Decode an 8-bit grayscale, RGB, palette, or RGBA PNG."""
    if not data.startswith(_PNG_SIG):
        raise PngError("not a PNG")
    pos = 8
    width = height = color = inter = None
    palette: list[tuple[int, int, int]] = []
    idat = bytearray()
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        start = pos + 8
        end = start + length
        if end + 4 > len(data):
            raise PngError("truncated PNG")
        payload = data[start:end]
        expected = zlib.crc32(tag + payload) & 0xFFFFFFFF
        actual = struct.unpack(">I", data[end : end + 4])[0]
        if expected != actual:
            raise PngError("bad PNG checksum")
        pos = end + 4
        if tag == b"IHDR":
            if len(payload) != 13:
                raise PngError("bad IHDR")
            width, height, bit, color, comp, filt, inter = struct.unpack(">IIBBBBB", payload)
            if bit != 8 or comp != 0 or filt != 0 or inter != 0:
                raise PngError("unsupported PNG encoding")
            if color not in (0, 2, 3, 4, 6):
                raise PngError("unsupported PNG color type")
        elif tag == b"PLTE":
            if len(payload) % 3 != 0 or not payload:
                raise PngError("bad palette")
            palette = [
                (payload[i], payload[i + 1], payload[i + 2]) for i in range(0, len(payload), 3)
            ]
        elif tag == b"IDAT":
            idat.extend(payload)
        elif tag == b"IEND":
            break
    if width is None or height is None or color is None or not idat:
        raise PngError("incomplete PNG")
    if width < 1 or height < 1 or width * height > _MAX_PIXELS:
        raise PngError("unsupported PNG size")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    if color == 3 and not palette:
        raise PngError("palette PNG has no palette")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise PngError("bad image data") from exc
    stride = width * channels
    if len(raw) != height * (stride + 1):
        raise PngError("bad image data length")
    rows: list[bytes] = []
    prev = bytearray(stride)
    for y in range(height):
        offset = y * (stride + 1)
        filter_type = raw[offset]
        row = bytearray(raw[offset + 1 : offset + 1 + stride])
        if filter_type == 1:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                row[i] = (row[i] + left) & 255
        elif filter_type == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif filter_type == 3:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                row[i] = (row[i] + ((left + prev[i]) // 2)) & 255
        elif filter_type == 4:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                up = prev[i]
                up_left = prev[i - channels] if i >= channels else 0
                row[i] = (row[i] + _paeth(left, up, up_left)) & 255
        elif filter_type != 0:
            raise PngError(f"bad PNG filter {filter_type}")
        prev = row
        rows.append(bytes(row))
    rgba = bytearray(width * height * 4)
    index = 0
    for row in rows:
        if color == 0:
            for value in row:
                rgba[index : index + 4] = bytes((value, value, value, 255))
                index += 4
        elif color == 2:
            for i in range(0, stride, 3):
                rgba[index : index + 4] = bytes((row[i], row[i + 1], row[i + 2], 255))
                index += 4
        elif color == 3:
            for entry in row:
                if entry >= len(palette):
                    raise PngError("palette index out of range")
                red, green, blue = palette[entry]
                rgba[index : index + 4] = bytes((red, green, blue, 255))
                index += 4
        elif color == 4:
            for i in range(0, stride, 2):
                rgba[index : index + 4] = bytes((row[i], row[i], row[i], row[i + 1]))
                index += 4
        else:
            rgba[index : index + len(row)] = row
            index += len(row)
    return Image(width, height, bytes(rgba))


def read_png(path: Path) -> Image:
    return read_png_bytes(path.read_bytes())


def write_png(path: Path, image: Image) -> None:
    """Write an 8-bit RGB PNG, or RGBA when any pixel is not opaque."""
    opaque = all(image.rgba[i + 3] == 255 for i in range(0, len(image.rgba), 4))
    if opaque:
        raw = bytearray()
        for y in range(image.height):
            raw.append(0)
            start = y * image.width * 4
            for x in range(image.width):
                i = start + x * 4
                raw.extend(image.rgba[i : i + 3])
        color = 2
    else:
        raw = bytearray()
        for y in range(image.height):
            raw.append(0)
            start = y * image.width * 4
            raw.extend(image.rgba[start : start + image.width * 4])
        color = 6
    ihdr = struct.pack(">IIBBBBB", image.width, image.height, 8, color, 0, 0, 0)
    png = _PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw)))
    png += _chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def difference(base: Image, change: Image) -> tuple[Image, int]:
    """Absolute per-channel difference, top-left aligned, matching tytanic.

    Overlapping opaque pixels use alpha 255. A pixel that exists on only one
    page is copied. The corner that exists on neither page is transparent.
    The count covers the overlap only.
    """
    width = max(base.width, change.width)
    height = max(base.height, change.height)
    out = bytearray(width * height * 4)
    changes = 0
    for y in range(height):
        for x in range(width):
            b = _at(base, x, y)
            c = _at(change, x, y)
            i = (y * width + x) * 4
            if b is not None and c is not None:
                red, green, blue = abs(b[0] - c[0]), abs(b[1] - c[1]), abs(b[2] - c[2])
                alpha = 255 if b[3] == 255 and c[3] == 255 else abs(b[3] - c[3])
                if red or green or blue or b[3] != c[3]:
                    changes += 1
                px = (red, green, blue, alpha)
            elif b is not None:
                px = b
            elif c is not None:
                px = c
            else:
                px = (0, 0, 0, 0)
            out[i : i + 4] = bytes(px)
    return Image(width, height, bytes(out)), changes


def build_report(root: Path, output: Path, base: str = "") -> str:
    """Write the HTML report when there is something to show, and return the summary."""
    root = root.resolve()
    destination = _prepare_output(root, output)
    warning = ""
    references: list[Page] = []
    if base:
        if not _commit_exists(root, base):
            warning = (
                "Reference PNG changes were not compared: "
                f"the base commit `{base}` is not in this checkout."
            )
        else:
            references = _reference_pages(root, destination, base)
    failures = _failure_pages(root, destination)
    report = Report(warning, tuple(failures), tuple(references))
    if failures or references:
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "index.html").write_text(render_html(report), encoding="utf-8")
    return render_summary(report)


def render_summary(report: Report) -> str:
    lines = ["## Visual diffs", ""]
    if report.warning:
        lines.extend((report.warning, ""))
    if not report.failures and not report.references:
        lines.append("No tytanic difference images and no reference PNG changes.")
        return "\n".join(lines) + "\n"
    lines.append(
        "Open `index.html` in the **visual-diffs** artifact. "
        "Each row shows the two pages and the difference. "
        "Unchanged pixels are black. "
        "A size mismatch is aligned to the top left, the same way tytanic draws it. "
        "Failure differences are the PNGs tytanic wrote."
    )
    if report.failures:
        lines.extend(("", "### Tytanic failures", ""))
        lines.extend(_table(report.failures, "Reference", "Output"))
    if report.references:
        lines.extend(("", "### Reference PNGs changed", ""))
        lines.extend(_table(report.references, "Base", "Head"))
    return "\n".join(lines) + "\n"


def render_html(report: Report) -> str:
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>Visual diffs</title>",
        "<style>",
        "body { font: 15px/1.45 system-ui, sans-serif; margin: 24px; color: #1a1a1a; }",
        "h1 { font-size: 1.4rem; } h2 { font-size: 1.05rem; margin-bottom: 8px; }",
        ".row { display: flex; gap: 16px; overflow-x: auto; align-items: flex-start; }",
        "figure { margin: 0 0 28px; }",
        "img { max-width: min(100%, 520px); height: auto; background: #f6f6f6; border: 1px solid #ccc; }",
        "figure.diff img { background: #111; }",
        "figcaption { font-size: 13px; margin-top: 4px; }",
        ".warn { background: #fff6d8; padding: 8px 12px; }",
        "</style>",
        "</head>",
        "<body>",
        "<h1>Visual diffs</h1>",
        "<p>Unchanged pixels are black. A colored pixel is the per-channel distance "
        "between the two images. A size mismatch is aligned to the top left. "
        "Failure rows use the difference image tytanic wrote.</p>",
    ]
    if report.warning:
        parts.append(f'<p class="warn">{html.escape(report.warning)}</p>')
    if report.failures:
        parts.append("<h2>Tytanic failures</h2>")
        parts.extend(_html_page(page) for page in report.failures)
    if report.references:
        parts.append("<h2>Reference PNGs changed</h2>")
        parts.extend(_html_page(page) for page in report.references)
    parts.extend(("</body>", "</html>", ""))
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=Path("visual-diff-report"))
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--base", default="")
    args = parser.parse_args(argv)
    if args.base and not valid_rev(args.base):
        print(f"invalid --base revision: {args.base}", file=sys.stderr)
        return 2
    text = build_report(args.root, args.output, args.base)
    print(text, end="")
    if args.summary is not None:
        _append_summary(args.summary, text)
    return 0


def _paeth(left: int, up: int, up_left: int) -> int:
    estimate = left + up - up_left
    left_distance = abs(estimate - left)
    up_distance = abs(estimate - up)
    up_left_distance = abs(estimate - up_left)
    if left_distance <= up_distance and left_distance <= up_left_distance:
        return left
    if up_distance <= up_left_distance:
        return up
    return up_left


def _chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _at(image: Image, x: int, y: int) -> tuple[int, int, int, int] | None:
    if x >= image.width or y >= image.height:
        return None
    i = (y * image.width + x) * 4
    return (image.rgba[i], image.rgba[i + 1], image.rgba[i + 2], image.rgba[i + 3])


def _prepare_output(root: Path, output: Path) -> Path:
    destination = output if output.is_absolute() else root / output
    destination = destination.resolve()
    if destination == root or root not in destination.parents:
        raise SystemExit(f"refusing to write outside the repository: {destination}")
    protected = {"tests", "src", "template", "scripts", "docs", ".git", ".github"}
    if destination.relative_to(root).parts[0] in protected:
        raise SystemExit(f"refusing to write inside the repository tree: {destination}")
    if destination.exists():
        shutil.rmtree(destination)
    return destination


def _git(root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(["git", *args], cwd=root, capture_output=True, env=env)


def _commit_exists(root: Path, rev: str) -> bool:
    return _git(root, ["cat-file", "-e", f"{rev}^{{commit}}"]).returncode == 0


def _git_bytes(root: Path, rev: str, path: str) -> bytes | None:
    result = _git(root, ["show", f"{rev}:{path}"])
    if result.returncode != 0:
        return None
    return result.stdout


def _split_ref(path: str) -> tuple[str, str] | None:
    match = _REF_PNG.fullmatch(path)
    if match is None or ":" in path or "\\" in path:
        return None
    page = match.group(1)
    if not _PAGE.fullmatch(page) or page in (".", ".."):
        return None
    test_id = path[len("tests/") : -len(f"/ref/{page}.png")]
    if not test_id or any(part in ("", ".", "..") for part in test_id.split("/")):
        return None
    return test_id, page


def _failure_pages(root: Path, output: Path) -> list[Page]:
    pages: list[Page] = []
    tests = root / "tests"
    if not tests.is_dir():
        return pages
    for diff in sorted(tests.glob("**/diff/*.png")):
        test_dir = diff.parent.parent
        try:
            test_id = test_dir.relative_to(tests).as_posix()
        except ValueError:
            continue
        page_name = diff.stem
        if not test_id or any(part in ("", ".", "..") for part in test_id.split("/")):
            continue
        if not _PAGE.fullmatch(page_name):
            continue
        out = test_dir / "out" / diff.name
        ref = test_dir / "ref" / diff.name
        diff_bytes = diff.read_bytes()
        diff_image = _try_read_bytes(diff_bytes)
        # A decoded blank image is a pass. An unreadable image is kept so a
        # real failure is not dropped on the floor.
        if diff_image is not None and _highlighted_pixels(diff_image) == 0:
            continue
        folder = Path("failures") / test_id / page_name
        diff_rel = _copy_into(output, folder / "diff.png", diff_bytes)
        out_rel = _copy_into(output, folder / "output.png", out.read_bytes()) if out.is_file() else None
        ref_rel = _copy_into(output, folder / "reference.png", ref.read_bytes()) if ref.is_file() else None
        ref_image = _try_read(ref) if ref.is_file() else None
        out_image = _try_read(out) if out.is_file() else None
        changes = None if diff_image is None else _highlighted_pixels(diff_image)
        ref_size = (ref_image.width, ref_image.height) if ref_image else None
        out_size = (out_image.width, out_image.height) if out_image else None
        pages.append(
            Page(
                test_id,
                page_name,
                _size_note(ref_size, out_size),
                "Reference",
                "Output",
                ref_rel,
                out_rel,
                diff_rel,
                "Difference from tytanic",
                changes,
                ref_size,
                out_size,
            )
        )
    pages.sort(key=_page_sort)
    return pages


def _reference_pages(root: Path, output: Path, base: str) -> list[Page]:
    result = _git(root, ["diff", "-z", "--name-status", "--find-renames", base, "HEAD", "--", "tests"])
    if result.returncode != 0:
        return []
    pages: list[Page] = []
    for status, path, old in _parse_name_status(result.stdout):
        if status.startswith(("R", "C")):
            pages.extend(_rename_page(root, output, base, status, path, old))
            continue
        current = _split_ref(path)
        if current is None or status not in ("A", "D", "M", "T"):
            continue
        kind = {"A": "added", "D": "removed"}.get(status, "modified")
        pages.append(_reference_page(root, output, base, current[0], current[1], path, path, kind))
    pages = [page for page in pages if page.reference_rel or page.output_rel or page.diff_rel]
    pages.sort(key=_page_sort)
    return pages


def _rename_page(
    root: Path, output: Path, base: str, status: str, path: str, old: str | None
) -> list[Page]:
    new_ref = _split_ref(path)
    old_ref = _split_ref(old) if old else None
    if new_ref and old_ref and old is not None:
        note = "renamed" if not status.startswith("C") else "copied"
        return [_reference_page(root, output, base, new_ref[0], new_ref[1], old, path, note)]
    if new_ref:
        return [_reference_page(root, output, base, new_ref[0], new_ref[1], path, path, "added")]
    if old_ref and old is not None:
        return [_reference_page(root, output, base, old_ref[0], old_ref[1], old, old, "removed")]
    return []


def _reference_page(
    root: Path,
    output: Path,
    base: str,
    test_id: str,
    page_name: str,
    base_path: str,
    head_path: str,
    kind: str,
) -> Page:
    base_bytes = None if kind == "added" else _git_bytes(root, base, base_path)
    head_bytes = None if kind == "removed" else _git_bytes(root, "HEAD", head_path)
    folder = Path("reference-changes") / test_id / page_name
    ref_rel = _copy_into(output, folder / "base.png", base_bytes) if base_bytes is not None else None
    out_rel = _copy_into(output, folder / "head.png", head_bytes) if head_bytes is not None else None
    base_image = _try_read_bytes(base_bytes)
    head_image = _try_read_bytes(head_bytes)
    ref_size = (base_image.width, base_image.height) if base_image else None
    out_size = (head_image.width, head_image.height) if head_image else None
    changes = None
    diff_rel = None
    if base_image is not None and head_image is not None:
        diff, changes = difference(base_image, head_image)
        diff_path = output / folder / "diff.png"
        write_png(diff_path, diff)
        diff_rel = diff_path.relative_to(output).as_posix()
    note = _join_note(kind, _size_note(ref_size, out_size))
    return Page(
        test_id,
        page_name,
        note,
        "Base",
        "Head",
        ref_rel,
        out_rel,
        diff_rel,
        "Difference",
        changes,
        ref_size,
        out_size,
    )


def _highlighted_pixels(image: Image) -> int:
    """Pixels tytanic would count: a channel farther apart than max-delta."""
    count = 0
    rgba = image.rgba
    for index in range(0, len(rgba), 4):
        if rgba[index] > _MAX_DELTA or rgba[index + 1] > _MAX_DELTA or rgba[index + 2] > _MAX_DELTA:
            count += 1
    return count


def _copy_into(output: Path, relative: Path, data: bytes) -> str:
    destination = output / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return relative.as_posix()


def _try_read(path: Path) -> Image | None:
    try:
        return read_png(path)
    except PngError:
        return None


def _try_read_bytes(data: bytes | None) -> Image | None:
    if data is None:
        return None
    try:
        return read_png_bytes(data)
    except PngError:
        return None


def _parse_name_status(blob: bytes) -> list[tuple[str, str, str | None]]:
    if not blob:
        return []
    parts = blob.split(b"\0")
    if parts and parts[-1] == b"":
        parts.pop()
    records: list[tuple[str, str, str | None]] = []
    index = 0
    while index < len(parts):
        status = parts[index].decode()
        index += 1
        if status.startswith(("R", "C")):
            if index + 1 >= len(parts):
                break
            old = parts[index].decode()
            new = parts[index + 1].decode()
            index += 2
            records.append((status, new, old))
            continue
        if index >= len(parts):
            break
        records.append((status, parts[index].decode(), None))
        index += 1
    return records


def _size_note(reference: tuple[int, int] | None, output: tuple[int, int] | None) -> str:
    if reference and output and reference != output:
        return "size changed"
    return ""


def _join_note(*parts: str) -> str:
    return ", ".join(part for part in parts if part)


def _page_sort(page: Page) -> tuple[str, int, str]:
    number = int(page.page) if page.page.isdigit() else 10**9
    return (page.test_id, number, page.page)


def _table(pages: tuple[Page, ...] | list[Page], left: str, right: str) -> list[str]:
    header = (
        f"| Test | Page | Change | Pixels changed in the overlap | {left} | {right} |",
        "| --- | --- | --- | --- | --- | --- |",
    )
    rows = []
    for page in pages:
        rows.append(
            "| "
            + " | ".join(
                (
                    f"`{_cell(page.test_id)}`",
                    f"`{_cell(page.page)}`",
                    _cell(page.note) or "—",
                    "n/a" if page.overlap_changes is None else str(page.overlap_changes),
                    _size_text(page.reference_size),
                    _size_text(page.output_size),
                )
            )
            + " |"
        )
    return [*header, *rows]


def _html_page(page: Page) -> str:
    title = html.escape(f"{page.test_id} page {page.page}")
    note = f" ({html.escape(page.note)})" if page.note else ""
    figures = []
    for rel, caption, css in (
        (page.reference_rel, page.left_caption, ""),
        (page.output_rel, page.right_caption, ""),
        (page.diff_rel, page.diff_caption, " diff"),
    ):
        if rel is None:
            continue
        figures.append(
            f'<figure class="{css.strip()}">'
            f'<img alt="{html.escape(caption)}" src="{html.escape(rel, quote=True)}">'
            f"<figcaption>{html.escape(caption)}</figcaption></figure>"
        )
    pixels = "n/a" if page.overlap_changes is None else str(page.overlap_changes)
    meta = (
        f"<p>{html.escape(_size_text(page.reference_size))} → "
        f"{html.escape(_size_text(page.output_size))}. "
        f"Pixels changed in the overlap: {pixels}.</p>"
    )
    return f"<section><h2>{title}{note}</h2>{meta}<div class=\"row\">{''.join(figures)}</div></section>"


def _size_text(size: tuple[int, int] | None) -> str:
    if size is None:
        return "n/a"
    return f"{size[0]}×{size[1]}"


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _append_summary(path: Path, text: str) -> None:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(existing + prefix + text, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
