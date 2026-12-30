import http.client
import io
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PortalVolunteerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        os.environ['ABH_DATA'] = cls.tmpdir.name
        sys.argv = [str(ROOT / 'portal.py'), '--demo', '--quiet']
        sys.path.insert(0, str(ROOT))
        import portal
        cls.portal = portal
        portal.init()
        cls.server = portal.Server(('127.0.0.1', 0), portal.Handler)
        cls.port = cls.server.server_address[1]
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmpdir.cleanup()

    def setUp(self):
        # Clear throttling and auth_log between tests so tests stay independent
        with closing(self.portal.connect()) as c, c:
            c.execute('delete from login_attempts')
            c.execute('delete from attendance')
            c.execute('delete from sessions')
            c.execute("delete from users where role='volunteer' and email!='scan@iste.local'")
            c.execute("delete from users where role='admin' and email!='admin@iste.local'")
            c.execute("delete from users where role='student' and email not in ('rahul@example.com','priya@example.com','arjun@example.com','sneha@example.com')")
            c.execute("delete from passes where uid not in (select id from users) or r>7")
            c.execute("delete from attendance_rounds where r>7")
            c.execute("delete from corrections")
            c.execute("delete from scores")
            c.execute("delete from feedback")
            c.execute("delete from help_messages")
            c.execute("update users set active=1, name='ISTE Volunteer' where email='scan@iste.local'")
            c.execute("update users set pw=? where email='scan@iste.local'", (self.portal.password('preview26'),))
            c.execute("update config set practice=1, released=0, manual_mode='auto', manual_round=0, leaderboard_visible=1")

    def post(self, path, data=None, cookie='', origin=None, raw=None, headers=None):
        body = raw if raw is not None else json.dumps(data if data is not None else {}).encode()
        req_headers = {'X-Portal': '1', 'Content-Type': 'application/json', 'Content-Length': str(len(body))}
        if cookie:
            req_headers['Cookie'] = cookie
        if origin is not None:
            req_headers['Origin'] = origin
        if headers:
            req_headers.update(headers)
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request('POST', path, body=body, headers=req_headers)
            resp = conn.getresponse()
            resp_body = resp.read().decode()
            resp_headers = dict(resp.getheaders())
            return resp.status, json.loads(resp_body), resp_headers
        finally:
            conn.close()

    def post_response(self, path, data=None, cookie=''):
        body = json.dumps(data if data is not None else {}).encode()
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request('POST', path, body=body, headers={
                'X-Portal': '1', 'Content-Type': 'application/json',
                'Content-Length': str(len(body)), **({'Cookie': cookie} if cookie else {})
            })
            response = conn.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            conn.close()

    def login(self, email, pw, ltype='staff'):
        status, body, headers = self.post('/login', {'email': email, 'pw': pw, 'type': ltype})
        set_cookie = headers.get('Set-Cookie', '')
        cookie_pair = set_cookie.split(';')[0] if set_cookie else ''
        return status, body, cookie_pair, set_cookie

    def test_volunteer_login_and_logout_cookie_expiry(self):
        st, body, cookie, set_cookie = self.login('  SCAN@ISTE.LOCAL  ', 'preview26', 'staff')
        self.assertEqual(st, 200)
        self.assertEqual(body['user']['role'], 'volunteer')
        self.assertIn('HttpOnly', set_cookie)
        self.assertIn('SameSite=Strict', set_cookie)
        self.assertTrue(cookie.startswith('practice='))

        # Cannot log in as student with volunteer credentials
        st2, _, _, _ = self.login('scan@iste.local', 'preview26', 'student')
        self.assertEqual(st2, 400)

        # Logout clears session server-side AND sends Max-Age=0 cookie
        st_out, _, hdr_out = self.post('/logout', {}, cookie=cookie)
        self.assertEqual(st_out, 200)
        self.assertIn('Max-Age=0', hdr_out.get('Set-Cookie', ''))

        # State after logout has no user
        st_s, state, _ = self.post('/state', {}, cookie=cookie)
        self.assertEqual(st_s, 200)
        self.assertNotIn('user', state)

    def test_login_input_validation_and_origin_check(self):
        # Missing fields -> 400, not 500
        st, _, _ = self.post('/login', {'email': 'scan@iste.local'})
        self.assertEqual(st, 400)
        # Non-string fields -> 400
        st, _, _ = self.post('/login', {'email': 123, 'pw': ['x'], 'type': 'staff'})
        self.assertEqual(st, 400)
        # Invalid login type -> 400
        st, _, _ = self.post('/login', {'email': 'scan@iste.local', 'pw': 'preview26', 'type': 'owner'})
        self.assertEqual(st, 400)
        # Invalid JSON -> 400
        st, _, _ = self.post('/login', raw=b'{bad json')
        self.assertEqual(st, 400)
        # Cross-origin blocked -> 400
        st, body, _ = self.post('/login', {'email': 'scan@iste.local', 'pw': 'preview26', 'type': 'staff'},
                                origin='https://evil.example')
        self.assertEqual(st, 400)
        self.assertIn('origin', body['error'].lower())

    def test_persistent_login_throttling(self):
        for _ in range(10):
            st, _, _, _ = self.login('scan@iste.local', 'wrong-pass', 'staff')
            self.assertEqual(st, 400)

        # Verify persisted in SQLite login_attempts
        with closing(self.portal.connect()) as c:
            count = c.execute('select count(*) from login_attempts').fetchone()[0]
        self.assertGreaterEqual(count, 10)

        # Even right password is now throttled
        st, body, _, _ = self.login('scan@iste.local', 'preview26', 'staff')
        self.assertEqual(st, 400)
        self.assertIn('Wait one minute', body['error'])

        # Clearing per-IP/account rows lets login succeed and clears ai key
        with closing(self.portal.connect()) as c, c:
            c.execute('delete from login_attempts')
        st, _, _, _ = self.login('scan@iste.local', 'preview26', 'staff')
        self.assertEqual(st, 200)

    def test_volunteer_role_authorization(self):
        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        for path, payload in [
            ('/staff', {'email': 'x@iste.local'}),
            ('/staff/update', {'id': 1, 'action': 'reset'}),
            ('/export', {}),
            ('/contact', {'slot': 1, 'label': 'Desk', 'phone': '9999999999'}),
            ('/correct', {'student': 3, 'round': 1, 'present': True, 'reason': 'testing'}),
            ('/practice', {'r': 2}),
            ('/release', {'on': True}),
        ]:
            st, body, _ = self.post(path, payload, cookie=vol_cookie)
            self.assertEqual(st, 400, f'{path} should reject volunteer')
            self.assertEqual(body['error'], 'Access denied')

    def test_admin_volunteer_lifecycle(self):
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')

        # Strict email validation
        st, _, _ = self.post('/staff', {'email': 'not-an-email@bad'}, cookie=admin_cookie)
        self.assertEqual(st, 400)

        # Create volunteer with optional name
        st, created, _ = self.post('/staff', {'email': 'Vol1@ISTE.LOCAL', 'name': 'Ananya K'}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(created['email'], 'vol1@iste.local')
        self.assertEqual(created['name'], 'Ananya K')
        vid = created['id']
        vpw = created['pw']

        # Duplicate email rejected
        st, _, _ = self.post('/staff', {'email': 'vol1@iste.local'}, cookie=admin_cookie)
        self.assertEqual(st, 400)

        # Created volunteer can sign in
        st, lbody, vcookie, _ = self.login('vol1@iste.local', vpw, 'staff')
        self.assertEqual(st, 200)
        self.assertEqual(lbody['user']['name'], 'Ananya K')

        # Admin sees staff_list in state
        st, astate, _ = self.post('/state', {}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        emails = [m['email'] for m in astate['staff_list']]
        self.assertIn('vol1@iste.local', emails)

        # Rename volunteer
        st, ren, _ = self.post('/staff/update', {'id': vid, 'action': 'rename', 'name': 'Ananya Rao'}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(ren['name'], 'Ananya Rao')

        # Disable volunteer invalidates active session and blocks login
        st, tog, _ = self.post('/staff/update', {'id': vid, 'action': 'toggle'}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(tog['active'], 0)
        st, vstate, _ = self.post('/state', {}, cookie=vcookie)
        self.assertEqual(st, 200)
        self.assertNotIn('user', vstate)
        st, dbody, _, _ = self.login('vol1@iste.local', vpw, 'staff')
        self.assertEqual(st, 400)
        self.assertIn('disabled', dbody['error'].lower())

        # Re-enable volunteer and reset password
        st, tog2, _ = self.post('/staff/update', {'id': vid, 'action': 'toggle'}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(tog2['active'], 1)
        st, _, vcookie2, _ = self.login('vol1@iste.local', vpw, 'staff')
        self.assertEqual(st, 200)

        st, rst, _ = self.post('/staff/update', {'id': vid, 'action': 'reset'}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        new_pw = rst['pw']
        self.assertNotEqual(new_pw, vpw)

        # Old session invalidated & old password rejected; new password works
        _, vstate2, _ = self.post('/state', {}, cookie=vcookie2)
        self.assertNotIn('user', vstate2)
        st, _, _, _ = self.login('vol1@iste.local', vpw, 'staff')
        self.assertEqual(st, 400)
        st, _, _, _ = self.login('vol1@iste.local', new_pw, 'staff')
        self.assertEqual(st, 200)

        # Admin cannot modify another admin through /staff/update
        admin_id = next(m['id'] for m in astate['staff_list'] if m['role'] == 'admin')
        st, _, _ = self.post('/staff/update', {'id': admin_id, 'action': 'toggle'}, cookie=admin_cookie)
        self.assertEqual(st, 400)

    def test_volunteer_change_password(self):
        _, _, c1, _ = self.login('scan@iste.local', 'preview26', 'staff')
        _, _, c2, _ = self.login('scan@iste.local', 'preview26', 'staff')

        # Wrong current password rejected
        st, _, _ = self.post('/password', {'current': 'badpass', 'new': 'NewStrongPass9'}, cookie=c1)
        self.assertEqual(st, 400)
        # Too short rejected
        st, _, _ = self.post('/password', {'current': 'preview26', 'new': 'short'}, cookie=c1)
        self.assertEqual(st, 400)
        # Valid change keeps c1 alive and invalidates c2
        st, body, _ = self.post('/password', {'current': 'preview26', 'new': 'NewStrongPass9'}, cookie=c1)
        self.assertEqual(st, 200)
        self.assertEqual(body['message'], 'Password updated')
        _, s1, _ = self.post('/state', {}, cookie=c1)
        self.assertIn('user', s1)
        _, s2, _ = self.post('/state', {}, cookie=c2)
        self.assertNotIn('user', s2)
        # Login works with new password, fails with old
        st_old, _, _, _ = self.login('scan@iste.local', 'preview26', 'staff')
        self.assertEqual(st_old, 400)
        st_new, _, _, _ = self.login('scan@iste.local', 'NewStrongPass9', 'staff')
        self.assertEqual(st_new, 200)

    def test_volunteer_lookup_mark_attribution_and_view_round(self):
        _, _, stud_cookie, _ = self.login('rahul@example.com', 'Code Titans', 'student')
        _, sstate, _ = self.post('/state', {}, cookie=stud_cookie)
        code_r1 = sstate['code']

        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')

        # Lookup before marking
        st, look, _ = self.post('/lookup', {'code': code_r1.lower(), 'r': 1}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertFalse(look['done'])
        self.assertIsNone(look['marked_by'])

        # Wrong round rejected
        st, _, _ = self.post('/lookup', {'code': code_r1, 'r': 2}, cookie=vol_cookie)
        self.assertEqual(st, 400)

        # Mark present
        st, mk, _ = self.post('/mark', {'code': code_r1, 'r': 1, 'id': look['id']}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertFalse(mk['already'])
        self.assertEqual(mk['message'], 'Attendance recorded')
        self.assertEqual(mk['marked_by'], 'ISTE Volunteer')

        # Duplicate mark returns already=True with attribution
        st, mk2, _ = self.post('/mark', {'code': code_r1, 'r': 1, 'id': look['id']}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertTrue(mk2['already'])
        self.assertEqual(mk2['message'], 'Already present')
        self.assertEqual(mk2['marked_by'], 'ISTE Volunteer')

        # Lookup after marking shows marked_at and marked_by
        st, look2, _ = self.post('/lookup', {'code': code_r1, 'r': 1}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertTrue(look2['done'])
        self.assertEqual(look2['marked_by'], 'ISTE Volunteer')
        self.assertIsNotNone(look2['marked_at'])

        # Volunteer dashboard state shows my_scans and MASKED student rows (unmasked only on /lookup scan)
        st, vstate, _ = self.post('/state', {'view_r': 1}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(vstate['my_scans'], {'round': 1, 'total': 1})
        rahul_row = next(x for x in vstate['rows'] if x['id'] == look['id'])
        self.assertEqual(rahul_row['marked_by'], 'ISTE Volunteer')
        self.assertNotEqual(rahul_row['name'], 'Rahul')
        self.assertNotIn('rahul@example.com', rahul_row['email'])
        self.assertTrue(rahul_row.get('masked'))

        # Inspecting round 2 shows Rahul pending there while round 1 has 1 check-in
        st, vstate2, _ = self.post('/state', {'view_r': 2}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(vstate2['view_r'], 2)
        rahul_r2 = next(x for x in vstate2['rows'] if x['id'] == look['id'])
        self.assertIsNone(rahul_r2['stamp'])

    def test_auth_log_never_stores_passwords(self):
        self.login('scan@iste.local', 'SuperSecret123!', 'staff')
        with closing(self.portal.connect()) as c:
            rows = c.execute('select * from auth_log').fetchall()
        self.assertGreater(len(rows), 0)
        self.assertNotIn('SuperSecret123!', json.dumps([dict(r) for r in rows]))

    def test_security_headers_and_schedule_boundaries(self):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request('GET', '/')
            response = conn.getresponse()
            response.read()
            headers = dict(response.getheaders())
        finally:
            conn.close()
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(headers['X-Frame-Options'], 'DENY')
        self.assertEqual(headers['Referrer-Policy'], 'no-referrer')
        self.assertIn("frame-ancestors 'none'", headers['Content-Security-Policy'])
        for round_number, (start, end) in enumerate(self.portal.slots, 1):
            self.assertEqual(self.portal.current(start - 1), 0)
            self.assertEqual(self.portal.current(start), round_number)
            self.assertEqual(self.portal.current(end - 1), round_number)
            self.assertEqual(self.portal.current(end), 0)

    def test_https_mode_marks_session_cookie_secure_and_sends_hsts(self):
        previous = os.environ.get('HTTPS_ONLY')
        os.environ['HTTPS_ONLY'] = '1'
        try:
            status, _, _, cookie = self.login('scan@iste.local', 'preview26', 'staff')
            conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
            try:
                conn.request('GET', '/')
                response = conn.getresponse()
                response.read()
                headers = dict(response.getheaders())
            finally:
                conn.close()
        finally:
            if previous is None:
                os.environ.pop('HTTPS_ONLY', None)
            else:
                os.environ['HTTPS_ONLY'] = previous
        self.assertEqual(status, 200)
        self.assertIn('Secure', cookie)
        self.assertEqual(headers['Strict-Transport-Security'], 'max-age=31536000')

    def test_cloudflare_proxy_reads_validated_connecting_ip(self):
        previous = os.environ.get('TRUST_PROXY')
        os.environ['TRUST_PROXY'] = 'cloudflare'
        try:
            handler = object.__new__(self.portal.Handler)
            handler.headers = {
                'CF-Connecting-IP': '2001:db8::25',
                'X-Forwarded-For': '198.51.100.99, 198.51.100.100',
            }
            handler.client_address = ('127.0.0.1', 12345)
            self.assertEqual(handler.client_ip(), '2001:db8::25')
            handler.headers['CF-Connecting-IP'] = 'not-an-ip'
            self.assertEqual(handler.client_ip(), '127.0.0.1')
        finally:
            if previous is None:
                os.environ.pop('TRUST_PROXY', None)
            else:
                os.environ['TRUST_PROXY'] = previous

    def test_admin_rejects_malformed_payloads_without_server_errors(self):
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
        payloads = [
            ('/contact', {'slot': 1}),
            ('/contact', {'slot': 1, 'label': [], 'phone': 123}),
            ('/correct', {'round': 1, 'student': 3, 'present': True}),
            ('/correct', {'round': 1, 'student': True, 'present': True, 'reason': 'valid reason'}),
            ('/release', {}),
            ('/release', {'on': 'yes'}),
        ]
        for path, payload in payloads:
            status, body, _ = self.post(path, payload, cookie=admin_cookie)
            self.assertEqual(status, 400, f'{path} should return a validation error')
            self.assertIn('error', body)

    def test_roster_import_preserves_team_password_and_rolls_back_bad_import(self):
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
        invalid = (
            'Name,Unstop Email,Team Name,Roll Number\n'
            'Test Student,test.student@college.edu,Team Exact,TEST001\n'
            'Duplicate Student,test.student@college.edu,Team Exact,TEST002\n'
        ).encode()
        status, _, _ = self.post('/import', cookie=admin_cookie, raw=invalid)
        self.assertEqual(status, 400)
        with closing(self.portal.connect()) as c:
            self.assertIsNone(c.execute('select id from users where email=?', ('test.student@college.edu',)).fetchone())

        valid = (
            'Name,Unstop Email,Team Name,Roll Number\n'
            'Test Student,test.student@college.edu,Team Exact,TEST001\n'
        ).encode()
        status, count, _ = self.post('/import', cookie=admin_cookie, raw=valid)
        self.assertEqual(status, 200)
        self.assertEqual(count, 1)
        status, body, _, _ = self.login('test.student@college.edu', 'Team Exact', 'student')
        self.assertEqual(status, 200)
        self.assertEqual(body['user']['email'], 'test.student@college.edu')

    def test_concurrent_checkins_only_record_one_attendance(self):
        _, _, student_cookie, _ = self.login('rahul@example.com', 'Code Titans', 'student')
        _, student_state, _ = self.post('/state', {}, cookie=student_cookie)
        _, _, volunteer_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        status, lookup, _ = self.post('/lookup', {'code': student_state['code'], 'r': 1}, cookie=volunteer_cookie)
        self.assertEqual(status, 200)
        payload = {'code': student_state['code'], 'r': 1, 'id': lookup['id']}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.post('/mark', payload, cookie=volunteer_cookie), range(2)))
        self.assertEqual([item[0] for item in results], [200, 200])
        self.assertEqual(sorted(item[1]['already'] for item in results), [False, True])
        with closing(self.portal.connect()) as c:
            n = c.execute('select count(*) from attendance where uid=? and r=1', (lookup['id'],)).fetchone()[0]
        self.assertEqual(n, 1)

    def test_certificate_release_and_download(self):
        _, _, student_cookie, _ = self.login('rahul@example.com', 'Code Titans', 'student')
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
        with closing(self.portal.connect()) as c:
            cfg = c.execute('select * from config').fetchone()
            self.assertFalse(self.portal.available(0, cfg))
            was_demo = self.portal.demo
            self.portal.demo = False
            try:
                self.assertFalse(self.portal.available(self.portal.END - 1, cfg))
                self.assertTrue(self.portal.available(self.portal.END, cfg))
            finally:
                self.portal.demo = was_demo

        status, _, _ = self.post('/pdf', {}, cookie=student_cookie)
        self.assertEqual(status, 400)
        status, _, _ = self.post('/release', {'on': True}, cookie=admin_cookie)
        self.assertEqual(status, 200)
        status, body, headers = self.post_response('/pdf', {}, cookie=student_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'application/pdf')
        self.assertTrue(body.startswith(b'%PDF'))

    def test_admin_can_set_two_emergency_contacts(self):
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
        for slot, label, phone in ((1, 'Desk One', '+919999999999'), (2, 'Desk Two', '8888888888')):
            status, _, _ = self.post('/contact', {'slot': slot, 'label': label, 'phone': phone}, cookie=admin_cookie)
            self.assertEqual(status, 200)
        status, state, _ = self.post('/state', {}, cookie=admin_cookie)
        self.assertEqual(status, 200)
        self.assertEqual([(c['label'], c['phone']) for c in state['contacts']], [
            ('Desk One', '+919999999999'), ('Desk Two', '8888888888')
        ])

    def test_excel_export_keeps_formula_like_roster_text_as_text(self):
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
        formula_like = '=1+1'
        roster = (
            'Name,Unstop Email,Team Name,Roll Number\n'
            f'"{formula_like}",formula.student@college.edu,Safe Team,SAFE001\n'
        ).encode()
        status, _, _ = self.post('/import', cookie=admin_cookie, raw=roster)
        self.assertEqual(status, 200)
        status, body, headers = self.post_response('/export', {}, cookie=admin_cookie)
        self.assertEqual(status, 200)
        self.assertIn('spreadsheetml', headers['Content-Type'])
        book = self.portal.openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=False)
        cells = [row[0] for row in book['Attendance IST'].iter_rows(min_row=2, max_col=1)]
        cell = next((item for item in cells if item.value == formula_like), None)
        self.assertIsNotNone(cell)
        self.assertEqual(cell.data_type, 's')
        book.close()

    def test_enhanced_state_fields_for_ui_gaps(self):
        _, _, stud_cookie, _ = self.login('rahul@example.com', 'Code Titans', 'student')
        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')

        # Mark Rahul present in round 1
        _, sstate, _ = self.post('/state', {}, cookie=stud_cookie)
        _, look, _ = self.post('/lookup', {'code': sstate['code'], 'r': 1}, cookie=vol_cookie)
        self.post('/mark', {'code': sstate['code'], 'r': 1, 'id': look['id']}, cookie=vol_cookie)

        # Student state includes history_detail with round + timestamp
        st, sstate2, _ = self.post('/state', {}, cookie=stud_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(len(sstate2['history_detail']), 1)
        self.assertEqual(sstate2['history_detail'][0]['r'], 1)
        self.assertIsInstance(sstate2['history_detail'][0]['stamp'], int)

        # Volunteer state when closed defaults view_r=1 and includes my_scans_by_round
        self.post('/practice', {'r': 0}, cookie=admin_cookie)
        st, vstate, _ = self.post('/state', {}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(vstate['r'], 0)
        self.assertEqual(vstate['view_r'], 1)
        self.assertEqual(vstate['my_scans_by_round'][0], 1)

        # Admin state includes teams_count and corrections audit entries
        st, _ = self.post('/correct', {
            'student': look['id'], 'round': 1, 'present': False, 'reason': 'Audit trail test'
        }, cookie=admin_cookie)[:2]
        self.assertEqual(st, 200)
        st, astate, _ = self.post('/state', {}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertGreaterEqual(astate['teams_count'], 1)
        self.assertGreaterEqual(len(astate['corrections']), 1)
        top = astate['corrections'][0]
        self.assertEqual(top['reason'], 'Audit trail test')
        self.assertEqual(top['admin_email'], 'admin@iste.local')

    def test_manual_session_control_and_correction_on_opened_round(self):
        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')

        # Volunteer blocked from session control
        st, _, _ = self.post('/session', {'mode': 'open', 'round': 3}, cookie=vol_cookie)
        self.assertEqual(st, 400)

        was_demo = self.portal.demo
        self.portal.demo = False
        try:
            # Sign in again in event mode (uses 'event' cookie name instead of 'practice')
            _, _, ev_admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
            # Open round 3 manually even outside its scheduled time
            st, res, _ = self.post('/session', {'mode': 'open', 'round': 3}, cookie=ev_admin_cookie)
            self.assertEqual(st, 200)
            self.assertEqual(res['r'], 3)
            self.assertEqual(res['session_mode'], 'open')

            # Admin can correct attendance on the manually opened round 3
            _, sstate, _ = self.post('/state', {}, cookie=ev_admin_cookie)
            rahul_id = sstate['rows'][0]['id']
            st, _ = self.post('/correct', {
                'student': rahul_id, 'round': 3, 'present': True, 'reason': 'Manual round opened early'
            }, cookie=ev_admin_cookie)[:2]
            self.assertEqual(st, 200)

            # Force close overrides schedule
            st, res2, _ = self.post('/session', {'mode': 'closed'}, cookie=ev_admin_cookie)
            self.assertEqual(st, 200)
            self.assertEqual(res2['r'], 0)
            self.assertEqual(res2['session_mode'], 'closed')

            # Return to automatic IST schedule
            st, res3, _ = self.post('/session', {'mode': 'auto'}, cookie=ev_admin_cookie)
            self.assertEqual(st, 200)
            self.assertEqual(res3['session_mode'], 'auto')
        finally:
            self.portal.demo = was_demo

    def test_manual_student_add_password_reset_and_custom_staff(self):
        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')

        # Volunteer blocked from student management
        st, _, _ = self.post('/student/add', {'name': 'X', 'email': 'x@s.edu', 'team': 'T'}, cookie=vol_cookie)
        self.assertEqual(st, 400)
        st, _, _ = self.post('/student/password', {'id': 3, 'mode': 'auto'}, cookie=vol_cookie)
        self.assertEqual(st, 400)

        # Manual add student with default team password
        st, s1, _ = self.post('/student/add', {
            'name': 'Manual One', 'email': 'm1@college.edu', 'team': 'Alpha Squad', 'roll': 'MAN001'
        }, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(s1['pw'], 'Alpha Squad')
        st, _, c1, _ = self.login('m1@college.edu', 'Alpha Squad', 'student')
        self.assertEqual(st, 200)

        # Duplicate email blocked
        st, _, _ = self.post('/student/add', {
            'name': 'Manual Dup', 'email': 'm1@college.edu', 'team': 'Alpha Squad'
        }, cookie=admin_cookie)
        self.assertEqual(st, 400)

        # Reset student password to custom value invalidates old session
        st, rp, _ = self.post('/student/password', {
            'id': s1['id'], 'mode': 'custom', 'pw': 'CustomPass99'
        }, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(rp['pw'], 'CustomPass99')
        _, st_old, _ = self.post('/state', {}, cookie=c1)
        self.assertNotIn('user', st_old)
        st, _, _, _ = self.login('m1@college.edu', 'CustomPass99', 'student')
        self.assertEqual(st, 200)

        # Reset back to exact team name
        st, rp2, _ = self.post('/student/password', {'id': s1['id'], 'mode': 'team'}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(rp2['pw'], 'Alpha Squad')
        st, _, _, _ = self.login('m1@college.edu', 'Alpha Squad', 'student')
        self.assertEqual(st, 200)

        # Create admin with custom password + volunteer with custom password
        st, a2, _ = self.post('/staff', {
            'email': 'co.admin@iste.local', 'name': 'Co Admin', 'role': 'admin', 'pw': 'AdminStrong99'
        }, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(a2['role'], 'admin')
        st, lbody, _, _ = self.login('co.admin@iste.local', 'AdminStrong99', 'staff')
        self.assertEqual(st, 200)
        self.assertEqual(lbody['user']['role'], 'admin')

        # Roster CSV with optional Password column
        csv_raw = (
            'Name,Unstop Email,Team Name,Roll Number,Password\n'
            'PW Student,pw.student@college.edu,Team PW,PW001,SecretTeamPW!\n'
        ).encode()
        st, cnt, _ = self.post('/import', cookie=admin_cookie, raw=csv_raw)
        self.assertEqual(st, 200)
        self.assertEqual(cnt, 1)
        st, _, _, _ = self.login('pw.student@college.edu', 'SecretTeamPW!', 'student')
        self.assertEqual(st, 200)

    def test_evaluation_scores_leaderboard_feedback_and_help_box(self):
        _, _, rahul_cookie, _ = self.login('rahul@example.com', 'Code Titans', 'student')
        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')

        # Add two more teams so we can verify tie ranking (1, 1, 3)
        self.post('/student/add', {'name': 'Aarav', 'email': 'aarav@c.edu', 'team': 'Beta Bots'}, cookie=admin_cookie)
        self.post('/student/add', {'name': 'Diya', 'email': 'diya@c.edu', 'team': 'Gamma Grid'}, cookie=admin_cookie)
        _, _, diya_cookie, _ = self.login('diya@c.edu', 'Gamma Grid', 'student')

        # Role isolation checks
        for path, payload in [
            ('/score', {'team': 'Code Titans', 'round': 1, 'score': 10}),
            ('/leaderboard/toggle', {'visible': False}),
            ('/help/reply', {'id': 1, 'status': 'resolved', 'reply': 'hi'}),
        ]:
            self.assertEqual(self.post(path, payload, cookie=rahul_cookie)[0], 400)
            self.assertEqual(self.post(path, payload, cookie=vol_cookie)[0], 400)
        self.assertEqual(self.post('/feedback', {'rating': 5, 'category': 'Overall', 'message': 'Nice!'}, cookie=vol_cookie)[0], 400)
        self.assertEqual(self.post('/help', {'topic': 'Technical', 'message': 'Need help'}, cookie=vol_cookie)[0], 400)

        # Enter 4-round scores including decimals and a tie
        self.assertEqual(self.post('/score', {'team': 'Code Titans', 'round': 1, 'score': 20.5, 'note': 'Strong idea'}, cookie=admin_cookie)[0], 200)
        self.assertEqual(self.post('/score', {'team': 'Code Titans', 'round': 2, 'score': 19.5}, cookie=admin_cookie)[0], 200)
        self.assertEqual(self.post('/score', {'team': 'Code Titans', 'round': 3, 'score': 10}, cookie=admin_cookie)[0], 200)
        self.assertEqual(self.post('/score', {'team': 'Code Titans', 'round': 4, 'score': 5}, cookie=admin_cookie)[0], 200)
        self.assertEqual(self.post('/score', {'team': 'Beta Bots', 'round': 1, 'score': 55}, cookie=admin_cookie)[0], 200)
        self.assertEqual(self.post('/score', {'team': 'Gamma Grid', 'round': 1, 'score': 30}, cookie=admin_cookie)[0], 200)
        # Reject unknown team & out-of-range score
        self.assertEqual(self.post('/score', {'team': 'No Such Team', 'round': 1, 'score': 10}, cookie=admin_cookie)[0], 400)
        self.assertEqual(self.post('/score', {'team': 'Code Titans', 'round': 1, 'score': 1001}, cookie=admin_cookie)[0], 400)

        # Student sees own team name unmasked and OTHER teams masked as irreversible Team-XXXX HMAC aliases
        _, sstate, _ = self.post('/state', {}, cookie=rahul_cookie)
        self.assertTrue(sstate['leaderboard_visible'])
        mine = next(x for x in sstate['leaderboard'] if x['is_mine'])
        self.assertEqual((mine['team'], mine['rank'], mine['total']), ('Code Titans', 1, 55.0))
        others = [x for x in sstate['leaderboard'] if not x['is_mine']]
        self.assertEqual(len(others), 2)
        for o in others:
            self.assertRegex(o['team'], r'^Team-[0-9A-F]{4}$')
            self.assertNotIn(o['team'], ('Beta Bots', 'Gamma Grid'))
            self.assertNotIn('notes', o)
        self.assertEqual(sorted((x['rank'], x['total']) for x in others), [(1, 55.0), (3, 30.0)])

        # Session tokens are SHA-256 hashed at rest in SQLite (raw cookie never stored)
        raw_tok = rahul_cookie.split('=', 1)[1]
        with closing(self.portal.connect()) as c:
            stored_tokens = [r[0] for r in c.execute('select token from sessions').fetchall()]
        self.assertNotIn(raw_tok, stored_tokens)
        self.assertIn(self.portal.hash_token(raw_tok), stored_tokens)

        # Unauthenticated /state does not leak session_mode or manual_round
        _, anon_state, _ = self.post('/state', {})
        self.assertNotIn('session_mode', anon_state)
        self.assertNotIn('manual_round', anon_state)

        # Admin toggles leaderboard hidden -> student gets empty list, admin still sees full list
        self.assertEqual(self.post('/leaderboard/toggle', {'visible': False}, cookie=admin_cookie)[0], 200)
        _, s_hidden, _ = self.post('/state', {}, cookie=rahul_cookie)
        self.assertFalse(s_hidden['leaderboard_visible'])
        self.assertEqual(s_hidden['leaderboard'], [])
        _, a_still, _ = self.post('/state', {}, cookie=admin_cookie)
        self.assertEqual(len(a_still['leaderboard']), 3)
        self.assertEqual(a_still['leaderboard'][1]['notes']['r1'], 'Strong idea')

        # Feedback submission & validation
        self.assertEqual(self.post('/feedback', {'rating': 6, 'category': 'Overall', 'message': 'Too high'}, cookie=rahul_cookie)[0], 400)
        self.assertEqual(self.post('/feedback', {'rating': 5, 'category': 'Overall', 'message': 'Smooth check-in experience!'}, cookie=rahul_cookie)[0], 200)
        _, a_fb, _ = self.post('/state', {}, cookie=admin_cookie)
        self.assertEqual(a_fb['feedback_count'], 1)
        self.assertEqual(a_fb['feedback_avg'], 5.0)

        # Help message box: private per student + admin reply/resolve
        st, hres, _ = self.post('/help', {'topic': 'Technical', 'message': '=1+1 Wi-Fi issue at table 4'}, cookie=rahul_cookie)
        self.assertEqual(st, 200)
        _, diya_state, _ = self.post('/state', {}, cookie=diya_cookie)
        self.assertEqual(len(diya_state['my_help']), 0)
        self.assertEqual(self.post('/help/reply', {'id': hres['id'], 'status': 'resolved', 'reply': 'Volunteer on the way'}, cookie=admin_cookie)[0], 200)
        _, r_state, _ = self.post('/state', {}, cookie=rahul_cookie)
        self.assertEqual(r_state['my_help'][0]['status'], 'resolved')
        self.assertEqual(r_state['my_help'][0]['reply'], 'Volunteer on the way')

        # Clear a round score and verify Excel export includes all new sheets safely
        self.assertEqual(self.post('/score', {'team': 'Code Titans', 'round': 4, 'score': None}, cookie=admin_cookie)[0], 200)
        st, body, _ = self.post_response('/export', {}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        book = self.portal.openpyxl.load_workbook(io.BytesIO(body), read_only=True, data_only=False)
        for name in ('Attendance IST', 'Corrections', 'Evaluation Scores', 'Feedback', 'Help Messages'):
            self.assertIn(name, book.sheetnames)
        hm_rows = list(book['Help Messages'].iter_rows(min_row=2))
        self.assertEqual(hm_rows[0][5].value, '=1+1 Wi-Fi issue at table 4')
        self.assertEqual(hm_rows[0][5].data_type, 's')
        book.close()

        # Re-running init() on an already-migrated DB must succeed cleanly
        self.portal.init()

    def test_create_custom_attendance_session_and_delete_empty(self):
        _, _, admin_cookie, _ = self.login('admin@iste.local', 'preview26', 'staff')
        _, _, vol_cookie, _ = self.login('scan@iste.local', 'preview26', 'staff')
        _, _, rahul_cookie, _ = self.login('rahul@example.com', 'Code Titans', 'student')

        # Initial 7 rounds exposed cleanly without created_by leak
        _, anon, _ = self.post('/state', {})
        self.assertEqual(len(anon['slots']), 7)
        self.assertEqual(len(anon['slot_meta']), 7)
        self.assertNotIn('created_by', anon['slot_meta'][0])

        # Non-admins cannot create or delete sessions
        self.assertEqual(self.post('/session/create', {'label': 'Nope', 'date': '2026-12-31', 'start': '10:00', 'end': '11:00'}, cookie=rahul_cookie)[0], 400)
        self.assertEqual(self.post('/session/create', {'label': 'Nope', 'date': '2026-12-31', 'start': '10:00', 'end': '11:00'}, cookie=vol_cookie)[0], 400)

        # Invalid windows rejected
        self.assertEqual(self.post('/session/create', {'label': 'Bad', 'date': '2026-12-31', 'start': '11:00', 'end': '10:00'}, cookie=admin_cookie)[0], 400)
        self.assertEqual(self.post('/session/create', {'label': 'Short', 'date': '2026-12-31', 'start': '10:00', 'end': '10:02'}, cookie=admin_cookie)[0], 400)
        self.assertEqual(self.post('/session/create', {'label': 'BadDate', 'date': '31-12-2026', 'start': '10:00', 'end': '11:00'}, cookie=admin_cookie)[0], 400)

        # Admin creates Round 8 (custom label) and opens immediately
        st, created, _ = self.post('/session/create', {
            'label': 'Final Demo Check-in',
            'date': '2026-12-31',
            'start': '09:00',
            'end': '10:30',
            'open_now': True,
        }, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(created['r'], 8)
        self.assertEqual(created['codes_created'], 4)
        self.assertEqual(created['active_r'], 8)
        self.assertEqual(len(created['slots']), 8)
        self.assertEqual(created['slot_meta'][7]['label'], 'Final Demo Check-in')
        self.assertTrue(created['slot_meta'][7]['custom'])

        # Student receives pass code and QR PNG for Round 8
        _, s_state, _ = self.post('/state', {}, cookie=rahul_cookie)
        self.assertEqual(s_state['r'], 8)
        self.assertEqual(len(s_state['code']), 6)
        st, qr_png, _ = self.post_response('/qr', {'r': 8}, cookie=rahul_cookie)
        self.assertEqual(st, 200)
        self.assertTrue(qr_png.startswith(b'\x89PNG'))

        # Newly added student after Round 8 creation automatically gets passes for all 8 rounds
        st, added, _ = self.post('/student/add', {
            'name': 'Kiran Late',
            'email': 'kiran.late@example.com',
            'team': 'Late Team',
            'roll': 'LATE01',
        }, cookie=admin_cookie)
        self.assertEqual(st, 200)
        with closing(self.portal.connect()) as c:
            pass_cnt = c.execute('select count(*) from passes where uid=?', (added['id'],)).fetchone()[0]
            self.assertEqual(pass_cnt, 8)

        # Volunteer can look up and mark student on Round 8, counts reflect 8 rounds
        st, info, _ = self.post('/lookup', {'r': 8, 'code': s_state['code']}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertFalse(info['done'])
        st, mk, _ = self.post('/mark', {'r': 8, 'code': s_state['code'], 'id': info['id']}, cookie=vol_cookie)
        self.assertEqual(st, 200)
        self.assertFalse(mk['already'])
        _, v_state, _ = self.post('/state', {'view_r': 8}, cookie=vol_cookie)
        self.assertEqual(len(v_state['counts']), 8)
        self.assertEqual(v_state['counts'][7], 1)
        self.assertEqual(len(v_state['my_scans_by_round']), 8)
        self.assertEqual(v_state['my_scans']['round'], 1)

        # Excel export includes dynamic Round 8 header with custom label
        st, xbody, _ = self.post_response('/export', {}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        book = self.portal.openpyxl.load_workbook(io.BytesIO(xbody), read_only=True)
        headers = [cell.value for cell in next(book['Attendance IST'].iter_rows(min_row=1, max_row=1))]
        book.close()
        self.assertEqual(len(headers), 12)
        self.assertEqual(headers[11], 'Round 8 (Final Demo Check-in)')

        # Cannot delete Round 8 because it already has attendance records
        self.assertEqual(self.post('/session/delete', {'round': 8}, cookie=admin_cookie)[0], 400)
        # Cannot delete built-in rounds
        self.assertEqual(self.post('/session/delete', {'round': 7}, cookie=admin_cookie)[0], 400)

        # Empty Round 9 can be created and deleted cleanly, reverting active round if open
        st, c9, _ = self.post('/session/create', {
            'label': 'Typo Session',
            'date': '2026-12-31',
            'start': '11:00',
            'end': '11:30',
            'open_now': True,
        }, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(c9['r'], 9)
        st, d9, _ = self.post('/session/delete', {'round': 9}, cookie=admin_cookie)
        self.assertEqual(st, 200)
        self.assertEqual(d9['deleted'], 9)
        self.assertEqual(len(d9['slots']), 8)
        self.assertEqual(d9['active_r'], 0)
        with closing(self.portal.connect()) as c:
            self.assertEqual(c.execute('select manual_mode, manual_round from config').fetchone()[0], 'auto')

        # Re-running init() preserves custom Round 8
        self.portal.init()
        _, after_init, _ = self.post('/state', {})
        self.assertEqual(len(after_init['slots']), 8)


if __name__ == '__main__':
    unittest.main()
