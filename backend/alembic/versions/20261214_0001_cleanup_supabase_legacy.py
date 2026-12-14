"""Retire Supabase legacy artifacts, RLS policies, and schema drift.

Revision ID: 20261214_0001
Revises: 20261208_0001
Create Date: 2026-12-14 00:01:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261214_0001"
down_revision: str | None = "20261208_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # 1. Remove legacy Supabase RLS policies & triggers/schemas/roles if present
    op.execute(
        """
        DO $$
        DECLARE
            pol record;
            tbl record;
            rname text;
        BEGIN
            FOR pol IN
                SELECT schemaname, tablename, policyname
                FROM pg_policies
                WHERE schemaname = 'public'
            LOOP
                EXECUTE format('DROP POLICY IF EXISTS %I ON %I.%I', pol.policyname, pol.schemaname, pol.tablename);
            END LOOP;

            FOR tbl IN
                SELECT schemaname, tablename
                FROM pg_tables
                WHERE schemaname = 'public' AND rowsecurity
            LOOP
                EXECUTE format('ALTER TABLE %I.%I DISABLE ROW LEVEL SECURITY', tbl.schemaname, tbl.tablename);
            END LOOP;

            IF to_regclass('auth.users') IS NOT NULL THEN
                DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
            END IF;

            DROP FUNCTION IF EXISTS private.handle_new_user();
            DROP TABLE IF EXISTS private.app_migrations;
            DROP SCHEMA IF EXISTS private CASCADE;
            DROP SCHEMA IF EXISTS auth CASCADE;

            FOREACH rname IN ARRAY ARRAY['anon', 'authenticated', 'service_role']
            LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = rname) THEN
                    BEGIN
                        EXECUTE format('REVOKE ALL ON SCHEMA public FROM %I', rname);
                        EXECUTE format('REVOKE ALL ON SCHEMA extensions FROM %I', rname);
                    EXCEPTION WHEN OTHERS THEN
                        NULL;
                    END;
                    BEGIN
                        EXECUTE format('DROP ROLE %I', rname);
                    EXCEPTION WHEN dependent_objects_still_exist THEN
                        NULL;
                    END;
                END IF;
            END LOOP;
        END $$;
        """
    )

    # 2. Ensure Postgres native token-total accumulation trigger exists cleanly
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.update_project_token_totals()
        RETURNS TRIGGER
        LANGUAGE plpgsql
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
        """
    )

    # 3. Align provider_models drift from legacy SQL script vs ORM model
    inspector = sa.inspect(bind)
    if "provider_models" in inspector.get_table_names():
        op.execute("UPDATE provider_models SET is_reasoning = false WHERE is_reasoning IS NULL")
        op.execute("UPDATE provider_models SET is_active = true WHERE is_active IS NULL")
        op.alter_column("provider_models", "is_reasoning", existing_type=sa.Boolean(), nullable=False)
        op.alter_column("provider_models", "is_active", existing_type=sa.Boolean(), nullable=False)

        existing_indexes = {idx["name"] for idx in inspector.get_indexes("provider_models")}
        if "idx_provider_models_active" in existing_indexes:
            op.drop_index("idx_provider_models_active", table_name="provider_models")
        if "ix_provider_models_provider" not in existing_indexes:
            op.create_index("ix_provider_models_provider", "provider_models", ["provider"], unique=False)
        if "ix_provider_models_is_active" not in existing_indexes:
            op.create_index("ix_provider_models_is_active", "provider_models", ["is_active"], unique=False)

    # 4. Standardize JSON -> JSONB on PostgreSQL
    if "deployments" in inspector.get_table_names():
        op.alter_column(
            "deployments",
            "render_blueprint",
            existing_type=sa.JSON(),
            type_=postgresql.JSONB(astext_type=sa.Text()),
            postgresql_using="render_blueprint::jsonb",
            existing_nullable=True,
        )
    if "model_pricing_rates" in inspector.get_table_names():
        op.alter_column(
            "model_pricing_rates",
            "context_tiers_json",
            existing_type=sa.JSON(),
            type_=postgresql.JSONB(astext_type=sa.Text()),
            postgresql_using="context_tiers_json::jsonb",
            existing_nullable=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    inspector = sa.inspect(bind)
    if "model_pricing_rates" in inspector.get_table_names():
        op.alter_column(
            "model_pricing_rates",
            "context_tiers_json",
            existing_type=postgresql.JSONB(astext_type=sa.Text()),
            type_=sa.JSON(),
            postgresql_using="context_tiers_json::json",
            existing_nullable=False,
        )
    if "deployments" in inspector.get_table_names():
        op.alter_column(
            "deployments",
            "render_blueprint",
            existing_type=postgresql.JSONB(astext_type=sa.Text()),
            type_=sa.JSON(),
            postgresql_using="render_blueprint::json",
            existing_nullable=True,
        )
