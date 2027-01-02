import os
import logging
import sqlite3
import time
import secrets
import hmac

import io
import base64
import qrcode
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent / ".env", override=True)

import cv2
import numpy as np

from flask import (
    Flask, render_template, jsonify, request, send_file, redirect, url_for, session, flash, abort
)
from authlib.integrations.flask_client import OAuth

import database
import auth_module
import email_service
from werkzeug.security import generate_password_hash
from config import OUTPUT_DIR

# Existing project modules
from scanner.camera import Camera
from scanner.multi_card_scanner import MultiCardScanner
from qr_generator import QRGenerator
from services import question_service
from services import response_processor as response_processor_module
from services import result_service as result_service_module
from services import report_service
from services import question_intelligence as question_intelligence_module

# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static")
)

app.config["JSON_SORT_KEYS"] = False
_secret_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secret_key")
if not os.environ.get("SECRET_KEY") and not os.path.exists(_secret_file):
    with open(_secret_file, "w", encoding="utf-8") as _sf:
        _sf.write(secrets.token_urlsafe(48))
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or open(_secret_file, encoding="utf-8").read().strip()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("COOKIE_SECURE", "0") == "1"
app.permanent_session_lifetime = __import__('datetime').timedelta(hours=8)

# Google OAuth / OpenID Connect configuration. Credentials are loaded from .env.
oauth = OAuth(app)
google = oauth.register(
    name='google',
    client_id=os.environ.get('GOOGLE_CLIENT_ID'),
    client_secret=os.environ.get('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)

# Apply additive schema migrations before serving requests.
database.init_db()
auth_module.init_auth()


def api_error(message, status_code):
    return jsonify({
        "success": False,
        "error": message,
        "message": message
    }), status_code


def question_values(data):
    if not isinstance(data, dict):
        raise ValueError("A JSON question object is required.")

    values = (
        data.get("question_text", data.get("title")),
        data.get("option_a"),
        data.get("option_b"),
        data.get("option_c"),
        data.get("option_d"),
        data.get("correct_answer", data.get("correct"))
    )

    if any(not isinstance(value, str) for value in values):
        raise ValueError("All question fields must be strings.")

    return values


def process_scanned_frame(frame):
    detections = scanner.scan_frame(frame)
    return response_processor.process_multiple_responses(detections)


def reset_scanning_state_after_test_deletion(deleted_tests):
    global active_question_id
    global scanning

    if any(test["status"] == "in_progress" for test in deleted_tests):
        active_question_id = None
        scanning = False
    elif (
        active_question_id is not None
        and database.get_question_by_id(active_question_id) is None
    ):
        active_question_id = None


# --------------------------------------------------
# INITIALIZE EXISTING SERVICES
# --------------------------------------------------

camera = None
scanner = None

question_service = question_service
response_processor = response_processor_module
result_service = result_service_module

active_question_id = None
scanning = False



@app.context_processor
def inject_user():
    token = session.setdefault('csrf_token', secrets.token_urlsafe(32))
    return {'current_user': auth_module.current_user(), 'csrf_token': token}

# --------------------------------------------------
# AUTHENTICATION AND ROLE-BASED ACCESS
# --------------------------------------------------

@app.before_request
def enforce_login_and_roles():
    # Existing integration tests exercise legacy service routes directly.
    if app.config.get('TESTING') and not app.config.get('AUTH_ENFORCEMENT_TESTING'):
        return None

    # Public authentication and recovery pages.
    public_auth_paths = (
        '/login',
        '/auth/google',
        '/auth/google/callback',
        '/admin-login',
        '/staff-login',
        '/forgot-password',
        '/reset-password',
        '/staff-forgot-password',
        '/admin-forgot-password'
    )
    recovery_paths = ('/forgot-password', '/reset-password')

    if request.endpoint == 'static' or request.path.startswith('/teacher/setup/'):
        return None

    # Recovery forms are public, but still require the session CSRF token.
    # All authenticated state-changing requests retain the existing protection.
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and (
        session.get('user_id') or request.path in recovery_paths
    ):
        expected = session.get('csrf_token', '')
        supplied = request.headers.get('X-CSRFToken') or request.form.get('csrf_token', '')

        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            return jsonify({
                'success': False,
                'error': 'Security token expired. Refresh the page and try again.'
            }), 400

    if request.path in public_auth_paths:
        return None
    user = auth_module.current_user()
    if not user:
        if request.path.startswith('/api/'):
            return jsonify({'success': False, 'error': 'Please log in.'}), 401
        return redirect(url_for('login'))
    # The platform owner has a dedicated control-centre area only.
    if user['role'] == 'super_admin':
        if request.path not in ('/logout',) and not request.path.startswith('/super-admin'):
            return redirect(url_for('super_admin_dashboard'))
        return None
    if request.path.startswith('/super-admin'):
        abort(403)
    # Only an administrator who has just completed initial credential
    # authentication may enter first-time password setup.
    if user['role'] == 'admin' and user.get('must_change_password'):
        if session.get('admin_password_setup_pending'):
            if request.endpoint != 'change_password':
                return redirect(url_for('change_password'))
        elif request.endpoint not in ('login', 'admin_login'):
            return redirect(url_for('login'))
    if (
        user['role'] == 'teacher'
        and user.get('must_change_password')
        and request.endpoint != 'change_password'
    ):
        return redirect(url_for('change_password'))
    if user['role'] == 'teacher':
        if request.path.startswith('/admin') or request.path.startswith('/api/admin') or request.path == '/cards.pdf':
            abort(403)
        if request.path.endswith('/cards.pdf'):
            abort(403)
        # Teachers cannot create classes, import/manage the master roster, or generate QR cards.
        if request.path == '/api/classes' and request.method != 'GET': abort(403)
        if request.path.startswith('/api/classes/') and request.method in ('PATCH','DELETE','POST'):
            if request.path.endswith('/archive') or '/students' in request.path: abort(403)
            if request.path.count('/') == 3: abort(403)
        if request.path == '/api/students' and request.method == 'POST': abort(403)
        # Restrict all class-specific pages and APIs to assigned classes.
        import re
        match = re.search(r'(?:classes|class)/(?P<cid>\d+)', request.path)
        if match and not auth_module.class_allowed(user, int(match.group('cid'))): abort(403)
        if request.path.startswith('/reports/') and request.view_args and 'test_id' in request.view_args:
            report_test = database.get_test(request.view_args['test_id'])
            if (
                not report_test
                or report_test.get('class_id') is None
                or not auth_module.class_allowed(user, report_test['class_id'])
                or report_test.get('created_by') != user['id']
            ):
                abort(403)
        # Polling the shared active-question endpoint must not prevent a
        # teacher from opening their dashboard when another teacher owns the
        # currently active test. The endpoint returns an empty, safe response
        # for teachers who are not authorized for that test. Actual scanner
        # and status operations remain protected here.
        if request.path in ('/api/status', '/api/scan-frame') or request.path.startswith('/api/camera/') or request.path.startswith('/api/scan/'):
            active_test = database.get_active_test()
            if active_test and (
                active_test.get('class_id') is None
                or not auth_module.class_allowed(user, active_test['class_id'])
                or active_test.get('created_by') != user['id']
            ):
                abort(403)
        if request.path.startswith('/api/tests'):
            test_id = None
            if request.view_args and 'test_id' in request.view_args: test_id = request.view_args['test_id']
            if test_id:
                test = database.get_test(test_id)
                if (
                    not test
                    or test.get("created_by") != user["id"]
                    or (
                        test.get("class_id") is not None
                        and not auth_module.class_allowed(user, test["class_id"])
                    )
                ):
                    abort(403)
            if request.method == 'POST' and request.path == '/api/tests':
                data = request.get_json(silent=True) or {}
                class_id = data.get('class_id')
                if class_id in (None, "") or not auth_module.class_allowed(user, class_id):
                    abort(403)
            if request.method == 'POST' and request.path.endswith('/assign'):
                data = request.get_json(silent=True) or {}
                class_id = data.get('class_id')
                if class_id in (None, "") or not auth_module.class_allowed(user, class_id):
                    abort(403)
            if request.method == 'DELETE' and request.args.get('class_id') and not auth_module.class_allowed(user, request.args['class_id']): abort(403)
        if request.path.startswith('/api/test-drafts/'):
            draft_id = (request.view_args or {}).get('draft_id')
            draft = database.get_test_draft(draft_id) if draft_id else None
            if not draft or draft.get("created_by") != user["id"]:
                abort(403)
        if request.path == '/api/assessments' or request.path.startswith('/api/test-drafts'):
            if user.get("role") != "teacher":
                abort(403)
    else:
        # Administrators manage the system, not classroom teaching sessions.
        # The shared layout may poll this endpoint; allow the request so the
        # endpoint can return an empty, role-safe response for administrators.
        if request.path == '/api/active-question' and request.method == 'GET':
            return None
        teacher_area = ('/questions', '/tests', '/scanner', '/question-intelligence',
                        '/api/questions', '/api/active-question', '/api/camera',
                        '/api/scan', '/api/scan-frame', '/api/question-intelligence', '/api/dashboard', '/api/status',
                        '/api/test-drafts', '/api/assessments')
        if any(request.path == x or request.path.startswith(x + '/') for x in teacher_area):
            abort(403)
        # The report selector may list tests; all test-management actions remain forbidden.
        if request.path == '/api/tests':
            if request.method != 'GET' or request.args.get('class_id') is not None:
                abort(403)
        elif request.path.startswith('/api/tests/'):
            import re
            if not (request.method == 'GET' and
                    re.fullmatch(r'/api/tests/\d+/results', request.path)):
                abort(403)
    return None


@app.route('/login', methods=['GET', 'POST'])
def login():
    """Single sign-in form; destination is selected from the stored account role."""
    if request.method == 'POST':
        user = auth_module.login_user(
            request.form.get('username', ''),
            request.form.get('password', '')
        )
        if not user:
            return render_template(
                'login.html',
                error='Invalid username or password, or the account is inactive.'
            )
        role = user.get('role')
        if role == 'super_admin':
            # The platform owner never has a forced password-change step.
            with database.get_connection() as con:
                con.execute(
                    "UPDATE users SET must_change_password=0 WHERE id=?",
                    (user['id'],)
                )
            return redirect(url_for('super_admin_dashboard'))
        if user.get('must_change_password'):
            if role == 'admin':
                session['admin_password_setup_pending'] = True
            return redirect(url_for('change_password'))
        return redirect(url_for('admin_dashboard') if role == 'admin' else url_for('index'))
    return render_template('login.html')


@app.route('/auth/google', methods=['GET'])
def google_login():
    """Start Google's state-protected OpenID Connect sign-in flow."""
    if not os.environ.get('GOOGLE_CLIENT_ID') or not os.environ.get('GOOGLE_CLIENT_SECRET'):
        return render_template(
            'login.html',
            error='Google sign-in is not configured. Please use your QURIO username and password.'
        ), 503

    callback_url = url_for('google_callback', _external=True)
    return google.authorize_redirect(callback_url)


@app.route('/auth/google/callback', methods=['GET'])
def google_callback():
    """Verify Google's identity response and match it to one existing QURIO account."""
    try:
        token = google.authorize_access_token()
        # Authlib validates the OIDC ID token and exposes its verified claims here.
        profile = token.get('userinfo')
        if not profile:
            raise ValueError('Google did not return verified OpenID Connect user information.')
    except Exception:
        logger.exception('Google sign-in failed during token or profile verification.')
        return render_template(
            'login.html',
            error='Google sign-in could not be verified. Please try again or use your QURIO credentials.'
        ), 401

    email = (profile.get('email') or '').strip().lower()
    email_verified = profile.get('email_verified')
    if not email or email_verified not in (True, 'true', 'True', 1):
        return render_template(
            'login.html',
            error='Google did not provide a verified email address. Please use your QURIO credentials.'
        ), 403

    # Never create accounts automatically. An email must identify exactly one
    # existing QURIO account, including inactive matches, to avoid ambiguity.
    with database.get_connection() as con:
        matches = con.execute(
            "SELECT * FROM users WHERE LOWER(TRIM(email)) = ?",
            (email,)
        ).fetchall()

    if len(matches) != 1:
        message = (
            'More than one QURIO account uses this email. Ask your administrator to resolve it.'
            if len(matches) > 1 else
            'No QURIO account is linked to this Google email. Ask your administrator to add this email to your account.'
        )
        return render_template('login.html', error=message), 403

    user = dict(matches[0])
    if not user.get('is_active'):
        return render_template(
            'login.html',
            error='This QURIO account is inactive. Please contact your administrator.'
        ), 403

    # Establish the same Flask session identity used by auth_module.login_user.
    session.clear()
    session['user_id'] = user['id']
    session.permanent = True

    role = user.get('role')
    if role == 'super_admin':
        with database.get_connection() as con:
            con.execute(
                'UPDATE users SET must_change_password=0 WHERE id=?',
                (user['id'],)
            )
        return redirect(url_for('super_admin_dashboard'))

    if user.get('must_change_password'):
        if role == 'admin':
            session['admin_password_setup_pending'] = True
        return redirect(url_for('change_password'))

    return redirect(url_for('admin_dashboard') if role == 'admin' else url_for('index'))


@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():
    # Backward-compatible URL; all roles use the same common login screen.
    return redirect(url_for('login'))


@app.route('/staff-login', methods=['GET', 'POST'])
def staff_login():
    # Backward-compatible URL; all roles use the same common login screen.
    return redirect(url_for('login'))


@app.route('/logout', methods=['POST', 'GET'])
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/change-password', methods=['GET', 'POST'])
def change_password():
    user = auth_module.current_user()
    if not user:
        return redirect(url_for('login'))
    if user['role'] == 'super_admin':
        return redirect(url_for('super_admin_dashboard'))
    if user['role'] == 'admin' and not session.get('admin_password_setup_pending') and not user.get('must_change_password'):
        return redirect(url_for('admin_dashboard'))
    if request.method == 'POST':
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')
        if len(password) < 10 or password != confirm:
            return render_template('change_password.html', error='Use at least 10 characters and make both passwords match.')
        with database.get_connection() as con:
            con.execute('UPDATE users SET password_hash=?, must_change_password=0 WHERE id=?', (generate_password_hash(password), user['id']))
        if user['role'] == 'admin':
            session.pop('admin_password_setup_pending', None)
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('index'))
    return render_template('change_password.html')

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    """Step one: verify username and the user's already-enrolled authenticator."""
    if request.method == 'GET':
        requested_role = request.args.get('role')
        if requested_role not in ('admin', 'teacher'):
            requested_role = None
        session.pop('password_reset_token', None)
        session['password_recovery_role'] = requested_role
        return render_template('forgot_password.html', role=requested_role)

    role = session.get('password_recovery_role')
    username = request.form.get('username', '').strip()
    code = request.form.get('authenticator_code', '').strip()

    try:
        result = auth_module.issue_password_reset_token(
            username=username,
            code=code,
            ip_address=request.remote_addr or 'unknown',
            expected_role=role
        )
    except Exception:
        logger.exception('Authenticator password recovery verification failed')
        result = None

    if not result:
        # Deliberately identical for unknown users, disabled authenticators,
        # wrong roles, invalid codes, and rate-limited requests.
        return render_template(
            'forgot_password.html',
            role=role,
            error='We could not verify those details. Check your username and the current six-digit Authenticator code, then try again.'
        ), 400

    raw_token, verified_role = result
    # Rotate the session and keep the one-time token server-side in the session.
    session.clear()
    session['csrf_token'] = secrets.token_urlsafe(32)
    session['password_reset_token'] = raw_token
    session['password_recovery_role'] = verified_role
    session.permanent = True
    return redirect(url_for('reset_password'))


@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    """Step two: consume the short-lived one-time authorization and set a password."""
    raw_token = session.get('password_reset_token')
    role = session.get('password_recovery_role')

    if not auth_module.is_password_reset_token_valid(raw_token):
        session.pop('password_reset_token', None)
        return redirect(url_for('forgot_password', role=role))

    if request.method == 'POST':
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')

        if len(password) < 10:
            return render_template(
                'reset_password.html',
                error='Password must contain at least 10 characters.'
            ), 400
        if password != confirm:
            return render_template(
                'reset_password.html',
                error='The passwords do not match. Please try again.'
            ), 400

        if not auth_module.reset_password_with_token(raw_token, password):
            session.clear()
            return render_template(
                'forgot_password.html',
                role=role,
                error='Your recovery session has expired or was already used. Please start again.'
            ), 400

        session.clear()
        login_endpoint = 'admin_login' if role == 'admin' else 'staff_login'
        return render_template(
            'password_reset_success.html',
            login_endpoint=login_endpoint
        )

    return render_template('reset_password.html')


# Keep old bookmarks working, but never allow the former username-only reset.
@app.route('/staff-forgot-password', methods=['GET', 'POST'])
def staff_forgot_password():
    return redirect(url_for('forgot_password', role='teacher'), code=303 if request.method == 'POST' else 302)


@app.route('/admin-forgot-password', methods=['GET', 'POST'])
def admin_forgot_password():
    return redirect(url_for('forgot_password', role='admin'), code=303 if request.method == 'POST' else 302)


@app.route('/admin/teacher-list')
@auth_module.role_required('admin')
def admin_teacher_list():

    with database.get_connection() as con:
        teachers = [
            dict(row) for row in con.execute("""
                SELECT full_name, username
                FROM users
                WHERE role = 'teacher' AND school_id = ?
                ORDER BY full_name
            """, (auth_module.current_user()['school_id'],)).fetchall()
        ]

    return render_template(
        'admin_teacher_list.html',
        teachers=teachers
    )


@app.route('/admin/active-classes')
@auth_module.role_required('admin')
def admin_active_classes():

    with database.get_connection() as con:
        active_classes = [
            dict(row) for row in con.execute("""
                SELECT class_name, section, academic_year
                FROM classes
                WHERE is_archived = 0 AND school_id = ?
                ORDER BY class_name, section
            """, (auth_module.current_user()['school_id'],)).fetchall()
        ]
        active_classes = [c for c in active_classes if (database.class_number(c.get('class_name')) or 0) <= 12]

    return render_template(
        'admin_active_classes.html',
        active_classes=active_classes
    )



@app.route('/super-admin')
@auth_module.role_required('super_admin')
def super_admin_dashboard():
    with database.get_connection() as con:
        counts = {
            "schools": con.execute("SELECT COUNT(*) FROM schools").fetchone()[0],
            "admins": con.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0],
            "teachers": con.execute("SELECT COUNT(*) FROM users WHERE role='teacher'").fetchone()[0],
            "students": con.execute("SELECT COUNT(*) FROM students").fetchone()[0],
        }
        return render_template('super_admin_dashboard.html', counts=counts)


@app.route('/super-admin/schools')
@auth_module.role_required('super_admin')
def super_admin_schools():
    """Platform-wide school directory with school-specific regulation choices."""
    with database.get_connection() as con:
        schools = [dict(r) for r in con.execute("""
            SELECT s.id, s.school_name, s.school_code, s.is_active,
                   (SELECT COUNT(*) FROM users u
                    WHERE u.school_id=s.id AND u.role='admin') AS admin_count,
                   (SELECT GROUP_CONCAT(u.username, ', ') FROM users u
                    WHERE u.school_id=s.id AND u.role='admin') AS admin_names
            FROM schools s
            ORDER BY s.school_name COLLATE NOCASE
        """).fetchall()]

        for school in schools:
            school['regulations'] = [r['academic_year'] for r in con.execute("""
                SELECT academic_year FROM academic_years WHERE school_id = ?
                UNION
                SELECT academic_year FROM classes WHERE school_id = ?
                ORDER BY academic_year DESC
            """, (school['id'], school['id'])).fetchall()]

    return render_template('super_admin_schools.html', schools=schools)


@app.route('/super-admin/create-admin', methods=['GET', 'POST'])
@auth_module.role_required('super_admin')
def super_admin_create_admin():
    """Create a School Admin from a dedicated management page."""
    if request.method == 'GET':
        with database.get_connection() as con:
            schools = [dict(r) for r in con.execute(
                "SELECT id, school_name FROM schools WHERE is_active=1 ORDER BY school_name COLLATE NOCASE"
            ).fetchall()]
        return render_template('super_admin_create_admin.html', schools=schools)

    school_name = (request.form.get('school_name') or '').strip()
    admin_name = (request.form.get('admin_name') or '').strip()
    username = (request.form.get('username') or '').strip()
    initial_password = request.form.get('initial_password') or 'Welcome@123'
    if not school_name or not admin_name or not username:
        flash('Enter the school name, administrator name and username.', 'error')
        return redirect(url_for('super_admin_create_admin'))
    if len(initial_password) < 8:
        flash('The initial password must contain at least 8 characters.', 'error')
        return redirect(url_for('super_admin_create_admin'))

    with database.get_connection() as con:
        school = con.execute(
            "SELECT id FROM schools WHERE school_name=? COLLATE NOCASE", (school_name,)
        ).fetchone()
        if school:
            school_id = school['id']
        else:
            import re
            code = re.sub(r'[^A-Z0-9]+', '', school_name.upper())[:12] or 'SCHOOL'
            candidate_code, suffix = code, 2
            while con.execute("SELECT 1 FROM schools WHERE school_code=? COLLATE NOCASE", (candidate_code,)).fetchone():
                candidate_code = f"{code[:9]}{suffix}"
                suffix += 1
            school_id = con.execute(
                "INSERT INTO schools (school_name, school_code) VALUES (?, ?)",
                (school_name, candidate_code)
            ).lastrowid

        if con.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone():
            flash('That username is already in use. Choose another username.', 'error')
            return redirect(url_for('super_admin_create_admin'))
        con.execute("""
            INSERT INTO users
                (username, password_hash, role, full_name, is_active, must_change_password, school_id)
            VALUES (?, ?, 'admin', ?, 1, 1, ?)
        """, (username, generate_password_hash(initial_password), admin_name, school_id))

    flash(f'School Admin account created successfully for {school_name}. Share the username and initial password securely.', 'success')
    return redirect(url_for('super_admin_dashboard'))


@app.route('/super-admin/schools/<int:school_id>')
@auth_module.role_required('super_admin')
def super_admin_school_detail(school_id):
    """Show school statistics restricted to one selected academic regulation."""
    selected_regulation = (request.args.get('regulation') or '').strip()

    with database.get_connection() as con:
        school_row = con.execute(
            "SELECT id, school_name, school_code, is_active FROM schools WHERE id=?", (school_id,)
        ).fetchone()
        if not school_row:
            abort(404)
        school = dict(school_row)

        regulations = [r['academic_year'] for r in con.execute("""
            SELECT academic_year FROM academic_years WHERE school_id = ?
            UNION
            SELECT academic_year FROM classes WHERE school_id = ?
            ORDER BY academic_year DESC
        """, (school_id, school_id)).fetchall()]

        admins = [dict(r) for r in con.execute(
            "SELECT id, full_name, username, is_active FROM users "
            "WHERE role='admin' AND school_id=? ORDER BY full_name", (school_id,)
        ).fetchall()]

        stats = {'teacher_count': 0, 'student_count': 0, 'class_count': 0, 'section_count': 0}
        teachers = []
        if selected_regulation and selected_regulation in regulations:
            class_rows = con.execute("""
                SELECT id, class_name, section
                FROM classes
                WHERE school_id = ? AND academic_year = ? AND is_archived = 0
                  AND CAST(TRIM(REPLACE(LOWER(class_name), 'class', '')) AS INTEGER) BETWEEN 1 AND 12
            """, (school_id, selected_regulation)).fetchall()
            class_ids = [r['id'] for r in class_rows]
            stats['class_count'] = len(class_ids)
            stats['section_count'] = len({(r['class_name'].strip().lower(), r['section'].strip().lower()) for r in class_rows})

            if class_ids:
                placeholders = ','.join('?' for _ in class_ids)
                stats['student_count'] = con.execute(f"""
                    SELECT COUNT(DISTINCT st.id)
                    FROM students st
                    JOIN student_class_memberships scm ON scm.student_id = st.id
                    JOIN classes c ON c.id = scm.class_id
                    WHERE st.school_id = ? AND c.school_id = ? AND c.academic_year = ?
                      AND c.is_archived = 0 AND c.id IN ({placeholders})
                """, (school_id, school_id, selected_regulation, *class_ids)).fetchone()[0]

                teachers = [dict(r) for r in con.execute(f"""
                    SELECT DISTINCT u.id, u.full_name, u.username, u.is_active
                    FROM users u
                    JOIN teacher_class_assignments tca ON tca.teacher_id = u.id
                    JOIN classes c ON c.id = tca.class_id
                    WHERE u.role = 'teacher' AND u.school_id = ?
                      AND c.school_id = ? AND c.academic_year = ?
                      AND c.is_archived = 0 AND c.id IN ({placeholders})
                    ORDER BY u.full_name
                """, (school_id, school_id, selected_regulation, *class_ids)).fetchall()]
                stats['teacher_count'] = len(teachers)

    # Ignore unknown or cross-school regulation values instead of showing mixed data.
    if selected_regulation not in regulations:
        selected_regulation = ''
        teachers = []

    return render_template(
        'super_admin_school_detail.html', school=school, admins=admins,
        teachers=teachers, regulations=regulations,
        selected_regulation=selected_regulation, student_count=stats['student_count'],
        class_count=stats['class_count'], section_count=stats['section_count'],
        teacher_count=stats['teacher_count']
    )


@app.route('/admin')
@auth_module.role_required('admin')
def admin_dashboard():

    with database.get_connection() as con:

        counts = {
            'teachers': con.execute("""
                SELECT COUNT(*)
                FROM users
                WHERE role = 'teacher' AND school_id = ?
            """, (auth_module.current_user()['school_id'],)).fetchone()[0],

            'classes': con.execute("""
                SELECT COUNT(*)
                FROM classes
                WHERE is_archived = 0 AND school_id = ?
            """, (auth_module.current_user()['school_id'],)).fetchone()[0],

            'students': con.execute("""
                SELECT COUNT(*)
                FROM students WHERE school_id = ?
            """, (auth_module.current_user()['school_id'],)).fetchone()[0]
        }

        teachers = [
            dict(row) for row in con.execute("""
                SELECT id, username, full_name, email, is_active
                FROM users
                WHERE role = 'teacher' AND school_id = ?
                ORDER BY full_name
            """, (auth_module.current_user()['school_id'],)).fetchall()
        ]

        active_classes = [
            dict(row) for row in con.execute("""
                SELECT id, class_name, section, academic_year
                FROM classes
                WHERE is_archived = 0 AND school_id = ?
                ORDER BY class_name, section
            """, (auth_module.current_user()['school_id'],)).fetchall()
        ]

    return render_template(
        'admin_dashboard.html',
        counts=counts,
        teachers=teachers,
        active_classes=active_classes
    )


@app.route('/admin/teachers', methods=['GET', 'POST'])
@auth_module.role_required('admin')
def admin_teachers():

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        if not username or not full_name or not email or not password:
            flash(
                'Enter the teacher name, email address, username and temporary password.',
                'error'
            )
            return redirect(url_for('admin_teachers'))

        if '@' not in email or '.' not in email.rsplit('@', 1)[-1]:
            flash('Enter a valid email address.', 'error')
            return redirect(url_for('admin_teachers'))

        if len(password) < 10:
            flash(
                'Temporary password must contain at least 10 characters.',
                'error'
            )
            return redirect(url_for('admin_teachers'))

        try:
            with database.get_connection() as con:
                existing_email = con.execute(
                    "SELECT id FROM users WHERE LOWER(email)=LOWER(?) AND email IS NOT NULL AND TRIM(email) != ''",
                    (email,)
                ).fetchone()
                if existing_email:
                    flash('That email address is already linked to another QURIO account.', 'error')
                    return redirect(url_for('admin_teachers'))

                con.execute("""
                    INSERT INTO users (
                        username,
                        password_hash,
                        role,
                        full_name,
                        email,
                        is_active,
                        must_change_password,
                        school_id
                    )
                    VALUES (?, ?, 'teacher', ?, ?, 1, 1, ?)
                """, (
                    username,
                    generate_password_hash(password),
                    full_name,
                    email,
                    auth_module.current_user()['school_id']
                ))

            flash(
                'Teacher account created successfully. '
                'Share the username and temporary password with the teacher.',
                'success'
            )

        except sqlite3.IntegrityError:
            flash('That username already exists.', 'error')

        except Exception:
            logger.exception('Teacher account creation failed')
            flash('Unable to create the teacher account.', 'error')

        return redirect(url_for('admin_teachers'))

    with database.get_connection() as con:

        teachers = [
            dict(x) for x in con.execute("""
                SELECT id, username, full_name, is_active
                FROM users
                WHERE role = 'teacher' AND school_id = ?
                ORDER BY full_name
            """, (auth_module.current_user()['school_id'],)).fetchall()
        ]

        classes = [
            dict(x) for x in con.execute("""
                SELECT id, class_name, section, academic_year
                FROM classes
                WHERE is_archived = 0 AND school_id = ?
                ORDER BY
                    CAST(
                        TRIM(
                            REPLACE(LOWER(class_name), 'class', '')
                        ) AS INTEGER
                    ) ASC,
                    section COLLATE NOCASE ASC,
                    academic_year ASC
            """, (auth_module.current_user()['school_id'],)).fetchall()
        ]
        classes = [c for c in classes if (database.class_number(c.get('class_name')) or 0) <= 12]

        assignments = {
            teacher['id']: [
                row['class_id']
                for row in con.execute("""
                    SELECT class_id
                    FROM teacher_class_assignments
                    WHERE teacher_id = ?
                """, (teacher['id'],)).fetchall()
            ]
            for teacher in teachers
        }

    return render_template(
        'admin_teachers.html',
        teachers=teachers,
        classes=classes,
        assignments=assignments
    )

@app.route('/teacher/setup/<token>', methods=['GET', 'POST'])
def teacher_password_setup(token):

    if request.method == 'POST':
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if len(password) < 10:
            return render_template(
                'set_password.html',
                token=token,
                error='Password must contain at least 10 characters.'
            )

        if password != confirm_password:
            return render_template(
                'set_password.html',
                token=token,
                error='Passwords do not match.'
            )

        success, message = auth_module.complete_teacher_password_setup(
            token,
            password
        )

        if success:
            return render_template(
                'set_password.html',
                token=None,
                success=message
            )

        return render_template(
            'set_password.html',
            token=token,
            error=message
        )

    return render_template(
        'set_password.html',
        token=token
    )

@app.route(
    '/api/admin/teachers/<int:teacher_id>/invite',
    methods=['POST']
)
@auth_module.role_required('admin')
def resend_teacher_invitation(teacher_id):

    try:
        with database.get_connection() as con:
            teacher = con.execute("""
                SELECT id, email, full_name
                FROM users
                WHERE id=? AND role='teacher'
            """, (teacher_id,)).fetchone()

        if not teacher:
            return api_error('Teacher not found.', 404)

        token = auth_module.create_teacher_invitation(teacher_id)

        setup_path = url_for(
            'teacher_password_setup',
            token=token
        )

        base_url = os.environ.get('APP_BASE_URL', '').rstrip('/')

        if base_url:
            setup_url = base_url + setup_path
        else:
            setup_url = request.url_root.rstrip('/') + setup_path

        email_service.send_teacher_invitation(
            teacher['email'],
            teacher['full_name'],
            setup_url
        )

        return jsonify({
            'success': True,
            'message': 'Invitation email sent successfully.'
        })

    except Exception:
        logger.exception('Resending teacher invitation failed')
        return api_error(
            'Unable to send invitation. Check Gmail configuration and teacher account status.',
            500
        )


@app.route('/api/admin/teachers/<int:teacher_id>/assign', methods=['POST'])
@auth_module.role_required('admin')
def assign_teacher_classes(teacher_id):
    data = request.get_json(silent=True) or {}
    ids = data.get('class_ids', [])
    academic_year = str(data.get('academic_year') or '').strip()
    if not isinstance(ids, list) or any(not str(x).isdigit() for x in ids):
        return api_error('class_ids must be a list of class IDs.', 400)
    if not academic_year:
        return api_error('Select an academic regulation before saving class assignments.', 400)
    with database.get_connection() as con:
        teacher = con.execute("SELECT id FROM users WHERE id=? AND role='teacher' AND school_id=?",
                               (teacher_id, auth_module.current_user()['school_id'])).fetchone()
        if not teacher: return api_error('Teacher not found.', 404)
        rows = con.execute('SELECT id, class_name, academic_year FROM classes WHERE is_archived=0 AND school_id=?',
                           (auth_module.current_user()['school_id'],)).fetchall()
        valid_rows = {r['id']: r for r in rows}
        if not set(map(int, ids)).issubset(valid_rows):
            return api_error('One or more classes are invalid.', 400)
        for cid in map(int, ids):
            row = valid_rows[cid]
            try:
                database.validate_class_number(row['class_name'])
            except ValueError as error:
                return api_error(str(error), 400)
            if database.normalize_key(row['academic_year']) != database.normalize_key(academic_year):
                return api_error('All selected classes must belong to the selected regulation.', 400)
        # Replace only assignments for this regulation; assignments from other
        # regulations remain intact and are never mixed into this selection.
        same_year_ids = [r['id'] for r in rows if database.normalize_key(r['academic_year']) == database.normalize_key(academic_year)]
        if same_year_ids:
            placeholders = ','.join('?' for _ in same_year_ids)
            con.execute(f'DELETE FROM teacher_class_assignments WHERE teacher_id=? AND class_id IN ({placeholders})',
                        [teacher_id, *same_year_ids])
        con.executemany('INSERT INTO teacher_class_assignments(teacher_id,class_id) VALUES(?,?)',
                        [(teacher_id,int(cid)) for cid in ids])
    return jsonify({'success': True, 'assigned_class_ids': list(map(int, ids))})



@app.route('/api/admin/teachers/<int:teacher_id>/account', methods=['PATCH'])
@auth_module.role_required('admin')
def update_teacher_account(teacher_id):

    data = request.get_json(silent=True) or {}

    if not isinstance(data, dict):
        return api_error('Invalid request data.', 400)

    allowed_fields = {
        'full_name',
        'username',
        'email',
        'is_active',
        'temporary_password'
    }

    if not set(data.keys()).issubset(allowed_fields):
        return api_error('Invalid fields supplied.', 400)

    try:
        with database.get_connection() as con:

            teacher = con.execute("""
                SELECT id
                FROM users
                WHERE id = ? AND role = 'teacher' AND school_id = ?
            """, (teacher_id, auth_module.current_user()['school_id'])).fetchone()

            if not teacher:
                return api_error('Teacher not found.', 404)

            updates = {}

            # Update teacher full name
            if 'full_name' in data:
                full_name = data['full_name']

                if not isinstance(full_name, str) or not full_name.strip():
                    return api_error('Enter a valid teacher name.', 400)

                updates['full_name'] = full_name.strip()

            # Update teacher email address
            if 'email' in data:
                email = data['email']
                if not isinstance(email, str) or not email.strip():
                    return api_error('Enter a valid email address.', 400)
                email = email.strip().lower()
                if '@' not in email or '.' not in email.rsplit('@', 1)[-1]:
                    return api_error('Enter a valid email address.', 400)
                duplicate_email = con.execute("""
                    SELECT id FROM users
                    WHERE LOWER(email)=LOWER(?) AND id != ?
                      AND email IS NOT NULL AND TRIM(email) != ''
                """, (email, teacher_id)).fetchone()
                if duplicate_email:
                    return api_error('That email address is already linked to another QURIO account.', 409)
                updates['email'] = email

            # Update username
            if 'username' in data:
                username = data['username']

                if not isinstance(username, str) or not username.strip():
                    return api_error('Enter a valid username.', 400)

                username = username.strip()

                duplicate = con.execute("""
                    SELECT id
                    FROM users
                    WHERE username = ? AND id != ?
                """, (username, teacher_id)).fetchone()

                if duplicate:
                    return api_error('Username already exists.', 409)

                updates['username'] = username

            # Activate / deactivate teacher
            if 'is_active' in data:
                if not isinstance(data['is_active'], bool):
                    return api_error('Invalid account status.', 400)

                updates['is_active'] = (
                    1 if data['is_active'] else 0
                )

            # Set a new temporary password
            if 'temporary_password' in data:
                password = data['temporary_password']

                if (
                    not isinstance(password, str)
                    or len(password) < 10
                ):
                    return api_error(
                        'Temporary password must contain at least 10 characters.',
                        400
                    )

                updates['password_hash'] = generate_password_hash(password)
                updates['must_change_password'] = 1

            if updates:
                columns = ', '.join(
                    f'"{column}" = ?' for column in updates
                )

                values = list(updates.values())
                values.append(teacher_id)

                con.execute(
                    f'UPDATE users SET {columns} WHERE id = ?',
                    values
                )

        return jsonify({
            'success': True,
            'message': 'Teacher account updated successfully.'
        })

    except sqlite3.IntegrityError:
        return api_error(
            'Username already exists.',
            409
        )

    except Exception:
        logger.exception('Updating teacher account failed')
        return api_error(
            'Unable to update teacher account.',
            500
        )


# --------------------------------------------------
# ACCOUNT SECURITY - AUTHENTICATOR SETUP
# --------------------------------------------------

@app.route("/account/security", methods=["GET"])
@auth_module.role_required("admin", "teacher")
def account_security():
    """Display authenticator security settings for the logged-in user."""

    user = auth_module.current_user()

    with database.get_connection() as con:
        authenticator = con.execute("""
            SELECT is_enabled, confirmed_at
            FROM user_authenticator
            WHERE user_id = ?
        """, (user["id"],)).fetchone()

    return render_template(
        "account_security.html",
        authenticator=dict(authenticator) if authenticator else None
    )


@app.route("/account/security/setup", methods=["POST"])
@auth_module.role_required("admin", "teacher")
def setup_authenticator():
    """Generate a pending authenticator secret and enrollment QR code."""

    user = auth_module.current_user()

    try:
        secret = auth_module.start_authenticator_setup(user["id"])

        uri = auth_module.get_authenticator_uri(
            secret,
            user["username"]
        )

        qr = qrcode.make(uri)

        image_buffer = io.BytesIO()
        qr.save(image_buffer, format="PNG")

        qr_base64 = base64.b64encode(
            image_buffer.getvalue()
        ).decode("utf-8")

        return jsonify({
            "success": True,
            "qr_code": f"data:image/png;base64,{qr_base64}"
        })

    except ValueError as error:
        return api_error(str(error), 409)

    except Exception:
        logger.exception("Authenticator setup failed")
        return api_error(
            "Unable to start authenticator setup.",
            500
        )


@app.route("/account/security/confirm", methods=["POST"])
@auth_module.role_required("admin", "teacher")
def confirm_authenticator():
    """Verify the first authenticator code and enable the feature."""

    user = auth_module.current_user()
    data = request.get_json(silent=True) or {}

    code = data.get("code", "")

    if not isinstance(code, str):
        return api_error("Enter a valid six-digit code.", 400)

    try:
        success = auth_module.confirm_authenticator_setup(
            user["id"],
            code
        )

        if not success:
            return api_error(
                "Invalid code or authenticator setup could not be confirmed.",
                400
            )

        return jsonify({
            "success": True,
            "message": "Authenticator enabled successfully."
        })

    except Exception:
        logger.exception("Authenticator confirmation failed")
        return api_error(
            "Unable to confirm authenticator setup.",
            500
        )


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def index():
    user = auth_module.current_user()
    if user and user['role'] == 'super_admin': return redirect(url_for('super_admin_dashboard'))
    if user and user['role'] == 'admin': return redirect(url_for('admin_dashboard'))
    return render_template("index.html")


# --------------------------------------------------
# QUESTIONS PAGE
# --------------------------------------------------

@app.route("/questions")
def questions():
    return redirect(url_for("tests_page"))


@app.route("/classes")
def classes_page():
    return render_template("classes.html")


@app.route("/classes/<int:class_id>/students")
def class_students_page(class_id):
    classroom = database.get_class(class_id)
    if classroom is None:
        abort(404)
    return render_template("class_students.html", classroom=classroom)


@app.route("/students")
def students_page():
    return render_template("classes.html")


@app.route("/tests")
def tests_page():
    return render_template("tests.html")


@app.route("/results")
def reports_page():
    return render_template("results.html")
@app.route("/question-intelligence")
def question_intelligence_page():
    return render_template("question_intelligence.html")



@app.route("/api/question-intelligence")
@auth_module.role_required("admin", "teacher")
def question_intelligence_api():
    try:
        raw_test_id = request.args.get("test_id")

        if not raw_test_id:
            return api_error("Please select a test.", 400)

        try:
            test_id = int(raw_test_id)
        except (TypeError, ValueError):
            return api_error("Invalid test ID.", 400)

        if test_id <= 0:
            return api_error("Invalid test ID.", 400)

        test = database.get_test(test_id)

        if test is None:
            return api_error("Test not found.", 404)

        user = auth_module.current_user()

        if user["role"] == "teacher":
            allowed_class_ids = set(
                auth_module.assigned_class_ids(user["id"])
            )

            if (
                test.get("class_id") not in allowed_class_ids
                or test.get("created_by") != user["id"]
            ):
                return api_error(
                    "You cannot access this test.", 403
                )

        questions = question_intelligence_module.analyze_all_questions(
            test_id
        )

        return jsonify({
            "success": True,
            "test_id": test_id,
            "questions": questions
        })

    except Exception:
        logger.exception("Question Intelligence analysis failed")
        return api_error("Unable to analyse questions.", 500)



# --------------------------------------------------
# SCANNER PAGE
# --------------------------------------------------

@app.route("/scanner")
def scanner_page():
    return render_template("scanner.html")


# --------------------------------------------------
# STUDENTS API
# --------------------------------------------------

@app.route("/api/students", methods=["GET", "POST"])
def students_api():

    if request.method == "GET":
        try:
            students = database.get_students()
            user = auth_module.current_user()
            if user and user['role'] == 'teacher':
                allowed = set(auth_module.assigned_class_ids(user['id']))
                students = [st for st in students if st.get('class_id') in allowed]
            return jsonify(students)
        except Exception as error:
            logger.exception("Student retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return api_error("A JSON object is required.", 400)

    student_name = data.get("student_name", data.get("name"))
    student_token = data.get("student_token", data.get("student_code"))

    if not isinstance(student_name, str) or not student_name.strip():
        return api_error("Student name is required.", 400)

    if student_token is not None:
        if not isinstance(student_token, str) or not student_token.strip():
            return api_error("Student code must not be empty.", 400)
        student_token = student_token.strip()

    try:
        student_id = database.add_student(
            student_name,
            student_token=student_token
        )
        student = next(
            student for student in database.get_students()
            if student["id"] == student_id
        )
        return jsonify({
            "success": True,
            "student": student
        }), 201
    except ValueError as error:
        if "already exist" in str(error).lower():
            return api_error(str(error), 409)
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That student code is already registered.", 409)
    except Exception as error:
        logger.exception("Student registration failed")
        return api_error(str(error), 500)


@app.route("/api/classes", methods=["GET", "POST"])
def classes_api():
    if request.method == "GET":
        try:
            include_archived = request.args.get("include_archived") == "1"
            classes = database.get_classes(include_archived)
            # Class 13 and above are invalid in QURIO and must not appear in
            # any classroom selection/list endpoint, including legacy rows.
            classes = [c for c in classes if (database.class_number(c.get('class_name')) or 0) <= 12]
            user = auth_module.current_user()
            if user and user['role'] == 'teacher':
                allowed = set(auth_module.assigned_class_ids(user['id']))
                classes = [c for c in classes if c['id'] in allowed]
            return jsonify(classes)
        except Exception as error:
            logger.exception("Class retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON class object is required.", 400)
    try:
        if database.class_exists(
            data.get("class_name"),
            data.get("section"),
            data.get("academic_year")
        ):
            return api_error(
                "This class, section, and academic regulation already exists.",
                409
            )
        promotion = data.get("promotion")
        eligibility = database.get_promotion_eligibility(
            data.get("class_name"),
            data.get("section"),
            data.get("academic_year")
        )
        if promotion is None and eligibility and eligibility["count"] > 0:
            return jsonify({
                "success": True,
                "requires_promotion_confirmation": True,
                "eligible": eligibility
            }), 202
        if promotion is None:
            promotion = "create_new"
        if promotion == "continue":
            class_id = database.create_class_with_promotion(
                data.get("class_name"),
                data.get("section"),
                data.get("academic_year"),
                "continue"
            )
        else:
            class_id = database.create_class(
                data.get("class_name"),
                data.get("section"),
                data.get("academic_year")
            )
        return jsonify({"success": True, "class": database.get_class(class_id)}), 201
    except ValueError as error:
        if "already exist" in str(error).lower():
            return api_error(str(error), 409)
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That class, section, and academic year already exist.", 409)
    except Exception as error:
        logger.exception("Class creation failed")
        return api_error(str(error), 500)


@app.route("/api/regulations", methods=["GET", "POST"])
def regulations_api():
    if request.method == "GET":
        try:
            latest = None
            next_year = None
            try:
                latest, next_year = database.next_academic_year()
            except ValueError:
                pass
            return jsonify({
                "success": True,
                "years": database.get_academic_years(),
                "latest": latest,
                "next": next_year
            })
        except Exception as error:
            logger.exception("Academic year regulation retrieval failed")
            return api_error("Unable to load academic year regulations.", 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    try:
        if data.get("academic_year"):
            year = database.create_academic_regulation(data["academic_year"])
        else:
            year = database.create_next_academic_year()
        return jsonify({"success": True, "academic_year": year}), 201
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Academic year regulation creation failed")
        return api_error("Unable to create the academic year regulation.", 500)


@app.route("/api/regulations/<path:year>/carry-forward-options", methods=["GET"])
def regulation_carry_forward_options_api(year):
    return jsonify(database.get_carry_forward_options(year))


@app.route("/api/regulations/<path:year>/carry-forward", methods=["POST"])
def regulation_carry_forward_api(year):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("class_ids"), list):
        return api_error("class_ids must be a list.", 400)
    try:
        created = database.carry_forward_classes(year, data["class_ids"])
        return jsonify({"success": True, "created_class_ids": created}), 200
    except (TypeError, ValueError) as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Academic regulation carry-forward failed")
        return api_error("Unable to carry forward selected classes.", 500)


@app.route("/api/classes/<int:class_id>", methods=["PATCH", "DELETE"])
def class_detail_api(class_id):
    if request.method == "DELETE":
        try:
            students = database.get_students()
            class_student_ids = [
                student["id"]
                for student in students
                if student["class_id"] == class_id
            ]
            shared_student_ids = {
                student["id"]
                for student in students
                if student["class_id"] not in (None, class_id)
            }
            cleanup_plan = QRGenerator.get_class_cleanup_plan(
                class_id,
                class_student_ids,
                shared_student_ids
            )
            if not database.delete_class(class_id):
                return api_error("Class not found.", 404)
            QRGenerator.cleanup_class_generated_files(
                class_id,
                cleanup_plan
            )
            return jsonify({"success": True})
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Class deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON class object is required.", 400)
    try:
        updated = database.update_class(
            class_id,
            data.get("class_name"),
            data.get("section"),
            data.get("academic_year")
        )
        if not updated:
            return api_error("Class not found.", 404)
        return jsonify({"success": True, "class": database.get_class(class_id)})
    except ValueError as error:
        if "already exist" in str(error).lower():
            return api_error(str(error), 409)
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That class, section, and academic year already exist.", 409)
    except Exception as error:
        logger.exception("Class update failed")
        return api_error(str(error), 500)


@app.route("/api/classes/rollover", methods=["POST"])
def rollover_classes_api():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON rollover object is required.", 400)
    try:
        class_names = data.get("class_names", [])
        if not isinstance(class_names, list):
            return api_error("class_names must be a list.", 400)
        created = database.rollover_academic_year(
            data.get("previous_year"),
            data.get("new_year"),
            class_names,
            False
        )
        return jsonify({"success": True, "created_count": len(created), "ids": created})
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Academic year rollover failed")
        return api_error("Unable to complete the rollover.", 500)


@app.route("/api/classes/<int:class_id>/archive", methods=["POST"])
def archive_class_api(class_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return api_error("A JSON archive object is required.", 400)
    archived = data.get("archived", True)
    if not isinstance(archived, bool):
        return api_error("Archived must be true or false.", 400)
    try:
        if not database.set_class_archived(class_id, archived):
            return api_error("Class not found.", 404)
        return jsonify({"success": True, "class": database.get_class(class_id)})
    except Exception as error:
        logger.exception("Class archive update failed")
        return api_error(str(error), 500)


@app.route(
    "/api/classes/<int:class_id>/students",
    methods=["GET", "POST"]
)
def class_students_api(class_id):
    classroom = database.get_class(class_id)
    if classroom is None:
        return api_error("Class not found.", 404)
    if request.method == "GET":
        search = request.args.get("search", "").strip().casefold()
        students = database.get_students(class_id)
        if search:
            students = [
                student for student in students
                if search in student["student_name"].casefold()
                or search in (student["student_code"] or "").casefold()
            ]
        return jsonify(students)

    if classroom["is_archived"]:
        return api_error("Restore this class before adding students.", 409)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON student object is required.", 400)
    try:
        student_id = database.add_student(
            data.get("student_name"),
            class_id=class_id,
            student_code=data.get("student_code", data.get("student_token"))
        )
        student = next(
            item for item in database.get_students(class_id)
            if item["id"] == student_id
        )
        return jsonify({"success": True, "student": student}), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That student code is already registered in this class.", 409)
    except Exception as error:
        logger.exception("Student registration in class failed")
        return api_error(str(error), 500)


@app.route(
    "/api/classes/<int:class_id>/students/import",
    methods=["POST"]
)
def import_class_students(class_id):
    data = request.get_json(silent=True)
    students = data.get("students") if isinstance(data, dict) else None
    if not isinstance(students, list) or not students:
        return api_error("A non-empty students list is required.", 400)
    if len(students) > 1000:
        return api_error("A maximum of 1,000 students can be imported.", 400)
    try:
        imported = database.import_students(class_id, students)
        return jsonify({
            "success": True,
            "imported": imported,
            "message": f"{imported} students imported."
        }), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("A student code is already registered in this class.", 409)
    except Exception as error:
        logger.exception("Student import failed")
        return api_error(str(error), 500)


@app.route(
    "/api/classes/<int:class_id>/students/<int:student_id>",
    methods=["PATCH", "DELETE"]
)
def class_student_detail_api(class_id, student_id):
    try:
        if request.method == "DELETE":
            if not database.remove_student_from_class(student_id, class_id):
                return api_error("Student not found in this class.", 404)
            return jsonify({"success": True})
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return api_error("A JSON student object is required.", 400)
        if not database.update_student(
            student_id,
            class_id,
            data.get("student_name"),
            data.get("student_code")
        ):
            return api_error("Student not found in this class.", 404)
        return jsonify({"success": True})
    except ValueError as error:
        return api_error(str(error), 400)
    except sqlite3.IntegrityError:
        return api_error("That student code is already registered in this class.", 409)
    except Exception as error:
        logger.exception("Student update failed")
        return api_error(str(error), 500)


@app.route("/classes/<int:class_id>/cards.pdf")
def class_cards_pdf(class_id):
    classroom = database.get_class(class_id)
    if classroom is None:
        return api_error("Class not found.", 404)
    students = database.get_students(class_id)
    if not students:
        return api_error("Add at least one student before generating cards.", 404)
    try:
        size_arg = request.args.get("size_cm")
        try:
            size_cm = float(size_arg) if size_arg is not None else None
        except ValueError:
            return api_error("Card side must be a number between 8 and 15 cm.", 400)

        student_arg = request.args.get("student_id")
        if student_arg is not None:
            try:
                student_id = int(student_arg)
            except ValueError:
                return api_error("Student ID must be an integer.", 400)
            selected = [student for student in students if student["id"] == student_id]
            if not selected:
                return api_error("Student is not in this class.", 404)
            students = selected

        suffix = f"_{size_cm:g}cm" if size_cm is not None else ""
        pdf_path = (
            Path(OUTPUT_DIR) / "cards" /
            f"class_{class_id}_student_qr_cards{suffix}.pdf"
        )
        generated = QRGenerator().generate_pdf(
            students,
            pdf_path=pdf_path,
            size_cm=size_cm
        )
        filename = (
            f"{classroom['class_name']}_{classroom['section']}"
            f"{suffix}_qr_cards.pdf"
        ).replace(" ", "_")
        return send_file(
            generated,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename
        )
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Class student card PDF generation failed")
        return api_error(str(error), 500)



@app.route("/api/dashboard")

def dashboard_api():
    try:
        user = auth_module.current_user()

        with database.get_connection() as connection:

            if user and user["role"] == "teacher":
                teacher_id = user["id"]

                counts = connection.execute("""
                    SELECT
                        (
                            SELECT COUNT(*)
                            FROM classes
                            WHERE is_archived = 0
                            AND id IN (
                                SELECT class_id
                                FROM teacher_class_assignments
                                WHERE teacher_id = ?
                            )
                        ) AS classes,

                        (
                            SELECT COUNT(*)
                            FROM students
                            WHERE class_id IN (
                                SELECT class_id
                                FROM teacher_class_assignments
                                WHERE teacher_id = ?
                            )
                        ) AS students,

                        (
                            SELECT COUNT(DISTINCT tq.question_id)
                            FROM test_questions tq
                            JOIN tests t ON t.id = tq.test_id
                            WHERE t.created_by = ?
                        ) AS questions,

                        (
                            SELECT COUNT(*)
                            FROM tests
                            WHERE created_by = ?
                            AND status = 'completed'
                        ) AS tests
                """, (
                    teacher_id,
                    teacher_id,
                    teacher_id,
                    teacher_id
                )).fetchone()

                recent_tests = database.get_tests(
                    created_by=teacher_id
                )

                allowed_classes = set(
                    auth_module.assigned_class_ids(teacher_id)
                )

                recent_tests = [
                    test for test in recent_tests
                    if test["class_id"] in allowed_classes
                ]

            else:
                counts = connection.execute("""
                    SELECT
                        (SELECT COUNT(*) FROM classes
                         WHERE is_archived = 0) AS classes,

                        (SELECT COUNT(*) FROM students
                         WHERE class_id IS NOT NULL) AS students,

                        (SELECT COUNT(*) FROM questions)
                        AS questions,

                        (SELECT COUNT(*) FROM tests
                         WHERE status = 'completed') AS tests
                """).fetchone()

                recent_tests = database.get_tests()

        recent = []

        for test in recent_tests[:5]:
            result = {
                "id": test["id"],
                "test_name": test["test_name"],
                "class_name": test["class_name"],
                "section": test["section"],
                "status": test["status"],
                "created_at": test["created_at"]
            }

            if test["status"] == "completed":
                result["summary"] = database.get_test_report(
                    test["id"]
                )["summary"]

            recent.append(result)

        return jsonify({
            "success": True,
            "counts": dict(counts),
            "recent_tests": recent
        })

    except Exception:
        logger.exception("Dashboard data retrieval failed")
        return api_error(
            "Unable to load dashboard data.",
            500
        )


@app.route("/cards.pdf", methods=["GET"])
def cards_pdf():

    try:
        students = database.get_students()

        if not students:
            return api_error(
                "Register at least one student before generating cards.",
                404
            )

        pdf_path = QRGenerator().generate_pdf(students)
        return send_file(
            pdf_path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name="plickers_student_qr_cards.pdf"
        )
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Student card PDF generation failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# QUESTIONS API
# --------------------------------------------------

@app.route("/api/questions", methods=["GET", "POST"])
def questions_api():

    if request.method == "GET":
        try:
            return jsonify(question_service.get_all_questions())
        except Exception as error:
            logger.exception("Question retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)

    try:
        values = question_values(data)
        question_id = question_service.create_question(*values)
        question = question_service.get_question_by_id(question_id)
        return jsonify({
            "success": True,
            "question": question
        }), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Question creation failed")
        return api_error(str(error), 500)


@app.route("/api/questions/import", methods=["POST"])
def import_questions():

    data = request.get_json(silent=True)
    questions = data.get("questions") if isinstance(data, dict) else None

    if not isinstance(questions, list) or not questions:
        return api_error("A non-empty questions list is required.", 400)

    if len(questions) > 500:
        return api_error("A maximum of 500 questions can be imported.", 400)

    try:
        values_list = [question_values(question) for question in questions]
        for values in values_list:
            if any(not value.strip() for value in values[:5]):
                raise ValueError("Question text and all four options are required.")
            if values[5].strip().upper() not in ("A", "B", "C", "D"):
                raise ValueError("Correct answer must be A, B, C, or D.")
        for values in values_list:
            question_service.create_question(*values)
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Question import failed")
        return api_error(str(error), 500)

    return jsonify({
        "ok": True,
        "imported": len(values_list),
        "message": "Questions imported successfully."
    }), 201


@app.route("/api/questions/<int:question_id>", methods=["PATCH", "DELETE"])
def question_detail_api(question_id):
    if request.method == "DELETE":
        try:
            if not database.delete_question(question_id):
                return api_error("Question not found.", 404)
            return jsonify({"success": True})
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Question deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    try:
        values = question_values(data)
        if not database.update_question(question_id, *values):
            return api_error("Question not found.", 404)
        return jsonify({
            "success": True,
            "question": question_service.get_question_by_id(question_id)
        })
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Question update failed")
        return api_error(str(error), 500)


@app.route("/api/assessments", methods=["GET"])
def assessments_api():
    user = auth_module.current_user()
    if not user or user["role"] != "teacher":
        abort(403)
    try:
        assigned_class_ids = set(auth_module.assigned_class_ids(user["id"]))
        tests = [
            {**test, "kind": "test"}
            for test in database.get_tests(created_by=user["id"])
            if test["class_id"] in assigned_class_ids
        ]
        drafts = database.get_test_drafts(user["id"])
        assessments = drafts + tests
        assessments.sort(
            key=lambda item: (str(item.get("created_at") or ""), str(item["id"])),
            reverse=True
        )
        return jsonify(assessments)
    except Exception as error:
        logger.exception("Assessment retrieval failed")
        return api_error(str(error), 500)


@app.route("/api/test-drafts", methods=["GET", "POST"])
def test_drafts_api():
    user = auth_module.current_user()
    if not user or user["role"] != "teacher":
        abort(403)
    if request.method == "GET":
        try:
            return jsonify(database.get_test_drafts(user["id"]))
        except Exception as error:
            logger.exception("Draft test retrieval failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON test object is required.", 400)
    try:
        draft_id = database.create_test_draft(data.get("test_name"), user["id"])
        return jsonify({
            "success": True,
            "test": database.get_test_draft(draft_id)
        }), 201
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Draft test creation failed")
        return api_error(str(error), 500)


@app.route(
    "/api/test-drafts/<draft_id>",
    methods=["GET", "PATCH", "DELETE"]
)
def test_draft_detail_api(draft_id):
    user = auth_module.current_user()
    if not user or user["role"] != "teacher":
        abort(403)
    if request.method == "GET":
        draft = database.get_test_draft(draft_id)
        if not draft:
            return api_error("Draft test not found.", 404)
        return jsonify({"success": True, "test": draft})
    if request.method == "DELETE":
        try:
            if not database.delete_test_draft(draft_id, user["id"]):
                return api_error("Draft test not found.", 404)
            return jsonify({"success": True})
        except Exception as error:
            logger.exception("Draft test deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON test object is required.", 400)
    try:
        if not database.update_test_draft(draft_id, data.get("test_name")):
            return api_error("Draft test not found.", 404)
        return jsonify({
            "success": True,
            "test": database.get_test_draft(draft_id)
        })
    except ValueError as error:
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Draft test update failed")
        return api_error(str(error), 500)


@app.route("/api/test-drafts/<draft_id>/assign", methods=["POST"])
def assign_test_draft_api(draft_id):
    user = auth_module.current_user()
    if not user or user["role"] != "teacher":
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data.get("class_id"):
        return api_error("A class ID is required.", 400)
    if isinstance(data.get("class_id"), bool):
        return api_error("A valid class ID is required.", 400)
    try:
        class_id = int(data["class_id"])
    except (TypeError, ValueError):
        return api_error("A valid class ID is required.", 400)
    if not auth_module.class_allowed(user, class_id):
        abort(403)
    try:
        test = database.assign_test_draft(draft_id, class_id, user["id"])
        return jsonify({"success": True, "test": test})
    except ValueError as error:
        if str(error) == "Draft test not found.":
            return api_error(str(error), 404)
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Draft test assignment failed")
        return api_error(str(error), 500)



@app.route("/api/test-drafts/<draft_id>/questions", methods=["POST"])
def test_draft_questions_api(draft_id):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return api_error("A question object is required.", 400)

    if "question_ids" in data:
        return api_error(
            "Adding questions from the shared question bank is disabled.",
            400
        )

    try:
        values = question_values(data.get("question"))

        added_count = database.add_new_questions_to_draft(
            draft_id, [values], "manual"
        )

        return jsonify({
            "success": True,
            "added_count": added_count,
            "test": database.get_test_draft(draft_id)
        }), 201

    except ValueError as error:
        if str(error) == "Draft test not found.":
            return api_error(str(error), 404)

        return api_error(str(error), 400)

    except Exception as error:
        logger.exception("Draft question update failed")
        return api_error(str(error), 500)


@app.route("/api/test-drafts/<draft_id>/questions/import", methods=["POST"])
def import_test_draft_questions(draft_id):
    data = request.get_json(silent=True)
    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, list) or not questions:
        return api_error("A non-empty questions list is required.", 400)
    if len(questions) > 500:
        return api_error("A maximum of 500 questions can be imported.", 400)
    try:
        values_list = [question_values(question) for question in questions]
        imported = database.add_new_questions_to_draft(
            draft_id, values_list, "imported"
        )
        return jsonify({
            "success": True,
            "imported": imported,
            "message": "Questions imported into this draft."
        }), 201
    except ValueError as error:
        if str(error) == "Draft test not found.":
            return api_error(str(error), 404)
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Draft question import failed")
        return api_error(str(error), 500)


@app.route(
    "/api/test-drafts/<draft_id>/questions/<int:question_id>",
    methods=["PATCH", "DELETE"]
)
def test_draft_question_detail_api(draft_id, question_id):
    if request.method == "DELETE":
        try:
            if not database.remove_test_draft_question(draft_id, question_id):
                return api_error("Draft test question not found.", 404)
            return jsonify({"success": True})
        except ValueError as error:
            if str(error) == "Draft test not found.":
                return api_error(str(error), 404)
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Draft question removal failed")
            return api_error(str(error), 500)

    try:
        values = question_values(request.get_json(silent=True))
        if not database.update_test_draft_question(draft_id, question_id, values):
            return api_error("Draft test question not found.", 404)
        return jsonify({
            "success": True,
            "test": database.get_test_draft(draft_id)
        })
    except ValueError as error:
        if str(error) == "Draft test not found.":
            return api_error(str(error), 404)
        return api_error(str(error), 400)
    except Exception as error:
        logger.exception("Draft question update failed")
        return api_error(str(error), 500)


@app.route("/api/tests", methods=["GET", "POST", "DELETE"])
def tests_api():
    if request.method == "GET":
        class_id = request.args.get("class_id")
        if class_id is not None:
            try:
                class_id = int(class_id)
            except ValueError:
                return api_error("Class ID must be an integer.", 400)
        try:
            user = auth_module.current_user()

            if user and user["role"] == "teacher":
               tests = database.get_tests(
                  class_id=class_id,
                  created_by=user["id"]
               )
               allowed = set(auth_module.assigned_class_ids(user["id"]))
               tests = [test for test in tests if test["class_id"] in allowed]
            else:
              tests = database.get_tests(class_id)
            return jsonify(tests)
        except Exception as error:
            logger.exception("Test retrieval failed")
            return api_error(str(error), 500)

    if request.method == "DELETE":
        class_id_arg = request.args.get("class_id")
        if class_id_arg is None:
            return api_error("Class ID is required.", 400)
        try:
            class_id = int(class_id_arg)
        except ValueError:
            return api_error("Class ID must be an integer.", 400)
        try:
            deleted_tests = database.delete_tests_for_class(class_id)
            if deleted_tests is None:
                return api_error("Class not found.", 404)
            reset_scanning_state_after_test_deletion(deleted_tests)
            report_service.delete_test_reports(
                test["id"] for test in deleted_tests
            )
            return jsonify({
                "success": True,
                "deleted_count": len(deleted_tests)
            })
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Class tests deletion failed")
            return api_error(str(error), 500)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("A JSON test object is required.", 400)
    try:
        raw_class_id = data.get("class_id")
        class_id = int(raw_class_id) if raw_class_id not in (None, "") else None
        if class_id is None:
            return api_error("A class is required to create an assigned test.", 400)
        question_ids = data.get("question_ids")
        user = auth_module.current_user()

        test_id = database.create_test(
            class_id,
            data.get("test_name"),
            question_ids,
            created_by=user["id"] if user and user["role"] == "teacher" else None
        )
        return jsonify({
            "success": True,
            "test": database.get_test(test_id)
        }), 201
    except (TypeError, ValueError) as error:
        return api_error(str(error) or "Class ID must be an integer.", 400)
    except sqlite3.IntegrityError:
        return api_error("The test could not be saved due to invalid references.", 400)
    except Exception as error:
        logger.exception("Test creation failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>", methods=["GET", "DELETE"])
def test_detail_api(test_id):
    if request.method == "DELETE":
        try:
            deleted_test = database.delete_test(test_id)
            if deleted_test is None:
                return api_error("Test not found.", 404)
            reset_scanning_state_after_test_deletion([deleted_test])
            report_service.delete_test_reports([test_id])
            return jsonify({
                "success": True,
                "deleted_test_id": test_id
            })
        except ValueError as error:
            return api_error(str(error), 409)
        except Exception as error:
            logger.exception("Test deletion failed")
            return api_error(str(error), 500)

    try:
        test = database.get_test(test_id)
        if test is None:
            return api_error("Test not found.", 404)
        return jsonify({"success": True, "test": test})
    except Exception as error:
        logger.exception("Test retrieval failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/start", methods=["POST"])
def start_test_api(test_id):
    global active_question_id
    try:
        test = database.start_test(test_id)
        active_question_id = test["questions"][0]["id"]
        return jsonify({"success": True, "test": test})
    except ValueError as error:
        return api_error(str(error), 409)
    except sqlite3.IntegrityError:
        return api_error("Another test is already in progress.", 409)
    except Exception as error:
        logger.exception("Test start failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/next", methods=["POST"])
def next_test_question_api(test_id):
    global active_question_id
    try:
        test = database.advance_test(test_id)
        active_question_id = test["question"]["id"]
        return jsonify({"success": True, "test": test})
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Test question advancement failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/finish", methods=["POST"])
def finish_test_api(test_id):
    global active_question_id
    try:
        test = database.finish_test(test_id)
        active_question_id = None
        return jsonify({
            "success": True,
            "test": test,
            "report": database.get_test_report(test_id)
        })
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Test finish failed")
        return api_error(str(error), 500)


@app.route("/api/tests/<int:test_id>/results", methods=["GET"])
def test_results_api(test_id):
    try:
        return jsonify({
            "success": True,
            "report": database.get_test_report(test_id)
        })
    except ValueError as error:
        return api_error(str(error), 404)
    except Exception as error:
        logger.exception("Test results retrieval failed")
        return api_error(str(error), 500)


@app.route("/reports/<int:test_id>.pdf")
def download_test_pdf_report(test_id):
    try:
        path = report_service.generate_pdf_report(test_id)
        return send_file(
            path,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"plickers_test_{test_id}_report.pdf"
        )
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("PDF report generation failed")
        return api_error(str(error), 500)


@app.route("/reports/<int:test_id>.xlsx")
def download_test_excel_report(test_id):
    try:
        path = report_service.generate_excel_report(test_id)
        return send_file(
            path,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ),
            as_attachment=True,
            download_name=f"plickers_test_{test_id}_report.xlsx"
        )
    except ValueError as error:
        return api_error(str(error), 409)
    except Exception as error:
        logger.exception("Excel report generation failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# ACTIVE QUESTION API
# --------------------------------------------------

@app.route("/api/active-question", methods=["GET"])
def get_active_question():

    try:
        user = auth_module.current_user()

        # Administrators do not participate in teacher question sessions.
        # Return an empty response instead of exposing classroom session data.
        if user and user.get("role") == "admin":
            return jsonify({
                "success": True,
                "question": None,
                "test": None
            })

        active_test = database.get_active_test()
        if user and user.get("role") == "teacher" and active_test:
            class_id = active_test.get("class_id")
            if (
                class_id is None
                or active_test.get("created_by") != user.get("id")
                or not auth_module.class_allowed(user, class_id)
            ):
                return jsonify({
                    "success": True,
                    "question": None,
                    "test": None
                })

        question = question_service.get_active_question()
        return jsonify({
            "success": True,
            "question": question,
            "test": active_test
        })
    except Exception as error:
        logger.exception("Active question retrieval failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# CAMERA INITIALIZATION
# --------------------------------------------------

@app.route("/api/camera/start", methods=["POST"])
def start_camera():

    global camera
    global scanner

    try:

        if camera is None:

            new_camera = Camera()

            if not new_camera.start():
                return api_error("Unable to start the camera.", 503)

            camera = new_camera

        if scanner is None:
            scanner = MultiCardScanner()

        return jsonify({
            "success": True,
            "message": "Camera initialized"
        })

    except Exception as error:

        logger.exception("Camera initialization failed")

        camera = None
        scanner = None

        return api_error(str(error), 500)


# --------------------------------------------------
# STOP CAMERA
# --------------------------------------------------

@app.route("/api/camera/stop", methods=["POST"])
def stop_camera():

    global camera
    global scanner
    global scanning

    scanning = False

    try:

        if camera is not None:
            camera.stop()

        camera = None
        scanner = None

        return jsonify({
            "success": True,
            "message": "Camera stopped"
        })

    except Exception as error:

        logger.exception("Camera stop failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# PROCESS A BROWSER-CAPTURED FRAME
# --------------------------------------------------

@app.route("/api/scan-frame", methods=["POST"])
def scan_frame():

    global scanner

    uploaded_frame = request.files.get("frame")

    if uploaded_frame is None:
        return api_error("A camera frame is required.", 400)

    image_bytes = uploaded_frame.read()

    if not image_bytes:
        return api_error("The uploaded camera frame is empty.", 400)

    try:
        frame = cv2.imdecode(
            np.frombuffer(image_bytes, dtype=np.uint8),
            cv2.IMREAD_COLOR
        )

        if frame is None:
            return api_error("The uploaded frame is not a valid image.", 400)

        if question_service.get_active_question() is None:
            return jsonify({
                "success": True,
                "status": "no_question",
                "results": []
            })

        if scanner is None:
            scanner = MultiCardScanner()

        processing_started = time.perf_counter()
        detections = scanner.scan_frame(frame, include_unresolved=True)
        results = []
        cards = []
        for detection in detections:
            if detection.get("answer") in ("A", "B", "C", "D"):
                processed = response_processor.process_multiple_responses([detection])[0]
            else:
                processed = {
                    "success": False,
                    "status": "invalid_answer",
                    "message": "Hold the card steady while its orientation is checked."
                }
            processed["points"] = detection.get("points") or []
            processed["marker_found"] = bool(detection.get("marker_found"))
            processed["answer"] = detection.get("answer")
            processed["student_token"] = detection.get("student_token")
            results.append(processed)
            cards.append({
                "points": detection.get("points") or [],
                "status": processed.get("status", "detected"),
                "marker_found": bool(detection.get("marker_found")),
                "answer": detection.get("answer"),
                "student_id": processed.get("student_id")
            })
        processing_ms = round(
            (time.perf_counter() - processing_started) * 1000,
            1
        )

        return jsonify({
            "success": True,
            "status": "ok",
            "detected": len(detections),
            "processing_ms": processing_ms,
            "results": results,
            "cards": cards,
            "frame_width": int(frame.shape[1]),
            "frame_height": int(frame.shape[0])
        })
    except Exception as error:
        logger.exception("Camera frame processing failed")
        return api_error(str(error), 500)


# --------------------------------------------------
# ACTIVATE QUESTION
# --------------------------------------------------

@app.route("/api/questions/activate", methods=["POST"])
def activate_question():

    global active_question_id

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return api_error("A JSON object with question_id is required.", 400)

    question_id = data.get("question_id")

    if question_id is None:

        return api_error("Question ID is required.", 400)

    if database.get_active_test() is not None:
        return api_error("Use Next Question to progress the active test.", 409)

    try:
        question_id = int(question_id)
    except (TypeError, ValueError):
        return api_error("Question ID must be an integer.", 400)

    try:
        question_service.activate_question(question_id)
        active_question_id = question_id
        return jsonify({
            "success": True,
            "question_id": question_id
        })
    except ValueError as error:
        return api_error(str(error), 404)
    except Exception as error:

        logger.exception("Question activation failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# START BATCH SCANNING
# --------------------------------------------------

@app.route("/api/scan/start", methods=["POST"])
def start_scanning():

    global scanning
    global active_question_id

    if camera is None or scanner is None:

        return api_error("Start the camera first.", 400)

    try:
        active_question = question_service.get_active_question()
    except Exception as error:
        logger.exception("Active question lookup failed")
        return api_error(str(error), 500)

    if active_question is None:

        return api_error("Activate a question first.", 400)

    active_question_id = active_question["id"]
    scanning = True

    return jsonify({
        "success": True,
        "message": "Batch scanning started",
        "question_id": active_question_id
    })


# --------------------------------------------------
# STOP BATCH SCANNING
# --------------------------------------------------

@app.route("/api/scan/stop", methods=["POST"])
def stop_scanning():

    global scanning

    scanning = False

    return jsonify({
        "success": True,
        "message": "Batch scanning stopped"
    })


# --------------------------------------------------
# PROCESS BATCH OF QR CARDS
# --------------------------------------------------

@app.route("/api/scan/process", methods=["POST"])
def process_batch():

    if not scanning or scanner is None:

        return jsonify({
            "success": False,
            "message": "Scanner is not active"
        }), 400

    try:

        if camera is None:
            return api_error("Start the camera first.", 400)

        frame = camera.read_frame()

        if frame is None:
            return api_error("Unable to capture a camera frame.", 503)

        processed_results = process_scanned_frame(frame)

        return jsonify({
            "success": True,
            "question_id": active_question_id,
            "total_detected": len(processed_results),
            "total_processed": len(processed_results),
            "results": processed_results
        })

    except Exception as error:

        logger.exception("Batch scanning failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# GET QUESTION RESULTS
# --------------------------------------------------

@app.route("/api/results", methods=["GET"])
def get_results():

    question_id = request.args.get("question_id")
    test_id = request.args.get("test_id")

    try:
        user = auth_module.current_user()
        if test_id:
            try:
                test_id = int(test_id)
            except ValueError:
                return api_error("Test ID must be an integer.", 400)
            test_record = database.get_test(test_id)
            if test_record is None:
                return api_error("Test not found.", 404)
            if user and user['role'] == 'teacher' and (
                test_record.get('created_by') != user['id']
                or test_record.get('class_id') is None
                or not auth_module.class_allowed(user, test_record['class_id'])
            ):
                abort(403)
            report = database.get_test_report(test_id)
            active_test = database.get_active_test()
            return jsonify({
                "success": True,
                "test": report,
                "question": active_test.get("question")
                if active_test and active_test["id"] == test_id else None,
                "summary": report["summary"],
                "students": report["students"]
            })
        if question_id:
            try:
                question_id = int(question_id)
            except ValueError:
                return api_error("Question ID must be an integer.", 400)

            question = question_service.get_question_by_id(question_id)
            summary = result_service.get_question_summary(question_id)
            students = result_service.get_student_wise_results(question_id)
            if user and user['role'] == 'teacher':
                allowed = set(auth_module.assigned_class_ids(user['id']))
                with database.get_connection() as connection:
                    allowed_student_ids = {row['id'] for row in connection.execute(
                        "SELECT id FROM students WHERE class_id IN (SELECT class_id FROM teacher_class_assignments WHERE teacher_id=?)",
                        (user['id'],)).fetchall()}
                students = [student for student in students if student['student_id'] in allowed_student_ids]
                answered = [student for student in students if student['status'] == 'answered']
                correct = sum(1 for student in answered if student.get('is_correct'))
                summary = {**summary, 'total_students': len(students), 'submitted': len(answered),
                           'unanswered': len(students)-len(answered), 'correct': correct,
                           'incorrect': len(answered)-correct}
        else:
            dashboard_results = result_service.get_results_for_dashboard()

            if not dashboard_results["success"]:
                return jsonify({
                    "success": True,
                    "question": None,
                    "summary": None,
                    "students": []
                })

            question = dashboard_results["question"]
            summary = dashboard_results["summary"]
            students = dashboard_results["students"]
            if user and user['role'] == 'teacher':
                with database.get_connection() as connection:
                    allowed_student_ids = {row['id'] for row in connection.execute(
                        "SELECT id FROM students WHERE class_id IN (SELECT class_id FROM teacher_class_assignments WHERE teacher_id=?)",
                        (user['id'],)).fetchall()}
                students = [student for student in students if student['student_id'] in allowed_student_ids]
                answered = [student for student in students if student['status'] == 'answered']
                correct = sum(1 for student in answered if student.get('is_correct'))
                summary = {**summary, 'total_students': len(students), 'submitted': len(answered),
                           'unanswered': len(students)-len(answered), 'correct': correct,
                           'incorrect': len(answered)-correct}

        return jsonify({
            "success": True,
            "question": question,
            "summary": summary,
            "students": students
        })
    except ValueError as error:
        return api_error(str(error), 404)
    except Exception as error:

        logger.exception("Result retrieval failed")

        return api_error(str(error), 500)


# --------------------------------------------------
# APPLICATION STATUS
# --------------------------------------------------

@app.route("/api/status", methods=["GET"])
def application_status():

    return jsonify({
        "application": "PLICKERS-2.0",
        "camera_initialized": camera is not None,
        "scanning": scanning,
        "active_question": active_question_id,
        "student_capacity": "Dynamic"
    })


# --------------------------------------------------
# RUN APPLICATION
# --------------------------------------------------

if __name__ == "__main__":

    print("=" * 45)
    print("          PLICKERS-2.0")
    print("=" * 45)
    print("Dynamic QR Batch Scanning")
    print("Multi-Student Detection")
    print("Custom Red Marker Orientation")
    print("=" * 45)

    app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "5000")),
        debug=False,
        threaded=True
    )