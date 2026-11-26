"""dental orthodontic history becomes free text

`ortho_history` was a five-way select (None, Braces — completed, Braces — in
treatment, Aligners, Retainer only). Clinics' real histories do not fit five
boxes — "braces in 2012", "braces during school" — and a select rejects
anything else, on import and on every later edit of the patient, because an
update revalidates the whole `clinical_ext`.

It is a text field now, optional as before: blank stays blank and raises
nothing. Existing values are plain strings that stay valid as text, so no
patient data is rewritten. Dental clinics only — the row is the shared
`clinical_type = dental` definition, and no other clinical type has this key.

Downgrade restores the select. Any free-text value typed in the meantime
would then be rejected on the next edit of that patient, so it is only safe
before such values exist.

Revision ID: 0033_ortho_history_free_text
Revises: 0032_platform_logo
Create Date: 2026-11-19 00:00:00.000000
"""

from __future__ import annotations

import json

import sqlalchemy as sa

from alembic import op

revision = "0033_ortho_history_free_text"
down_revision = "0032_platform_logo"
branch_labels = None
depends_on = None

_OPTIONS = ["None", "Braces — completed", "Braces — in treatment", "Aligners", "Retainer only"]

_WHERE = (
    "scope = 'clinical_type' AND clinical_type = 'dental' "
    "AND entity = 'patient' AND field_key = 'ortho_history'"
)


def upgrade() -> None:
    op.execute(f"UPDATE field_definitions SET type = 'text', options = NULL WHERE {_WHERE}")


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            f"UPDATE field_definitions SET type = 'select', options = CAST(:options AS jsonb) WHERE {_WHERE}"
        ),
        {"options": json.dumps(_OPTIONS, ensure_ascii=False)},
    )
