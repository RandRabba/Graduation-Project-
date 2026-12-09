"""Firebase Authentication accounts, changed with the Admin SDK.

A separate class so the tests can replace it (``app.dependency_overrides[get_accounts]``)
without a Firebase project.
"""

from firebase_admin import auth as firebase_auth

from app.core.firebase import initialize_firebase


class EmailTaken(Exception):
    """Another account already signs in with this email."""


class FirebaseAccounts:
    def uid_for_email(self, email: str) -> str | None:
        """The uid of the account that signs in with [email]; None if there is none."""
        initialize_firebase()
        try:
            return firebase_auth.get_user_by_email(email).uid
        except firebase_auth.UserNotFoundError:
            return None

    def set_email(self, uid: str, email: str) -> None:
        """Changes the sign-in email at once, marked as not verified."""
        initialize_firebase()
        try:
            firebase_auth.update_user(uid, email=email, email_verified=False)
        except firebase_auth.EmailAlreadyExistsError as exc:
            raise EmailTaken(email) from exc

    def custom_token(self, uid: str) -> str:
        """A token the app signs in with (``signInWithCustomToken``) to keep its session."""
        initialize_firebase()
        token = firebase_auth.create_custom_token(uid)
        return token.decode("utf-8") if isinstance(token, bytes) else str(token)


def get_accounts() -> FirebaseAccounts:
    return FirebaseAccounts()
