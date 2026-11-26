"""Outside reports a patient brings to a visit.

A blood test done at another lab is not a result in this system: only the clinic's
own verified lab results are, and they are what decides whether an analyte is
flagged. An outside report is a document — filed against the patient so the doctor
can open it while deciding the treatment, and nothing more. It never changes a flag.

Held and guarded like a lab attachment (`app/services/lab.py`): a size limit, a
short list of file types, a name stripped of anything that could steer a download,
the bytes in the row or in S3, and a read only through the patient's own row.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.errors import NotFound, ValidationFailed
from app.models.clinical import PatientReportFile
from app.services import storage
from app.services.lab import ALLOWED_CONTENT_TYPES, MAX_ATTACHMENT_BYTES, _safe_filename


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def list_files(
    session: AsyncSession, tenant_id: uuid.UUID, patient_id: uuid.UUID
) -> list[PatientReportFile]:
    """Everything filed for one patient, newest first — names and sizes, not the bytes."""
    rows = await session.execute(
        select(PatientReportFile)
        .where(PatientReportFile.tenant_id == tenant_id, PatientReportFile.patient_id == patient_id)
        .order_by(PatientReportFile.uploaded_at.desc())
    )
    return list(rows.scalars())


async def get_file(
    session: AsyncSession, tenant_id: uuid.UUID, patient_id: uuid.UUID, file_id: uuid.UUID
) -> PatientReportFile:
    """One file's row with its bytes loaded. Reached through the patient, so the
    tenant check that protects the patient protects the file."""
    row = (
        await session.execute(
            select(PatientReportFile)
            .options(undefer(PatientReportFile.data))
            .where(
                PatientReportFile.id == file_id,
                PatientReportFile.tenant_id == tenant_id,
                PatientReportFile.patient_id == patient_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("No such report.")
    return row


async def add_file(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    patient_id: uuid.UUID,
    *,
    analyte: str,
    filename: str,
    content_type: str,
    data: bytes,
    actor_id: uuid.UUID,
) -> PatientReportFile:
    if not data:
        raise ValidationFailed("That file is empty.")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValidationFailed(
            f"Files are limited to {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.",
            details={"size_bytes": len(data), "limit_bytes": MAX_ATTACHMENT_BYTES},
        )
    kind = (content_type or "").split(";")[0].strip().lower() or "application/octet-stream"
    if kind not in ALLOWED_CONTENT_TYPES:
        raise ValidationFailed(
            "A report has to be a PDF, an image, or a plain-text or CSV file.",
            details={"content_type": kind},
        )

    # The object goes up before the row goes in, so a row never names a file that is
    # not there; if the row then fails, the object is taken back out.
    file_id = uuid.uuid4()
    key: str | None = None
    if storage.uses_s3():
        key = storage.report_object_key(tenant_id=tenant_id, patient_id=patient_id, file_id=file_id)
        await storage.put(key, data, kind)

    row = PatientReportFile(
        id=file_id, tenant_id=tenant_id, patient_id=patient_id, analyte=" ".join(analyte.split())[:120],
        filename=_safe_filename(filename), content_type=kind, size_bytes=len(data),
        uploaded_at=_now(), uploaded_by=actor_id, data=None if key else data, storage_key=key,
    )
    session.add(row)
    try:
        await session.flush()
    except Exception:
        if key:
            await storage.delete(key)
        raise
    return row


async def file_bytes(row: PatientReportFile) -> bytes:
    """The file itself, from wherever the row says it is."""
    if row.storage_key:
        return await storage.get(row.storage_key)
    if row.data is None:
        raise NotFound("That report has no file.")  # the check constraint makes this unreachable
    return row.data


async def delete_file(
    session: AsyncSession, tenant_id: uuid.UUID, patient_id: uuid.UUID, file_id: uuid.UUID
) -> None:
    row = await get_file(session, tenant_id, patient_id, file_id)
    key = row.storage_key
    await session.delete(row)
    await session.flush()
    if key:
        storage.delete_after_commit(session, key)
