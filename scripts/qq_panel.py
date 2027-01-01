"""QQ group panels. Read-only by default, first installation is a separate opt-in."""
import asyncio
import json
import logging
import os
import re
import secrets
import sys
import time
from pathlib import Path

import http.client
import ssl
from urllib.parse import urlencode
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dotbot import live
from dotbot.config import Config

HOST = 'api.bot.qq.com'
BASE = 'https://'+HOST
PATH = '/v2/panels'
ADMIN = {
    "/群记忆": "管理员 · 补键=值",
    "/群事件": "管理员 · 补键=值",
    "/群记忆列表": "管理员 · 可补页码",
    "/删除群记忆": "管理员 · 补记忆键",
    "/清除群上下文": "管理员 · 发送即清除",
    "/主动": "管理员 · 补开或关",
    "/主动频率": "管理员 · 补间隔秒数",
    "/每日总结": "管理员 · 补HH:MM或关",
}
MENU = {
    '/帮助': '查看命令用法',
    '/我的记忆': '群内显示个人记忆',
    '/记住': '补空格和键=值',
    '/忘记': '补空格和记忆键',
    '/待办': '补空格和事项',
    '/列表': '查看我的事项',
    '/提醒': '补空格和时间、内容',
    '/取消': '补空格和事项编号',
    '/完成': '补空格和待办编号',
    '/总结': '生成群摘要，消耗额度',
    **ADMIN,
    '/清除我的上下文': '发送即清除个人上下文',
    '/help': '帮助的英文别名',
}
HINTS = {
    100001: '申请令牌过于频繁，请稍后再试', 100007: '核实 AppID 和机器人状态',
    100016: '请在本机核实 AppID 与 AppSecret 是否配套', 10004: '机器人不存在，请核实应用',
    40030001: '参数错误', 40030006: '原面板不存在，请重新读取',
    40030008: '原链接格式不合法', 40030009: '并发冲突，稍后重新读取',
    40030011: '场景不合法', 40030012: '范围不合法',
    40030013: '数量超过平台限制', 40030015: '元素类型不合法',
    40030016: '必填字段缺失', 40030018: '当前场景不支持该操作',
    40030020: '内容安全检查未通过', 40030021: '全局面板不支持指定关联',
    401: '请在本机核对应用凭据', 403: '请检查接口资格、应用环境和 IP 白名单',
    404: '接口或面板未找到，请核对平台开放情况', 429: '请求过频，请稍后重新读取',
}


class Stop(Exception):
    pass


def require(ok, message='平台响应格式异常，已停止，请勿盲目重试。'):
    if not ok:
        raise Stop(message)


def settings():
    path = live.safe(ROOT/'config/settings.json')
    cfg = Config(**json.loads(path.read_text('utf8'), object_pairs_hook=live.unique))
    groups = sorted(set(cfg.allowed_groups))
    require(groups and all(live.identifier(g) for g in groups), '请在本机管理页核实并批准目标群。')
    return groups


def credentials():
    path = live.safe(ROOT/'.env')
    require(path.is_file(), '找不到项目根目录的 .env，请先在本机配置机器人。')
    env = dotenv_values(path, interpolate=False)
    require(env.get('QQ_API_BASE', BASE).rstrip('/') == BASE and
            env.get('DOT_CONFIG','config/settings.json') in ('config/settings.json','./config/settings.json'),
            '仅支持默认正式接口与默认设置路径，未连接平台。')
    app, key = env.get('QQ_APP_ID',''), env.get('QQ_APP_SECRET','')
    require(app and re.fullmatch('[0-9]{1,24}',app) and key and key.isascii() and
            not any(c.isspace() for c in key), '本机 QQ 凭据缺失或格式异常。')
    return app,key


# Only fixed labels and JSON types are printable. Never log server-controlled keys,
# messages, URLs, identifiers, request headers, trace IDs or response fragments.
FIELDS = ('code','err_code','retcode','error','message','msg','success','data',
          'access_token','expires_in','records','next_cursor','is_end','total',
          'panels','list','panel_id','scope','target_type','version','panel',
          'group_openids','user_openids','items','remark')


def shape(obj, depth=0):
    if type(obj) is list:
        if not obj:
            return 'array[0]'
        return 'array[+]'+(shape(obj[0],depth+1) if depth<2 else '')
    if type(obj) is not dict:
        return {str:'str',int:'int',float:'number',bool:'bool',type(None):'null'}.get(type(obj),'other')
    if depth>2:
        return 'object'
    labels=[k+'='+(str(obj[k]).lower() if k=='is_end' and type(obj[k]) is bool
                   else shape(obj[k],depth+1)) for k in FIELDS if k in obj]
    if len(labels)<len(obj):
        labels.append('其他字段已隐藏')
    return '{'+','.join(labels)+'}'


def check_status(status, obj):
    numbers=[]
    if type(obj) is dict:
        for key in ('err_code','code','retcode'):
            if key in obj:
                value=obj[key]
                require(type(value) in (int,str) and re.fullmatch(r'-?[0-9]{1,10}',str(value)),
                        'QQ 错误码类型异常，停止。')
                if int(value):
                    numbers.append(int(value))
    if status!=200 or numbers:
        code=numbers[0] if numbers else None
        hint=HINTS.get(code,HINTS.get(status,'请核实接口开放资格与平台状态'))
        raise Stop(f'QQ HTTP {status}，错误码 {code if code is not None else "未提供"}。{hint}。')
    require(type(obj) is dict,'未返回 JSON 对象，无法确认平台数据。')
    require(obj.get('success',True) is True and obj.get('error') in (None,False,''),
            '响应包含失败标志，不继续。')
    if ('message' in obj or 'msg' in obj) and not any(k in obj for k in ('code','err_code','retcode')):
        require(not (obj.get('message') or obj.get('msg')),'响应含未确认的消息，已停止。')


def normalize(status, data):
    check_status(status,data)
    if 'data' in data:
        require(set(data)<={'data','code','err_code','retcode','success','message','msg','trace_id'}
                and any(k in data for k in ('code','err_code','retcode')),
                '外层 data 缺少明确成功码或同时含其他业务字段。')
        data=data['data']
        check_status(status,data)
    return data


class OmittedEnd(dict):
    # Internal provenance: only constructed in the verified HTTP list path.
    pass


def parse_page(page):
    require(type(page) in (dict,OmittedEnd),'列表不是对象。')
    require('records' in page,'列表缺少 records，不能判定为空面板。')
    rows=page['records']
    require(type(rows) is list,'records 不是数组，未认定为空面板。')
    require(not any(k in page for k in ('panels','list','has_more','cursor','data','nextCursor','isEnd')),
            '列表含其他分页或记录字段，停止。')
    cursor=page.get('next_cursor','')
    end=page.get('is_end')
    if type(end) is int and end in (0,1):
        end=bool(end)
    if end is True and cursor is None:
        cursor=''
    require(type(cursor) is str and len(cursor)<=2048,'列表游标类型异常。')
    if 'is_end' not in page and 'next_cursor' in page:
        end=not bool(cursor)
    require(type(end) is bool and end== (not cursor),'列表分页标记缺失或矛盾，停止。')
    if not rows:
        require(set(page)<={'records','is_end','next_cursor','code','err_code','retcode',
                'message','msg','success','trace_id','total'} and
                ('total' not in page or (type(page['total']) is int and page['total']==0)),
                '空列表含未核实字段或总数冲突，停止。')
    return rows,cursor


def exchange(method,path,headers,params=None,json_body=None):
    stage=('令牌' if path=='/app/getAppAccessToken' else
           '列表' if path==PATH and method=='GET' else
           '详情' if method=='GET' else '写入')
    print(f'[诊断] {stage} · {method}',flush=True)
    try:
        return _exchange(method,path,headers,params,json_body)
    except Stop as exc:
        raise Stop(f'{stage}：{exc}') from None
    except Exception as exc:
        raise Stop(f'{stage}：连接或读取失败（{type(exc).__name__}），未显示原始错误。') from None


def _exchange(method,path,headers,params=None,json_body=None):
    # One fresh TLS connection per request. No automatic redirect or retry of PUT.
    group_list=(method=='GET' and path==PATH and params is not None and params.get('scope')=='group')
    if params:
        path+='?'+urlencode(params)
    body=None
    if json_body is not None:
        body=json.dumps(json_body,ensure_ascii=False,allow_nan=False).encode()
        headers['Content-Type']='application/json; charset=utf-8'
    conn=http.client.HTTPSConnection(HOST,timeout=15,context=ssl.create_default_context())
    try:
        conn.request(method,path,body=body,headers=headers)
        response=conn.getresponse()
        content=response.getheader('Content-Type','')
        mime=content.split(';',1)[0].lower().strip() if type(content) is str else ''
        if mime not in ('application/json','text/plain','text/html','application/octet-stream','text/json','application/problem+json'):
            mime='其他' if mime else '缺失'
        print(f'[诊断] HTTP {response.status} · Content-Type {mime}')
        raw=response.read(2097153)
        require(len(raw)<=2097152,'响应超出安全长度。')
        try:
            data=json.loads(raw,object_pairs_hook=live.unique)
        except (ValueError,RecursionError,Stop):
            print('[诊断] 空响应' if not raw.strip() else '[诊断] 非有效 JSON 或重复字段')
            check_status(response.status,None)
        print('[诊断] 结构',shape(data))
        checked=normalize(response.status,data)
        if group_list and 'records' not in checked:
            require(response.status==200 and mime=='application/json' and checked is data and
                    set(data)=={'is_end'} and data['is_end'] is True,
                    '列表缺少 records，且非严格的 JSON 终止空页，已停止。')
            return OmittedEnd(records=[],is_end=True)
        return checked
    finally:
        conn.close()


class Client:
    def __init__(self, creds, read_only=False):
        self.read_only = read_only
        self.app,self.key = creds
        self.token = None
        self.next_read = 0

    async def request(self, method, path, **kwargs):
        auth = path == '/app/getAppAccessToken'
        if self.read_only:
            require((auth and method=='POST') or (not auth and method=='GET' and
                    (path==PATH or re.fullmatch(r'/v2/panels/[A-Za-z0-9_-]+',path))),
                    '只读诊断禁止面板写入。')
        if not auth and not self.token:
            response = await self.request('POST','/app/getAppAccessToken',
                                          json={'appId': self.app,'clientSecret': self.key})
            self.token = response.get('access_token')
            require(isinstance(self.token,str) and re.fullmatch(r'[!-~]{1,8192}',self.token), '令牌：access_token 缺失或类型异常。')
        if method == 'GET':
            await asyncio.sleep(max(0,self.next_read-time.monotonic()))
            self.next_read = time.monotonic()+2.1
        headers = {} if auth else {'Authorization':'QQBot '+self.token,'X-Union-Appid':self.app}
        return await asyncio.to_thread(exchange,method,path,headers,kwargs.get('params'),kwargs.get('json'))


def panel_view(panel):
    """Compare documented semantics, preserving the raw object separately for backup."""
    require(type(panel) is dict,'详情：缺少面板对象。')
    items=panel.get('items',[])
    require(type(items) is list and len(items)<=20,'面板项目类型或数量异常。')
    result=[]
    for item in items:
        require(type(item) is dict and type(item.get('name')) is str and item['name'],
                '面板项目缺少名称或类型异常。')
        require(item.get('type') in ('command','link'),'项目类型不是已知的 command 或 link。')
        require(type(item.get('only_admin',False)) is bool,'only_admin 应为布尔值。')
        require(all(type(item.get(k,'')) is str for k in ('desc','link')),'描述或链接类型异常。')
        result.append((item['type'],item['name'],item.get('only_admin',False),
                       item.get('desc',''),item.get('link','')))
    return sorted(result)


def public_enums(row):
    scope=row.get('scope')
    target=row.get('target_type')
    print('[核验] scope='+ (scope if scope in ('group','c2c','channel','dm') else '未知或缺失'),
          'target_type='+ (target if target in ('specific','all') else '未知或缺失'))


def report(records,allowed):
    print('[核验] 已读取群面板数',len(records))
    if not records:
        print('当前列表未列出已生效面板，不能据此判断创建失败。请稍后只读核验，切勿重新创建。')
        return
    for index,d in enumerate(records.values(),1):
        panel=d['panel']
        items=panel.get('items',[])
        groups=set(d.get('group_openids',[]))
        print(f'[面板 {index}] 共 {len(items)} 项，关联群数 {len(groups)}。')
        if d['target_type']=='all':
            print('全局面板，非指定群范围。')
        elif allowed is None:
            print('未核对本机名单。')
        else:
            print(f'本机授权范围内 {len(groups & allowed)} 群，范围外 {len(groups - allowed)} 群。')
        matched=protected=omitted=0
        problems=[]
        for name in MENU:
            hits=[item for item in items if item['name']==name]
            if not hits:
                problems.append((name,'未找到完全同名指令'))
                continue
            if len(hits)!=1 or hits[0]['type']!='command':
                problems.append((name,'重名或不是指令'))
                continue
            matched+=1
            flag=hits[0].get('only_admin')
            if name in ADMIN:
                if flag is True:
                    protected+=1
                else:
                    problems.append((name,'管理员限制未返回' if flag is None else '管理员限制明确为 false'))
            elif flag is True:
                problems.append((name,'普通指令被限制为管理员'))
            elif flag is None:
                omitted+=1
        print(f'准确匹配指令 {matched}/{len(MENU)}，明确仅管理员 {protected}/{len(ADMIN)}。')
        if omitted:
            print('普通指令省略 only_admin 的数量',omitted,'，未把省略值当成明确返回。')
        for name,reason in problems:
            print(' ·',name,reason)
        if not problems:
            print('指令名称与管理员限制核验通过。仍需在 QQ 客户端检查入口。')
        else:
            print('部分项目或权限待核实。未更改任何配置，请勿重复提交。')


async def snapshot(client):
    cursor = ''
    records = {}
    visited = set()
    for _ in range(20):
        query = {'scope':'group','limit':50}
        if cursor:
            query['cursor'] = cursor
        page = await client.request('GET',PATH,params=query)
        if isinstance(page,OmittedEnd):
            print('[诊断] 仅有 is_end=true，使用不同分页大小再次核对本页。')
            verify=await client.request('GET',PATH,params=dict(query,limit=1))
            require(parse_page(verify)==([],''),'两次查询的终止空页不一致，未继续。')
            print('[诊断] 两次均为终止空页，保留前面已读取的所有记录。')
        rows,cursor = parse_page(page)
        require(not cursor or cursor not in visited,'分页游标重复，已停止。')
        visited.add(cursor)
        for r in rows:
            require(type(r) is dict,'列表记录不是对象。')
            public_enums(r)
            pid = r.get('panel_id')
            require(live.identifier(pid) and pid not in records and r.get('scope')=='group','列表记录 ID、场景异常或重复。')
            records[pid] = r
        require(len(records)<=20,'列表面板数量超限。')
        if not cursor:
            break
    else:
        raise Stop('分页未结束，已停止。')
    result = {}
    for pid,r in records.items():
        d = await client.request('GET',PATH+'/'+pid)
        public_enums(d)
        require(d.get('panel_id')==pid,'详情：返回的面板标识与查询目标不同。')
        require(d.get('scope')=='group' and d.get('target_type')==r.get('target_type') in ('all','specific'),
                '详情：场景或范围与列表不符。')
        require(type(d.get('version')) is int and d['version']>=0,'详情：版本应为非负整数。')
        if 'version' in r:
            require(type(r['version']) is int and r['version']==d['version'],'列表和详情版本不一致，请稍后只读复查。')
        view=panel_view(d.get('panel'))
        if 'panel' in r:
            require(type(r['panel']) is dict,'列表中的面板字段类型异常。')
            if 'items' in r['panel'] and panel_view(r['panel'])!=view:
                print('[核验] 列表摘要与详情项目有差异，以下仅报告详情，禁止写入。')
                require(getattr(client,'read_only',False),'列表和详情不一致，已停止。')
        require(type(d['panel'].get('remark','')) is str,'详情：备注字段类型异常。')
        ids = d.get('group_openids',[])
        require(type(ids) is list and all(live.identifier(x) for x in ids) and
                len(set(ids))==len(ids) and len(ids)<1000 and not d.get('user_openids'),'详情：关联对象列表异常或可能截断。')
        require((d['target_type']=='specific')==bool(ids),'详情：关联群与生效范围不一致。')
        result[pid] = d
    return result


def backup(records):
    folder = Path.home()/'.dot-qq-bot'/'panel-backups'
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    name = time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(4)+'.json'
    dest = live.safe(folder/name)
    data = json.dumps(records,ensure_ascii=False,indent=2,allow_nan=False).encode()
    with os.fdopen(os.open(dest,os.O_WRONLY|os.O_EXCL|os.O_CREAT|getattr(os,'O_BINARY',0),0o600),'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    require(dest.read_bytes()==data,'备份校验失败，已停止。')
    print('本机备份已验证，位于个人主目录 .dot-qq-bot/panel-backups 下：',name)


def merge(panel, compact=False):
    require(set(panel)<={'items','version','remark'},'原面板含未知字段，拒绝覆盖。')
    items = panel.get('items',[])
    require(type(items) is list and len(items)<=20 and type(panel.get('remark','')) is str)
    used = set()
    for item in items:
        require(type(item) is dict and item.get('type') in ('command','link') and
                type(item.get('name')) is str and item['name'].strip() and
                set(item)<={'type','name','desc','only_admin','link'} and
                type(item.get('only_admin',False)) is bool,'原项目无法安全保留，已停止。')
        used.add(item['name'].strip().lstrip('/').strip())
    extra = [dict(type='command',name=n,desc=desc,only_admin=n in ADMIN)
             for n,desc in MENU.items() if n[1:] not in used]
    if compact:
        extra = [x for x in extra if len(x['name'].encode('gb18030'))<=14]
    extra = extra[:20-len(items)]
    return dict(panel,items=items+extra),extra


def plan(records, groups):
    allowed = set(groups)
    covered = set()
    choices = []
    global_panel = False
    for i,(pid,r) in enumerate(records.items(),1):
        ids = set(r.get('group_openids',[]))
        global_panel |= r['target_type']=='all'
        overlap = ids & covered
        covered.update(ids)
        print(f'面板 {i} · 现有 {len(r["panel"].get("items",[]))} 项 ·',
              '全群范围' if not ids else ' '.join('#'+live.stamp(g)[:8] for g in sorted(ids & allowed)),
              f'本机名单外 {len(ids-allowed)} 群')
        require(not overlap,'多个面板关联同一群，已停止，请先核对平台配置。')
        if ids and ids<=allowed:
            choices.append((pid,sorted(ids)))
    require(not global_panel,'已有全局群面板。为避免影响其他群，本工具不修改或叠加全局面板。')
    pending = sorted(allowed-covered)
    for i in range(0,len(pending),20):
        choices.append((None,pending[i:i+20]))
    require(choices,'没有可安全修改的面板，含名单外群的原面板已跳过。')
    if not records and len(pending)>1:
        choices.extend((None,[g]) for g in pending)
    for i,(pid,ids) in enumerate(choices,1):
        print(i,'补充现有面板' if pid else '新建指定群面板',
              ' '.join('#'+live.stamp(g)[:8] for g in ids))
    raw = input('选择一组（回车退出）：').strip()
    require(raw.isascii() and raw.isdigit() and 1<=int(raw)<=len(choices),'未选择有效范围，不写入。')
    pid,ids = choices[int(raw)-1]
    if not pid:
        require(len(records)<20,'群面板已达上限。')
    original = records[pid]['panel'] if pid else {'remark':'Dot · 群聊常用指令'}
    mode = input('回车预览全量；仅当平台限制长名称时输入 SHORT 使用保守长度：').strip()
    require(mode in ('','SHORT'),'已退出。')
    panel,extra = merge(original,mode=='SHORT')
    print('保留原有项目数：',len(original.get('items',[])))
    for n in MENU:
        if any(i['name'].strip().lstrip('/').strip()==n[1:] for i in original.get('items',[])):
            print('同名已保留，功能和权限请自行核对：',n)
        elif not any(i['name']==n for i in extra):
            print('因容量或保守长度跳过，请手动输入或查看 /帮助：',n)
    print('原有项目保留，含同名或受限项目。新增内容：')
    for item in extra:
        print(item['name'],'·',item['desc'])
    if not extra:
        print('无可追加项目，不写入。')
        return None
    body = {'panel':panel}
    if not pid:
        body.update(scope='group',target_type='specific',group_openids=ids)
    return pid,ids,body


def receipt_path(app):
    folder=Path.home()/'.dot-qq-bot'/'panel-receipts'
    return folder/(live.stamp(app)+'.json')


def reserve_install(app):
    path=receipt_path(app)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    try:
        fd=os.open(live.safe(path),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        raise Stop('已有提交保护记录，不重复创建。请使用只读核验。') from None
    with os.fdopen(fd,'w',encoding='utf8') as f:
        json.dump({'state':'reserved'},f)
        f.flush()
        os.fsync(f.fileno())
    return path


async def sync(client, *, first_only=False):
    groups = settings()
    require(len({live.stamp(g)[:8] for g in groups})==len(groups),'短标识冲突，请人工核实。')
    records = await snapshot(client)
    backup(records)
    if first_only and records:
        report(records,set(groups))
        print('已存在群面板。为保护原有配置，首次安装入口已停止。')
        return
    if first_only:
        require(not receipt_path(client.app).exists(),'本机有提交记录，禁止再次创建，请只读核验。')
    print('已读取群面板数：',len(records),'。请用管理页 # 短标识核对范围。')
    for name,desc in MENU.items():
        print(name,desc)
    if not records:
        print('若曾有面板或有配置尚在审核，请直接退出，先在平台核实。')
    action = plan(records,groups)
    if not action:
        return
    pid,ids,body = action
    if first_only:
        require(pid is None and body.get('scope')=='group' and body.get('target_type')=='specific'
                and 1<=len(ids)<=20 and set(ids)<=set(groups),'目标不符合首次安装条件。')
    print('仅向所选群添加指令。管理员项由 QQ 限制点击，机器人另行校验。记忆和列表在群内可见，发送 /总结 会消耗模型额度。')
    if input('确认已获许可且无其他人在编辑？输入 SYNC 写入一次，其他输入退出：').strip()!='SYNC':
        print('已取消，未写入。')
        return
    require(await snapshot(client)==records and settings()==groups,'面板或群授权已变化，请重新预览。')
    receipt=reserve_install(client.app) if first_only else None
    accepted=False
    try:
        response = await client.request('PUT' if pid else 'POST',PATH+('/'+pid if pid else ''),json=body)
        target = pid or response.get('panel_id')
        require(live.identifier(target))
        accepted=True
        if receipt:
            live.put(receipt,dict(state='accepted',panel_id=target))
            print('腾讯已返回面板标识。正在核对详情，无需重复创建。')
        actual = await client.request('GET',PATH+'/'+target)
        public_enums(actual)
        require(actual.get('panel_id')==target and actual.get('scope')=='group' and
                actual.get('target_type')=='specific' and sorted(actual.get('group_openids',[]))==ids and
                not actual.get('user_openids') and type(actual.get('version')) is int,
                '详情标识、版本或目标范围待核实。')
        view=panel_view(actual.get('panel'))
        if first_only:
            report({target:actual},set(groups))
        require(view==panel_view(body['panel']) and
                actual['panel'].get('remark','')==body['panel'].get('remark',''),
                '项目或备注存在差异，请核对客户端。')
    except BaseException:
        print('平台已返回面板标识，详情未完全核实，禁止重复提交。' if accepted else
              '写入阶段未能确认结果。请重新只读检查，勿直接重发。')
        raise
    print('QQ 接口回读一致。请在目标群检查原生入口，未提交发布审核。')


async def main():
    args=sys.argv[1:]
    if args==['--offline']:
        for name,desc in MENU.items():
            print(name,desc)
        return
    if args==['--setup']:
        require(sys.stdin.isatty(),'首次配置仅支持交互式本机终端。')
        print('Dot 0.3.3.4 · 仅用于从未创建过群面板的应用。已有面板请退出，使用只读核验。')
        if input('确认没有既有、正在审核或结果不明的面板，输入 FIRST 查询并预览：').strip()!='FIRST':
            return
        await sync(Client(credentials()),first_only=True)
        return
    require(args in ([],['--verify'],['--diagnose']),'仅支持 --setup、READ、--verify、--diagnose 或 --offline。')
    print('Dot 0.3.3.4 · 只读核验版。禁止创建、修改或删除面板。')
    if not args:
        require(sys.stdin.isatty(),'请在本机交互终端运行。')
        if input('输入 READ 查询并在本机备份已有群面板；回车退出：').strip()!='READ':
            return
    client=Client(credentials(),read_only=True)
    records=await snapshot(client)
    receipt=receipt_path(client.app)
    if live.safe(receipt).exists():
        require(receipt.stat().st_size<=4096,'本机提交记录异常，请核对客户端。')
        meta=json.loads(receipt.read_text('utf8'),object_pairs_hook=live.unique)
        if meta.get('state')=='accepted' and live.identifier(meta.get('panel_id')):
            target=meta['panel_id']
            if target not in records:
                print('列表尚未列出本机已提交的面板，使用本机回执只读核对详情。')
                row=await client.request('GET',PATH+'/'+target)
                public_enums(row)
                ids=row.get('group_openids')
                require(row.get('panel_id')==target and row.get('scope')=='group' and
                        row.get('target_type')=='specific' and type(row.get('version')) is int
                        and type(ids) is list and 0<len(ids)<1000 and all(live.identifier(x) for x in ids)
                        and not row.get('user_openids'),'回执关联详情与目标不一致。')
                panel_view(row.get('panel'))
                records[target]=row
        else:
            print('本机曾开始提交，结果待核实，不能再次创建。')
    if not args and records:
        backup(records)
    try:
        allowed=set(settings())
    except (Stop,ValueError,OSError,TypeError,KeyError):
        allowed=None
    report(records,allowed)
    print('[诊断] 查询通过，已生效群面板数',len(records),'。本次未写入。')


if __name__=='__main__':
    # Isolated Python ignores PYTHONUTF8. Windows pipes may default to cp1252.
    sys.stdout.reconfigure(encoding='utf-8')
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(main())
    except Stop as exc:
        print(str(exc))
        sys.exit(1)
    except (Exception,KeyboardInterrupt) as exc:
        print('已停止，请检查网络、项目文件及权限。错误类型',type(exc).__name__)
        sys.exit(1)
