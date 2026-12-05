"""A dental bill can carry a discount: an amount off what the patient owes."""

from __future__ import annotations

from tests.conftest import patients_of, sign_in

LINES = [
    {"description": "Scaling and polishing", "source": "consultation", "qty": 1, "unit_price": 1000},
    {"description": "Composite filling", "source": "consultation", "qty": 2, "unit_price": 500, "tax_pct": 10},
]
# lines 2000, tax 100 -> gross 2100


async def _patient(signed) -> dict:
    return (await patients_of(signed))[0]


async def _raise(signed, patient, **extra):
    return await signed.post(
        "/v1/billing/invoices",
        json={"patient_id": patient["id"], "line_items": LINES, "issue": True, **extra},
    )


async def test_a_discount_comes_off_the_total_and_the_balance(northgate):
    made = await _raise(northgate, await _patient(northgate), discount=250)
    assert made.status_code == 201, made.text
    totals = made.json()["totals"]
    assert totals["subtotal"] == 2000 and totals["tax"] == 100
    assert totals["discount"] == 250
    assert totals["total"] == 1850 and totals["balance"] == 1850


async def test_a_bill_with_no_discount_is_unchanged(northgate):
    totals = (await _raise(northgate, await _patient(northgate))).json()["totals"]
    assert totals["discount"] == 0 and totals["total"] == 2100


async def test_the_discounted_total_is_what_has_to_be_paid(northgate):
    invoice = (await _raise(northgate, await _patient(northgate), discount=100)).json()
    pay = f"/v1/billing/invoices/{invoice['id']}/payments"

    too_much = await northgate.post(pay, json={"amount": 2100, "method": "cash"})
    assert too_much.status_code == 409  # 2100 was the bill before the discount; 2000 is owed

    paid = await northgate.post(pay, json={"amount": 2000, "method": "cash"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "paid" and paid.json()["totals"]["balance"] == 0


async def test_the_discount_cannot_be_more_than_the_bill(northgate):
    refused = await _raise(northgate, await _patient(northgate), discount=2101)
    assert refused.status_code == 422
    assert "more than the bill" in refused.text

    exactly = await _raise(northgate, await _patient(northgate), discount=2100)
    assert exactly.status_code == 201
    assert exactly.json()["totals"]["total"] == 0


async def test_a_negative_discount_is_refused(northgate):
    assert (await _raise(northgate, await _patient(northgate), discount=-5)).status_code == 422


async def test_the_listed_invoice_carries_the_discounted_total_too(northgate):
    invoice = (await _raise(northgate, await _patient(northgate), discount=300)).json()
    listed = (await northgate.get(f"/v1/billing/invoices/{invoice['id']}")).json()
    assert listed["totals"]["discount"] == 300 and listed["totals"]["total"] == 1800


async def test_the_printed_invoice_shows_the_discount(northgate):
    from tests.test_consultation_pdf import _text

    invoice = (await _raise(northgate, await _patient(northgate), discount=250)).json()
    pdf = await northgate.get(f"/v1/billing/invoices/{invoice['id']}/pdf")
    assert pdf.status_code == 200
    text = " ".join(_text(pdf.content).split())
    assert "Discount" in text and "250" in text and "1,850" in text


async def test_an_invoice_without_a_discount_prints_no_discount_row(northgate):
    from tests.test_consultation_pdf import _text

    invoice = (await _raise(northgate, await _patient(northgate))).json()
    text = " ".join(_text((await northgate.get(f"/v1/billing/invoices/{invoice['id']}/pdf")).content).split())
    assert "Discount" not in text


async def test_another_clinic_cannot_give_a_discount(client):
    clearview = await sign_in(client, "clearview_admin")
    patient = (await patients_of(clearview))[0]
    refused = await _raise(clearview, patient, discount=10)
    assert refused.status_code == 422
    assert "discount" in refused.text.lower()
