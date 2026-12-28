"""Admin commands. Doctors can't sign themselves up; create their accounts here.

    python -m app.manage create-doctor --name "Dr. Sara Ali" --email sara@clinic.org --specialty Endocrinology
"""

import argparse
import getpass
import sys

from .accounts import EmailTaken, create_user
from .routers.auth import check_password
from .store import get_store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="cmd", required=True)
    doc = sub.add_parser("create-doctor", help="create a doctor account")
    doc.add_argument("--name", required=True)
    doc.add_argument("--email", required=True)
    doc.add_argument("--specialty", default=None)
    args = parser.parse_args(argv)

    password = getpass.getpass("Password for the new doctor: ")
    try:
        check_password(password)
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    try:
        user = create_user(get_store(), role="doctor", full_name=args.name, email=args.email, password=password, specialty=args.specialty)
    except EmailTaken:
        print("An account with this email already exists.", file=sys.stderr)
        return 1
    print(f"Created doctor {user['full_name']} <{user['email']}> ({user['id']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
