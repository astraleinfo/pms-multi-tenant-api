"""encounters carry the treatment given

`encounters.treatment` — free text: what was done at the visit, beside the
diagnosis and the examination. Dental clinics' consultation form asks for it
and their PDF prints it; every other clinic's form never sends it, so their
rows hold the empty default and nothing about them changes.

Existing encounters get the empty string. Nothing is backfilled, and dropping
the column loses only what was typed into it.

Revision ID: 0035_encounter_treatment
Revises: 0034_complaint_options
Create Date: 2026-11-20 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0035_encounter_treatment"
down_revision = "0034_complaint_options"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("encounters", sa.Column("treatment", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("encounters", "treatment")
