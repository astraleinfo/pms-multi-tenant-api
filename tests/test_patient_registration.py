"""Dental registration: a changeable registration date, and the new medical-history answers."""

from __future__ import annotations

from datetime import date, timedelta

from tests.conftest import sign_in


async def _today(signed) -> date:
    return date.fromisoformat((await signed.get("/v1/tenant")).json()["today"])


def _body(name: str, **extra) -> dict:
    return {"full_name": name, "dob": "1990-01-01", "sex": "female", "phone": "9845012399", **extra}


async def test_a_dental_patient_can_be_registered_on_an_earlier_day(northgate):
    when = (await _today(northgate)) - timedelta(days=400)
    made = await northgate.post("/v1/patients", json=_body("Registered Long Ago", registered_at=when.isoformat()))
    assert made.status_code == 201, made.text
    assert made.json()["registered_at"] == when.isoformat()


async def test_without_a_date_the_patient_registers_today(northgate):
    made = await northgate.post("/v1/patients", json=_body("Registered Today"))
    assert made.json()["registered_at"] == (await _today(northgate)).isoformat()


async def test_the_registration_date_cannot_be_in_the_future(northgate):
    tomorrow = (await _today(northgate)) + timedelta(days=1)
    refused = await northgate.post("/v1/patients", json=_body("Tomorrow", registered_at=tomorrow.isoformat()))
    assert refused.status_code == 422
    assert "future" in refused.text


async def test_the_registration_date_of_a_saved_patient_can_be_corrected(northgate):
    made = (await northgate.post("/v1/patients", json=_body("Correct My Date"))).json()
    when = (await _today(northgate)) - timedelta(days=30)

    moved = await northgate.patch(f"/v1/patients/{made['id']}", json={"registered_at": when.isoformat()})
    assert moved.status_code == 200, moved.text
    assert moved.json()["registered_at"] == when.isoformat()

    forward = await northgate.patch(
        f"/v1/patients/{made['id']}",
        json={"registered_at": ((await _today(northgate)) + timedelta(days=1)).isoformat()},
    )
    assert forward.status_code == 422


async def test_another_clinic_cannot_set_a_registration_date(client):
    clearview = await sign_in(client, "clearview_admin")
    refused = await clearview.post(
        "/v1/patients", json=_body("Not Allowed", registered_at=(await _today(clearview)).isoformat())
    )
    assert refused.status_code == 422


async def test_the_medical_history_answers_are_kept_with_the_patient(northgate):
    made = await northgate.post("/v1/patients", json=_body(
        "With History",
        clinical_ext={
            "occupation": "Teacher",
            "chronic_illness": True, "chronic_illness_details": "Type 2 diabetes",
            "major_surgeries": False,
            "medications": True, "medications_details": "Metformin 500 mg",
            "previous_treatments": "Root canal, upper left, 2021",
        },
    ))
    assert made.status_code == 201, made.text
    ext = made.json()["clinical_ext"]
    assert ext["occupation"] == "Teacher"
    assert ext["chronic_illness"] is True and ext["chronic_illness_details"] == "Type 2 diabetes"
    assert ext["major_surgeries"] is False  # an explicit "no" is kept, not dropped
    assert ext["medications_details"] == "Metformin 500 mg"
    assert ext["previous_treatments"].startswith("Root canal")
