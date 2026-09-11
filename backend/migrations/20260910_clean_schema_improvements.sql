-- Migration: Clean Schema Improvements for Modular Architecture
-- Date: 2026-09-10
-- Purpose: 
--   1. Normalize deployments into a dedicated 1:1 table instead of JSONB on projects.
--   2. Normalize spec_dependencies into a proper N:M relational junction table.
--   3. Enforce strict uniqueness on documents (handling spec_id IS NULL cleanly).
--   4. Prevent concurrent duplicate active clarify_sessions with partial unique indexes.

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. Normalizar Deployments
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.deployments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL UNIQUE REFERENCES public.projects(id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'render_blueprint',
    status TEXT NOT NULL DEFAULT 'created' CHECK (status IN ('created', 'awaiting_blueprint', 'live')),
    web_url TEXT,
    api_url TEXT,
    slug TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Trigger de updated_at para deployments
DROP TRIGGER IF EXISTS deployments_set_updated_at ON public.deployments;
CREATE TRIGGER deployments_set_updated_at
    BEFORE UPDATE ON public.deployments
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- Habilitar RLS en deployments
ALTER TABLE public.deployments ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "deployments_select_own" ON public.deployments;
CREATE POLICY "deployments_select_own" ON public.deployments
    FOR SELECT TO authenticated
    USING (project_id IN (SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())));

DROP POLICY IF EXISTS "deployments_insert_own" ON public.deployments;
CREATE POLICY "deployments_insert_own" ON public.deployments
    FOR INSERT TO authenticated
    WITH CHECK (project_id IN (SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())));

DROP POLICY IF EXISTS "deployments_update_own" ON public.deployments;
CREATE POLICY "deployments_update_own" ON public.deployments
    FOR UPDATE TO authenticated
    USING (project_id IN (SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())));

DROP POLICY IF EXISTS "deployments_delete_own" ON public.deployments;
CREATE POLICY "deployments_delete_own" ON public.deployments
    FOR DELETE TO authenticated
    USING (project_id IN (SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())));

GRANT ALL ON public.deployments TO authenticated, service_role;

-- Migrar datos existentes de projects.deployment si existen
INSERT INTO public.deployments (project_id, provider, status, web_url, api_url, slug, updated_at)
SELECT 
    id AS project_id,
    COALESCE(deployment->>'provider', 'render_blueprint') AS provider,
    COALESCE(deployment->>'status', 'created') AS status,
    deployment->'urls'->>'web' AS web_url,
    deployment->'urls'->>'api' AS api_url,
    deployment->>'slug' AS slug,
    NOW() AS updated_at
FROM public.projects
WHERE deployment IS NOT NULL
ON CONFLICT (project_id) DO NOTHING;


-- ─────────────────────────────────────────────────────────────────────────────
-- 2. Normalizar spec_dependencies (N:M)
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.spec_dependencies (
    spec_id UUID NOT NULL REFERENCES public.specs(id) ON DELETE CASCADE,
    depends_on_spec_id UUID NOT NULL REFERENCES public.specs(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (spec_id, depends_on_spec_id),
    CHECK (spec_id <> depends_on_spec_id)
);

CREATE INDEX IF NOT EXISTS idx_spec_dependencies_depends_on
    ON public.spec_dependencies (depends_on_spec_id);

-- Habilitar RLS en spec_dependencies
ALTER TABLE public.spec_dependencies ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "spec_dependencies_select_own" ON public.spec_dependencies;
CREATE POLICY "spec_dependencies_select_own" ON public.spec_dependencies
    FOR SELECT TO authenticated
    USING (spec_id IN (
        SELECT s.id FROM public.specs s
        JOIN public.projects p ON s.project_id = p.id
        WHERE p.owner_id = (SELECT auth.uid())
    ));

DROP POLICY IF EXISTS "spec_dependencies_modify_own" ON public.spec_dependencies;
CREATE POLICY "spec_dependencies_modify_own" ON public.spec_dependencies
    FOR ALL TO authenticated
    USING (spec_id IN (
        SELECT s.id FROM public.specs s
        JOIN public.projects p ON s.project_id = p.id
        WHERE p.owner_id = (SELECT auth.uid())
    ));

GRANT ALL ON public.spec_dependencies TO authenticated, service_role;

-- Migrar dependencias existentes de specs.dependencies si existen
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns 
        WHERE table_schema = 'public' AND table_name = 'specs' AND column_name = 'dependencies'
    ) THEN
        INSERT INTO public.spec_dependencies (spec_id, depends_on_spec_id)
        SELECT s.id AS spec_id, unnest(s.dependencies) AS depends_on_spec_id
        FROM public.specs s
        WHERE s.dependencies IS NOT NULL AND array_length(s.dependencies, 1) > 0
        ON CONFLICT DO NOTHING;
    END IF;
END $$;


-- ─────────────────────────────────────────────────────────────────────────────
-- 3. Unicidad Estricta en documents (con soporte para spec_id IS NULL)
-- ─────────────────────────────────────────────────────────────────────────────
-- Eliminar restricción antigua si existía
ALTER TABLE public.documents DROP CONSTRAINT IF EXISTS documents_project_id_spec_id_doc_key_key;

-- Limpiar posibles duplicados existentes antes de crear índices únicos
DELETE FROM public.documents d1
WHERE d1.id NOT IN (
    SELECT DISTINCT ON (project_id, COALESCE(spec_id, '00000000-0000-0000-0000-000000000000'::uuid), doc_key) id
    FROM public.documents
    ORDER BY project_id, COALESCE(spec_id, '00000000-0000-0000-0000-000000000000'::uuid), doc_key, updated_at DESC
);

-- Índices únicos parciales (garantizan unicidad absoluta tanto con spec_id NULL como especificado)
CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_project_root_unique
    ON public.documents (project_id, doc_key)
    WHERE spec_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_project_spec_unique
    ON public.documents (project_id, spec_id, doc_key)
    WHERE spec_id IS NOT NULL;


-- ─────────────────────────────────────────────────────────────────────────────
-- 4. Restringir sesiones activas en clarify_sessions
-- ─────────────────────────────────────────────────────────────────────────────
-- Limpiar sesiones duplicadas activas antiguas dejando solo la más reciente
UPDATE public.clarify_sessions
SET status = 'cancelled'
WHERE status = 'active'
  AND id NOT IN (
      SELECT DISTINCT ON (project_id, COALESCE(spec_id, '00000000-0000-0000-0000-000000000000'::uuid), doc_key) id
      FROM public.clarify_sessions
      WHERE status = 'active'
      ORDER BY project_id, COALESCE(spec_id, '00000000-0000-0000-0000-000000000000'::uuid), doc_key, updated_at DESC
  );

CREATE UNIQUE INDEX IF NOT EXISTS idx_clarify_sessions_single_active_root
    ON public.clarify_sessions (project_id, doc_key)
    WHERE spec_id IS NULL AND status = 'active';

CREATE UNIQUE INDEX IF NOT EXISTS idx_clarify_sessions_single_active_spec
    ON public.clarify_sessions (project_id, spec_id, doc_key)
    WHERE spec_id IS NOT NULL AND status = 'active';
