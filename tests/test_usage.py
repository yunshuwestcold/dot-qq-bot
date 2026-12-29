import asyncio
import json
import smtplib
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, Mock, AsyncMock
from dotbot import live, usage, alerts
from dotbot.config import Config
from dotbot.store import Store
from dotbot.engine import Engine
from dotbot.events import Event
from dotbot.qq import FakeTransport
import test_live_admin as desk


def address(name):
    return name + '@' + 'qq.com'


class Meter(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=root=Path(tmp.name).resolve()
        for ctx in [patch.object(live,'ROOT',root),patch.object(Path,'home',return_value=root/'home')]:
            ctx.start()
            self.addCleanup(ctx.stop)
        self.cfg=Config(allowed_groups=['alpha','beta'])
        self.db=root/usage.DB
        self.db.parent.mkdir()
        self.now=datetime(2026,1,2,17,tzinfo=timezone.utc)
        self.day='2026-01-03'
        self.send=Mock()

    def seed(self):
        conn=sqlite3.connect(self.db)
        with conn:
            conn.execute('CREATE TABLE model_calls(g TEXT,day TEXT,n INTEGER)')
            conn.executemany('INSERT INTO model_calls VALUES(?,?,?)',
                [('alpha',self.day,50),('beta',self.day,20),('revoked',self.day,60),('old','2026-01-02',200)])
        conn.close()

    def enable(self):
        alerts.configure(self.root,address('demo'),address('demo'),'T'*16)
        self.assertFalse(usage.preferences(self.root)['enabled'])
        self.assertIsNone(usage.update(self.root,dict(version=live.stamp(usage.DEFAULT),
                             options=dict(usage.DEFAULT,enabled=True))))

    def tick(self,delta=0):
        alerts.check(self.root,self.cfg,self.now+timedelta(seconds=delta),self.send)

    def test_read_only_and_time_zone(self):
        self.assertIn('error',usage.dashboard(self.root,self.cfg))
        self.assertFalse(self.db.exists())
        self.seed()
        before=self.db.read_bytes()
        result=usage.stats(self.root,self.cfg,usage.DEFAULT,self.now)
        self.assertEqual(result['day'],self.day)
        self.assertEqual(result['total'],dict(used=130,left=20,limit=150,pct=86.7,low=True))
        self.assertFalse(result['groups'][0]['active'])
        self.assertTrue(result['groups'][1]['low'])
        self.assertFalse(result['groups'][2]['low'])
        self.assertEqual(self.db.read_bytes(),before)
        self.cfg.timezone='UTC'
        self.assertEqual(usage.stats(self.root,self.cfg,usage.DEFAULT,self.now)['total']['left'],0)

    def test_busy_corrupt_and_unrelated_table(self):
        self.seed()
        conn=sqlite3.connect(self.db)
        conn.execute('BEGIN EXCLUSIVE')
        self.assertIn('error',usage.dashboard(self.root,self.cfg))
        conn.rollback()
        conn.executescript('DROP TABLE model_calls; CREATE TABLE private(g,day,n); CREATE VIEW model_calls AS SELECT * FROM private;')
        conn.close()
        self.assertIn('error',usage.dashboard(self.root,self.cfg))
        self.db.write_bytes(b'broken')
        self.assertIn('error',usage.dashboard(self.root,self.cfg))

    def test_aggregated_day_threshold_dedup(self):
        self.seed()
        self.tick()
        self.send.assert_not_called()
        self.enable()
        self.tick()
        lines=self.send.call_args.args[2]
        self.assertEqual(len(lines),2)
        self.assertNotIn('alpha',str(lines))
        self.assertNotIn('revoked',str(lines))
        self.tick(600)
        self.assertEqual(self.send.call_count,1)
        opts=usage.preferences(self.root)
        usage.update(self.root,dict(version=live.stamp(opts),options=dict(opts,group=12)))
        self.tick(700)
        self.assertEqual(self.send.call_count,2)
        self.assertEqual(len(self.send.call_args.args[2]),1)
        conn=sqlite3.connect(self.db)
        conn.execute("INSERT INTO model_calls VALUES ('alpha','2026-01-04',59)")
        conn.commit()
        conn.close()
        self.tick(86400)
        self.assertEqual(self.send.call_count,3)

    def test_smtp_failure_is_reserved_across_processes(self):
        self.seed()
        self.enable()
        self.send.side_effect=smtplib.SMTPAuthenticationError(535,b'never-log-this')
        with self.assertLogs('dot.alerts') as logs:
            self.tick()
        self.assertNotIn('never-log-this',str(logs.output))
        self.assertEqual(usage.load(self.root/'.dot-mail-history.json',{})['status'],'failed')
        # A new interpreter uses a fail-closed fake transport only.
        script="""
import sys
from pathlib import Path
from datetime import datetime,timezone
from dotbot import live,alerts
from dotbot.config import Config
live.ROOT=Path(sys.argv[1])
def forbidden(*args): raise SystemExit(7)
alerts.check(live.ROOT,Config(allowed_groups=['alpha','beta']),
             datetime(2026,1,2,18,tzinfo=timezone.utc),forbidden)
"""
        subprocess.run([sys.executable,'-c',script,str(self.root)],check=True)

    def test_tls_fixed_endpoint_and_address_validation(self):
        for bad in ['x','a\nBcc: x','a,b','a.b@localhost']:
            with self.assertRaises(ValueError):alerts.validate(address('demo'),bad,'T'*16)
        creds=alerts.validate(address('demo'),address('demo'),'T'*16)
        with patch('smtplib.SMTP_SSL') as ssl:
            smtp=ssl.return_value.__enter__.return_value
            smtp.send_message.return_value={}
            alerts.deliver(creds,self.day,['test'])
            self.assertEqual(ssl.call_args.args,('smtp.qq.com',465))
            self.assertTrue(ssl.call_args.kwargs['context'].check_hostname)
            self.assertLessEqual(ssl.call_args.kwargs['timeout'],10)
            self.assertNotIn('T'*16,smtp.send_message.call_args.args[0].as_string())

    def test_worker_timeout(self):
        with patch.object(subprocess,'run',side_effect=subprocess.TimeoutExpired('worker',25)) as run:
            with self.assertLogs('dot.alerts'):
                alerts.run_worker()
            self.assertEqual(run.call_count,1)
            self.assertEqual(run.call_args.kwargs['timeout'],25)


class UsageHTTP(unittest.TestCase):
    setUp=desk.ControlTests.setUp
    call=desk.ControlTests.call
    init=desk.ControlTests.init

    def test_csrf_isolation_and_version(self):
        payload=dict(version=live.stamp(usage.DEFAULT),options=dict(usage.DEFAULT,enabled=True))
        for key in ['Host','X-Token','Origin','Content-Type']:
            self.assertGreaterEqual(self.call('/usage',payload,**{key:'invalid'})[0],400)
        self.assertEqual(self.call('/usage',payload)[0],400)
        with patch.object(Path,'home',return_value=self.root/'home'):
            alerts.configure(self.root,address('sample'),address('receiver'),'T'*16)
        with patch.object(alerts,'location',side_effect=AssertionError):
            code,data=self.call('/usage',payload)
            self.assertEqual(code,200)
            self.assertNotIn(b'T'*16,data)
            self.assertNotIn(b'@',data)
            self.assertTrue(json.loads(data)['configured'])
            self.assertEqual(self.call('/usage',payload)[0],400)
            for bad in [dict(group=-1),dict(total=True),dict(sender='bad'),dict(group=501)]:
                payload['version']=live.stamp(usage.preferences(self.root))
                payload['options']=dict(usage.DEFAULT,**bad)
                self.assertEqual(self.call('/usage',payload)[0],400)

    def test_duplicate_launch_and_unrelated_port(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1',0))
            port=probe.getsockname()[1]
        def open_server():
            self.api.launch(port)
        import threading,time
        local=self.api.Local
        listeners=[]
        def create(*args):
            server=local(*args)
            listeners.append(server)
            return server
        with patch.object(self.api,'Local',side_effect=create),patch.object(self.api.webbrowser,'open') as browser,patch.object(sys,'argv',['admin.py']):
            thread=threading.Thread(target=open_server,daemon=True)
            thread.start()
            for _ in range(30):
                if self.api.same_instance(port):break
                time.sleep(.03)
            try:
                self.assertEqual(self.api.launch(port),0)
                self.assertEqual(len(listeners),1)
                self.assertTrue(browser.called)
            finally:
                listeners[0].shutdown()
                thread.join(2)
            with socket.socket() as busy:
                busy.bind(('127.0.0.1',0))
                self.assertEqual(self.api.launch(busy.getsockname()[1]),1)


class Budget(unittest.IsolatedAsyncioTestCase):
    async def test_local_limit_and_api_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'demo.sqlite3')
            try:
                model=Mock()
                model.reply=AsyncMock(side_effect=RuntimeError('not-for-display'))
                transport=FakeTransport()
                conf=Config(allowed_groups=['demo'],max_model_calls_day=1)
                engine=Engine(conf,store,model,transport)
                for i,body in enumerate(['hi','hi','/总结']):
                    store.db.execute('DELETE FROM sent')
                    store.db.commit()
                    await engine.on_event(Event('demo','test',str(i),body,True))
                self.assertEqual(model.reply.await_count,1)
                self.assertIn('服务请求未完成',transport.messages[0][1])
                self.assertNotIn('not-for-display',str(transport.messages))
                for row in transport.messages[1:]:
                    self.assertIn('本地上限',row[1])
                self.assertEqual(len(transport.messages),3)
            finally:
                store.close()


class Monitor(unittest.IsolatedAsyncioTestCase):
    async def test_monitor_runs_without_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            runtime=Mock(desk=True)
            live.put(root/'.dot-alerts.json',dict(usage.DEFAULT,enabled=True))
            started=asyncio.Event()
            loop=asyncio.get_running_loop()
            def worker():
                loop.call_soon_threadsafe(started.set)
            with patch.object(live,'ROOT',root),patch.object(alerts,'run_worker',side_effect=worker):
                task=asyncio.create_task(alerts.monitor(root/usage.DB,runtime))
                try:
                    await asyncio.wait_for(started.wait(),2)
                finally:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
                self.assertFalse(usage.load(root/'.dot-meter-mode.json',{})['custom'])

    def test_private_setup_entry(self):
        from importlib.util import spec_from_file_location,module_from_spec
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            file=desk.SOURCE/'scripts/mail_setup.py'
            spec=spec_from_file_location('mail_setup_test',file)
            module=module_from_spec(spec)
            with patch.object(sys,'path',sys.path.copy()):
                spec.loader.exec_module(module)
            module.ROOT=root
            with patch.object(live,'ROOT',root),patch.object(Path,'home',return_value=root/'private'),patch.object(sys,'argv',['mail_setup.py']),patch.object(sys.stdin,'isatty',return_value=True),patch('builtins.input',side_effect=[address('demo'),'','y']),patch.object(module.getpass,'getpass',return_value='T'*16),patch('smtplib.SMTP_SSL') as ssl:
                module.main()
                self.assertTrue(usage.configured(root))
                self.assertFalse(usage.preferences(root)['enabled'])
                self.assertNotIn('T'*16,(root/'.dot-mail-ready.json').read_text())
                ssl.assert_not_called()
