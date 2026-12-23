from collections.abc import Iterator
from functools import cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings


@cache
def session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        Settings().database_url(), pool_pre_ping=True, hide_parameters=True
    )
    return sessionmaker(engine)


def get_db() -> Iterator[Session]:
    with session_factory()() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise
