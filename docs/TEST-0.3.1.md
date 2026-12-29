# 0.3.1 验证范围

基线为公开 v0.3.0 的 6f673e3。Linux、Python 3.12、独立临时目录和模拟数据。

- 原 42 项及新增 11 项 unittest 通过。覆盖时区跨日、总量含撤销群、只读查询、缺库、忙库、异常视图、每群和全局阈值、批次去重、换日、独立进程重入、TLS 参数、模拟 SMTP 535 失败与超时、CSRF 和配置隔离、重复启动、端口冲突、本地额度及普通服务故障、后台监控和隐藏输入向导。
- Chromium 模拟网关和管理页流程通过。覆盖群发现、审批、撤权、设置恢复和实时加载。新增浏览器测试使用真实 WAL SQLite 临时计数、中文路径及虚构群，检查低额高亮、自动刷新、未保存草稿、阈值调整、375 像素窄屏和第二次启动。
- 离线演示不需要真实账号。无付费模型调用、无真实 QQ 群或邮件发送。未在 Windows 11 真机、真实 SMTP、真实 QQ 网关及 GitHub 托管 CI 上验证此版。模拟接受不证明实际投递。

## 复测

按 CONTRIBUTING.md 安装运行依赖与可选浏览器测试依赖。关闭正在监听 18763 的后台。在源码根目录使用虚拟环境 Python 执行下列命令，Linux 示例：

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
bash scripts/start.sh --dry-run
.venv/bin/python qa/browser_smoke.py
.venv/bin/python qa/usage_smoke.py
```

仅使用模拟传输。测试脚本在临时目录工作。浏览器验证约需半分钟，CI 只执行离线单元测试、启动演示和忽略规则检查。
