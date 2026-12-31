"""Explicit local founder seed. Never run during startup or migrations."""
from pydantic import ValidationError
from sqlalchemy import create_engine, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import User
from app.services.auth import hash_password


class SeedRefused(Exception):
    pass


def seed_demo(db: Session, settings: Settings) -> bool:
    if not settings.demo_account_allowed:
        raise SeedRefused("Enable local password authentication and the demo account in development.")
    with db.begin():
        if not db.scalar(text("""
            SELECT inet_server_addr() IN ('127.0.0.1'::inet, '::1'::inet)
               AND inet_client_addr() IN ('127.0.0.1'::inet, '::1'::inet)
        """)):
            raise SeedRefused("The demo requires a loopback PostgreSQL connection.")

        created = db.scalar(insert(User).values(
            username="admin", display_name="Demo founder", is_demo_account=True,
            password_hash=hash_password("admin"),
        ).on_conflict_do_nothing(index_elements=["username"]).returning(User.id))
        if created is not None:
            return True

        existing = db.scalar(select(User).filter_by(username="admin").with_for_update())
        if not existing or not existing.is_demo_account or existing.phone_number is not None:
            raise SeedRefused("Username already in use. No account was changed.")
        return False


def main():
    try:
        settings = Settings()
        if not settings.demo_account_allowed:
            raise SeedRefused("Local demo account seeding is disabled.")
        engine = create_engine(settings.database_url(), hide_parameters=True)
        try:
            with Session(engine) as db:
                created = seed_demo(db, settings)
        finally:
            engine.dispose()
    except SeedRefused as exc:
        raise SystemExit(str(exc)) from None
    except (ValidationError, ValueError, SQLAlchemyError):
        raise SystemExit("Seed failed. Check local settings, database access and migration status.") from None
    print("Demo founder created." if created else "Demo founder already exists. No changes made.")


if __name__ == "__main__":
    main()
