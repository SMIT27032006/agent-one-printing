import { createContext, useContext } from 'react';
import type { PrintColorMode, PrintDuplexMode } from '../design-system';
import type { PageRangeMode } from '../components/PrintConfigPanel';
import type { ParsedDocument } from '../utils/documentUtils';
import type {
  CopiesValidationResult,
  PageRangeValidationResult,
} from '../utils/printValidation';
import type { PricingCalculationResult } from '../utils/pricingCalculator';

export interface PrintOrderContextValue {
  selectedDoc: ParsedDocument | null;
  isReadingPdf: boolean;
  uploadError: string | null;
  colorMode: PrintColorMode;
  duplexMode: PrintDuplexMode;
  copiesRaw: string;
  pageRangeMode: PageRangeMode;
  customRangeRaw: string;
  copiesValidation: CopiesValidationResult;
  pageRangeValidation: PageRangeValidationResult;
  pricingResult: PricingCalculationResult;
  canProceedToReview: boolean;
  reviewBlockerMessage: string | null;
  selectPdfFile: (file: File) => Promise<void>;
  removePdfFile: () => void;
  setColorMode: (mode: PrintColorMode) => void;
  setDuplexMode: (mode: PrintDuplexMode) => void;
  setCopiesRaw: (raw: string) => void;
  stepCopies: (delta: number) => void;
  setPageRangeMode: (mode: PageRangeMode) => void;
  setCustomRangeRaw: (raw: string) => void;
}

export const PrintOrderContext = createContext<PrintOrderContextValue | null>(null);

export function usePrintOrder(): PrintOrderContextValue {
  const context = useContext(PrintOrderContext);
  if (!context) {
    throw new Error('usePrintOrder must be used within a PrintOrderProvider');
  }
  return context;
}

