"""PDF integrity, page-count, and page-range validation before printing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class PdfValidationResult:
    valid: bool
    page_count: int | None
    error: str | None


@dataclass(frozen=True)
class PageRangeResult:
    valid: bool
    normalized: str
    pages: list[int]
    error: str | None


def has_pdf_header(file_bytes: bytes) -> bool:
    search_window = file_bytes[:1024]
    return b"%PDF-" in search_window


def validate_pdf_file(
    pdf_path: Path,
    max_bytes: int = 25 * 1024 * 1024,
    expected_page_count: int | None = None,
) -> PdfValidationResult:
    if not pdf_path.exists():
        return PdfValidationResult(False, None, "Downloaded PDF file does not exist.")

    size = pdf_path.stat().st_size
    if size <= 0:
        return PdfValidationResult(False, None, "Downloaded PDF file is empty (0 bytes).")
    if size > max_bytes:
        return PdfValidationResult(
            False,
            None,
            f"Downloaded PDF size ({size} bytes) exceeds maximum limit ({max_bytes} bytes).",
        )

    with pdf_path.open("rb") as handle:
        header = handle.read(1024)
    if not has_pdf_header(header):
        return PdfValidationResult(
            False,
            None,
            "File failed PDF header check (%PDF- signature missing).",
        )

    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            return PdfValidationResult(
                False,
                None,
                "PDF is password-protected and cannot be printed automatically.",
            )
        page_count = len(reader.pages)
    except Exception as exc:
        return PdfValidationResult(
            False,
            None,
            f"PDF could not be parsed cleanly: {exc}",
        )

    if page_count < 1:
        return PdfValidationResult(False, None, "PDF contains zero printable pages.")

    if expected_page_count is not None and page_count != expected_page_count:
        return PdfValidationResult(
            False,
            page_count,
            (
                f"PDF page count mismatch: order specifies {expected_page_count}, "
                f"but downloaded PDF has {page_count}."
            ),
        )

    return PdfValidationResult(True, page_count, None)


def parse_and_validate_page_range(page_range: str, total_pages: int) -> PageRangeResult:
    raw = page_range.strip()
    if not raw or raw.lower().startswith("all"):
        pages = list(range(1, total_pages + 1))
        return PageRangeResult(True, f"1-{total_pages}", pages, None)

    page_set: set[int] = set()
    for raw_part in raw.split(","):
        part = raw_part.strip()
        if not part:
            return PageRangeResult(False, "", [], f"Malformed page range: '{page_range}'.")

        single_match = re.fullmatch(r"(\d+)", part)
        range_match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)

        if single_match:
            p = int(single_match.group(1))
            if p < 1 or p > total_pages:
                return PageRangeResult(
                    False,
                    "",
                    [],
                    f"Page {p} is outside document bounds (1-{total_pages}).",
                )
            page_set.add(p)
        elif range_match:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            if start < 1 or start > end or end > total_pages:
                return PageRangeResult(
                    False,
                    "",
                    [],
                    f"Range '{part}' is invalid for {total_pages}-page document.",
                )
            page_set.update(range(start, end + 1))
        else:
            return PageRangeResult(
                False,
                "",
                [],
                f"Unrecognized page range token '{part}'.",
            )

    sorted_pages = sorted(page_set)
    parts: list[str] = []
    start = end = sorted_pages[0]
    for page in sorted_pages[1:]:
        if page == end + 1:
            end = page
        else:
            parts.append(str(start) if start == end else f"{start}-{end}")
            start = end = page
    parts.append(str(start) if start == end else f"{start}-{end}")
    return PageRangeResult(True, ",".join(parts), sorted_pages, None)

