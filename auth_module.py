
"""Authentication helpers for PLICKERS 2.0."""

import os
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
    """Create authentication tables and safely update existing databases."""

    with database.get_connection() as con:

        con.execute('''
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
        ''')

        # Add email column to existing databases if it is missing.
        columns = [
            row["name"]
            for row in con.execute("PRAGMA table_info(users)").fetchall()
        ]

        if "email" not in columns:
            con.execute("ALTER TABLE users ADD COLUMN email TEXT")

        con.execute('''
            CREATE TABLE IF NOT EXISTS teacher_class_assignments (
                teacher_id INTEGER NOT NULL
                    REFERENCES users(id) ON DELETE CASCADE,
                class_id INTEGER NOT NULL
                    REFERENCES classes(id) ON DELETE CASCADE,
                PRIMARY KEY (teacher_id, class_id)
            )
        ''')

        # Secure, one-time teacher invitation tokens.
        con.execute('''
            CREATE TABLE IF NOT EXISTS teacher_invitations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL
                    REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Create the initial administrator if one does not exist.
        admin = con.execute(
            "SELECT id FROM users WHERE role='admin' LIMIT 1"
        ).fetchone()

        if admin is None:
            username = os.environ.get(
                "INITIAL_ADMIN_USERNAME", "admin"
            )

            password = os.environ.get(
                "INITIAL_ADMIN_PASSWORD", "Admin@12345"
            )

            con.execute('''
                INSERT INTO users (
                    username,
                    password_hash,
                    role,
                    full_name,
                    must_change_password
                )
                VALUES (?, ?, 'admin', 'System Administrator', 1)
            ''', (
                username,
                generate_password_hash(password)
            ))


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
                must_change_password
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
