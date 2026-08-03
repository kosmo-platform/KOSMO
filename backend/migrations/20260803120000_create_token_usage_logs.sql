-- Migration: Create token_usage_logs table and automatic project cost/tokens trigger
-- Author: KOSMO System Architecture
-- Date: 2026-08-03
-- Purpose: Real-time tracking of AI token consumption, provider pricing calculation, and per-agent telemetry per project.

-- 1. Create token_usage_logs table
CREATE TABLE IF NOT EXISTS public.token_usage_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    feature TEXT NOT NULL CHECK (feature IN ('phase_generation', 'chat_assistant', 'code_generation', 'ai_repair')),
    stage TEXT NOT NULL, -- e.g., 'Transversal', 'Brief', 'Overview', 'Requirements', 'Specs', 'Design', 'Roadmap', 'Code'
    agent_role TEXT NOT NULL, -- e.g., 'Clarificador', 'Creador', 'Revisor', 'Chat Assistant', 'Backend Generator', 'Frontend Generator', 'Repair Agent'
    provider TEXT NOT NULL, -- e.g., 'openai', 'google', 'anthropic', 'deepseek'
    model TEXT NOT NULL, -- e.g., 'gpt-4o', 'gemini-2.5-flash', 'claude-3-5-sonnet-20241022', 'deepseek-v4-flash'
    input_tokens BIGINT NOT NULL DEFAULT 0,
    output_tokens BIGINT NOT NULL DEFAULT 0,
    input_cost NUMERIC(12, 6) NOT NULL DEFAULT 0,
    output_cost NUMERIC(12, 6) NOT NULL DEFAULT 0,
    total_cost NUMERIC(12, 6) NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Create indices for fast time-series aggregation and project breakdown
CREATE INDEX IF NOT EXISTS idx_token_usage_logs_project_lookup
    ON public.token_usage_logs(project_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_token_usage_logs_user_lookup
    ON public.token_usage_logs(user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_token_usage_logs_stage_role
    ON public.token_usage_logs(project_id, stage, agent_role);

-- 3. Enable Row Level Security (RLS)
ALTER TABLE public.token_usage_logs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "token_usage_logs_select_own" ON public.token_usage_logs;
CREATE POLICY "token_usage_logs_select_own"
    ON public.token_usage_logs FOR SELECT
    TO authenticated
    USING (
        user_id = (SELECT auth.uid())
        OR project_id IN (SELECT id FROM public.projects WHERE owner_id = (SELECT auth.uid()))
    );

DROP POLICY IF EXISTS "token_usage_logs_insert_own" ON public.token_usage_logs;
CREATE POLICY "token_usage_logs_insert_own"
    ON public.token_usage_logs FOR INSERT
    TO authenticated
    WITH CHECK (
        user_id = (SELECT auth.uid())
    );

-- Grant privileges
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.token_usage_logs TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.token_usage_logs TO service_role;

-- 4. Trigger PL/pgSQL function to automatically increment cost & tokens in public.projects table
CREATE OR REPLACE FUNCTION public.update_project_token_totals()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
BEGIN
    UPDATE public.projects
    SET 
        tokens = tokens + (NEW.input_tokens + NEW.output_tokens),
        cost = cost + NEW.total_cost,
        updated_at = NOW()
    WHERE id = NEW.project_id;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_token_usage_logged ON public.token_usage_logs;
CREATE TRIGGER on_token_usage_logged
    AFTER INSERT ON public.token_usage_logs
    FOR EACH ROW EXECUTE FUNCTION public.update_project_token_totals();
