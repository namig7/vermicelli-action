"""Runs release.sh against a small stand-in for Vermicelli. python3 test.py"""
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

SCRIPT = Path(__file__).with_name('release.sh')


class Server(BaseHTTPRequestHandler):
    calls, statuses, release = [], [], (200, {})

    def answer(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.calls.append(('POST', self.path, self.headers['X-API-Key'], body))
        self.answer(*Server.release)

    def do_GET(self):
        self.calls.append(('GET', self.path, self.headers['X-API-Key'], None))
        self.answer(*(Server.statuses.pop(0) if len(Server.statuses) > 1 else Server.statuses[0]))

    def log_message(self, *_args):
        pass


class ReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Server.calls.clear()
        Server.release = 200, {'new_version': '1.4.0', 'application_url': 'https://v.example.com/application/7'}
        Server.statuses = [(200, {'status': 'verified', 'message': '1.4.0 runs in production.', 'commit_verified': True})]

    def run_script(self, event='', **settings):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, 'out')
            summary = Path(folder, 'summary')
            out.touch()
            env = {'PATH': os.environ['PATH'], 'GITHUB_OUTPUT': str(out), 'GITHUB_STEP_SUMMARY': str(summary), 'GITHUB_EVENT_PATH': event, 'VERMICELLI_POLL': '1',
                   'VERMICELLI_URL': f'http://127.0.0.1:{self.server.server_port}/', 'VERMICELLI_APP_ID': '7', 'VERMICELLI_API_KEY': 'vk_test',
                   'VERMICELLI_COMMIT': 'a' * 40, 'VERMICELLI_WAIT': '0', **{f'VERMICELLI_{name}': value for name, value in settings.items()}}
            done = subprocess.run(['bash', str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
            return done.returncode, done.stdout + done.stderr, dict(line.split('=', 1) for line in out.read_text().splitlines())

    def test_release(self):
        notes = 'Fix "quotes" $(touch /tmp/x) `id`\n::error::no\n- ünïcode'
        code, _text, out = self.run_script(NOTES=notes)
        self.assertEqual((code, out['version'], out['application-url']), (0, '1.4.0', 'https://v.example.com/application/7'))
        self.assertEqual(Server.calls, [('POST', '/app/7/update_version', 'vk_test', {'release_notes': notes, 'commit': 'a' * 40})])

    def test_notes_come_from_the_pushed_commits(self):
        def pushed(*messages):
            with tempfile.NamedTemporaryFile('w', suffix='.json') as event:
                commits = [{'id': str(number) * 40, 'message': message, 'author': {}} for number, message in enumerate(messages)]
                json.dump({'commits': commits, 'head_commit': commits[-1] if commits else None}, event)
                event.flush()
                self.assertEqual(self.run_script(event=event.name)[0], 0)
            return {key: value for key, value in Server.calls[-1][3].items() if key != 'commit'}
        self.assertEqual(pushed('Fix `a`', 'Merge x'), {'commits': [{'id': '0' * 40, 'message': 'Fix `a`'}, {'id': '1' * 40, 'message': 'Merge x'}]})
        self.assertEqual(pushed('Merge pull request #5'), {'release_notes': 'Merge pull request #5'})
        self.assertEqual(pushed(), {})
        many = pushed(*['x' * 300] * 1000)                       # more than fits in a command line
        self.assertEqual(len(many['commits']), 1000)

    def test_refused_release_says_why_and_is_not_repeated(self):
        Server.release = 401, {'error': 'Invalid API key.'}
        code, text, out = self.run_script()
        self.assertEqual((code, len(Server.calls)), (1, 1))
        self.assertIn('Invalid API key.', text)
        self.assertNotIn('vk_test', text)
        self.assertEqual(out, {})

    def test_waits_through_a_restart(self):
        Server.statuses[:0] = [(200, {'status': 'pending', 'message': 'Not yet.'}), (502, {})]
        code, _text, out = self.run_script(WAIT='20', ENVIRONMENT='production')
        self.assertEqual((code, out['status']), (0, 'verified'))
        self.assertEqual(Server.calls[1][1], '/app/7/release_status?version=1.4.0&environment=production')

    def test_time_runs_out(self):
        Server.statuses = [(200, {'status': 'pending', 'message': 'Not yet.'})]
        code, text, out = self.run_script(WAIT='2')
        self.assertEqual((code, out['version'], out['status']), (1, '1.4.0', 'pending'))
        self.assertIn('was not confirmed: Not yet.', text)

    def test_commit_has_to_match_when_asked(self):
        Server.statuses = [(200, {'status': 'verified', 'message': 'Runs.', 'commit_verified': False})]
        self.assertEqual(self.run_script(VERSION='1.3.0')[0], 0)
        code, text, _out = self.run_script(VERSION='1.3.0', REQUIRE_COMMIT='true')
        self.assertEqual(code, 1)
        self.assertIn('released commit', text)
        self.assertTrue(all(call[0] == 'GET' for call in Server.calls))

    def test_an_answer_cannot_add_outputs_or_commands(self):
        Server.release = 200, {'new_version': '1.4.0\nstatus=fake', 'application_url': 'x\n::error::no'}
        _code, text, out = self.run_script()
        self.assertEqual(set(out), {'version', 'application-url'})
        self.assertFalse(any(line.startswith('::') for line in text.splitlines()))

    def test_wrong_settings(self):
        for name, value in (('URL', 'vermicelli'), ('APP_ID', 'seven'), ('API_KEY', ''), ('WAIT', 'soon')):
            code, text, _out = self.run_script(**{name: value})
            self.assertEqual(code, 1, name)
            self.assertIn('::error', text)
        self.assertEqual(Server.calls, [])

    def test_unreachable_server(self):
        code, text, _out = self.run_script(URL='http://127.0.0.1:1')
        self.assertEqual(code, 1)
        self.assertIn('could not reach', text)


if __name__ == '__main__':
    unittest.main()
