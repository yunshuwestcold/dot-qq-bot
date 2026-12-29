# 参与开发

请先阅读行为准则和安全政策。请从无账号的干净目录开发，不提交部署目录。涉及平台、新数据流或权限扩展的修改，请先说明需求、数据接收方、失败行为和撤销方式。

## 常规验证

按 README 安装依赖后，在根目录执行。测试使用模拟凭据、临时文件和回环 HTTP，无需 .env。请勿给 CI 配置厂商密钥。

Linux

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
bash scripts/start.sh --dry-run
```

Windows PowerShell

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start.ps1 --dry-run
```

## 可选浏览器验证

在独立测试环境中额外安装 Playwright。以下为 Linux 示例。下载 Chromium 需要网络，本测试无需真实 QQ 或模型。关闭占用 18763 的后台。已有可用 Chromium 时可设置 DOT_TEST_CHROMIUM 为其可执行文件路径并跳过下载。

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python qa/browser_smoke.py
```

脚本新建临时目录和假群，测试桌面审批、窄屏宽度、编辑、撤销、无效配置回退、生成中撤权及模拟网关连接。浏览器测试不随常规 CI 执行。CI 矩阵是计划验证范围，本地测试通过不代表 GitHub Actions 已运行。

## 提交检查

- 一次聚焦一个改动。说明兼容性、风险、测试和回滚。增加能复现问题的最小测试。
- 保持未经授权的正文不入队、不入库、不发给模型。平台能力默认关闭。调整 Config 时同步管理页、模板和测试。
- 检查暂存差异与新增文件。只用虚构标识和模拟文本，避免日志、截图元数据、密钥、导出及本地路径。
- 确认拥有贡献内容的授权并接受项目最终许可。安全问题请按 SECURITY.md 私下报告。
