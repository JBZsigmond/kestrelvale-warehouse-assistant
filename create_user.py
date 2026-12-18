"""Create a login for the web interface. Run by hand: python create_user.py"""
import sys
from getpass import getpass

from auth import ALLOWED_ROLES, USERS_DB_PATH, create_user


def main():
    username = input("Username: ").strip()
    role = input("Role (" + " / ".join(ALLOWED_ROLES) + "): ").strip().lower()
    password = getpass("Password: ")
    again = getpass("Password again: ")
    if password != again:
        print("The passwords do not match. No user was created.")
        sys.exit(1)
    try:
        create_user(username, password, role)
    except ValueError as error:
        print(error)
        sys.exit(1)
    print(f"User '{username}' created in {USERS_DB_PATH}.")


if __name__ == "__main__":
    main()
