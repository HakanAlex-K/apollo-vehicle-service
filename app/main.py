"""Application factory. Run with:  uvicorn app.main:create_app --factory"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from app.database import Base, build_engine
from app.errors import register_exception_handlers
from app.routes import router

DEFAULT_DATABASE_URL = "sqlite:///./vehicles.db"


def create_app(database_url: str | None = None) -> FastAPI:
    """Build the app. Tests pass their own database_url; otherwise $DATABASE_URL is used."""
    database_url = database_url or os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    engine = build_engine(database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Creates the table and index if they don't exist. It never alters an
        # existing table: see "Schema changes" in the README.
        Base.metadata.create_all(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="Vehicle Service",
        version="1.0.0",
        description="CRUD API for vehicles, identified by VIN (case-insensitive).",
        lifespan=lifespan,
    )
    app.state.engine = engine
    # expire_on_commit=False keeps a vehicle's attributes loaded after commit, so
    # the response can be built from it after the session has closed.
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    register_exception_handlers(app)
    app.include_router(router)

    @app.get("/health", tags=["ops"], summary="Liveness check")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    logging.basicConfig(level=logging.INFO)
    return app
