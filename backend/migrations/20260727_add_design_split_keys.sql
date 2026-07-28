-- Añadir los nuevos doc_keys para documentos de diseño enfocados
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
