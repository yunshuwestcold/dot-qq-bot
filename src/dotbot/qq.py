from __future__ import annotations
import asyncio, time, os, logging, json
import aiohttp
from urllib.parse import urlparse, quote
from .events import parse_event
log=logging.getLogger(__name__)

class QQError(Exception):pass
class Reconnect(QQError):pass
class InvalidSession(Reconnect):pass
class FatalQQ(QQError):pass

class QQTransport:
    def __init__(self,session):
        self.session=session
        self.appid=os.getenv("QQ_APP_ID","").strip()
        self.secret=os.getenv("QQ_APP_SECRET","").strip()
        self.base=os.getenv("QQ_API_BASE","https://api.bot.qq.com").rstrip("/")
        self.tokenbase=os.getenv("QQ_TOKEN_BASE","https://api.bot.qq.com").rstrip("/")
        if self.base not in {"https://api.bot.qq.com","https://api.sgroup.qq.com","https://sandbox.api.sgroup.qq.com"}:
            raise ValueError("Unsupported QQ_API_BASE")
        if self.tokenbase not in {"https://api.bot.qq.com","https://bots.qq.com"}:
            raise ValueError("Unsupported QQ_TOKEN_BASE")
        if not self.appid or not self.secret:raise ValueError("QQ_APP_ID and QQ_APP_SECRET required")
        self.token=None;self.expires=0.;self.token_lock=asyncio.Lock()
        self.seq=None;self.sid=None; self.queue=asyncio.Queue(maxsize=100)
    async def ensure_token(self):
        async with self.token_lock:
            if self.token and time.monotonic()<self.expires:return self.token
            async with self.session.post(self.tokenbase+"/app/getAppAccessToken",json={"appId":self.appid,"clientSecret":self.secret},allow_redirects=False,timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status in {401,403}:raise FatalQQ("QQ credentials not accepted")
                if r.status!=200:raise QQError(f"QQ token HTTP {r.status}")
                d=await r.json()
            value=d.get("access_token")
            if not isinstance(value,str) or not value:raise FatalQQ("QQ token missing (check application credentials)")
            try:ttl=int(d.get("expires_in",0))
            except (ValueError,TypeError):raise QQError("QQ token TTL invalid") from None
            if ttl<1:raise QQError("QQ token TTL invalid")
            self.token=value;self.expires=time.monotonic()+max(1,ttl-60)
            return value
    async def auth(self):return {"Authorization":"QQBot "+await self.ensure_token(),"X-Union-Appid":self.appid}
    async def gateway(self):
        async with self.session.get(self.base+"/gateway",headers=await self.auth(),allow_redirects=False,timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status in {401,403}:raise FatalQQ("QQ gateway denied; check AppID, Secret, interface/IP whitelist")
            if r.status!=200:raise QQError(f"Gateway HTTP {r.status}")
            d=await r.json()
        url=d.get("url","");p=urlparse(url)
        if p.scheme!="wss" or not p.hostname or p.username or p.password or not (p.hostname.endswith(".qq.com") or p.hostname=="qq.com") or p.port not in (None,443):
            raise FatalQQ("Untrusted gateway URL")
        return url
    async def send(self,group,text,*,reply_to=None):
        body={"msg_type":0,"content":text}
        if reply_to:body.update(msg_id=reply_to,msg_seq=1)
        headers=await self.auth()
        if hasattr(self,"guard") and not self.guard(group):raise QQError("Group revoked")
        async with self.session.post(self.base+"/v2/groups/"+quote(group,safe="")+"/messages",headers=headers,json=body,allow_redirects=False,timeout=aiohttp.ClientTimeout(total=15)) as r:
            if r.status not in {200,201}:raise QQError(f"QQ send HTTP {r.status}")
            # Successful HTTP only; no duplicate retries or passive -> proactive fallback.
            result=await r.json(content_type=None)
            if result.get("code") not in (None,0,"0") or not result.get("id"):
                raise QQError("QQ message receipt missing or rejected")
            return result
    async def heartbeat(self,ws,interval,ack):
        while True:
            await asyncio.sleep(interval)
            if not ack.is_set():
                await ws.close();return
            ack.clear()
            await ws.send_json({"op":1,"d":self.seq})
    async def worker(self,callback):
        while True:
            e=await self.queue.get()
            try: await callback(e)
            except Exception:log.warning("Event handling failed")
            finally:self.queue.task_done()
    async def run_once(self):
        url=await self.gateway();tok="QQBot "+await self.ensure_token()
        # Disable automatic HTTP redirects when initial gateway is requested.
        async with self.session.ws_connect(url,autoping=True,heartbeat=None,timeout=aiohttp.ClientWSTimeout(ws_close=10),max_msg_size=1024*1024) as ws:
            first=await asyncio.wait_for(ws.receive_json(),timeout=15)
            if first.get("op")!=10:raise Reconnect("Missing HELLO")
            interval=first.get("d",{}).get("heartbeat_interval",0)/1000
            if not 1<=interval<=300:raise Reconnect("Invalid heartbeat interval")
            if self.sid and self.seq is not None:
                await ws.send_json({"op":6,"d":{"token":tok,"session_id":self.sid,"seq":self.seq}})
            else:
                await ws.send_json({"op":2,"d":{"token":tok,"intents":33554432,"shard":[0,1],"properties":{"$os":"linux","$browser":"dot","$device":"dot"}}})
            ack=asyncio.Event();ack.set()
            task=asyncio.create_task(self.heartbeat(ws,interval,ack))
            try:
                async for packet in ws:
                    if packet.type!=aiohttp.WSMsgType.TEXT:continue
                    try:d=json.loads(packet.data)
                    except (TypeError,ValueError):continue
                    if not isinstance(d,dict):continue
                    op=d.get("op")
                    if op==0:
                        if isinstance(d.get("s"),int):self.seq=d["s"]
                        if d.get("t")=="READY":self.sid=d.get("d",{}).get("session_id");log.info("QQ gateway READY")
                        elif d.get("t")=="RESUMED":log.info("QQ gateway RESUMED")
                        else:
                            if hasattr(self,"accept") and not self.accept(d):continue
                            e=parse_event(d)
                            if e:
                                try:self.queue.put_nowait(e)
                                except asyncio.QueueFull:log.warning("Event queue full; event dropped")
                    elif op==11:ack.set()
                    elif op==1:await ws.send_json({"op":1,"d":self.seq})
                    elif op==7:raise Reconnect("Gateway reconnect")
                    elif op==9:raise InvalidSession("Gateway invalid session")
                code=ws.close_code
                if code in {4004,4010,4011,4012,4013,4014}:raise FatalQQ(f"QQ gateway rejected configuration (close {code})")
                if code in {4007,4009}:raise InvalidSession("Gateway session expired")
                raise Reconnect("Gateway disconnected")
            finally:task.cancel();await asyncio.gather(task,return_exceptions=True)
    async def run(self,callback):
        worker=asyncio.create_task(self.worker(callback))
        delay=2
        try:
            while True:
                try:await self.run_once()
                except FatalQQ:raise
                except InvalidSession:self.sid=None;self.seq=None;log.warning("QQ invalid session; reconnecting")
                except Exception:log.warning("QQ gateway unavailable; reconnecting")
                await asyncio.sleep(delay);delay=min(delay*2,60)
        finally:worker.cancel();await asyncio.gather(worker,return_exceptions=True)

class FakeTransport:
    def __init__(self):self.messages=[]
    async def send(self,g,text,*,reply_to=None):
        self.messages.append((g,text,reply_to))
        return {"id":"fake"}
