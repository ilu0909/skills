---
name: codebuddy-delegate
description: 用户指定 CodeBuddy 或判断代码、程序子任务适合外包时，通过本机独立 npm CLI @tencent-ai/codebuddy-code 选模、派单、续办和核验。其他工作按需使用 workbuddy-delegate。
---

# CodeBuddy 独立 npm CLI 派单

先比较同类实测质量、上下文和复核成本。Codex 更擅长时自己做。决定委派后核对目标项目、分支与已有修改，只交付可独立验收的部分。混合任务按产物拆分，写入范围不重叠。程序岗保留技术决策和合并职责，Codex 亲自审核每次交付。禁止递归派单。

## 交接和复核

交给执行方的内容包括工作目录、可改文件、只读依赖、要复现的现象和通过标准。修改前先读同模块的相近实现，沿用已有命名、接口和生命周期。记录派单前的已有改动，禁止用回退整个工作区的方式处理冲突。

例如排查重复点击，只读追踪按钮回调到请求发送的调用链。确认需要修复后再指定可写文件。复验时分别检查单击、连续点击和失败重试，核对实际发出的请求次数。

## 选模型

使用 [dispatch.ps1](scripts/dispatch.ps1) 的 `-Kind` 显式选模。以下是任务偏好，用户点名或同类实测更适合的可用模型用 `-Model` 覆盖。

| Kind | 工作 | 首选 |
|---|---|---|
| Check | 代码检查、边界及回归检查 | deepseek-v4.1-flash |
| Trace | 跨文件追踪、故障定位、技术审查 | glm-5.3 |
| Implement | 功能开发、修复、重构、测试代码 | glm-5.4 |
| Batch | 已明确的批量代码修改 | minimax-m3.1-flash |

其他工作的选模见 WorkBuddy 技能。脚本保留旧类别供明确指定时使用。美术任务遵循用户和项目的美术生成规则，生成后由 Codex 亲自评审、修改并复验。

同一账号和环境可复用已核实清单。初次使用、环境变化或报错时，查看下方预览返回的同一 CLI 的 `--help` 中 `--model` 列表，或用无项目内容的只读小任务验证指定模型。注意回执中的 `logged_request` 与 `actual_model`，不可把请求值当实际值，缺失就说明未核实。不要以 Auto 静默替代。

## 执行与验收

所有工作区统一用 PowerShell 脚本从项目根目录直接调用已安装的 `@tencent-ai/codebuddy-code`（`codebuddy.cmd`），通过标准输入传中文任务。脚本会查找当前进程和用户 PATH 及默认 npm 全局目录，核对包名。找不到时报告入口问题，不回退到桌面版或 MCP。独立任务另开会话，返修带原 `-Resume`、相同项目和模型。明确写出任务、资料范围、产物、验收条件与禁止动作。

```powershell
$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$dispatch = Join-Path $codexRoot 'skills/codebuddy-delegate/scripts/dispatch.ps1'
$route = & $dispatch -Project $PWD -Kind Check -Task '检查入口' -Preview | ConvertFrom-Json
& $route.launcher --help | Select-String '^\s+--model\s'
& $dispatch -Project $PWD -Kind Check -Task '只读核对 .gitmodules 的 Documents 路径，给出行号'
```

加 `-Preview` 只查看入口、版本与路由。默认只读，工具限定为 `Read,Glob,Grep`。获准编辑后才传 `-EditPaths` 和具体的项目内相对路径列表，开启 acceptEdits。范围通过任务说明传递，仍须核对实际差异。回执的 `mode` 表示脚本选择的只读或编辑方式。切勿默认使用跳过全部权限的 `-y`。

保留 JSON 的 `session_id`。检查 `denials`、实际模型和正文中的失败说明。超时或回执异常先核查会话、进程、产物和差异，避免重复执行。Codex 自行对照原件、运行相应测试并检查越界改动。未达标优先原会话返修，交付说明模型、分工、结果和未验项。
