import argparse
import asyncio
import getpass
import sys

from email_validator import EmailNotValidError, validate_email

from app.core.config import get_settings
from app.database.session import AsyncSessionLocal
from app.modules.authentication.service import AuthService


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create the first platform administrator.")
    parser.add_argument("--email", help="Admin email address")
    parser.add_argument("--full-name", help="Admin full name")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the admin password from stdin instead of prompting",
    )
    return parser.parse_args()


def resolve_password(args: argparse.Namespace, configured_password: str | None) -> str:
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    elif configured_password:
        password = configured_password
    else:
        password = getpass.getpass("Admin password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            raise SystemExit("Passwords do not match")
    if len(password) < 8:
        raise SystemExit("Password must be at least 8 characters")
    return password


async def bootstrap() -> None:
    args = parse_args()
    settings = get_settings()
    email = (args.email or settings.admin_email or "").strip().lower()
    full_name = (args.full_name or settings.admin_full_name).strip()
    if not email:
        raise SystemExit("Admin email is required via --email or ADMIN_EMAIL")
    try:
        email = validate_email(email, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise SystemExit(f"Admin email is invalid: {exc}") from exc

    password = resolve_password(args, settings.admin_password)
    try:
        async with AsyncSessionLocal() as session:
            user = await AuthService(session).create_platform_admin(
                email=email,
                password=password,
                full_name=full_name,
            )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Created platform admin {user.email}")


def main() -> None:
    asyncio.run(bootstrap())


if __name__ == "__main__":
    main()
