"""dental clinics can order a blood sugar and a biopsy

Two tests added to the shared catalogue for the dental clinical type only:
`BS` (Blood sugar, under Haematology) and `BIOPSY` (Biopsy, under
Microbiology). They are in the catalogue so a dental clinic can price them —
"import the catalogue" on the price list only offers what is in this table.

How a dental clinic's lab picker names and files the tests it shares with the
other clinics (a "Complete blood count", the biochemistry tests under
Haematology) is presentation and lives in the web app's catalogue; the test
codes, and so every stored order and price, are the same for every clinic.

Rows already present are left alone.

Revision ID: 0038_dental_lab_tests
Revises: 0037_dental_allergies_question
Create Date: 2026-11-20 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0038_dental_lab_tests"
down_revision = "0037_dental_allergies_question"
branch_labels = None
depends_on = None

TESTS = [("BS", "Blood sugar", "Haematology"), ("BIOPSY", "Biopsy", "Microbiology")]

lab_tests = sa.table(
    "lab_tests",
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("panel", sa.String),
    sa.column("clinical_types", postgresql.JSONB),
)


def upgrade() -> None:
    bind = op.get_bind()
    for code, name, panel in TESTS:
        if bind.execute(sa.select(lab_tests.c.code).where(lab_tests.c.code == code)).first():
            continue
        op.execute(lab_tests.insert().values(code=code, name=name, panel=panel, clinical_types=["dental"]))


def downgrade() -> None:
    op.execute(lab_tests.delete().where(lab_tests.c.code.in_([t[0] for t in TESTS])))
