"""§3.4 — patient registration and search.

`tenant_id` is stamped from the authenticated session. A `tenant_id` in the
request body is rejected outright by the schema (`extra="forbid"`), and even if
one arrived it would never be read.
"""

from __future__ import annotations

import re
import uuid
from datetime import date

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, ValidationFailed
from app.models.clinical import Patient
from app.models.enums import FieldEntity
from app.models.tenancy import Tenant
from app.schemas.clinical import PatientIn, PatientPatch
from app.services import tenants as tenant_service


def _search(stmt: Select, term: str) -> Select:
    like = f"%{term.strip()}%"
    # Numbers are stored as ten bare digits; "98450 12345" should still find them.
    digits = re.sub(r"\D", "", term)
    phone_like = Patient.phone.ilike(like)
    if len(digits) >= 3 and digits != term.strip():
        phone_like = or_(phone_like, Patient.phone.ilike(f"%{digits}%"))
    return stmt.where(or_(Patient.full_name.ilike(like), Patient.mrn.ilike(like), phone_like))


# Only these can be sorted on, and the client names one rather than sending an
# expression — an ORDER BY is a query plan, not a free-text field.
SORTABLE = {
    "full_name": Patient.full_name,
    "mrn": Patient.mrn,
    "dob": Patient.dob,
    "registered_at": Patient.registered_at,
    "last_visit": Patient.last_visit,
}


async def list_patients(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    search: str | None = None,
    limit: int = 25,
    offset: int = 0,
    sort: str = "registered_at",
    descending: bool = True,
    seen_on: date | None = None,
    registered_since: date | None = None,
    with_allergies: bool | None = None,
) -> tuple[list[Patient], int]:
    """One page of the register, and how many rows the query matched.

    The count runs under the same tenant filter and the same policy as the page
    itself, so a total can never describe rows the caller may not read.
    """
    column = SORTABLE.get(sort, Patient.registered_at)
    order = column.desc().nulls_last() if descending else column.asc().nulls_last()

    base = select(Patient).where(Patient.tenant_id == tenant_id)
    if search:
        base = _search(base, search)
    if seen_on is not None:
        base = base.where(Patient.last_visit == seen_on)
    if registered_since is not None:
        base = base.where(Patient.registered_at >= registered_since)
    if with_allergies:
        # "None recorded" is what the register writes when there are none.
        base = base.where(
            Patient.allergies.isnot(None),
            func.lower(Patient.allergies).notlike("none%"),
        )

    total = (
        await session.execute(select(func.count()).select_from(base.subquery()))
    ).scalar() or 0

    rows = await session.execute(
        base.order_by(order, Patient.full_name, Patient.id).limit(limit).offset(offset)
    )
    return list(rows.scalars()), int(total)


#: The yes/no questions on a dental clinic's registration form, in the form's order.
#: Each is a boolean in `clinical_ext`; its "if yes, please specify" line is the same
#: key plus `_details`. Allergies are the register's own text column.
MEDICAL_QUESTIONS = ("chronic_illness", "major_surgeries", "medications")
ALLERGY_QUESTION = "Do you have any allergies?"
_NO_ALLERGIES = {"", "none", "none recorded", "nil", "nkda", "no known allergies"}


def medical_history(schema, patient: Patient) -> list[tuple[str, str]]:
    """The registration form's medical questions and this patient's answers, as
    `(question, answer)` for the printed record: "Yes — type 2 diabetes", "No",
    or "Not recorded" for a question never answered. Allergies come last."""
    ext = patient.clinical_ext or {}
    label = {d.field_key: d.label for d in schema}
    rows: list[tuple[str, str]] = []
    for key in MEDICAL_QUESTIONS:
        if key not in label:
            continue
        answer = ext.get(key)
        note = str(ext.get(f"{key}_details") or "").strip()
        if answer is True:
            text = f"Yes — {note}" if note else "Yes"
        elif answer is False:
            text = "No"
        else:
            text = "Not recorded"
        rows.append((label[key], text))
    allergies = (patient.allergies or "").strip()
    rows.append((ALLERGY_QUESTION, "No" if allergies.lower() in _NO_ALLERGIES else f"Yes — {allergies}"))
    return rows


async def patients_with_phone(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    phone: str,
    *,
    exclude: uuid.UUID | None = None,
    limit: int = 5,
) -> list[Patient]:
    """Patients in this clinic whose mobile number is this one.

    Compared on the last ten digits, so "+91 98450 12345", "98450 12345" and a
    number stored in either form all meet. Fewer than ten digits matches no one:
    a half-typed number is not yet a number. `exclude` is the patient being
    edited, so their own number does not warn them about themselves.
    """
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        return []
    stored = func.right(func.regexp_replace(Patient.phone, r"\D", "", "g"), 10)
    stmt = select(Patient).where(Patient.tenant_id == tenant_id, stored == digits[-10:])
    if exclude is not None:
        stmt = stmt.where(Patient.id != exclude)
    rows = await session.execute(stmt.order_by(Patient.registered_at, Patient.full_name).limit(limit))
    return list(rows.scalars())


async def get_patient(session: AsyncSession, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> Patient:
    """A patient in another clinic is reported as *not found* — a 403 would
    confirm the row exists somewhere."""
    row = (
        await session.execute(
            select(Patient).where(Patient.id == patient_id, Patient.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("No such patient.")
    return row


def _registration_day(tenant: Tenant, given: date | None, today: date) -> date | None:
    """The registration date a caller asked for, if the clinic may set one.

    Dental clinics record the day a patient first registered — an old patient
    being entered now was registered when they first came. Never in the future.
    Any other clinic's registration date is the day it is entered, and a request
    to set it is refused rather than quietly ignored."""
    if given is None:
        return None
    if tenant.clinical_type != "dental":
        raise ValidationFailed("The registration date cannot be set for this clinic.")
    if given > today:
        raise ValidationFailed("The registration date cannot be in the future.")
    return given


async def create_patient(
    session: AsyncSession, tenant: Tenant, payload: PatientIn, *, today: date
) -> Patient:
    registered_at = _registration_day(tenant, payload.registered_at, today) or today
    schema = await tenant_service.effective_schema(session, tenant, FieldEntity.PATIENT)
    clinical_ext = tenant_service.validate_dynamic_values(
        schema, FieldEntity.PATIENT, payload.clinical_ext
    )
    mrn = await tenant_service.next_mrn(session, tenant.id)

    patient = Patient(
        tenant_id=tenant.id,
        mrn=mrn,
        full_name=payload.full_name,
        dob=payload.dob,
        sex=payload.sex,
        phone=payload.phone,
        email=payload.email or None,
        address=payload.address or None,
        blood_group=payload.blood_group or None,
        allergies=payload.allergies or "None recorded",
        registered_at=registered_at,
        last_visit=None,
        clinical_ext=clinical_ext,
        tags=["First visit"],
    )
    session.add(patient)
    await session.flush()
    return patient


async def update_patient(
    session: AsyncSession, tenant: Tenant, patient_id: uuid.UUID, payload: PatientPatch,
    *, today: date,
) -> Patient:
    patient = await get_patient(session, tenant.id, patient_id)
    data = payload.model_dump(exclude_unset=True)

    # `registered_at: null` is "not given": the column cannot be empty.
    registered_at = _registration_day(tenant, data.pop("registered_at", None), today)
    if registered_at is not None:
        patient.registered_at = registered_at

    if "clinical_ext" in data and data["clinical_ext"] is not None:
        schema = await tenant_service.effective_schema(session, tenant, FieldEntity.PATIENT)
        merged = {**(patient.clinical_ext or {}), **data.pop("clinical_ext")}
        patient.clinical_ext = tenant_service.validate_dynamic_values(
            schema, FieldEntity.PATIENT, merged
        )
    else:
        data.pop("clinical_ext", None)

    for key, value in data.items():
        setattr(patient, key, value)

    await session.flush()
    return patient
