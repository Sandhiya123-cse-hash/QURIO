
"""Authentication helpers for PLICKERS 2.0."""

import secrets
import hashlib
import os

import pyotp
from cryptography.fernet import Fernet, InvalidToken

from datetime import datetime, timedelta, timezone
from functools import wraps

from werkzeug.security import generate_password_hash, check_password_hash
from flask import session, redirect, url_for, request, jsonify, abort

import database


INVITATION_EXPIRY_HOURS = 24


# Authenticator secrets are encrypted at rest. Reuse the existing key.
# Older QURIO versions used TOTP_ENCRYPTION_KEY; newer recovery code may
# use FERNET_KEY. Prefer TOTP_ENCRYPTION_KEY to match the original setup
# module, and use FERNET_KEY only as a backward-compatible fallback.
def _get_fernet():
    key = (
        os.environ.get("TOTP_ENCRYPTION_KEY")
        or os.environ.get("FERNET_KEY")
    )
    if not key:
        raise RuntimeError(
            "TOTP_ENCRYPTION_KEY or FERNET_KEY is not configured."
        )
    try:
        return Fernet(key.encode("utf-8"))
    except (TypeError, ValueError):
        raise RuntimeError(
            "The configured Authenticator encryption key is invalid."
        )


def _current_time():
    """Return the current UTC time as an ISO-formatted string."""
    return datetime.now(timezone.utc).isoformat()


def _hash_token(token):
    """Hash an invitation token before storing it in the database."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def init_auth():
    """Create and safely migrate authentication and multi-school tables."""
    with database.get_connection() as con:
        columns = [row["name"] for row in con.execute("PRAGMA table_info(users)").fetchall()]
        if not columns:
            con.execute("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('super_admin','admin','teacher')),
                    full_name TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    must_change_password INTEGER NOT NULL DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    email TEXT,
                    school_id INTEGER
                )
            """)
        else:
            # Rebuild the legacy users table only when its role constraint is outdated.
            sql_row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
            table_sql = (sql_row["sql"] or "") if sql_row else ""
            if "super_admin" not in table_sql:
                con.execute("PRAGMA foreign_keys=OFF")
                con.execute("""
                    CREATE TABLE users_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('super_admin','admin','teacher')),
                        full_name TEXT NOT NULL,
                        is_active INTEGER NOT NULL DEFAULT 1,
                        must_change_password INTEGER NOT NULL DEFAULT 1,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        email TEXT,
                        school_id INTEGER
                    )
                """)
                old_cols = [r["name"] for r in con.execute("PRAGMA table_info(users)").fetchall()]
                def oldcol(name, fallback):
                    return name if name in old_cols else fallback
                con.execute(f"""
                    INSERT INTO users_new
                    (id, username, password_hash, role, full_name, is_active,
                     must_change_password, created_at, email, school_id)
                    SELECT id, username, password_hash, role, full_name, is_active,
                           must_change_password, {oldcol('created_at', 'CURRENT_TIMESTAMP')},
                           {oldcol('email', 'NULL')}, {oldcol('school_id', 'NULL')}
                    FROM users
                """)
                con.execute("DROP TABLE users")
                con.execute("ALTER TABLE users_new RENAME TO users")
                con.execute("PRAGMA foreign_keys=ON")
            else:
                if "email" not in columns:
                    con.execute("ALTER TABLE users ADD COLUMN email TEXT")
                if "school_id" not in columns:
                    con.execute("ALTER TABLE users ADD COLUMN school_id INTEGER")

        con.execute("""
            CREATE TABLE IF NOT EXISTS schools (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                school_name TEXT NOT NULL,
                school_code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS password_reset_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'pending',
                requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TIMESTAMP,
                reviewed_by INTEGER
            )
        """)
        for table in ("classes", "students"):
            cols = [r["name"] for r in con.execute(f"PRAGMA table_info({table})").fetchall()]
            if "school_id" not in cols:
                con.execute(f"ALTER TABLE {table} ADD COLUMN school_id INTEGER")
        con.execute("CREATE INDEX IF NOT EXISTS idx_users_school_role ON users(school_id, role)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_classes_school ON classes(school_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_students_school ON students(school_id)")

        school = con.execute("SELECT id FROM schools WHERE school_code='DEFAULT'").fetchone()
        if not school:
            cur = con.execute(
                "INSERT INTO schools (school_name, school_code) VALUES (?, ?)",
                ("QURIO Default School", "DEFAULT")
            )
            default_school_id = cur.lastrowid
        else:
            default_school_id = school["id"]

        # Preserve all legacy records by assigning them to the existing default school.
        con.execute(
            "UPDATE users SET school_id=? WHERE role IN ('admin','teacher') AND school_id IS NULL",
            (default_school_id,)
        )
        con.execute("UPDATE classes SET school_id=? WHERE school_id IS NULL", (default_school_id,))
        con.execute("UPDATE students SET school_id=? WHERE school_id IS NULL", (default_school_id,))

        # Keep the platform role label consistent with the dashboard.
        con.execute(
            "UPDATE users SET full_name='Super Administrator' "
            "WHERE role='super_admin' AND full_name='System Administrator'"
        )

        # Ensure a single permanent platform owner account exists.
        super_admin = con.execute(
            "SELECT id FROM users WHERE role='super_admin' LIMIT 1"
        ).fetchone()
        if not super_admin:
            con.execute("""
                INSERT INTO users
                (username, password_hash, role, full_name, is_active,
                 must_change_password, school_id)
                VALUES (?, ?, 'super_admin', ?, 1, 0, NULL)
            """, (
                "superadmin@123",
                generate_password_hash("welcome@123"),
                "Super Administrator"
            ))

        # School Admin accounts are created only by the Super Administrator.


    # Rebuild the classes table once so identical class/section/year names can
    # exist independently in different schools while preserving every class ID.
    with database.get_connection() as con:
        con.execute("PRAGMA foreign_keys=OFF")
        class_sql_row = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='classes'"
        ).fetchone()
        class_sql = (class_sql_row["sql"] or "") if class_sql_row else ""
        normalized_sql = " ".join(class_sql.lower().split())
        if "unique (class_name, section, academic_year)" in normalized_sql:
            con.execute("""
                CREATE TABLE classes_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    class_name TEXT NOT NULL,
                    section TEXT NOT NULL,
                    academic_year TEXT NOT NULL,
                    is_archived INTEGER NOT NULL DEFAULT 0 CHECK (is_archived IN (0,1)),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    school_id INTEGER
                )
            """)
            con.execute("""
                INSERT INTO classes_new
                    (id, class_name, section, academic_year, is_archived, created_at, school_id)
                SELECT id, class_name, section, academic_year, is_archived, created_at, school_id
                FROM classes
            """)
            con.execute("DROP TABLE classes")
            con.execute("ALTER TABLE classes_new RENAME TO classes")
            con.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_classes_school_identity
                ON classes(class_name, section, academic_year, school_id)
            """)
            con.execute("CREATE INDEX IF NOT EXISTS idx_classes_school ON classes(school_id)")

    # Academic regulations belong to a school, not to the whole platform.
    # Rebuild the legacy globally-unique table using a school-scoped key.
    with database.get_connection() as con:
        regulation_cols = [r["name"] for r in con.execute("PRAGMA table_info(academic_years)").fetchall()]
        regulation_sql_row = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='academic_years'"
        ).fetchone()
        regulation_sql = (regulation_sql_row["sql"] or "") if regulation_sql_row else ""
        normalized_regulation_sql = " ".join(regulation_sql.lower().split())
        if "school_id" not in regulation_cols or "unique (academic_year, school_id)" not in normalized_regulation_sql:
            old_years = [r["academic_year"] for r in con.execute(
                "SELECT academic_year FROM academic_years"
            ).fetchall()]
            con.execute("DROP TABLE IF EXISTS academic_years_new")
            con.execute("""
                CREATE TABLE academic_years_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    academic_year TEXT NOT NULL,
                    school_id INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (academic_year, school_id)
                )
            """)
            # Existing class-year pairs are authoritative and retain their school ownership.
            con.execute("""
                INSERT OR IGNORE INTO academic_years_new (academic_year, school_id)
                SELECT DISTINCT academic_year, school_id
                FROM classes
                WHERE school_id IS NOT NULL
            """)
            # Preserve orphaned legacy regulations in the default school only.
            default_school = con.execute(
                "SELECT id FROM schools WHERE school_code='DEFAULT'"
            ).fetchone()
            if default_school:
                for year in old_years:
                    # Only orphaned regulations can safely be attributed to the
                    # legacy default school. If any school already owns a class
                    # in this year, do not copy that regulation into another school.
                    has_class_owner = con.execute(
                        "SELECT 1 FROM classes WHERE academic_year = ? LIMIT 1", (year,)
                    ).fetchone()
                    if not has_class_owner:
                        con.execute(
                            "INSERT OR IGNORE INTO academic_years_new (academic_year, school_id) VALUES (?, ?)",
                            (year, default_school["id"])
                        )
            con.execute("DROP TABLE academic_years")
            con.execute("ALTER TABLE academic_years_new RENAME TO academic_years")
        con.execute("CREATE INDEX IF NOT EXISTS idx_academic_years_school ON academic_years(school_id)")

        # This relation is required by teacher assignment and classroom access.
        # Older project databases may not contain it yet.
        con.execute("""
            CREATE TABLE IF NOT EXISTS teacher_class_assignments (
                teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
                PRIMARY KEY (teacher_id, class_id)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_teacher_class_teacher ON teacher_class_assignments(teacher_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_teacher_class_class ON teacher_class_assignments(class_id)")


    # Per-user authenticator enrollment and verification state.
    with database.get_connection() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS user_authenticator (
                user_id INTEGER PRIMARY KEY
                    REFERENCES users(id) ON DELETE CASCADE,
                encrypted_secret TEXT NOT NULL,
                is_enabled INTEGER NOT NULL DEFAULT 0,
                confirmed_at TEXT,
                last_used_step INTEGER NOT NULL DEFAULT -1,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT
            )
        """)

        # Migrate older authenticator tables without deleting enrollment data.
        authenticator_columns = {
            row["name"]
            for row in con.execute("PRAGMA table_info(user_authenticator)").fetchall()
        }
        if "last_used_step" not in authenticator_columns:
            con.execute("""
                ALTER TABLE user_authenticator
                ADD COLUMN last_used_step INTEGER NOT NULL DEFAULT -1
            """)
            if "last_used_counter" in authenticator_columns:
                con.execute("""
                    UPDATE user_authenticator
                    SET last_used_step = last_used_counter
                """)
        if "failed_attempts" not in authenticator_columns:
            con.execute("""
                ALTER TABLE user_authenticator
                ADD COLUMN failed_attempts INTEGER NOT NULL DEFAULT 0
            """)
        if "locked_until" not in authenticator_columns:
            con.execute("""
                ALTER TABLE user_authenticator
                ADD COLUMN locked_until TEXT
            """)

def current_user():
    """Return the currently logged-in active user."""

    uid = session.get("user_id")

    if not uid:
        return None

    with database.get_connection() as con:
        row = con.execute('''
            SELECT
                id,
                username,
                email,
                role,
                full_name,
                is_active,
                must_change_password,
                school_id
            FROM users
            WHERE id = ? AND is_active = 1
        ''', (uid,)).fetchone()

        return dict(row) if row else None


def login_user(username, password):
    """Authenticate a user and create their session."""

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
    """
    Create a secure invitation token.

    Only the token hash is stored in SQLite.
    The original token is returned for the invitation email.
    """

    token = secrets.token_urlsafe(32)
    token_hash = _hash_token(token)

    now = datetime.now(timezone.utc)
    expires_at = (
        now + timedelta(hours=INVITATION_EXPIRY_HOURS)
    ).isoformat()

    with database.get_connection() as con:

        teacher = con.execute('''
            SELECT id, role, email, is_active
            FROM users
            WHERE id = ?
        ''', (teacher_id,)).fetchone()

        if not teacher:
            raise ValueError("Teacher account not found.")

        if teacher["role"] != "teacher":
            raise ValueError("This account is not a teacher.")

        if not teacher["email"]:
            raise ValueError("Teacher email address is missing.")

        if not teacher["is_active"]:
            raise ValueError("This teacher account is inactive.")

        # Invalidate older unused invitations.
        con.execute('''
            UPDATE teacher_invitations
            SET used_at = ?
            WHERE teacher_id = ?
              AND used_at IS NULL
        ''', (_current_time(), teacher_id))

        con.execute('''
            INSERT INTO teacher_invitations (
                teacher_id,
                token_hash,
                expires_at
            )
            VALUES (?, ?, ?)
        ''', (
            teacher_id,
            token_hash,
            expires_at
        ))

    return token


def complete_teacher_password_setup(token, new_password):
    """
    Validate an invitation and set the teacher's password.

    Returns (success, message).
    """

    if not token:
        return False, "Invitation link is invalid."

    if not new_password or len(new_password) < 10:
        return False, "Password must contain at least 10 characters."

    token_hash = _hash_token(token)
    now = _current_time()

    with database.get_connection() as con:

        invitation = con.execute('''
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
        ''', (token_hash,)).fetchone()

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

        # Mark the invitation as used.
        result = con.execute('''
            UPDATE teacher_invitations
            SET used_at = ?
            WHERE id = ?
              AND used_at IS NULL
              AND expires_at > ?
        ''', (
            now,
            invitation["id"],
            now
        ))

        if result.rowcount != 1:
            return False, "This invitation link is no longer valid."

        # Save the teacher's chosen password.
        con.execute('''
            UPDATE users
            SET password_hash = ?,
                must_change_password = 0
            WHERE id = ?
              AND role = 'teacher'
        ''', (
            generate_password_hash(new_password),
            invitation["teacher_id"]
        ))

    return True, "Password created successfully. You can now log in."


def assigned_class_ids(user_id):
    """Return all class IDs assigned to a teacher."""

    with database.get_connection() as con:
        rows = con.execute('''
            SELECT class_id
            FROM teacher_class_assignments
            WHERE teacher_id = ?
        ''', (user_id,)).fetchall()

    return [row["class_id"] for row in rows]


def class_allowed(user, class_id):
    """Check whether a user can access a particular class."""

    if not user:
        return False
    if user["role"] == "super_admin":
        return False
    if user["role"] == "admin":
        with database.get_connection() as con:
            row = con.execute("SELECT school_id FROM classes WHERE id=?", (class_id,)).fetchone()
        return bool(row and row["school_id"] == user.get("school_id"))
    return int(class_id) in assigned_class_ids(user["id"])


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


# ==========================================
# AUTHENTICATOR FUNCTIONS
# ==========================================

def get_authenticator_uri(secret, username):
    """Build the Google Authenticator provisioning URI."""
    return pyotp.TOTP(secret).provisioning_uri(
        name=username,
        issuer_name="QURIO SPARK"
    )


def start_authenticator_setup(user_id):
    """
    Start or restart authenticator enrollment for an active user.

    Returns the Base32 secret and provisioning URI. The secret should only
    be shown as part of the QR/enrollment screen and must never be logged.
    """
    secret = pyotp.random_base32()
    encrypted_secret = _get_fernet().encrypt(
        secret.encode("utf-8")
    ).decode("utf-8")

    with database.get_connection() as con:
        user = con.execute("""
            SELECT username
            FROM users
            WHERE id = ? AND is_active = 1
        """, (user_id,)).fetchone()

        if not user:
            raise ValueError("Active user account not found.")

        con.execute("""
            INSERT INTO user_authenticator (
                user_id, encrypted_secret, is_enabled, confirmed_at,
                last_used_step, failed_attempts, locked_until
            )
            VALUES (?, ?, 0, NULL, -1, 0, NULL)
            ON CONFLICT(user_id) DO UPDATE SET
                encrypted_secret = excluded.encrypted_secret,
                is_enabled = 0,
                confirmed_at = NULL,
                last_used_step = -1,
                failed_attempts = 0,
                locked_until = NULL
        """, (user_id, encrypted_secret))

    return secret


def confirm_authenticator_setup(user_id, otp):
    """
    Confirm initial enrollment. The authenticator is not enabled until
    a valid six-digit code is supplied.
    """
    if not isinstance(otp, str) or not otp.isdigit() or len(otp) != 6:
        return False

    with database.get_connection() as con:
        row = con.execute("""
            SELECT encrypted_secret, is_enabled
            FROM user_authenticator
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if not row or row["is_enabled"]:
            return False

        try:
            secret = _get_fernet().decrypt(
                row["encrypted_secret"].encode("utf-8")
            ).decode("utf-8")
        except (InvalidToken, ValueError, TypeError):
            return False

        totp = pyotp.TOTP(secret)
        now = datetime.now(timezone.utc)
        current_step = int(now.timestamp()) // 30

        # Accept a small clock-skew window, then record the exact matched step.
        matched_step = None
        for step in (current_step - 1, current_step, current_step + 1):
            if totp.verify(otp, for_time=step * 30, valid_window=0):
                matched_step = step
                break

        if matched_step is None:
            return False

        result = con.execute("""
            UPDATE user_authenticator
            SET is_enabled = 1,
                confirmed_at = ?,
                last_used_step = ?,
                failed_attempts = 0,
                locked_until = NULL
            WHERE user_id = ? AND is_enabled = 0
        """, (now.isoformat(), matched_step, user_id))

        return result.rowcount == 1


def authenticator_enabled(user_id):
    """Return True only when the user's authenticator has been confirmed."""
    with database.get_connection() as con:
        row = con.execute("""
            SELECT is_enabled
            FROM user_authenticator
            WHERE user_id = ?
        """, (user_id,)).fetchone()

    return bool(row and row["is_enabled"])


def verify_authenticator_otp(user_id, otp):
    """
    Verify a code for an enabled authenticator and prevent reuse of a
    previously accepted 30-second time step.

    Apply request-level rate limiting in the Flask route that calls this.
    """
    if not isinstance(otp, str) or not otp.isdigit() or len(otp) != 6:
        return False

    with database.get_connection() as con:
        row = con.execute("""
            SELECT encrypted_secret, is_enabled, last_used_step
            FROM user_authenticator
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if not row or not row["is_enabled"]:
            return False

        try:
            secret = _get_fernet().decrypt(
                row["encrypted_secret"].encode("utf-8")
            ).decode("utf-8")
        except (InvalidToken, ValueError, TypeError):
            return False

        totp = pyotp.TOTP(secret)
        current_step = int(datetime.now(timezone.utc).timestamp()) // 30

        matched_step = None
        for step in (current_step - 1, current_step, current_step + 1):
            if step > row["last_used_step"] and totp.verify(
                otp, for_time=step * 30, valid_window=0
            ):
                matched_step = step
                break

        if matched_step is None:
            return False

        # Conditional update prevents two concurrent requests from accepting
        # the same time-step code.
        result = con.execute("""
            UPDATE user_authenticator
            SET last_used_step = ?
            WHERE user_id = ?
              AND is_enabled = 1
              AND last_used_step < ?
        """, (matched_step, user_id, matched_step))

        return result.rowcount == 1


# ==========================================
# PASSWORD RECOVERY USING GOOGLE AUTHENTICATOR
# ==========================================

PASSWORD_RESET_TOKEN_SECONDS = 300
AUTHENTICATOR_MAX_FAILED_ATTEMPTS = 5
AUTHENTICATOR_LOCK_SECONDS = 600


def _ensure_password_recovery_schema(con):
    """Create the one-time password-reset token table if it does not exist."""
    con.execute("""
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at INTEGER NOT NULL,
            used_at INTEGER,
            created_at INTEGER NOT NULL
        )
    """)
    con.execute("""
        CREATE INDEX IF NOT EXISTS idx_password_reset_tokens_user
        ON password_reset_tokens(user_id)
    """)


def _ensure_authenticator_recovery_columns(con):
    """Safely add recovery protection columns to older authenticator tables."""
    columns = {
        row["name"]
        for row in con.execute("PRAGMA table_info(user_authenticator)").fetchall()
    }

    if "last_used_step" not in columns:
        con.execute("""
            ALTER TABLE user_authenticator
            ADD COLUMN last_used_step INTEGER NOT NULL DEFAULT -1
        """)
        if "last_used_counter" in columns:
            con.execute("""
                UPDATE user_authenticator
                SET last_used_step = last_used_counter
            """)

    if "failed_attempts" not in columns:
        con.execute("""
            ALTER TABLE user_authenticator
            ADD COLUMN failed_attempts INTEGER NOT NULL DEFAULT 0
        """)

    if "locked_until" not in columns:
        con.execute("""
            ALTER TABLE user_authenticator
            ADD COLUMN locked_until TEXT
        """)


def authenticator_enabled(user_id):
    """Return True only when this user's authenticator has been confirmed."""
    with database.get_connection() as con:
        row = con.execute("""
            SELECT is_enabled
            FROM user_authenticator
            WHERE user_id = ?
        """, (user_id,)).fetchone()

    return bool(row and row["is_enabled"])


def verify_authenticator_otp(user_id, otp):
    """
    Verify and consume a current Google Authenticator code.

    A successful code can only be used once in its 30-second time window.
    Five failed attempts lock authenticator recovery for ten minutes.
    """
    if not isinstance(otp, str) or not otp.isdigit() or len(otp) != 6:
        return False

    now = datetime.now(timezone.utc)
    now_epoch = int(now.timestamp())
    now_iso = now.isoformat()

    with database.get_connection() as con:
        _ensure_authenticator_recovery_columns(con)

        row = con.execute("""
            SELECT encrypted_secret, is_enabled, last_used_step,
                   failed_attempts, locked_until
            FROM user_authenticator
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        if not row or not row["is_enabled"]:
            return False

        locked_until = row["locked_until"]
        if locked_until:
            try:
                lock_time = datetime.fromisoformat(locked_until)
                if lock_time.tzinfo is None:
                    lock_time = lock_time.replace(tzinfo=timezone.utc)
                if lock_time > now:
                    return False
            except (TypeError, ValueError):
                # An invalid legacy lock value should not permanently lock
                # a legitimate user out of recovery.
                pass

        try:
            secret = _get_fernet().decrypt(
                row["encrypted_secret"].encode("utf-8")
            ).decode("utf-8")
        except (InvalidToken, ValueError, TypeError, AttributeError):
            return False

        totp = pyotp.TOTP(secret)
        current_step = now_epoch // totp.interval
        last_used_step = row["last_used_step"]
        if last_used_step is None:
            last_used_step = -1

        matched_step = None
        for step in (current_step - 1, current_step, current_step + 1):
            if step > int(last_used_step) and totp.verify(
                otp, for_time=step * totp.interval, valid_window=0
            ):
                matched_step = step
                break

        if matched_step is None:
            failed_attempts = int(row["failed_attempts"] or 0) + 1
            new_lock = None
            if failed_attempts >= AUTHENTICATOR_MAX_FAILED_ATTEMPTS:
                new_lock = (
                    now + timedelta(seconds=AUTHENTICATOR_LOCK_SECONDS)
                ).isoformat()
                failed_attempts = 0

            con.execute("""
                UPDATE user_authenticator
                SET failed_attempts = ?, locked_until = ?
                WHERE user_id = ?
            """, (failed_attempts, new_lock, user_id))
            return False

        # Atomic conditional update prevents simultaneous reuse of the OTP.
        result = con.execute("""
            UPDATE user_authenticator
            SET last_used_step = ?,
                failed_attempts = 0,
                locked_until = NULL
            WHERE user_id = ?
              AND is_enabled = 1
              AND last_used_step < ?
        """, (matched_step, user_id, matched_step))

        return result.rowcount == 1


def issue_password_reset_token(
    username,
    code,
    ip_address="unknown",
    expected_role=None
):
    """
    Verify username + authenticator OTP and issue a short-lived reset token.

    Returns (raw_token, user_role) on success, otherwise None.
    The raw token is kept only in the caller's session; only its hash is stored.
    """
    if not isinstance(username, str) or not username.strip():
        return None

    with database.get_connection() as con:
        _ensure_password_recovery_schema(con)

        user = con.execute("""
            SELECT id, username, role, is_active
            FROM users
            WHERE username = ? COLLATE NOCASE
            LIMIT 1
        """, (username.strip(),)).fetchone()

        if not user or not user["is_active"]:
            return None

        if user["role"] not in ("super_admin", "admin", "teacher"):
            return None

        if expected_role and user["role"] != expected_role:
            return None

        user_id = user["id"]
        user_role = user["role"]

    # Verify outside the first connection; the function consumes the OTP.
    if not verify_authenticator_otp(user_id, code):
        return None

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now_epoch = int(datetime.now(timezone.utc).timestamp())
    expires_at = now_epoch + PASSWORD_RESET_TOKEN_SECONDS

    with database.get_connection() as con:
        _ensure_password_recovery_schema(con)

        # Invalidate any earlier unused reset tokens for this account.
        con.execute("""
            UPDATE password_reset_tokens
            SET used_at = ?
            WHERE user_id = ? AND used_at IS NULL
        """, (now_epoch, user_id))

        con.execute("""
            INSERT INTO password_reset_tokens
                (user_id, token_hash, expires_at, used_at, created_at)
            VALUES (?, ?, ?, NULL, ?)
        """, (user_id, token_hash, expires_at, now_epoch))

    return raw_token, user_role


def is_password_reset_token_valid(raw_token):
    """Check whether a password-reset token exists and is still usable."""
    if not isinstance(raw_token, str) or not raw_token:
        return False

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now_epoch = int(datetime.now(timezone.utc).timestamp())

    with database.get_connection() as con:
        _ensure_password_recovery_schema(con)
        # Use token_hash as the row identifier. Older QURIO databases may
        # already have this table without an integer `id` column.
        row = con.execute("""
            SELECT token_hash
            FROM password_reset_tokens
            WHERE token_hash = ?
              AND used_at IS NULL
              AND expires_at > ?
            LIMIT 1
        """, (token_hash, now_epoch)).fetchone()

    return row is not None


def reset_password_with_token(raw_token, new_password):
    """
    Change the password using a valid one-time reset token.

    Returns True only when the token was consumed and the user password
    was updated successfully.
    """
    if not isinstance(raw_token, str) or not raw_token:
        return False

    if not isinstance(new_password, str) or len(new_password) < 10:
        return False

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now_epoch = int(datetime.now(timezone.utc).timestamp())
    password_hash = generate_password_hash(new_password)

    with database.get_connection() as con:
        _ensure_password_recovery_schema(con)

        # Do not depend on an `id` column: existing installations may have
        # a token table whose unique token_hash is its only row identifier.
        token_row = con.execute("""
            SELECT token_hash, user_id
            FROM password_reset_tokens
            WHERE token_hash = ?
              AND used_at IS NULL
              AND expires_at > ?
            LIMIT 1
        """, (token_hash, now_epoch)).fetchone()

        if not token_row:
            return False

        consumed = con.execute("""
            UPDATE password_reset_tokens
            SET used_at = ?
            WHERE token_hash = ?
              AND used_at IS NULL
              AND expires_at > ?
        """, (now_epoch, token_row["token_hash"], now_epoch))

        if consumed.rowcount != 1:
            return False

        updated = con.execute("""
            UPDATE users
            SET password_hash = ?,
                must_change_password = 0
            WHERE id = ? AND is_active = 1
        """, (password_hash, token_row["user_id"]))

        if updated.rowcount != 1:
            return False

        # Invalidate every other outstanding reset token for this account.
        con.execute("""
            UPDATE password_reset_tokens
            SET used_at = ?
            WHERE user_id = ?
              AND used_at IS NULL
        """, (now_epoch, token_row["user_id"]))

    return True
