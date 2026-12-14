"""Merge profiles into users, enforce physical project delete, normalize agent_configs, and restore FKs.

Revision ID: 20261214_0002
Revises: 20261214_0001
Create Date: 2026-12-14 00:02:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261214_0002"
down_revision: str | None = "20261214_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GATE_AND_CHAT_DOC_KEYS = (
    "brief",
    "roadmap",
    "specs",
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
    "technical_requirements",
    "discovery",
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_pg = bind.dialect.name == "postgresql"

    # ── 1. Merge profiles into users ─────────────────────────────────────────
    user_cols = {c["name"] for c in inspector.get_columns("users")}
    if "display_name" not in user_cols:
        op.add_column("users", sa.Column("display_name", sa.Text(), nullable=True))
    if "avatar_url" not in user_cols:
        op.add_column("users", sa.Column("avatar_url", sa.Text(), nullable=True))

    if "profiles" in tables:
        if is_pg:
            op.execute(
                """
                UPDATE users AS u
                SET
                    display_name = COALESCE(u.display_name, p.display_name),
                    avatar_url = COALESCE(u.avatar_url, p.avatar_url)
                FROM profiles AS p
                WHERE p.id = u.id;
                """
            )
            op.execute(
                """
                INSERT INTO users (id, email, hashed_password, display_name, avatar_url, role, is_active, token_version, created_at, updated_at)
                SELECT
                    p.id,
                    lower(trim(p.email)),
                    NULL,
                    p.display_name,
                    p.avatar_url,
                    CASE WHEN p.role IN ('user', 'admin') THEN p.role ELSE 'user' END,
                    true,
                    0,
                    COALESCE(p.created_at, now()),
                    COALESCE(p.updated_at, now())
                FROM profiles AS p
                WHERE p.email IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM users AS u WHERE u.id = p.id OR lower(trim(u.email)) = lower(trim(p.email))
                  )
                ON CONFLICT (id) DO NOTHING;
                """
            )
        op.drop_table("profiles")

    op.execute("UPDATE users SET email = lower(trim(email))")
    user_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("users")}
    if "uq_users_email_lower" not in user_indexes:
        expr = sa.text("lower(btrim(email))") if is_pg else sa.text("lower(trim(email))")
        op.create_index("uq_users_email_lower", "users", [expr], unique=True)

    # ── 2. Purge soft-deleted / orphan projects & remove deleted_at / tokens_used ──
    project_cols = {c["name"] for c in sa.inspect(bind).get_columns("projects")}
    if "deleted_at" in project_cols:
        op.execute("DELETE FROM projects WHERE deleted_at IS NOT NULL")

    # Clean up orphan user references before creating strict Foreign Keys to users.id
    op.execute("DELETE FROM projects WHERE owner_id NOT IN (SELECT id FROM users)")
    op.execute("DELETE FROM api_keys WHERE user_id NOT IN (SELECT id FROM users)")
    op.execute("DELETE FROM agent_configs WHERE user_id NOT IN (SELECT id FROM users)")
    op.execute("DELETE FROM chat_messages WHERE user_id NOT IN (SELECT id FROM users)")
    op.execute("DELETE FROM token_usage_logs WHERE user_id NOT IN (SELECT id FROM users)")

    project_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("projects")}
    if "projects_owner_active_idx" in project_indexes:
        op.drop_index("projects_owner_active_idx", table_name="projects")
    if "uq_projects_owner_active_name" in project_indexes:
        op.drop_index("uq_projects_owner_active_name", table_name="projects")

    if "deleted_at" in project_cols:
        op.drop_column("projects", "deleted_at")

    project_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("projects")}
    if "ix_projects_owner_updated_at" not in project_indexes:
        op.create_index("ix_projects_owner_updated_at", "projects", ["owner_id", "updated_at"], unique=False)
    if "uq_projects_owner_name" not in project_indexes:
        name_expr = sa.text("lower(btrim(name))") if is_pg else sa.text("lower(trim(name))")
        op.create_index(
            "uq_projects_owner_name",
            "projects",
            ["owner_id", name_expr],
            unique=True,
        )

    doc_cols = {c["name"] for c in sa.inspect(bind).get_columns("documents")}
    if "tokens_used" in doc_cols:
        op.drop_column("documents", "tokens_used")

    # ── 3. Normalize agent_configs (1FN: extract project_id FK) ──────────────
    ac_uqs = {c["name"] for c in sa.inspect(bind).get_unique_constraints("agent_configs")}
    if "agent_configs_user_slot_unique" in ac_uqs:
        op.drop_constraint("agent_configs_user_slot_unique", "agent_configs", type_="unique")

    ac_cols = {c["name"] for c in sa.inspect(bind).get_columns("agent_configs")}
    if "project_id" not in ac_cols:
        op.add_column("agent_configs", sa.Column("project_id", sa.UUID(), nullable=True))

    if is_pg:
        uuid_prefix_regex = r"^project_([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\."
        op.execute(
            f"""
            DELETE FROM agent_configs
            WHERE slot_key ~ '{uuid_prefix_regex}'
              AND substring(slot_key FROM '{uuid_prefix_regex}')::uuid NOT IN (SELECT id FROM projects);
            """
        )
        op.execute(
            f"""
            WITH normalized AS (
                SELECT
                    id,
                    user_id,
                    substring(slot_key FROM '{uuid_prefix_regex}')::uuid AS parsed_project_id,
                    regexp_replace(slot_key, '{uuid_prefix_regex}', '') AS parsed_slot_key,
                    updated_at
                FROM agent_configs
                WHERE slot_key ~ '{uuid_prefix_regex}.+'
            ),
            ranked AS (
                SELECT
                    id,
                    ROW_NUMBER() OVER (PARTITION BY user_id, parsed_project_id, parsed_slot_key ORDER BY updated_at DESC, id DESC) AS rn
                FROM normalized
            )
            DELETE FROM agent_configs
            WHERE id IN (SELECT id FROM ranked WHERE rn > 1);
            """
        )
        op.execute(
            f"""
            UPDATE agent_configs
            SET
                project_id = substring(slot_key FROM '{uuid_prefix_regex}')::uuid,
                slot_key = regexp_replace(slot_key, '{uuid_prefix_regex}', '')
            WHERE slot_key ~ '{uuid_prefix_regex}.+';
            """
        )

    op.create_foreign_key(
        "fk_agent_configs_project_id_projects",
        "agent_configs",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )
    ac_indexes = {idx["name"] for idx in sa.inspect(bind).get_indexes("agent_configs")}
    if "uq_agent_configs_global_user_slot" not in ac_indexes:
        op.create_index(
            "uq_agent_configs_global_user_slot",
            "agent_configs",
            ["user_id", "slot_key"],
            unique=True,
            postgresql_where=sa.text("project_id IS NULL"),
            sqlite_where=sa.text("project_id IS NULL"),
        )
    if "uq_agent_configs_project_user_slot" not in ac_indexes:
        op.create_index(
            "uq_agent_configs_project_user_slot",
            "agent_configs",
            ["user_id", "project_id", "slot_key"],
            unique=True,
            postgresql_where=sa.text("project_id IS NOT NULL"),
            sqlite_where=sa.text("project_id IS NOT NULL"),
        )

    # ── 4. Restore strict FKs to users.id ────────────────────────────────────
    op.create_foreign_key("fk_projects_owner_id_users", "projects", "users", ["owner_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key("fk_api_keys_user_id_users", "api_keys", "users", ["user_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key("fk_agent_configs_user_id_users", "agent_configs", "users", ["user_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key("fk_chat_messages_user_id_users", "chat_messages", "users", ["user_id"], ["id"], ondelete="CASCADE")
    op.create_foreign_key("fk_token_usage_logs_user_id_users", "token_usage_logs", "users", ["user_id"], ["id"], ondelete="CASCADE")

    # ── 5. Composite spec_id/project_id FKs + gate/chat CHECKs ───────────────
    spec_uqs = {c["name"] for c in sa.inspect(bind).get_unique_constraints("specs")}
    if "uq_specs_id_project" not in spec_uqs:
        op.create_unique_constraint("uq_specs_id_project", "specs", ["id", "project_id"])

    for tbl_name, old_fk_name, new_fk_name in (
        ("documents", "documents_spec_id_fkey", "fk_documents_spec_project_specs"),
        ("chat_messages", "chat_messages_spec_id_fkey", "fk_chat_messages_spec_project_specs"),
        ("checklists", "checklists_spec_id_fkey", "fk_checklists_spec_project_specs"),
        ("analysis_reports", "analysis_reports_spec_id_fkey", "fk_analysis_reports_spec_project_specs"),
        ("clarify_sessions", "clarify_sessions_spec_id_fkey", "fk_clarify_sessions_spec_project_specs"),
    ):
        if is_pg:
            op.execute(
                f"""
                DELETE FROM {tbl_name} AS t
                WHERE t.spec_id IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM specs AS s WHERE s.id = t.spec_id AND s.project_id = t.project_id
                  );
                """
            )
        fks = {fk["name"] for fk in sa.inspect(bind).get_foreign_keys(tbl_name)}
        if old_fk_name in fks:
            op.drop_constraint(old_fk_name, tbl_name, type_="foreignkey")
        if new_fk_name not in fks:
            op.create_foreign_key(
                new_fk_name,
                tbl_name,
                "specs",
                ["spec_id", "project_id"],
                ["id", "project_id"],
                ondelete="CASCADE",
            )

    # ── 6. chat_messages.proposal_status & doc_key CHECKs ────────────────────
    cm_cols = {c["name"] for c in sa.inspect(bind).get_columns("chat_messages")}
    if "proposal_status" not in cm_cols:
        op.add_column("chat_messages", sa.Column("proposal_status", sa.Text(), nullable=True))

    if is_pg:
        op.execute(
            """
            UPDATE chat_messages
            SET proposal_status = CASE
                WHEN proposal_json IS NULL THEN NULL
                WHEN proposal_json->>'status' IN ('pending', 'applied', 'discarded') THEN proposal_json->>'status'
                ELSE 'pending'
            END;
            """
        )

    op.create_check_constraint(
        "ck_chat_messages_proposal_status",
        "chat_messages",
        "proposal_status IS NULL OR proposal_status IN ('pending', 'applied', 'discarded')",
    )
    op.create_index(
        "ix_chat_messages_pending_proposals",
        "chat_messages",
        ["project_id", "doc_key", "spec_id"],
        unique=False,
        postgresql_where=sa.text("proposal_status = 'pending'"),
        sqlite_where=sa.text("proposal_status = 'pending'"),
    )
    for tbl_name, ck_name in (
        ("chat_messages", "ck_chat_messages_doc_key"),
        ("checklists", "ck_checklists_doc_key"),
        ("analysis_reports", "ck_analysis_reports_doc_key"),
        ("clarify_sessions", "ck_clarify_sessions_doc_key"),
    ):
        op.create_check_constraint(ck_name, tbl_name, sa.column("doc_key").in_(_GATE_AND_CHAT_DOC_KEYS))

    # ── 7. token_usage_logs cache/reasoning breakdown & non-negative CHECK ───
    tul_cols = {c["name"] for c in sa.inspect(bind).get_columns("token_usage_logs")}
    for col_name in ("cached_input_tokens", "cache_creation_tokens", "reasoning_tokens"):
        if col_name not in tul_cols:
            op.add_column(
                "token_usage_logs",
                sa.Column(col_name, sa.BigInteger(), nullable=False, server_default="0"),
            )
    op.create_check_constraint(
        "ck_token_usage_logs_non_negative",
        "token_usage_logs",
        "input_tokens >= 0 AND output_tokens >= 0 AND cached_input_tokens >= 0 "
        "AND cache_creation_tokens >= 0 AND reasoning_tokens >= 0 "
        "AND input_cost >= 0 AND output_cost >= 0 AND total_cost >= 0",
    )

    if is_pg:
        deploy_uqs = {uq["name"] for uq in sa.inspect(bind).get_unique_constraints("deployments")}
        if "deployments_project_id_key" in deploy_uqs and "uq_deployments_project_id" not in deploy_uqs:
            op.execute(
                "ALTER TABLE deployments RENAME CONSTRAINT deployments_project_id_key TO uq_deployments_project_id"
            )


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        deploy_uqs = {uq["name"] for uq in sa.inspect(bind).get_unique_constraints("deployments")}
        if "uq_deployments_project_id" in deploy_uqs and "deployments_project_id_key" not in deploy_uqs:
            op.execute(
                "ALTER TABLE deployments RENAME CONSTRAINT uq_deployments_project_id TO deployments_project_id_key"
            )

    op.drop_constraint("ck_token_usage_logs_non_negative", "token_usage_logs", type_="check")
    for col_name in ("reasoning_tokens", "cache_creation_tokens", "cached_input_tokens"):
        op.drop_column("token_usage_logs", col_name)

    for tbl_name, ck_name in (
        ("clarify_sessions", "ck_clarify_sessions_doc_key"),
        ("analysis_reports", "ck_analysis_reports_doc_key"),
        ("checklists", "ck_checklists_doc_key"),
        ("chat_messages", "ck_chat_messages_doc_key"),
    ):
        op.drop_constraint(ck_name, tbl_name, type_="check")
    op.drop_index("ix_chat_messages_pending_proposals", table_name="chat_messages")
    op.drop_constraint("ck_chat_messages_proposal_status", "chat_messages", type_="check")
    op.drop_column("chat_messages", "proposal_status")

    for tbl_name, old_fk_name, new_fk_name in (
        ("clarify_sessions", "clarify_sessions_spec_id_fkey", "fk_clarify_sessions_spec_project_specs"),
        ("analysis_reports", "analysis_reports_spec_id_fkey", "fk_analysis_reports_spec_project_specs"),
        ("checklists", "checklists_spec_id_fkey", "fk_checklists_spec_project_specs"),
        ("chat_messages", "chat_messages_spec_id_fkey", "fk_chat_messages_spec_project_specs"),
        ("documents", "documents_spec_id_fkey", "fk_documents_spec_project_specs"),
    ):
        op.drop_constraint(new_fk_name, tbl_name, type_="foreignkey")
        op.create_foreign_key(old_fk_name, tbl_name, "specs", ["spec_id"], ["id"], ondelete="CASCADE")
    op.drop_constraint("uq_specs_id_project", "specs", type_="unique")

    for tbl_name, fk_name in (
        ("token_usage_logs", "fk_token_usage_logs_user_id_users"),
        ("chat_messages", "fk_chat_messages_user_id_users"),
        ("agent_configs", "fk_agent_configs_user_id_users"),
        ("api_keys", "fk_api_keys_user_id_users"),
        ("projects", "fk_projects_owner_id_users"),
    ):
        op.drop_constraint(fk_name, tbl_name, type_="foreignkey")

    op.drop_index("uq_agent_configs_project_user_slot", table_name="agent_configs")
    op.drop_index("uq_agent_configs_global_user_slot", table_name="agent_configs")
    op.drop_constraint("fk_agent_configs_project_id_projects", "agent_configs", type_="foreignkey")
    if is_pg:
        op.execute(
            """
            UPDATE agent_configs
            SET slot_key = 'project_' || project_id::text || '.' || slot_key
            WHERE project_id IS NOT NULL;
            """
        )
    op.drop_column("agent_configs", "project_id")
    op.create_unique_constraint("agent_configs_user_slot_unique", "agent_configs", ["user_id", "slot_key"])

    op.add_column("documents", sa.Column("tokens_used", sa.BigInteger(), nullable=False, server_default="0"))
    op.drop_index("uq_projects_owner_name", table_name="projects")
    op.drop_index("ix_projects_owner_updated_at", table_name="projects")
    op.add_column("projects", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "projects_owner_active_idx",
        "projects",
        ["owner_id", "updated_at"],
        unique=False,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.drop_index("uq_users_email_lower", table_name="users")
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
    op.execute(
        "INSERT INTO profiles (id, email, display_name, avatar_url, role, created_at, updated_at) "
        "SELECT id, email, display_name, avatar_url, role, created_at, updated_at FROM users"
    )
    op.drop_column("users", "avatar_url")
    op.drop_column("users", "display_name")
