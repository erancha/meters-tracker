"""Maps a signed-in Google address to the account it works in.

An address with no access row becomes an owner of its own account, keyed by its lowercase
address. A delegate row names the owner account the address works in. The deployment's admin
address is named by the stack, not by an access row: signed_in marks it on the user, which keeps
its ordinary account.
"""

from dataclasses import dataclass, replace

OWNER = "owner"
DELEGATE = "delegate"


@dataclass
class User:
    email: str
    account: str
    role: str
    # True only for the deployment's admin, set by signed_in from the stack's admin address; a
    # user the engine makes for another address (a greeting) is never the one asking.
    admin: bool = False


def _user(row) -> User:
    return User(email=row["email"], account=row["account"], role=row["role"])


def is_admin(email: str, admin_email: str) -> bool:
    return email.lower() == admin_email.lower()


def signed_in(store, email: str, admin_email: str) -> User:
    """The user a signed-in address acts as, marked admin when it is the stack's admin."""
    return replace(resolve(store, email), admin=is_admin(email, admin_email))


def resolve(store, email: str) -> User:
    address = email.lower()
    row = store.access_get(address)
    if row is not None:
        return _user(row)
    if store.access_put_if_absent(address, address, OWNER):
        return User(email=address, account=address, role=OWNER)
    return _user(store.access_get(address))
