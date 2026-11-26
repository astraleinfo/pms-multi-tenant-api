"""A dental consultation can be dated on the day it happened — today or earlier, never later."""

from __future__ import annotations

from datetime import date, timedelta

from tests.conftest import patients_of


async def _today(signed) -> date:
    return date.fromisoformat((await signed.get("/v1/tenant")).json()["today"])


async def _patient(signed) -> dict:
    return (await patients_of(signed, limit=50))[0]


async def test_a_visit_can_be_recorded_for_an_earlier_day(northgate_doctor):
    today = await _today(northgate_doctor)
    when = today - timedelta(days=3)
    patient = await _patient(northgate_doctor)

    made = await northgate_doctor.post(
        "/v1/encounters",
        json={"patient_id": patient["id"], "chief_complaint": "Seen on Monday", "date": when.isoformat()},
    )
    assert made.status_code == 201, made.text
    assert made.json()["date"] == when.isoformat()


async def test_a_visit_cannot_be_dated_in_the_future(northgate_doctor):
    today = await _today(northgate_doctor)
    patient = await _patient(northgate_doctor)

    refused = await northgate_doctor.post(
        "/v1/encounters",
        json={
            "patient_id": patient["id"], "chief_complaint": "Tomorrow",
            "date": (today + timedelta(days=1)).isoformat(),
        },
    )
    assert refused.status_code == 422
    assert "future" in refused.text


async def test_without_a_date_a_visit_is_today(northgate_doctor):
    patient = await _patient(northgate_doctor)
    made = await northgate_doctor.post(
        "/v1/encounters", json={"patient_id": patient["id"], "chief_complaint": "No date given"}
    )
    assert made.json()["date"] == (await _today(northgate_doctor)).isoformat()


async def test_the_date_of_a_saved_visit_can_be_moved_back_but_not_forward(northgate_doctor):
    today = await _today(northgate_doctor)
    patient = await _patient(northgate_doctor)
    made = (await northgate_doctor.post(
        "/v1/encounters", json={"patient_id": patient["id"], "chief_complaint": "Fix the day"}
    )).json()

    moved = await northgate_doctor.patch(
        f"/v1/encounters/{made['id']}", json={"date": (today - timedelta(days=2)).isoformat()}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["date"] == (today - timedelta(days=2)).isoformat()

    forward = await northgate_doctor.patch(
        f"/v1/encounters/{made['id']}", json={"date": (today + timedelta(days=1)).isoformat()}
    )
    assert forward.status_code == 422


async def test_signing_an_older_visit_never_makes_the_last_visit_older(northgate_doctor):
    today = await _today(northgate_doctor)
    patient = await _patient(northgate_doctor)

    recent = (await northgate_doctor.post(
        "/v1/encounters",
        json={"patient_id": patient["id"], "chief_complaint": "Recent", "sign": True,
              "date": (today - timedelta(days=1)).isoformat()},
    )).json()
    assert recent["status"] == "signed"
    after_recent = (await northgate_doctor.get(f"/v1/patients/{patient['id']}")).json()["last_visit"]

    await northgate_doctor.post(
        "/v1/encounters",
        json={"patient_id": patient["id"], "chief_complaint": "Older", "sign": True,
              "date": (today - timedelta(days=30)).isoformat()},
    )
    after_older = (await northgate_doctor.get(f"/v1/patients/{patient['id']}")).json()["last_visit"]

    assert after_older >= after_recent
