"""patient report files: outside reports a patient brings to a consultation

`patient_report_files` holds a report done at another lab, filed against the
patient so the doctor can open it at the visit — a document, not a result. Held
like a lab attachment (the bytes in the row, or in S3 under `storage_key`).
Tenant-owned, under the same forced row-level security as every other clinical
table.

Nothing is backfilled, and dropping the table loses only these files.

Revision ID: 0040_patient_report_files
Revises: 0039_analyte_options
Create Date: 2026-11-24 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0040_patient_report_files"
down_revision = "0039_analyte_options"
branch_labels = None
depends_on = None

CURRENT = "nullif(current_setting('app.tenant_id', true), '')::uuid"
APP_ROLE = "pms_app"
#: read by `test_every_tenant_owned_table_has_a_policy`
OWNED_TABLES = ["patient_report_files"]


def _uuid(name: str, *args, **kw) -> sa.Column:
    return sa.Column(name, postgresql.UUID(as_uuid=True), *args, **kw)


def upgrade() -> None:
    op.create_table(
        "patient_report_files",
        _uuid("id", primary_key=True),
        _uuid("tenant_id", sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        _uuid("patient_id", sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("analyte", sa.String(120), nullable=False, server_default=""),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        _uuid("uploaded_by", sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=True),
        sa.Column("storage_key", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("size_bytes > 0", name="ck_patient_report_size"),
        sa.CheckConstraint("data IS NOT NULL OR storage_key IS NOT NULL", name="ck_patient_report_stored"),
    )
    op.create_index("ix_patient_report_files_tenant_id", "patient_report_files", ["tenant_id"])
    op.create_index("ix_patient_report_files_tenant_id_id", "patient_report_files", ["tenant_id", "id"])
    op.create_index(
        "ix_patient_report_files_patient", "patient_report_files", ["tenant_id", "patient_id", "uploaded_at"]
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
    op.drop_table("patient_report_files")
