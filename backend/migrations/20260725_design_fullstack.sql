-- Extender doc_key constraint para soportar artefactos de diseño full-stack
ALTER TABLE public.documents
DROP CONSTRAINT IF EXISTS documents_doc_key_check;

ALTER TABLE public.documents
ADD CONSTRAINT documents_doc_key_check
CHECK (doc_key IN (
  'brief', 'roadmap', 'overview', 'requirements',
  'design',           -- clase UML existente (se mantiene)
  'design_doc',       -- NUEVO: Markdown full-stack
  'design_json',      -- NUEVO: JSON semántico validado
  'design_research',  -- NUEVO: investigación y ADRs
  'design_review',    -- NUEVO: resultado de rúbrica
  'steering',         -- NUEVO: convenciones tecnológicas
  'tasks', 'code'
));

-- Índice para consultas de diseño (ahora varios doc_keys por spec)
CREATE INDEX IF NOT EXISTS idx_documents_spec_design
  ON documents(spec_id, doc_key)
  WHERE doc_key LIKE 'design%';
