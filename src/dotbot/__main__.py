from __future__ import annotations
import argparse, asyncio, json, logging, logging.handlers, os, sys, signal
from pathlib import Path
import aiohttp
from dotenv import load_dotenv
from .config import Config,load_config
from .store import Store
from .model import create_model,FakeModel
from .qq import QQTransport,FakeTransport
from .events import Event
from .engine import Engine
log=logging.getLogger("dot")
def session_options():
    # Abort any HTTP redirect before a new request; WebSocket credentials are sent only
    # after connection, so no redirected host can receive Identify/Resume.
    trace=aiohttp.TraceConfig()
    async def reject_redirect(session,context,params):
        raise RuntimeError("HTTP redirects are not permitted for bot API connections")
    trace.on_request_redirect.append(reject_redirect)
    return {"timeout":aiohttp.ClientTimeout(total=45),"trace_configs":[trace]}

async def run(args):
    if args.dry_run:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            c=Config(allowed_groups=["demo"],group_admins={"demo":["admin"]})
            s=Store(Path(tmp)/"demo.sqlite3")
            t=FakeTransport();e=Engine(c,s,FakeModel(),t)
            await e.on_event(Event("demo","member","event1","你好，解释一下 Cache",True))
            print(json.dumps({"mode":"offline simulation","messages":t.messages},ensure_ascii=False))
            s.close()
        return
    load_dotenv(Path(".env"), override=False)
    if args.discover:
        async with aiohttp.ClientSession(**session_options()) as session:
            qq=QQTransport(session); found=asyncio.Event()
            async def discovery(event):
                if not event.mentioned:return
                print(json.dumps({"group_openid":event.group,"member_openid":event.user},ensure_ascii=False),flush=True)
                found.set()
            print("Waiting for a native group mention in QQ; no model, message reply or storage. Exiting on first event.",flush=True)
            task=asyncio.create_task(qq.run(discovery));wait=asyncio.create_task(found.wait())
            try:
                done,_=await asyncio.wait([task,wait],return_when=asyncio.FIRST_COMPLETED)
                for t in done:t.result()
            finally:
                task.cancel();wait.cancel();await asyncio.gather(task,wait,return_exceptions=True)
        return
    c=load_config(args.config)

    p=Path(os.getenv("DOT_DB","memory/dot.sqlite3"))
    s=Store(p)
    if args.backup:
        import sqlite3
        dst=Path(args.backup)
        fd=os.open(dst,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
        try:
            with sqlite3.connect(dst) as out:s.db.backup(out)
        finally:s.close()
        return
    if args.erase_group:
        g=args.erase_group
        if not c.allowed(g):raise ValueError("Group not allowed")
        if not args.confirm_erase:raise ValueError("Explicit --confirm-erase required")
        with s.db:
            for table in ("seen","history","mem","settings","actions","sent","audit","model_calls"):
                s.db.execute(f"DELETE FROM {table} WHERE g=?",(g,))
        s.close();return
    if args.export_memory:
        g,u=args.export_memory
        if not c.allowed(g):raise ValueError("Group not allowed")
        if not args.output:raise ValueError("--output required for memory export")
        out=Path(args.output)
        # Refuse overwrite. Mode 0600.
        fd=os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(s.own_memories(g,"" if u=="public" else u),f,ensure_ascii=False,indent=2)
        s.close();return
    try:
        async with aiohttp.ClientSession(**session_options()) as session:
            from .live import Live
            live=Live(args.config)
            c,persona=live.current()
            model=create_model(session,persona,max_tokens=c.openai_max_output_tokens)
            qq=QQTransport(session)
            engine=Engine(c,s,model,qq)
            engine.live=live
            qq.accept=live.accept
            qq.guard=live.permitted
            stop=asyncio.Event()
            loop=asyncio.get_running_loop()
            for sig in (signal.SIGINT,signal.SIGTERM):
                try:loop.add_signal_handler(sig,stop.set)
                except (NotImplementedError,RuntimeError):pass
            from .alerts import monitor
            tasks=[asyncio.create_task(monitor(p,live)),asyncio.create_task(qq.run(engine.on_event)),asyncio.create_task(engine.scheduler()),asyncio.create_task(stop.wait())]
            try:
                done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for task in done:task.result()
            finally:
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
    finally:s.close()
def main():
    ap=argparse.ArgumentParser(description="dot official QQ AI bot")
    ap.add_argument("--dry-run",action="store_true")
    ap.add_argument("--config")
    ap.add_argument("--discover",action="store_true",help="Display identifiers for the first native group mention and exit")
    ap.add_argument("--backup",help="Export local SQLite database to a new private file")
    ap.add_argument("--erase-group",help="Permanently delete group data (requires --confirm-erase)")
    ap.add_argument("--confirm-erase",action="store_true")
    ap.add_argument("--export-memory",nargs=2,metavar=("GROUP_ID","MEMBER_ID_OR_public"))
    ap.add_argument("--output")
    args=ap.parse_args()
    if not args.dry_run: load_dotenv(Path(".env"), override=False)
    handlers=[logging.StreamHandler()]
    if os.getenv("DOT_LOG_FILE"):
        log_path=Path(os.environ["DOT_LOG_FILE"]);log_path.parent.mkdir(parents=True,exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(log_path,maxBytes=2_000_000,backupCount=3,encoding="utf-8"))
    level=os.getenv("LOG_LEVEL","INFO").upper()
    if level not in {"DEBUG","INFO","WARNING","ERROR","CRITICAL"}:level="INFO"
    # Do not enable third-party DEBUG logging even when requested.
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s",handlers=handlers)
    log.setLevel(level)
    try:asyncio.run(run(args))
    except Exception as e:
        # Only generic error class; no HTTP body, credentials, messages.
        log.error("Startup/runtime failed: %s",type(e).__name__)
        if isinstance(e, ValueError): log.error("Check config/settings.json, .env and required credential variable names.")
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
