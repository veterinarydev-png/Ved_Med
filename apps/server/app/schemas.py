from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Literal
import uuid
import re
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class BackupPassphraseIn(BaseModel):
    passphrase: str = Field(min_length=16, max_length=256)

    @field_validator("passphrase")
    @classmethod
    def reject_blank_backup_passphrase(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Backup passphrase cannot be blank")
        return value


class BootstrapIn(BaseModel):
    token: str = Field(default="", max_length=256)
    username: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=12, max_length=256)


class DiagnosticTestIn(BaseModel):
    test_name: str = Field(min_length=1, max_length=180)
    specimen: str | None = Field(default=None, max_length=120)
    result: str | None = Field(default=None, max_length=20000)
    reference_range: str | None = Field(default=None, max_length=180)
    status: str = "pending"
    performed_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=10000)

    @field_validator("test_name")
    @classmethod
    def test_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("test_name cannot be blank")
        return value

    @field_validator("performed_at")
    @classmethod
    def performed_at_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("performed_at must include a timezone")
        return value

    @field_validator("status")
    @classmethod
    def valid_test_status(cls, value: str) -> str:
        if value not in {"pending", "completed", "cancelled", "abnormal", "normal"}:
            raise ValueError("Invalid diagnostic test status")
        return value


class ProcedureIn(BaseModel):
    procedure_name: str = Field(min_length=1, max_length=180)
    performed_at: datetime | None = None
    surgeon: str | None = None
    anesthesia: str | None = None
    findings: str | None = None
    complications: str | None = None
    notes: str | None = Field(default=None, max_length=20000)

    @field_validator("procedure_name")
    @classmethod
    def procedure_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("procedure_name cannot be blank")
        return value

    @field_validator("performed_at")
    @classmethod
    def performed_at_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("performed_at must include a timezone")
        return value


class AnesthesiaRecordIn(BaseModel):
    procedure_id: int | None = Field(default=None, ge=1)
    preanesthetic_assessment: str | None = Field(default=None, max_length=20000)
    asa_status: str | None = None
    fasted_hours: float | None = Field(default=None, ge=0, le=72)
    premedication: str | None = Field(default=None, max_length=10000)
    induction_agent: str | None = Field(default=None, max_length=180)
    induction_dose: Decimal | None = Field(default=None, gt=0, le=100000)
    induction_dose_unit: str | None = Field(default=None, max_length=40)
    induction_route: str | None = Field(default=None, max_length=80)
    induction_at: datetime | None = None
    maintenance_agent: str | None = Field(default=None, max_length=180)
    maintenance_mode: str | None = Field(default=None, max_length=100)
    oxygen_flow_l_min: float | None = Field(default=None, ge=0, le=100)
    airway_device: str | None = Field(default=None, max_length=100)
    airway_size: str | None = Field(default=None, max_length=40)
    analgesia: str | None = Field(default=None, max_length=10000)
    fluid_therapy: str | None = Field(default=None, max_length=10000)
    complications: str | None = Field(default=None, max_length=10000)
    recovery_status: str | None = None
    recovered_at: datetime | None = None
    recovery_notes: str | None = Field(default=None, max_length=10000)
    anesthetist: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=20000)

    @field_validator("induction_at", "recovered_at")
    @classmethod
    def anesthesia_times_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Anesthesia timestamps must include a timezone")
        return value

    @field_validator("asa_status")
    @classmethod
    def valid_asa_status(cls, value: str | None) -> str | None:
        allowed = {"I", "II", "III", "IV", "V", "VI", "I-E", "II-E", "III-E", "IV-E", "V-E"}
        if value is not None and value not in allowed:
            raise ValueError("Invalid ASA physical status")
        return value

    @field_validator("recovery_status")
    @classmethod
    def valid_recovery_status(cls, value: str | None) -> str | None:
        allowed = {"not_started", "recovering", "stable", "recovered", "complicated"}
        if value is not None and value not in allowed:
            raise ValueError("Invalid recovery status")
        return value


class AnesthesiaObservationIn(BaseModel):
    recorded_at: datetime | None = None
    heart_rate_bpm: int | None = Field(default=None, ge=1, le=1000)
    respiratory_rate_min: int | None = Field(default=None, ge=1, le=500)
    spo2_percent: float | None = Field(default=None, ge=0, le=100)
    etco2_mmhg: float | None = Field(default=None, ge=0, le=200)
    bp_systolic_mmhg: float | None = Field(default=None, ge=0, le=500)
    bp_diastolic_mmhg: float | None = Field(default=None, ge=0, le=500)
    bp_mean_mmhg: float | None = Field(default=None, ge=0, le=500)
    temperature_c: float | None = Field(default=None, ge=20, le=50)
    anesthetic_depth: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("recorded_at")
    @classmethod
    def require_aware_timestamp_when_set(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            # The API accepts naive local timestamps only when explicitly supplied
            # by the desktop client, which converts browser local time to ISO UTC.
            raise ValueError("recorded_at must include a timezone")
        return value


class AnesthesiaObservationOut(ORMModel):
    id: int
    recorded_at: datetime
    heart_rate_bpm: int | None
    respiratory_rate_min: int | None
    spo2_percent: float | None
    etco2_mmhg: float | None
    bp_systolic_mmhg: float | None
    bp_diastolic_mmhg: float | None
    bp_mean_mmhg: float | None
    temperature_c: float | None
    anesthetic_depth: str | None
    notes: str | None


class AnesthesiaRecordOut(ORMModel):
    id: int
    visit_id: int
    procedure_id: int | None
    preanesthetic_assessment: str | None
    asa_status: str | None
    fasted_hours: float | None
    premedication: str | None
    induction_agent: str | None
    induction_dose: Decimal | None
    induction_dose_unit: str | None
    induction_route: str | None
    induction_at: datetime | None
    maintenance_agent: str | None
    maintenance_mode: str | None
    oxygen_flow_l_min: float | None
    airway_device: str | None
    airway_size: str | None
    analgesia: str | None
    fluid_therapy: str | None
    complications: str | None
    recovery_status: str | None
    recovered_at: datetime | None
    recovery_notes: str | None
    anesthetist: str | None
    notes: str | None
    created_by: int
    created_at: datetime
    observations: list[AnesthesiaObservationOut] = []


class AnesthesiaRecordCreateIn(AnesthesiaRecordIn):
    initial_observation: AnesthesiaObservationIn | None = None


class HospitalizationIn(BaseModel):
    admitted_at: datetime | None = None
    reason: str = Field(min_length=1, max_length=20000)
    ward_or_cage: str | None = Field(default=None, max_length=80)
    care_notes: str | None = Field(default=None, max_length=20000)

    @field_validator("reason")
    @classmethod
    def hospitalization_reason_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reason cannot be blank")
        return value

    @field_validator("admitted_at")
    @classmethod
    def admitted_at_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("admitted_at must include a timezone")
        return value


class DischargeIn(BaseModel):
    discharge_notes: str | None = Field(default=None, max_length=10000)


class BootstrapStatusOut(BaseModel):
    bootstrap_required: bool


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)
    device_id: str = Field(default="unknown", max_length=120)

    @field_validator("username", "device_id", mode="before")
    @classmethod
    def strip_login_metadata(cls, value):
        return value.strip() if isinstance(value, str) else value


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class UserOut(ORMModel):
    id: int
    username: str
    full_name: str
    is_admin: bool
    is_primary_admin: bool
    must_change_password: bool
    is_active: bool
    photo_available: bool = False


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=12, max_length=256)
    is_admin: bool = False


class PermissionIn(BaseModel):
    permission_key: str = Field(min_length=1, max_length=100)
    allowed: bool


class OwnerCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    phone: str = Field(min_length=5, max_length=32)
    email: str | None = Field(default=None, max_length=160)
    address: str | None = Field(default=None, max_length=2000)
    notes: str | None = Field(default=None, max_length=10000)

    @field_validator("full_name", "phone", mode="before")
    @classmethod
    def strip_owner_identity(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def validate_owner_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if len(value) > 160 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Invalid email address")
        return value


class OwnerOut(ORMModel):
    id: int
    owner_code: str
    full_name: str
    phone: str
    email: str | None
    address: str | None
    notes: str | None
    archived: bool
    created_at: datetime


class PetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    species: str = Field(min_length=2, max_length=80)
    breed: str | None = Field(default=None, max_length=120)
    sex: str | None = Field(default=None, max_length=40)
    date_of_birth: date | None = None
    color: str | None = Field(default=None, max_length=80)
    distinguishing_marks: str | None = Field(default=None, max_length=2000)
    microchip_id: str | None = Field(default=None, max_length=120)
    reproductive_status: str | None = Field(default=None, max_length=80)

    @field_validator("date_of_birth")
    @classmethod
    def date_of_birth_not_in_future(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("Pet date of birth cannot be in the future")
        return value


class PetOut(ORMModel):
    id: int
    pet_code: str
    owner_id: int
    name: str
    species: str
    breed: str | None
    sex: str | None
    date_of_birth: date | None
    color: str | None
    distinguishing_marks: str | None
    microchip_id: str | None
    reproductive_status: str | None
    medical_history: dict
    archived: bool
    created_at: datetime


class MedicalHistoryIn(BaseModel):
    allergies: list[str] = Field(default_factory=list, max_length=100)
    chronic_conditions: list[str] = Field(default_factory=list, max_length=100)
    previous_diseases: list[str] = Field(default_factory=list, max_length=100)
    surgeries: list[str] = Field(default_factory=list, max_length=100)
    injuries: list[str] = Field(default_factory=list, max_length=100)
    current_medications: list[str] = Field(default_factory=list, max_length=100)
    previous_medications: list[str] = Field(default_factory=list, max_length=100)
    poisoning_history: list[str] = Field(default_factory=list, max_length=100)
    diet: str | None = Field(default=None, max_length=2000)
    parasite_control: str | None = Field(default=None, max_length=2000)
    vaccination_summary: str | None = Field(default=None, max_length=5000)
    notes: str | None = Field(default=None, max_length=20000)

    @field_validator(
        "allergies", "chronic_conditions", "previous_diseases", "surgeries",
        "injuries", "current_medications", "previous_medications", "poisoning_history",
        mode="before",
    )
    @classmethod
    def validate_history_lists(cls, value):
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("Medical history entries must be a list")
        if len(value) > 100:
            raise ValueError("A medical history list cannot contain more than 100 entries")
        cleaned = []
        for item in value:
            if not isinstance(item, str) or len(item) > 300:
                raise ValueError("Each medical history entry must be text up to 300 characters")
            if item.strip():
                cleaned.append(item.strip())
        return cleaned


class VisitCreate(BaseModel):
    chief_complaint: str = Field(min_length=1, max_length=4000)
    history: str | None = Field(default=None, max_length=20000)
    subjective: str | None = Field(default=None, max_length=20000)
    objective: str | None = Field(default=None, max_length=20000)
    assessment: str | None = Field(default=None, max_length=20000)
    plan: str | None = Field(default=None, max_length=20000)
    visited_at: datetime | None = None
    follow_up_at: datetime | None = None

    @field_validator("chief_complaint")
    @classmethod
    def chief_complaint_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("chief_complaint cannot be blank")
        return value

    @field_validator("visited_at", "follow_up_at")
    @classmethod
    def visit_times_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Visit timestamps must include a timezone")
        return value


class VisitOut(ORMModel):
    id: int
    visit_code: str
    pet_id: int
    visited_at: datetime
    chief_complaint: str
    history: str | None
    subjective: str | None
    objective: str | None
    assessment: str | None
    plan: str | None
    follow_up_at: datetime | None
    created_by: int


class VitalIn(BaseModel):
    weight_kg: float | None = Field(default=None, gt=0, le=5000)
    temperature_c: float | None = Field(default=None, ge=20, le=50)
    heart_rate_bpm: int | None = Field(default=None, ge=1, le=1000)
    respiratory_rate_min: int | None = Field(default=None, ge=1, le=500)
    mucous_membranes: str | None = Field(default=None, max_length=120)
    crt_seconds: float | None = Field(default=None, ge=0, le=30)
    hydration: str | None = Field(default=None, max_length=120)
    body_condition_score: float | None = Field(default=None, ge=1, le=9)
    pain_score: float | None = Field(default=None, ge=0, le=10)
    notes: str | None = Field(default=None, max_length=10000)


class DiagnosisIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    status: str = "differential"
    notes: str | None = Field(default=None, max_length=20000)

    @field_validator("name")
    @classmethod
    def diagnosis_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Diagnosis name cannot be blank")
        return value

    @field_validator("status")
    @classmethod
    def valid_status(cls, value: str) -> str:
        if value not in {"differential", "suspected", "confirmed", "ruled_out"}:
            raise ValueError("Invalid diagnosis status")
        return value


class PrescriptionIn(BaseModel):
    medication_name: str = Field(min_length=1, max_length=180)
    active_ingredient: str | None = Field(default=None, max_length=180)
    dose: str = Field(min_length=1, max_length=160)
    route: str = Field(min_length=1, max_length=100)
    frequency: str = Field(min_length=1, max_length=100)
    duration: str = Field(min_length=1, max_length=100)
    instructions: str | None = Field(default=None, max_length=10000)
    inventory_item_id: int | None = Field(default=None, ge=1)
    dispense_quantity: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)

    @field_validator("medication_name", "dose", "route", "frequency", "duration", mode="before")
    @classmethod
    def trim_required_prescription_text(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Required prescription fields cannot be blank")
        return value

    @model_validator(mode="after")
    def inventory_dispense_fields_match(self):
        if self.inventory_item_id is None and self.dispense_quantity is not None:
            raise ValueError("dispense_quantity requires inventory_item_id")
        if self.inventory_item_id is not None and self.dispense_quantity is None:
            raise ValueError("dispense_quantity is required when inventory_item_id is selected")
        return self


class VaccinationIn(BaseModel):
    vaccine_name: str = Field(min_length=1, max_length=180)
    manufacturer: str | None = Field(default=None, max_length=180)
    indication: str | None = Field(default=None, max_length=10000)
    administered_at: datetime
    dose_value: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)
    dose_unit: str | None = Field(default=None, max_length=40)
    volume_ml: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=4)
    concentration: str | None = Field(default=None, max_length=100)
    route: str | None = Field(default=None, max_length=80)
    injection_site: str | None = Field(default=None, max_length=100)
    lot_number: str | None = Field(default=None, max_length=100)
    batch_expiry: date | None = None
    booster_at: datetime | None = None
    administered_by: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=20000)
    inventory_item_id: int | None = Field(default=None, ge=1)
    dispense_quantity: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)

    @field_validator("vaccine_name")
    @classmethod
    def vaccine_name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("vaccine_name cannot be blank")
        return value

    @field_validator("administered_at", "booster_at")
    @classmethod
    def vaccination_times_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("Vaccination timestamps must include a timezone")
        return value

    @model_validator(mode="after")
    def vaccination_dates_are_coherent(self):
        administered_date = self.administered_at.date()
        if self.batch_expiry is not None and self.batch_expiry < administered_date:
            raise ValueError("Vaccine batch must not be expired on the administration date")
        if self.booster_at is not None and self.booster_at <= self.administered_at:
            raise ValueError("Booster date must be later than the administration date")
        if self.inventory_item_id is None and self.dispense_quantity is not None:
            raise ValueError("dispense_quantity requires inventory_item_id")
        if self.inventory_item_id is not None and self.dispense_quantity is None:
            raise ValueError("dispense_quantity is required when inventory_item_id is selected")
        return self


class InvoiceItemIn(BaseModel):
    description: str = Field(min_length=1, max_length=250)
    quantity: Decimal = Field(default=Decimal("1"), gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    inventory_item_id: int | None = Field(default=None, ge=1)
    unit_conversion_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def conversion_requires_inventory_item(self):
        if self.unit_conversion_id is not None and self.inventory_item_id is None:
            raise ValueError("unit_conversion_id requires inventory_item_id")
        return self


class InvoiceCreate(BaseModel):
    visit_id: int = Field(ge=1)
    items: list[InvoiceItemIn] = Field(min_length=1, max_length=200)
    discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    idempotency_key: str | None = Field(default=None, min_length=16, max_length=64)


class PaymentIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(default="cash", min_length=1, max_length=30)
    reference: str | None = Field(default=None, max_length=200)

    @field_validator("method")
    @classmethod
    def valid_payment_method(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"cash", "card", "bank_transfer", "wallet"}:
            raise ValueError("Unsupported payment method")
        return value


class RefundIn(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(default="cash", min_length=1, max_length=30)
    reference: str | None = Field(default=None, max_length=200)

    @field_validator("method")
    @classmethod
    def valid_refund_method(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"cash", "card", "bank_transfer", "wallet"}:
            raise ValueError("Unsupported refund method")
        return value


EXPENSE_CATEGORIES = {
    "rent", "utilities", "salaries", "medicines", "equipment",
    "maintenance", "marketing", "transport", "taxes", "other",
}
PAYMENT_METHODS = {"cash", "card", "bank_transfer", "wallet"}


class ExpenseCreate(BaseModel):
    category: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=2, max_length=240)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(default="cash", min_length=1, max_length=30)
    reference: str | None = Field(default=None, max_length=120)
    vendor: str | None = Field(default=None, max_length=160)
    occurred_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("category")
    @classmethod
    def valid_expense_category(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in EXPENSE_CATEGORIES:
            raise ValueError("Unsupported expense category")
        return value

    @field_validator("description", "vendor", "reference", "notes", mode="before")
    @classmethod
    def strip_optional_expense_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("description")
    @classmethod
    def expense_description_not_blank(cls, value: str) -> str:
        if not value:
            raise ValueError("Expense description cannot be blank")
        return value

    @field_validator("method")
    @classmethod
    def valid_expense_method(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in PAYMENT_METHODS:
            raise ValueError("Unsupported payment method")
        return value

    @field_validator("occurred_at")
    @classmethod
    def expense_timestamp_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("occurred_at must include a timezone")
        return value


class OpeningBalanceCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    direction: str = "income"

    @field_validator("direction")
    @classmethod
    def valid_opening_direction(cls, value: str) -> str:
        if value not in {"income", "expense"}:
            raise ValueError("Opening balance direction must be income or expense")
        return value


INVENTORY_CATEGORIES = {"medication", "vaccine", "consumable", "equipment"}


class InventoryItemCreate(BaseModel):
    sku: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=2, max_length=180)
    category: str = "medication"
    active_ingredient: str | None = Field(default=None, max_length=180)
    dosage_form: str | None = Field(default=None, max_length=100)
    stock_unit: str = Field(min_length=1, max_length=40)
    reorder_level: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=3)
    default_sale_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str) -> str:
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{0,47}", value):
            raise ValueError("SKU may contain only letters, numbers, dot, underscore, slash and hyphen")
        return value

    @field_validator("name", "stock_unit", "active_ingredient", "dosage_form", mode="before")
    @classmethod
    def trim_inventory_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("name", "stock_unit")
    @classmethod
    def required_inventory_text(cls, value: str) -> str:
        if not value:
            raise ValueError("This inventory field cannot be blank")
        return value

    @field_validator("category")
    @classmethod
    def valid_inventory_category(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in INVENTORY_CATEGORIES:
            raise ValueError("Unsupported inventory category")
        return value


class InventoryItemUpdate(InventoryItemCreate):
    is_active: bool = True


class InventoryUnitConversionCreate(BaseModel):
    unit_label: str = Field(min_length=1, max_length=80)
    base_units_per_package: Decimal = Field(gt=0, max_digits=12, decimal_places=6)

    @field_validator("unit_label")
    @classmethod
    def clean_unit_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Package unit label cannot be blank")
        return value


class InventoryReceiptLine(BaseModel):
    inventory_item_id: int = Field(ge=1)
    unit_conversion_id: int | None = Field(default=None, ge=1)
    batch_number: str = Field(min_length=1, max_length=100)
    expiry_date: date | None = None
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_cost: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("batch_number")
    @classmethod
    def clean_batch_number(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Batch number cannot be blank")
        return value


class InventoryReceiptCreate(BaseModel):
    supplier: str = Field(min_length=2, max_length=180)
    reference: str | None = Field(default=None, max_length=120)
    received_at: datetime | None = None
    paid: bool = True
    payment_method: str | None = None
    items: list[InventoryReceiptLine] = Field(min_length=1, max_length=100)

    @field_validator("supplier", "reference", mode="before")
    @classmethod
    def trim_receipt_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("supplier")
    @classmethod
    def valid_supplier(cls, value: str) -> str:
        if not value:
            raise ValueError("Supplier cannot be blank")
        return value

    @field_validator("payment_method")
    @classmethod
    def valid_receipt_payment_method(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip().lower()
        if value not in PAYMENT_METHODS:
            raise ValueError("Unsupported payment method")
        return value

    @field_validator("received_at")
    @classmethod
    def receipt_timestamp_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("received_at must include a timezone")
        return value

    @model_validator(mode="after")
    def receipt_payment_and_lines_are_coherent(self):
        if self.paid and self.payment_method is None:
            raise ValueError("payment_method is required for a paid stock receipt")
        keys = [(line.inventory_item_id, line.batch_number.casefold()) for line in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("A stock receipt cannot contain the same item/batch more than once")
        received_date = self.received_at.astimezone(ZoneInfo("Africa/Cairo")).date() if self.received_at else utc_today()
        if any(line.expiry_date and line.expiry_date < received_date for line in self.items):
            raise ValueError("Cannot receive an already expired batch")
        if self.paid and sum((line.quantity * line.unit_cost for line in self.items), Decimal("0")) <= 0:
            raise ValueError("A paid stock receipt must have a purchase value greater than zero")
        return self


def utc_today():
    return datetime.now(ZoneInfo("Africa/Cairo")).date()


class InventoryReceiptPay(BaseModel):
    payment_method: str
    reference: str | None = Field(default=None, max_length=120)

    @field_validator("payment_method")
    @classmethod
    def valid_receipt_payment(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in PAYMENT_METHODS:
            raise ValueError("Unsupported payment method")
        return value


class InventoryAdjustmentCreate(BaseModel):
    direction: str
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("direction")
    @classmethod
    def valid_adjustment_direction(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"in", "out"}:
            raise ValueError("Adjustment direction must be in or out")
        return value

    @field_validator("reason")
    @classmethod
    def clean_adjustment_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Adjustment reason cannot be blank")
        return value


class InventoryStocktake(BaseModel):
    expected_quantity: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    counted_quantity: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    reason: str = Field(min_length=3, max_length=480)

    @field_validator("reason")
    @classmethod
    def clean_stocktake_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Stocktake reason cannot be blank")
        return value


class SupplierReturnLineIn(BaseModel):
    batch_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)


class SupplierReturnCreate(BaseModel):
    supplier: str = Field(min_length=2, max_length=180)
    credit_note_number: str | None = Field(default=None, max_length=120)
    reason: str = Field(min_length=3, max_length=480)
    lines: list[SupplierReturnLineIn] = Field(min_length=1, max_length=100)

    @field_validator("supplier", "credit_note_number", "reason", mode="before")
    @classmethod
    def trim_supplier_return_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("supplier")
    @classmethod
    def valid_supplier_return_supplier(cls, value: str) -> str:
        if not value:
            raise ValueError("Supplier cannot be blank")
        return value

    @field_validator("reason")
    @classmethod
    def valid_supplier_return_reason(cls, value: str) -> str:
        if not value:
            raise ValueError("Supplier return reason cannot be blank")
        return value

    @model_validator(mode="after")
    def unique_supplier_return_batches(self):
        batch_ids = [line.batch_id for line in self.lines]
        if len(batch_ids) != len(set(batch_ids)):
            raise ValueError("A supplier return cannot contain the same batch more than once")
        return self


class SupplierCreditSettlementCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: str = Field(default="cash", min_length=1, max_length=40)
    reference: str | None = Field(default=None, max_length=120)
    received_at: datetime | None = None

    @field_validator("method")
    @classmethod
    def valid_supplier_credit_method(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in PAYMENT_METHODS:
            raise ValueError("Unsupported payment method")
        return value

    @field_validator("reference", mode="before")
    @classmethod
    def trim_supplier_credit_reference(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("received_at")
    @classmethod
    def supplier_credit_timestamp_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("received_at must include a timezone")
        return value


class FollowUpIn(BaseModel):
    due_at: datetime
    description: str = Field(min_length=1, max_length=10000)
    visit_id: int | None = Field(default=None, ge=1)
    status: str = "pending"

    @field_validator("due_at")
    @classmethod
    def due_at_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("due_at must include a timezone")
        return value

    @field_validator("status")
    @classmethod
    def valid_followup_status(cls, value: str) -> str:
        if value not in {"pending", "completed", "cancelled", "missed"}:
            raise ValueError("Invalid follow-up status")
        return value


class ClinicProfileUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    phone: str = Field(default="", max_length=40)
    email: str | None = Field(default=None, max_length=160)
    address: str | None = Field(default=None, max_length=2000)
    license_number: str | None = Field(default=None, max_length=100)
    currency: str = Field(default="EGP", min_length=3, max_length=3)

    @field_validator("name", "phone", "currency", mode="before")
    @classmethod
    def strip_required_strings(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("currency")
    @classmethod
    def valid_currency_code(cls, value: str) -> str:
        value = value.upper()
        if value != "EGP":
            raise ValueError("Vet med supports Egyptian Pound (EGP) only")
        return value

    @field_validator("name")
    @classmethod
    def clinic_name_not_blank(cls, value: str) -> str:
        if len(value.strip()) < 2:
            raise ValueError("Clinic name must contain at least two characters")
        return value.strip()

    @field_validator("email")
    @classmethod
    def valid_optional_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Invalid email address")
        return value

    @field_validator("address", "license_number")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None



class InvoiceStockReturnLineIn(BaseModel):
    invoice_item_id: int = Field(ge=1)
    source_movement_id: int = Field(ge=1)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    condition: Literal[
        "unopened_intact",
        "opened_or_damaged",
        "temperature_excursion",
        "expired",
    ]
    disposition: Literal["restock", "quarantine", "discard"]

    @model_validator(mode="after")
    def require_safe_restock_condition(self):
        if self.disposition == "restock" and self.condition != "unopened_intact":
            raise ValueError("Only unopened, intact items may be returned to sellable stock")
        return self


class InvoiceStockReturnIn(BaseModel):
    idempotency_key: str = Field(min_length=16, max_length=64)
    reason: str = Field(min_length=3, max_length=500)
    lines: list[InvoiceStockReturnLineIn] = Field(min_length=1, max_length=100)

    @field_validator("idempotency_key")
    @classmethod
    def validate_stock_return_idempotency_key(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9._:-]{16,64}", value):
            raise ValueError("idempotency_key must contain 16-64 safe ASCII characters")
        return value

    @field_validator("reason")
    @classmethod
    def non_blank_stock_return_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("reason must contain at least three characters")
        return value

    @model_validator(mode="after")
    def unique_original_movements(self):
        movement_ids = [line.source_movement_id for line in self.lines]
        if len(movement_ids) != len(set(movement_ids)):
            raise ValueError("A return request cannot include the same original stock movement twice")
        return self


class SyncPeerCreateIn(BaseModel):
    peer_node_uid: str = Field(min_length=36, max_length=36)
    display_name: str = Field(min_length=2, max_length=120)
    allow_push: bool = True
    allow_pull: bool = True

    @field_validator("peer_node_uid")
    @classmethod
    def valid_peer_node_uid(cls, value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("peer_node_uid must be a UUID") from exc

    @field_validator("display_name")
    @classmethod
    def non_blank_peer_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("display_name cannot be blank")
        return value

    @model_validator(mode="after")
    def require_a_direction(self):
        if not self.allow_push and not self.allow_pull:
            raise ValueError("At least one sync direction must be enabled")
        return self


class SyncPeerConnectionIn(BaseModel):
    remote_base_url: str = Field(min_length=8, max_length=512)
    outbound_token: str = Field(min_length=32, max_length=512)

    @field_validator("remote_base_url", "outbound_token", mode="before")
    @classmethod
    def strip_peer_connection_values(cls, value):
        return value.strip() if isinstance(value, str) else value


class SyncPeerTransportIn(BaseModel):
    enabled: bool


class SyncEventIn(BaseModel):
    source_event_id: int = Field(ge=1)
    event_uid: str = Field(min_length=36, max_length=36)
    source_node_uid: str = Field(min_length=36, max_length=36)
    entity_type: str = Field(min_length=1, max_length=80)
    sync_uid: str = Field(min_length=36, max_length=36)
    revision: int = Field(ge=1)
    operation: Literal["upsert", "delete"]
    payload: dict
    occurred_at: datetime

    @field_validator("event_uid", "source_node_uid", "sync_uid")
    @classmethod
    def valid_event_uuid(cls, value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except ValueError as exc:
            raise ValueError("Sync event identifiers must be UUIDs") from exc

    @field_validator("occurred_at")
    @classmethod
    def event_timestamp_must_be_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("Sync event timestamp must include a timezone")
        return value


class SyncInboxBatchIn(BaseModel):
    events: list[SyncEventIn] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def unique_increasing_source_ids(self):
        ids = [event.source_event_id for event in self.events]
        if len(ids) != len(set(ids)) or ids != sorted(ids):
            raise ValueError("Sync source event IDs must be unique and increasing")
        return self


class SyncAckIn(BaseModel):
    last_event_id: int = Field(ge=0)
