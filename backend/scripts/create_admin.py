"""Create (or reset) an admin user safely, e.g. on first deploy:

    python -m scripts.create_admin --username owner
    (the password is prompted; or set ADMIN_PASSWORD in the environment)
"""
import argparse
import asyncio
import getpass
import os
import re

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal, init_db
from app.core.config import settings
from app.models.staff_user import StaffUser


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", required=True)
    ap.add_argument("--role", choices=["admin", "kitchen", "waiter"], default="admin")
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,60}", args.username):
        raise SystemExit("username: 3-60 chars, letters/digits . _ -")
    pw = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (min 8): ")
    if len(pw) < 8 or pw.lower() in {"admin12345", "kitchen12345", "password", "12345678"}:
        raise SystemExit("Password too short or too common")
    if settings.AUTO_CREATE_TABLES:
        await init_db()
    async with SessionLocal() as db:
        u = (await db.execute(select(StaffUser).where(StaffUser.username == args.username.lower()))).scalar_one_or_none()
        if u:
            u.password_hash = hash_password(pw); u.role = args.role; u.is_active = True
            print(f"Updated user {u.username} ({u.role})")
        else:
            db.add(StaffUser(username=args.username.lower(), password_hash=hash_password(pw), role=args.role))
            print(f"Created {args.role} {args.username.lower()}")
        await db.commit()


if __name__ == "__main__":
    asyncio.run(main())
