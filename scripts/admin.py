"""Local v0.2 editor. No bot bootstrap or dotenv."""
import json, os, sys, tempfile, secrets, hashlib, webbrowser, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import available_timezones

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dotbot.config import Config
from dotbot import live,usage
import unicodedata
import http.client,hmac,time

FILES = {'settings': ROOT/'config/settings.json', 'persona': ROOT/'personality.md'}
BACK = ROOT/'.dot-admin-undo.json'
LIMIT = 65536
FIELDS = {
    'max_context_messages': ('短期记忆 · 条',1,100),
    'max_context_days': ('短期记忆 · 天',1,30),
    'max_member_memory': ('每人记忆 · 条',1,150),
    'max_group_memory': ('每群公共记忆 · 条',1,500),
    'min_member_interval_sec': ('同一成员间隔 · 秒',1,3600),
    'min_group_interval_sec': ('同一群间隔 · 秒',1,3600),
    'max_group_replies_hour': ('每群每小时回复 · 次',1,300),
    'max_model_calls_per_group_day': ('每群每日调用 · 次',1,500),
    'max_model_calls_day': ('全部群每日调用 · 次',1,1000),
    'proactive_probability': ('主动概率 · 0.04 即 4%',0,1),
    'proactive_min_interval_sec': ('主动间隔 · 秒',60,86400),
    'max_input_chars': ('输入 · 字符',100,10000),
    'max_output_chars': ('回复 · 字符',100,1800),
    'openai_max_output_tokens': ('OpenAI 输出 · token',100,2000)
}
FLAGS = dict(platform_full_message_confirmed='全量消息确认',platform_proactive_confirmed='主动发送确认',
             capture_group_context='群上下文采集',default_proactive='默认主动发言')
ZONES = sorted(available_timezones())
LOCK = threading.Lock()
SECRET = secrets.token_bytes(32)

class Problem(Exception):
    pass

def check(ok, msg='请求格式错误'):
    if not ok:
        raise Problem(msg)

def unique(pairs):
    d = dict(pairs)
    check(len(d)==len(pairs),'JSON 含重复键')
    return d

def parse(s):
    return json.loads(s,object_pairs_hook=unique)

def encode(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()

def read(path, cap):
    for p in (path.parent,path):
        check(not p.is_symlink() and p.resolve()==p,'不支持链接或重定向路径')
    check(path.is_file() and path.stat().st_nlink==1,'请检查文件是否存在或含硬链接')
    with path.open('rb') as f:
        data=f.read(cap+1)
    check(len(data)<=cap,'文件过大，性格限 64 KiB，设置限 1 MiB')
    return data

def snapshot():
    return {k:read(p,LIMIT if k=='persona' else 1048576) for k,p in FILES.items()}

def version(raw):
    return hashlib.sha256(b''.join(hashlib.sha256(v).digest() for v in raw.values())).hexdigest()

def config(d):
    check(type(d)==dict and d.get('timezone','Asia/Shanghai') in ZONES,'请检查时区及原项目 tzdata')
    for key,(label,lo,hi) in FIELDS.items():
        if key in d:
            v=d[key]
            check((type(v)==int or (key=='proactive_probability' and type(v)==float)) and lo<=v<=hi,
                  f'{label} 应在 {lo} 至 {hi} 之间，请检查数值类型')
    return Config(**d)

def validate(raw):
    c=config(parse(raw['settings'].decode()))
    p=raw['persona'].decode('utf-8-sig')
    check(p.strip() and '\0' not in p,'性格文件无效，运行中的机器人沿用最近有效版本')
    return c,p

def atomic(path,data):
    f=tempfile.NamedTemporaryFile(dir=path.parent,delete=False)
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name,path)
    finally:
        Path(f.name).unlink(missing_ok=True)

def previous(raw):
    if not BACK.exists():
        return None
    b=parse(read(BACK,3000000).decode())
    if b['after']!=version(raw):
        return None
    k=b['kind']
    check(k in FILES)
    old=bytes.fromhex(b['old'])
    check(len(old)<=(LIMIT if k=='persona' else 1048576))
    restored={**raw,k:old}
    check(version(restored)==b['before'],'备份校验失败')
    validate(restored)
    if k=='settings':
        def fixed(data):
            return {a:v for a,v in parse(data.decode()).items() if a not in FIELDS and a!='timezone'}
        check(fixed(old)==fixed(raw[k]),'备份涉及受保护字段')
    return k,old

def state(raw):
    c,p=validate(raw)
    last=previous(raw)
    rows=live.cases()
    return dict(groups=c.allowed_groups,admins=c.group_admins,
                cases={g:{**r,'stamp':live.stamp(r)} for g,r in rows.items()},version=version(raw),persona=p,fields=FIELDS,zones=ZONES,
                values={k:getattr(c,k) for k in [*FIELDS,'timezone']},
                flags={label:getattr(c,k) for k,label in FLAGS.items()},undo=last and last[0])

def change(req):
    check(type(req)==dict and set(req)=={'kind','version','value'})
    raw=snapshot()
    check(req['version']==version(raw),'文件已变化，请复制草稿后刷新页面')
    c,p=validate(raw)
    k,v=req['kind'],req['value']
    if k=='group':
        check(type(v)==dict and set(v)=={'group','action','admins','consent','verified','stamp'})
        g,a,ids=v['group'],v['action'],v['admins']
        check(type(g)==str and type(ids)==list and all(type(x)==str for x in ids))
        rows=live.cases()
        row=rows.get(g)
        check(v['stamp']==(live.stamp(row) if row else None),'候选已变化，请刷新群列表')
        check(type(v['verified'])==bool and v['consent'] is True,'请先确认授权操作')
        d=parse(raw['settings'].decode())
        if a=='reject':
            check(row and not ids)
            del rows[g]
            live.put(live.CASES,rows)
            return state(raw)
        if a=='revoke':
            check(c.allowed(g) and not ids)
            live.remove(d,g)
        else:
            check((a=='approve' and row and not c.allowed(g)) or (a=='admins' and c.allowed(g)))
            existing=c.group_admins.get(g,[])
            check(not ids or v['verified'],'请先核实管理员身份')
            check(len(set(ids))==len(ids) and set(ids)<=set(existing)|set((row or {}).get('people',{})),'管理员须从本群候选中选择')
            if a=='approve':d.setdefault('allowed_groups',[]).append(g)
            d.setdefault('group_admins',{})[g]=ids
        config(d)
        new=encode(d)
        check(len(new)<=1048576 and snapshot()==raw,'设置过大或已变化')
        if BACK.exists() or BACK.is_symlink():
            read(BACK,3000000)
            atomic(BACK,encode({'after':None}))
        check(snapshot()==raw,'文件已变化，请刷新')
        atomic(FILES['settings'],new)
        if g in rows:
            del rows[g]
            live.put(live.CASES,rows)
        return state(snapshot())
    if k=='undo':
        last=previous(raw)
        check(last and v is None,'没有匹配当前版本的备份')
        k,new=last
    elif k=='persona':
        check(type(v)==str and v.strip() and '\0' not in v,'性格不能为空或含空字符')
        new=v.encode()
        check(len(new)<=LIMIT,'性格超过 64 KiB')
    else:
        check(k=='settings' and type(v)==dict and set(v)<=set(FIELDS)|{'timezone'})
        d=parse(raw[k].decode())
        d.update(v)
        config(d)
        new=encode(d)
        check(len(new)<=1048576,'设置超过 1 MiB')
    check(new!=raw[k],'没有变更')
    updated={**raw,k:new}
    validate(updated)
    if BACK.is_symlink() or BACK.exists():
        read(BACK,3000000)
    atomic(BACK,encode(dict(kind=k,old=raw[k].hex(),before=version(raw),after=version(updated))))
    check(snapshot()==raw,'文件已变化，请刷新')
    atomic(FILES[k],new)
    return state(snapshot())

def alias_name(value):
    check(type(value) is str and len(value)<=128, '备注过长')
    check(not any(unicodedata.category(ch) in ('Cc','Cs','Zl','Zp') or
                  (unicodedata.category(ch)=='Cf' and ord(ch)!=0x200d)
                  for ch in value), '请勿输入换行或控制字符')
    value=value.strip()
    check(len(value)<=32, '备注最多 32 个字符，组合表情可能占多个字符')
    return value if value.strip(chr(0x200d)).strip() else ''


def alias_api(req=None, *, write=False):
    # The caller holds both the process lock and the cross-process control lock.
    path=ROOT/'.dot-group-aliases.json'
    if path.is_symlink() or path.exists():
        names=parse(read(path,1048576).decode('utf8'))
    else:
        names={}
    check(type(names) is dict and all(live.identifier(g) and alias_name(v)==v and v
          for g,v in names.items()),'本机备注文件格式错误')
    cfg=config(parse(read(FILES['settings'],1048576).decode()))
    active=set(cfg.allowed_groups)
    if write:
        check(type(req) is dict and set(req)=={'group','name','version'})
        group=req['group']
        check(live.identifier(group),'群标识无效')
        name=alias_name(req['name'])
        check(group in active or (not name and group in names),'只能为已授权群设置备注')
        check(req['version']==live.stamp(names),'备注已在其他页面修改，请取消并刷新群列表')
        if name:
            names[group]=name
        else:
            names.pop(group,None)
        data=encode(names)
        check(len(data)<=1048576,'备注文件过大')
        atomic(path,data)
    return dict(names=names,version=live.stamp(names),
                tags={g:live.stamp(g)[:8] for g in active.union(names)},
                inactive=sorted(set(names)-active))


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass

    def reply(self,status,data,html=False):
        body=data if html else encode(data)
        self.send_response(status)
        self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'nonce-"+self.nonce+"'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def handle_api(self):
        self.nonce=secrets.token_hex(24)
        h=self.headers
        host='127.0.0.1:'+str(self.server.server_port)
        post=self.command=='POST'
        if (self.client_address[0]!='127.0.0.1' or h.get_all('Host')!=[host]
            or h.get_all('Origin',[] ) not in ([['http://'+host]] if post else [[],['http://'+host]])
            or h.get('Sec-Fetch-Site','none') not in ('none','same-origin')
            or self.requestline.split()[1]!=self.path):
            return self.reply(403,'仅限本机同源访问')
        if not post and self.path=='/':
            token=self.nonce+hashlib.blake2s(self.nonce.encode(),key=SECRET).hexdigest()
            page=Path(__file__).with_name('admin.html').read_bytes()
            return self.reply(200,page.replace(b'NONCE_HERE',self.nonce.encode()).replace(b'TOKEN_HERE',token.encode()),True)
        if not post and self.path=='/dot-instance' and hasattr(self.server,'identity'):
            challenge=h.get('X-Dot-Check','')
            if len(challenge)==48 and challenge.isascii():
                return self.reply(200,hmac.digest(self.server.identity,challenge.encode(),'sha256').hex())
        if self.path not in ('/api','/usage','/aliases'):
            return self.reply(404,'无此页面')
        t=h.get('X-Token','')
        if len(t)!=112 or not t.isascii() or not secrets.compare_digest(t[48:],hashlib.blake2s(t[:48].encode(),key=SECRET).hexdigest()):
            return self.reply(403,'会话无效，请刷新')
        try:
            if post:
                check(h.get_all('Content-Type')==['application/json'] and not h.get_all('Transfer-Encoding'))
                check(len(h.get_all('Content-Length',[]))==1)
                n=int(h['Content-Length'])
                check(0<n<=450000,'请求大小异常')
                body=self.rfile.read(n)
                check(len(body)==n)
                req=parse(body.decode())
            if self.path=='/aliases':
                with LOCK,live.control():
                    result=alias_api(req if post else None,write=post)
            elif self.path=='/usage':
                if post:
                    with LOCK,live.control():
                        error=usage.update(ROOT,req)
                        check(not error,error)
                cfg=config(parse(read(FILES['settings'],1048576).decode()))
                result=usage.dashboard(ROOT,cfg)
            else:
                with LOCK,live.control():
                    result=change(req) if post else state(snapshot())
        except Problem as e:
            return self.reply(400,str(e))
        except Exception:
            return self.reply(400,'请检查项目目录、写入权限、UTF-8 编码、配置格式与备份完整性。刷新核对磁盘状态。')
        self.reply(200,result)

    do_GET=do_POST=handle_api

from http.server import ThreadingHTTPServer
class Local(ThreadingHTTPServer):
    allow_reuse_address=os.name!='nt'
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(6)
        return sock,addr
    def handle_error(self,*args): pass

def same_instance(port):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=1)
    try:
        key=read(ROOT/'.dot-admin-instance',32)
        if len(key)!=32:return False
        challenge=secrets.token_hex(24)
        conn.request('GET','/dot-instance',headers={'X-Dot-Check':challenge})
        response=conn.getresponse()
        return response.status==200 and hmac.compare_digest(
            json.loads(response.read(128)),hmac.digest(key,challenge.encode(),'sha256').hex())
    except Exception:
        return False
    finally:
        conn.close()


def launch(port=18763):
    url=f'http://127.0.0.1:{port}/'
    browser='--no-browser' not in sys.argv
    try:
        server=Local(('127.0.0.1',port),Handler)
    except OSError:
        for _ in range(3):
            if same_instance(port):
                print('Dot 控制台已在运行',url,flush=True)
                if browser:webbrowser.open(url)
                return 0
            time.sleep(.15)
        print(f'无法使用端口 {port}。可能是其他程序、不同项目或旧版后台，请手动检查。未关闭任何进程。')
        return 1
    with server:
        server.identity=secrets.token_bytes(32)
        atomic(ROOT/'.dot-admin-instance',server.identity)
        print(url,' Ctrl+C 关闭管理后台',flush=True)
        if browser:
            threading.Timer(.4,webbrowser.open,args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__=='__main__':
    raise SystemExit(launch())
