export const MIN_COPIES = 1;
export const MAX_COPIES = 999;

export interface CopiesValidationResult {
  valid: boolean;
  value: number | null;
  error: string | null;
}

export interface PageRangeValidationResult {
  valid: boolean;
  pages: number[];
  selectedCount: number | null;
  normalized: string;
  error: string | null;
}

export function validateCopies(raw: string): CopiesValidationResult {
  const trimmed = raw.trim();

  if (trimmed === '') {
    return {
      valid: false,
      value: null,
      error: 'Enter the number of copies (minimum 1).',
    };
  }

  if (!/^-?\d+$/.test(trimmed)) {
    return {
      valid: false,
      value: null,
      error: 'Copies must be a whole number.',
    };
  }

  const parsed = Number.parseInt(trimmed, 10);

  if (parsed < MIN_COPIES) {
    return {
      valid: false,
      value: null,
      error: `Minimum quantity is ${MIN_COPIES} copy.`,
    };
  }

  if (parsed > MAX_COPIES) {
    return {
      valid: false,
      value: null,
      error: `Maximum quantity is ${MAX_COPIES} copies per order.`,
    };
  }

  return { valid: true, value: parsed, error: null };
}

function formatNormalizedRanges(sortedPages: number[]): string {
  if (sortedPages.length === 0) return '';

  const parts: string[] = [];
  let start = sortedPages[0];
  let end = sortedPages[0];

  for (let i = 1; i < sortedPages.length; i += 1) {
    const current = sortedPages[i];
    if (current === end + 1) {
      end = current;
    } else {
      parts.push(start === end ? `${start}` : `${start}-${end}`);
      start = current;
      end = current;
    }
  }

  parts.push(start === end ? `${start}` : `${start}-${end}`);
  return parts.join(', ');
}

/**
 * Parses and validates a custom print page range (e.g. "1-3, 5, 8-10").
 * When `totalPages` is known, validates bounds strictly against the PDF page count.
 */
export function validatePageRange(
  raw: string,
  totalPages: number | null
): PageRangeValidationResult {
  const trimmed = raw.trim();

  if (trimmed === '') {
    return {
      valid: false,
      pages: [],
      selectedCount: null,
      normalized: '',
      error: 'Enter a page range (for example, 1-3, 5).',
    };
  }

  const segments = trimmed.split(',');
  const pageSet = new Set<number>();

  for (const rawSegment of segments) {
    const segment = rawSegment.trim();

    if (segment === '') {
      return {
        valid: false,
        pages: [],
        selectedCount: null,
        normalized: '',
        error: 'Remove extra commas in your page range.',
      };
    }

    const singleMatch = /^(\d+)$/.exec(segment);
    const rangeMatch = /^(\d+)\s*-\s*(\d+)$/.exec(segment);

    if (singleMatch) {
      const page = Number.parseInt(singleMatch[1], 10);
      if (page < 1) {
        return {
          valid: false,
          pages: [],
          selectedCount: null,
          normalized: '',
          error: 'Page numbers must start at 1.',
        };
      }
      if (totalPages !== null && page > totalPages) {
        return {
          valid: false,
          pages: [],
          selectedCount: null,
          normalized: '',
          error: `Page ${page} exceeds this document's ${totalPages} ${totalPages === 1 ? 'page' : 'pages'}.`,
        };
      }
      pageSet.add(page);
    } else if (rangeMatch) {
      const start = Number.parseInt(rangeMatch[1], 10);
      const end = Number.parseInt(rangeMatch[2], 10);

      if (start < 1 || end < 1) {
        return {
          valid: false,
          pages: [],
          selectedCount: null,
          normalized: '',
          error: 'Page numbers must start at 1.',
        };
      }
      if (start > end) {
        return {
          valid: false,
          pages: [],
          selectedCount: null,
          normalized: '',
          error: `Invalid range "${segment}". Start page must be less than or equal to end page.`,
        };
      }
      if (totalPages !== null && end > totalPages) {
        return {
          valid: false,
          pages: [],
          selectedCount: null,
          normalized: '',
          error: `Range "${segment}" exceeds this document's ${totalPages} ${totalPages === 1 ? 'page' : 'pages'}.`,
        };
      }
      if (end - start > 5000) {
        return {
          valid: false,
          pages: [],
          selectedCount: null,
          normalized: '',
          error: `Range "${segment}" is too large.`,
        };
      }

      for (let page = start; page <= end; page += 1) {
        pageSet.add(page);
      }
    } else {
      return {
        valid: false,
        pages: [],
        selectedCount: null,
        normalized: '',
        error: `Invalid entry "${segment}". Use numbers and ranges like 1-3, 5.`,
      };
    }
  }

  const sortedPages = Array.from(pageSet).sort((a, b) => a - b);

  return {
    valid: true,
    pages: sortedPages,
    selectedCount: sortedPages.length,
    normalized: formatNormalizedRanges(sortedPages),
    error: null,
  };
}

