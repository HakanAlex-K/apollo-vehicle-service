"""Database operations for vehicles. Routes call these; all queries live here."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import DuplicateVinError, VehicleNotFoundError
from app.models import Vehicle, dollars_to_cents
from app.schemas import VehicleIn, normalize_vin


def list_vehicles(session: Session) -> Sequence[Vehicle]:
    return session.scalars(select(Vehicle).order_by(Vehicle.id)).all()


def find_by_vin(session: Session, vin: str) -> Vehicle | None:
    # Comparing upper(vin) makes the lookup case-insensitive and lets the
    # database use the uq_vehicle_vin_ci index.
    stmt = select(Vehicle).where(func.upper(Vehicle.vin) == normalize_vin(vin))
    return session.scalars(stmt).one_or_none()


def get_by_vin(session: Session, vin: str) -> Vehicle:
    vehicle = find_by_vin(session, vin)
    if vehicle is None:
        raise VehicleNotFoundError(normalize_vin(vin))
    return vehicle


def _copy_attributes(data: VehicleIn, vehicle: Vehicle) -> None:
    """Copy every client-editable attribute. The VIN is set once, at creation."""
    vehicle.manufacturer_name = data.manufacturer_name
    vehicle.description = data.description
    vehicle.horse_power = data.horse_power
    vehicle.model_name = data.model_name
    vehicle.model_year = data.model_year
    vehicle.purchase_price_cents = dollars_to_cents(data.purchase_price)
    vehicle.fuel_type = data.fuel_type


def create_vehicle(session: Session, data: VehicleIn) -> Vehicle:
    vehicle = Vehicle(vin=data.vin)
    _copy_attributes(data, vehicle)
    session.add(vehicle)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        # We rely on the unique index rather than checking first, because a
        # check-then-insert can race with a concurrent POST. Only report a
        # duplicate if that is really what happened; re-raise anything else.
        if find_by_vin(session, data.vin) is not None:
            raise DuplicateVinError(data.vin) from None
        raise
    return vehicle


def update_vehicle(session: Session, vehicle: Vehicle, data: VehicleIn) -> Vehicle:
    _copy_attributes(data, vehicle)
    session.commit()
    return vehicle


def delete_vehicle(session: Session, vehicle: Vehicle) -> None:
    session.delete(vehicle)
    session.commit()
