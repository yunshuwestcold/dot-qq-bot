# dot · Dot QQ Bot

## v0.3.3.4 · QQ 原生群指令面板

已显示指令的群无需再次同步。首次配置请先看[操作与指令表](QQ-PANEL-README.md)。用 `qq-panel-verify.bat` 只读核对，仅从未配置过群面板的应用可用 `qq-panel-setup.bat` 选择已授权群并确认创建。升级不需重启。客户端入口取决于平台资格与版本。

[English](README.en.md) · [隐私与删除](PRIVACY.md) · [安全报告](SECURITY.md) · [贡献指南](CONTRIBUTING.md) · [版本记录](CHANGELOG.md)

一个用 Python 编写的 QQ 群助手。通过官方机器人接口收取群事件，为获准的群提供对话、显式记忆、待办和摘要。本地网页管理群授权、性格和调用上限。独立社区项目，与腾讯和各模型厂商无隶属关系。

![侦探事务所风格管理页，两个虚构的待授权群，含批准和拒绝按钮](docs/dashboard.png)

*截图由模拟事件生成。所有群和成员均为虚构测试标识。*

## v0.3.2 · 本机群备注

在用量卡片或群授权档案里为已授权群添加、修改或清除中文备注。相同备注通过稳定短标记区分，可展开查看完整 OpenID。仅本机显示，不修改 QQ 群名和权限。[更新与使用说明](docs/GROUP-ALIAS-0.3.2.md)

![使用虚构群的本机备注示例](docs/group-alias.png)

## v0.3.1 · 今日模型用量

查看全局和每群当天已用、上限及剩余次数。页面每 15 秒自动刷新，失败请求也可能计数。可选 QQ 邮箱预警默认关闭。启动机器人后用 mail-setup.bat 在本机绑定本人邮箱，再在网页启用。无需保持后台网页开启。

[升级、计数口径和邮件设置](docs/USAGE-0.3.1.md) · [验证记录](docs/TEST-0.3.1.md)

![使用虚构数据的用量仪表盘](docs/usage.png)

## 先在本机试运行

推荐 Python 3.11 或 3.12，需包含 venv、pip、SQLite。以下命令从解压后的 dot 根目录运行。安装依赖需要联网，离线演示无需账号、API Key 或 QQ 群。已有部署请另建目录试用，勿把真实数据复制进公开仓库。

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\init.py
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1 --dry-run
```

**Linux / Bash**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/init.py
bash scripts/start.sh --dry-run
```

成功时终端显示 `offline simulation` 和一条本地模拟回复。初始化只新建缺失的 `config/settings.json` 和 `personality.md`。默认白名单为空，主动发送和全量采集关闭。重复初始化保留已有内容。常规安装使用 requirements.txt，另外提供 Linux / Python 3.12 的实测依赖快照 requirements.lock.txt。

**试用后台**　Windows 双击 `admin.bat`，Linux 运行 `.venv/bin/python -I -X utf8 scripts/admin.py`。浏览器会打开 [本机管理页](http://127.0.0.1:18763/)。可单独编辑设置。机器人未运行时无法发现新群。后台和机器人分别在各自终端按 Ctrl+C 停止，关网页不会停止服务。

## 连接真实机器人

1. 在 [QQ 开放平台](https://q.qq.com/) 自行创建官方机器人。个人、企业请分别核对当前主体资格、认证材料、群聊能力、测试范围、审核与上线要求。按[官方接入指南](https://bot.q.qq.com/wiki/develop/api-v2/)取得自己的 AppID 和 AppSecret。请先确认应用允许通过 WebSocket 网关接收群事件。仅提供 Webhook 的环境无法直接运行本版。
2. 选择一家允许处理相应数据的模型服务，取得独立 API Key 和有权调用的具体模型或部署 ID。模型调用可能收费。先在厂商控制台限额，并阅读 [隐私说明](PRIVACY.md)。
3. 只在可信本机终端运行下列向导，按提示填写。不要在聊天、截图、命令参数或 Issue 里提供密钥。向导仅在缺失时创建明文 `.env`。如改用手动配置，复制 .env.example，填入自己的值并按下表替换密钥变量名。系统已有同名环境变量优先。
4. 开一个终端启动机器人，另开后台。每个项目目录只运行一个机器人和一个管理进程。

| 操作 | Windows PowerShell | Linux |
|---|---|---|
| 凭据向导 | `.\.venv\Scripts\python.exe scripts\configure.py` | `.venv/bin/python scripts/configure.py` |
| 正常启动 | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1` | `bash scripts/start.sh` |
| 切换服务 | 向导命令追加 `--switch-model` | 同左 |

更换服务前停止机器人。切换会替换本地模型配置，旧密钥需要在原服务商处另行撤销。修改 .env 后重新启动。向导要求明确填写模型名，源码内的兼容默认值可能在你的账号或地区不可用。

| MODEL_PROVIDER | 密钥变量 | 适配方式 |
|---|---|---|
| openai | OPENAI_API_KEY | Responses |
| anthropic | ANTHROPIC_API_KEY | Messages |
| deepseek / qwen / kimi | DEEPSEEK_API_KEY / DASHSCOPE_API_KEY / MOONSHOT_API_KEY | Chat Completions 兼容 |
| glm / gemini | GLM_API_KEY / GEMINI_API_KEY | 同上 |
| siliconflow / ark / openrouter | SILICONFLOW_API_KEY / ARK_API_KEY / OPENROUTER_API_KEY | 同上，按平台填写模型或部署 ID |
| custom | CUSTOM_API_KEY | 自行核实可信 HTTPS 服务根地址 MODEL_BASE_URL 和兼容协议 |

一次只选一家，无自动回退。内置服务有地址校验，区域地址、模型、配额和接口参数以该服务商当前控制台为准。自定义地址会收到密钥与请求内容，切勿复用别家的密钥。

## 从新案件到第一条回复

- 先取得群主及相关成员许可。确认日志出现 `QQ gateway READY` 后邀请机器人，在后台点「刷新群列表」。如平台没有推送入群事件或属于旧群，在群里真正 @ 一次再刷新。普通文本中的名字不算。没有事件就无法发现，本项目不抓取群列表。
- 「新案件」只表示发现。核对群 OpenID 后批准。候选人的身份需要另行核实，邀请者、首位发言者均不会自动成为管理员。留空即可普通回复。后续可让目标成员 @，刷新后勾选并更新管理员。
- 获批后再次 @ 并输入 `/帮助`，再试一个无敏感信息的问题。先前的未知群消息不会补发。拒绝清除当前候选。撤销删除白名单和管理员映射，保留已有记忆及任务。收到移除事件也会尝试撤权，漏推时请手动撤销。
- 沿用 [腾讯 SDK 的群事件订阅位](https://github.com/tencent-connect/botpy/blob/master/botpy/flags.py) 和[群管理事件字段](https://github.com/tencent-connect/botpy/blob/master/botpy/manage.py)。只有平台实际推送的事件可用。全量消息和主动能力需单独获得许可并实测。后台只展示本地确认标记，不核验或申请平台权限。保持默认关闭最稳妥。

## 设置与热加载

性格和程序设置分区保存。性格为 UTF-8，非空，最大 64 KiB。14 项数值与时区的范围见页面和 [Config](src/dotbot/config.py)。默认上下文最多 18 条、7 天，每群每日最多 60 次模型调用，全部群合计 150 次。按次数限制无法保证固定费用。

消息处理开始和每轮定时检查读取有效快照，检查间隔约 20 秒，忙时顺延。已开始的回复沿用原快照，发送前复核群授权，已发出的网络请求无法撤回。无效修改保留最近有效版本并在终端提示，冷启动需要有效文件。后台保留最近一次性格或参数修改前的单文件备份。群授权变更不能用撤销恢复。跨页面版本冲突时先复制草稿再刷新。

管理页只管理默认配置路径。自定义 `--config` 或 DOT_CONFIG 会影响网页联动。不要从多个编辑器同时改文件。后台仅监听 IPv4 回环，无登录系统，禁止端口转发、反向代理或多人不可信主机共用。

## 常用命令

在获准的群内使用原生 @ 后接命令。所有回复都在群里可见，个人记忆也请只写适合公开的偏好。

| 场景 | 示例 |
|---|---|
| 帮助和摘要 | `/帮助`、`/总结` |
| 个人偏好 | `/记住 风格=简洁`、`/我的记忆 1`、`/忘记 风格`、`/清除我的上下文` |
| 待办和提醒 | `/待办 读文档`、`/完成 1`、`/提醒 19:00 复习`、`/列表`、`/取消 2` |
| 群管理员 | `/群记忆 主题=读书`、`/群事件 例会=周五`、`/群记忆列表`、`/删除群记忆 主题`、`/清除群上下文` |
| 受平台权限限制的管理员命令 | `/主动 开`、`/主动 关`、`/主动频率 900`、`/每日总结 20:00`、`/每日总结 关` |

提醒按配置时区计算。主动发送关闭、睡眠、掉线或超限时可能无法送达。请勿把它用作关键提醒或承诺全天在线。

## 架构和目录

```mermaid
flowchart LR
  Q[QQ 官方网关] --> T[qq.py 连接与事件队列]
  T --> L[live.py 发现和授权检查]
  L -->|已授权消息| E[engine.py 命令与定时任务]
  E <--> S[(store.py 本机 SQLite)]
  E --> M[model.py 选定模型服务]
  E -->|发送前复核| T
  A[本机浏览器] --> B[scripts/admin.py]
  B <--> F[设置、性格与候选文件]
  F <--> L
```

- `src/dotbot/` 包含 CLI 入口、网关、事件解析、规则、模型和存储。
- `scripts/` 包含初始化、配置、启动脚本和无外部资源的管理页面。
- `config/settings.example.json`、`personality.example.md`、`.env.example` 为公开模板。
- `tests/` 使用 unittest，`qa/` 提供可选浏览器测试，`docs/` 存放模拟截图。
- 运行时生成的 memory、logs、.dot-* 和实际配置不提交。

## 排障与验证

| 现象 | 优先检查 |
|---|---|
| 启动找不到配置或时区 | 从根目录初始化，确认虚拟环境已安装 tzdata，JSON 为 UTF-8 |
| 没有 READY 或候选 | 检查应用凭据、网络、网关可用性、沙箱与事件权限。先排除多开 |
| 获批但无回复 | 再真正 @，检查间隔、小时与每日限额、模型 ID、地区和余额 |
| 管理页打不开 | 保持管理终端运行，使用地址中的 127.0.0.1，检查 18763 是否被占用 |
| 提示会话失效或配置异常 | 复制草稿后重新载入，核对两个工作文件与目录写权限 |

测试命令见 [CONTRIBUTING](CONTRIBUTING.md)。此源码包的热加载、发现审批和模型调用使用模拟数据验证。没有对全部应用、地区、真实 QQ 投递或付费模型作可用性保证。

## 许可与发布状态

本项目以 [MIT 许可证](LICENSE) 开源。欢迎在遵守许可和 QQ 平台规则的前提下使用、修改和贡献。安全问题请参阅 [安全政策](SECURITY.md)。第三方依赖见 [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES.md)。
