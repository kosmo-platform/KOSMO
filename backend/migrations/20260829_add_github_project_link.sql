-- Migration: Add GitHub repository link to projects
-- The repo link lives in the projects table (RLS already protects it).

ALTER TABLE public.projects
    ADD COLUMN IF NOT EXISTS github_repo_name text,
    ADD COLUMN IF NOT EXISTS github_branch text NOT NULL DEFAULT 'main';
