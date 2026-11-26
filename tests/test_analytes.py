"""The lab result-entry pick-list: a dental starting set, plus a clinic's own additions."""

from __future__ import annotations

import uuid

from app.services.analytes import DEFAULT_ANALYTES
from tests.conftest import sign_in


def _tag() -> str:
    return uuid.uuid4().hex[:8]


async def _lab(client):
    return await sign_in(client, "northgate_lab")


async def test_a_dental_clinic_starts_with_the_common_analytes_and_their_units(northgate):
    listed = (await northgate.get("/v1/catalog/analytes")).json()
    starting = DEFAULT_ANALYTES["dental"]
    assert [(o["label"], o["unit"], o["reference"]) for o in listed[: len(starting)]] == list(starting)
    assert all(o["custom"] is False for o in listed[: len(starting)])
    haemoglobin = next(o for o in listed if o["label"] == "Haemoglobin")
    assert haemoglobin["unit"] == "g/dL" and haemoglobin["reference"] == "13.0–17.0"


async def test_an_analyte_a_technician_adds_joins_that_clinics_list(client, northgate):
    lab = await _lab(client)
    label = f"Serum calcium {_tag()}"
    added = await lab.post(
        "/v1/catalog/analytes", json={"label": f"  {label} ", "unit": "mg/dL", "reference": "8.5–10.5"}
    )
    assert added.status_code == 201, added.text
    assert added.json() == {"label": label, "unit": "mg/dL", "reference": "8.5–10.5", "custom": True}

    listed = (await northgate.get("/v1/catalog/analytes")).json()
    assert {"label": label, "unit": "mg/dL", "reference": "8.5–10.5", "custom": True} in listed


async def test_adding_the_same_words_again_is_picking_them(client, northgate):
    lab = await _lab(client)
    label = f"Vitamin D {_tag()}"
    await lab.post("/v1/catalog/analytes", json={"label": label, "unit": "ng/mL"})
    again = await lab.post("/v1/catalog/analytes", json={"label": label.upper(), "unit": "other"})
    assert again.status_code == 201
    assert again.json()["label"] == label and again.json()["unit"] == "ng/mL"  # what was there first

    listed = [o["label"] for o in (await northgate.get("/v1/catalog/analytes")).json()]
    assert len([x for x in listed if x.lower() == label.lower()]) == 1


async def test_adding_a_starting_analyte_returns_it_without_duplicating(client, northgate):
    lab = await _lab(client)
    added = await lab.post("/v1/catalog/analytes", json={"label": "HAEMOGLOBIN", "unit": "x"})
    assert added.json() == {"label": "Haemoglobin", "unit": "g/dL", "reference": "13.0–17.0", "custom": False}
    listed = [o["label"] for o in (await northgate.get("/v1/catalog/analytes")).json()]
    assert listed.count("Haemoglobin") == 1


async def test_an_empty_or_huge_analyte_is_refused(client):
    lab = await _lab(client)
    assert (await lab.post("/v1/catalog/analytes", json={"label": "  "})).status_code == 422
    assert (await lab.post("/v1/catalog/analytes", json={"label": "x" * 121})).status_code == 422


async def test_one_clinics_additions_never_reach_another(client, clearview):
    lab = await _lab(client)
    label = f"Only at Northgate {_tag()}"
    await lab.post("/v1/catalog/analytes", json={"label": label})
    theirs = [o["label"] for o in (await clearview.get("/v1/catalog/analytes")).json()]
    assert label not in theirs


async def test_someone_who_cannot_enter_results_cannot_add_analytes(client):
    reception = await sign_in(client, "northgate_reception")
    assert (await reception.post("/v1/catalog/analytes", json={"label": "Nope"})).status_code == 403
