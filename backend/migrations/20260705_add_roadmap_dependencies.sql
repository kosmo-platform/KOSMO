-- Añadir columna dependencies a la tabla specs
ALTER TABLE public.specs
ADD COLUMN IF NOT EXISTS dependencies uuid[] DEFAULT '{}';

-- Modificar el constraint de doc_key en la tabla documents
ALTER TABLE public.documents
DROP CONSTRAINT IF EXISTS documents_doc_key_check;

ALTER TABLE public.documents
ADD CONSTRAINT documents_doc_key_check 
CHECK (doc_key IN ('brief', 'roadmap', 'overview', 'requirements', 'design', 'tasks', 'code'));
