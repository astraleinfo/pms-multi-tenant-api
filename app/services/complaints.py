"""The chief-complaint pick-list: a starting set per clinical type, plus whatever
each clinic has added.

Only dental has a starting set. For every other clinical type the list is just
that clinic's own additions, and the consultation form keeps its plain text box.

The complaint itself is still stored on the encounter as text. The list is a
convenience for typing it, so editing the list never rewrites a record.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed
from app.models.clinical import ComplaintOption
from app.models.tenancy import Tenant

MAX_LABEL = 200

#: Most-used first — that is the order the picker opens in.
DEFAULT_COMPLAINTS: dict[str, tuple[str, ...]] = {
    "dental": (
        "Tooth pain",
        "Cold sensitivity",
        "Hot sensitivity",
        "Sensitivity to sweets",
        "Pain on biting or chewing",
        "Bleeding gums",
        "Swollen gums",
        "Swelling of the face",
        "Bad breath",
        "Loose tooth",
        "Broken or chipped tooth",
        "Food lodgement",
        "Hole or cavity in tooth",
        "Filling fell out",
        "Crown or cap loose",
        "Wisdom tooth pain",
        "Missing tooth, replacement",
        "Teeth cleaning, scaling",
        "Tooth discolouration, whitening",
        "Crooked or spaced teeth",
        "Denture problem",
        "Jaw pain or clicking",
        "Mouth ulcer",
        "Injury to tooth",
        "Routine check-up",
        "Follow-up after treatment",
    ),
}


def clean(label: str) -> str:
    """One spelling of whitespace: trimmed, runs of spaces collapsed."""
    return re.sub(r"\s+", " ", label or "").strip()


async def options_for(session: AsyncSession, tenant: Tenant) -> list[dict]:
    """The starting list, then this clinic's own additions in the order they
    were made. The caller has the clinic bound."""
    defaults = DEFAULT_COMPLAINTS.get(tenant.clinical_type, ())
    seen = {d.lower() for d in defaults}
    out = [{"label": d, "custom": False} for d in defaults]
    rows = (
        await session.execute(select(ComplaintOption.label).order_by(ComplaintOption.created_at))
    ).scalars()
    for label in rows:
        if label.lower() not in seen:
            seen.add(label.lower())
            out.append({"label": label, "custom": True})
    return out


async def add_option(session: AsyncSession, tenant: Tenant, raw: str) -> dict:
    """Add a complaint to this clinic's list, or return the one that is already
    there — adding the same words twice, in any capitalisation, is not an error,
    it is just picking it. The caller has the clinic bound."""
    label = clean(raw)
    if not label:
        raise ValidationFailed("Type the complaint to add.")
    if len(label) > MAX_LABEL:
        raise ValidationFailed(f"A complaint is limited to {MAX_LABEL} characters.")

    for default in DEFAULT_COMPLAINTS.get(tenant.clinical_type, ()):
        if default.lower() == label.lower():
            return {"label": default, "custom": False}

    existing = (
        await session.execute(
            select(ComplaintOption.label).where(func.lower(ComplaintOption.label) == label.lower())
        )
    ).scalar_one_or_none()
    if existing is not None:
        return {"label": existing, "custom": True}

    try:
        async with session.begin_nested():
            session.add(ComplaintOption(tenant_id=tenant.id, label=label))
            await session.flush()
    except IntegrityError:
        # Two doctors added it in the same moment; the other one won.
        found = (
            await session.execute(
                select(ComplaintOption.label).where(func.lower(ComplaintOption.label) == label.lower())
            )
        ).scalar_one()
        return {"label": found, "custom": True}
    return {"label": label, "custom": True}
