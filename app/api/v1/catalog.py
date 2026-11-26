"""Reference data and the one thing an unauthenticated visitor may ask:
*is there a clinic at this address?*
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TenantContext, current_tenant, db_session, host_tenant, require_permission
from app.core.permissions import Permission
from app.models.enums import TenantStatus
from app.models.tenancy import ClinicalType, LabTest, MedicineSuggestion
from app.schemas.common import ApiModel
from app.schemas.tenancy import ClinicalTypeOut
from app.services import analytes as analyte_service
from app.services import complaints as complaint_service
from app.services import platform as platform_service

router = APIRouter(tags=["catalog"])


class PublicTenantOut(ApiModel):
    """Just enough for a sign-in page to name the clinic. No staff, no
    counts, nothing about the people inside."""

    name: str
    slug: str
    clinical_type: str
    status: TenantStatus


class PublicSettingsOut(ApiModel):
    """Only what a clinic that can't self-serve needs to know: who to ask.
    Nothing else on `platform_settings` is public."""

    support_email: str
    support_phone: str
    support_hours: str


class LabTestOut(ApiModel):
    code: str
    name: str
    panel: str


class MedicineOut(ApiModel):
    medicine: str
    strength: str
    dosage: str
    frequency: str
    duration: str


class ComplaintOut(ApiModel):
    label: str
    #: false for the starting list, true for one this clinic added
    custom: bool


class ComplaintIn(ApiModel):
    label: str


class AnalyteOut(ApiModel):
    label: str
    unit: str
    reference: str
    #: false for the starting list, true for one this clinic added
    custom: bool


class AnalyteIn(ApiModel):
    label: str
    unit: str = ""
    reference: str = ""


@router.get("/public/tenant", response_model=PublicTenantOut)
async def public_tenant(tenant=Depends(host_tenant)) -> PublicTenantOut:
    return PublicTenantOut(
        name=tenant.name, slug=tenant.slug, clinical_type=tenant.clinical_type, status=tenant.status
    )


@router.get("/public/settings", response_model=PublicSettingsOut)
async def public_settings(
    session: AsyncSession = Depends(db_session, scope="function"),
) -> PublicSettingsOut:
    row = await platform_service.get_platform_settings(session)
    return PublicSettingsOut(
        support_email=row.support_email, support_phone=row.support_phone, support_hours=row.support_hours,
    )


@router.get("/catalog/clinical-types", response_model=list[ClinicalTypeOut])
async def clinical_types(
    session: AsyncSession = Depends(db_session, scope="function"),
) -> list[ClinicalTypeOut]:
    rows = (await session.execute(select(ClinicalType).order_by(ClinicalType.label))).scalars()
    return [ClinicalTypeOut.of(c) for c in rows]


@router.get("/catalog/lab-tests", response_model=list[LabTestOut])
async def lab_tests(ctx: TenantContext = Depends(current_tenant)) -> list[LabTestOut]:
    """Filtered to this clinic's discipline — a dental practice is not offered
    a visual field test."""
    rows = (await ctx.session.execute(select(LabTest).order_by(LabTest.panel, LabTest.name))).scalars()
    return [
        LabTestOut(code=t.code, name=t.name, panel=t.panel)
        for t in rows
        if not t.clinical_types or ctx.tenant.clinical_type in t.clinical_types
    ]


@router.get("/catalog/complaints", response_model=list[ComplaintOut])
async def complaints(ctx: TenantContext = Depends(current_tenant)) -> list[ComplaintOut]:
    """The chief-complaint pick-list for this clinic: the starting set for its
    clinical type (dental only, for now), then what the clinic has added."""
    return [ComplaintOut(**o) for o in await complaint_service.options_for(ctx.session, ctx.tenant)]


@router.post("/catalog/complaints", response_model=ComplaintOut, status_code=status.HTTP_201_CREATED)
async def add_complaint(
    payload: ComplaintIn,
    ctx: TenantContext = Depends(require_permission(Permission.ENCOUNTER_WRITE)),
) -> ComplaintOut:
    """Add a complaint to this clinic's list. Whoever can write a consultation
    can add one — it is part of writing it."""
    return ComplaintOut(**await complaint_service.add_option(ctx.session, ctx.tenant, payload.label))


@router.get("/catalog/analytes", response_model=list[AnalyteOut])
async def analytes(ctx: TenantContext = Depends(current_tenant)) -> list[AnalyteOut]:
    """The lab result-entry pick-list for this clinic: the starting set for its
    clinical type (dental only, for now), then what the clinic has added."""
    return [AnalyteOut(**o) for o in await analyte_service.options_for(ctx.session, ctx.tenant)]


@router.post("/catalog/analytes", response_model=AnalyteOut, status_code=status.HTTP_201_CREATED)
async def add_analyte(
    payload: AnalyteIn,
    ctx: TenantContext = Depends(require_permission(Permission.LAB_RESULT)),
) -> AnalyteOut:
    """Add an analyte to this clinic's list. Whoever can enter results can add
    one — it is part of entering them."""
    return AnalyteOut(**await analyte_service.add_option(
        ctx.session, ctx.tenant, payload.label, payload.unit, payload.reference
    ))


@router.get("/catalog/medicines", response_model=list[MedicineOut])
async def medicines(ctx: TenantContext = Depends(current_tenant)) -> list[MedicineOut]:
    rows = (
        await ctx.session.execute(select(MedicineSuggestion).order_by(MedicineSuggestion.medicine))
    ).scalars()
    return [
        MedicineOut(
            medicine=m.medicine, strength=m.strength, dosage=m.dosage,
            frequency=m.frequency, duration=m.duration,
        )
        for m in rows
        if not m.clinical_types or ctx.tenant.clinical_type in m.clinical_types
    ]
