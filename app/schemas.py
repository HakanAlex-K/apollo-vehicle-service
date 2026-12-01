"""Request and response schemas: the API's JSON contract and its validation rules."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, field_validator

from app.models import DESCRIPTION_MAX_LENGTH, FUEL_TYPE_MAX_LENGTH, NAME_MAX_LENGTH, VIN_MAX_LENGTH

EARLIEST_MODEL_YEAR = 1886  # Benz Patent-Motorwagen
MAX_HORSE_POWER = 20_000

# strict=True stops Pydantic from turning a JSON number into a string.
Name = Annotated[
    str,
    StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=NAME_MAX_LENGTH),
]
Description = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=DESCRIPTION_MAX_LENGTH
    ),
]
FuelType = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=FUEL_TYPE_MAX_LENGTH
    ),
]
Vin = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=VIN_MAX_LENGTH, pattern=r"^[A-Z0-9]+$"),
]


def normalize_vin(vin: str) -> str:
    """Canonical form of a VIN, used for storage and lookups."""
    return vin.strip().upper()


class VehicleBase(BaseModel):
    vin: Vin = Field(
        description="1-17 letters/digits. Case-insensitive; stored upper-case.",
        examples=["1HGCM82633A004352"],
    )
    manufacturer_name: Name = Field(examples=["Honda"])
    description: Description = Field(examples=["Blue sedan, one owner"])
    # StrictInt rejects floats (240.5), strings ("240") and booleans.
    horse_power: StrictInt = Field(gt=0, le=MAX_HORSE_POWER, examples=[240])
    model_name: Name = Field(examples=["Accord"])
    model_year: StrictInt = Field(ge=EARLIEST_MODEL_YEAR, examples=[2003])
    # At most 12 digits, 2 of them after the point: the maximum is 9999999999.99.
    purchase_price: Decimal = Field(
        ge=0,
        max_digits=12,
        decimal_places=2,
        allow_inf_nan=False,
        description="Dollars, at most 2 decimal places. Accepted as a JSON number or "
        'numeric string; always returned as a string such as "18999.99".',
        examples=["18999.99"],
    )
    fuel_type: FuelType = Field(examples=["Gasoline"])

    @field_validator("vin", mode="before")
    @classmethod
    def _normalize_vin(cls, value: Any) -> Any:
        # Runs before the constraints above, so they check the normalized VIN.
        # Non-strings are passed through for the strict type check to reject.
        return normalize_vin(value) if isinstance(value, str) else value


class VehicleIn(VehicleBase):
    """Body of POST /vehicle and PUT /vehicle/{vin}.

    Unknown fields are ignored, so the body returned by a GET (which includes
    ``id``) can be edited and sent back as a PUT.
    """

    model_config = ConfigDict(extra="ignore")

    @field_validator("model_year")
    @classmethod
    def _model_year_not_far_future(cls, value: int) -> int:
        # Manufacturers release next year's models early, so allow one year ahead.
        latest = date.today().year + 1
        if value > latest:
            raise ValueError(f"Input should be less than or equal to {latest}")
        return value


class VehicleOut(VehicleBase):
    """A stored vehicle, built from the ORM object (see Vehicle.purchase_price)."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="Unique identifier assigned by the system.", examples=[1])


class ErrorDetail(BaseModel):
    field: str | None = Field(
        description="The attribute at fault, or null if the problem is the whole request body.",
        examples=["model_year"],
    )
    message: str = Field(examples=["Input should be greater than or equal to 1886"])


class ErrorResponse(BaseModel):
    status: int = Field(examples=[422])
    error: str = Field(examples=["Unprocessable Entity"])
    message: str = Field(examples=["The request entity failed validation."])
    details: list[ErrorDetail] = Field(default_factory=list)
