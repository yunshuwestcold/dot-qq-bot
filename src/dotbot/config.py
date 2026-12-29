from __future__ import annotations
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

@dataclass(slots=True)
class Config:
    timezone: str = "Asia/Shanghai"
    allowed_groups: list[str] = field(default_factory=list)
    group_admins: dict[str, list[str]] = field(default_factory=dict)
    platform_full_message_confirmed: bool = False
    platform_proactive_confirmed: bool = False
    capture_group_context: bool = False
    default_proactive: bool = False
    proactive_min_interval_sec: int = 900
    proactive_probability: float = .04
    min_member_interval_sec: int = 8
    min_group_interval_sec: int = 3
    max_group_replies_hour: int = 30
    max_model_calls_per_group_day: int = 60
    max_model_calls_day: int = 150
    max_context_messages: int = 18
    max_context_days: int = 7
    max_input_chars: int = 4000
    max_output_chars: int = 1400
    openai_max_output_tokens: int = 700
    max_group_memory: int = 100
    max_member_memory: int = 30

    def __post_init__(self):
        ZoneInfo(self.timezone)
        for k in ("allowed_groups",):
            if not isinstance(getattr(self,k),list) or any(not isinstance(x,str) or not x or len(x)>256 for x in getattr(self,k)):
                raise ValueError("Invalid group allowlist")
        if not isinstance(self.group_admins,dict) or any(g not in self.allowed_groups or not isinstance(ids,list) or any(not isinstance(i,str) or not i for i in ids) for g,ids in self.group_admins.items()):
            raise ValueError("Admin mapping must use allowed group and exact IDs")
        for k in ("platform_full_message_confirmed","platform_proactive_confirmed","capture_group_context","default_proactive"):
            if type(getattr(self,k)) is not bool: raise ValueError("Capability flags must be Boolean")
        if not 0 <= self.proactive_probability <= 1: raise ValueError("Invalid proactive probability")
        for k,low,high in [
            ("proactive_min_interval_sec",60,86400),("min_member_interval_sec",1,3600),
            ("min_group_interval_sec",1,3600),("max_group_replies_hour",1,300),
            ("max_model_calls_per_group_day",1,500),("max_model_calls_day",1,1000),
            ("max_context_messages",1,100),("max_context_days",1,30),("max_input_chars",100,10000),
            ("max_output_chars",100,1800),("openai_max_output_tokens",100,2000),
            ("max_group_memory",1,500),("max_member_memory",1,150)]:
            v=getattr(self,k)
            if type(v) is not int or not low <= v <= high: raise ValueError(f"Invalid {k}")
        if self.default_proactive and not (self.platform_full_message_confirmed and self.platform_proactive_confirmed):
            raise ValueError("Proactive requires confirmed platform capabilities")

    def allowed(self,g): return g in self.allowed_groups
    def admin(self,g,u): return u in self.group_admins.get(g,[])

def load_config(path: Path|str|None=None) -> Config:
    p=Path(path or os.getenv("DOT_CONFIG","config/settings.json"))
    return Config(**json.loads(p.read_text(encoding="utf-8")))
