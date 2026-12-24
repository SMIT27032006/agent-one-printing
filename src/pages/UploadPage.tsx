import { BrandMark } from '../components/BrandMark';
import { ArrowLeftIcon } from '../components/Icons';
import { PdfDropzone } from '../components/PdfDropzone';
import { PrintConfigPanel } from '../components/PrintConfigPanel';
import { OrderSummaryCard } from '../components/OrderSummaryCard';
import { usePrintOrder } from '../state/usePrintOrder';

interface UploadPageProps {
  onBackHome: () => void;
  onContinueToReview: () => void;
}

export function UploadPage({
  onBackHome,
  onContinueToReview,
}: UploadPageProps) {
  const {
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
  } = usePrintOrder();

  const totalPages = selectedDoc?.pageCount ?? null;

  return (
    <div className="up-page" data-theme="dark">
      <header className="up-header">
        <div className="ds-container up-header-inner">
          <button
            type="button"
            className="up-brand-btn"
            onClick={onBackHome}
            aria-label="Xerox Printing — return to homepage"
          >
            <BrandMark className="hp-brand-mark" />
            <span>Xerox Printing</span>
          </button>

          <button
            type="button"
            className="ds-btn ds-btn-secondary ds-btn-sm"
            onClick={onBackHome}
          >
            <ArrowLeftIcon className="ds-icon ds-icon-xs" />
            <span>
              Back<span className="up-header-back-label-long"> to Home</span>
            </span>
          </button>
        </div>
      </header>

      <main className="up-main">
        <div className="ds-container">
          <div className="up-page-header">
            <p className="ds-overline">Step 1 of 3 &middot; Upload &amp; Settings</p>
            <h1 className="up-page-title">Upload your documents</h1>
            <p className="up-page-subtitle">
              Choose a PDF, image, Word, PowerPoint, Excel, or text file, select
              your print options, and review your order before submitting.
            </p>
          </div>

          <div className="up-workspace">
            <div className="up-config-column">
              <PdfDropzone
                document={selectedDoc}
                isReading={isReadingPdf}
                error={uploadError}
                onFileSelected={(file) => {
                  void selectPdfFile(file);
                }}
                onRemoveFile={removePdfFile}
              />

              <PrintConfigPanel
                colorMode={colorMode}
                duplexMode={duplexMode}
                copiesRaw={copiesRaw}
                copiesValidation={copiesValidation}
                pageRangeMode={pageRangeMode}
                customRangeRaw={customRangeRaw}
                pageRangeValidation={pageRangeValidation}
                totalPages={totalPages}
                onColorModeChange={setColorMode}
                onDuplexModeChange={setDuplexMode}
                onCopiesChange={setCopiesRaw}
                onStepCopies={stepCopies}
                onPageRangeModeChange={setPageRangeMode}
                onCustomRangeChange={setCustomRangeRaw}
              />
            </div>

            <div className="up-summary-column">
              <OrderSummaryCard
                document={selectedDoc}
                isReadingPdf={isReadingPdf}
                colorMode={colorMode}
                duplexMode={duplexMode}
                copiesValidation={copiesValidation}
                pageRangeMode={pageRangeMode}
                pageRangeValidation={pageRangeValidation}
                pricingResult={pricingResult}
                canProceed={canProceedToReview}
                blockerMessage={reviewBlockerMessage}
                onProceed={onContinueToReview}
              />
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
