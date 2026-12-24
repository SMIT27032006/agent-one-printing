-- Phase: Multi-Format Document Printing Support
-- Additive migration: widens `print-documents` private Storage bucket MIME
-- allowlist to support all validated college document formats.
-- Keeps bucket strictly PRIVATE (public = false) and enforces 25 MB limit.

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.tables
    WHERE table_schema = 'storage' AND table_name = 'buckets'
  ) THEN
    UPDATE storage.buckets
    SET
      public = false,
      file_size_limit = 26214400, -- 25 MB
      allowed_mime_types = ARRAY[
        'application/pdf',
        'image/jpeg',
        'image/png',
        'application/msword',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.ms-powerpoint',
        'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'application/vnd.ms-excel',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'text/plain'
      ]
    WHERE id = 'print-documents';
  END IF;
END $$;
