import {
  useCallback,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import type { PrintColorMode, PrintDuplexMode } from '../design-system';
import type { PageRangeMode } from '../components/PrintConfigPanel';
import {
  validateAndParseDocument,
  type ParsedDocument,
} from '../utils/documentUtils';
import {
  MAX_COPIES,
  MIN_COPIES,
  validateCopies,
  validatePageRange,
  type PageRangeValidationResult,
} from '../utils/printValidation';
import { calculatePrintPricing } from '../utils/pricingCalculator';
import {
  PrintOrderContext,
  type PrintOrderContextValue,
} from './usePrintOrder';

export function PrintOrderProvider({ children }: { children: ReactNode }) {
  const [selectedDoc, setSelectedDoc] = useState<ParsedDocument | null>(null);
  const [isReadingPdf, setIsReadingPdf] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [colorMode, setColorMode] = useState<PrintColorMode>('bw');
  const [duplexMode, setDuplexMode] = useState<PrintDuplexMode>('single-sided');
  const [copiesRaw, setCopiesRaw] = useState('1');
  const [pageRangeMode, setPageRangeModeState] = useState<PageRangeMode>('all');
  const [customRangeRaw, setCustomRangeRaw] = useState('');

  // Prevents stale async PDF parse results from overwriting newer uploads.
  const readRequestIdRef = useRef(0);

  const totalPages = selectedDoc?.pageCount ?? null;

  const copiesValidation = useMemo(
    () => validateCopies(copiesRaw),
    [copiesRaw]
  );

  const pageRangeValidation = useMemo<PageRangeValidationResult>(
    () =>
      pageRangeMode === 'custom'
        ? validatePageRange(customRangeRaw, totalPages)
        : {
            valid: true,
            pages: [],
            selectedCount: totalPages,
            normalized: totalPages !== null ? `1-${totalPages}` : 'All pages',
            error: null,
          },
    [pageRangeMode, customRangeRaw, totalPages]
  );

  const isConfigurationValid =
    copiesValidation.valid && pageRangeValidation.valid;

  const pricingResult = useMemo(
    () =>
      calculatePrintPricing({
        colorMode,
        duplexMode,
        selectedPagesPerCopy: pageRangeValidation.selectedCount,
        copies: copiesValidation.value,
        isConfigurationValid,
      }),
    [
      colorMode,
      duplexMode,
      pageRangeValidation.selectedCount,
      copiesValidation.value,
      isConfigurationValid,
    ]
  );

  const canProceedToReview =
    !isReadingPdf && selectedDoc !== null && isConfigurationValid;

  const reviewBlockerMessage = useMemo(() => {
    if (isReadingPdf) {
      return 'Checking your document…';
    }
    if (!selectedDoc) {
      return 'Select a supported document to continue.';
    }
    if (!isConfigurationValid) {
      return 'Resolve the highlighted validation error to continue.';
    }
    return null;
  }, [isReadingPdf, selectedDoc, isConfigurationValid]);

  const selectPdfFile = useCallback(async (file: File) => {
    const requestId = ++readRequestIdRef.current;
    setUploadError(null);
    setIsReadingPdf(true);

    const result = await validateAndParseDocument(file);

    if (requestId !== readRequestIdRef.current) {
      return;
    }

    setIsReadingPdf(false);

    if (!result.ok) {
      setUploadError(result.error.message);
      return;
    }

    setSelectedDoc(result.document);
  }, []);

  const removePdfFile = useCallback(() => {
    readRequestIdRef.current += 1;
    setSelectedDoc(null);
    setIsReadingPdf(false);
    setUploadError(null);
  }, []);

  const stepCopies = useCallback(
    (delta: number) => {
      const base =
        copiesValidation.valid && copiesValidation.value !== null
          ? copiesValidation.value
          : MIN_COPIES;
      const next = Math.min(MAX_COPIES, Math.max(MIN_COPIES, base + delta));
      setCopiesRaw(String(next));
    },
    [copiesValidation.valid, copiesValidation.value]
  );

  const setPageRangeMode = useCallback(
    (mode: PageRangeMode) => {
      setPageRangeModeState(mode);
      if (mode === 'custom' && customRangeRaw.trim() === '' && totalPages !== null) {
        setCustomRangeRaw(`1-${totalPages}`);
      }
    },
    [customRangeRaw, totalPages]
  );

  const value = useMemo<PrintOrderContextValue>(
    () => ({
      selectedDoc,
      isReadingPdf,
      uploadError,
      colorMode,
      duplexMode,
      copiesRaw,
      pageRangeMode,
      customRangeRaw,
      copiesValidation,
      pageRangeValidation,
      pricingResult,
      canProceedToReview,
      reviewBlockerMessage,
      selectPdfFile,
      removePdfFile,
      setColorMode,
      setDuplexMode,
      setCopiesRaw,
      stepCopies,
      setPageRangeMode,
      setCustomRangeRaw,
    }),
    [
      selectedDoc,
      isReadingPdf,
      uploadError,
      colorMode,
      duplexMode,
      copiesRaw,
      pageRangeMode,
      customRangeRaw,
      copiesValidation,
      pageRangeValidation,
      pricingResult,
      canProceedToReview,
      reviewBlockerMessage,
      selectPdfFile,
      removePdfFile,
      stepCopies,
      setPageRangeMode,
    ]
  );

  return (
    <PrintOrderContext.Provider value={value}>
      {children}
    </PrintOrderContext.Provider>
  );
}
