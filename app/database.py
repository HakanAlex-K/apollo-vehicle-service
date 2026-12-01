"""Database engine and the per-request session dependency."""

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def build_engine(database_url: str) -> Engine:
    if not database_url.startswith("sqlite"):
        return create_engine(database_url)

    # FastAPI runs our (synchronous) endpoints in a thread pool; by default
    # SQLite refuses to use a connection from a thread other than its creator.
    connect_args = {"check_same_thread": False}
    if database_url == "sqlite://" or ":memory:" in database_url:
        # An in-memory database exists only inside a single connection, so all
        # sessions must share one connection or each would see an empty database.
        return create_engine(database_url, connect_args=connect_args, poolclass=StaticPool)
    return create_engine(database_url, connect_args=connect_args)


def get_session(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed when the request ends."""
    with request.app.state.session_factory() as session:
        yield session
