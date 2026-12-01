"""HTTP endpoints for /vehicle."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app import repository
from app.database import get_session
from app.errors import VinMismatchError
from app.models import Vehicle
from app.schemas import ErrorResponse, VehicleIn, VehicleOut, normalize_vin

# --- Strict JSON parsing -----------------------------------------------------
# FastAPI reads the body through request.json(), so we give it a Request whose
# json() changes two defaults of Python's json.loads:
#
# 1. NaN, Infinity and -Infinity are rejected. They are not valid JSON
#    (RFC 8259), so they must get a 400, not a 422. Raising JSONDecodeError
#    makes FastAPI treat them like any other malformed JSON (see app/errors.py).
# 2. Numbers with a fractional part or exponent are parsed as Decimal, not float.
#    A float would silently round 1.0000000000000001 to 1.0 before validation
#    runs, so an over-precise price would be accepted instead of getting a 422.


def _reject_constant(name: str) -> NoReturn:
    # json.loads calls this only for the bare literals NaN, Infinity, -Infinity.
    raise json.JSONDecodeError(f"{name} is not valid JSON", doc="", pos=0)


class StrictJSONRequest(Request):
    async def json(self) -> Any:
        # Same caching as Starlette's Request.json(); only the parsing differs.
        if not hasattr(self, "_json"):
            self._json = json.loads(
                await self.body(), parse_constant=_reject_constant, parse_float=Decimal
            )
        return self._json


class StrictJSONRoute(APIRoute):
    """Pattern from FastAPI's docs ("Custom Request and APIRoute class")."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def strict_json_handler(request: Request) -> Response:
            return await handler(StrictJSONRequest(request.scope, request.receive))

        return strict_json_handler


# --- Endpoints ---------------------------------------------------------------

router = APIRouter(prefix="/vehicle", tags=["vehicles"], route_class=StrictJSONRoute)

SessionDep = Annotated[Session, Depends(get_session)]

# Documents the error body in the OpenAPI spec (/docs).
_ERROR = {"model": ErrorResponse}


@router.get("", response_model=list[VehicleOut], summary="List all vehicles")
def list_vehicles(session: SessionDep):
    return repository.list_vehicles(session)


@router.post(
    "",
    response_model=VehicleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a vehicle",
    responses={400: _ERROR, 409: _ERROR, 422: _ERROR},
)
def create_vehicle(body: VehicleIn, session: SessionDep, response: Response) -> Vehicle:
    vehicle = repository.create_vehicle(session, body)
    response.headers["Location"] = f"/vehicle/{vehicle.vin}"
    return vehicle


@router.get(
    "/{vin}",
    response_model=VehicleOut,
    summary="Get a vehicle by VIN (case-insensitive)",
    responses={404: _ERROR},
)
def get_vehicle(vin: str, session: SessionDep) -> Vehicle:
    return repository.get_by_vin(session, vin)


@router.put(
    "/{vin}",
    response_model=VehicleOut,
    summary="Replace a vehicle's attributes",
    description="Every attribute is required. The body's `vin` must match the URL's "
    "(case-insensitive): a VIN cannot be changed.",
    responses={400: _ERROR, 404: _ERROR, 422: _ERROR},
)
def update_vehicle(vin: str, body: VehicleIn, session: SessionDep) -> Vehicle:
    if body.vin != normalize_vin(vin):
        raise VinMismatchError(path_vin=normalize_vin(vin), body_vin=body.vin)
    vehicle = repository.get_by_vin(session, vin)
    return repository.update_vehicle(session, vehicle, body)


@router.delete(
    "/{vin}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a vehicle",
    responses={404: _ERROR},
)
def delete_vehicle(vin: str, session: SessionDep) -> None:
    vehicle = repository.get_by_vin(session, vin)
    repository.delete_vehicle(session, vehicle)
