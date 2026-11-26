"""dental registration form: occupation, medical history, previous treatments

The paper registration form a dental clinic hands a new patient asks, beyond
the usual identity fields, for the occupation, three yes/no medical questions
(chronic illnesses, major surgeries, current medication — each with a line to
say what) and the previous dental treatments. They are declared once, as
`field_definitions` rows for the dental clinical type, and carried in the
patient's `clinical_ext` from then on, exactly like `bruxism` or `weight`.

A yes/no question and its "if yes, please specify" line are two fields: the
boolean, and a text field whose key is the boolean's key plus `_details`. The
registration form draws the pair as Yes / No boxes with the line appearing on
Yes; everything else reads them as the plain fields they are.

The ids are the ones the seed data gives these rows (uuid5 of `field:<id>`),
so a database migrated here and one seeded from scratch hold the same rows.
Nothing is backfilled: existing patients simply have none of these answers yet.
Rows already present are left alone, so this is safe to run on a seeded database.

Revision ID: 0036_dental_registration_fields
Revises: 0035_encounter_treatment
Create Date: 2026-11-20 00:00:00.000000
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0036_dental_registration_fields"
down_revision = "0035_encounter_treatment"
branch_labels = None
depends_on = None

#: the seed loader's namespace — see `app.seed.loader.rid`
NAMESPACE = uuid.UUID("5f0f4d3a-6a6f-4c1e-9d2f-0f3c7b1a9e10")

#: (seed id, key, label, type, order, span, group, help)
ROWS = [
    ("fd-23", "occupation", "Occupation", "text", 85, 1, "Patient information", None),
    ("fd-24", "chronic_illness", "Do you have any chronic illnesses?", "boolean", 100, 2, "Medical history", None),
    ("fd-25", "chronic_illness_details", "Chronic illnesses — details", "text", 101, 2,
     "Medical history", "If yes, please specify"),
    ("fd-26", "major_surgeries", "Have you had any major surgeries?", "boolean", 102, 2, "Medical history", None),
    ("fd-27", "major_surgeries_details", "Major surgeries — details", "text", 103, 2,
     "Medical history", "If yes, please specify"),
    ("fd-28", "medications", "Are you currently taking any medications?", "boolean", 104, 2,
     "Medical history", None),
    ("fd-29", "medications_details", "Medication name", "text", 105, 2, "Medical history", "Medication name"),
    ("fd-96", "previous_treatments", "Previous treatments (if any)", "text", 106, 2, "Dental history", None),
]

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
    sa.column("help", sa.String),
    sa.column("span", sa.Integer),
    sa.column("group", sa.String),
)


def _id(seed_id: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"field:{seed_id}")


def upgrade() -> None:
    for seed_id, key, label, kind, order, span, group, help_text in ROWS:
        row_id = _id(seed_id)
        exists = op.get_bind().execute(
            sa.select(field_definitions.c.id).where(field_definitions.c.id == row_id)
        ).first()
        if exists:
            continue
        op.execute(
            field_definitions.insert().values(
                id=row_id, scope="clinical_type", clinical_type="dental", tenant_id=None,
                entity="patient", field_key=key, label=label, type=kind, required=False,
                order=order, help=help_text, span=span, group=group,
            )
        )


def downgrade() -> None:
    op.execute(
        field_definitions.delete().where(field_definitions.c.id.in_([_id(r[0]) for r in ROWS]))
    )
