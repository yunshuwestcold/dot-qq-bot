from __future__ import annotations
import asyncio, logging, random, time, re
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from .security import clean,sensitive,output_text

log=logging.getLogger(__name__)

class BudgetExhausted(RuntimeError):
    pass

LIMIT_MESSAGE="今天的本群或全局模型调用次数已达本地上限，请在配置时区的次日再试。"

class Engine:
    live=None
    def __init__(self,config,store,model,transport,clock=time.time,rng=random.random):
        self.c=config; self.s=store; self.model=model; self.transport=transport
        self.clock=clock; self.rng=rng
        self.lock=asyncio.Lock()
        self.zone=ZoneInfo(config.timezone)
        self.s.recover()
    def proactive(self,g):
        return self.c.platform_proactive_confirmed and self.s.settings(g,"proactive",self.c.default_proactive)
    async def emit(self,g,u,text,*,reply_to=None,active=False):
        if self.live and not self.live.permitted(g):return False
        if active and not self.proactive(g):return False
        if not self.s.permitted(g,u,self.c,active):return False
        # Reserve before network call so abuse, failed delivery and restarts cannot bypass rate limits.
        self.s.record_sent(g,u,active)
        text=output_text(text,self.c.max_output_chars)
        if not text:return False
        try:
            await self.transport.send(g,text,reply_to=reply_to)
            self.s.audit(g,u,"send","ok")
            return True
        except Exception:
            log.warning("QQ send failed; message not retried")
            self.s.audit(g,u,"send","failed_or_uncertain")
            return False
    async def on_event(self,e):
        g,u=e.group,e.user
        async with self.lock:
            if self.live:self.live.apply(self)
            if not self.c.allowed(g) or (self.live and not self.live.permitted(g)):return
            if e.timestamp is not None and self.clock()-e.timestamp>240:return
            if not e.mentioned and not self.c.platform_full_message_confirmed:return
            if self.s.seen(g,e.id):return
            self.s.prune(self.c.max_context_days)
            body=clean(e.text,self.c.max_input_chars)
            if not body:return
            # Command processing is not subject to model decisions. Commands never enter model context.
            if e.mentioned and body.startswith("/"):
                if not self.s.permitted(g,u,self.c):return
                if sensitive(e.text):
                    return await self.emit(g,u,"不能通过群聊记录或处理凭据、身份证等敏感信息。",reply_to=e.id)
                if body=="/总结":
                    try: reply=await self.model_reply(g,self.payload(g,"_summary","总结本群当前授权保留的近期公开讨论及待办线索；不编造内容。"))
                    except BudgetExhausted:reply=LIMIT_MESSAGE
                    except Exception:reply="暂时无法生成摘要。"
                else: reply=self.command(g,u,body)
                return await self.emit(g,u,reply,reply_to=e.id)
            if e.mentioned or self.c.capture_group_context:
                self.s.add_history(g,u,"user",body)
            if e.mentioned:
                if not self.s.permitted(g,u,self.c):return
                try: answer=await self.model_reply(g,self.payload(g,u,body))
                except BudgetExhausted:
                    return await self.emit(g,u,LIMIT_MESSAGE,reply_to=e.id)
                except Exception:
                    return await self.emit(g,u,"模型服务请求未完成，请稍后再试或联系管理员检查服务配置。",reply_to=e.id)
                if await self.emit(g,u,answer,reply_to=e.id):
                    self.s.add_history(g,u,"assistant",output_text(answer,self.c.max_output_chars))
            elif self.proactive(g) and self.c.platform_full_message_confirmed and self.c.capture_group_context:
                # Quiet default. Only question-like messages may be opted in.
                if not re.search(r"[？?]|怎么|为什么|求助|谁知道|能否",body):return
                if self.rng()>=self.c.proactive_probability or not self.s.permitted(g,u,self.c,True):return
                try: answer=await self.model_reply(g,self.payload(g,u,body,mode="主动参与，仅在确实有帮助时回答"))
                except Exception:return
                if await self.emit(g,u,answer,active=True):
                    self.s.add_history(g,u,"assistant",output_text(answer,self.c.max_output_chars))
    async def model_reply(self,g,payload):
        if self.live and not self.live.permitted(g):raise PermissionError
        day=datetime.fromtimestamp(self.clock(),self.zone).date().isoformat()
        if not self.s.model_reserve(g,day,self.c.max_model_calls_per_group_day,self.c.max_model_calls_day):
            self.s.audit(g,"_quota","model","budget_exhausted")
            raise BudgetExhausted
        return await self.model.reply(payload)
    def payload(self,g,u,question,mode="direct"):
        # No raw OpenIDs in model prompt; consistent labels within the bounded context only.
        since=None
        if mode=="daily":since=datetime.fromtimestamp(self.clock(),self.zone).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
        rows=self.s.history(g,self.c.max_context_messages,self.c.max_context_days,since)
        labels={u:"当前提问的成员"};history=[];budget=10000
        for r in reversed(rows):
            if budget<=0:break
            labels.setdefault(r["u"],f"成员{len(labels)+1}")
            r["u"]=labels[r["u"]]
            r["body"]=r["body"][:min(1500,budget)]
            budget-=len(r["body"])+60
            history.append(r)
        history.reverse()
        mem=[];budget=6000
        for r in self.s.memories(g,"" if u in {"_daily","_summary"} else u):
            if budget<=0:break
            v=r["v"][:min(600,budget)]
            mem.append({"scope":"自己明确保存" if r["owner"] else "群公共","kind":r["kind"],"key":r["k"],"value":v})
            budget-=len(v)+len(r["k"])+80
        return {"mode":mode,"question":question,"sender":"当前提问的成员","history":history,"explicit_memories":mem}
    def command(self,g,u,body):
        p=body.split(maxsplit=1); cmd=p[0]; arg=p[1].strip() if len(p)>1 else ""
        admin=self.c.admin(g,u)
        def audit(out):self.s.audit(g,u,cmd,out)
        def denied(): audit("denied"); return "只有预先配置授权的本群管理员才能执行此命令。"
        if cmd in {"/help","/帮助"}:
            return "命令：/记住 键=值（群内可用个人偏好）、/忘记 键、/我的记忆 [页码]、/清除我的上下文、/待办 内容、/完成 编号、/提醒 HH:MM 内容（当天或次日）、/列表、/取消 编号、/总结。管理员：/群记忆 键=值、/群事件 键=值、/删除群记忆 键、/群记忆列表 [页码]、/清除群上下文、/主动 开|关、/主动频率 秒数、/每日总结 HH:MM|关。"
        if cmd in {"/记住","/群记忆","/群事件"}:
            if cmd!="/记住" and not admin:return denied()
            if "=" not in arg or sensitive(arg):return "格式：键=值。请勿记录敏感个人信息或凭据。"
            k,v=(a.strip() for a in arg.split("=",1))
            if not k or not v or len(k)>60 or len(v)>600:return "记忆键最多60字、内容最多600字。"
            owner=u if cmd=="/记住" else ""
            kind="preference" if owner else ("event" if cmd=="/群事件" else "public")
            ok=self.s.remember(g,owner,kind,k,v,self.c.max_member_memory if owner else self.c.max_group_memory)
            audit("saved" if ok else "quota")
            return "已保存（同键更新）。请注意：这些内容仅在当前群使用，可能出现在群内回复。" if ok else "记忆条数已达上限，请先删除不再需要的记录。"
        if cmd in {"/忘记","/删除群记忆"}:
            if cmd=="/删除群记忆" and not admin:return denied()
            n=self.s.forget(g,u if cmd=="/忘记" else "",arg);audit("ok")
            return f"已删除 {n} 条匹配记忆。"
        if cmd in {"/我的记忆","/群记忆列表"}:
            if cmd=="/群记忆列表" and not admin:return denied()
            try: page=int(arg or "1")
            except ValueError:return "请输入正整数页码。"
            if page<1:return "请输入正整数页码。"
            rows=self.s.own_memories(g,u if cmd=="/我的记忆" else "")
            if not rows:return "没有已保存记忆。"
            # One record per page preserves all 600 chars; displays in public group by explicit command.
            if page>len(rows):return f"总共 {len(rows)} 页。"
            r=rows[page-1]
            return f"群内记忆 {page}/{len(rows)}：{r['k']} = {r['v']}（{r['kind']}）"
        if cmd in {"/清除我的上下文","/清除群上下文"}:
            if cmd=="/清除群上下文" and not admin:return denied()
            self.s.delete_history(g,u,cmd=="/清除群上下文"); audit("ok")
            return "已清除范围内的近期上下文（不删除明确保存的记忆）。"
        if cmd=="/待办":
            if not arg:return "格式：/待办 事项"
            if len(arg)>500:return "事项最多500字。"
            i=self.s.add_action(g,u,"task",arg);audit("ok");return f"已记录待办 #{i}。"
        if cmd=="/提醒":
            m=re.match(r"^(\d{1,2}:\d{2})\s+(.+)$",arg)
            if not m:return "格式：/提醒 HH:MM 内容，例如 /提醒 19:00 复习。"
            try:
                dt=datetime.strptime(m.group(1),"%H:%M");now=datetime.now(self.zone)
                when=now.replace(hour=dt.hour,minute=dt.minute,second=0,microsecond=0)
                if when<=now:when+=timedelta(days=1)
            except ValueError:return "时间格式无效。"
            if len(m.group(2))>500:return "提醒最多500字。"
            i=self.s.add_action(g,u,"reminder",m.group(2),when.timestamp());audit("ok")
            caveat="" if self.proactive(g) else "；本群主动发言尚未启用，到时请用 /列表 查看，不能保证自动发出。"
            return f"已记录提醒 #{i}，{when:%Y-%m-%d %H:%M}{caveat}"
        if cmd in {"/完成","/取消"}:
            try:i=int(arg)
            except ValueError:return "请输入事项编号。"
            n=self.s.done(g,u,i) if cmd=="/完成" else self.s.cancel(g,u,i);audit("ok")
            return "已处理。" if n else "没有可处理的自己的事项。"
        if cmd=="/列表":
            rows=self.s.actions(g,u)
            lines=[f"#{r['id']} {r['body'][:70]} [{r['status']}]" + (datetime.fromtimestamp(r["due"],self.zone).strftime(" %m-%d %H:%M") if r["due"] else "") for r in rows[:12]]
            return "\n".join(lines) or "没有自己的待办或提醒。"
        if cmd=="/总结":
            # This command is async via handler special-case below.
            return "近期记录可用于总结，请 @dot 说“总结近期学习讨论”。"
        if cmd=="/主动":
            if not admin:return denied()
            if arg not in {"开","关"}:return "格式：/主动 开 或 /主动 关"
            if arg=="开" and not self.c.platform_proactive_confirmed:return "尚未由部署者确认 QQ 平台允许主动消息，禁止开启。"
            self.s.set(g,"proactive",arg=="开");audit("ok");return f"主动发送已{'启用' if arg=='开' else '关闭'}。"
        if cmd=="/主动频率":
            if not admin:return denied()
            try:n=int(arg)
            except ValueError:return "请输入主动发言最小间隔（秒）。"
            if n<self.c.proactive_min_interval_sec or n>86400:return f"间隔须在 {self.c.proactive_min_interval_sec}–86400 秒之间。"
            self.s.set(g,"proactive_interval",n);audit("ok");return f"主动发言间隔设为 {n} 秒。"
        if cmd=="/每日总结":
            if not admin:return denied()
            if arg=="关":self.s.set(g,"daily",None);audit("ok");return "每日总结已关闭。"
            if not self.proactive(g) or not self.c.capture_group_context:return "请先确认主动通知能力并由部署者启用群公共上下文采集。"
            try: dt=datetime.strptime(arg,"%H:%M")
            except ValueError:return "格式：/每日总结 HH:MM 或 /每日总结 关"
            self.s.set(g,"daily",dt.strftime("%H:%M"));audit("ok");return "已设置每日群总结。"
        return "无法识别的命令。请用 /帮助。"
    async def scheduler_tick(self):
        async with self.lock:
            if self.live:self.live.apply(self)
            now=self.clock(); local=datetime.fromtimestamp(now,self.zone)
            for a in self.s.due(now):
                if self.live and self.live.current()[0] is not self.c:return
                g,u=a["g"],a["u"]
                if not self.c.allowed(g):continue
                if not self.proactive(g) or now-a["due"]>600:
                    self.s.defer(a["id"]);continue
                if not self.s.permitted(g,u,self.c,True):continue
                if not self.s.claim(a["id"]):continue
                ok=await self.emit(g,u,"⏰ 提醒： "+a["body"],active=True)
                self.s.finish(a["id"],"sent" if ok else "uncertain")
            for g in self.c.allowed_groups:
                if self.live and (self.live.current()[0] is not self.c or not self.live.permitted(g)):return
                when=self.s.settings(g,"daily")
                if not when or not self.proactive(g):continue
                target=local.replace(hour=int(when[:2]),minute=int(when[3:]),second=0,microsecond=0)
                if not 0 <= (local-target).total_seconds() <= 1200:continue
                if self.s.settings(g,"daily_last")==local.date().isoformat():continue
                if not self.s.permitted(g,"_daily",self.c,True):continue
                self.s.set(g,"daily_last",local.date().isoformat())
                try: answer=await self.model_reply(g,self.payload(g,"_daily","总结今天保留的授权群公共对话；若没有足够信息，请如实指出，不要臆造。",mode="daily"))
                except Exception: continue
                await self.emit(g,"_daily","今日群聊摘要：\n"+answer,active=True)
    async def scheduler(self):
        while True:
            try:await self.scheduler_tick()
            except Exception:log.warning("Scheduler tick failed")
            await asyncio.sleep(20)
