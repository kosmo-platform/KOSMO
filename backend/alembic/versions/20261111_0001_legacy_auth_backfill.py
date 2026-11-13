"""backfill legacy auth users and drop legacy auth foreign keys

Revision ID: 20261111_0001
Revises: ad91eed00af6
Create Date: 2026-11-11 00:01:00.000000+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261111_0001"
down_revision: str | None = "ad91eed00af6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('auth.users') IS NULL THEN
                RETURN;
            END IF;

            INSERT INTO public.users (
                id, email, hashed_password, role, is_active, created_at, updated_at
            )
            SELECT
                au.id,
                au.email,
                au.encrypted_password,
                CASE
                    WHEN (au.raw_app_meta_data->>'role') IN ('user', 'admin')
                        THEN au.raw_app_meta_data->>'role'
                    WHEN (au.raw_user_meta_data->>'role') IN ('user', 'admin')
                        THEN au.raw_user_meta_data->>'role'
                    ELSE 'user'
                END,
                CASE WHEN au.banned_until IS NULL OR au.banned_until < now() THEN true ELSE false END,
                COALESCE(au.created_at, now()),
                COALESCE(au.updated_at, now())
            FROM auth.users au
            WHERE au.email IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM public.users pu
                  WHERE pu.id = au.id OR lower(pu.email) = lower(au.email)
              )
            ON CONFLICT (id) DO NOTHING;

            INSERT INTO public.users (
                id, email, hashed_password, role, is_active, created_at, updated_at
            )
            SELECT
                p.id,
                p.email,
                NULL,
                CASE WHEN p.role IN ('user', 'admin') THEN p.role ELSE 'user' END,
                true,
                COALESCE(p.created_at, now()),
                COALESCE(p.updated_at, now())
            FROM public.profiles p
            WHERE p.email IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM public.users pu
                  WHERE pu.id = p.id OR lower(pu.email) = lower(p.email)
              )
            ON CONFLICT (id) DO NOTHING;
        END $$;
        """
    )
    op.execute(
        """
        DO $$
        DECLARE
            constraint_row record;
        BEGIN
            IF to_regclass('auth.users') IS NULL THEN
                RETURN;
            END IF;

            FOR constraint_row IN
                SELECT conrelid::regclass AS table_name, conname
                FROM pg_constraint
                WHERE contype = 'f'
                  AND confrelid = 'auth.users'::regclass
                  AND conrelid::regclass::text IN (
                      'profiles', 'public.profiles',
                      'projects', 'public.projects',
                      'api_keys', 'public.api_keys',
                      'agent_configs', 'public.agent_configs',
                      'chat_messages', 'public.chat_messages',
                      'token_usage_logs', 'public.token_usage_logs'
                  )
            LOOP
                EXECUTE format(
                    'ALTER TABLE %s DROP CONSTRAINT %I',
                    constraint_row.table_name,
                    constraint_row.conname
                );
            END LOOP;
        END $$;
        """
    )
    op.drop_constraint(
        "token_usage_logs_feature_check", "token_usage_logs", type_="check"
    )
    op.create_check_constraint(
        "token_usage_logs_feature_check",
        "token_usage_logs",
        "feature IN ('phase_generation', 'chat_assistant', 'code_generation', "
        "'ai_repair', 'translation', 'propagation')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "token_usage_logs_feature_check", "token_usage_logs", type_="check"
    )
    op.create_check_constraint(
        "token_usage_logs_feature_check",
        "token_usage_logs",
        "feature IN ('phase_generation', 'chat_assistant', 'code_generation', "
        "'ai_repair', 'translation')",
    )
