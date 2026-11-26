"""dental clinics ask "Do you have any allergies?"

The patient's allergies are one common field, labelled "Known allergies" for
every clinic. A dental clinic's registration form asks it as a question, like
the paper form — so for the dental clinical type the field is overridden with
the question as its label, and the form, the record, the import sheet and the
printed record all say it the same way. The overriding row has the same
`field_key` (`allergies`), so the value is the same column it always was; the
common row, and so every other clinic, is untouched.

The id is the one the seed data gives the row (uuid5 of `field:fd-97`). A row
already there is left alone.

Revision ID: 0037_dental_allergies_question
Revises: 0036_dental_registration_fields
Create Date: 2026-11-20 00:00:00.000000
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0037_dental_allergies_question"
down_revision = "0036_dental_registration_fields"
branch_labels = None
depends_on = None

#: the seed loader's namespace — see `app.seed.loader.rid`
NAMESPACE = uuid.UUID("5f0f4d3a-6a6f-4c1e-9d2f-0f3c7b1a9e10")
ROW_ID = uuid.uuid5(NAMESPACE, "field:fd-97")

_field_scope = postgresql.ENUM(name="field_scope", create_type=False)
_field_entity = postgresql.ENUM(name="field_entity", create_type=False)
_field_type = postgresql.ENUM(name="field_type", create_type=False)

field_definitions = sa.table(
    "field_definitions",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("scope", _field_scope),
    sa.column("clinical_type", sa.String),
    sa.column("tenant_id", postgresql.UUID(as_uuid=True)),
    sa.column("entity", _field_entity),
    sa.column("field_key", sa.String),
    sa.column("label", sa.String),
    sa.column("type", _field_type),
    sa.column("required", sa.Boolean),
    sa.column("order", sa.Integer),
    sa.column("span", sa.Integer),
    sa.column("group", sa.String),
)


def upgrade() -> None:
    exists = op.get_bind().execute(
        sa.select(field_definitions.c.id).where(field_definitions.c.id == ROW_ID)
    ).first()
    if exists:
        return
    op.execute(
        field_definitions.insert().values(
            id=ROW_ID, scope="clinical_type", clinical_type="dental", tenant_id=None,
            entity="patient", field_key="allergies", label="Do you have any allergies?", type="text",
            required=False, order=80, span=2, group="Medical history",
        )
    )


def downgrade() -> None:
    op.execute(field_definitions.delete().where(field_definitions.c.id == ROW_ID))
