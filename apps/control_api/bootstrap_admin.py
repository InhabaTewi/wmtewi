"""Create or update a password-backed administrator through an explicit operator command."""

import argparse
import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from apps.control_api.dependencies import create_database_engine
from packages.auth import PASSWORD_ALGORITHM, hash_password
from packages.persistence.config import settings
from packages.persistence.models import User, UserPasswordCredential


def _mask_identifier(value: str) -> str:
    return f"{value[:2]}..." if len(value) > 2 else "***"


def bootstrap_admin(
    session: Session,
    *,
    identifier: str,
    display_name: str | None,
    password: str,
    must_change_password: bool,
    allow_existing_update: bool,
    dry_run: bool,
) -> User:
    existing_admin_count = int(session.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True))) or 0)
    user = session.scalar(select(User).where((User.username == identifier) | (User.email == identifier)))
    if existing_admin_count and not allow_existing_update:
        raise ValueError("Admin already exists. Use explicit update flag if needed.")
    if existing_admin_count and allow_existing_update and user is None:
        raise ValueError("Explicit update requires an existing user.")
    if user is None:
        user = User(
            display_name=display_name or identifier,
            username=None if "@" in identifier else identifier,
            email=identifier if "@" in identifier else None,
            auth_type="password",
            is_active=True,
            is_admin=True,
        )
        if not dry_run:
            session.add(user)
            session.flush()
    credential = session.scalar(select(UserPasswordCredential).where(UserPasswordCredential.user_id == user.id)) if user.id else None
    if not dry_run:
        user.is_admin = True
        user.is_active = True
        user.auth_type = "password"
        if credential is None:
            credential = UserPasswordCredential(
                user_id=user.id,
                password_hash=hash_password(password),
                password_algorithm=PASSWORD_ALGORITHM,
                must_change_password=must_change_password,
            )
            session.add(credential)
        else:
            credential.password_hash = hash_password(password)
            credential.password_algorithm = PASSWORD_ALGORITHM
            credential.must_change_password = must_change_password
            credential.disabled = False
            credential.failed_attempt_count = 0
            credential.locked_until = None
    return user


def _read_password(password_file: str | None) -> str:
    if password_file:
        password = open(password_file, encoding="utf-8").read().rstrip("\r\n")
        print("Password file was read; remove it now.", file=sys.stderr)
        return password
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise ValueError("Password confirmation does not match.")
    return password


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identifier", required=True, help="Existing username/email, or username/email for the first administrator")
    parser.add_argument("--display-name")
    parser.add_argument("--must-change-password", action="store_true")
    parser.add_argument("--allow-existing-update", action="store_true")
    parser.add_argument("--password-file")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    password = _read_password(arguments.password_file)
    if len(password) < 8:
        print("error: password must contain at least 8 characters", file=sys.stderr)
        return 1
    engine = create_database_engine(settings.database_url)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        user = bootstrap_admin(
            session,
            identifier=arguments.identifier,
            display_name=arguments.display_name,
            password=password,
            must_change_password=arguments.must_change_password,
            allow_existing_update=arguments.allow_existing_update,
            dry_run=arguments.dry_run,
        )
        if arguments.dry_run:
            session.rollback()
            print(f"Dry run passed for administrator {_mask_identifier(arguments.identifier)}.")
        else:
            session.commit()
            print(f"Administrator bootstrap completed for {_mask_identifier(str(user.username or user.email or user.id))}.")
        return 0
    except ValueError as exc:
        session.rollback()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())