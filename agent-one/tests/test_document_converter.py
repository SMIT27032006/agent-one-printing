"""Unit & integration tests for Agent One multi-format document validation & conversion."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from pypdf import PdfReader, PdfWriter

from agent_one.document_converter import (
    OLE2_MAGIC,
    prepare_document_for_printing,
)


def _create_minimal_pdf(path: Path, pages: int = 2) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with path.open("wb") as handle:
        writer.write(handle)


def _create_jpeg(path: Path, size: tuple[int, int]) -> None:
    from PIL import Image

    img = Image.new("RGB", size, color=(20, 160, 120))
    img.save(path, format="JPEG", quality=92)


def _create_png_with_alpha(path: Path, size: tuple[int, int]) -> None:
    from PIL import Image

    img = Image.new("RGBA", size, color=(16, 185, 129, 128))
    img.save(path, format="PNG")


def _create_ooxml(path: Path, inner_dir: str, macro: bool = False) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr(f"{inner_dir}document.xml", "<doc/>")
        if macro:
            zf.writestr(f"{inner_dir}vbaProject.bin", b"macro-payload")


class DocumentConverterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.work_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_pdf_direct_passthrough(self) -> None:
        src = self.work_dir / "notes.pdf"
        _create_minimal_pdf(src, pages=3)
        res = prepare_document_for_printing(
            source_path=src,
            document_name="notes.pdf",
            work_dir=self.work_dir,
            expected_page_count=3,
        )
        self.assertTrue(res.ok, res.error)
        self.assertFalse(res.converted)
        self.assertEqual(res.page_count, 3)
        self.assertEqual(res.pdf_path, src)

    def test_pdf_rejects_corrupted_header(self) -> None:
        src = self.work_dir / "fake.pdf"
        src.write_bytes(b"NOT_A_PDF_FILE")
        res = prepare_document_for_printing(src, "fake.pdf", self.work_dir)
        self.assertFalse(res.ok)
        self.assertIn("header", (res.error or "").lower())

    def test_jpg_and_jpeg_portrait_and_landscape_a4(self) -> None:
        for ext, dims, expect_landscape in (
            (".jpg", (800, 1200), False),
            (".jpeg", (1600, 900), True),
        ):
            src = self.work_dir / f"photo{ext}"
            _create_jpeg(src, dims)
            res = prepare_document_for_printing(
                source_path=src,
                document_name=src.name,
                work_dir=self.work_dir,
                expected_page_count=1,
            )
            self.assertTrue(res.ok, res.error)
            self.assertTrue(res.converted)
            self.assertEqual(res.page_count, 1)
            assert res.pdf_path is not None
            reader = PdfReader(str(res.pdf_path))
            box = reader.pages[0].mediabox
            w, h = float(box.width), float(box.height)
            if expect_landscape:
                self.assertGreater(w, h)
                self.assertAlmostEqual(w, 841.89, delta=2.0)
                self.assertAlmostEqual(h, 595.28, delta=2.0)
            else:
                self.assertGreater(h, w)
                self.assertAlmostEqual(w, 595.28, delta=2.0)
                self.assertAlmostEqual(h, 841.89, delta=2.0)
            res.pdf_path.unlink(missing_ok=True)

    def test_png_with_alpha_converts_cleanly(self) -> None:
        src = self.work_dir / "diagram.png"
        _create_png_with_alpha(src, (1000, 700))
        res = prepare_document_for_printing(
            source_path=src,
            document_name="diagram.png",
            work_dir=self.work_dir,
            expected_page_count=1,
        )
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.page_count, 1)
        assert res.pdf_path is not None
        self.assertTrue(res.pdf_path.exists())
        res.pdf_path.unlink(missing_ok=True)

    def test_fake_image_header_rejected(self) -> None:
        src = self.work_dir / "evil.jpg"
        src.write_bytes(b"MZ_FAKE_EXECUTABLE")
        res = prepare_document_for_printing(src, "evil.jpg", self.work_dir)
        self.assertFalse(res.ok)
        self.assertIn("jpeg", (res.error or "").lower())

    def test_txt_multipage_wrapping_and_pagination(self) -> None:
        src = self.work_dir / "assignment.txt"
        lines = [f"Line {i:03d}: " + ("word " * 18) for i in range(1, 90)]
        src.write_text("\r\n".join(lines), encoding="utf-8")
        res = prepare_document_for_printing(
            source_path=src,
            document_name="assignment.txt",
            work_dir=self.work_dir,
            expected_page_count=1,  # placeholder ignored for TXT!
        )
        self.assertTrue(res.ok, res.error)
        self.assertTrue(res.converted)
        assert res.page_count is not None and res.page_count >= 2
        assert res.pdf_path is not None
        reader = PdfReader(str(res.pdf_path))
        self.assertEqual(len(reader.pages), res.page_count)
        extracted = reader.pages[0].extract_text() or ""
        self.assertIn("Line 001:", extracted)
        self.assertIn("Page 1 of", extracted)
        res.pdf_path.unlink(missing_ok=True)

    def test_txt_rejects_binary_and_empty(self) -> None:
        empty = self.work_dir / "empty.txt"
        empty.write_bytes(b"")
        self.assertFalse(prepare_document_for_printing(empty, "empty.txt", self.work_dir).ok)

        binary = self.work_dir / "fake.txt"
        binary.write_bytes(b"hello\x00world\x00binary")
        res = prepare_document_for_printing(binary, "fake.txt", self.work_dir)
        self.assertFalse(res.ok)
        self.assertIn("binary", (res.error or "").lower())

    def test_ooxml_rejects_macros_and_wrong_structure(self) -> None:
        macro = self.work_dir / "bad.docx"
        _create_ooxml(macro, "word/", macro=True)
        res_macro = prepare_document_for_printing(macro, "bad.docx", self.work_dir)
        self.assertFalse(res_macro.ok)
        self.assertIn("macro", (res_macro.error or "").lower())

        wrong = self.work_dir / "wrong.xlsx"
        _create_ooxml(wrong, "word/", macro=False)
        res_wrong = prepare_document_for_printing(wrong, "wrong.xlsx", self.work_dir)
        self.assertFalse(res_wrong.ok)
        self.assertIn("xlsx", (res_wrong.error or "").lower())

    def test_legacy_ole2_rejects_encrypted_marker(self) -> None:
        enc = self.work_dir / "secret.doc"
        enc.write_bytes(OLE2_MAGIC + b"\x00" * 64 + b"EncryptedPackage")
        res = prepare_document_for_printing(enc, "secret.doc", self.work_dir)
        self.assertFalse(res.ok)
        self.assertIn("password", (res.error or "").lower())

    def test_office_missing_libreoffice_reports_clear_error(self) -> None:
        for ext, inner in ((".docx", "word/"), (".pptx", "ppt/"), (".xlsx", "xl/")):
            src = self.work_dir / f"sample{ext}"
            _create_ooxml(src, inner)
            with patch("agent_one.document_converter.find_libreoffice", return_value=None):
                res = prepare_document_for_printing(src, src.name, self.work_dir)
            self.assertFalse(res.ok)
            self.assertIn("libreoffice", (res.error or "").lower())

        for ext in (".doc", ".ppt", ".xls"):
            src = self.work_dir / f"legacy{ext}"
            src.write_bytes(OLE2_MAGIC + b"\x00" * 128)
            with patch("agent_one.document_converter.find_libreoffice", return_value=None):
                res = prepare_document_for_printing(src, src.name, self.work_dir)
            self.assertFalse(res.ok)
            self.assertIn("libreoffice", (res.error or "").lower())

    def test_office_conversion_invokes_headless_isolated_profile_and_cleans_up(self) -> None:
        src = self.work_dir / "slides.pptx"
        _create_ooxml(src, "ppt/")
        captured_cmd: list[str] = []

        def fake_run(cmd, **kwargs):
            captured_cmd.extend(cmd)
            self.assertFalse(kwargs.get("shell", False))
            out_dir = Path(cmd[cmd.index("--outdir") + 1])
            _create_minimal_pdf(out_dir / f"{src.stem}.pdf", pages=4)
            return MagicMock(returncode=0, stdout="", stderr="")

        with (
            patch("agent_one.document_converter.find_libreoffice", return_value=r"C:\FakeLO\soffice.exe"),
            patch("agent_one.document_converter.subprocess.run", side_effect=fake_run),
        ):
            res = prepare_document_for_printing(src, "slides.pptx", self.work_dir, expected_page_count=1)

        self.assertTrue(res.ok, res.error)
        self.assertTrue(res.converted)
        self.assertEqual(res.page_count, 4)
        self.assertIn("--headless", captured_cmd)
        self.assertIn("--norestore", captured_cmd)
        self.assertTrue(any(arg.startswith("-env:UserInstallation=file:///") for arg in captured_cmd))
        # Ensure isolated lo_* working dir was cleaned up
        self.assertEqual(list(self.work_dir.glob("lo_*")), [])

    def test_unsupported_format_rejected(self) -> None:
        src = self.work_dir / "script.exe"
        src.write_bytes(b"MZ")
        res = prepare_document_for_printing(src, "script.exe", self.work_dir)
        self.assertFalse(res.ok)
        self.assertIn("unsupported", (res.error or "").lower())

    def test_max_pages_limit_enforced(self) -> None:
        src = self.work_dir / "huge.pdf"
        _create_minimal_pdf(src, pages=5)
        res = prepare_document_for_printing(src, "huge.pdf", self.work_dir, max_pages=3)
        self.assertFalse(res.ok)
        self.assertIn("limit", (res.error or "").lower())

    def test_find_sumatra_pdf_prefers_valid_path_and_falls_back(self) -> None:
        from agent_one.config import find_sumatra_pdf

        fake_exe = self.work_dir / "SumatraPDF.exe"
        fake_exe.write_bytes(b"fake")
        # Valid configured path wins
        self.assertEqual(find_sumatra_pdf(str(fake_exe)), str(fake_exe))
        # Stale/non-existent configured path falls back to per-user/standard detection
        with (
            patch("agent_one.config.WINDOWS_SUMATRA_CANDIDATES", (str(fake_exe),)),
            patch("agent_one.config.shutil.which", return_value=None),
        ):
            self.assertEqual(find_sumatra_pdf(r"C:\DoesNotExist\SumatraPDF.exe"), str(fake_exe))


if __name__ == "__main__":
    unittest.main()
