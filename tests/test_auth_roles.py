import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as app_module
import auth_module
import database
from werkzeug.security import check_password_hash, generate_password_hash


class AuthenticationAndRoleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch('database.DATABASE_PATH', Path(self.temp.name) / 'auth-test.db')
        self.db_patch.start()
        database.init_db()
        auth_module.init_auth()
        self.previous_auth_enforcement = app_module.app.config.get(
            'AUTH_ENFORCEMENT_TESTING'
        )
        app_module.app.config.update(TESTING=True, AUTH_ENFORCEMENT_TESTING=True,
                                     SECRET_KEY='test-only-secret-key')
        self.client = app_module.app.test_client()

    def tearDown(self):
        if self.previous_auth_enforcement is None:
            app_module.app.config.pop('AUTH_ENFORCEMENT_TESTING', None)
        else:
            app_module.app.config['AUTH_ENFORCEMENT_TESTING'] = (
                self.previous_auth_enforcement
            )
        self.db_patch.stop()
        self.temp.cleanup()

    def _csrf(self):
        self.client.get('/login')
        with self.client.session_transaction() as sess:
            return sess.get('csrf_token')

    def _login(self, username, password):
        login_page = '/admin-login' if username == 'admin' else '/staff-login'
        response = self.client.post(login_page, data={
            'username': username,
            'password': password
        })
        self.assertIn(response.status_code, (302, 200))
        if username == 'admin' and response.location and response.location.endswith('/change-password'):
            token = self._csrf()
            self.client.post('/change-password', data={
                'csrf_token': token,
                'password': 'AdminSecure#2026',
                'confirm_password': 'AdminSecure#2026'
            })
            self.client.post('/admin-login', data={
                'username': 'admin',
                'password': 'AdminSecure#2026'
            })
            token = self._csrf()
            return token
        self.client.get('/change-password')
        token = self._csrf()
        return token

    def test_bootstrap_admin_must_change_password_and_admin_has_no_question_area(self):
        response = self.client.post('/admin-login', data={
            'username': 'admin',
            'password': 'Admin@12345'
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn('/change-password', response.location)
        token = self._csrf()
        changed = self.client.post('/change-password', data={
            'csrf_token': token, 'password': 'AdminSecure#2026',
            'confirm_password': 'AdminSecure#2026'
        })
        self.assertEqual(changed.status_code, 302)
        self.assertTrue(changed.location.endswith('/login'))
        relogin = self.client.post('/admin-login', data={
            'username': 'admin',
            'password': 'AdminSecure#2026'
        })
        self.assertEqual(relogin.status_code, 302)
        self.assertTrue(relogin.location.endswith('/admin'))
        self.assertEqual(self.client.get('/admin').status_code, 200)
        self.assertEqual(self.client.get('/questions').status_code, 403)
        self.assertEqual(self.client.get('/tests').status_code, 403)
        self.assertEqual(self.client.get('/scanner').status_code, 403)
        self.assertEqual(self.client.get('/results').status_code, 200)

    def test_teacher_cannot_access_admin_or_unassigned_class_or_qr_download(self):
        token = self._login('admin', 'Admin@12345')
        self.client.post('/change-password', data={'csrf_token': token,
            'password': 'AdminSecure#2026', 'confirm_password': 'AdminSecure#2026'})
        csrf = self._csrf()
        created = self.client.post('/api/classes', json={
            'class_name': 'Class 9', 'section': 'A', 'academic_year': '2026-27'
        }, headers={'X-CSRFToken': csrf})
        self.assertEqual(created.status_code, 201)
        unassigned = self.client.post('/api/classes', json={
            'class_name': 'Class 8', 'section': 'B', 'academic_year': '2026-27'
        }, headers={'X-CSRFToken': csrf})
        self.assertEqual(unassigned.status_code, 201)
        class_id = created.json['class']['id']
        unassigned_class_id = unassigned.json['class']['id']

        classes_page = self.client.get('/classes')
        self.assertEqual(classes_page.status_code, 200)
        self.assertIn(b'id="classList"', classes_page.data)
        self.assertNotIn(b'id="studentRoster"', classes_page.data)
        student_page = self.client.get(f'/classes/{class_id}/students')
        self.assertEqual(student_page.status_code, 200)
        self.assertIn(f'data-class-id="{class_id}"'.encode(), student_page.data)
        self.assertIn(b'Class 9 \xe2\x80\x94 A', student_page.data)
        self.assertIn(b'Back to Classes', student_page.data)
        self.assertEqual(
            self.client.get('/classes/999999/students').status_code,
            404
        )

        with database.get_connection() as con:
            from werkzeug.security import generate_password_hash
            cur = con.execute("INSERT INTO users(username,password_hash,role,full_name,must_change_password) VALUES(?,?, 'teacher', ?,0)",
                ('teacher1', generate_password_hash('TeacherSecure#2026'), 'Teacher One'))
            teacher_id = cur.lastrowid
            con.execute(
                "INSERT INTO teacher_class_assignments(teacher_id, class_id) VALUES(?, ?)",
                (teacher_id, class_id)
            )
        self.client.get('/logout')
        self.client.post('/staff-login', data={
            'username': 'teacher1',
            'password': 'TeacherSecure#2026'
        })
        self.client.get('/questions')
        self.assertEqual(self.client.get('/admin').status_code, 403)
        self.assertEqual(
            [item['id'] for item in self.client.get('/api/classes').json],
            [class_id]
        )
        self.assertEqual(
            self.client.get(f'/classes/{class_id}/students').status_code,
            200
        )
        self.assertEqual(
            self.client.get(f'/classes/{unassigned_class_id}/students').status_code,
            403
        )
        teacher_csrf = self._csrf()
        self.assertEqual(self.client.post('/api/classes', json={
            'class_name': 'Class 8', 'section': 'B', 'academic_year': '2026-27'
        }, headers={'X-CSRFToken': teacher_csrf}).status_code, 403)
        self.assertEqual(
            self.client.get(f"/classes/{class_id}/cards.pdf").status_code,
            403
        )
        question_page = self.client.get('/questions')
        self.assertEqual(question_page.status_code, 302)
        self.assertTrue(question_page.location.endswith('/tests'))

    def test_unified_teacher_test_permissions_include_owned_drafts_only(self):
        assigned_class_id = database.create_class(
            "Class 7", "A", "2026-27"
        )
        other_class_id = database.create_class(
            "Class 8", "B", "2026-27"
        )
        with database.get_connection() as connection:
            teacher_ids = []
            for username in ("workflow_teacher", "other_teacher"):
                cursor = connection.execute("""
                    INSERT INTO users (
                        username, password_hash, role, full_name,
                        must_change_password
                    ) VALUES (?, 'unused', 'teacher', ?, 0)
                """, (username, username))
                teacher_ids.append(cursor.lastrowid)
            connection.executemany("""
                INSERT INTO teacher_class_assignments (teacher_id, class_id)
                VALUES (?, ?)
            """, [
                (teacher_ids[0], assigned_class_id),
                (teacher_ids[1], other_class_id)
            ])

        with self.client.session_transaction() as session:
            session["user_id"] = teacher_ids[0]
            session["csrf_token"] = "workflow-csrf"
        headers = {"X-CSRFToken": "workflow-csrf"}

        page = self.client.get("/tests")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'id="workflowStep6"', page.data)
        self.assertNotIn(b"Question Bank</span>", page.data)
        legacy_page = self.client.get("/questions")
        self.assertEqual(legacy_page.status_code, 302)
        self.assertTrue(legacy_page.location.endswith("/tests"))
        self.assertEqual(
            [item["id"] for item in self.client.get("/api/classes").json],
            [assigned_class_id]
        )

        created = self.client.post(
            "/api/test-drafts",
            json={"test_name": "Owned draft"},
            headers=headers
        )
        self.assertEqual(created.status_code, 201)
        draft_id = created.json["test"]["id"]
        added_question = self.client.post(
            f"/api/test-drafts/{draft_id}/questions",
            json={"question": {
                "question_text": "Assigned-class-only question?",
                "option_a": "One",
                "option_b": "Two",
                "option_c": "Three",
                "option_d": "Four",
                "correct_answer": "A"
            }},
            headers=headers
        )
        self.assertEqual(added_question.status_code, 201)
        with self.client.session_transaction() as session:
            session["user_id"] = teacher_ids[1]
        self.assertEqual(
            self.client.get(f"/api/test-drafts/{draft_id}").status_code,
            403
        )
        self.assertEqual(self.client.get("/api/assessments").json, [])
        with self.client.session_transaction() as session:
            session["user_id"] = teacher_ids[0]
        denied_assignment = self.client.post(
            f"/api/test-drafts/{draft_id}/assign",
            json={"class_id": other_class_id},
            headers=headers
        )
        self.assertEqual(denied_assignment.status_code, 403)
        assigned = self.client.post(
            f"/api/test-drafts/{draft_id}/assign",
            json={"class_id": assigned_class_id},
            headers=headers
        )
        self.assertEqual(assigned.status_code, 200)
        test_id = assigned.json["test"]["id"]

        with self.client.session_transaction() as session:
            session["user_id"] = teacher_ids[1]
        self.assertEqual(self.client.get(f"/api/tests/{test_id}").status_code, 403)
        self.assertEqual(
            self.client.delete(f"/api/tests/{test_id}", headers=headers).status_code,
            403
        )

    def test_staff_forgot_password_resets_and_authenticates_with_new_password(self):
        with database.get_connection() as connection:
            connection.execute("""
                INSERT INTO users (
                    username, password_hash, role, full_name,
                    must_change_password
                ) VALUES (?, ?, 'teacher', ?, 0)
            """, (
                "recovery_teacher",
                generate_password_hash("OldPassword#2026"),
                "Recovery Teacher"
            ))

        login_page = self.client.get("/staff-login")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn(b'href="/staff-forgot-password"', login_page.data)
        self.assertIn(b"Forgot Password?", login_page.data)
        self.assertGreater(
            login_page.data.index(b'class="forgot-password-link"'),
            login_page.data.index(b'class="submit-button"')
        )

        recovery_page = self.client.get("/staff-forgot-password")
        self.assertEqual(recovery_page.status_code, 200)
        self.assertIn(
            b'action="/staff-forgot-password"',
            recovery_page.data
        )
        self.assertIn(b'name="new_password"', recovery_page.data)
        self.assertIn(b'name="confirm_password"', recovery_page.data)

        csrf_token = self._csrf()
        invalid_password = self.client.post("/staff-forgot-password", data={
            "csrf_token": csrf_token,
            "username": "recovery_teacher",
            "new_password": "short",
            "confirm_password": "short"
        })
        self.assertIn(b"at least 10 characters", invalid_password.data)

        mismatched_password = self.client.post(
            "/staff-forgot-password",
            data={
                "csrf_token": csrf_token,
                "username": "recovery_teacher",
                "new_password": "NewPassword#2026",
                "confirm_password": "DifferentPassword#2026"
            }
        )
        self.assertIn(b"do not match", mismatched_password.data)

        new_password = "NewPassword#2026"
        reset = self.client.post("/staff-forgot-password", data={
            "csrf_token": csrf_token,
            "username": "recovery_teacher",
            "new_password": new_password,
            "confirm_password": new_password
        })
        self.assertEqual(reset.status_code, 200)
        self.assertIn(b"Password reset successfully", reset.data)

        with database.get_connection() as connection:
            stored_hash = connection.execute(
                "SELECT password_hash FROM users WHERE username = ?",
                ("recovery_teacher",)
            ).fetchone()["password_hash"]
        self.assertTrue(check_password_hash(stored_hash, new_password))
        self.assertNotEqual(stored_hash, new_password)

        login = self.client.post("/staff-login", data={
            "username": "recovery_teacher",
            "password": new_password
        })
        self.assertEqual(login.status_code, 302)
        with self.client.session_transaction() as session:
            self.assertTrue(session.get("user_id"))


if __name__ == '__main__':
    unittest.main()
