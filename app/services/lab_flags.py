"""Results that are still High or Low.

Kept apart from `app.services.lab` because the consultation reads it too (to ask
for a fresh test report before signing), and `lab` already imports the
consultation service.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.clinical import LabOrder
from app.models.enums import LabOrderStatus

#: Findings read off an image — "proximity to the nerve: high" — are not levels a
#: doctor asks for a fresh blood test on, so they never make a patient flagged.
NOT_LEVELS = {"imaging"}


def _clean(value: object) -> str:
    return str(value or "").strip()


async def flagged_results(
    session: AsyncSession, tenant_id: uuid.UUID, patient_id: uuid.UUID
) -> list[dict]:
    """The analytes whose latest verified result for this patient is High or Low.

    Judged on this clinic's own lab alone: a result is the one from the most
    recently verified order that reported that analyte, so a repeat test that comes
    back Normal clears the flag by itself and nobody has to say so. Each carries the
    test it came from (`test_code`, `test_name`, `panel`).

    The caller has the clinic bound.
    """
    latest: dict[str, tuple[str, dict]] = {}  # analyte (lower-case) -> (verified at, result)
    orders = (
        await session.execute(
            select(LabOrder).where(
                LabOrder.tenant_id == tenant_id,
                LabOrder.patient_id == patient_id,
                LabOrder.status == LabOrderStatus.VERIFIED,
            )
        )
    ).scalars()
    for order in orders:
        if _clean(order.panel).lower() in NOT_LEVELS:
            continue
        stamp = order.verified_at or order.resulted_at or order.ordered_at
        when = stamp.isoformat() if stamp else ""  # to the second: same-day orders still have an order
        for line in order.results or []:
            analyte = _clean(line.get("analyte"))
            if not analyte:
                continue
            key = analyte.lower()
            if key in latest and latest[key][0] > when:
                continue
            latest[key] = (when, {
                "analyte": analyte, "value": _clean(line.get("value")), "unit": _clean(line.get("unit")),
                "reference": _clean(line.get("reference")), "flag": _clean(line.get("flag")) or "normal",
                "test_code": order.test_code, "test_name": order.test_name, "panel": order.panel,
                "date": when[:10],
            })

    flagged = [result for _, result in latest.values() if result["flag"] in {"high", "low"}]
    return sorted(flagged, key=lambda r: r["analyte"].lower())
