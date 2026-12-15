import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as app_module
import auth_module
import database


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
        self.assertEqual(self.client.get('/questions').status_code, 200)


if __name__ == '__main__':
    unittest.main()
