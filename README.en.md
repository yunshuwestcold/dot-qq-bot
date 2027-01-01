# dot · Dot QQ Bot

## v0.3.3.4 · Native QQ group commands

Existing menus need no action. Use `qq-panel-verify.bat` for a read-only check. Only for apps with no existing or pending group menu, run `qq-panel-setup.bat`, type FIRST, check the selected group tags and preview, then type SYNC once. Never retry an uncertain submission. Private backups and submission receipts stay under the home directory in .dot-qq-bot. See the [command table and safeguards](QQ-PANEL-README.md). No bot restart required.

[中文文档](README.md) · [Privacy](PRIVACY.md) · [Security](SECURITY.md)

An independent Python assistant for approved QQ groups. It uses QQ's bot WebSocket gateway, a single selected model provider, local SQLite storage, and a loopback-only dashboard. Features include explicit memories, reminders, group approvals, configurable personality and live reload.

![Local dashboard with fictional groups](docs/dashboard.png)

## v0.3.2 · Local group aliases

Name authorized groups from either the daily usage cards or the authorization panel. Duplicate labels are allowed. Check the short tag or expand the full OpenID to verify identity. Aliases stay local and never change QQ names, permissions, mail or model context. [Upgrade notes](docs/GROUP-ALIAS-0.3.2.md).

## v0.3.1 · Daily usage

The dashboard shows daily local model attempts and remaining limits per group and globally. Attempts can include failed calls. Optional QQ Mail alerts are off by default. Run mail-setup.bat on Windows or .venv/bin/python -I -X utf8 scripts/mail_setup.py on Linux with your own account. Use a dedicated SMTP authorization code, then enable alerts on the dashboard. Credentials are stored in a private, unencrypted profile under the home directory. The running bot checks limits independently of the page. See [operating details](docs/USAGE-0.3.1.md).

## Offline quick start

Use Python 3.11 or 3.12 from the project root. Installation needs internet access. The demo requires no credentials.

Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/init.py
bash scripts/start.sh --dry-run
.venv/bin/python -I -X utf8 scripts/admin.py
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\init.py
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1 --dry-run
.\admin.bat
```

The dashboard is in Simplified Chinese. Keep it private at http://127.0.0.1:18763/. Stop each process with Ctrl+C. Never expose the dashboard or run it on an untrusted shared machine.

## Live deployment

Register your own bot through the [QQ Open Platform](https://q.qq.com/). Verify eligibility, approval, sandbox access, WebSocket support and actual event permissions for your account. Obtain group consent and permission to send relevant text to your model provider. Run scripts/configure.py with the virtual environment's Python, enter your own credentials and available model ID, then run the start script without --dry-run in a separate terminal. Calls may incur charges.

Refresh the group list after an invitation or a native mention. Verify the group and any proposed admins independently before approval. No group is authorized by default. Changes to personality and settings apply at the next message or scheduler cycle. Credentials require a restart. See the Chinese README for command examples and operating limits.

Tests use fake transports and models. This project is released under the MIT license. See LICENSE and SECURITY.md. No affiliation with Tencent or any model provider.
