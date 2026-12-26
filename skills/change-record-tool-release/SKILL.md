---
name: change-record-tool-release
description: |
  《变更记录工具》（<工具目录>）的「改代码 → 打包 → 部署 → 冒烟」全流程与排查手册。
  适用场景：给这个 pywebview 工具修 BUG / 加功能后需要重新出包并部署到 _archive_exe；
  或需要排查「界面改了没生效 / 实际跑的是旧版本 / 提交成功但状态没更新」。
  关键词：变更记录工具、变更记录工具、_archive_exe、launcher.py、pywebview、
  打包部署、version.json、debug.log、js_log、jsDiag。
---

# 变更记录工具：迭代发布流程

以下以 pywebview 应用为例。工具源码、部署程序和用户记录由项目提供。执行前核对实际文件名与授权范围。

## 工具结构

| 项 | 值 |
|---|---|
| 形态 | pywebview（Python 后端 + 单文件 HTML 前端），WebView2 渲染 |
| 目录 | `<工具目录>`（用本地实际路径替换） |
| 前端 | `变更记录工具.html`（单文件，内联 CSS/JS） |
| 后端 | `launcher.py`（`Api` 类；`webview.create_window(..., js_api=api)` 绑定） |
| 打包入口 | `变更记录工具.spec`（onedir：EXE `exclude_binaries=True` + COLLECT） |
| 数据 | `_archive_exe/records.json`（记录）、`settings.json`、`branches.json` |
| 日志 | `_archive_exe/debug.log`（后端 `_debug_log`） |
| 部署目标 | `_archive_exe\变更记录工具.exe`（**文件名固定**，为保住任务栏快捷方式） |
| 版本文件 | `version.json`（工具目录 + `_archive_exe` 各一份） |

## 发布步骤

1. 在 HTML 中定位界面改动，在 `launcher.py` 核对接口绑定。打包后没有开发者控制台时，可用脱敏日志记录前端版本和初始化结果。
2. 核实项目要求的 Python 和 PyInstaller 版本。用独立的输出目录和工作目录构建，保留上一版用于回滚。
3. 核验打包目录下的 HTML 文件与源文件哈希一致。确认本次新增标记存在，检查入口代码与静态资源是否来自同一版。

```powershell
# 在应用源码目录运行，示例使用 onedir 的默认资源布局
$run = [guid]::NewGuid().ToString('N')
python -c "import sys, PyInstaller; print(sys.executable, PyInstaller.__version__)"
if ($LASTEXITCODE -ne 0) { throw '请核实打包环境' }
python -m PyInstaller --distpath "dist_$run" --workpath "build_$run" '变更记录工具.spec'
if ($LASTEXITCODE -ne 0) { throw '构建失败' }
$src = Get-FileHash -LiteralPath '变更记录工具.html' -ErrorAction Stop
$dst = Get-FileHash -LiteralPath "dist_$run/变更记录工具/_internal/变更记录工具.html" -ErrorAction Stop
if ($src.Hash -ne $dst.Hash) { throw '包内页面与源文件不一致' }
```

4. 获准部署后，确认目标程序路径和未保存的工作。正常退出目标实例，备份可执行文件、依赖、版本文件和用户数据。用项目部署流程更新程序和版本说明，保留数据、设置与快捷方式。后端有改动时要求重启。
5. 启动后核对进程实际路径、前端启动日志和版本文件。用隔离的测试数据验证成功提示与记录状态都更新。异常时保留证据并按项目流程回滚。
6. 记录构建版本、验收结果和备份位置。排查发布问题时只读日志与记录，避免对业务配置表执行写入或提交。

## 排查常见问题

| 现象 | 检查方法 |
|---|---|
| 发布后仍显示旧页面 | 对照源 HTML、包内文件和运行时版本标记，检查快捷方式指向 |
| 提交成功但记录状态未更新 | 比对时绑定稳定的记录 ID，回写时按 ID 更新，检查分支解析失败是否提前返回 |
| 成功提示瞬间消失 | 检查多个提示是否共用计时器，显示新提示前取消上一次的定时关闭 |
| 进程存在但没有启动记录 | 检查 WebView2、加载路径与日志接口，再确认前端是否完成初始化 |
