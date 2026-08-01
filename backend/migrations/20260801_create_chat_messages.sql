-- Migration: Create chat_messages table for phase-by-phase in-context AI chat persistence
CREATE TABLE IF NOT EXISTS public.chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    doc_key TEXT NOT NULL DEFAULT 'brief',
    spec_id UUID NULL REFERENCES public.specs(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'agent')),
    agent_name TEXT NULL,
    message_text TEXT NOT NULL,
    proposal_json JSONB NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_lookup 
ON public.chat_messages(project_id, doc_key, spec_id, created_at ASC);

-- Enable RLS
ALTER TABLE public.chat_messages ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users can manage chat messages for their own projects"
ON public.chat_messages FOR ALL
USING (
    project_id IN (
        SELECT id FROM public.projects WHERE user_id = auth.uid()
    )
);
