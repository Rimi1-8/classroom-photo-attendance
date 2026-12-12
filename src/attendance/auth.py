"""Server-side credentials, expiring login sessions and class authorization."""

import hashlib
import hmac
import secrets
import time

from attendance.domain import Actor
from attendance.storage import now

ITERATIONS = 600_000


def password_hash(password):
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password between 12 and 256 characters.")
    salt = secrets.token_hex(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
    return "|".join(("pbkdf2_sha256", str(ITERATIONS), salt, result.hex()))


def password_matches(password, stored):
    try:
        _, iterations, salt, expected = stored.split("|")
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt), int(iterations)
        )
        return hmac.compare_digest(actual.hex(), expected)
    except (ValueError, TypeError):
        return False


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def actor_from_row(row):
    return Actor(row["id"], row["username"], row["display_name"], row["role"])


def require_actor(c, token):
    if not token:
        raise PermissionError("Please sign in.")
    row = c.execute(
        """SELECT a.* FROM accounts a JOIN auth_sessions s ON s.account_id=a.id
        WHERE s.token_hash=? AND s.expires_at>? AND a.active=1""",
        (token_hash(token), time.time()),
    ).fetchone()
    if row is None:
        raise PermissionError("Your login has expired. Please sign in again.")
    return actor_from_row(row)


def require_admin(actor):
    if actor.role != "admin":
        raise PermissionError("Administrator access is required.")


def require_class(c, actor, class_name):
    if (
        actor.role != "admin"
        and not c.execute(
            "SELECT 1 FROM teacher_classes WHERE account_id=? AND class_name=?",
            (actor.id, class_name),
        ).fetchone()
    ):
        raise PermissionError("You are not assigned to this class.")


def require_owner(c, actor, session_id):
    session = c.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if session is None:
        raise ValueError("Session not found.")
    require_class(c, actor, session["class_name"])
    if actor.role != "admin" and session["owner_id"] != actor.id:
        raise PermissionError("This session belongs to another teacher.")
    return session


class Auth:
    def __init__(self, database, settings):
        self.db, self.settings = database, settings

    def has_accounts(self):
        with self.db.connect() as c:
            return c.execute("SELECT 1 FROM accounts LIMIT 1").fetchone() is not None

    def bootstrap(self, username, name, password):
        hashed = password_hash(password)
        username, name = username.strip().lower(), name.strip()
        if not username or not name or len(username) > 80 or len(name) > 120:
            raise ValueError("Enter a valid username and display name.")
        with self.db.connect(write=True) as c:
            if c.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                raise PermissionError("An administrator has already been created.")
            c.execute(
                "INSERT INTO accounts(username,display_name,password_hash,role,created_at) VALUES(?,?,?,'admin',?)",
                (username, name, hashed, now()),
            )

    def login(self, username, password):
        username = username.strip().lower()[:80]
        error, token = None, None
        with self.db.connect(write=True) as c:
            attempt = c.execute(
                "SELECT * FROM login_attempts WHERE username=?", (username,)
            ).fetchone()
            if attempt and attempt["locked_until"] > time.time():
                error = "Too many attempts. Try again in a few minutes."
            else:
                row = c.execute(
                    "SELECT * FROM accounts WHERE username=? AND active=1", (username,)
                ).fetchone()
                if (
                    row
                    and len(password) <= 256
                    and password_matches(password, row["password_hash"])
                ):
                    token = secrets.token_urlsafe(32)
                    c.execute("DELETE FROM auth_sessions WHERE expires_at<=?", (time.time(),))
                    c.execute(
                        "INSERT INTO auth_sessions VALUES(?,?,?)",
                        (
                            token_hash(token),
                            row["id"],
                            time.time() + self.settings.login_lifetime_hours * 3600,
                        ),
                    )
                    c.execute("DELETE FROM login_attempts WHERE username=?", (username,))
                else:
                    failures = (attempt["failures"] if attempt else 0) + 1
                    c.execute(
                        """INSERT INTO login_attempts VALUES(?,?,?) ON CONFLICT(username)
                        DO UPDATE SET failures=excluded.failures,locked_until=excluded.locked_until""",
                        (username, failures, time.time() + 300 if failures >= 5 else 0),
                    )
                    error = "Incorrect username or password."
        if error:
            raise PermissionError(error)
        return token

    def logout(self, token):
        with self.db.connect(write=True) as c:
            c.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash(token),))
