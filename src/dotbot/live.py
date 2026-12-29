"""Local control plane. Only QQTransport's dispatch path feeds observe()."""
import hashlib,json,logging,os,re,tempfile,time
from pathlib import Path
from contextlib import contextmanager
from zoneinfo import ZoneInfo
from .config import Config

ROOT=Path(__file__).resolve().parents[2]
CASES=ROOT/'.dot-cases.json'
log=logging.getLogger('dot')
ADD='GROUP_ADD_ROBOT'
DEL='GROUP_DEL_ROBOT'
AT='GROUP_AT_MESSAGE_CREATE'

def safe(path):
    path=path.absolute()
    if path.resolve()!=path or path.is_symlink() or (path.exists() and
            (not path.is_file() or path.stat().st_nlink!=1)):
        raise ValueError('unsafe file')
    return path

@contextmanager
def control():
    with safe(ROOT/'.dot-control.lock').open('a+b') as f:
        if os.name=='nt':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX)
        yield

def put(path,obj):
    data=json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2).encode()+b'\n'
    tmp=tempfile.NamedTemporaryFile(dir=safe(path).parent,delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name,path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)

def unique(items):
    if len(items)!=len(dict(items)):raise ValueError
    return dict(items)

def cases():
    if not safe(CASES).exists():return {}
    if CASES.stat().st_size>1048576:raise ValueError
    records=json.loads(CASES.read_text('utf8'),object_pairs_hook=unique)
    if type(records)!=dict or len(records)>100:raise ValueError
    for g,r in records.items():
        if (not identifier(g) or type(r)!=dict or set(r)!={'at','source','people'}
            or type(r['at']) not in (float,int) or r['source'] not in (AT,ADD)
            or type(r['people'])!=dict or len(r['people'])>8
            or any(not identifier(k) or v not in (AT,ADD) for k,v in r['people'].items())):
            raise ValueError
    valid={g:r for g,r in records.items() if 0<=time.time()-r['at']<86400}
    if valid!=records:put(CASES,valid)
    return valid

def stamp(record):
    return hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()

def remove(d,g):
    d['allowed_groups']=[x for x in d.get('allowed_groups',[]) if x!=g]
    d.get('group_admins',{}).pop(g,None)

def identifier(x):
    return isinstance(x,str) and bool(re.fullmatch('[A-Za-z0-9_-]{1,256}',x))

def observe(raw,path,config):
    t=raw.get('t')
    data=raw.get('d')
    if not isinstance(data,dict):return False
    g=data.get('group_openid')
    if not identifier(g):return False
    if t==DEL:
        rows=cases()
        if g in rows:
            del rows[g]
            put(CASES,rows)
        if config.allowed(g):
            d=json.loads(safe(path).read_text('utf8'),object_pairs_hook=unique)
            remove(d,g)
            Config(**d)
            put(path,d)
        return False
    if t in (ADD,AT):
        if t==AT:
            author=data.get('author')
            if not isinstance(author,dict) or author.get('bot') or not identifier(data.get('id')):return False
            member=author.get('member_openid')
            if not identifier(member):return False
        else:member=data.get('op_member_openid')
        rows=cases()
        old=rows.get(g)
        before=stamp(old)
        row=old or dict(at=time.time(),source=t,people={})
        if identifier(member) and len(row['people'])<8:
            if t==ADD or member not in row['people']:row['people'][member]=t
        if t==ADD:row['source']=t
        if before!=stamp(row):
            rows[g]=row
            put(CASES,dict(list(rows.items())[-100:]))

    return config.allowed(g) and (t==AT or (t=='GROUP_MESSAGE_CREATE' and config.platform_full_message_confirmed))

class Live:
    def __init__(self,path):
        self.path=Path(path or os.getenv('DOT_CONFIG','config/settings.json'))
        self.person=Path('personality.md')
        self.last=None
        self.failed=False
        self.blocked=set()
        self.receipts={}
        self.desk=self.path.absolute()==ROOT/'config/settings.json'
        if not self.desk:log.warning('非默认设置路径，网页群审批与发现不可用')
        self.clean=0
        self.current()

    def current(self):
        try:
            def pair():
                if safe(self.path).stat().st_size>1048576 or safe(self.person).stat().st_size>65536:raise ValueError
                return self.path.read_bytes(),self.person.read_bytes()
            raw=pair()
            if raw!=self.last:
                d=json.loads(raw[0].decode(),object_pairs_hook=unique)
                if type(d.get('proactive_probability',0)) not in (float,int):raise ValueError
                c=Config(**d)
                p=raw[1].decode('utf-8-sig')
                if not p.strip() or '\0' in p or raw!=pair():raise ValueError
                self.latest=(c,p)
                self.last=raw
                log.info('已加载新配置和性格')
            if self.failed:log.info('配置恢复正常')
            self.failed=False
        except Exception:
            if self.last is None:raise
            if not self.failed:log.error('配置或性格无效，继续使用最近有效版本，请检查两个文件')
            self.failed=True
        return self.latest

    def accept(self,raw):
        if raw.get('op')!=0 or raw.get('t') not in (AT,ADD,DEL,'GROUP_MESSAGE_CREATE'):return False
        g=raw.get('d',{})
        g=g.get('group_openid') if isinstance(g,dict) else None
        if not identifier(g):return False
        kind=raw['t']
        event_id=raw['d'].get('id') if kind==AT else raw.get('id')
        if isinstance(event_id,str) and 0<len(event_id)<=256:
            tag=hashlib.sha256(json.dumps([kind,g,event_id]).encode()).digest()
            if tag in self.receipts:return False
            self.receipts[tag]=None
            if len(self.receipts)>2048:self.receipts.pop(next(iter(self.receipts)))
        if kind==DEL:self.blocked.add(g)
        if not self.desk:
            return kind in (AT,'GROUP_MESSAGE_CREATE') and self.permitted(g)
        try:
            with control():
                c,_=self.current()
                if g in self.blocked and kind!=DEL and not c.allowed(g):
                    self.blocked.discard(g)
                result=observe(raw,self.path,c)
                if raw['t']==DEL and not self.current()[0].allowed(g):self.blocked.discard(g)
                return result and g not in self.blocked
        except Exception:
            log.error('群事件处理失败，请检查配置和候选文件权限')
            return False

    def apply(self,engine):
        if self.desk and time.monotonic()>=self.clean:
            self.clean=time.monotonic()+300
            try:
                with control():cases()
            except Exception:log.warning('无法清理过期候选')
        c,p=self.current()
        engine.c=c
        engine.zone=ZoneInfo(c.timezone)
        engine.model.personality=p
        engine.model.max_tokens=c.openai_max_output_tokens

    def permitted(self,g):
        return self.current()[0].allowed(g) and g not in self.blocked
