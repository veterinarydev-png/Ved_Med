from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas import (
    AnesthesiaRecordIn,
    InvoiceCreate,
    MedicalHistoryIn,
    OwnerCreate,
    PaymentIn,
    PetCreate,
    PrescriptionIn,
    VaccinationIn,
    VisitCreate,
)


def test_pet_birth_date_cannot_be_in_the_future():
    with pytest.raises(ValidationError):
        PetCreate(name="Milo", species="Cat", date_of_birth=date.today() + timedelta(days=1))
    assert PetCreate(name="Milo", species="Cat", date_of_birth=date.today()).date_of_birth == date.today()


def test_visit_and_anesthesia_timestamps_must_include_timezone():
    with pytest.raises(ValidationError):
        VisitCreate(chief_complaint="Checkup", visited_at=datetime(2026, 11, 21, 12, 0))
    with pytest.raises(ValidationError):
        AnesthesiaRecordIn(induction_at=datetime(2026, 11, 21, 12, 0))
    VisitCreate(chief_complaint="Checkup", visited_at=datetime.now(timezone.utc))
    AnesthesiaRecordIn(induction_at=datetime.now(timezone.utc))


def test_vaccination_rejects_invalid_dose_expiry_and_booster_order():
    administered = datetime.now(timezone.utc)
    base = {
        "vaccine_name": "Core vaccine",
        "administered_at": administered,
    }
    with pytest.raises(ValidationError):
        VaccinationIn(**base, dose_value=Decimal("0"))
    with pytest.raises(ValidationError):
        VaccinationIn(**base, volume_ml=Decimal("-0.1"))
    with pytest.raises(ValidationError):
        VaccinationIn(**base, batch_expiry=date.today() - timedelta(days=1))
    with pytest.raises(ValidationError):
        VaccinationIn(**base, booster_at=administered - timedelta(days=1))
    valid = VaccinationIn(
        **base,
        dose_value=Decimal("1"),
        dose_unit="dose",
        volume_ml=Decimal("1"),
        batch_expiry=date.today() + timedelta(days=30),
        booster_at=administered + timedelta(days=365),
    )
    assert valid.dose_value == Decimal("1")


def test_finance_inputs_reject_invalid_payment_method_and_decimal_precision():
    with pytest.raises(ValidationError):
        PaymentIn(amount=Decimal("10.00"), method="crypto")
    with pytest.raises(ValidationError):
        PaymentIn(amount=Decimal("10.001"), method="cash")
    with pytest.raises(ValidationError):
        InvoiceCreate(
            visit_id=1,
            items=[{"description": "Consultation", "quantity": "0", "unit_price": "100"}],
        )
    invoice = InvoiceCreate(
        visit_id=1,
        items=[{"description": "Consultation", "quantity": "1", "unit_price": "100.00"}],
    )
    assert invoice.items[0].unit_price == Decimal("100.00")


def test_owner_and_prescription_inputs_reject_invalid_required_text():
    with pytest.raises(ValidationError):
        OwnerCreate(full_name="Owner", phone="12345", email="not-an-email")
    with pytest.raises(ValidationError):
        PrescriptionIn(medication_name="", dose="1", route="PO", frequency="BID", duration="5 days")
    with pytest.raises(ValidationError):
        PrescriptionIn(medication_name="Drug", dose="1", route="", frequency="BID", duration="5 days")


def test_medical_history_lists_and_vital_fields_are_bounded():
    with pytest.raises(ValidationError):
        MedicalHistoryIn(allergies=["A"] * 101)
    with pytest.raises(ValidationError):
        MedicalHistoryIn(allergies=["A" * 301])
    with pytest.raises(ValidationError):
        MedicalHistoryIn(allergies="not-a-list")
    history = MedicalHistoryIn(allergies=["  Chicken  ", "", "Pollen"])
    assert history.allergies == ["Chicken", "Pollen"]


def test_clinical_required_fields_reject_whitespace_only_values():
    from app.schemas import DiagnosisIn, DiagnosticTestIn, HospitalizationIn, ProcedureIn

    with pytest.raises(ValidationError):
        VisitCreate(chief_complaint="   ")
    with pytest.raises(ValidationError):
        DiagnosisIn(name="   ")
    with pytest.raises(ValidationError):
        DiagnosticTestIn(test_name="   ")
    with pytest.raises(ValidationError):
        ProcedureIn(procedure_name="   ")
    with pytest.raises(ValidationError):
        HospitalizationIn(reason="   ")
    with pytest.raises(ValidationError):
        VaccinationIn(vaccine_name="   ", administered_at=datetime.now(timezone.utc))
