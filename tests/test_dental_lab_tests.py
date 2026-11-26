"""The dental-only lab tests: a blood sugar and a biopsy."""

from __future__ import annotations


async def test_a_dental_clinic_can_order_a_blood_sugar_and_a_biopsy(northgate):
    listed = {t["code"]: t for t in (await northgate.get("/v1/catalog/lab-tests")).json()}
    assert listed["BS"]["name"] == "Blood sugar" and listed["BS"]["panel"] == "Haematology"
    assert listed["BIOPSY"]["name"] == "Biopsy" and listed["BIOPSY"]["panel"] == "Microbiology"


async def test_other_clinics_are_not_offered_them(clearview):
    codes = {t["code"] for t in (await clearview.get("/v1/catalog/lab-tests")).json()}
    assert "BS" not in codes and "BIOPSY" not in codes
    assert "FBC" in codes  # the shared tests are still theirs
