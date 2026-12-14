"""baseline_schema

Revision ID: cf06e128b2e6
Revises:
Create Date: 2026-09-14 03:02:21.662843+00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "cf06e128b2e6"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_DOC_KEYS = (
    "brief",
    "roadmap",
    "overview",
    "requirements",
    "design",
    "design_routes",
    "design_api",
    "design_files",
    "design_doc",
    "design_json",
    "design_research",
    "design_review",
    "steering",
    "tasks",
    "code",
)


def _bootstrap_fresh_database() -> None:
    """Create the pre-2026-09 native PostgreSQL schema on a clean DB without legacy SQL scripts."""
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("hashed_password", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False, server_default="user"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('user', 'admin')", name="users_role_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("avatar_url", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False, server_default="user"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('user', 'admin')", name="profiles_role_check"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="profiles_email_key"),
    )

    op.create_table(
        "projects",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("tags", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("cost", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("github_repo_name", sa.Text(), nullable=True),
        sa.Column("github_branch", sa.Text(), nullable=False, server_default="main"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("char_length(trim(name)) between 2 and 120", name="projects_name_check"),
        sa.CheckConstraint("status IN ('active', 'paused', 'archived')", name="projects_status_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "projects_owner_active_idx",
        "projects",
        ["owner_id", "updated_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "api_keys",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("encrypted_keys", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "specs",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("char_length(trim(name)) between 1 and 200", name="specs_name_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("specs_project_position_idx", "specs", ["project_id", "position"], unique=False)

    op.create_table(
        "spec_dependencies",
        sa.Column("spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("depends_on_spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("spec_id <> depends_on_spec_id", name="spec_dependencies_no_self_ref"),
        sa.PrimaryKeyConstraint("spec_id", "depends_on_spec_id"),
    )
    op.create_index("idx_spec_dependencies_depends_on", "spec_dependencies", ["depends_on_spec_id"], unique=False)

    op.create_table(
        "documents",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("doc_key", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("generated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(sa.column("doc_key").in_(_LEGACY_DOC_KEYS), name="documents_doc_key_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("documents_project_dockey_idx", "documents", ["project_id", "doc_key"], unique=False)
    op.create_index(
        "idx_documents_project_root_unique",
        "documents",
        ["project_id", "doc_key"],
        unique=True,
        postgresql_where=sa.text("spec_id IS NULL"),
    )
    op.create_index(
        "idx_documents_project_spec_unique",
        "documents",
        ["project_id", "spec_id", "doc_key"],
        unique=True,
        postgresql_where=sa.text("spec_id IS NOT NULL"),
    )

    op.create_table(
        "agent_configs",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("slot_key", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "slot_key", name="agent_configs_user_slot_unique"),
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("doc_key", sa.Text(), nullable=False, server_default="brief"),
        sa.Column("spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("agent_name", sa.Text(), nullable=True),
        sa.Column("message_text", sa.Text(), nullable=False),
        sa.Column("proposal_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("role IN ('user', 'agent')", name="chat_messages_role_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_chat_messages_lookup", "chat_messages", ["project_id", "doc_key", "spec_id", "created_at"], unique=False)

    op.create_table(
        "token_usage_logs",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("agent_role", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("input_cost", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("output_cost", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "feature IN ('phase_generation', 'chat_assistant', 'code_generation', 'ai_repair')",
            name="token_usage_logs_feature_check",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_token_usage_logs_project_lookup", "token_usage_logs", ["project_id", "created_at"], unique=False)
    op.create_index("idx_token_usage_logs_user_lookup", "token_usage_logs", ["user_id", "created_at"], unique=False)
    op.create_index("idx_token_usage_logs_stage_role", "token_usage_logs", ["project_id", "stage", "agent_role"], unique=False)

    op.create_table(
        "checklists",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("doc_key", sa.Text(), nullable=False),
        sa.Column("focus", sa.Text(), nullable=False, server_default="general"),
        sa.Column("items", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_checklists_lookup", "checklists", ["project_id", "doc_key", "spec_id", "updated_at"], unique=False)

    op.create_table(
        "analysis_reports",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("doc_key", sa.Text(), nullable=False),
        sa.Column("findings", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("coverage_map", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_analysis_reports_lookup", "analysis_reports", ["project_id", "doc_key", "spec_id", "created_at"], unique=False)

    op.create_table(
        "clarify_sessions",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("spec_id", sa.UUID(), sa.ForeignKey("specs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("doc_key", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("questions_asked", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_questions", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("coverage_map", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("history", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("current_question", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('active', 'completed', 'cancelled')", name="clarify_sessions_status_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_clarify_sessions_lookup", "clarify_sessions", ["project_id", "doc_key", "spec_id", "status", "updated_at"], unique=False)
    op.create_index(
        "idx_clarify_sessions_single_active_root",
        "clarify_sessions",
        ["project_id", "doc_key"],
        unique=True,
        postgresql_where=sa.text("spec_id IS NULL AND status = 'active'"),
    )
    op.create_index(
        "idx_clarify_sessions_single_active_spec",
        "clarify_sessions",
        ["project_id", "spec_id", "doc_key"],
        unique=True,
        postgresql_where=sa.text("spec_id IS NOT NULL AND status = 'active'"),
    )

    op.create_table(
        "deployments",
        sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.UUID(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False, server_default="render_blueprint"),
        sa.Column("status", sa.Text(), nullable=False, server_default="created"),
        sa.Column("web_url", sa.Text(), nullable=True),
        sa.Column("api_url", sa.Text(), nullable=True),
        sa.Column("slug", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('created', 'awaiting_blueprint', 'live')", name="deployments_status_check"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", name="deployments_project_id_key"),
    )


def upgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())
    if "projects" not in existing_tables:
        _bootstrap_fresh_database()
        return

    # Legacy SQL-bootstrapped database path (preserving historical baseline behavior)
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("hashed_password", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'admin')", name="users_role_check"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
    op.drop_constraint(op.f("agent_configs_user_id_slot_key_key"), "agent_configs", type_="unique")
    op.create_unique_constraint("agent_configs_user_slot_unique", "agent_configs", ["user_id", "slot_key"])
    op.drop_constraint(op.f("agent_configs_user_id_fkey"), "agent_configs", type_="foreignkey")
    op.drop_index(op.f("idx_analysis_reports_lookup"), table_name="analysis_reports")
    op.create_index("idx_analysis_reports_lookup", "analysis_reports", ["project_id", "doc_key", "spec_id", "created_at"], unique=False)
    op.drop_constraint(op.f("api_keys_user_id_fkey"), "api_keys", type_="foreignkey")
    op.drop_constraint(op.f("chat_messages_user_id_fkey"), "chat_messages", type_="foreignkey")
    op.drop_index(op.f("idx_checklists_lookup"), table_name="checklists")
    op.create_index("idx_checklists_lookup", "checklists", ["project_id", "doc_key", "spec_id", "updated_at"], unique=False)
    op.drop_index(op.f("idx_clarify_sessions_lookup"), table_name="clarify_sessions")
    op.create_index("idx_clarify_sessions_lookup", "clarify_sessions", ["project_id", "doc_key", "spec_id", "status", "updated_at"], unique=False)
    op.drop_index(op.f("idx_documents_spec_design"), table_name="documents", postgresql_where="(doc_key ~~ 'design%'::text)")
    op.drop_constraint(op.f("profiles_id_fkey"), "profiles", type_="foreignkey")
    op.drop_index(op.f("projects_owner_active_idx"), table_name="projects", postgresql_where="(deleted_at IS NULL)")
    op.create_index("projects_owner_active_idx", "projects", ["owner_id", "updated_at"], unique=False, postgresql_where="deleted_at IS NULL")
    op.drop_constraint(op.f("projects_owner_id_fkey"), "projects", type_="foreignkey")
    op.drop_column("projects", "deployment")
    op.drop_column("specs", "dependencies")
    op.drop_index(op.f("idx_token_usage_logs_project_lookup"), table_name="token_usage_logs")
    op.create_index("idx_token_usage_logs_project_lookup", "token_usage_logs", ["project_id", "created_at"], unique=False)
    op.drop_index(op.f("idx_token_usage_logs_user_lookup"), table_name="token_usage_logs")
    op.create_index("idx_token_usage_logs_user_lookup", "token_usage_logs", ["user_id", "created_at"], unique=False)
    op.drop_constraint(op.f("token_usage_logs_user_id_fkey"), "token_usage_logs", type_="foreignkey")


def downgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    if "deployments" in existing and "auth" not in set(sa.inspect(bind).get_schema_names()):
        for tbl in (
            "deployments", "clarify_sessions", "analysis_reports", "checklists",
            "token_usage_logs", "chat_messages", "agent_configs", "documents",
            "spec_dependencies", "specs", "api_keys", "projects", "profiles", "users",
        ):
            if tbl in existing:
                op.drop_table(tbl)
        return

    op.create_foreign_key(op.f("token_usage_logs_user_id_fkey"), "token_usage_logs", "users", ["user_id"], ["id"], referent_schema="auth", ondelete="CASCADE")
    op.drop_index("idx_token_usage_logs_user_lookup", table_name="token_usage_logs")
    op.create_index(op.f("idx_token_usage_logs_user_lookup"), "token_usage_logs", ["user_id", sa.literal_column("created_at DESC")], unique=False)
    op.drop_index("idx_token_usage_logs_project_lookup", table_name="token_usage_logs")
    op.create_index(op.f("idx_token_usage_logs_project_lookup"), "token_usage_logs", ["project_id", sa.literal_column("created_at DESC")], unique=False)
    op.add_column("specs", sa.Column("dependencies", postgresql.ARRAY(sa.UUID()), server_default=sa.text("'{}'::uuid[]"), autoincrement=False, nullable=True))
    op.add_column("projects", sa.Column("deployment", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=True))
    op.create_foreign_key(op.f("projects_owner_id_fkey"), "projects", "users", ["owner_id"], ["id"], referent_schema="auth", ondelete="CASCADE")
    op.drop_index("projects_owner_active_idx", table_name="projects", postgresql_where="deleted_at IS NULL")
    op.create_index(op.f("projects_owner_active_idx"), "projects", ["owner_id", sa.literal_column("updated_at DESC")], unique=False, postgresql_where="(deleted_at IS NULL)")
    op.create_foreign_key(op.f("profiles_id_fkey"), "profiles", "users", ["id"], ["id"], referent_schema="auth", ondelete="CASCADE")
    op.create_index(op.f("idx_documents_spec_design"), "documents", ["spec_id", "doc_key"], unique=False, postgresql_where="(doc_key ~~ 'design%'::text)")
    op.drop_index("idx_clarify_sessions_lookup", table_name="clarify_sessions")
    op.create_index(op.f("idx_clarify_sessions_lookup"), "clarify_sessions", ["project_id", "doc_key", "spec_id", "status", sa.literal_column("updated_at DESC")], unique=False)
    op.drop_index("idx_checklists_lookup", table_name="checklists")
    op.create_index(op.f("idx_checklists_lookup"), "checklists", ["project_id", "doc_key", "spec_id", sa.literal_column("updated_at DESC")], unique=False)
    op.create_foreign_key(op.f("chat_messages_user_id_fkey"), "chat_messages", "users", ["user_id"], ["id"], referent_schema="auth", ondelete="CASCADE")
    op.create_foreign_key(op.f("api_keys_user_id_fkey"), "api_keys", "users", ["user_id"], ["id"], referent_schema="auth", ondelete="CASCADE")
    op.drop_index("idx_analysis_reports_lookup", table_name="analysis_reports")
    op.create_index(op.f("idx_analysis_reports_lookup"), "analysis_reports", ["project_id", "doc_key", "spec_id", sa.literal_column("created_at DESC")], unique=False)
    op.create_foreign_key(op.f("agent_configs_user_id_fkey"), "agent_configs", "users", ["user_id"], ["id"], referent_schema="auth", ondelete="CASCADE")
    op.drop_constraint("agent_configs_user_slot_unique", "agent_configs", type_="unique")
    op.create_unique_constraint(op.f("agent_configs_user_id_slot_key_key"), "agent_configs", ["user_id", "slot_key"], postgresql_nulls_not_distinct=False)
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
