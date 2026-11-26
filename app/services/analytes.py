"""The lab result-entry pick-list: a starting set of analytes per clinical type,
plus whatever each clinic has added.

Only dental has a starting set. For every other clinical type the list is just
that clinic's own additions, and the result form keeps its plain text box.

Each analyte carries the unit and reference range it is usually reported with, so
picking one fills the row. A result is still stored on the lab order as text; the
list is a convenience for typing it, so editing it never rewrites a result.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed
from app.models.clinical import AnalyteOption
from app.models.tenancy import Tenant

MAX_LABEL = 120
MAX_UNIT = 40
MAX_REFERENCE = 120

#: (analyte, unit, reference) — most-used first, the order the picker opens in.
#: Typical adult ranges; a lab that reports differently changes the row, or adds its own.
DEFAULT_ANALYTES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "dental": (
        ("Haemoglobin", "g/dL", "13.0–17.0"),
        ("White cell count", "10⁹/L", "4.0–11.0"),
        ("Platelets", "10⁹/L", "150–400"),
        ("Random blood sugar", "mg/dL", "70–140"),
        ("Fasting blood sugar", "mg/dL", "70–100"),
        ("Post-prandial blood sugar", "mg/dL", "70–140"),
        ("HbA1c", "mmol/mol", "20–41"),
        ("Bleeding time", "min", "1–3"),
        ("Clotting time", "min", "4–10"),
        ("Prothrombin time (PT)", "s", "11–13.5"),
        ("INR", "", "0.8–1.2"),
        ("Red cell count", "10¹²/L", "4.5–5.5"),
        ("Haematocrit (PCV)", "%", "40–50"),
        ("MCV", "fL", "83–101"),
        ("Neutrophils", "%", "40–80"),
        ("Lymphocytes", "%", "20–40"),
        ("ESR", "mm/hr", "0–20"),
        ("C-reactive protein", "mg/L", "< 5"),
        ("HBsAg", "", "Non-reactive"),
        ("HIV I & II", "", "Non-reactive"),
        ("HCV", "", "Non-reactive"),
    ),
}


def clean(label: str) -> str:
    """One spelling of whitespace: trimmed, runs of spaces collapsed."""
    return re.sub(r"\s+", " ", label or "").strip()


def _entry(label: str, unit: str, reference: str, *, custom: bool) -> dict:
    return {"label": label, "unit": unit, "reference": reference, "custom": custom}


async def options_for(session: AsyncSession, tenant: Tenant) -> list[dict]:
    """The starting list, then this clinic's own additions in the order they were
    made. The caller has the clinic bound."""
    defaults = DEFAULT_ANALYTES.get(tenant.clinical_type, ())
    seen = {d[0].lower() for d in defaults}
    out = [_entry(*d, custom=False) for d in defaults]
    rows = (
        await session.execute(
            select(AnalyteOption.label, AnalyteOption.unit, AnalyteOption.reference).order_by(
                AnalyteOption.created_at
            )
        )
    ).all()
    for label, unit, reference in rows:
        if label.lower() not in seen:
            seen.add(label.lower())
            out.append(_entry(label, unit, reference, custom=True))
    return out


async def add_option(
    session: AsyncSession, tenant: Tenant, raw: str, unit: str = "", reference: str = ""
) -> dict:
    """Add an analyte to this clinic's list, or return the one already there —
    adding the same words twice, in any capitalisation, is picking it, not an
    error. The unit and reference are kept for a new one, so the next row that
    picks it is filled in. The caller has the clinic bound."""
    label = clean(raw)
    unit, reference = clean(unit), clean(reference)
    if not label:
        raise ValidationFailed("Type the analyte to add.")
    if len(label) > MAX_LABEL:
        raise ValidationFailed(f"An analyte name is limited to {MAX_LABEL} characters.")
    if len(unit) > MAX_UNIT or len(reference) > MAX_REFERENCE:
        raise ValidationFailed("That unit or reference range is too long.")

    for name, d_unit, d_ref in DEFAULT_ANALYTES.get(tenant.clinical_type, ()):
        if name.lower() == label.lower():
            return _entry(name, d_unit, d_ref, custom=False)

    lookup = select(AnalyteOption.label, AnalyteOption.unit, AnalyteOption.reference).where(
        func.lower(AnalyteOption.label) == label.lower()
    )
    found = (await session.execute(lookup)).first()
    if found is not None:
        return _entry(*found, custom=True)

    try:
        async with session.begin_nested():
            session.add(AnalyteOption(tenant_id=tenant.id, label=label, unit=unit, reference=reference))
            await session.flush()
    except IntegrityError:
        # Two technicians added it in the same moment; the other one won.
        found = (await session.execute(lookup)).one()
        return _entry(*found, custom=True)
    return _entry(label, unit, reference, custom=True)
