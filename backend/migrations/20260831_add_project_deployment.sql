-- Migration: Deployment state per project (Render)
-- El estado vive en la tabla projects (RLS ya la protege): sin tabla nueva ni políticas nuevas.
-- deployment: {provider, status, error_code, error, owner_id, service_ids, urls, slug, updated_at}

ALTER TABLE public.projects
    ADD COLUMN IF NOT EXISTS deployment jsonb;
