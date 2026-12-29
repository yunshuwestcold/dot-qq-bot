"""Read only the daily counters. The web process never opens mail credentials."""
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo
from . import live

DEFAULT = dict(enabled=False, group=10, total=20)
RESULTS = {'pending':'发送中或结果未知', 'sent':'SMTP 已接收', 'failed':'发送失败或结果未知'}
DB = 'memory/dot.sqlite3'


def load(path, default):
    if not live.safe(path).exists():
        return default
    if path.stat().st_size > 4000000:
        raise ValueError
    return json.loads(path.read_text('utf8'), object_pairs_hook=live.unique)


def options(data):
    if (type(data) is not dict or data.keys()!=DEFAULT.keys() or type(data['enabled']) is not bool
            or any(type(data[k]) is not int or not 0<=data[k]<=limit for k,limit in [('group',500),('total',1000)])):
        raise ValueError
    return data


def preferences(root):
    return options(load(root/'.dot-alerts.json', DEFAULT.copy()))


def configured(root):
    marker = load(root/'.dot-mail-ready.json', {})
    return marker.get('project') == project(root) and marker.get('ready') is True


def project(root):
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:24]


def update(root, req):
    if type(req)!=dict or set(req)!={'version','options'}:
        raise ValueError
    new = options(req['options'])
    if req['version']!=live.stamp(preferences(root)):
        return '预警设置已变化，请刷新后重试'
    if new['enabled'] and not configured(root):
        return '请先在本机运行 mail-setup.bat 配置邮箱'
    live.put(root/'.dot-alerts.json', new)


def read_counts(db, day):
    if not live.safe(db).is_file():
        raise FileNotFoundError
    with closing(sqlite3.connect(db.absolute().as_uri()+'?mode=ro', uri=True, timeout=.25)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('PRAGMA trusted_schema=OFF')
        # Reject views and any implicit reads of other tables.
        def allow(op, table, field, schema, source):
            if op==sqlite3.SQLITE_SELECT or (op==sqlite3.SQLITE_READ and
                    table=='model_calls' and field in ('g','day','n') and not source):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY
        conn.set_authorizer(allow)
        rows = conn.execute('SELECT g,n FROM model_calls WHERE day=? AND n>0 ORDER BY n DESC,g',(day,)).fetchall()
    if any(type(n)!=int or type(g)!=str or not 0<len(g)<=256 for g,n in rows):
        raise ValueError
    return rows


def stats(root, c, opts, now=None, db=None):
    zone = ZoneInfo(c.timezone)
    day = (now or datetime.now(zone)).astimezone(zone).date().isoformat()
    rows = read_counts(db or root/DB, day)
    def item(n, limit, threshold):
        left = max(0,limit-n)
        return dict(used=n,limit=limit,left=left,pct=round(n*100/limit,1),low=n>0 and left<=threshold)
    return dict(day=day,zone=c.timezone,
                total=item(sum(n for _,n in rows),c.max_model_calls_day,opts['total']),
                groups=[dict(group=g,tag=live.stamp(g)[:8],active=c.allowed(g),**item(n,c.max_model_calls_per_group_day,opts['group']))
                        for g,n in rows])


def dashboard(root,c):
    opts = preferences(root)
    result = dict(options=opts,version=live.stamp(opts),configured=configured(root),
                  zone=c.timezone,last='暂无发送记录')
    try:
        record = load(root/'.dot-mail-history.json',{})
        if record:
            when = datetime.fromtimestamp(record['time'], ZoneInfo(c.timezone))
            result['last'] = when.strftime('%Y-%m-%d %H:%M')+' · '+RESULTS[record['status']]
        if load(root/'.dot-meter-mode.json',{}).get('custom'):
            result['error']='检测到非默认数据库或设置路径，本页暂停显示，避免误报。'
        else:
            result.update(stats(root,c,opts))
    except FileNotFoundError:
        result['error']='尚未找到计数库。请先正常启动机器人。'
    except sqlite3.OperationalError:
        result['error']='计数库繁忙或尚未初始化，稍后自动重试。'
    except Exception:
        result['error']='统计或预警记录异常，请检查本机文件。'
    return result
