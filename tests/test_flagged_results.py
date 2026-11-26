"""Results that are still High or Low, and the outside reports brought for them.

Whether a result is flagged is decided by this clinic's own verified lab results and
nothing else: an outside report is a document to read, never a number the system acts on.
"""

from __future__ import annotations

import io

from tests.conftest import sign_in

PDF = ("report.pdf", b"%PDF-1.4 a blood test from another lab", "application/pdf")


async def _patient(signed, name: str) -> dict:
    made = await signed.post(
        "/v1/patients", json={"full_name": name, "dob": "1980-01-01", "sex": "male", "phone": "9845012388"}
    )
    assert made.status_code == 201, made.text
    return made.json()


async def _verified(client, northgate, patient: dict, lines: list[dict]) -> None:
    """A lab order for the patient, taken all the way to verified with `lines`."""
    encounter = (await northgate.post(
        "/v1/encounters", json={"patient_id": patient["id"], "chief_complaint": "Lab check"}
    )).json()
    order = (await northgate.post(
        f"/v1/encounters/{encounter['id']}/lab-orders",
        json={"tests": [{"code": "HBA1C", "name": "Glycated haemoglobin", "panel": "Haematology"}]},
    )).json()[0]
    lab = await sign_in(client, "northgate_lab")
    await lab.post(f"/v1/lab/orders/{order['id']}/start")
    resulted = await lab.post(f"/v1/lab/orders/{order['id']}/results", json={"results": lines})
    assert resulted.status_code == 200, resulted.text
    verified = await lab.patch(f"/v1/lab/orders/{order['id']}", json={"status": "verified"})
    assert verified.status_code == 200, verified.text


async def _flagged(northgate, patient: dict) -> list[dict]:
    response = await northgate.get(f"/v1/patients/{patient['id']}/flagged-results")
    assert response.status_code == 200, response.text
    return response.json()


HIGH = {"analyte": "HbA1c", "value": "9.2", "unit": "%", "reference": "4–5.6", "flag": "high"}
NORMAL = {**HIGH, "value": "5.0", "flag": "normal"}


async def test_a_high_or_low_verified_result_is_flagged_with_the_test_to_repeat(client, northgate):
    patient = await _patient(northgate, "Flagged One")
    await _verified(client, northgate, patient, [HIGH, {**HIGH, "analyte": "Platelets", "flag": "low"},
                                                  {**HIGH, "analyte": "Haemoglobin", "flag": "normal"}])

    flagged = {f["analyte"]: f for f in await _flagged(northgate, patient)}
    assert set(flagged) == {"HbA1c", "Platelets"}  # a Normal is nothing to follow up
    assert flagged["HbA1c"]["flag"] == "high" and flagged["HbA1c"]["value"] == "9.2"
    assert flagged["HbA1c"]["test_code"] == "HBA1C" and flagged["HbA1c"]["test_name"] == "Glycated haemoglobin"


async def test_a_patient_with_no_flagged_results_has_none(northgate):
    assert await _flagged(northgate, await _patient(northgate, "Nothing Flagged")) == []


async def test_a_result_that_is_not_yet_verified_is_not_flagged(client, northgate):
    patient = await _patient(northgate, "Unverified Flag")
    encounter = (await northgate.post(
        "/v1/encounters", json={"patient_id": patient["id"], "chief_complaint": "Lab check"}
    )).json()
    order = (await northgate.post(
        f"/v1/encounters/{encounter['id']}/lab-orders",
        json={"tests": [{"code": "HBA1C", "name": "Glycated haemoglobin", "panel": "Haematology"}]},
    )).json()[0]
    lab = await sign_in(client, "northgate_lab")
    await lab.post(f"/v1/lab/orders/{order['id']}/start")
    await lab.post(f"/v1/lab/orders/{order['id']}/results", json={"results": [HIGH]})

    assert await _flagged(northgate, patient) == []


async def test_a_repeat_test_that_comes_back_normal_clears_the_flag_by_itself(client, northgate):
    patient = await _patient(northgate, "Repeat Clears")
    await _verified(client, northgate, patient, [HIGH])
    assert [f["analyte"] for f in await _flagged(northgate, patient)] == ["HbA1c"]

    await _verified(client, northgate, patient, [NORMAL])
    assert await _flagged(northgate, patient) == []


async def test_a_repeat_that_is_still_high_stays_flagged_with_the_new_value(client, northgate):
    patient = await _patient(northgate, "Repeat Still High")
    await _verified(client, northgate, patient, [HIGH])
    await _verified(client, northgate, patient, [{**HIGH, "value": "8.4"}])

    assert [(f["analyte"], f["value"]) for f in await _flagged(northgate, patient)] == [("HbA1c", "8.4")]


# --- outside reports ----------------------------------------------------------------------


async def _upload(signed, patient: dict, file=PDF, analyte: str = "HbA1c"):
    name, data, kind = file
    return await signed.post(
        f"/v1/patients/{patient['id']}/report-files",
        files={"file": (name, io.BytesIO(data), kind)}, data={"analyte": analyte},
    )


async def test_an_outside_report_is_filed_against_the_patient_and_can_be_opened(northgate):
    patient = await _patient(northgate, "Outside Report")
    made = await _upload(northgate, patient)
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["filename"] == "report.pdf" and body["analyte"] == "HbA1c" and body["size_bytes"] == len(PDF[1])

    listed = (await northgate.get(f"/v1/patients/{patient['id']}/report-files")).json()
    assert [f["id"] for f in listed] == [body["id"]]

    opened = await northgate.get(f"/v1/patients/{patient['id']}/report-files/{body['id']}")
    assert opened.status_code == 200
    assert opened.content == PDF[1] and opened.headers["content-type"] == "application/pdf"


async def test_an_outside_report_never_changes_whether_a_result_is_flagged(client, northgate):
    patient = await _patient(northgate, "Document Only")
    await _verified(client, northgate, patient, [HIGH])
    await _upload(northgate, patient)

    # still flagged: only the clinic's own verified lab can say it is back in range
    assert [f["analyte"] for f in await _flagged(northgate, patient)] == ["HbA1c"]


async def test_an_outside_report_can_be_removed(northgate):
    patient = await _patient(northgate, "Remove Report")
    file_id = (await _upload(northgate, patient)).json()["id"]
    gone = await northgate.delete(f"/v1/patients/{patient['id']}/report-files/{file_id}")
    assert gone.status_code == 204
    assert (await northgate.get(f"/v1/patients/{patient['id']}/report-files")).json() == []


async def test_only_reports_and_images_are_accepted(northgate):
    patient = await _patient(northgate, "Bad File")
    refused = await _upload(northgate, patient, ("run.exe", b"MZ", "application/x-msdownload"))
    assert refused.status_code == 422
    empty = await _upload(northgate, patient, ("empty.pdf", b"", "application/pdf"))
    assert empty.status_code == 422


async def test_one_clinics_reports_are_not_reachable_from_another(northgate, clearview):
    patient = await _patient(northgate, "Private Report")
    file_id = (await _upload(northgate, patient)).json()["id"]
    # the patient is not theirs, so neither is anything filed against them
    assert (await clearview.get(f"/v1/patients/{patient['id']}/report-files")).status_code == 404
    assert (await clearview.get(f"/v1/patients/{patient['id']}/report-files/{file_id}")).status_code == 404


async def test_someone_who_cannot_write_consultations_cannot_file_reports(client, northgate):
    patient = await _patient(northgate, "No Access")
    reception = await sign_in(client, "northgate_reception")
    assert (await _upload(reception, patient)).status_code == 403


# --- required before signing ---------------------------------------------------------------


def _sign(patient: dict, *, files: list[dict] | None = None, sign: bool = True) -> dict:
    ext = {"report_files": files} if files is not None else {}
    return {"patient_id": patient["id"], "chief_complaint": "Follow-up", "sign": sign, "clinical_ext": ext}


async def test_a_flagged_patients_consultation_cannot_be_signed_without_the_new_report(client, northgate):
    patient = await _patient(northgate, "Needs Report")
    await _verified(client, northgate, patient, [HIGH, {**HIGH, "analyte": "Platelets", "flag": "low"}])

    refused = await northgate.post("/v1/encounters", json=_sign(patient))
    assert refused.status_code == 422, refused.text
    assert "HbA1c" in refused.text and "Platelets" in refused.text and "before signing" in refused.text


async def test_one_report_missing_is_still_refused(client, northgate):
    patient = await _patient(northgate, "Half Reported")
    await _verified(client, northgate, patient, [HIGH, {**HIGH, "analyte": "Platelets", "flag": "low"}])
    filed = (await _upload(northgate, patient, analyte="HbA1c")).json()

    refused = await northgate.post("/v1/encounters", json=_sign(
        patient, files=[{"analyte": "HbA1c", "file_id": filed["id"], "filename": filed["filename"]}]
    ))
    assert refused.status_code == 422
    assert "Platelets" in refused.text and "HbA1c" not in refused.text.split("signing:")[-1]


async def test_with_a_report_for_every_flagged_result_it_signs(client, northgate):
    patient = await _patient(northgate, "Fully Reported")
    await _verified(client, northgate, patient, [HIGH])
    filed = (await _upload(northgate, patient, analyte="HbA1c")).json()

    made = await northgate.post("/v1/encounters", json=_sign(
        patient, files=[{"analyte": "hba1c", "file_id": filed["id"], "filename": filed["filename"]}]
    ))
    assert made.status_code == 201, made.text
    assert made.json()["status"] == "signed"
    assert made.json()["clinical_ext"]["report_files"][0]["file_id"] == filed["id"]


async def test_a_draft_can_always_be_saved_and_signed_later_once_the_report_is_in(client, northgate):
    patient = await _patient(northgate, "Draft First")
    await _verified(client, northgate, patient, [HIGH])

    draft = await northgate.post("/v1/encounters", json=_sign(patient, sign=False))
    assert draft.status_code == 201, draft.text  # saving is never held up

    too_soon = await northgate.patch(f"/v1/encounters/{draft.json()['id']}", json={"sign": True})
    assert too_soon.status_code == 422

    filed = (await _upload(northgate, patient, analyte="HbA1c")).json()
    signed = await northgate.patch(f"/v1/encounters/{draft.json()['id']}", json={
        "sign": True,
        "clinical_ext": {"report_files": [{"analyte": "HbA1c", "file_id": filed["id"], "filename": "r.pdf"}]},
    })
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] == "signed"


async def test_a_report_that_was_named_but_never_filed_does_not_count(client, northgate):
    import uuid

    patient = await _patient(northgate, "Phantom Report")
    await _verified(client, northgate, patient, [HIGH])
    refused = await northgate.post("/v1/encounters", json=_sign(
        patient, files=[{"analyte": "HbA1c", "file_id": str(uuid.uuid4()), "filename": "ghost.pdf"}]
    ))
    assert refused.status_code == 422


async def test_a_report_filed_for_someone_else_does_not_count(client, northgate):
    patient = await _patient(northgate, "Own Report Only")
    other = await _patient(northgate, "Somebody Else")
    await _verified(client, northgate, patient, [HIGH])
    theirs = (await _upload(northgate, other, analyte="HbA1c")).json()

    refused = await northgate.post("/v1/encounters", json=_sign(
        patient, files=[{"analyte": "HbA1c", "file_id": theirs["id"], "filename": "theirs.pdf"}]
    ))
    assert refused.status_code == 422


async def test_a_patient_with_no_flagged_result_signs_as_before(northgate):
    patient = await _patient(northgate, "Not Flagged")
    made = await northgate.post("/v1/encounters", json=_sign(patient))
    assert made.status_code == 201, made.text


async def test_findings_read_off_an_image_never_make_a_patient_flagged(client, northgate):
    patient = await _patient(northgate, "Imaging Finding")
    encounter = (await northgate.post(
        "/v1/encounters", json={"patient_id": patient["id"], "chief_complaint": "Scan"}
    )).json()
    order = (await northgate.post(
        f"/v1/encounters/{encounter['id']}/lab-orders",
        json={"tests": [{"code": "OPG", "name": "Orthopantomogram", "panel": "Imaging"}]},
    )).json()[0]
    lab = await sign_in(client, "northgate_lab")
    await lab.post(f"/v1/lab/orders/{order['id']}/start")
    await lab.post(f"/v1/lab/orders/{order['id']}/results", json={"results": [
        {"analyte": "Proximity to IAN", "value": "close", "unit": "", "reference": "", "flag": "high"},
    ]})
    await lab.patch(f"/v1/lab/orders/{order['id']}", json={"status": "verified"})

    assert await _flagged(northgate, patient) == []
    assert (await northgate.post("/v1/encounters", json=_sign(patient))).status_code == 201
