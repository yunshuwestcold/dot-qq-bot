"""Interactive local setup. Secret values are never printed or sent in chat."""
from __future__ import annotations

import getpass
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import warnings

from dotenv.parser import parse_stream

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"src"))
from dotbot.model import MODEL_ENV_VARS,PROVIDERS,read_model_config,validate_base,validate_model_name

def plain(prompt,default=""):
    value=input(prompt+(" ["+default+"]" if default else "")+": ").strip() or default
    if not value:return ""
    if not re.fullmatch(r"[A-Za-z0-9._-]+",value):raise ValueError("参数包含不支持字符")
    return value

def secret(prompt):
    if not sys.stdin.isatty():raise ValueError("请在本机交互终端运行，拒绝可能回显的凭据输入")
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        value=getpass.getpass(prompt+"（输入不显示）: ").strip()
    if not value or len(value)>4096 or not re.fullmatch(r"[A-Za-z0-9._+/:=@-]+",value):
        raise ValueError("凭据为空或格式不符合预期")
    return value

def write_private(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:f.write(data)

def serialize_model_settings(settings):
    # Operator-input credentials and URLs are validated above; do not use arbitrary quotes.
    cfg=read_model_config(settings)
    allowed={"MODEL_PROVIDER","MODEL_NAME","MODEL_BASE_URL",PROVIDERS[cfg.provider].key_var}
    if set(settings)-allowed:raise ValueError("Model settings contain unrelated or inactive keys")
    if any("\n" in v or "\r" in v or "\x00" in v for v in settings.values()):raise ValueError("Model settings contain invalid bytes")
    return "\n".join(f"{key}={value}" for key,value in settings.items())+"\n"

def replace_model_settings(path:Path,settings:dict[str,str]):
    """Local explicit switch only. Preserve every non-model setting/comment byte-for-byte."""
    additions=serialize_model_settings(settings)
    if path.is_symlink() or not path.is_file():raise ValueError("现有 .env 不是普通文件")
    source=path.read_text(encoding="utf-8")
    bindings=list(parse_stream(io.StringIO(source)))
    if any(b.error for b in bindings):raise ValueError(".env 包含不合法配置，请先修复")
    # Remove previously selected provider's credentials, legacy OpenAI config and all other
    # known provider keys. Preserve QQ credentials/config/data paths and comments.
    old_model_keys={b.key:b.value for b in bindings if b.key in MODEL_ENV_VARS}
    new=read_model_config(settings)
    if any(new.key==old_model_keys.get(p.key_var) for n,p in PROVIDERS.items() if n!=new.provider):
        raise ValueError("不同模型供应商必须使用独立密钥，不能重复使用其他供应商密钥")
    preserved="".join(b.original.string for b in bindings if b.key not in MODEL_ENV_VARS)
    if preserved and not preserved.endswith("\n"):preserved+="\n"
    fd,temp_name=tempfile.mkstemp(prefix=".env.switch-",dir=path.parent)
    temp=Path(temp_name)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            f.write(preserved+additions);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()

def choose_model():
    print("选择一家模型服务（一次仅连接一家，不自动切换或叠加调用）：")
    names=list(PROVIDERS)
    for i,name in enumerate(names,1):
        print(f"  {i}. {name}")
    raw=input("序号或供应商名称 [1]: ").strip().lower() or "1"
    if raw.isdigit() and 1<=int(raw)<=len(names):provider=names[int(raw)-1]
    elif raw in PROVIDERS:provider=raw
    else:raise ValueError("未知供应商")
    spec=PROVIDERS[provider]
    model=input("请输入服务商控制台可用的模型或部署 ID: ").strip()
    model=validate_model_name(provider,model)
    base=spec.base
    if provider in {"qwen","kimi","custom"}:
        base=input("API Base URL"+(" ["+base+"]" if base else "（你信任的 HTTPS 地址）")+": ").strip() or base
    base=validate_base(provider,base)
    if provider=="custom":
        print("群聊上下文将发送给你选择的自定义服务。只使用专门为该服务签发的 CUSTOM_API_KEY。")
        if input("确认此自定义 HTTPS 服务可信、且你获授权提供群聊内容？输入 y: ").strip().lower()!="y":
            raise ValueError("已取消自定义服务")
    key=secret(f"{provider} API Key ({spec.key_var})")
    settings={"MODEL_PROVIDER":provider,"MODEL_NAME":model,spec.key_var:key}
    if base!=spec.base or provider=="custom":settings["MODEL_BASE_URL"]=base
    read_model_config(settings)
    return settings

def main():
    os.chdir(ROOT)
    args=sys.argv[1:]
    if args not in ([],["--switch-model"]):
        raise ValueError("用法：configure.py [--switch-model]")
    env=ROOT/".env"
    if args==["--switch-model"]:
        if not env.is_file():raise ValueError("请先运行无参数设置")
        print("切换仅修改 .env 的模型供应商、模型、API 地址与密钥，保留 QQ 配置、群白名单与 SQLite 记忆。")
        print("旧模型密钥会从本地 .env 中移除（不会操作远端密钥或账户）。建议先停止机器人。")
        if input("确认切换？输入 y: ").strip().lower()!="y":return
        settings=choose_model()
        replace_model_settings(env,settings)
        print("模型配置已切换，未调用模型、未访问 QQ。重新启动 dot 以使用新供应商。")
        return
    if not env.exists():
        if args:raise ValueError("先运行无参数配置凭据")
        print("只在你自己的终端填写凭据。不要发到 QQ 群、ChatGPT 或他人。")
        appid=plain("QQ AppID")
        if not appid.isdigit():raise ValueError("请填写自己的数字 AppID")
        qq=secret("QQ AppSecret")
        settings=choose_model()
        write_private(env,f"QQ_APP_ID={appid}\nQQ_APP_SECRET={qq}\n"+serialize_model_settings(settings)+
                      "DOT_CONFIG=config/settings.json\nDOT_DB=memory/dot.sqlite3\nDOT_LOG_FILE=logs/dot.log\n")
        print(".env 已保存（不会打印密钥）。")
    else:print(".env 已存在，未覆盖；可用 --switch-model 更换模型供应商。")
    print("请启动机器人并在本机管理页面核实群授权。")
if __name__=="__main__":
    try:main()
    except (ValueError,OSError,KeyboardInterrupt,getpass.GetPassWarning) as e:
        print("配置未完成；请检查输入和网络。错误类型：",type(e).__name__,file=sys.stderr);sys.exit(1)
