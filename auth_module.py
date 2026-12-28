"""Authentication helpers for QURIO SPARK.

Includes password authentication, teacher invitations, role checks, and
encrypted TOTP authenticator enrollment.
"""

import os
import secrets
import hashlib
import time

import pyotp
from cryptography.fernet import Fernet, InvalidToken

from datetime import datetime, timedelta, timezone
from functools import wraps

from werkzeug.security import generate_password_hash, check_password_hash
from flask import session, redirect, url_for, request, jsonify, abort

import database


INVITATION_EXPIRY_HOURS = 24
PASSWORD_RESET_TOKEN_TTL_SECONDS = 300
PASSWORD_RECOVERY_WINDOW_SECONDS = 900
PASSWORD_RECOVERY_USER_LIMIT = 5
PASSWORD_RECOVERY_IP_LIMIT = 20


def _current_time():
    """Return the current UTC time as an ISO-formatted string."""
    return datetime.now(timezone.utc).isoformat()


def _hash_token(token):
    """Hash an invitation token before storing it in the database."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_authenticator_cipher():
    """Return the Fernet cipher using the configured encryption key.

    TOTP_ENCRYPTION_KEY is the preferred variable. FERNET_KEY is accepted
    as a backward-compatible fallback.
    """
    key = (
        os.environ.get("TOTP_ENCRYPTION_KEY")
        or os.environ.get("FERNET_KEY")
    )

    if not key:
        raise RuntimeError(
            "TOTP_ENCRYPTION_KEY is not configured in the environment."
        )

    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError):
        raise RuntimeError("TOTP_ENCRYPTION_KEY is invalid.")


def encrypt_authenticator_secret(secret):
    """Encrypt an authenticator secret before database storage."""
    return get_authenticator_cipher().encrypt(
        secret.encode("utf-8")
    ).decode("utf-8")


def decrypt_authenticator_secret(encrypted_secret):
    """Decrypt an authenticator secret from database storage."""
    try:
        return get_authenticator_cipher().decrypt(
            encrypted_secret.encode("utf-8")
        ).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        raise RuntimeError(
            "Unable to decrypt authenticator secret. "
            "Check the configured TOTP_ENCRYPTION_KEY."
        )


def generate_authenticator_secret():
    """Generate a unique TOTP secret for a user."""
    return pyotp.random_base32()


def get_authenticator_uri(secret, username):
    """Generate the URI used to create the authenticator QR code."""
    return pyotp.TOTP(secret).provisioning_uri(
        name=username,
        issuer_name="QURIO SPARK"
    )


def verify_authenticator_code(secret, code):
    """Verify a six-digit authenticator code."""
    if not isinstance(code, str) or not code.isdigit() or len(code) != 6:
        return False

    return pyotp.TOTP(secret).verify(code, valid_window=1)


def start_authenticator_setup(user_id):
    """Create and store a pending authenticator secret for a user."""
    with database.get_connection() as con:
        existing = con.execute(
            "SELECT is_enabled FROM user_authenticator WHERE user_id = ?",
            (user_id,)
        ).fetchone()

        if existing and existing["is_enabled"]:
            raise ValueError("Authenticator is already enabled.")

        secret = generate_authenticator_secret()
        encrypted_secret = encrypt_authenticator_secret(secret)

        con.execute("""
            INSERT INTO user_authenticator (
                user_id,
                encrypted_secret,
                is_enabled,
                confirmed_at,
                last_used_counter,
                updated_at
            )
            VALUES (?, ?, 0, NULL, -1, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                encrypted_secret = excluded.encrypted_secret,
                is_enabled = 0,
                confirmed_at = NULL,
                last_used_counter = -1,
                updated_at = CURRENT_TIMESTAMP
        """, (user_id, encrypted_secret))

    return secret


def confirm_authenticator_setup(user_id, code):
    """Verify the first authenticator code and enable the authenticator."""
    if not isinstance(code, str) or not code.isdigit() or len(code) != 6:
        return False

    with database.get_connection() as con:
        row = con.execute("""
            SELECT encrypted_secret, is_enabled
            FROM user_authenticator
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if not row or row["is_enabled"] or not row["encrypted_secret"]:
            return False

        secret = decrypt_authenticator_secret(row["encrypted_secret"])
        totp = pyotp.TOTP(secret)
        current_counter = totp.timecode(datetime.now(timezone.utc))

        matched_counter = None
        for counter in (
            current_counter - 1,
            current_counter,
            current_counter + 1
        ):
            if counter >= 0 and totp.verify(
                code,
                for_time=counter * totp.interval
            ):
                matched_counter = counter
                break

        if matched_counter is None:
            return False

        result = con.execute("""
            UPDATE user_authenticator
            SET is_enabled = 1,
                confirmed_at = CURRENT_TIMESTAMP,
                last_used_counter = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
              AND is_enabled = 0
        """, (matched_counter, user_id))

        return result.rowcount == 1


def init_auth():
    """Create authentication tables and safely update existing databases."""
    with database.get_connection() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','teacher')),
                full_name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                must_change_password INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Add email column to existing databases if it is missing.
        columns = [
            row["name"]
            for row in con.execute("PRAGMA table_info(users)").fetchall()
        ]
        if "email" not in columns:
            con.execute("ALTER TABLE users ADD COLUMN email TEXT")

        con.execute("""
            CREATE TABLE IF NOT EXISTS teacher_class_assignments (
                teacher_id INTEGER NOT NULL
                    REFERENCES users(id) ON DELETE CASCADE,
                class_id INTEGER NOT NULL
                    REFERENCES classes(id) ON DELETE CASCADE,
                PRIMARY KEY (teacher_id, class_id)
            )
        """)

        # Secure, one-time teacher invitation tokens.
        con.execute("""
            CREATE TABLE IF NOT EXISTS teacher_invitations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL
                    REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Store encrypted authenticator configuration for each user.
        con.execute("""
            CREATE TABLE IF NOT EXISTS user_authenticator (
                user_id INTEGER PRIMARY KEY
                    REFERENCES users(id) ON DELETE CASCADE,
                encrypted_secret TEXT,
                is_enabled INTEGER NOT NULL DEFAULT 0
                    CHECK(is_enabled IN (0, 1)),
                confirmed_at TEXT,
                last_used_counter INTEGER NOT NULL DEFAULT -1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Durable, one-time password recovery authorizations and rate limits.
        # Only SHA-256 token hashes and hashed rate-limit keys are stored.
        con.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL,
                used_at INTEGER,
                created_at INTEGER NOT NULL
            )
        """)
        con.execute("""
            CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_user
            ON password_reset_tokens(user_id, expires_at)
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS password_recovery_attempts (
                bucket_hash TEXT PRIMARY KEY,
                window_started INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0
            )
        """)

        # Create the initial administrator if one does not exist.
        admin = con.execute(
            "SELECT id FROM users WHERE role='admin' LIMIT 1"
        ).fetchone()

        if admin is None:
            con.execute("""
                INSERT INTO users (
                    username,
                    password_hash,
                    role,
                    full_name,
                    must_change_password
                )
                VALUES (?, ?, 'admin', 'System Administrator', 1)
            """, (
                "admin",
                generate_password_hash("Admin@12345")
            ))


def current_user():
    """Return the currently logged-in active user."""
    uid = session.get("user_id")
    if not uid:
        return None

    with database.get_connection() as con:
        row = con.execute("""
            SELECT
                id,
                username,
                email,
                role,
                full_name,
                is_active,
                must_change_password
            FROM users
            WHERE id = ? AND is_active = 1
        """, (uid,)).fetchone()

    return dict(row) if row else None


def login_user(username, password):
    """Authenticate a user and create their session."""
    if not isinstance(username, str) or not isinstance(password, str):
        return None

    with database.get_connection() as con:
        row = con.execute(
            "SELECT * FROM users WHERE username=? COLLATE NOCASE",
            (username.strip(),)
        ).fetchone()

    if (
        not row
        or not row["is_active"]
        or not check_password_hash(row["password_hash"], password)
    ):
        return None

    session.clear()
    session["user_id"] = row["id"]
    session.permanent = True
    return dict(row)


def create_teacher_invitation(teacher_id):
    """Create a secure invitation token; only its hash is stored."""
    token = secrets.token_urlsafe(32)
    token_hash = _hash_token(token)

    now = datetime.now(timezone.utc)
    expires_at = (
        now + timedelta(hours=INVITATION_EXPIRY_HOURS)
    ).isoformat()

    with database.get_connection() as con:
        teacher = con.execute("""
            SELECT id, role, email, is_active
            FROM users
            WHERE id = ?
        """, (teacher_id,)).fetchone()

        if not teacher:
            raise ValueError("Teacher account not found.")
        if teacher["role"] != "teacher":
            raise ValueError("This account is not a teacher.")
        if not teacher["email"]:
            raise ValueError("Teacher email address is missing.")
        if not teacher["is_active"]:
            raise ValueError("This teacher account is inactive.")

        con.execute("""
            UPDATE teacher_invitations
            SET used_at = ?
            WHERE teacher_id = ?
              AND used_at IS NULL
        """, (_current_time(), teacher_id))

        con.execute("""
            INSERT INTO teacher_invitations (
                teacher_id,
                token_hash,
                expires_at
            )
            VALUES (?, ?, ?)
        """, (teacher_id, token_hash, expires_at))

    return token


def complete_teacher_password_setup(token, new_password):
    """Validate an invitation and set the teacher's password.

    Returns (success, message).
    """
    if not token:
        return False, "Invitation link is invalid."
    if not new_password or len(new_password) < 10:
        return False, "Password must contain at least 10 characters."

    token_hash = _hash_token(token)
    now = _current_time()

    with database.get_connection() as con:
        invitation = con.execute("""
            SELECT
                teacher_invitations.id,
                teacher_invitations.teacher_id,
                teacher_invitations.expires_at,
                teacher_invitations.used_at,
                users.is_active,
                users.role
            FROM teacher_invitations
            JOIN users
                ON users.id = teacher_invitations.teacher_id
            WHERE teacher_invitations.token_hash = ?
        """, (token_hash,)).fetchone()

        if not invitation:
            return False, "Invitation link is invalid."
        if invitation["used_at"]:
            return False, "This invitation link has already been used."
        if invitation["expires_at"] <= now:
            return False, "This invitation link has expired."
        if invitation["role"] != "teacher":
            return False, "Invalid teacher invitation."
        if not invitation["is_active"]:
            return False, "This teacher account is inactive."

        result = con.execute("""
            UPDATE teacher_invitations
            SET used_at = ?
            WHERE id = ?
              AND used_at IS NULL
              AND expires_at > ?
        """, (now, invitation["id"], now))

        if result.rowcount != 1:
            return False, "This invitation link is no longer valid."

        con.execute("""
            UPDATE users
            SET password_hash = ?,
                must_change_password = 0
            WHERE id = ?
              AND role = 'teacher'
        """, (
            generate_password_hash(new_password),
            invitation["teacher_id"]
        ))

    return True, "Password created successfully. You can now log in."


def assigned_class_ids(user_id):
    """Return all class IDs assigned to a teacher."""
    with database.get_connection() as con:
        rows = con.execute("""
            SELECT class_id
            FROM teacher_class_assignments
            WHERE teacher_id = ?
        """, (user_id,)).fetchall()

    return [row["class_id"] for row in rows]


def class_allowed(user, class_id):
    """Check whether a user can access a particular class."""
    return user and (
        user["role"] == "admin"
        or int(class_id) in assigned_class_ids(user["id"])
    )


def role_required(*roles):
    """Restrict a route to the specified user roles."""
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()

            if not user:
                if request.path.startswith("/api/"):
                    return jsonify({
                        "success": False,
                        "error": "Authentication required."
                    }), 401
                return redirect(url_for("login"))

            if user["role"] not in roles:
                if request.path.startswith("/api/"):
                    return jsonify({
                        "success": False,
                        "error": "You are not authorized to perform this action."
                    }), 403
                abort(403)

            return fn(*args, **kwargs)
        return wrapped
    return decorator

# --------------------------------------------------
# AUTHENTICATOR-VERIFIED PASSWORD RECOVERY
# --------------------------------------------------

def _recovery_bucket_hash(value):
    """Hash a rate-limit bucket key so raw usernames/IPs are not stored."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _consume_recovery_bucket(con, bucket_hash, limit, now):
    """Record one recovery attempt and return whether it is within the limit."""
    row = con.execute(
        "SELECT window_started, attempts FROM password_recovery_attempts WHERE bucket_hash = ?",
        (bucket_hash,)
    ).fetchone()

    if not row or now - int(row["window_started"]) >= PASSWORD_RECOVERY_WINDOW_SECONDS:
        con.execute("""
            INSERT INTO password_recovery_attempts (bucket_hash, window_started, attempts)
            VALUES (?, ?, 1)
            ON CONFLICT(bucket_hash) DO UPDATE SET
                window_started = excluded.window_started,
                attempts = 1
        """, (bucket_hash, now))
        return True

    if int(row["attempts"]) >= limit:
        return False

    con.execute(
        "UPDATE password_recovery_attempts SET attempts = attempts + 1 WHERE bucket_hash = ?",
        (bucket_hash,)
    )
    return True


def issue_password_reset_token(username, code, ip_address="", expected_role=None):
    """Verify an enabled TOTP authenticator and issue a five-minute reset token.

    Returns (raw_token, role) on success, otherwise None. The TOTP counter is
    advanced atomically so the same six-digit code cannot be reused.
    """
    if not isinstance(username, str) or not username.strip():
        return None
    if not isinstance(code, str) or not code.isdigit() or len(code) != 6:
        return None
    if expected_role not in (None, "admin", "teacher"):
        return None

    normalized_username = username.strip().casefold()
    ip_value = str(ip_address or "unknown")
    user_bucket = _recovery_bucket_hash(
        "password-recovery:user:" + ip_value + ":" + normalized_username
    )
    ip_bucket = _recovery_bucket_hash("password-recovery:ip:" + ip_value)
    now = int(time.time())

    with database.get_connection() as con:
        user_allowed = _consume_recovery_bucket(
            con, user_bucket, PASSWORD_RECOVERY_USER_LIMIT, now
        )
        ip_allowed = _consume_recovery_bucket(
            con, ip_bucket, PASSWORD_RECOVERY_IP_LIMIT, now
        )
        if not user_allowed or not ip_allowed:
            return None

        row = con.execute("""
            SELECT u.id, u.role, a.encrypted_secret, a.last_used_counter
            FROM users AS u
            JOIN user_authenticator AS a ON a.user_id = u.id
            WHERE u.username = ? COLLATE NOCASE
              AND u.is_active = 1
              AND a.is_enabled = 1
              AND a.encrypted_secret IS NOT NULL
        """, (username.strip(),)).fetchone()

        if not row or (expected_role and row["role"] != expected_role):
            return None

        secret = decrypt_authenticator_secret(row["encrypted_secret"])
        totp = pyotp.TOTP(secret)
        current_counter = int(now // totp.interval)
        matched_counter = None

        # Prefer the current time-step, then allow one step of clock drift.
        for counter in (current_counter, current_counter - 1, current_counter + 1):
            if counter < 0:
                continue
            if totp.verify(code, for_time=counter * totp.interval):
                matched_counter = counter
                break

        if matched_counter is None:
            return None

        # Compare-and-set prevents a code from being accepted more than once.
        updated = con.execute("""
            UPDATE user_authenticator
            SET last_used_counter = ?, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
              AND is_enabled = 1
              AND last_used_counter < ?
        """, (matched_counter, row["id"], matched_counter))
        if updated.rowcount != 1:
            return None

        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = now + PASSWORD_RESET_TOKEN_TTL_SECONDS

        # A newly issued token invalidates any earlier outstanding reset token.
        con.execute("""
            UPDATE password_reset_tokens
            SET used_at = ?
            WHERE user_id = ? AND used_at IS NULL
        """, (now, row["id"]))
        con.execute("""
            INSERT INTO password_reset_tokens (token_hash, user_id, expires_at, used_at, created_at)
            VALUES (?, ?, ?, NULL, ?)
        """, (token_hash, row["id"], expires_at, now))

        # Old records are not needed after their expiry window.
        con.execute(
            "DELETE FROM password_reset_tokens WHERE expires_at < ?",
            (now - 86400,)
        )

        return raw_token, row["role"]


def is_password_reset_token_valid(raw_token):
    """Return True only for an unused, unexpired reset token and active user."""
    if not isinstance(raw_token, str) or not raw_token:
        return False
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = int(time.time())
    with database.get_connection() as con:
        row = con.execute("""
            SELECT 1
            FROM password_reset_tokens AS t
            JOIN users AS u ON u.id = t.user_id
            WHERE t.token_hash = ?
              AND t.used_at IS NULL
              AND t.expires_at > ?
              AND u.is_active = 1
        """, (token_hash, now)).fetchone()
    return row is not None


def reset_password_with_token(raw_token, new_password):
    """Consume a valid reset token and update the user's password once."""
    if not isinstance(raw_token, str) or not raw_token:
        return False
    if not isinstance(new_password, str) or len(new_password) < 10:
        return False

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = int(time.time())
    password_hash = generate_password_hash(new_password)

    with database.get_connection() as con:
        row = con.execute("""
            SELECT t.user_id
            FROM password_reset_tokens AS t
            JOIN users AS u ON u.id = t.user_id
            WHERE t.token_hash = ?
              AND t.used_at IS NULL
              AND t.expires_at > ?
              AND u.is_active = 1
        """, (token_hash, now)).fetchone()
        if not row:
            return False

        consumed = con.execute("""
            UPDATE password_reset_tokens
            SET used_at = ?
            WHERE token_hash = ?
              AND used_at IS NULL
              AND expires_at > ?
        """, (now, token_hash, now))
        if consumed.rowcount != 1:
            return False

        updated = con.execute("""
            UPDATE users
            SET password_hash = ?, must_change_password = 0
            WHERE id = ? AND is_active = 1
        """, (password_hash, row["user_id"]))
        return updated.rowcount == 1

