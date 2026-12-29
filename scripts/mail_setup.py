import getpass
import sys
import warnings
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from dotbot import alerts


def main():
    if sys.argv[1:]==['--monitor']:
        from dotbot.config import load_config
        alerts.check(ROOT,load_config(ROOT/"config/settings.json"))
        return
    if sys.argv[1:] or not sys.stdin.isatty():
        raise ValueError
    warnings.simplefilter('error',getpass.GetPassWarning)
    print('Dot · QQ 邮箱预警  |  仅在自己的设备输入。授权码保存在个人主目录，配置后默认关闭。')
    sender=input('发件 QQ 邮箱（@qq.com）：').strip()
    recipient=input('本人收件地址（回车使用同一邮箱）：').strip() or sender
    if input('确认上述邮箱属于本人？输入 y 继续：').strip().lower()!='y':
        return
    code=getpass.getpass('QQ 邮箱 SMTP 授权码（隐藏输入，勿填登录密码）：').strip()
    alerts.configure(ROOT,sender,recipient,code)
    print('已保存，未发测试邮件。请在管理页刷新用量并启用预警。')


if __name__=='__main__':
    try:
        main()
    except (Exception,KeyboardInterrupt) as exc:
        print('配置或检查失败，请检查地址、授权码格式、目录权限及文件。',type(exc).__name__,file=sys.stderr)
        sys.exit(1)
