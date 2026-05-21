CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE IF NOT EXISTS document_jobs (
  id UUID PRIMARY KEY,
  original_filename TEXT NOT NULL,
  object_key TEXT NOT NULL UNIQUE,
  content_type TEXT NOT NULL DEFAULT 'application/pdf',
  status TEXT NOT NULL DEFAULT 'PENDING',
  result_data JSONB NOT NULL DEFAULT '{}'::jsonb,
  validation_errors JSONB NOT NULL DEFAULT '{}'::jsonb,
  error_message TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_document_jobs_status
  ON document_jobs (status);

CREATE INDEX IF NOT EXISTS idx_document_jobs_updated_at
  ON document_jobs (updated_at DESC);

DROP TRIGGER IF EXISTS trg_document_jobs_updated_at ON document_jobs;
CREATE TRIGGER trg_document_jobs_updated_at
BEFORE UPDATE ON document_jobs
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();

CREATE TABLE IF NOT EXISTS nomenclature_dict (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  external_code TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  synonyms TEXT[] NOT NULL DEFAULT '{}',
  embedding VECTOR(384),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_nomenclature_title
  ON nomenclature_dict (title);

CREATE INDEX IF NOT EXISTS idx_nomenclature_embedding
  ON nomenclature_dict
  USING hnsw (embedding vector_cosine_ops);

DROP TRIGGER IF EXISTS trg_nomenclature_dict_updated_at ON nomenclature_dict;
CREATE TRIGGER trg_nomenclature_dict_updated_at
BEFORE UPDATE ON nomenclature_dict
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();
