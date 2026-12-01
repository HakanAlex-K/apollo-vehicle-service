"""Unit tests for validation rules and money conversion (no HTTP, no database)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.models import Vehicle, cents_to_dollars, dollars_to_cents
from app.schemas import VehicleIn, VehicleOut

VALID: dict[str, Any] = {
    "vin": "1HGCM82633A004352",
    "manufacturer_name": "Honda",
    "description": "Blue sedan, one owner",
    "horse_power": 240,
    "model_name": "Accord",
    "model_year": 2003,
    "purchase_price": 18999.99,
    "fuel_type": "Gasoline",
}
FIELDS = list(VALID)


def with_(**overrides: Any) -> dict[str, Any]:
    return {**VALID, **overrides}


def error_fields(exc: ValidationError) -> set[str]:
    return {".".join(str(p) for p in e["loc"]) for e in exc.errors()}


def test_valid_payload_parses() -> None:
    vehicle = VehicleIn.model_validate(VALID)
    assert vehicle.horse_power == 240
    assert vehicle.purchase_price == Decimal("18999.99")


def test_vin_is_trimmed_and_upper_cased() -> None:
    assert VehicleIn.model_validate(with_(vin="  1hgcm82633a004352 ")).vin == "1HGCM82633A004352"


def test_strings_are_trimmed() -> None:
    assert VehicleIn.model_validate(with_(model_name="  Accord  ")).model_name == "Accord"


@pytest.mark.parametrize("field", FIELDS)
def test_every_field_is_required(field: str) -> None:
    payload = {k: v for k, v in VALID.items() if k != field}
    with pytest.raises(ValidationError) as exc:
        VehicleIn.model_validate(payload)
    assert error_fields(exc.value) == {field}


@pytest.mark.parametrize("field", FIELDS)
def test_null_is_rejected_for_every_field(field: str) -> None:
    with pytest.raises(ValidationError) as exc:
        VehicleIn.model_validate(with_(**{field: None}))
    assert error_fields(exc.value) == {field}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        # VIN: letters and digits only, 1-17 characters, must be a string.
        ("vin", ""),
        ("vin", "   "),
        ("vin", "ABC-123"),
        ("vin", "A" * 18),
        ("vin", 12345),
        # Strings must be non-blank and must actually be strings.
        ("manufacturer_name", ""),
        ("manufacturer_name", "   "),
        ("manufacturer_name", 42),
        ("model_name", "x" * 101),
        ("description", ["not", "a", "string"]),
        ("fuel_type", True),
        # Integers are strict: no strings, floats or booleans.
        ("horse_power", "240"),
        ("horse_power", 240.5),
        ("horse_power", True),
        ("horse_power", 0),
        ("horse_power", -5),
        ("horse_power", 20_001),
        ("model_year", "2003"),
        ("model_year", 1885),
        ("model_year", date.today().year + 2),
        # Price: non-negative, at most 12 digits with 2 decimal places, numeric.
        ("purchase_price", "abc"),
        ("purchase_price", True),
        ("purchase_price", -0.01),
        ("purchase_price", 10.001),
        ("purchase_price", "0.001"),
        ("purchase_price", 10_000_000_000),  # one more than 9999999999.99 allows
        ("purchase_price", "10000000000.00"),
        ("purchase_price", float("nan")),
        ("purchase_price", float("inf")),
        ("purchase_price", {"amount": 10}),
    ],
)
def test_invalid_values_are_rejected(field: str, value: Any) -> None:
    with pytest.raises(ValidationError) as exc:
        VehicleIn.model_validate(with_(**{field: value}))
    assert error_fields(exc.value) == {field}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (18999, Decimal("18999")),
        (18999.5, Decimal("18999.5")),
        ("18999.99", Decimal("18999.99")),
        (0, Decimal("0")),
        (9_999_999_999.99, Decimal("9999999999.99")),
    ],
)
def test_purchase_price_accepts_numbers_and_numeric_strings(value: Any, expected: Decimal) -> None:
    assert VehicleIn.model_validate(with_(purchase_price=value)).purchase_price == expected


def test_next_model_year_is_allowed() -> None:
    next_year = date.today().year + 1
    assert VehicleIn.model_validate(with_(model_year=next_year)).model_year == next_year


def test_unknown_fields_are_ignored() -> None:
    vehicle = VehicleIn.model_validate(with_(id=99, color="blue"))
    assert not hasattr(vehicle, "color")


def test_all_errors_are_reported_together() -> None:
    with pytest.raises(ValidationError) as exc:
        VehicleIn.model_validate(with_(horse_power="lots", model_year=None, vin="!"))
    assert error_fields(exc.value) == {"horse_power", "model_year", "vin"}


@pytest.mark.parametrize(
    ("dollars", "cents"),
    [
        ("0", 0),
        ("0.01", 1),
        ("0.10", 10),
        ("0.1", 10),
        ("18999.99", 1899999),
        ("1234567890.07", 123456789007),
        ("9999999999.99", 999999999999),
    ],
)
def test_dollars_to_cents_is_exact(dollars: str, cents: int) -> None:
    assert dollars_to_cents(Decimal(dollars)) == cents


@pytest.mark.parametrize(
    ("cents", "dollars"),
    [
        (0, "0.00"),
        (1, "0.01"),
        (10, "0.10"),
        (1000, "10.00"),
        (123456789007, "1234567890.07"),
        (999999999999, "9999999999.99"),
    ],
)
def test_cents_to_dollars_always_has_two_decimal_places(cents: int, dollars: str) -> None:
    assert str(cents_to_dollars(cents)) == dollars


def test_output_returns_price_as_string_and_hides_cents_column() -> None:
    columns = {**VALID, "id": 1, "purchase_price_cents": 999999999999}
    del columns["purchase_price"]
    out = VehicleOut.model_validate(Vehicle(**columns)).model_dump(mode="json")
    assert out["purchase_price"] == "9999999999.99"
    assert "purchase_price_cents" not in out
