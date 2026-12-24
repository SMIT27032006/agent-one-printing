import {
  formatFileSize,
  MAX_PDF_SIZE_BYTES,
  validateAndParsePdf,
  type ParsedPdfDocument,
} from './pdfUtils';

export const MAX_DOCUMENT_SIZE_BYTES = MAX_PDF_SIZE_BYTES; // 25 MB

export interface FormatSpec {
  ext: string;
  label: string;
  mime: string;
  category: 'pdf' | 'image' | 'office' | 'text';
  requiresConversion: boolean;
}

export const SUPPORTED_FORMATS: FormatSpec[] = [
  { ext: '.pdf', label: 'PDF', mime: 'application/pdf', category: 'pdf', requiresConversion: false },
  { ext: '.jpg', label: 'JPG', mime: 'image/jpeg', category: 'image', requiresConversion: true },
  { ext: '.jpeg', label: 'JPEG', mime: 'image/jpeg', category: 'image', requiresConversion: true },
  { ext: '.png', label: 'PNG', mime: 'image/png', category: 'image', requiresConversion: true },
  { ext: '.doc', label: 'DOC', mime: 'application/msword', category: 'office', requiresConversion: true },
  {
    ext: '.docx',
    label: 'DOCX',
    mime: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    category: 'office',
    requiresConversion: true,
  },
  { ext: '.ppt', label: 'PPT', mime: 'application/vnd.ms-powerpoint', category: 'office', requiresConversion: true },
  {
    ext: '.pptx',
    label: 'PPTX',
    mime: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    category: 'office',
    requiresConversion: true,
  },
  { ext: '.xls', label: 'XLS', mime: 'application/vnd.ms-excel', category: 'office', requiresConversion: true },
  {
    ext: '.xlsx',
    label: 'XLSX',
    mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    category: 'office',
    requiresConversion: true,
  },
  { ext: '.txt', label: 'TXT', mime: 'text/plain', category: 'text', requiresConversion: true },
];

export const FORMAT_BY_EXT = new Map<string, FormatSpec>(
  SUPPORTED_FORMATS.map((spec) => [spec.ext, spec])
);

export const ACCEPTED_FILE_INPUT = Array.from(
  new Set([
    ...SUPPORTED_FORMATS.map((f) => f.ext),
    ...SUPPORTED_FORMATS.map((f) => f.mime),
  ])
).join(',');

export const SUPPORTED_FORMATS_LABEL =
  'PDF, JPG, JPEG, PNG, DOC, DOCX, PPT, PPTX, XLS, XLSX, TXT';

export interface ParsedDocument extends ParsedPdfDocument {
  extension: string;
  formatLabel: string;
  mimeType: string;
  category: FormatSpec['category'];
  requiresConversion: boolean;
}

export interface DocumentValidationError {
  code: 'invalid-type' | 'empty-file' | 'too-large' | 'corrupted' | 'encrypted';
  message: string;
}

export type DocumentParseResult =
  | { ok: true; document: ParsedDocument }
  | { ok: false; error: DocumentValidationError };

function getExtension(filename: string): string {
  const lower = filename.trim().toLowerCase();
  const dot = lower.lastIndexOf('.');
  return dot >= 0 ? lower.slice(dot) : '';
}

function startsWith(bytes: Uint8Array, signature: number[]): boolean {
  if (bytes.length < signature.length) return false;
  for (let i = 0; i < signature.length; i += 1) {
    if (bytes[i] !== signature[i]) return false;
  }
  return true;
}

/**
 * Validates any supported college document by extension AND actual file header
 * bytes — never trusting filenames or browser-reported MIME types alone.
 */
export async function validateAndParseDocument(
  file: File
): Promise<DocumentParseResult> {
  const ext = getExtension(file.name);
  const spec = FORMAT_BY_EXT.get(ext);

  if (!spec) {
    return {
      ok: false,
      error: {
        code: 'invalid-type',
        message: `"${file.name}" is not a supported format. Please choose one of: ${SUPPORTED_FORMATS_LABEL}.`,
      },
    };
  }

  if (file.size === 0) {
    return {
      ok: false,
      error: {
        code: 'empty-file',
        message: `"${file.name}" is empty (0 bytes). Please choose a valid file.`,
      },
    };
  }

  if (file.size > MAX_DOCUMENT_SIZE_BYTES) {
    return {
      ok: false,
      error: {
        code: 'too-large',
        message: `"${file.name}" is ${formatFileSize(file.size)}, which exceeds the 25 MB limit.`,
      },
    };
  }

  // Direct PDF — reuse existing battle-tested pdf-lib parser
  if (spec.category === 'pdf') {
    const res = await validateAndParsePdf(file);
    if (!res.ok) {
      return { ok: false, error: res.error };
    }
    if (res.document.isEncrypted) {
      return {
        ok: false,
        error: {
          code: 'encrypted',
          message: `"${file.name}" is password-protected and cannot be printed automatically. Remove the password and upload again.`,
        },
      };
    }
    return {
      ok: true,
      document: {
        ...res.document,
        extension: spec.ext,
        formatLabel: spec.label,
        mimeType: spec.mime,
        category: spec.category,
        requiresConversion: false,
      },
    };
  }

  // Read header slice (max 4 KB) for fast magic-byte validation
  let headerBytes: Uint8Array;
  try {
    const slice = file.slice(0, Math.min(file.size, 4096));
    headerBytes = new Uint8Array(await slice.arrayBuffer());
  } catch {
    return {
      ok: false,
      error: {
        code: 'corrupted',
        message: `Could not read "${file.name}". Please select the file again.`,
      },
    };
  }

  // Images (JPG, JPEG, PNG) — validate signature + always 1 A4 page
  if (spec.category === 'image') {
    const isJpeg = (ext === '.jpg' || ext === '.jpeg') && startsWith(headerBytes, [0xff, 0xd8, 0xff]);
    const isPng = ext === '.png' && startsWith(headerBytes, [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    if (!isJpeg && !isPng) {
      return {
        ok: false,
        error: {
          code: 'invalid-type',
          message: `"${file.name}" does not appear to be a valid ${spec.label} image file.`,
        },
      };
    }

    return {
      ok: true,
      document: {
        file,
        name: file.name,
        sizeBytes: file.size,
        pageCount: 1,
        isEncrypted: false,
        pageCountWarning: null,
        extension: spec.ext,
        formatLabel: spec.label,
        mimeType: spec.mime,
        category: spec.category,
        requiresConversion: true,
      },
    };
  }

  // Plain text (.txt) — reject binary files disguised as .txt
  if (spec.category === 'text') {
    const isUtf16Bom =
      startsWith(headerBytes, [0xff, 0xfe]) || startsWith(headerBytes, [0xfe, 0xff]);
    if (!isUtf16Bom && headerBytes.includes(0x00)) {
      return {
        ok: false,
        error: {
          code: 'invalid-type',
          message: `"${file.name}" contains binary data and is not a valid plain-text (.txt) file.`,
        },
      };
    }

    return {
      ok: true,
      document: {
        file,
        name: file.name,
        sizeBytes: file.size,
        pageCount: null,
        isEncrypted: false,
        pageCountWarning:
          'Text files are formatted cleanly onto A4 pages before printing. Final page count is confirmed automatically.',
        extension: spec.ext,
        formatLabel: spec.label,
        mimeType: spec.mime,
        category: spec.category,
        requiresConversion: true,
      },
    };
  }

  // Office documents (.doc, .ppt, .xls = OLE2; .docx, .pptx, .xlsx = ZIP/OOXML)
  const isOoxml = ext === '.docx' || ext === '.pptx' || ext === '.xlsx';
  const validHeader = isOoxml
    ? startsWith(headerBytes, [0x50, 0x4b, 0x03, 0x04])
    : startsWith(headerBytes, [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1]);

  if (!validHeader) {
    return {
      ok: false,
      error: {
        code: 'invalid-type',
        message: `"${file.name}" does not appear to be a valid ${spec.label} document.`,
      },
    };
  }

  return {
    ok: true,
    document: {
      file,
      name: file.name,
      sizeBytes: file.size,
      pageCount: null,
      isEncrypted: false,
      pageCountWarning:
        `${spec.label} files are prepared automatically for A4 printing. Final page count is confirmed during preparation.`,
      extension: spec.ext,
      formatLabel: spec.label,
      mimeType: spec.mime,
      category: spec.category,
      requiresConversion: true,
    },
  };
}
