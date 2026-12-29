import json,os,sys,asyncio,subprocess,time,http.client,re
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from playwright.async_api import async_playwright
import tempfile, shutil, socket
# Never run the fixture against an operator's files.
root = Path(__file__).resolve().parents[1]
scratch = tempfile.TemporaryDirectory()
work = Path(scratch.name).resolve()
for folder in ('scripts','src/dotbot','tests','config'):
    (work / folder).mkdir(parents=True, exist_ok=True)
    for item in (root / folder).glob('*.py'):
        shutil.copyfile(item,work / folder / item.name)
shutil.copyfile(root / 'scripts/admin.html',work / 'scripts/admin.html')
sys.path[:0]=[str(work/'src'),str(work/'tests')]
with socket.socket() as probe:
    probe.bind(('127.0.0.1',18763))
os.chdir(work)
from dotbot import __main__ as app,live
from test_transport import FakeWS,WSSession
import aiohttp
path=Path('config/settings.json')
path.write_text('{}')
person=Path('personality.md')
person.write_text('Dot · 先说重点，再按需要举例。')
if live.CASES.exists():live.put(live.CASES,{})
calls=[]
sends=[]
gate=asyncio.Queue()
class WS(FakeWS):
 async def __anext__(self):
    d=await gate.get()
    gate.task_done()
    return SimpleNamespace(type=aiohttp.WSMsgType.TEXT,data=json.dumps(d))
ws=WS([])
class Model:
 async def reply(self,payload):
    calls.append((self.personality,self.max_tokens))
    if pause.is_set():await resume.wait()
    return '好的'
async def send(self,*args,**kw):sends.append(args)
async def emit(t,g='DEMO_GROUP_072',u='DEMO_MEMBER_01'):
 global counter
 counter+=1
 await gate.put(dict(op=0,t=t,s=counter,d=dict(group_openid=g,op_member_openid=u,author=dict(member_openid=u),id='msg'+str(counter),content='不应出现在候选中')))
 await gate.join()
 await asyncio.sleep(.04)
 if hasattr(qq,'queue') and not pause.is_set():await qq.queue.join()
def transport(session):
 global qq
 qq=cls(WSSession(ws))
 return qq
cls=app.QQTransport
counter=0
pause=asyncio.Event()
resume=asyncio.Event()
def engine(*args):
 global e
 e=eng(*args)
 return e
eng=app.Engine
def api_call(body=None):
 c=http.client.HTTPConnection('127.0.0.1',18763)
 c.request('POST' if body else 'GET','/api',json.dumps(body) if body else None,h)
 r=c.getresponse()
 return r.status,json.loads(r.read())
def save(k,v,code=200):
 s=api_call()[1]
 status,data=api_call(dict(kind=k,value=v,version=s['version']))
 assert status==code,(status,str(data)[:150])
async def test():
 global h
 task=asyncio.create_task(app.run(SimpleNamespace(dry_run=False,discover=False,config=None,backup=None,erase_group=None,export_memory=None)))
 await asyncio.sleep(.15)
 if task.done():await task
 await emit(live.ADD)
 await emit(live.ADD)
 await emit(live.AT,u='DEMO_MEMBER_02')
 await emit(live.AT,'DEMO_GROUP_084')
 await emit(live.ADD,'DELETE_ME')
 await emit(live.DEL,'DELETE_ME')
 assert not calls and not sends and not qq.queue.qsize()
 assert '不应' not in live.CASES.read_text() and len(live.cases())==2
 c=http.client.HTTPConnection('127.0.0.1',18763)
 c.request('GET','/')
 token=re.search(b"X-Token':'(.*?)'",c.getresponse().read())[1].decode()
 h={'Origin':'http://127.0.0.1:18763','X-Token':token,'Content-Type':'application/json'}
 g='DEMO_GROUP_072'
 req=dict(action='approve',group=g,admins=['DEMO_MEMBER_02'],consent=True,verified=False,stamp=api_call()[1]['cases'][g]['stamp'])
 save('group',req,400)
 save('group',dict(req,verified=True,admins=['foreign']),400)
 save('group',dict(req,verified=True,consent=False),400)
 save('group',dict(req,verified=True,stamp='bad'),400)
 async with async_playwright() as pw:
    browser=await pw.chromium.launch(executable_path=browser_path)
    p=await browser.new_page(viewport={'width':1330,'height':970})
    p.set_default_timeout(4000)
    p.on('dialog',lambda d:d.accept())
    await p.goto(h['Origin'])
    await p.wait_for_selector('.new')
    await p.screenshot(path='desktop.png')
    await p.set_viewport_size({'width':375,'height':812})
    assert await p.evaluate('document.documentElement.scrollWidth')==375
    await p.screenshot(path='mobile.png')
    await p.set_viewport_size({'width':1330,'height':970})
    card=p.locator('.case').filter(has_text=g)
    await card.locator('input').nth(1).check()
    await card.get_by_text('批准授权').click()
    await card.get_by_text('撤销授权').wait_for()
    assert api_call()[1]['admins'][g]==['DEMO_MEMBER_02']
    await emit(live.AT)
    assert len(calls)==len(sends)==1
    await emit('GROUP_MESSAGE_CREATE')
    assert len(calls)==1 and len(sends)==1
    await p.fill('#persona','新版Dot')
    await p.click('#write')
    await p.wait_for_selector('text=已保存')
    await p.fill('#openai_max_output_tokens','999')
    await p.select_option('#timezone','UTC')
    await p.fill('#min_member_interval_sec','1')
    await p.fill('#min_group_interval_sec','1')
    await p.click('#apply')
    await p.locator("#preview").filter(has_text="999").wait_for()
    await e.scheduler_tick()
    assert e.zone.key=='UTC' and e.model.max_tokens==999
    await asyncio.sleep(1.1)
    await emit(live.AT)
    assert calls[-1]==('新版Dot',999)
    save('undo',None)
    await e.scheduler_tick()
    assert e.model.max_tokens==700 and e.zone.key=='Asia/Shanghai'
    save('persona','试验')
    await e.scheduler_tick()
    assert e.model.personality=='试验'
    save('undo',None)
    await e.scheduler_tick()
    assert e.model.personality=='新版Dot'
    save('settings',dict(min_member_interval_sec=1,min_group_interval_sec=1))
    await e.scheduler_tick()
    good=path.read_bytes()
    path.write_text('{"bad":')
    await asyncio.sleep(1.1)
    await emit(live.AT)
    assert len(calls)==3 and calls[-1]==('新版Dot',700) and e.live.failed
    path.write_bytes(good)
    await p.reload()
    await asyncio.sleep(1.1)
    pause.set()
    await emit(live.AT)
    assert len(calls)==4
    await card.get_by_text('撤销授权').click()
    await card.wait_for(state='detached')
    resume.set()
    pause.clear()
    await qq.queue.join()
    await emit(live.AT)
    assert len(calls)==4 and len(sends)==3
    await p.click('#reload')
    await card.get_by_text('拒绝').click()
    await card.wait_for(state='detached')
    second=p.locator('.case').filter(has_text='DEMO_GROUP_084')
    await second.get_by_text('批准授权').click()
    await second.get_by_text('撤销授权').wait_for()
    assert api_call()[1]['admins']['DEMO_GROUP_084']==[]
    await emit(live.DEL,'DEMO_GROUP_084')
    assert not api_call()[1]['groups']
    assert len([x for x in ws.sent if x['op']==2])==1
    await browser.close()
 task.cancel()
 await asyncio.gather(task,return_exceptions=True)
 print('LIVE + UI OK')
browser_path=os.getenv("DOT_TEST_CHROMIUM")
proc=subprocess.Popen([sys.executable,'-I','scripts/admin.py','--no-browser'],stdout=subprocess.PIPE)
try:
 assert proc.stdout.readline()
 with patch.dict(os.environ,{'QQ_APP_ID':'fake-app','QQ_APP_SECRET':'fake-secret','DOT_DB':':memory:'},clear=True),patch.object(app,'load_dotenv'),patch.object(app,'create_model',return_value=Model()),patch.object(cls,'send',send),patch.object(app,'QQTransport',transport),patch.object(app,'Engine',engine):
    asyncio.run(asyncio.wait_for(test(),25))
finally:
 proc.terminate();proc.wait()
 os.chdir(root)
 scratch.cleanup()
