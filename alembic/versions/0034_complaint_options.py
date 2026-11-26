"""complaint options: a clinic's own additions to the chief-complaint list

`complaint_options` holds only the complaints a clinician typed and added in
the consultation picker, one list per clinic. The starting list for a clinical
type is code, not rows, so it can grow without a migration. Tenant-owned, under
the same forced row-level security as every other clinical table.

A complaint stays plain text on the encounter, so nothing is backfilled and
dropping this table loses no clinical record — only the clinics' shortcuts.

Revision ID: 0034_complaint_options
Revises: 0033_ortho_history_free_text
Create Date: 2026-11-20 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0034_complaint_options"
down_revision = "0033_ortho_history_free_text"
branch_labels = None
depends_on = None

CURRENT = "nullif(current_setting('app.tenant_id', true), '')::uuid"
APP_ROLE = "pms_app"
#: read by `test_every_tenant_owned_table_has_a_policy`
OWNED_TABLES = ["complaint_options"]


def _uuid(name: str, *args, **kw) -> sa.Column:
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)


def upgrade() -> None:
    op.create_table(
        "complaint_options",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("length(btrim(label)) > 0", name="ck_complaint_option_label"),
    )
    op.create_index("ix_complaint_options_tenant_id", "complaint_options", ["tenant_id"])
    op.create_index("ix_complaint_options_tenant_id_id", "complaint_options", ["tenant_id", "id"])
    op.create_index(
        "uq_complaint_options_label", "complaint_options", ["tenant_id", sa.text("lower(label)")], unique=True
    )

    for table in OWNED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
                USING (tenant_id = {CURRENT})
                WITH CHECK (tenant_id = {CURRENT})
            """
        )
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                    EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}';
                END IF;
            END
            $$;
            """
        )


def downgrade() -> None:
    op.drop_table("complaint_options")
