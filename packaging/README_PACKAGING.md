# 智贸千川控制台打包说明

在项目根目录运行 `build.bat`。

PyInstaller 配置包含：

- `main.py`
- `web/`
- `requirements.txt`

运行时创建目录：

- `data/`
- `logs/`
- `logs/screenshots/`
- `data/browser_profiles/`

Playwright 浏览器处理：

- 开发环境执行 `.venv\Scripts\python.exe -m playwright install chromium`。
- 生产分发时，在目标机器安装 Playwright 浏览器，或单独打包浏览器缓存并设置 `PLAYWRIGHT_BROWSERS_PATH`。
- 不隐藏登录、验证码、风控、权限提示，需要运营人员手工处理。
