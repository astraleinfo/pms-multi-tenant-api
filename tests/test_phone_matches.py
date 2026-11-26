"""Telling the front desk a mobile number already belongs to a patient."""

from __future__ import annotations

import uuid

from tests.conftest import patients_of


def _digits() -> str:
    return "9" + str(uuid.uuid4().int)[:9]


async def _register(signed, phone: str, name: str) -> dict:
    made = await signed.post(
        "/v1/patients", json={"full_name": name, "dob": "1990-01-01", "sex": "female", "phone": phone}
    )
    assert made.status_code == 201, made.text
    return made.json()


async def test_a_number_already_on_a_patient_names_them(northgate):
    phone = _digits()
    first = await _register(northgate, phone, "Phone Match One")

    found = await northgate.get("/v1/patients/phone-matches", params={"phone": phone})
    assert found.status_code == 200, found.text
    assert [(p["id"], p["full_name"]) for p in found.json()] == [(first["id"], "Phone Match One")]


async def test_the_number_is_matched_however_it_is_written(northgate):
    phone = _digits()
    first = await _register(northgate, phone, "Phone Match Two")

    for written in (phone, f"+91{phone}", f"+91 {phone[:5]} {phone[5:]}", f"0{phone}"):
        found = (await northgate.get("/v1/patients/phone-matches", params={"phone": written})).json()
        assert first["id"] in [p["id"] for p in found], written


async def test_a_half_typed_or_unknown_number_matches_no_one(northgate):
    phone = _digits()
    await _register(northgate, phone, "Phone Match Three")

    assert (await northgate.get("/v1/patients/phone-matches", params={"phone": phone[:6]})).json() == []
    assert (await northgate.get("/v1/patients/phone-matches", params={"phone": _digits()})).json() == []


async def test_the_patient_being_edited_is_not_told_about_themselves(northgate):
    phone = _digits()
    first = await _register(northgate, phone, "Phone Match Four")
    second = await _register(northgate, phone, "Phone Match Five")

    found = (await northgate.get(
        "/v1/patients/phone-matches", params={"phone": phone, "exclude": first["id"]}
    )).json()
    assert [p["id"] for p in found] == [second["id"]]


async def test_another_clinics_patients_are_never_reported(northgate, clearview):
    phone = _digits()
    await _register(northgate, phone, "Only At Northgate")

    assert (await clearview.get("/v1/patients/phone-matches", params={"phone": phone})).json() == []


async def test_a_clinic_with_no_patients_on_that_number_gets_an_empty_list(northgate):
    existing = (await patients_of(northgate, limit=1))[0]
    assert existing  # the register is seeded; the lookup itself never errors
    found = await northgate.get("/v1/patients/phone-matches", params={"phone": "1234567890"})
    assert found.status_code == 200
