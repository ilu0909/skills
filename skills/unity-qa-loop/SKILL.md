---
name: unity-qa-loop
description: 用于 Unity 测试分支的功能验收、钉钉在线 BUG 表、按版本分工表自动分配修复人员及 Jira 辅助核对、Git 与 SVN 新提交监控、Jenkins 自动打版及更新重启后的回归。适合“按 BUG 表复测”“服务端提交了也要验”“有新提交就打版，打完继续跑”及双端联调、夜间持续测试。单纯画原型、查配置或写游戏代码时不用。
---

# Unity 测试与版本回归

按本次指令取需要的步骤。用户只要建表、查进度、复测已有构建或整理流程时，不顺带发版、改工程、开局或发消息。已明确要求监测打版回归时，持续执行至约定截止时间或用户叫停。脚本负责观察、校验和取证，当前会话负责判定范围、接续构建、实际操作和回写。

新机器、缺依赖或换账号时先按 [安装和接入](README.md) 检查 Python、Git、SVN、DWS、Unity MCP、工程 AIBridge 和 Jenkins。只做分工时直接读 [自动分配修复人员](references/assignment.md)。

## 先确认测试对象

- 读工作区规则和本次最新验收口径。确定功能、分支、测试服、构建任务及参数、工程绝对路径、测试角色、原表、负责人和截止时间。旧截图、旧 PID、旧服号与旧用例只作线索。只处理本功能，区分预期、环境阻塞和可复现问题。
- 用 `assets/profile.example.json` 的结构把项目值放到个人目录，避免凭据、账号、内网地址与项目记录随 Skill 分发。工具选择见 [常用工具](references/tools.md)。
- 用独立运行目录存本轮基线、队列、日志和截图。续跑沿用原目录，先查是否已有观察器和测试者。一个流水线只有一个触发者，一个 Unity 实例同一时刻由一个执行者控制，钉钉表串行写入。

```powershell
$skill = Join-Path $HOME '.codex/skills/unity-qa-loop'
$qaProfile = Join-Path $HOME '.codex/unity-qa-loop/profiles/my-test.json'
$cfg = Get-Content -LiteralPath $qaProfile -Raw -Encoding UTF8 | ConvertFrom-Json
$py = Join-Path $HOME '.codex/unity-qa-loop/.venv/Scripts/python.exe'
if (-not (Test-Path $py)) { $py = (Get-Command python.exe).Source }
& $py -B -X utf8 "$skill/scripts/check_environment.py" --profile $qaProfile
$run = Join-Path (Get-Location) ("output/QA_" + $cfg.branch + "_" + (Get-Date -Format yyyyMMdd_HHmmss))
```

上述变量供下列操作页共用。换任务时先换配置，恢复旧任务时将 `$run` 指向已有目录。先检查 `git`、`svn`、`dws`、Python 3.10+、Unity 版本和桥接可用性。仅 Excel 核验依赖 openpyxl，隔离 Lua 用例按需用 lupa。

## 从首测到复测

1. **锁定 BUG 表。** [钉钉操作](references/dingtalk.md)说明普通电子表格的创建、按编号更新、进度居中和回读。已有表就复用。首轮先核实现有版本和角色，按原步骤复现，再登记新问题。标清来自代码、配置、隔离逻辑、Unity 模拟或真实联机。新登记和补空时按 [自动分配修复人员](references/assignment.md) 查当版钉钉在线分工表，自动填 G 列，保留人工分配。遇到多人或缺项用 Jira 辅助查证，Jira 状态滞后不影响表内已明确的分工。
2. **并行跟踪版本。** 授权监控后按 [打版与更新](references/build.md) 建基线。检测客户端、服务端、战斗端 Git 和目标 SVN 分支。未出新版时继续当前版本的独立用例。服务端有提交也要按影响面查「待处理」「修复中」，程序没改进度不能成为漏测原因。
3. **匹配修复与构建。** 记录修复提交、队列 ID、构建号、实际参数及结果。只有对应任务成功且版本包含目标提交，才按它更新。单独的 SUCCESS、最新编号或 SVN HEAD 均不足以证明修复已上线。失败、在途或回执不明时先保留证据。
4. **更新再跑。** 当前实战先收完结算。检查工程、未保存编辑及冲突，固定到对应 SVN 修订，核验变更文件。完整重启目标 Unity，重新绑定新 PID、端口、服与角色，双端都要核对。按 [Unity 测试与取证](references/unity.md) 跑原步骤、相邻正常路径和边界。配置 BUG 按授权登记、改表、提交、等打版、复验。程序 BUG 按分工填写修复人员。
5. **回写并循环。** 原 BUG 要求的证据齐全才改「已通过」。仍复现写回「待处理」并补新版实际表现。条件不具备时保留未验状态和缺口。读回本次改动，按编号检查进度、负责人和说明，再接下一批。新提交与新结果记到各自构建目录。

每个编号在本地留一条记录，至少记 `BUG 编号 / 修复提交 / Jenkins 构建号 / SVN 修订 / 服 / 验证方式 / 达到的阶段 / 对局标识 / 实际与预期 / 证据路径 / 表格回读结果`。多次复测按时间追加，不在原表另建流水页。

## 长时间执行

每轮检查最后一次成功轮询、最新构建、最近一次实际用例和回写。设有截止时间时，使用当前环境可用的持续会话、等待或已授权的定时唤醒，定期读状态并实际接续。观察脚本不会自行操作 Unity 或钉钉。观察中断时按日志补查遗漏提交、队列和未验版本，单列缺少证据的时段。没有持续执行能力时明确告知用户，只承诺已完成的范围。

截止前给完整对局留下时间。到点停止新操作、停止自己的观察器和临时唤醒，清点未完对局与已发队列，恢复测试前状态。最终给原表链接、已验版本、实际联机版本、通过和仍复现的编号、阻塞原因与证据目录。只交付技能或演练时，可运行 `python -B -X utf8 scripts/test_qa.py` 离线验证，无需真实打版。
