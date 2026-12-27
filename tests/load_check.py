"""Loopback-only burst check using disposable SQLite data, never event records."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from math import ceil
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
RUN_SIZE = sys.argv[1] if len(sys.argv) > 1 else '230'
sys.argv = [str(ROOT / 'portal.py'), '--demo', '--quiet']
sys.path.insert(0, str(ROOT))


def request(port, path, payload, cookie):
    started = time.perf_counter()
    body = json.dumps(payload).encode()
    conn = HTTPConnection('127.0.0.1', port, timeout=30)
    try:
        conn.request('POST', path, body=body, headers={
            'X-Portal': '1', 'Content-Type': 'application/json',
            'Content-Length': str(len(body)), 'Cookie': 'practice=' + cookie,
        })
        response = conn.getresponse()
        raw = response.read()
        return response.status, json.loads(raw), time.perf_counter() - started
    finally:
        conn.close()


def report(label, results):
    durations = sorted(item[2] for item in results)
    p95 = durations[ceil(len(durations) * .95) - 1]
    failures = sum(item[0] != 200 for item in results)
    total = sum(durations)
    print(f'{label}: {len(results)} simultaneous requests; {failures} failures; '
          f'p50={durations[len(durations)//2]:.3f}s p95={p95:.3f}s; '
          f'aggregate request time={total:.2f}s')
    if failures:
        raise SystemExit(f'{label} had failed requests')


def main():
    user_count = int(os.getenv('ABH_LOAD_USERS', RUN_SIZE))
    if not 1 <= user_count <= 1000:
        raise SystemExit('ABH_LOAD_USERS must be between 1 and 1,000')
    with tempfile.TemporaryDirectory(prefix='abhinava-load-') as temp:
        os.environ['ABH_DATA'] = temp
        import portal
        portal.init()
        now = int(time.time())
        student_cookies = []
        scan_jobs = []
        with closing(portal.connect()) as c, c:
            c.execute('update config set practice=1')
            student_pw = portal.password('load-check-only')
            for i in range(user_count):
                team = f'Load Team {i // 4:03d}'
                email = f'load{i:04d}@example.invalid'
                c.execute('insert into users(role,email,name,team,pw,roll,active) values(?,?,?,?,?,?,1)',
                          ('student', email, f'Load Student {i:04d}', team, student_pw, f'LOAD{i:04d}'))
                uid = c.execute('select last_insert_rowid()').fetchone()[0]
                code = 'L' + f'{i:05d}'
                c.execute('insert into passes(uid,r,code) values(?,?,?)', (uid, 1, code))
                token = secrets.token_urlsafe(32)
                c.execute('insert into sessions(token,uid,expires) values(?,?,?)', (token, uid, now + 3600))
                student_cookies.append(token)
                scan_jobs.append((code, uid))

            staff_cookies = []
            for i in range(4):
                email = f'load-volunteer{i + 1}@example.invalid'
                c.execute('insert into users(role,email,name,team,pw,active) values(?,?,?,?,?,1)',
                          ('volunteer', email, f'Load Volunteer {i + 1}', '', student_pw))
                uid = c.execute('select last_insert_rowid()').fetchone()[0]
                token = secrets.token_urlsafe(32)
                c.execute('insert into sessions(token,uid,expires) values(?,?,?)', (token, uid, now + 3600))
                staff_cookies.append(token)

        server = portal.Server(('127.0.0.1', 0), portal.Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with ThreadPoolExecutor(max_workers=user_count) as pool:
                states = list(pool.map(
                    lambda token: request(port, '/state', {}, token), student_cookies))
            report('Student dashboard state', states)

            with ThreadPoolExecutor(max_workers=user_count) as pool:
                marks = list(pool.map(
                    lambda pair: request(port, '/mark',
                                         {'code': pair[0], 'r': 1, 'id': pair[1]},
                                         staff_cookies[pair[1] % len(staff_cookies)]),
                    scan_jobs))
            report('Check-in burst across four volunteer sessions', marks)
            with closing(portal.connect()) as c:
                recorded = c.execute('select count(*) from attendance where r=1').fetchone()[0]
            print(f'Unique attendance records: {recorded}/{user_count}')
            if recorded != user_count:
                raise SystemExit('Not all unique check-ins were recorded')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == '__main__':
    main()
