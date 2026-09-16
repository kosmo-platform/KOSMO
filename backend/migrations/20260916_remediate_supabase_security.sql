-- ==============================================================================
-- KOSMO Migration & Security Hardening Script
-- File: 20260916_remediate_supabase_security.sql
-- Description:
--   1. Purges 21 residual benchmark test tables inadvertently created in 'public'
--   2. Replaces permissive USING (true) policies in 'chat_messages' with strict owner-based RLS
--   3. Secures 'update_project_token_totals' function by locking search_path and revoking public/anon/authenticated execution
--   4. Locks 'alembic_version' with RLS if present in Supabase
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- 1. PURGA DE TABLAS RESIDUALES GENERADAS POR BENCHMARKS
-- (Hospital Central, Supermercado, Apps de Prueba)
-- ------------------------------------------------------------------------------
DROP TABLE IF EXISTS public.estancias_hospitalarias CASCADE;
DROP TABLE IF EXISTS public.consultas_medicas CASCADE;
DROP TABLE IF EXISTS public.diagnosticos CASCADE;
DROP TABLE IF EXISTS public.alergias_antecedentes CASCADE;
DROP TABLE IF EXISTS public.ordenes_medicas CASCADE;
DROP TABLE IF EXISTS public.resultados_clinicos CASCADE;
DROP TABLE IF EXISTS public.registros_auditoria CASCADE;
DROP TABLE IF EXISTS public.expedientes_clinicos CASCADE;
DROP TABLE IF EXISTS public.pacientes CASCADE;

DROP TABLE IF EXISTS public.ajustes_inventario CASCADE;
DROP TABLE IF EXISTS public.stock_producto CASCADE;
DROP TABLE IF EXISTS public.unidades_medida_producto CASCADE;
DROP TABLE IF EXISTS public.productos CASCADE;
DROP TABLE IF EXISTS public.categorias CASCADE;

DROP TABLE IF EXISTS public.session_traces CASCADE;
DROP TABLE IF EXISTS public.security_policies CASCADE;
DROP TABLE IF EXISTS public.role_permissions CASCADE;
DROP TABLE IF EXISTS public.permissions CASCADE;
DROP TABLE IF EXISTS public.roles CASCADE;
DROP TABLE IF EXISTS public.usuarios CASCADE;

-- Eliminar tabla 'users' residual si es la de las pruebas (id entero int4)
-- En Supabase los usuarios oficiales residen en auth.users; en modo local KOSMO usa UUID.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 
    FROM information_schema.columns 
    WHERE table_schema = 'public' 
      AND table_name = 'users' 
      AND data_type IN ('integer', 'smallint', 'bigint')
  ) THEN
    EXECUTE 'DROP TABLE public.users CASCADE';
  END IF;
END $$;

-- ------------------------------------------------------------------------------
-- 2. BLINDAJE DE RLS EN 'chat_messages'
-- ------------------------------------------------------------------------------
-- Eliminar políticas permisivas obsoletas
DROP POLICY IF EXISTS "Allow anon full access on chat_messages" ON public.chat_messages;
DROP POLICY IF EXISTS "Allow authenticated full access on chat_messages" ON public.chat_messages;
DROP POLICY IF EXISTS "Users can manage chat messages for their own projects" ON public.chat_messages;
DROP POLICY IF EXISTS "chat_messages_owner_access" ON public.chat_messages;

-- Asegurar que RLS esté activo
ALTER TABLE public.chat_messages ENABLE ROW LEVEL SECURITY;

-- Crear política estricta multi-tenant vinculada a la propiedad del proyecto
CREATE POLICY "chat_messages_owner_access" ON public.chat_messages
FOR ALL TO authenticated
USING (
  project_id IN (
    SELECT p.id 
    FROM public.projects p 
    WHERE p.owner_id = (SELECT auth.uid())
  )
)
WITH CHECK (
  project_id IN (
    SELECT p.id 
    FROM public.projects p 
    WHERE p.owner_id = (SELECT auth.uid())
  )
);

-- Revocar permisos a rol 'anon' para chat_messages
REVOKE ALL ON public.chat_messages FROM anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.chat_messages TO authenticated;

-- ------------------------------------------------------------------------------
-- 3. BLINDAJE DE FUNCIÓN 'update_project_token_totals'
-- ------------------------------------------------------------------------------
-- Recrear la función fijando search_path = public explícito
CREATE OR REPLACE FUNCTION public.update_project_token_totals()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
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

-- Revocar permisos de llamada RPC directa desde la API web pública
REVOKE EXECUTE ON FUNCTION public.update_project_token_totals() FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION public.update_project_token_totals() FROM anon;
REVOKE EXECUTE ON FUNCTION public.update_project_token_totals() FROM authenticated;
GRANT EXECUTE ON FUNCTION public.update_project_token_totals() TO postgres, service_role;

-- ------------------------------------------------------------------------------
-- 4. PROTECCIÓN ADICIONAL: TABLA alembic_version (SI EXISTE)
-- ------------------------------------------------------------------------------
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 
    FROM information_schema.tables 
    WHERE table_schema = 'public' 
      AND table_name = 'alembic_version'
  ) THEN
    EXECUTE 'ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY';
    EXECUTE 'REVOKE ALL ON public.alembic_version FROM anon, authenticated';
  END IF;
END $$;
