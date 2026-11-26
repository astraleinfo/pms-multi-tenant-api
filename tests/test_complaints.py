"""The chief-complaint pick-list: a dental starting set, plus a clinic's own additions."""

from __future__ import annotations

import uuid

from app.services.complaints import DEFAULT_COMPLAINTS
from tests.conftest import sign_in


def _tag() -> str:
    return uuid.uuid4().hex[:8]


async def test_a_dental_clinic_starts_with_the_common_complaints(northgate):
    response = await northgate.get("/v1/catalog/complaints")
    assert response.status_code == 200, response.text
    labels = [o["label"] for o in response.json()]
    assert labels[: len(DEFAULT_COMPLAINTS["dental"])] == list(DEFAULT_COMPLAINTS["dental"])
    assert "Cold sensitivity" in labels
    assert all(o["custom"] is False for o in response.json()[: len(DEFAULT_COMPLAINTS["dental"])])


async def test_a_complaint_a_doctor_adds_joins_that_clinics_list(northgate, northgate_doctor):
    label = f"Gum recession {_tag()}"
    added = await northgate_doctor.post("/v1/catalog/complaints", json={"label": f"  {label}  "})
    assert added.status_code == 201, added.text
    assert added.json() == {"label": label, "custom": True}

    listed = (await northgate.get("/v1/catalog/complaints")).json()
    assert {"label": label, "custom": True} in listed


async def test_adding_the_same_words_again_is_picking_them_not_an_error(northgate_doctor, northgate):
    label = f"Clicking jaw {_tag()}"
    await northgate_doctor.post("/v1/catalog/complaints", json={"label": label})
    again = await northgate_doctor.post("/v1/catalog/complaints", json={"label": label.upper()})
    assert again.status_code == 201
    assert again.json()["label"] == label  # the spelling that was there first

    listed = [o["label"] for o in (await northgate.get("/v1/catalog/complaints")).json()]
    assert len([x for x in listed if x.lower() == label.lower()]) == 1


async def test_adding_a_complaint_from_the_starting_list_does_not_duplicate_it(northgate_doctor, northgate):
    added = await northgate_doctor.post("/v1/catalog/complaints", json={"label": "COLD   sensitivity"})
    assert added.json() == {"label": "Cold sensitivity", "custom": False}
    listed = [o["label"] for o in (await northgate.get("/v1/catalog/complaints")).json()]
    assert listed.count("Cold sensitivity") == 1


async def test_an_empty_or_huge_complaint_is_refused(northgate_doctor):
    assert (await northgate_doctor.post("/v1/catalog/complaints", json={"label": "   "})).status_code == 422
    assert (await northgate_doctor.post("/v1/catalog/complaints", json={"label": "x" * 201})).status_code == 422


async def test_one_clinics_additions_never_reach_another(northgate_doctor, clearview):
    label = f"Only at Northgate {_tag()}"
    await northgate_doctor.post("/v1/catalog/complaints", json={"label": label})

    theirs = [o["label"] for o in (await clearview.get("/v1/catalog/complaints")).json()]
    assert label not in theirs


async def test_an_eye_clinic_has_no_starting_list(clearview):
    listed = (await clearview.get("/v1/catalog/complaints")).json()
    assert all(o["custom"] for o in listed)  # only what that clinic added, if anything


async def test_someone_who_cannot_write_consultations_cannot_add_complaints(client):
    reception = await sign_in(client, "northgate_reception")
    refused = await reception.post("/v1/catalog/complaints", json={"label": "Nope"})
    assert refused.status_code == 403
