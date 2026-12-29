"""Exercise the local control plane without reading a deployment directory."""
import http.client
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from importlib.util import spec_from_file_location, module_from_spec
from types import SimpleNamespace
from unittest.mock import patch

from dotbot import live

SOURCE = Path(__file__).resolve().parents[1]


class ControlTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = root = Path(scratch.name).resolve()
        for folder in ('config', 'scripts'):
            (root / folder).mkdir()
        for name in ('config/settings.example.json', 'personality.example.md',
                     'scripts/admin.py', 'scripts/admin.html', 'scripts/init.py'):
            shutil.copyfile(SOURCE / name, root / name)
        self.init()
        self.person = root / 'personality.md'
        self.settings = root / 'config/settings.json'
        context = patch.multiple(live, ROOT=root, CASES=root / '.dot-cases.json')
        context.start()
        self.addCleanup(context.stop)
        with patch.object(live, 'Path', side_effect=lambda p: root / p):
            self.bot = live.Live(self.settings)
        spec = spec_from_file_location('test_desk', root / 'scripts/admin.py')
        self.api = module_from_spec(spec)
        with patch.object(sys, 'path', sys.path.copy()):
            spec.loader.exec_module(self.api)
        server = self.api.Local(('127.0.0.1', 0), self.api.Handler)
        self.port = server.server_port
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.headers = {}
        page = self.call('/')[1]
        self.headers = {'Origin': f'http://127.0.0.1:{self.port}', 'Content-Type': 'application/json',
                        'X-Token': re.search(b"X-Token':'(.*?)'", page)[1].decode()}

    def init(self):
        subprocess.run([sys.executable, 'scripts/init.py'], cwd=self.root,
                       check=True, stdout=subprocess.DEVNULL)

    def call(self, url='/api', data=None, **headers):
        client = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            client.request('GET' if data is None else 'POST', url,
                           None if data is None else json.dumps(data), self.headers | headers)
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    def state(self):
        status, body = self.call()
        self.assertEqual(status, 200)
        return json.loads(body)

    def save(self, kind, value, status=200, version=None):
        data = dict(kind=kind, value=value, version=version or self.state()['version'])
        self.assertEqual(self.call(data=data)[0], status)

    def test_init_preserves_changes(self):
        self.person.write_bytes(b'edited')
        self.settings.write_bytes(b'{}')
        self.init()
        self.assertEqual(self.person.read_bytes(), b'edited')
        self.assertEqual(self.settings.read_bytes(), b'{}')

    def test_http_guards(self):
        for name in ['Host', 'Origin', 'X-Token', 'Content-Type']:
            self.assertGreaterEqual(self.call(data={}, **{name: 'bad'})[0], 400)
        self.assertEqual(self.call('/../config/settings.json')[0], 404)
        for name in ('platform_proactive_confirmed', 'platform_full_message_confirmed',
                     'allowed_groups', 'group_admins', 'capture_group_context'):
            self.save('settings', {name: True}, 400)
        for key, (_, low, high) in self.state()['fields'].items():
            for value in [low - 1, high + 1, False]:
                self.save('settings', {key: value}, 400)
        self.save('persona', 'x' * 65537, 400)

    def test_snapshot(self):
        engine = SimpleNamespace(model=SimpleNamespace())
        old = self.state()
        self.save('persona', 'updated')
        self.save('persona', 'stale', 400, old['version'])
        self.bot.apply(engine)
        self.assertEqual(engine.model.personality, 'updated')
        self.save('undo', None)
        self.save('settings', dict(timezone='UTC', openai_max_output_tokens=900))
        self.bot.apply(engine)
        self.assertEqual(engine.model.personality, old['persona'])
        self.assertEqual((engine.zone.key, engine.model.max_tokens), ('UTC', 900))
        self.settings.write_bytes(b'{')
        with self.assertLogs('dot', level='ERROR'):
            self.bot.apply(engine)
        self.assertEqual(engine.model.max_tokens, 900)

    def test_group_flow(self):
        def event(t, number):
            return self.bot.accept(dict(op=0, t=t, d=dict(group_openid='demo',
                id=str(number), op_member_openid='inviter', author={'member_openid': 'speaker'},
                content='discard-this-body')))
        self.assertFalse(event(live.ADD, 1))
        self.assertFalse(event(live.AT, 2))
        self.assertFalse(event(live.AT, 2))
        self.assertNotIn('discard-this-body', live.CASES.read_text('utf8'))
        case = self.state()['cases']['demo']
        request = dict(group='demo', action='approve', admins=['speaker'],
                       consent=True, verified=False, stamp=case['stamp'])
        self.save('group', request, 400)
        self.save('group', dict(request, verified=True, admins=['unknown']), 400)
        self.save('group', dict(request, admins=[], consent=False), 400)
        self.save('group', dict(request, admins=[]))
        self.assertTrue(event(live.AT, 3))
        self.assertFalse(self.bot.current()[0].admin('demo', 'speaker'))
        stamp = self.state()['cases']['demo']['stamp']
        self.save('group', dict(request, action='admins', verified=True, stamp=stamp))
        self.assertTrue(self.bot.current()[0].admin('demo', 'speaker'))
        self.save('group', dict(request, action='revoke', admins=[], stamp=None))
        self.assertFalse(event(live.AT, 4))
        self.assertFalse(self.bot.permitted('demo'))
        event(live.DEL, 5)
        self.assertEqual(self.state()['cases'], {})
