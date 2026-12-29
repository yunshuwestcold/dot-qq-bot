from dataclasses import dataclass
from datetime import datetime
import re
@dataclass(frozen=True,slots=True)
class Event:
    group: str
    user: str
    id: str
    text: str
    mentioned: bool
    timestamp: float|None = None

def parse_event(raw):
    if not isinstance(raw,dict):return None
    t=raw.get("t")
    if t not in {"GROUP_AT_MESSAGE_CREATE","GROUP_MESSAGE_CREATE"}:return None
    d=raw.get("d")
    if not isinstance(d,dict):return None
    a=d.get("author")
    if not isinstance(a,dict) or a.get("bot") is True:return None
    ids=(d.get("group_openid"),a.get("member_openid"),d.get("id"))
    content=d.get("content")
    if any(not isinstance(i,str) or not i or len(i)>256 for i in ids) or not isinstance(content,str):return None
    # Only treat a documented AT event as an authoritative mention, not user-typed @dot.
    mentioned=t=="GROUP_AT_MESSAGE_CREATE" or (isinstance(d.get("mentions"),list) and any(isinstance(m,dict) and m.get("is_you") is True for m in d["mentions"]))
    content=re.sub(r"^\s*<@!?[^>]+>\s*","",content,count=1).strip() if mentioned else content.strip()
    stamp=d.get("timestamp")
    if isinstance(stamp,str):
        try: stamp=datetime.fromisoformat(stamp.replace("Z","+00:00")).timestamp()
        except ValueError:stamp=None
    elif isinstance(stamp,(int,float)):
        stamp=float(stamp)
        if stamp>1e12:stamp/=1000
    else:stamp=None
    return Event(*ids,content,mentioned,stamp)
