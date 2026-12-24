"""Verifier for SIMULATED PRINTING output PDFs (e.g. Microsoft Print to PDF)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .pdf_validator import parse_and_validate_page_range, validate_pdf_file


@dataclass(frozen=True)
class SimulatedOutputVerification:
    printing_mode: str  # Always "SIMULATED PRINTING"
    physical_xerox_printed: bool  # Always False
    output_path: str
    valid_pdf: bool
    actual_output_pages: int | None
    expected_selected_pages: int | None
    expected_copies: int
    expected_total_output_pages: int | None
    pages_match: bool | None
    error: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def calculate_expected_output_pages(
    source_page_count: int,
    page_range: str,
    copies: int,
) -> tuple[int | None, int | None, str | None]:
    """
    Computes expected rendered output pages for a print job.
    Note: Microsoft Print to PDF writes one PDF page per logical printed page
    (copies × selected pages); duplex physical sheet folding is NOT performed
    by a virtual PDF writer.
    """
    if copies < 1:
        return None, None, "Copies must be at least 1."

    parsed = parse_and_validate_page_range(page_range, source_page_count)
    if not parsed.valid:
        return None, None, parsed.error

    selected_count = len(parsed.pages)
    return selected_count, selected_count * copies, None


def verify_simulated_output_pdf(
    output_path: Path,
    source_page_count: int,
    page_range: str,
    copies: int,
) -> SimulatedOutputVerification:
    selected_pages, expected_total, range_error = calculate_expected_output_pages(
        source_page_count=source_page_count,
        page_range=page_range,
        copies=copies,
    )
    if range_error is not None:
        return SimulatedOutputVerification(
            printing_mode="SIMULATED PRINTING",
            physical_xerox_printed=False,
            output_path=str(output_path),
            valid_pdf=False,
            actual_output_pages=None,
            expected_selected_pages=selected_pages,
            expected_copies=copies,
            expected_total_output_pages=expected_total,
            pages_match=False,
            error=range_error,
        )

    pdf_check = validate_pdf_file(output_path)
    if not pdf_check.valid or pdf_check.page_count is None:
        return SimulatedOutputVerification(
            printing_mode="SIMULATED PRINTING",
            physical_xerox_printed=False,
            output_path=str(output_path),
            valid_pdf=False,
            actual_output_pages=None,
            expected_selected_pages=selected_pages,
            expected_copies=copies,
            expected_total_output_pages=expected_total,
            pages_match=False,
            error=pdf_check.error or "Output file is not a valid PDF.",
        )

    matches = pdf_check.page_count == expected_total
    return SimulatedOutputVerification(
        printing_mode="SIMULATED PRINTING",
        physical_xerox_printed=False,
        output_path=str(output_path),
        valid_pdf=True,
        actual_output_pages=pdf_check.page_count,
        expected_selected_pages=selected_pages,
        expected_copies=copies,
        expected_total_output_pages=expected_total,
        pages_match=matches,
        error=(
            None
            if matches
            else (
                f"Output PDF has {pdf_check.page_count} page(s), "
                f"expected {expected_total} ({selected_pages} selected × {copies} copies)."
            )
        ),
    )


def format_simulated_printer_label(printer_name: str) -> str:
    """Tags virtual printer names explicitly so Supabase records never look physical."""
    marker = "[SIMULATED PRINTING]"
    if marker in printer_name:
        return printer_name
    return f"{printer_name} {marker}"

