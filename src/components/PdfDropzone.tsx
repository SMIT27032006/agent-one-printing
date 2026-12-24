import { useRef, useState } from 'react';
import type { DragEvent, KeyboardEvent } from 'react';
import { formatFileSize } from '../utils/pdfUtils';
import {
  ACCEPTED_FILE_INPUT,
  SUPPORTED_FORMATS,
  type ParsedDocument,
} from '../utils/documentUtils';
import {
  AlertCircleIcon,
  CheckCircleIcon,
  FileTextIcon,
  RefreshIcon,
  TrashIcon,
  UploadIcon,
} from './Icons';

interface PdfDropzoneProps {
  document: ParsedDocument | null;
  isReading: boolean;
  error: string | null;
  onFileSelected: (file: File) => void;
  onRemoveFile: () => void;
}

export function PdfDropzone({
  document: selectedDoc,
  isReading,
  error,
  onFileSelected,
  onRemoveFile,
}: PdfDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);

  const openFilePicker = () => {
    inputRef.current?.click();
  };

  const handleInputChange = () => {
    const file = inputRef.current?.files?.[0];
    if (file) {
      onFileSelected(file);
    }
    // Reset so re-selecting the exact same file still fires onChange.
    if (inputRef.current) {
      inputRef.current.value = '';
    }
  };

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!isDragging) {
      setIsDragging(true);
    }
  };

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    // Only clear drag highlight when leaving the dropzone itself
    if (event.currentTarget.contains(event.relatedTarget as Node | null)) {
      return;
    }
    setIsDragging(false);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);

    const file = event.dataTransfer.files?.[0];
    if (file) {
      onFileSelected(file);
    }
  };

  const handleDropzoneKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openFilePicker();
    }
  };

  return (
    <section className="ds-card" aria-labelledby="upload-card-title">
      <div className="ds-card-header">
        <div>
          <h2 id="upload-card-title" className="ds-card-title">
            1. Document
          </h2>
          <p className="ds-card-description">
            Upload one document to configure your print job.
          </p>
        </div>
        {selectedDoc && !isReading && (
          <span className="ds-badge ds-badge-sm ds-job-uploaded">
            <span className="ds-status-dot" aria-hidden="true" />
            Selected
          </span>
        )}
      </div>

      <div className="ds-card-body">
        <input
          ref={inputRef}
          id="pdf-file-input"
          type="file"
          accept={ACCEPTED_FILE_INPUT}
          className="up-file-input"
          aria-label="Choose a supported document to print"
          onChange={handleInputChange}
        />

        {isReading ? (
          <div className="up-reading-box" role="status" aria-live="polite">
            <span className="ds-spinner ds-spinner-lg" aria-hidden="true" />
            <div>
              <p className="ds-label">Checking your document&hellip;</p>
              <p className="ds-field-hint">
                Validating file type, size, and readability.
              </p>
            </div>
          </div>
        ) : selectedDoc ? (
          <div
            className="up-selected-file"
            data-dragging={isDragging ? 'true' : 'false'}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <div className="up-file-row">
              <div className="up-file-info">
                <span className="up-file-icon-box" aria-hidden="true">
                  <FileTextIcon />
                </span>
                <div className="up-file-details">
                  <p className="up-file-name" title={selectedDoc.name}>
                    {selectedDoc.name}
                  </p>
                  <div className="up-file-meta-row">
                    <span className="ds-tabular">
                      {formatFileSize(selectedDoc.sizeBytes)}
                    </span>
                    <span aria-hidden="true">&middot;</span>
                    <span className="ds-tabular">
                      {selectedDoc.pageCount !== null
                        ? `${selectedDoc.pageCount} ${selectedDoc.pageCount === 1 ? 'page' : 'pages'}`
                        : 'Page count confirmed before printing'}
                    </span>
                    <span aria-hidden="true">&middot;</span>
                    <span>{selectedDoc.formatLabel} Document</span>
                  </div>
                </div>
              </div>

              <div className="up-file-actions">
                <button
                  type="button"
                  className="ds-btn ds-btn-secondary ds-btn-sm"
                  onClick={openFilePicker}
                >
                  <RefreshIcon className="ds-icon ds-icon-xs" />
                  <span>Replace</span>
                </button>
                <button
                  type="button"
                  className="ds-btn ds-btn-danger-outline ds-btn-sm"
                  onClick={onRemoveFile}
                >
                  <TrashIcon className="ds-icon ds-icon-xs" />
                  <span>Remove</span>
                </button>
              </div>
            </div>

            <div className="up-file-success-strip">
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 'var(--space-1-5)',
                  color: 'var(--color-success-fg)',
                  fontWeight: 'var(--font-medium)',
                }}
              >
                <CheckCircleIcon className="ds-icon ds-icon-xs" />
                <span>
                  {selectedDoc.requiresConversion
                    ? `${selectedDoc.formatLabel} file validated — prepared automatically for A4 printing`
                    : 'PDF validated and ready for print configuration'}
                </span>
              </span>
              <span className="ds-text-muted">Drop another file here to replace</span>
            </div>

            {selectedDoc.pageCountWarning && (
              <div
                className="ds-alert ds-alert-warning up-upload-alert"
                role="note"
              >
                <AlertCircleIcon className="ds-icon up-alert-icon-warning" />
                <p className="ds-alert-description">
                  {selectedDoc.pageCountWarning}
                </p>
              </div>
            )}
          </div>
        ) : (
          <div
            role="button"
            tabIndex={0}
            aria-label="Upload document area. Drag and drop a supported file or press Enter to browse."
            className="up-dropzone"
            data-dragging={isDragging ? 'true' : 'false'}
            data-error={error ? 'true' : 'false'}
            onClick={openFilePicker}
            onKeyDown={handleDropzoneKeyDown}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <div className="up-dropzone-icon" aria-hidden="true">
              <UploadIcon className="ds-icon ds-icon-lg" />
            </div>
            <p className="up-dropzone-title">
              {isDragging
                ? 'Drop your document here'
                : 'Drag and drop your document here'}
            </p>
            <p className="up-dropzone-hint">
              or browse files from your device
            </p>
            <div className="up-dropzone-actions">
              <button
                type="button"
                className="ds-btn ds-btn-secondary ds-btn-sm"
                onClick={(event) => {
                  event.stopPropagation();
                  openFilePicker();
                }}
              >
                Browse File
              </button>
            </div>
            <p className="up-dropzone-meta">
              Supported formats: PDF, JPG, JPEG, PNG, DOC, DOCX, PPT, PPTX, XLS, XLSX and TXT. &middot; Max 25 MB
            </p>
            <div className="up-format-pills" aria-label="Supported document formats">
              {SUPPORTED_FORMATS.map((fmt) => (
                <span key={fmt.ext} className="up-format-pill">
                  {fmt.label}
                </span>
              ))}
            </div>
          </div>
        )}

        {error && (
          <div
            className="ds-alert ds-alert-error up-upload-alert"
            role="alert"
            aria-live="assertive"
          >
            <AlertCircleIcon className="ds-icon up-alert-icon-error" />
            <div>
              <p className="ds-alert-title">Invalid document</p>
              <p className="ds-alert-description">{error}</p>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

