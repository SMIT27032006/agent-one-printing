"""Secure multi-format document validation and local PDF conversion for Agent One.

Supported formats:
  - Direct PDF: .pdf
  - Images -> A4 PDF: .jpg, .jpeg, .png (Pillow + ReportLab)
  - Plain text -> formatted A4 PDF: .txt (ReportLab)
  - Office -> PDF via local LibreOffice headless: .doc, .docx, .ppt, .pptx, .xls, .xlsx

All conversions run inside a restricted per-job temporary working directory with
strict magic-byte checks, password/macro rejection, zip-bomb limits, no shell
execution, and automatic cleanup.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import uuid
import zipfile

from .pdf_validator import has_pdf_header, validate_pdf_file

PDF_EXTENSIONS = frozenset({".pdf"})
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
TEXT_EXTENSIONS = frozenset({".txt"})
OFFICE_LEGACY_EXTENSIONS = frozenset({".doc", ".ppt", ".xls"})
OFFICE_OOXML_EXTENSIONS = frozenset({".docx", ".pptx", ".xlsx"})
OFFICE_EXTENSIONS = OFFICE_LEGACY_EXTENSIONS | OFFICE_OOXML_EXTENSIONS
SUPPORTED_EXTENSIONS = PDF_EXTENSIONS | IMAGE_EXTENSIONS | TEXT_EXTENSIONS | OFFICE_EXTENSIONS

# Extensions whose exact page count is known reliably in the browser before conversion
EXACT_BROWSER_PAGE_COUNT_EXTENSIONS = PDF_EXTENSIONS | IMAGE_EXTENSIONS

OOXML_REQUIRED_PREFIX = {
    ".docx": "word/",
    ".pptx": "ppt/",
    ".xlsx": "xl/",
}

MAX_IMAGE_PIXELS = 40_000_000  # 40 MP bomb guard
MAX_ZIP_ENTRIES = 2_000
MAX_ZIP_UNCOMPRESSED_BYTES = 150 * 1024 * 1024  # 150 MB
DEFAULT_MAX_PAGES = 200
OFFICE_CONVERT_TIMEOUT_SECONDS = 120
DEFAULT_MIN_FREE_DISK_BYTES = 100 * 1024 * 1024  # 100 MB safety margin


def check_sufficient_disk_space(
    target_dir: Path,
    min_free_bytes: int = DEFAULT_MIN_FREE_DISK_BYTES,
) -> tuple[bool, int | None, str | None]:
    """Checks free disk space safely before downloading or converting documents."""
    probe = target_dir
    try:
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        usage = shutil.disk_usage(str(probe))
        free = int(usage.free)
        if free < min_free_bytes:
            free_mb = round(free / (1024 * 1024), 1)
            req_mb = round(min_free_bytes / (1024 * 1024), 1)
            return (
                False,
                free,
                f"Low disk space ({free_mb} MB free; at least {req_mb} MB required to safely process print jobs).",
            )
        return True, free, None
    except OSError as exc:
        return True, None, f"Could not inspect disk space: {exc}"

OLE2_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
JPEG_MAGIC = b"\xFF\xD8\xFF"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
ZIP_MAGIC = b"PK\x03\x04"

WINDOWS_LIBREOFFICE_CANDIDATES = (
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
)


@dataclass(frozen=True)
class PreparedDocumentResult:
    ok: bool
    pdf_path: Path | None
    source_extension: str
    converted: bool
    page_count: int | None
    error: str | None


def get_extension(filename: str) -> str:
    return Path(filename).suffix.lower().strip()


def is_supported_extension(ext: str) -> bool:
    return ext.lower() in SUPPORTED_EXTENSIONS


def requires_libreoffice(ext: str) -> bool:
    return ext.lower() in OFFICE_EXTENSIONS


def find_libreoffice(configured_path: str = "") -> str | None:
    """Locates soffice.exe from config, PATH, or standard Windows install folders."""
    candidates: list[str] = []
    if configured_path and configured_path.strip():
        candidates.append(configured_path.strip())

    which_soffice = shutil.which("soffice") or shutil.which("soffice.exe")
    if which_soffice:
        candidates.append(which_soffice)

    candidates.extend(WINDOWS_LIBREOFFICE_CANDIDATES)

    import os

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidates.append(
            str(Path(local_app_data) / "Programs" / "LibreOffice" / "program" / "soffice.exe")
        )

    for cand in candidates:
        p = Path(cand)
        if p.exists() and p.is_file():
            return str(p)
    return None


def _read_magic(path: Path, length: int = 1024) -> bytes:
    with path.open("rb") as handle:
        return handle.read(length)


def _validate_ooxml_zip(path: Path, ext: str) -> str | None:
    """Validates OOXML container structure, rejects password/macros/zip-bombs."""
    required_prefix = OOXML_REQUIRED_PREFIX.get(ext)
    if not required_prefix:
        return f"Unsupported Office format '{ext}'."

    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if not infos:
                return "Office document appears to be empty or corrupted."
            if len(infos) > MAX_ZIP_ENTRIES:
                return "Office document contains too many internal entries and was rejected for safety."

            total_uncompressed = 0
            has_expected_dir = False
            for info in infos:
                if info.flag_bits & 0x1:
                    return "Password-protected Office documents cannot be printed automatically."
                name_lower = info.filename.lower().replace("\\", "/")
                if name_lower.startswith("..") or "/../" in name_lower:
                    return "Office document contains unsafe file paths and was rejected."
                if name_lower.endswith("vbaproject.bin"):
                    return "Macro-enabled Office documents are blocked for security. Save without macros and retry."
                if name_lower.startswith(required_prefix):
                    has_expected_dir = True
                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    return "Office document expands beyond safe size limits and was rejected."

            if not has_expected_dir:
                return f"File does not match expected {ext.upper().lstrip('.')} document structure."
    except zipfile.BadZipFile:
        return f"File is not a valid {ext.upper().lstrip('.')} document or may be corrupted."
    except RuntimeError as exc:
        if "password" in str(exc).lower() or "encrypted" in str(exc).lower():
            return "Password-protected Office documents cannot be printed automatically."
        return f"Office document could not be inspected safely: {exc}"

    return None


def _validate_ole2_office(path: Path, ext: str) -> str | None:
    header = _read_magic(path, 16)
    if not header.startswith(OLE2_MAGIC):
        return f"File does not have a valid {ext.upper().lstrip('.')} document header."

    # Check common encryption markers without loading huge files into RAM
    try:
        with path.open("rb") as handle:
            head_chunk = handle.read(2 * 1024 * 1024)
        if (
            b"EncryptedPackage" in head_chunk
            or b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e" in head_chunk
            or b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00i\x00o\x00n\x00I\x00n\x00f\x00o" in head_chunk
        ):
            return "Password-protected Office documents cannot be printed automatically."
    except OSError:
        return "Could not read Office document for safety checks."

    return None


def _decode_safe_text(path: Path) -> tuple[str | None, str | None]:
    """Reads plain text safely, rejecting binary files disguised as .txt."""
    raw = path.read_bytes()
    if not raw:
        return None, "Text file is empty (0 bytes)."

    # Check UTF-16 BOM first before NUL check
    if raw.startswith((b"\xFF\xFE", b"\xFE\xFF")):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            return None, "Text file encoding could not be decoded cleanly."
    elif b"\x00" in raw:
        return None, "File contains binary data and is not a valid plain-text (.txt) file."
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw.decode("cp1252")
            except UnicodeDecodeError:
                return None, "Text file encoding is unsupported. Please save as UTF-8."

    if not text.strip():
        return None, "Text file contains no printable text."

    # Reject files dominated by non-printable control characters
    control_count = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\r\t\f")
    if control_count > 0 and (control_count / max(1, len(text))) > 0.02:
        return None, "File contains binary control characters and is not a valid .txt document."

    return text, None


def validate_source_file(path: Path, ext: str, max_bytes: int) -> str | None:
    """Validates existence, size, extension match, and magic bytes."""
    if not path.exists() or not path.is_file():
        return "Downloaded document file does not exist."

    size = path.stat().st_size
    if size <= 0:
        return "Document file is empty (0 bytes)."
    if size > max_bytes:
        return f"Document size ({size} bytes) exceeds maximum limit ({max_bytes} bytes)."

    if ext in PDF_EXTENSIONS:
        if not has_pdf_header(_read_magic(path, 1024)):
            return "File failed PDF header check (%PDF- signature missing)."
        return None

    if ext in IMAGE_EXTENSIONS:
        magic = _read_magic(path, 16)
        if ext in (".jpg", ".jpeg") and not magic.startswith(JPEG_MAGIC):
            return "File does not have a valid JPEG image header."
        if ext == ".png" and not magic.startswith(PNG_MAGIC):
            return "File does not have a valid PNG image header."
        try:
            from PIL import Image

            Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
            with Image.open(path) as img:
                img.verify()
        except Image.DecompressionBombError:
            return "Image resolution is too large and was rejected for safety."
        except Exception:
            return f"Image file appears corrupted or invalid ({ext.upper().lstrip('.')})."
        return None

    if ext in TEXT_EXTENSIONS:
        _text, err = _decode_safe_text(path)
        return err

    if ext in OFFICE_OOXML_EXTENSIONS:
        magic = _read_magic(path, 8)
        if not magic.startswith(ZIP_MAGIC):
            return f"File does not have a valid {ext.upper().lstrip('.')} document header."
        return _validate_ooxml_zip(path, ext)

    if ext in OFFICE_LEGACY_EXTENSIONS:
        return _validate_ole2_office(path, ext)

    return f"Unsupported file format '{ext}'."


def convert_image_to_a4_pdf(source_path: Path, output_pdf: Path) -> None:
    """Converts JPG/JPEG/PNG to a crisp A4 PDF preserving aspect ratio & EXIF orientation."""
    from PIL import Image, ImageOps
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    with Image.open(source_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            white_bg = Image.new("RGB", rgba.size, (255, 255, 255))
            white_bg.paste(rgba, mask=rgba.split()[-1])
            rgb_img = white_bg
        elif img.mode != "RGB":
            rgb_img = img.convert("RGB")
        else:
            rgb_img = img.copy()

    img_w, img_h = rgb_img.size
    if img_w <= 0 or img_h <= 0:
        raise ValueError("Image has invalid dimensions.")

    page_size = landscape(A4) if img_w > img_h else A4
    page_w, page_h = page_size
    margin = 8 * mm
    avail_w = page_w - 2 * margin
    avail_h = page_h - 2 * margin

    scale = min(avail_w / img_w, avail_h / img_h)
    draw_w = img_w * scale
    draw_h = img_h * scale
    x = (page_w - draw_w) / 2
    y = (page_h - draw_h) / 2

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_pdf), pagesize=page_size)
    pdf.drawImage(ImageReader(rgb_img), x, y, width=draw_w, height=draw_h, preserveAspectRatio=True)
    pdf.showPage()
    pdf.save()


def convert_text_to_a4_pdf(
    source_path: Path,
    output_pdf: Path,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> None:
    """Converts a validated plain-text file into a cleanly formatted A4 PDF."""
    import textwrap
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    text, err = _decode_safe_text(source_path)
    if err or text is None:
        raise ValueError(err or "Could not decode text file.")

    page_w, page_h = A4
    margin_x = 15 * mm
    margin_top = 16 * mm
    margin_bottom = 18 * mm
    font_name = "Courier"
    font_size = 9.5
    line_height = 13.5

    # Estimate max characters per line for Courier monospace font width (~0.6 * font_size)
    usable_w = page_w - 2 * margin_x
    approx_char_w = font_size * 0.6
    max_cols = max(40, int(usable_w // approx_char_w))

    lines: list[str] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").expandtabs(4)
    for raw_line in normalized.split("\n"):
        if raw_line == "":
            lines.append("")
        elif "\f" in raw_line:
            segments = raw_line.split("\f")
            for idx, seg in enumerate(segments):
                if seg:
                    lines.extend(textwrap.wrap(seg, width=max_cols, replace_whitespace=False) or [""])
                if idx < len(segments) - 1:
                    lines.append("\f")
        else:
            wrapped = textwrap.wrap(
                raw_line,
                width=max_cols,
                replace_whitespace=False,
                drop_whitespace=False,
                break_long_words=True,
            )
            lines.extend(wrapped or [""])

    usable_h = page_h - margin_top - margin_bottom
    lines_per_page = max(1, int(usable_h // line_height))

    pages: list[list[str]] = []
    current_page: list[str] = []
    for line in lines:
        if line == "\f":
            pages.append(current_page)
            current_page = []
        else:
            current_page.append(line)
            if len(current_page) >= lines_per_page:
                pages.append(current_page)
                current_page = []
        if len(pages) > max_pages:
            raise ValueError(
                f"Text document exceeds the maximum printable page limit ({max_pages} pages)."
            )
    if current_page or not pages:
        pages.append(current_page)

    if len(pages) > max_pages:
        raise ValueError(
            f"Text document exceeds the maximum printable page limit ({max_pages} pages)."
        )

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_pdf), pagesize=A4)
    total_pages = len(pages)

    for page_idx, page_lines in enumerate(pages, start=1):
        y = page_h - margin_top - font_size
        pdf.setFont(font_name, font_size)
        pdf.setFillColorRGB(0.08, 0.08, 0.08)
        for line in page_lines:
            # Replace unencodable chars safely for built-in Courier
            safe_line = line.encode("latin-1", errors="replace").decode("latin-1")
            pdf.drawString(margin_x, y, safe_line)
            y -= line_height

        pdf.setFont("Helvetica", 8)
        pdf.setFillColorRGB(0.45, 0.45, 0.45)
        pdf.drawRightString(page_w - margin_x, 9 * mm, f"Page {page_idx} of {total_pages}")
        pdf.showPage()

    pdf.save()


def convert_office_to_pdf(
    source_path: Path,
    output_pdf: Path,
    work_dir: Path,
    libreoffice_path: str = "",
    timeout_seconds: int = OFFICE_CONVERT_TIMEOUT_SECONDS,
) -> None:
    """Converts DOC/DOCX/PPT/PPTX/XLS/XLSX locally via headless LibreOffice."""
    soffice = find_libreoffice(libreoffice_path)
    if not soffice:
        raise RuntimeError(
            "Office document conversion requires LibreOffice on the printing PC, "
            "but LibreOffice (soffice.exe) was not found. Install LibreOffice and restart Agent One."
        )

    job_dir = work_dir / f"lo_{uuid.uuid4().hex[:12]}"
    profile_dir = job_dir / "profile"
    out_dir = job_dir / "out"
    profile_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        profile_uri = profile_dir.resolve().as_uri()
        cmd = [
            soffice,
            "--headless",
            "--nologo",
            "--nodefault",
            "--nofirststartwizard",
            "--norestore",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir.resolve()),
            str(source_path.resolve()),
        ]
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_seconds,
            shell=False,
            check=False,
        )
        if proc.returncode != 0:
            err_detail = (proc.stderr or proc.stdout or "").strip()
            if "password" in err_detail.lower() or "encrypt" in err_detail.lower():
                raise ValueError("Password-protected Office documents cannot be printed automatically.")
            raise RuntimeError(
                f"LibreOffice conversion failed (exit code {proc.returncode}). "
                "The document may be password-protected or corrupted."
            )

        generated = out_dir / f"{source_path.stem}.pdf"
        if not generated.exists():
            pdf_candidates = list(out_dir.glob("*.pdf"))
            if not pdf_candidates:
                raise RuntimeError(
                    "LibreOffice exited without generating a PDF. The document may be password-protected or corrupted."
                )
            generated = pdf_candidates[0]

        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(generated), str(output_pdf))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Office document conversion timed out after {timeout_seconds} seconds."
        ) from exc
    except PermissionError as exc:
        raise RuntimeError(
            "Permission denied while launching LibreOffice or writing converted output. "
            "Check Windows folder permissions and antivirus exclusions."
        ) from exc
    except OSError as exc:
        raise RuntimeError(
            f"LibreOffice could not be executed ({exc}). The installation may be broken; "
            "reinstall LibreOffice and run 'AgentOne check-converters'."
        ) from exc
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


def prepare_document_for_printing(
    source_path: Path,
    document_name: str,
    work_dir: Path,
    max_bytes: int = 25 * 1024 * 1024,
    max_pages: int = DEFAULT_MAX_PAGES,
    expected_page_count: int | None = None,
    libreoffice_path: str = "",
) -> PreparedDocumentResult:
    """
    Validates an uploaded document (by extension + actual contents) and prepares
    a printable PDF for SumatraPDF inside `work_dir`.
    """
    ext = get_extension(document_name) or get_extension(source_path.name)
    if not is_supported_extension(ext):
        return PreparedDocumentResult(
            ok=False,
            pdf_path=None,
            source_extension=ext,
            converted=False,
            page_count=None,
            error=f"Unsupported file format '{ext or 'unknown'}'.",
        )

    validation_err = validate_source_file(source_path, ext, max_bytes=max_bytes)
    if validation_err:
        return PreparedDocumentResult(
            ok=False,
            pdf_path=None,
            source_extension=ext,
            converted=False,
            page_count=None,
            error=validation_err,
        )

    # Direct PDF path — zero conversion overhead
    if ext in PDF_EXTENSIONS:
        pdf_check = validate_pdf_file(
            source_path,
            max_bytes=max_bytes,
            expected_page_count=expected_page_count,
        )
        if not pdf_check.valid or pdf_check.page_count is None:
            return PreparedDocumentResult(
                ok=False,
                pdf_path=None,
                source_extension=ext,
                converted=False,
                page_count=pdf_check.page_count,
                error=pdf_check.error or "PDF validation failed.",
            )
        if pdf_check.page_count > max_pages:
            return PreparedDocumentResult(
                ok=False,
                pdf_path=None,
                source_extension=ext,
                converted=False,
                page_count=pdf_check.page_count,
                error=f"Document has {pdf_check.page_count} pages, exceeding the limit of {max_pages} pages.",
            )
        return PreparedDocumentResult(
            ok=True,
            pdf_path=source_path,
            source_extension=ext,
            converted=False,
            page_count=pdf_check.page_count,
            error=None,
        )

    # Converted PDF target inside restricted temp working directory
    converted_pdf = work_dir / f"{source_path.stem}_converted_{uuid.uuid4().hex[:8]}.pdf"
    try:
        if ext in IMAGE_EXTENSIONS:
            convert_image_to_a4_pdf(source_path, converted_pdf)
        elif ext in TEXT_EXTENSIONS:
            convert_text_to_a4_pdf(source_path, converted_pdf, max_pages=max_pages)
        elif ext in OFFICE_EXTENSIONS:
            convert_office_to_pdf(
                source_path,
                converted_pdf,
                work_dir=work_dir,
                libreoffice_path=libreoffice_path,
            )
        else:
            return PreparedDocumentResult(
                ok=False,
                pdf_path=None,
                source_extension=ext,
                converted=False,
                page_count=None,
                error=f"Unsupported file format '{ext}'.",
            )
    except Exception as exc:
        if converted_pdf.exists():
            converted_pdf.unlink(missing_ok=True)
        return PreparedDocumentResult(
            ok=False,
            pdf_path=None,
            source_extension=ext,
            converted=False,
            page_count=None,
            error=str(exc),
        )

    enforce_count = expected_page_count if ext in EXACT_BROWSER_PAGE_COUNT_EXTENSIONS else None
    pdf_check = validate_pdf_file(
        converted_pdf,
        max_bytes=max(max_bytes, 50 * 1024 * 1024),  # converted image PDF can be slightly larger than JPEG
        expected_page_count=enforce_count,
    )
    if not pdf_check.valid or pdf_check.page_count is None:
        converted_pdf.unlink(missing_ok=True)
        return PreparedDocumentResult(
            ok=False,
            pdf_path=None,
            source_extension=ext,
            converted=False,
            page_count=pdf_check.page_count,
            error=pdf_check.error or "Converted PDF validation failed.",
        )

    if pdf_check.page_count > max_pages:
        converted_pdf.unlink(missing_ok=True)
        return PreparedDocumentResult(
            ok=False,
            pdf_path=None,
            source_extension=ext,
            converted=False,
            page_count=pdf_check.page_count,
            error=f"Converted document has {pdf_check.page_count} pages, exceeding the limit of {max_pages} pages.",
        )

    return PreparedDocumentResult(
        ok=True,
        pdf_path=converted_pdf,
        source_extension=ext,
        converted=True,
        page_count=pdf_check.page_count,
        error=None,
    )
