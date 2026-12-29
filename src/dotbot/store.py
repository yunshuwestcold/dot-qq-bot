from __future__ import annotations
import sqlite3, time, json
from pathlib import Path

class Store:
    """All rows scoped to an exact configured group ID; never mix groups."""
    def __init__(self, path: Path|str):
        path=Path(path); path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.db=sqlite3.connect(path)
        try: path.chmod(0o600)
        except OSError: pass
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS seen(g TEXT,id TEXT,t REAL,PRIMARY KEY(g,id));
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,g TEXT,u TEXT,role TEXT,body TEXT,t REAL);
        CREATE INDEX IF NOT EXISTS history_g ON history(g,id DESC);
        CREATE TABLE IF NOT EXISTS mem(g TEXT,owner TEXT,kind TEXT,k TEXT,v TEXT,t REAL,PRIMARY KEY(g,owner,kind,k));
        CREATE TABLE IF NOT EXISTS settings(g TEXT,k TEXT,v TEXT,PRIMARY KEY(g,k));
        CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY,g TEXT,u TEXT,kind TEXT,body TEXT,due REAL,status TEXT,t REAL);
        CREATE INDEX IF NOT EXISTS actions_due ON actions(status,due);
        CREATE TABLE IF NOT EXISTS sent(g TEXT,u TEXT,t REAL,proactive INTEGER);
        CREATE INDEX IF NOT EXISTS sent_g ON sent(g,t);
        CREATE TABLE IF NOT EXISTS audit(t REAL,g TEXT,u TEXT,action TEXT,outcome TEXT);
        CREATE TABLE IF NOT EXISTS model_calls(g TEXT, day TEXT,n INTEGER,PRIMARY KEY(g,day));
        """)
        self.db.commit()
    def close(self): self.db.close()
    def seen(self,g,i,t=None):
        now=time.time() if t is None else t
        try:
            self.db.execute("INSERT INTO seen VALUES(?,?,?)",(g,i,now)); self.db.commit(); return False
        except sqlite3.IntegrityError: return True
    def prune(self,days):
        cutoff=time.time()-86400*days
        with self.db:
            self.db.execute('DELETE FROM history WHERE t<?',(cutoff,))
            self.db.execute('DELETE FROM seen WHERE t<?',(time.time()-86400*30,))
            self.db.execute('DELETE FROM sent WHERE t<?',(time.time()-86400*2,))
    def add_history(self,g,u,role,body):
        with self.db: self.db.execute("INSERT INTO history(g,u,role,body,t) VALUES(?,?,?,?,?)",(g,u,role,body,time.time()))
    def history(self,g,n,days=7,since=None):
        lower=time.time()-86400*days
        if since is not None:lower=max(lower,since)
        data=self.db.execute("SELECT u,role,body FROM history WHERE g=? AND t>? ORDER BY id DESC LIMIT ?",(g,lower,n)).fetchall()
        return [dict(r) for r in reversed(data)]
    def delete_history(self,g,u,all_group=False):
        with self.db:
            if all_group: self.db.execute("DELETE FROM history WHERE g=?",(g,))
            else: self.db.execute("DELETE FROM history WHERE g=? AND u=?",(g,u))
    def remember(self,g,owner,kind,k,v,limit):
        with self.db:
            old=self.db.execute("SELECT 1 FROM mem WHERE g=? AND owner=? AND kind=? AND k=?",(g,owner,kind,k)).fetchone()
            count=self.db.execute("SELECT count(*) FROM mem WHERE g=? AND owner=?",(g,owner)).fetchone()[0]
            if not old and count>=limit: return False
            self.db.execute("INSERT INTO mem VALUES(?,?,?,?,?,?) ON CONFLICT(g,owner,kind,k) DO UPDATE SET v=excluded.v,t=excluded.t",(g,owner,kind,k,v,time.time()))
        return True
    def memories(self,g,owner):
        return [dict(r) for r in self.db.execute("SELECT owner,kind,k,v FROM mem WHERE g=? AND (owner='' OR owner=?) ORDER BY t DESC",(g,owner)).fetchall()]
    def own_memories(self,g,owner):
        return [dict(r) for r in self.db.execute("SELECT kind,k,v FROM mem WHERE g=? AND owner=? ORDER BY t DESC",(g,owner)).fetchall()]
    def forget(self,g,owner,k):
        with self.db: return self.db.execute("DELETE FROM mem WHERE g=? AND owner=? AND k=?",(g,owner,k)).rowcount
    def settings(self,g,k,default=None):
        row=self.db.execute("SELECT v FROM settings WHERE g=? AND k=?",(g,k)).fetchone()
        return json.loads(row[0]) if row else default
    def set(self,g,k,v):
        with self.db: self.db.execute("INSERT INTO settings VALUES(?,?,?) ON CONFLICT(g,k) DO UPDATE SET v=excluded.v",(g,k,json.dumps(v)))
    def add_action(self,g,u,kind,body,due=None):
        with self.db:
            return self.db.execute("INSERT INTO actions(g,u,kind,body,due,status,t) VALUES(?,?,?,?,?,'pending',?)",(g,u,kind,body,due,time.time())).lastrowid
    def actions(self,g,u):
        return [dict(r) for r in self.db.execute("SELECT id,kind,body,due,status FROM actions WHERE g=? AND u=? ORDER BY id DESC LIMIT 100",(g,u)).fetchall()]
    def cancel(self,g,u,i):
        with self.db: return self.db.execute("UPDATE actions SET status='cancelled' WHERE g=? AND u=? AND id=? AND status IN ('pending','deferred')",(g,u,i)).rowcount
    def done(self,g,u,i):
        with self.db: return self.db.execute("UPDATE actions SET status='done' WHERE g=? AND u=? AND id=? AND kind='task' AND status='pending'",(g,u,i)).rowcount
    def due(self,now):
        return [dict(r) for r in self.db.execute("SELECT * FROM actions WHERE kind='reminder' AND status='pending' AND due<=? ORDER BY due LIMIT 20",(now,)).fetchall()]
    def defer(self,i):
        with self.db: self.db.execute("UPDATE actions SET status='deferred' WHERE id=? AND status='pending'",(i,))
    def claim(self,i):
        # At-most-once: uncertain delivery is not automatically resent.
        with self.db: return self.db.execute("UPDATE actions SET status='sending' WHERE id=? AND status='pending'",(i,)).rowcount==1
    def finish(self,i,status):
        with self.db: self.db.execute("UPDATE actions SET status=? WHERE id=? AND status='sending'",(status,i))
    def recover(self):
        with self.db: self.db.execute("UPDATE actions SET status='uncertain' WHERE status='sending'")
    def record_sent(self,g,u,proactive=False):
        with self.db: self.db.execute("INSERT INTO sent VALUES(?,?,?,?)",(g,u,time.time(),int(proactive)))
    def permitted(self,g,u,c,proactive=False):
        t=time.time()
        row=self.db.execute("SELECT max(t),count(*) FROM sent WHERE g=? AND t>=?",(g,t-3600)).fetchone()
        if row[1]>=c.max_group_replies_hour or (row[0] is not None and t-row[0]<c.min_group_interval_sec): return False
        row=self.db.execute("SELECT max(t) FROM sent WHERE g=? AND u=?",(g,u)).fetchone()
        if row[0] is not None and t-row[0]<c.min_member_interval_sec: return False
        if proactive:
            row=self.db.execute("SELECT max(t) FROM sent WHERE g=? AND proactive=1",(g,)).fetchone()
            if row[0] is not None and t-row[0]<max(c.proactive_min_interval_sec,self.settings(g,"proactive_interval",c.proactive_min_interval_sec)):return False
        return True
    def model_reserve(self,g,day,group_limit,global_limit):
        # Single transaction across all bot groups; never reserve beyond operator budgets.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row=self.db.execute("SELECT n FROM model_calls WHERE g=? AND day=?",(g,day)).fetchone()
            total=self.db.execute("SELECT coalesce(sum(n),0) FROM model_calls WHERE day=?",(day,)).fetchone()[0]
            if total>=global_limit or (row and row[0]>=group_limit):
                self.db.rollback();return False
            self.db.execute("INSERT INTO model_calls VALUES(?,?,1) ON CONFLICT(g,day) DO UPDATE SET n=n+1",(g,day))
            self.db.commit();return True
        except Exception:
            self.db.rollback();raise
    def audit(self,g,u,action,outcome):
        with self.db: self.db.execute("INSERT INTO audit VALUES(?,?,?,?,?)",(time.time(),g,u,action,outcome))
