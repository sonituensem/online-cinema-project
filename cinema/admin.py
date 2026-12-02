from getpass import getpass

from pydantic import EmailStr, TypeAdapter
from sqlalchemy.orm import Session

from cinema.database import database_url, make_engine
from cinema.models.accounts import Role, User
from cinema.services.accounts import PASSWORD_HASH, check_password, find_user


def main() -> None:
    email = TypeAdapter(EmailStr).validate_python(input("Administrator email: ").strip()).casefold()
    password = getpass("Administrator password: ")
    check_password(password)
    engine = make_engine(database_url())
    try:
        with Session(engine) as db, db.begin():
            if find_user(db, email):
                raise SystemExit("That email is already registered.")
            db.add(User(email=email, password_hash=PASSWORD_HASH.hash(password), role=Role.ADMIN, active=True))
    finally:
        engine.dispose()
    print("Administrator created.")


if __name__ == "__main__":
    main()
