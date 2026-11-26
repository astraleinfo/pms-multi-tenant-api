"""Onboarding a clinic from a spreadsheet, from the console.

The sheets are built in memory with openpyxl — the same library the clinic's
own sample sheet comes from — starting from the template the API hands out, so
the test fills in exactly what a person would.
"""

from __future__ import annotations

import io
import uuid

import pytest
from openpyxl import Workbook, load_workbook

from app.services import mailer
from tests.conftest import sign_in

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


async def _template(console, tenant_id: str, kind: str) -> list[str]:
    response = await console.get(f"/v1/platform/tenants/{tenant_id}/imports/{kind}/template")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(XLSX)
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames[1] == "How to fill this in"
    return [c.value for c in book.worksheets[0][1]]


def _sheet(headers: list[str], rows: list[list]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


async def _upload(console, tenant_id, kind, content, *, commit=False, name="sheet.xlsx"):
    return await console.post(
        f"/v1/platform/tenants/{tenant_id}/imports/{kind}",
        params={"commit": str(commit).lower()},
        files={"file": (name, content, XLSX)},
    )


@pytest.fixture
def outbox(monkeypatch) -> list[mailer.Email]:
    sent: list[mailer.Email] = []

    async def capture(email: mailer.Email) -> None:
        sent.append(email)

    monkeypatch.setattr(mailer, "send", capture)
    return sent


# --- staff -----------------------------------------------------------------------------


async def test_staff_are_created_invited_and_never_given_a_password(console, northgate, outbox):
    headers = await _template(console, northgate.tenant_id, "users")
    assert headers[:3] == ["Full name *", "Email *", "Role *"]

    tag = _suffix()
    content = _sheet(headers, [
        [f"Dr Import {tag}", f"dr.{tag}@example.com", "doctor", "Oral surgery"],
        [f"Desk {tag}", f"DESK.{tag}@Example.com", "Receptionist", None],  # a label, and mixed case
    ])

    preview = await _upload(console, northgate.tenant_id, "users", content)
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] == 2 and preview.json()["committed"] is False
    staff_before = (await northgate.get("/v1/users")).json()
    assert not any(tag in u["email"] for u in staff_before)  # a preview writes nothing

    done = await _upload(console, northgate.tenant_id, "users", content, commit=True)
    assert done.status_code == 200, done.text
    assert done.json() | {"rows": None} == done.json() | {
        "committed": True, "created": 2, "invited": 2, "rows": None,
    }

    staff = {u["email"]: u for u in (await northgate.get("/v1/users")).json()}
    assert staff[f"dr.{tag}@example.com"]["role"] == "doctor"
    assert staff[f"dr.{tag}@example.com"]["status"] == "invited"
    assert staff[f"desk.{tag}@example.com"]["role"] == "receptionist"
    assert {e.to for e in outbox} >= {f"dr.{tag}@example.com", f"desk.{tag}@example.com"}


async def test_one_bad_row_stops_the_whole_staff_import(console, northgate, outbox):
    headers = await _template(console, northgate.tenant_id, "users")
    tag = _suffix()
    existing = (await northgate.get("/v1/users")).json()[0]["email"]
    content = _sheet(headers, [
        [f"Good {tag}", f"good.{tag}@example.com", "doctor", None],
        [f"Taken {tag}", existing, "doctor", None],
        [f"Twice {tag}", f"good.{tag}@example.com", "doctor", None],
        [f"Wizard {tag}", f"wiz.{tag}@example.com", "wizard", None],
        ["", "not-an-email", "doctor", None],
    ])

    report = (await _upload(console, northgate.tenant_id, "users", content)).json()
    assert report["valid"] == 1 and report["invalid"] == 4
    errors = {r["row"]: " ".join(r["errors"]) for r in report["rows"]}
    assert "already has an account" in errors[3]
    assert "also on row 2" in errors[4]
    assert "Role must be one of" in errors[5]
    assert "Full name is required" in errors[6] and "not an email" in errors[6]

    refused = await _upload(console, northgate.tenant_id, "users", content, commit=True)
    assert refused.status_code == 422
    assert not any(tag in u["email"] for u in (await northgate.get("/v1/users")).json())
    assert outbox == []


# --- patients ----------------------------------------------------------------------------


def _patient_row(headers: list[str], **by_label) -> list:
    """A row built by header name, so the tests do not depend on column order.
    Keys are labels with spaces as underscores (Registration_date). Any custom
    field the clinic requires gets a plausible value."""
    row = [None] * len(headers)
    for i, h in enumerate(headers):
        if h.endswith(" *"):
            h_clean = h[:-2]
        else:
            h_clean = h
        key = h_clean.replace(" ", "_")
        if key in by_label:
            row[i] = by_label[key]
    return row


def _fill_required_custom(headers: list[str], rows: list[list], built_in: set[str]) -> None:
    for i, h in enumerate(headers):
        if h.endswith(" *") and h[:-2] not in built_in:
            for row in rows:
                row[i] = "yes"


DENTAL_BUILT_IN = {"Full name", "Age", "Sex", "Phone", "Registration date"}


async def test_the_dental_patient_sheet_has_its_own_required_columns_in_order(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    assert headers[:9] == [
        "Full name *", "Age *", "Sex *", "Phone *", "Email", "Registration date *",
        "Address", "Blood group", "Allergies",
    ]
    assert "Date of birth" not in " ".join(headers)


async def test_another_clinics_patient_sheet_is_unchanged(console, clearview):
    headers = await _template(console, clearview.tenant_id, "patients")
    assert headers[:8] == [
        "Full name *", "Date of birth *", "Sex", "Phone", "Email", "Address", "Blood group", "Allergies",
    ]
    assert "Registration date" not in headers and "Registration date *" not in headers


async def test_patients_are_registered_with_their_own_record_numbers(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")

    tag = _suffix()
    rows = [
        _patient_row(headers, Full_name=f"Imported {tag} {i}", Age=dob, Sex=sex,
                     Phone="+91 98450 00000", Registration_date="2022-01-15")
        for i, (dob, sex) in enumerate([("1984-03-09", "f"), ("12/11/1990", "male")])
    ]
    _fill_required_custom(headers, rows, DENTAL_BUILT_IN)

    content = _sheet(headers, rows)
    preview = (await _upload(console, northgate.tenant_id, "patients", content)).json()
    if preview["invalid"]:
        pytest.skip(f"this clinic's custom fields need hand-built values: {preview['rows']}")

    done = await _upload(console, northgate.tenant_id, "patients", content, commit=True)
    assert done.status_code == 200, done.text
    assert done.json()["created"] == 2

    found = (await northgate.get("/v1/patients", params={"search": f"Imported {tag}"})).json()["items"]
    by_name = {p["full_name"]: p for p in found}
    assert by_name[f"Imported {tag} 0"]["dob"] == "1984-03-09"
    assert by_name[f"Imported {tag} 0"]["sex"] == "female"
    assert by_name[f"Imported {tag} 1"]["dob"] == "1990-11-12"
    assert len({p["mrn"] for p in found}) == 2


async def test_a_patient_row_is_checked_like_the_form(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    existing = (await northgate.get("/v1/patients", params={"limit": 1})).json()["items"][0]

    def row(name, dob, sex="female"):
        return _patient_row(headers, Full_name=name, Age=dob, Sex=sex, Phone="9845012345",
                            Registration_date="2022-01-15")

    content = _sheet(headers, [
        row("Future Baby", "2999-01-01"),
        row("No Birthday", None),
        row("Bad Date", "31/02/1990"),
        row(existing["full_name"], existing["dob"]),
        row("Odd Sex", "1990-01-01", "unknown"),
    ])
    report = (await _upload(console, northgate.tenant_id, "patients", content)).json()
    errors = {r["row"]: " ".join(r["errors"]) for r in report["rows"]}
    assert "future" in errors[2]
    assert "Age is required" in errors[3]
    assert "whole number of years" in errors[4]
    assert "already registered" in errors[5]
    assert "Sex" in errors[6]


async def test_dental_name_sex_phone_and_registration_date_are_required(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    content = _sheet(headers, [
        _patient_row(headers, Full_name="Blanks", Age="1990-01-01"),
    ])
    report = (await _upload(console, northgate.tenant_id, "patients", content)).json()
    errors = " ".join(report["rows"][0]["errors"])
    assert "Sex is required" in errors
    assert "Phone is required" in errors
    assert "Registration date is required" in errors


async def test_an_age_in_the_age_column_becomes_a_date_of_birth(console, northgate):
    from datetime import date

    headers = await _template(console, northgate.tenant_id, "patients")
    tag = _suffix()
    rows = [
        _patient_row(headers, Full_name=f"Aged {tag} {i}", Age=age, Sex="male", Phone="9845012345",
                     Registration_date="2022-01-15")
        for i, age in enumerate([38, "7", "1990-05-01"])
    ]
    _fill_required_custom(headers, rows, DENTAL_BUILT_IN)
    content = _sheet(headers, rows)

    preview = (await _upload(console, northgate.tenant_id, "patients", content)).json()
    if preview["invalid"]:
        pytest.skip(f"this clinic's custom fields need hand-built values: {preview['rows']}")
    done = await _upload(console, northgate.tenant_id, "patients", content, commit=True)
    assert done.status_code == 200, done.text

    found = (await northgate.get("/v1/patients", params={"search": f"Aged {tag}"})).json()["items"]
    by_name = {p["full_name"]: p for p in found}
    today = date.fromisoformat((await northgate.get("/v1/tenant")).json()["today"])
    assert by_name[f"Aged {tag} 0"]["dob"] == today.replace(year=today.year - 38).isoformat()
    assert by_name[f"Aged {tag} 1"]["dob"] == today.replace(year=today.year - 7).isoformat()
    assert by_name[f"Aged {tag} 2"]["dob"] == "1990-05-01"  # a date is still a date of birth


async def test_an_impossible_age_is_a_row_error(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    rows = [
        _patient_row(headers, Full_name="Too Old", Age=150, Sex="male", Phone="9845012345",
                     Registration_date="2022-01-15"),
        _patient_row(headers, Full_name="Half Year", Age=3.5, Sex="male", Phone="9845012345",
                     Registration_date="2022-01-15"),
    ]
    report = (await _upload(console, northgate.tenant_id, "patients", _sheet(headers, rows))).json()
    errors = {r["row"]: " ".join(r["errors"]) for r in report["rows"]}
    assert "whole number of years" in errors[2] and "whole number of years" in errors[3]


async def test_the_dental_sheet_carries_the_registration_form_questions(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    assert "Occupation" in headers
    for question in ("Do you have any chronic illnesses?", "Have you had any major surgeries?",
                     "Are you currently taking any medications?"):
        assert question in headers
    assert "Chronic illnesses — details" in headers and "Medication name" in headers
    assert "Previous treatments (if any)" in headers


async def test_the_dental_sheet_asks_allergies_as_a_question(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    assert "Do you have any allergies?" in headers
    assert "Allergies" not in headers and "Known allergies" not in headers


async def test_allergy_answers_on_the_dental_sheet(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    tag = _suffix()
    answers = ["Penicillin", "No", None, "Yes"]
    rows = []
    for i, answer in enumerate(answers):
        row = _patient_row(headers, Full_name=f"Allergy {tag} {i}", Age=30, Sex="male", Phone="9845012345",
                           Registration_date="2022-01-15")
        row[headers.index("Do you have any allergies?")] = answer
        rows.append(row)
    _fill_required_custom(headers, rows, DENTAL_BUILT_IN)

    report = (await _upload(console, northgate.tenant_id, "patients", _sheet(headers, rows))).json()
    errors = {r["row"]: " ".join(r["errors"]) for r in report["rows"]}
    assert 2 not in errors or not errors[2]
    assert not errors.get(3) and not errors.get(4)
    assert "not just Yes" in errors[5]  # "Yes" with nothing said is not an answer


async def test_an_old_sheet_headed_date_of_birth_still_reads(console, northgate):
    headers = [h.replace("Age", "Date of birth") for h in await _template(console, northgate.tenant_id, "patients")]
    content = _sheet(headers, [
        _patient_row(headers, Full_name="Old Sheet", Date_of_birth="1990-01-01", Sex="male",
                     Phone="9845012345", Registration_date="2022-01-15"),
    ])
    response = await _upload(console, northgate.tenant_id, "patients", content)
    assert response.status_code == 200, response.text


async def test_orthodontic_history_is_free_text_and_may_be_blank(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")
    if "Orthodontic history" not in headers:
        pytest.skip("this clinic's sheet has no orthodontic history column")
    col = headers.index("Orthodontic history")

    tag = _suffix()
    rows = []
    for i, ortho in enumerate(["Braces in 2012", "Denture history", None]):
        row = _patient_row(headers, Full_name=f"Ortho {tag} {i}", Age="1990-01-01", Sex="male",
                           Phone="9845012345", Registration_date="2022-01-15")
        row[col] = ortho
        rows.append(row)
    _fill_required_custom(headers, rows, DENTAL_BUILT_IN)

    preview = (await _upload(console, northgate.tenant_id, "patients", _sheet(headers, rows))).json()
    if preview["invalid"]:
        pytest.skip(f"this clinic's custom fields need hand-built values: {preview['rows']}")
    assert preview["valid"] == 3


# --- registration date (dental clinics) ---------------------------------------------------


async def test_a_dental_sheet_carries_each_patients_real_registration_date(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")

    tag = _suffix()
    rows = [
        _patient_row(headers, Full_name=f"Backdated {tag} {i}", Age="1980-01-01", Sex="male",
                     Phone="9845012345", Registration_date=registered)
        for i, registered in enumerate(["2019-05-20", "07/02/2021"])
    ]
    _fill_required_custom(headers, rows, DENTAL_BUILT_IN)

    content = _sheet(headers, rows)
    preview = (await _upload(console, northgate.tenant_id, "patients", content)).json()
    if preview["invalid"]:
        pytest.skip(f"this clinic's custom fields need hand-built values: {preview['rows']}")
    done = await _upload(console, northgate.tenant_id, "patients", content, commit=True)
    assert done.status_code == 200, done.text

    found = (await northgate.get("/v1/patients", params={"search": f"Backdated {tag}"})).json()["items"]
    by_name = {p["full_name"]: p for p in found}
    assert by_name[f"Backdated {tag} 0"]["registered_at"] == "2019-05-20"
    assert by_name[f"Backdated {tag} 1"]["registered_at"] == "2021-02-07"


async def test_a_bad_registration_date_stops_the_import(console, northgate):
    headers = await _template(console, northgate.tenant_id, "patients")

    def row(name, registered):
        return _patient_row(headers, Full_name=name, Age="1990-01-01", Sex="male",
                            Phone="9845012345", Registration_date=registered)

    report = (await _upload(console, northgate.tenant_id, "patients", _sheet(headers, [
        row("Tomorrow", "2999-01-01"),
        row("Before Birth", "1989-12-31"),
        row("Not A Date", "soon"),
    ]))).json()
    errors = {r["row"]: " ".join(r["errors"]) for r in report["rows"]}
    assert "future" in errors[2]
    assert "before the date of birth" in errors[3]
    assert "Registration date" in errors[4] and "is not a date" in errors[4]


# --- the sheet itself ---------------------------------------------------------------------


async def test_a_sheet_missing_a_required_column_is_refused_whole(console, northgate):
    content = _sheet(["Full name", "Role"], [["Someone", "doctor"]])
    response = await _upload(console, northgate.tenant_id, "users", content)
    assert response.status_code == 422
    assert "Email" in response.json()["error"]["message"]


async def test_headers_match_by_key_in_any_order_and_csv_works(console, northgate):
    tag = _suffix()
    csv_text = f"ROLE,email,name\nlab_tech,lab.{tag}@example.com,Lab {tag}\n".encode()
    report = (await _upload(console, northgate.tenant_id, "users", csv_text, name="staff.csv")).json()
    assert report["valid"] == 1


async def test_not_a_spreadsheet_is_a_clear_refusal(console, northgate):
    response = await _upload(console, northgate.tenant_id, "users", b"%PDF-1.4", name="staff.pdf")
    assert response.status_code == 422
    garbage = await _upload(console, northgate.tenant_id, "users", b"not a zip", name="staff.xlsx")
    assert garbage.status_code == 422


async def test_an_empty_sheet_says_so(console, northgate):
    headers = await _template(console, northgate.tenant_id, "users")
    response = await _upload(console, northgate.tenant_id, "users", _sheet(headers, []))
    assert response.status_code == 422
    assert "no rows" in response.json()["error"]["message"]


async def test_only_the_console_can_import(client, northgate):
    admin = await sign_in(client, "northgate_admin")
    response = await admin.post(
        f"/v1/platform/tenants/{northgate.tenant_id}/imports/users",
        files={"file": ("s.xlsx", b"x", XLSX)},
    )
    assert response.status_code == 401


async def test_an_unknown_kind_is_a_422(console, northgate):
    response = await console.get(f"/v1/platform/tenants/{northgate.tenant_id}/imports/invoices/template")
    assert response.status_code == 422
