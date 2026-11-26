"""The printable consultation record's letterhead and patient details.

Same technique as `test_documents.py`: render the real PDF over HTTP and read
back the text reportlab actually put on the page.
"""

from __future__ import annotations

import io

from tests.test_prescription_pricing import _stocked_item
from tests.test_pricing_and_files import PNG_BYTES


def _text(pdf: bytes) -> str:
    from pypdf import PdfReader

    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages)


def _embedded_images(pdf: bytes) -> list:
    from pypdf import PdfReader

    return PdfReader(io.BytesIO(pdf)).pages[0].images


async def _a_doctor(signed) -> dict:
    return (await signed.get("/v1/users/doctors")).json()[0]


async def _a_signed_consultation(signed, *, clinical_ext: dict | None = None) -> dict:
    """Register a patient and sign one consultation for them. Returns the encounter."""
    doctor = await _a_doctor(signed)
    patient = (
        await signed.post(
            "/v1/patients",
            json={
                "full_name": "Consultation PDF Patient",
                "dob": "1988-04-11",
                "sex": "female",
                "phone": "9770090055",
                "blood_group": "O+",
                "clinical_ext": clinical_ext or {},
            },
        )
    ).json()
    encounter = (
        await signed.post(
            "/v1/encounters",
            json={
                "patient_id": patient["id"],
                "doctor_id": doctor["id"],
                "chief_complaint": "Routine check",
                "diagnosis": "Test diagnosis for the printed record",
                "sign": True,
            },
        )
    ).json()
    return encounter


async def test_the_letterhead_prints_the_clinics_address_and_phone(northgate):
    config = (await northgate.get("/v1/tenant/config")).json()
    encounter = await _a_signed_consultation(northgate)

    response = await northgate.get(f"/v1/encounters/{encounter['id']}/consultation-pdf")
    assert response.status_code == 200, response.text
    text = _text(response.content)

    assert config["contact_phone"] in text
    assert config["address"] in text


async def test_the_letterhead_prints_the_clinics_hours(northgate):
    config = (await northgate.get("/v1/tenant/config")).json()
    encounter = await _a_signed_consultation(northgate)

    text = _text(
        (await northgate.get(f"/v1/encounters/{encounter['id']}/consultation-pdf")).content
    )

    assert config["day_start"] in text
    assert config["day_end"] in text


async def test_the_patient_grid_prints_weight_when_recorded(northgate):
    encounter = await _a_signed_consultation(northgate, clinical_ext={"weight": 68.5})

    text = _text(
        (await northgate.get(f"/v1/encounters/{encounter['id']}/consultation-pdf")).content
    )

    assert "Weight" in text
    assert "68.5 kg" in text


async def test_the_patient_box_has_no_weight_label_when_none_is_recorded(northgate):
    """No weight recorded is not a crash and not a label with nothing after it —
    same treatment as every other optional field in the box."""
    encounter = await _a_signed_consultation(northgate)

    response = await northgate.get(f"/v1/encounters/{encounter['id']}/consultation-pdf")
    assert response.status_code == 200, response.text
    text = _text(response.content)

    assert "weight" not in text.lower()


async def test_the_letterhead_has_no_logo_when_the_clinic_has_not_set_one(northgate):
    encounter = await _a_signed_consultation(northgate)

    response = await northgate.get(f"/v1/encounters/{encounter['id']}/consultation-pdf")
    assert response.status_code == 200, response.text
    assert len(_embedded_images(response.content)) == 0


async def test_the_letterhead_prints_the_clinics_logo_once_it_sets_one(northgate):
    uploaded = await northgate.post(
        "/v1/tenant/config/logo", files={"file": ("mark.png", PNG_BYTES, "image/png")}
    )
    assert uploaded.status_code == 200, uploaded.text
    encounter = await _a_signed_consultation(northgate)

    response = await northgate.get(f"/v1/encounters/{encounter['id']}/consultation-pdf")
    assert response.status_code == 200, response.text
    assert len(_embedded_images(response.content)) == 1

    await northgate.delete("/v1/tenant/config/logo")


# --- the hospital-form consultation ------------------------------------------------


async def _consultation(signed, *, patient=None, encounter=None, items=None) -> dict:
    """A patient, a signed consultation for them, and — when `items` are given — its prescription."""
    doctor = await _a_doctor(signed)
    made = (
        await signed.post(
            "/v1/patients",
            json={
                "full_name": "Consultation PDF Patient", "dob": "1988-04-11", "sex": "female",
                "phone": "9770090055", "blood_group": "O+", **(patient or {}),
            },
        )
    ).json()
    visit = (
        await signed.post(
            "/v1/encounters",
            json={
                "patient_id": made["id"], "doctor_id": doctor["id"],
                "chief_complaint": "Dry cough for six days", "diagnosis": "Acute bronchitis",
                "sign": True, **(encounter or {}),
            },
        )
    ).json()
    assert "id" in visit, visit
    if items:
        rx = await signed.post(f"/v1/encounters/{visit['id']}/prescriptions", json={"items": items})
        assert rx.status_code == 201, rx.text
    return visit


async def _printed(signed, visit: dict) -> str:
    response = await signed.get(f"/v1/encounters/{visit['id']}/consultation-pdf")
    assert response.status_code == 200, response.text
    return _text(response.content)


_AZITHROMYCIN = {
    "medicine": "Azithromycin", "strength": "500 mg", "dosage": "1 tablet",
    "frequency": "Once daily", "duration": "3 days", "instructions": "After food", "qty": 3,
}


async def test_the_consultation_reads_evidence_first(northgate):
    visit = await _consultation(
        northgate,
        patient={"allergies": "Penicillin (rash)"},
        encounter={"notes": "Chest clear except scattered wheeze.", "follow_up_days": 7},
        items=[_AZITHROMYCIN],
    )

    text = await _printed(northgate, visit)

    order = ["OPD CONSULTATION SUMMARY", "HISTORY", "EXAMINATION", "DIAGNOSIS", "MEDICATION ADVISED", "FOLLOW-UP"]
    positions = [text.index(heading) for heading in order]
    assert positions == sorted(positions), dict(zip(order, positions, strict=True))
    assert "ALLERGIES" in text and "Penicillin (rash)" in text
    assert "Azithromycin" in text


async def test_the_consultation_has_a_reference_number(northgate):
    visit = await _consultation(northgate)

    text = await _printed(northgate, visit)

    # the random tail of the id — a UUIDv7's head is a timestamp and repeats for hours
    assert "CON-" + visit["id"].replace("-", "")[-6:].upper() in text


async def test_the_consultation_prints_registration_numbers_when_set_and_not_otherwise(northgate):
    doctor = await _a_doctor(northgate)
    visit = await _consultation(northgate)
    assert "Reg. No." not in await _printed(northgate, visit)

    await northgate.patch("/v1/tenant/config", json={"registration_no": "KA/CL/2041"})
    await northgate.patch(
        f"/v1/users/{doctor['id']}",
        json={"qualifications": "MBBS, MD (General Medicine)", "registration_no": "KMC 48213"},
    )
    try:
        text = await _printed(northgate, visit)
        assert "Clinic Reg. No. KA/CL/2041" in text
        assert "MBBS, MD (General Medicine)" in text
        assert "Reg. No. KMC 48213" in text
    finally:
        await northgate.patch("/v1/tenant/config", json={"registration_no": ""})
        await northgate.patch(f"/v1/users/{doctor['id']}", json={"qualifications": "", "registration_no": ""})


async def test_the_consultation_prints_the_vitals_that_were_recorded(northgate):
    visit = await _consultation(
        northgate,
        encounter={"clinical_ext": {"bp": "118/76", "pulse": 82, "temperature": 99.1, "spo2": 97}},
    )

    text = await _printed(northgate, visit)

    assert "BP 118/76" in text
    assert "Pulse 82" in text
    assert "Temp 99.1" in text
    assert "SpO₂ 97" in text


async def test_a_consultation_with_no_vitals_prints_no_vitals_line(northgate):
    visit = await _consultation(northgate)

    assert "vitals" not in (await _printed(northgate, visit)).lower()


async def test_the_examination_prints_the_clinics_own_fields_and_the_structured_exam(northgate):
    visit = await _consultation(
        northgate,
        encounter={"clinical_ext": {"pain_scale": 6, "tooth_chart": {"16": "caries"}, "procedures": ["Scaling"]}},
    )

    text = await _printed(northgate, visit)

    assert "Pain score" in text
    assert "Tooth chart" in text and "16" in text
    assert "Scaling" in text


async def test_the_treatment_prints_under_its_own_heading_and_only_when_given(northgate):
    with_treatment = await _consultation(
        northgate,
        encounter={"diagnosis": "Pulpitis", "treatment": "Scaling and polishing.\nComposite filling on 16."},
    )
    text = " ".join((await _printed(northgate, with_treatment)).split())
    assert "Treatment" in text
    assert "Scaling and polishing. Composite filling on 16." in text
    assert text.index("Pulpitis") < text.index("Scaling and polishing")  # after the diagnosis

    without = await _consultation(northgate, encounter={"diagnosis": "Pulpitis"})
    assert "Treatment" not in " ".join((await _printed(northgate, without)).split())


async def test_the_tooth_chart_prints_each_state_by_its_name_including_mobility_and_fracture(northgate):
    visit = await _consultation(
        northgate,
        encounter={"clinical_ext": {"tooth_chart": {
            "16": "caries", "26": "mobility", "36": "fracture", "46": "extract", "11": "a-state-from-the-future",
        }}},
    )

    text = " ".join((await _printed(northgate, visit)).split())

    assert "16 Decay" in text
    assert "26 Mobility" in text
    assert "36 Fracture" in text
    assert "46 For extraction" in text
    assert "11 a-state-from-the-future" in text, "a value the clinic's build has no name for prints as stored"


async def test_a_childs_teeth_print_on_their_own_chart_line_and_none_are_dropped(northgate):
    visit = await _consultation(
        northgate,
        encounter={"clinical_ext": {"tooth_chart": {
            "84": "caries", "55": "filling", "16": "crown", "30": "watch",
        }}},
    )

    text = " ".join((await _printed(northgate, visit)).split())

    assert "Tooth chart (Child)" in text and "55 Filled, 84 Decay" in text
    assert "Tooth chart (Adult)" in text and "16 Crowned" in text
    assert "30 Watch" in text, "a number on neither chart is still printed"


async def test_nothing_optional_prints_as_an_empty_label(northgate):
    visit = await _consultation(
        northgate,
        patient={"blood_group": None},
        encounter={"chief_complaint": "", "diagnosis": "", "notes": ""},
    )

    text = (await _printed(northgate, visit)).lower()

    for label in ("allergies", "medication advised", "follow-up", "weight", "blood group", "history", "none"):
        assert label not in text, label


async def test_medicine_text_is_printed_literally(northgate):
    visit = await _consultation(
        northgate, items=[{**_AZITHROMYCIN, "medicine": "Amox <500> & Clav", "instructions": "<b>after</b> food"}]
    )

    text = await _printed(northgate, visit)

    assert "Amox <500> & Clav" in text
    assert "<b>after</b> food" in text


async def test_a_line_dispensed_here_prints_its_unit_price_and_amount(northgate):
    shelf = await _stocked_item(northgate, price=42.5)
    visit = await _consultation(northgate, items=[{**_AZITHROMYCIN, "item_id": shelf["id"]}])

    text = " ".join((await _printed(northgate, visit)).split())

    assert "Unit price" in text and "Amount" in text
    assert "₹42.50" in text
    assert "₹127.50" in text, "3 × ₹42.50"
    assert "To be purchased separately" not in text


async def test_a_prescription_bought_elsewhere_prints_plainly_with_no_prices(northgate):
    shelf = await _stocked_item(northgate, price=42.5)
    visit = await _consultation(
        northgate, items=[{**_AZITHROMYCIN, "item_id": shelf["id"], "dispense": False}]
    )

    text = " ".join((await _printed(northgate, visit)).split())

    assert "Azithromycin" in text
    assert "To be purchased separately" in text
    assert "Unit price" not in text and "Amount" not in text
    assert "₹" not in text


async def test_a_mixed_prescription_prices_only_what_the_clinic_hands_over(northgate):
    shelf = await _stocked_item(northgate, price=20)
    visit = await _consultation(
        northgate,
        items=[
            {**_AZITHROMYCIN, "item_id": shelf["id"]},
            {"medicine": "Imported eye drops", "qty": 1, "dispense": False},
        ],
    )

    text = " ".join((await _printed(northgate, visit)).split())

    assert "₹60.00" in text, "3 × ₹20 for the line handed over"
    assert "Imported eye drops" in text and "To be purchased separately" in text
    assert "Total ₹60.00" in text, "the line bought elsewhere adds nothing"


async def test_a_very_long_note_flows_onto_more_pages(northgate):
    import re

    visit = await _consultation(northgate, encounter={"notes": "Chest clear on auscultation. " * 250})

    text = await _printed(northgate, visit)

    pages = re.search(r"Page 1 of (\d+)", text)
    assert pages and int(pages.group(1)) >= 2, "a long note should run on, not be cut off"
    assert f"Page 2 of {pages.group(1)}" in text


async def test_a_patient_name_in_an_unsupported_script_does_not_break_the_consultation(northgate):
    visit = await _consultation(northgate, patient={"full_name": "अनिता Verma"})

    text = await _printed(northgate, visit)

    assert "Verma" in text


# --- what the consultation prints of the clinic's own fields -------------------------------


def test_exam_fields_keep_lists_and_drop_what_is_printed_elsewhere():
    from types import SimpleNamespace as NS

    from app.services.consultation_pdf import exam_fields

    schema = [
        NS(field_key="symptoms", label="Symptoms"),
        NS(field_key="pain_scale", label="Pain score"),
        NS(field_key="bp", label="Blood pressure"),
        NS(field_key="chief_complaint", label="Chief complaint"),
        NS(field_key="empty", label="Empty"),
        NS(field_key="chart", label="Chart"),
    ]
    ext = {
        "symptoms": ["Swelling", "Fever"], "pain_scale": 6, "bp": "120/80",
        "chief_complaint": "x", "empty": "", "chart": {"16": "caries"},
    }

    assert exam_fields(schema, ext) == [("Symptoms", ["Swelling", "Fever"]), ("Pain score", 6)]


async def test_a_clinics_own_temperature_field_is_not_printed_as_fahrenheit(northgate):
    """A clinic that defined its own `temperature` field (in °C, say) overrides the shared one;
    the paper must say what the clinic's field says, never attach °F to a Celsius reading."""
    field = await northgate.post(
        "/v1/tenant/fields",
        json={"entity": "encounter", "field_key": "temperature", "label": "Temperature (°C)", "type": "number"},
    )
    assert field.status_code == 201, field.text
    try:
        visit = await _consultation(northgate, encounter={"clinical_ext": {"temperature": 37.5}})
        text = await _printed(northgate, visit)
    finally:
        await northgate.delete(f"/v1/tenant/fields/{field.json()['id']}")

    assert "Temperature (°C) 37.5" in text
    assert "°F" not in text


async def test_a_blood_pressure_typed_with_its_unit_is_not_given_a_second_one(northgate):
    visit = await _consultation(northgate, encounter={"clinical_ext": {"bp": "120/80 mmHg"}})

    text = await _printed(northgate, visit)

    assert "BP 120/80 mmHg" in text
    assert "mmHg mmHg" not in text


# --- the patient record: medical history ---------------------------------------------


async def test_the_patient_record_prints_the_medical_history_as_questions_and_answers(northgate):
    made = (await northgate.post("/v1/patients", json={
        "full_name": "Record History Patient", "dob": "1985-02-03", "sex": "male", "phone": "9770090066",
        "allergies": "Penicillin",
        "clinical_ext": {
            "chronic_illness": True, "chronic_illness_details": "Type 2 diabetes",
            "major_surgeries": False, "medications": True, "medications_details": "Metformin 500 mg",
        },
    })).json()

    response = await northgate.get(f"/v1/patients/{made['id']}/record.pdf")
    assert response.status_code == 200, response.text
    text = " ".join(_text(response.content).split())

    assert "MEDICAL HISTORY" in text.upper()
    assert "Do you have any chronic illnesses?" in text and "Yes — Type 2 diabetes" in text
    assert "Have you had any major surgeries?" in text
    assert "Are you currently taking any medications?" in text and "Yes — Metformin 500 mg" in text
    assert "Do you have any allergies?" in text and "Yes — Penicillin" in text
    # printed once, in its section — not again as loose cells in the details grid
    assert text.count("Chronic illnesses — details") == 0
    assert text.count("Metformin 500 mg") == 1
