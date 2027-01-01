"""All actions here use an in-memory QQ double and temporary files."""
import asyncio
import contextlib
import copy
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from dotbot.engine import Engine
from dotbot.config import Config
from dotbot.model import FakeModel
from dotbot.store import Store
from dotbot.events import parse_event
from dotbot.qq import FakeTransport

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('panel_tool',ROOT/'scripts/qq_panel.py')
tool=importlib.util.module_from_spec(spec)
with patch.object(sys,'path',sys.path.copy()):
    spec.loader.exec_module(tool)


def record():
    return dict(panel_id='p_test',version=1,scope='group',target_type='specific',
                group_openids=['fakeGroup'],panel={'items':[], 'remark':'old'})


class QQ:
    def __init__(self,rows=None):
        self.rows=rows or []
        self.calls=[]

    async def request(self,method,path,**kwargs):
        self.calls.append((method,path,kwargs))
        if method=='GET':
            if path==tool.PATH:
                assert kwargs['params']['scope']=='group'
                return dict(records=copy.deepcopy(self.rows),is_end=True,next_cursor='')
            return copy.deepcopy(self.rows[0])
        body=kwargs['json']
        if method=='POST':
            assert body['target_type']=='specific' and body['scope']=='group'
            self.rows=[record()]
        else:
            assert method=='PUT' and set(body)=={'panel'}
        self.rows[0]['panel']=copy.deepcopy(body['panel'])
        return {'panel_id':'p_test','version':2}


class Panels(unittest.IsolatedAsyncioTestCase):
    async def install(self,c,answers=('FIRST','1','','SYNC'),mode='--setup'):
        c.app='dummy'
        with patch.object(tool,'Client',return_value=c),patch.object(tool,'credentials',return_value=('dummy','fake')),patch.object(sys.stdin,'isatty',return_value=True),patch.object(sys,'argv',['qq_panel.py',mode]),patch('builtins.input',side_effect=answers),contextlib.redirect_stdout(io.StringIO()) as out:
            await tool.main()
        self.assertNotIn('fakeGroup',out.getvalue())
        return out.getvalue()

    async def test_install_once_and_stale_list(self):
        c=QQ()
        self.assertIn('回读一致',await self.install(c))
        self.assertEqual(sum(m=='POST' for m,*_ in c.calls),1)
        self.assertEqual(json.loads(tool.receipt_path('dummy').read_text())['state'],'accepted')
        with self.assertRaises(tool.Stop):
            await self.install(QQ())
        class Stale(QQ):
            async def request(self,m,path,**kw):
                if path==tool.PATH:
                    return {'records':[],'is_end':True}
                return await super().request(m,path,**kw)
        self.assertIn('回执',await self.install(Stale(c.rows),(), '--verify'))

    async def test_setup_existing_no_write(self):
        c=QQ([record()])
        self.assertIn('已存在',await self.install(c,('FIRST',)))
        self.assertTrue(all(m=='GET' for m,*_ in c.calls))

    async def test_setup_timeout_locked(self):
        class Timeout(QQ):
            async def request(self,m,path,**kw):
                if m=='POST':
                    raise TimeoutError
                return await super().request(m,path,**kw)
        with self.assertRaises(TimeoutError):
            await self.install(Timeout())
        with self.assertRaises(tool.Stop):
            await self.install(QQ())

    async def test_setup_single_target(self):
        (self.root/'config/settings.json').write_text('{"allowed_groups":["fakeGroup","other"]}')
        c=QQ()
        await self.install(c,('FIRST','2','','SYNC'))
        self.assertEqual(next(k['json']['group_openids'] for m,p,k in c.calls if m=='POST'),['fakeGroup'])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        (self.root/'config').mkdir()
        (self.root/'config/settings.json').write_text('{"allowed_groups":["fakeGroup"]}')
        for m in (patch.object(tool,'ROOT',self.root),patch.object(Path,'home',return_value=self.root)):
            m.start()
            self.addCleanup(m.stop)

    async def run_flow(self,client,answers=('1','','SYNC')):
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf),patch('builtins.input',side_effect=answers):
            await tool.sync(client)
        self.assertNotIn('fakeGroup',buf.getvalue())
        return buf.getvalue()

    async def test_create_confirm_and_readback(self):
        client=QQ()
        await self.run_flow(client)
        self.assertEqual([x[0] for x in client.calls],['GET','GET','POST','GET'])
        self.assertEqual(client.calls[2][2]['json']['group_openids'],['fakeGroup'])
        self.assertEqual(len(client.rows[0]['panel']['items']),20)
        self.assertEqual(len(list(self.root.rglob('panel-backups/*.json'))),1)
        await self.run_flow(client,('1',''))
        self.assertEqual(sum(m!='GET' for m,_,_ in client.calls),1)

    async def test_preserve_custom_items_and_permissions(self):
        row=record()
        keep=[dict(type='link',name='custom',link='https://example.org',only_admin=True),
              dict(type='command',name='帮助',only_admin=True)]
        row['panel']['items']=copy.deepcopy(keep)
        client=QQ([row])
        preview=await self.run_flow(client)
        self.assertIn('/help',preview)
        panel=client.rows[0]['panel']
        self.assertEqual(panel['items'][:2],keep)
        self.assertEqual(panel['remark'],'old')
        self.assertEqual(len(panel['items']),20)
        self.assertNotIn('/帮助',[r['name'] for r in panel['items']])
        self.assertEqual([m for m,_,_ in client.calls if m!='GET'],['PUT'])
        backup=json.loads(next(self.root.rglob('panel-backups/*.json')).read_text('utf8'))
        self.assertEqual(backup['p_test']['panel']['items'],keep)

    async def test_cancel_and_failure_before_write(self):
        client=QQ()
        await self.run_flow(client,('1','','n'))
        with patch.object(tool,'backup',side_effect=OSError):
            with self.assertRaises(OSError):await self.run_flow(client)
        with patch.object(tool,'snapshot',side_effect=[{}, {'other':record()}]):
            with self.assertRaises(tool.Stop):await self.run_flow(client)
        self.assertTrue(all(m=='GET' for m,_,_ in client.calls))

    async def test_unknown_audiences(self):
        for row in [dict(record(),target_type='all',group_openids=[]),
                    dict(record(),group_openids=['fakeGroup','other']),
                    dict(record(),panel_id='../bad')]:
            client=QQ([row])
            with self.assertRaises(tool.Stop):await self.run_flow(client)
            self.assertTrue(all(m=='GET' for m,_,_ in client.calls))

    async def test_ambiguous_timeout_never_retries(self):
        client=QQ()
        orig=client.request
        async def timeout(method,path,**kwargs):
            value=await orig(method,path,**kwargs)
            if method=='POST':raise asyncio.TimeoutError
            return value
        client.request=timeout
        with self.assertRaises(asyncio.TimeoutError):await self.run_flow(client)
        self.assertEqual(sum(m=='POST' for m,_,_ in client.calls),1)

    async def test_parser_and_permissions(self):
        commands=set(re.findall(r'"(/[a-z一-龥]+)"',(ROOT/'src/dotbot/engine.py').read_text('utf8')))
        self.assertEqual(commands,set(tool.MENU))
        panel,items=tool.merge({})
        self.assertEqual(len(items),20)
        self.assertEqual(len(tool.merge({},True)[1]),19)
        self.assertEqual(len(tool.ADMIN),8)
        store=Store(self.root/'test.db')
        try:
            engine=Engine(Config(allowed_groups=['demo']),store,FakeModel(),FakeTransport())
            for item in items:
                name=item['name']
                self.assertLessEqual(len(name),14)
                self.assertLessEqual(len(item['desc'].encode('gb18030')),30)
                event=parse_event(dict(t='GROUP_AT_MESSAGE_CREATE',d=dict(group_openid='demo',
                    author={'member_openid':'guest'},id='event',content='<@!bot> '+name+' ')))
                self.assertEqual(event.text,name)
                self.assertTrue(event.mentioned)
                reply=engine.command('demo','guest',event.text)
                self.assertNotIn('无法识别',reply)
                self.assertEqual('只有预先配置授权' in reply,item['only_admin'])
        finally:
            store.close()

    async def test_read_requires_confirmation(self):
        with patch.object(sys,'argv',['qq_panel.py']),patch.object(sys.stdin,'isatty',return_value=True),patch('builtins.input',return_value=''),patch.object(tool,'credentials',side_effect=AssertionError):
            await tool.main()

    async def test_https_manual_entry_no_redirect_or_retry(self):
        from unittest.mock import MagicMock
        responses=[]
        def response(status,data):
            obj=MagicMock(status=status)
            obj.read.return_value=json.dumps(data).encode()
            responses.append(obj)
        response(200,{'access_token':'dummy'})
        response(200,dict(records=[],is_end=True))
        response(200,dict(records=[],is_end=True))
        response(403,dict(err_code=40030018,message='never-print-response'))
        connection=MagicMock()
        connection.return_value.getresponse.side_effect=responses
        capture=io.StringIO()
        with patch.object(tool.http.client,'HTTPSConnection',connection),patch.object(tool,'credentials',return_value=('fake','fake')),patch.object(sys.stdin,'isatty',return_value=True),patch.object(sys,'argv',['qq_panel.py']),patch('builtins.input',side_effect=['1','','SYNC']),patch.object(tool.asyncio,'sleep'),contextlib.redirect_stdout(capture):
            with self.assertRaisesRegex(tool.Stop,'40030018') as error:
                await tool.sync(tool.Client(tool.credentials()))
        self.assertNotIn('never-print-response',str(error.exception)+capture.getvalue())
        self.assertEqual([c.args[0] for c in connection.return_value.request.call_args_list],
                         ['POST','GET','GET','POST'])
        self.assertTrue(all(c.args[0]=='api.bot.qq.com' for c in connection.call_args_list))
        self.assertIn('未能确认',capture.getvalue())
        for status in (302,429):
            conn=MagicMock()
            reply=conn.return_value.getresponse.return_value
            reply.status=status
            reply.read.return_value=b'{}'
            with patch.object(tool.http.client,'HTTPSConnection',conn):
                with self.assertRaises(tool.Stop):tool.exchange('PUT','/v2/panels/p_test',{})
            self.assertEqual(conn.return_value.request.call_count,1)

    async def test_pagination(self):
        from unittest.mock import AsyncMock,Mock
        fake=Mock()
        fake.request=AsyncMock(side_effect=[dict(records=[],is_end=False,next_cursor='opaque'),
            dict(records=[record()],is_end=True,next_cursor=''),record()])
        self.assertIn('p_test',await tool.snapshot(fake))
        self.assertEqual(fake.request.await_args_list[1].kwargs['params']['cursor'],'opaque')

    async def test_diagnostic_main_and_no_disclosure(self):
        from unittest.mock import MagicMock
        def response(body, status=200, mime='application/json; charset=utf-8'):
            r=MagicMock(status=status)
            r.getheader.return_value=mime
            r.read.return_value=body if isinstance(body,bytes) else json.dumps(body).encode()
            return r
        cases=[
            ([response({'code':100016,'message':'privateValue'})], '100016'),
            ([response({'access_token':'privateValue'}),response({'err_code':40030018,'message':'privateValue'},403)], '40030018'),
            ([response({'access_token':'privateValue'}),response({'records':[],'is_end':True})], '面板数 0'),
            ([response({'access_token':'privateValue'}),response({'records':None,'is_end':True})], '不是数组'),
            ([response({'access_token':'privateValue'}),response({'is_end':True}),response({'is_end':True})], '面板数 0'),
            ([response({'access_token':'privateValue'}),response({'code':0,'data':{'records':[record()],'next_cursor':''}}),response(record())], '面板数 1'),
            ([response({'access_token':'privateValue'}),response({'records':[record()],'is_end':True}),response(dict(record(),scope='c2c'))], '详情'),
            ([response(b'<html>privateValue</html>',200,'text/html; privateValue')], '非有效 JSON'),
            ([response({'privateValue':'privateValue','code':0})], 'access_token 缺失'),
            ([response(b'')], '空响应'),
            ([response(b'{"code":0,"code":1}')], '重复字段'),
        ]
        for fake,expected in cases:
            conn=MagicMock()
            conn.return_value.getresponse.side_effect=fake
            output=io.StringIO()
            with self.subTest(expected=expected),patch.object(tool.http.client,'HTTPSConnection',conn),patch.object(tool,'credentials',return_value=('fake','privateValue')),patch.object(tool,'backup',side_effect=AssertionError),patch.object(tool,'plan',side_effect=AssertionError),patch.object(sys,'argv',['qq_panel.py','--diagnose']),patch.object(tool.asyncio,'sleep'),contextlib.redirect_stdout(output):
                try:await tool.main()
                except tool.Stop as exc:print(exc)
                screen=output.getvalue()
                self.assertIn(expected,screen)
                self.assertIn('Content-Type',screen)
                for secret in ['privateValue','fakeGroup','p_test','old']:
                    self.assertNotIn(secret,screen)
                calls=conn.return_value.request.call_args_list
                self.assertEqual(calls[0].args,('POST','/app/getAppAccessToken'))
                self.assertTrue(all(c.args[0]=='GET' for c in calls[1:]))

    async def test_readonly_blocks_all_mutations(self):
        client=tool.Client(('fake','fake'),read_only=True)
        with patch.object(tool,'exchange',side_effect=AssertionError):
            for verb in ['PUT','POST','DELETE','PATCH']:
                with self.assertRaises(tool.Stop):
                    await client.request(verb,tool.PATH)

    async def test_compatible_pages(self):
        for page in [dict(records=[],is_end=True),dict(records=[],next_cursor=''),
                     dict(records=[],is_end=1,next_cursor=None),
                     dict(code='0',data=dict(records=[],is_end=True,next_cursor=''))]:
            self.assertEqual(tool.parse_page(tool.normalize(200,page)),([],''))
        self.assertEqual(tool.parse_page(dict(records=[],next_cursor='cursor',is_end=0)),([],'cursor'))

    async def test_ambiguous_empty_never_accepted(self):
        for page in [{},[],None,dict(records=[]),dict(records=None,is_end=True),
                     dict(records=[],is_end=False),dict(records=[],is_end=True,next_cursor='more'),
                     dict(records=[],next_cursor='',total=1),dict(records=[],next_cursor='',panels=[record()]),
                     dict(records=[],is_end=True,code=0,err_code=40030018),
                     dict(code=0,data=dict(code=100016,records=[],is_end=True)),
                     dict(data=dict(records=[],is_end=True)),dict(success=False,records=[],is_end=True)]:
            with self.assertRaises(tool.Stop):
                tool.parse_page(tool.normalize(200,page))

    def test_exact_end_transport(self):
        from unittest.mock import MagicMock
        def read(body,status=200,mime='application/json; charset=UTF-8'):
            conn=MagicMock()
            reply=conn.return_value.getresponse.return_value
            reply.status=status
            reply.getheader.return_value=mime
            reply.read.return_value=json.dumps(body).encode()
            with patch.object(tool.http.client,'HTTPSConnection',conn):
                return tool.exchange('GET',tool.PATH,{},dict(scope='group',limit=50))
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertIsInstance(read({'is_end':True}),tool.OmittedEnd)
            for bad in [False,1,0,'true',None,{},[]]:
                with self.assertRaises(tool.Stop):read({'is_end':bad})
            for bad in [dict(next_cursor='more'),dict(next_cursor=''),dict(total=1),dict(err_code=40030018),
                        dict(code=0),dict(error='private'),dict(extra=[]),dict(records=None)]:
                with self.assertRaises(tool.Stop):tool.parse_page(read(dict(is_end=True,**bad)))
            with self.assertRaises(tool.Stop):read({'code':0,'data':{'is_end':True}})
            with self.assertRaises(tool.Stop):read({'is_end':True},403)
            with self.assertRaises(tool.Stop):read({'is_end':True},200,'text/html')
        self.assertIn('is_end=true',log.getvalue())
        self.assertIn('is_end=false',log.getvalue())
        self.assertNotIn('private',log.getvalue())

    async def test_crosscheck_preserves_prior_rows(self):
        from unittest.mock import Mock,AsyncMock
        fake=Mock()
        end=tool.OmittedEnd(records=[],is_end=True)
        fake.request=AsyncMock(side_effect=[dict(records=[record()],next_cursor='opaque',is_end=False),
                                           end,end,record()])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIn('p_test',await tool.snapshot(fake))
        self.assertEqual(fake.request.await_args_list[2].kwargs['params'],dict(scope='group',limit=1,cursor='opaque'))
        fake.request=AsyncMock(side_effect=[end,dict(records=[record()],is_end=True)])
        with self.assertRaises(tool.Stop):await self.run_flow(fake)
        self.assertEqual([c.args[0] for c in fake.request.await_args_list],['GET','GET'])

    async def test_read_sync_exact_end(self):
        from unittest.mock import MagicMock
        def reply(data):
            obj=MagicMock(status=200)
            obj.getheader.return_value='application/json'
            obj.read.return_value=json.dumps(data).encode()
            return obj
        saved=record()
        saved['panel']=tool.merge({'remark':'Dot · 群聊常用指令'})[0]
        for confirm in ('','SYNC'):
            conn=MagicMock()
            conn.return_value.getresponse.side_effect=[
                reply(dict(access_token='privateValue',expires_in='7200')),
                *[reply({'is_end':True}) for _ in range(4)],
                reply(dict(panel_id='p_test')),reply(saved)]
            with patch.object(tool.http.client,'HTTPSConnection',conn),patch.object(tool,'credentials',return_value=('fake','fake')),patch.object(sys.stdin,'isatty',return_value=True),patch.object(sys,'argv',['qq_panel.py']),patch('builtins.input',side_effect=['1','',confirm]),patch.object(tool.asyncio,'sleep'),contextlib.redirect_stdout(io.StringIO()) as log:
                await tool.sync(tool.Client(tool.credentials()))
            verbs=[c.args[0] for c in conn.return_value.request.call_args_list]
            self.assertEqual(verbs,['POST','GET','GET']+(['GET','GET','POST','GET'] if confirm else []))
            self.assertIn('回读一致' if confirm else '已取消',log.getvalue())
            self.assertNotIn('privateValue',log.getvalue())
            self.assertNotIn('fakeGroup',log.getvalue())

    async def test_recovery_all_entries_get_only(self):
        from unittest.mock import MagicMock
        def reply(body):
            obj=MagicMock(status=200)
            obj.getheader.return_value='application/json'
            obj.read.return_value=json.dumps(body).encode()
            return obj
        r=record()
        r['panel']=tool.merge({'remark':'privateValue'})[0]
        d=copy.deepcopy(r)
        d['panel']['items'].reverse()
        d['panel']['version']=1
        d['extra_private']='privateValue'
        for item in d['panel']['items']:
            if not item['only_admin']:
                del item['only_admin']
            item['extra_private']='privateValue'
        for mode in ([],['--verify'],['--diagnose']):
            conn=MagicMock()
            conn.return_value.getresponse.side_effect=[
                reply(dict(access_token='privateValue',expires_in='7200')),
                reply(dict(records=[r],is_end=True)),reply(d)]
            with patch.object(tool.http.client,'HTTPSConnection',conn),patch.object(tool,'credentials',return_value=('fake','fake')),patch.object(sys.stdin,'isatty',return_value=True),patch.object(sys,'argv',['qq_panel.py',*mode]),patch('builtins.input',side_effect=['READ','1','','SYNC']),patch.object(tool.asyncio,'sleep'),patch.object(tool,'backup') as backup,patch.object(tool,'sync',side_effect=AssertionError),contextlib.redirect_stdout(io.StringIO()) as log:
                await tool.main()
            self.assertEqual(backup.call_count,int(not mode))
            self.assertEqual([c.args[0] for c in conn.return_value.request.call_args_list],['POST','GET','GET'])
            self.assertIn('20/20',log.getvalue())
            self.assertIn('8/8',log.getvalue())
            for value in ('privateValue','fakeGroup','extra_private','p_test'):
                self.assertNotIn(value,log.getvalue())

    async def test_empty_after_creation_never_recreates(self):
        from unittest.mock import AsyncMock
        for mode in ([],['--verify'],['--diagnose']):
            with patch.object(tool,'credentials',return_value=('fake','fake')),patch.object(sys.stdin,'isatty',return_value=True),patch.object(sys,'argv',['qq_panel.py',*mode]),patch('builtins.input',side_effect=['READ','SYNC']),patch.object(tool.Client,'request',new_callable=AsyncMock,return_value={'records':[],'is_end':True}) as call,patch.object(tool,'backup',side_effect=AssertionError),patch.object(tool,'sync',side_effect=AssertionError),contextlib.redirect_stdout(io.StringIO()) as log:
                await tool.main()
            self.assertEqual([c.args[0] for c in call.await_args_list],['GET'])
            self.assertIn('切勿重新创建',log.getvalue())

    def test_only_admin_must_be_explicit(self):
        for flag in (None,False):
            row=record()
            row['panel']=tool.merge({})[0]
            item=next(x for x in row['panel']['items'] if x['name']=='/主动')
            if flag is None:del item['only_admin']
            else:item['only_admin']=flag
            with contextlib.redirect_stdout(io.StringIO()) as log:
                tool.report({'p_test':row},None)
            self.assertIn('7/8',log.getvalue())
            self.assertNotIn('核验通过',log.getvalue())
            self.assertIn('/主动',log.getvalue())
        with self.assertRaises(tool.Stop):
            tool.panel_view({'items':[dict(type='command',name='/主动',only_admin='true')]})

    async def test_bad_scope_never_printed(self):
        row=record()
        row['scope']='privateValue'
        with contextlib.redirect_stdout(io.StringIO()) as log:
            with self.assertRaises(tool.Stop):
                await tool.snapshot(QQ([row]))
        self.assertNotIn('privateValue',log.getvalue())


class PanelEncoding(unittest.TestCase):
    def test_isolated_offline_redirect(self):
        import subprocess
        script = 'scripts/qq_panel.py'
        simulate = (
            "import runpy, sys; sys.stdout.reconfigure(encoding='cp1252'); "
            "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        expected = [f'{name} {desc}' for name, desc in tool.MENU.items()]
        self.assertEqual(len(expected), 20)
        for args in (['-c', simulate], [], ['-X', 'utf8']):
            with self.subTest(mode=args):
                result = subprocess.run(
                    [sys.executable, '-I', *args, script, '--offline'],
                    cwd=ROOT, capture_output=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.decode('utf-8').splitlines(), expected)
