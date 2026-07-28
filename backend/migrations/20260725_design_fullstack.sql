-- Extender doc_key constraint para soportar artefactos de diseño full-stack
ALTER TABLE public.documents
DROP CONSTRAINT IF EXISTS documents_doc_key_check;

ALTER TABLE public.documents
ADD CONSTRAINT documents_doc_key_check
CHECK (doc_key IN (
  'brief', 'roadmap', 'overview', 'requirements',
  'design',           -- UML domain model (Apollon)
  'design_routes',    -- Web routes & UI components
  'design_api',       -- API endpoints & contracts
  'design_files',     -- File plan & directory structure
  'design_doc',       -- (legacy) Markdown full-stack
  'design_json',      -- (legacy) JSON semantico
  'design_research',  -- (legacy) ADRs
  'design_review',    -- Rubric evaluation
  'steering',         -- Technology conventions
  'tasks', 'code'
));

-- Índice para consultas de diseño (ahora varios doc_keys por spec)
CREATE INDEX IF NOT EXISTS idx_documents_spec_design
  ON documents(spec_id, doc_key)
  WHERE doc_key LIKE 'design%';
