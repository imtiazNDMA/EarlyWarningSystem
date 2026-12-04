"""Create an account from the command line; the way to make the first admin.

    python -m ews.auth.create_user <username> [--role admin|reviewer|viewer]

The password is read from EWS_NEW_USER_PASSWORD if set, otherwise prompted for.
"""

import argparse
import asyncio
import getpass
import os
import sys

from ews.auth.service import Role, create_user
from ews.core.db import create_engine, create_session_factory
from ews.core.settings import get_settings


async def _create(username: str, password: str, role: Role) -> None:
    engine = create_engine(get_settings().database_url)
    try:
        async with create_session_factory(engine)() as session:
            await create_user(session, username, password, role, actor=None)
            await session.commit()
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an account.")
    parser.add_argument("username")
    parser.add_argument(
        "--role", choices=["viewer", "reviewer", "admin"], default="admin"
    )
    args = parser.parse_args()
    password = os.getenv("EWS_NEW_USER_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < 12:
        sys.exit("The password must be at least 12 characters.")
    role: Role = args.role
    asyncio.run(_create(args.username, password, role))
    print(f"Created {args.role} {args.username}.")


if __name__ == "__main__":
    main()
