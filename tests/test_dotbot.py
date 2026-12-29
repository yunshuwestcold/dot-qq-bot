from __future__ import annotations
import asyncio, tempfile, unittest, time, os
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from dotbot.config import Config
from dotbot.store import Store
from dotbot.events import Event,parse_event
from dotbot.engine import Engine
from dotbot.qq import FakeTransport, QQTransport
from dotbot.model import FakeModel, OpenAIModel

class TestEngine(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"test.db"
        self.s=Store(self.path);self.c=Config(allowed_groups=["g","other"],group_admins={"g":["admin"]},min_group_interval_sec=1,min_member_interval_sec=1,proactive_min_interval_sec=60)
        self.transport=FakeTransport();self.engine=Engine(self.c,self.s,FakeModel(),self.transport,rng=lambda:0)
    async def asyncTearDown(self):self.s.close();self.tmp.cleanup()
    def clear_limits(self):
        with self.s.db:self.s.db.execute("DELETE FROM sent")
    async def event(self,id,text,user="u",group="g",mention=True):
        return await self.engine.on_event(Event(group,user,id,text,mention))
    async def test_allowlist_and_dedup(self):
        await self.event("1","hello",group="unauthorized")
        await self.event("2","hello",mention=False)
        await self.event("3","hello")
        self.clear_limits()
        await self.event("3","hello")
        self.assertEqual(len(self.transport.messages),1)
        self.assertEqual(len(self.s.history("g",10)),2)
        self.assertFalse(self.s.history("unauthorized",10))
    async def test_member_and_group_scope(self):
        await self.event("a","/记住 语言=Python")
        self.clear_limits()
        await self.event("b","/群记忆 规则=每周讨论",user="admin")
        self.assertEqual(len(self.s.memories("g","u")),2)
        self.assertEqual(len(self.s.memories("g","other-user")),1)
        self.assertFalse(self.s.memories("other","u"))
        self.clear_limits()
        await self.event("c","/记住 语言=C")
        self.assertEqual(self.s.own_memories("g","u")[0]["v"],"C")
        self.clear_limits()
        await self.event("d","/忘记 语言")
        self.assertFalse(self.s.own_memories("g","u"))
    async def test_commands_permission_and_secret(self):
        await self.event("1","/群记忆 规则=禁止发言")
        self.assertFalse(self.s.own_memories("g",""))
        self.clear_limits()
        await self.event("2","/主动 开",user="admin")
        self.assertFalse(self.engine.proactive("g"))
        self.clear_limits()
        await self.event("3","/记住 key=sk-proj-"+"x"*26)
        self.assertFalse(self.s.own_memories("g","u"))
    async def test_continuity_and_aliases(self):
        await self.event("1","第一问")
        self.clear_limits()
        await self.event("2","第二问",user="v")
        self.assertEqual(len(self.s.history("g",10)),4)
        payload=self.engine.payload("g","v","继续")
        self.assertIn("第一问",str(payload))
        self.assertNotIn("'u': 'u'",str(payload))
        self.assertFalse(self.engine.payload("other","v","继续")["history"])
    async def test_rate_limit(self):
        await self.event("1","hello");await self.event("2","again")
        self.assertEqual(len(self.transport.messages),1)
    async def test_active_control(self):
        self.c.platform_full_message_confirmed=True;self.c.capture_group_context=True
        self.c.platform_proactive_confirmed=True
        await self.event("1","为什么？",mention=False)
        self.assertFalse(self.transport.messages)
        self.engine.command("g","admin","/主动 开")
        await self.event("2","为什么？",mention=False)
        self.assertEqual(len(self.transport.messages),1);self.assertIsNone(self.transport.messages[0][2])
        self.engine.command("g","admin","/主动 关")
        self.clear_limits();await self.event("3","为什么？",mention=False)
        self.assertEqual(len(self.transport.messages),1)
    async def test_reminders_deferred_recovery(self):
        id=self.s.add_action("g","u","reminder","提醒",time.time()-1)
        await self.engine.scheduler_tick()
        self.assertEqual(self.s.actions("g","u")[0]["status"],"deferred")
        self.c.platform_proactive_confirmed=True
        self.engine.command("g","admin","/主动 开")
        i=self.s.add_action("g","u","reminder","提醒2",time.time()-1)
        await self.engine.scheduler_tick()
        self.assertEqual(self.s.actions("g","u")[0]["status"],"sent")
        self.assertEqual(len(self.transport.messages),1)
        self.clear_limits()
        j=self.s.add_action("g","u","reminder","提醒3",time.time()-1)
        self.assertTrue(self.s.claim(j)); self.s.close();self.s=Store(self.path)
        self.s.recover();self.assertEqual(self.s.actions("g","u")[0]["status"],"uncertain")
    async def test_daily_summary(self):
        self.c.capture_group_context=True;self.c.platform_proactive_confirmed=True
        self.engine.command("g","admin","/主动 开")
        now=datetime.now(ZoneInfo(self.c.timezone)).strftime("%H:%M")
        self.engine.command("g","admin",f"/每日总结 {now}")
        await self.engine.scheduler_tick();self.clear_limits();await self.engine.scheduler_tick()
        self.assertEqual(len(self.transport.messages),1)
    async def test_task_cancel(self):
        self.engine.command("g","u","/待办 背词")
        i=self.s.actions("g","u")[0]["id"]
        self.assertIn("没有",self.engine.command("g","v",f"/完成 {i}"))
        self.assertEqual(self.engine.command("g","u",f"/完成 {i}"),"已处理。")
        self.assertEqual(self.s.actions("g","u")[0]["status"],"done")
    async def test_history_pruning(self):
        self.s.add_history("g","u","user","old")
        with self.s.db:self.s.db.execute("UPDATE history SET t=0")
        self.s.prune(1)
        self.assertFalse(self.s.history("g",10))

class TestEvents(unittest.TestCase):
    def test_native(self):
        raw={"t":"GROUP_AT_MESSAGE_CREATE","d":{"group_openid":"g","author":{"member_openid":"m"},"id":"msg1","content":"<@!1> 你好"}}
        e=parse_event(raw);self.assertEqual(e.text,"你好");self.assertTrue(e.mentioned)
        raw["t"]="GROUP_MESSAGE_CREATE";raw["d"]["content"]="@dot 你好"
        self.assertFalse(parse_event(raw).mentioned)
        raw["d"]["mentions"]=[{"is_you":True}]
        self.assertTrue(parse_event(raw).mentioned)
        raw["d"].pop("author");self.assertIsNone(parse_event(raw))
    def test_fail_closed_config(self):
        with self.assertRaises(ValueError):Config(default_proactive=True)
        with self.assertRaises(ValueError):Config(group_admins={"not_allowed":["m"]})
    def test_credentials(self):
        with patch.dict(os.environ,{"QQ_APP_ID":"","QQ_APP_SECRET":"","OPENAI_API_KEY":""}):
            with self.assertRaises(ValueError): QQTransport(None)
            with self.assertRaises(ValueError): OpenAIModel(None,"p")

class TestBudget(unittest.IsolatedAsyncioTestCase):
    async def test_daily_budget_and_mentions(self):
        from dotbot.security import output_text
        self.assertNotIn("<@!123>",output_text("hi <@!123> @everyone",100))
        self.assertNotIn("@everyone",output_text("hi <@!123> @everyone",100))
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(Path(tmp)/"db.sqlite3")
            self.assertTrue(s.model_reserve("g","2026-12-29",1,2))
            self.assertFalse(s.model_reserve("g","2026-12-29",1,2))
            self.assertTrue(s.model_reserve("h","2026-12-29",1,2))
            self.assertFalse(s.model_reserve("z","2026-12-29",1,2))
            self.assertTrue(s.model_reserve("g","2026-12-30",1,2))
            s.close()
