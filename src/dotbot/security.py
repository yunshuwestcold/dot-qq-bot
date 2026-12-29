import re
# Defense-in-depth. Never accept secrets into memory or pass obvious credentials to model.
SECRET=re.compile(r"(?i)(?:sk-(?:proj-)?[\w-]{12,}|(?:api[_ -]?key|app[_ -]?secret|password|口令|密码|令牌|身份证)\s*[:=：]\s*\S+|\bBearer\s+\S+|\b\d{17}[\dXx]\b)")
def sensitive(text):
    return bool(SECRET.search(text))
def clean(text,limit):
    return SECRET.sub("[敏感信息已隐藏]",text).strip()[:limit]

# QQ rich mention/control syntax is not accepted from model output.
CONTROL=re.compile(r"<@!?[^>]{1,128}>|<#[^>]{1,128}>|\[CQ:[^\]]{1,256}\]|@(all|everyone|here|全体成员)(?![\w])",re.I)
def output_text(text,limit):
    return CONTROL.sub("[已隐藏提醒标记]",clean(text,limit))[:limit]
