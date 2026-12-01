"""ORM model for the ``vehicle`` table."""

from decimal import Decimal

from sqlalchemy import BigInteger, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# Column sizes, shared with the request schema so validation and the DB agree.
VIN_MAX_LENGTH = 17
NAME_MAX_LENGTH = 100
DESCRIPTION_MAX_LENGTH = 1000
FUEL_TYPE_MAX_LENGTH = 50


def dollars_to_cents(dollars: Decimal) -> int:
    # Exact: the schema guarantees at most 2 decimal places.
    return int(dollars * 100)


def cents_to_dollars(cents: int) -> Decimal:
    # quantize gives a consistent two-decimal form: 1000 cents -> 10.00, not 10.
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


class Vehicle(Base):
    __tablename__ = "vehicle"

    # Surrogate key assigned by the database. VIN is the business key used in URLs.
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vin: Mapped[str] = mapped_column(String(VIN_MAX_LENGTH), nullable=False)
    manufacturer_name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), nullable=False)
    description: Mapped[str] = mapped_column(String(DESCRIPTION_MAX_LENGTH), nullable=False)
    horse_power: Mapped[int] = mapped_column(Integer, nullable=False)
    model_name: Mapped[str] = mapped_column(String(NAME_MAX_LENGTH), nullable=False)
    model_year: Mapped[int] = mapped_column(Integer, nullable=False)
    # Money is stored as whole cents so it is exact in every database. BigInteger
    # because the maximum price (9,999,999,999.99) exceeds a 32-bit integer in cents.
    purchase_price_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fuel_type: Mapped[str] = mapped_column(String(FUEL_TYPE_MAX_LENGTH), nullable=False)

    __table_args__ = (
        # Case-insensitive uniqueness, enforced by the database itself so it also
        # holds for concurrent requests and for rows written outside this service.
        Index("uq_vehicle_vin_ci", func.upper(vin), unique=True),
    )

    @property
    def purchase_price(self) -> Decimal:
        """Price in dollars. VehicleOut reads this to build the API response."""
        return cents_to_dollars(self.purchase_price_cents)
