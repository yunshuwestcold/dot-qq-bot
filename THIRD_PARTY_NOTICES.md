# 第三方说明

发行包不附带依赖源码、解释器、模型权重、浏览器、商业动漫素材或外部字体。下表依据本次 Python 3.12 安装包的许可元数据整理。安装其他版本或再分发二进制时，请核对对应发行物的许可证、NOTICE 与数据文件声明。

| 直接依赖 | 用途 | 实测版本的许可 |
|---|---|---|
| [aiohttp](https://pypi.org/project/aiohttp/) | HTTP 与 WebSocket | Apache-2.0 AND MIT |
| [python-dotenv](https://pypi.org/project/python-dotenv/) | 本地环境变量 | BSD-3-Clause |
| [tzdata](https://pypi.org/project/tzdata/) | 时区数据 | Apache-2.0，另见发行物的时区数据库说明 |

requirements.lock.txt 中的传递依赖按包元数据分组。

- Apache-2.0：aiosignal、frozenlist、multidict、propcache、yarl。
- PSF-2.0：aiohappyeyeballs、typing_extensions。
- MIT：attrs。BSD-3-Clause：idna。

可选浏览器测试使用 [Playwright](https://github.com/microsoft/playwright-python)（Apache-2.0）和 Chromium（BSD 风格许可及其第三方声明）。GitHub Actions 配置引用 actions/checkout 和 actions/setup-python（MIT）。这些工具均未打包。

网页眼镜、领结、放大镜为本项目内联 SVG 绘制，截图为虚构数据运行结果。QQ、模型商及相关产品名称仅用于说明兼容接口，商标归各自权利人。使用 API 还须遵循服务条款，项目许可不授予第三方服务或商标使用权。
