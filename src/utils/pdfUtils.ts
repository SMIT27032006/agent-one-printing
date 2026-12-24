export const MAX_PDF_SIZE_BYTES = 25 * 1024 * 1024; // 25 MB

export interface ParsedPdfDocument {
  file: File;
  name: string;
  sizeBytes: number;
  pageCount: number | null;
  isEncrypted: boolean;
  pageCountWarning: string | null;
}

export interface PdfValidationError {
  code: 'invalid-type' | 'empty-file' | 'too-large' | 'corrupted';
  message: string;
}

export type PdfParseResult =
  | { ok: true; document: ParsedPdfDocument }
  | { ok: false; error: PdfValidationError };

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function hasPdfSignature(bytes: Uint8Array): boolean {
  // Valid PDFs start with "%PDF-" (allowing a small leading whitespace/BOM offset per spec tolerance)
  const searchLimit = Math.min(bytes.length - 5, 1024);
  for (let i = 0; i <= searchLimit; i += 1) {
    if (
      bytes[i] === 0x25 && // %
      bytes[i + 1] === 0x50 && // P
      bytes[i + 2] === 0x44 && // D
      bytes[i + 3] === 0x46 && // F
      bytes[i + 4] === 0x2d // -
    ) {
      return true;
    }
  }
  return false;
}

function isEncryptedPdfError(error: unknown): boolean {
  const message =
    error instanceof Error ? error.message.toLowerCase() : String(error).toLowerCase();
  return message.includes('encrypted') || message.includes('password');
}

/**
 * Validates that a browser File is a genuine PDF within size limits and
 * reads its actual page count via `pdf-lib` (dynamically loaded so the
 * homepage bundle stays minimal). Never fabricates a page count.
 */
export async function validateAndParsePdf(file: File): Promise<PdfParseResult> {
  const lowerName = file.name.toLowerCase();
  const hasPdfExtension = lowerName.endsWith('.pdf');
  const hasValidMime = file.type === '' || file.type === 'application/pdf';

  if (!hasPdfExtension || !hasValidMime) {
    return {
      ok: false,
      error: {
        code: 'invalid-type',
        message: `"${file.name}" is not a supported PDF file. Please select a valid .pdf document.`,
      },
    };
  }

  if (file.size === 0) {
    return {
      ok: false,
      error: {
        code: 'empty-file',
        message: `"${file.name}" is empty (0 bytes). Please choose a valid PDF document.`,
      },
    };
  }

  if (file.size > MAX_PDF_SIZE_BYTES) {
    return {
      ok: false,
      error: {
        code: 'too-large',
        message: `"${file.name}" is ${formatFileSize(file.size)}, which exceeds the 25 MB limit.`,
      },
    };
  }

  let buffer: ArrayBuffer;
  try {
    buffer = await file.arrayBuffer();
  } catch {
    return {
      ok: false,
      error: {
        code: 'corrupted',
        message: `Could not read "${file.name}". Please try selecting the file again.`,
      },
    };
  }

  const bytes = new Uint8Array(buffer);
  if (!hasPdfSignature(bytes)) {
    return {
      ok: false,
      error: {
        code: 'invalid-type',
        message: `"${file.name}" does not appear to be a valid PDF document (invalid file header).`,
      },
    };
  }

  try {
    const { PDFDocument } = await import('pdf-lib');
    const pdfDoc = await PDFDocument.load(bytes, {
      ignoreEncryption: false,
      updateMetadata: false,
    });
    const pageCount = pdfDoc.getPageCount();

    if (pageCount < 1) {
      return {
        ok: false,
        error: {
          code: 'corrupted',
          message: `"${file.name}" contains no readable pages. Please select a different PDF.`,
        },
      };
    }

    return {
      ok: true,
      document: {
        file,
        name: file.name,
        sizeBytes: file.size,
        pageCount,
        isEncrypted: false,
        pageCountWarning: null,
      },
    };
  } catch (error) {
    if (isEncryptedPdfError(error)) {
      return {
        ok: true,
        document: {
          file,
          name: file.name,
          sizeBytes: file.size,
          pageCount: null,
          isEncrypted: true,
          pageCountWarning:
            'This PDF is password-protected, so its exact page count could not be read automatically.',
        },
      };
    }

    return {
      ok: false,
      error: {
        code: 'corrupted',
        message: `"${file.name}" could not be parsed as a valid PDF. The file may be damaged or corrupted.`,
      },
    };
  }
}

