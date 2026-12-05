"""invoices can carry a discount

`invoices.discount` — an amount taken off what the patient owes, entered when the
bill is raised. It comes off the bill's total (lines plus tax), is never negative
(a check holds that) and is never more than the bill, which the application
enforces when it is entered and again when the totals are worked out.

Every existing invoice is zero: nothing about any bill already raised changes.
Dental clinics are the only ones the form offers it to; the column is the same
for every clinic and stays zero for the others.

Revision ID: 0041_invoice_discount
Revises: 0040_patient_report_files
Create Date: 2026-12-04 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0041_invoice_discount"
down_revision = "0040_patient_report_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("discount", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.create_check_constraint("ck_invoice_discount", "invoices", "discount >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_invoice_discount", "invoices", type_="check")
    op.drop_column("invoices", "discount")
