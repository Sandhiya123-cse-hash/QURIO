
"""Authentication helpers for PLICKERS 2.0."""

import secrets
import hashlib

from datetime import datetime, timedelta, timezone
from functools import wraps

from werkzeug.security import generate_password_hash, check_password_hash
from flask import session, redirect, url_for, request, jsonify, abort

import database


INVITATION_EXPIRY_HOURS = 24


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
