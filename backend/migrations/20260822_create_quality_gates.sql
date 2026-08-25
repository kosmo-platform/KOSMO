-- Migration: Create quality gates tables for Clarify, Checklist, and Analyze
-- project_id references public.projects
-- spec_id is optional (NULL for global phases like brief, roadmap, specs)

-- 1. Checklists table
CREATE TABLE IF NOT EXISTS public.checklists (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    spec_id UUID NULL REFERENCES public.specs(id) ON DELETE CASCADE,
    doc_key TEXT NOT NULL,
    focus TEXT NOT NULL DEFAULT 'general',
    items JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_checklists_lookup 
ON public.checklists(project_id, doc_key, spec_id, updated_at DESC);

ALTER TABLE public.checklists ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "checklists_owner_access" ON public.checklists;
CREATE POLICY "checklists_owner_access"
ON public.checklists FOR ALL
TO authenticated
USING (
    project_id IN (
        SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())
    )
);

-- 2. Analysis reports table
CREATE TABLE IF NOT EXISTS public.analysis_reports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    spec_id UUID NULL REFERENCES public.specs(id) ON DELETE CASCADE,
    doc_key TEXT NOT NULL,
    findings JSONB NOT NULL DEFAULT '[]'::jsonb,
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    coverage_map JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_analysis_reports_lookup 
ON public.analysis_reports(project_id, doc_key, spec_id, created_at DESC);

ALTER TABLE public.analysis_reports ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "analysis_reports_owner_access" ON public.analysis_reports;
CREATE POLICY "analysis_reports_owner_access"
ON public.analysis_reports FOR ALL
TO authenticated
USING (
    project_id IN (
        SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())
    )
);

-- 3. Clarify sessions table
CREATE TABLE IF NOT EXISTS public.clarify_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    spec_id UUID NULL REFERENCES public.specs(id) ON DELETE CASCADE,
    doc_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'cancelled')),
    questions_asked INT NOT NULL DEFAULT 0,
    max_questions INT NOT NULL DEFAULT 5,
    coverage_map JSONB NOT NULL DEFAULT '{}'::jsonb,
    history JSONB NOT NULL DEFAULT '[]'::jsonb,
    current_question JSONB NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_clarify_sessions_lookup 
ON public.clarify_sessions(project_id, doc_key, spec_id, status, updated_at DESC);

ALTER TABLE public.clarify_sessions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "clarify_sessions_owner_access" ON public.clarify_sessions;
CREATE POLICY "clarify_sessions_owner_access"
ON public.clarify_sessions FOR ALL
TO authenticated
USING (
    project_id IN (
        SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid())
    )
);
