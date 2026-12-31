# Unity 实测与证据

每次开测先核对策划案和用例。重启前按[BUG 日志](bug-logs.md)保留原批次，重启后按[选服和大厅命令](test-commands.md)绑定本轮服号和测试角色。不同测试者、双端和不同服分开留证。

## 多端启动和退出

同机单开或多开都可能遇到快捷键、布局文件占用。按工程逐一启动，等上一端的导入、编译、布局和桥接稳定再开下一端。各端独立记录工程、启动时间、PID、端口及日志。禁止桌面模拟的工程仅用已开放的桥接和编辑器接口。不能通过桌面点击、模拟键鼠或窗口消息处理弹窗。

`dual_probe.py` 的 `--serial` 按传入顺序逐端核查 AIBridge、MCP、活动场景和脚本重载。沿用配对文件中的 `project`、`pid`、`port`，第三端按同样格式增加 C。下面每行对应一个独立步骤。脚本不启动、关闭或操作任何窗口。

```powershell
# A 已就绪，再决定是否启动 B。B 启动后重查 A、B，通过才启动 C。
& $py -B -X utf8 "$skill/scripts/dual_probe.py" --pair $pair --serial A
if ($LASTEXITCODE) { throw '先查 A' }
# B 完成初始化后执行
& $py -B -X utf8 "$skill/scripts/dual_probe.py" --pair $pair --serial A B
if ($LASTEXITCODE) { throw '先查 A、B' }
# C 也已就绪后执行
& $py -B -X utf8 "$skill/scripts/dual_probe.py" --pair $pair --serial A B C
# 已确认没有人在操作、目标端已停 Play 后，单独检查 C 端全部已加载场景
& $py -B -X utf8 "$skill/scripts/dual_probe.py" --pair $pair --serial A B C --before-close C
```

退出也逐端进行。检查失败、场景未保存、资源编辑未保存或有人接手时保留现场。正常关闭前再次确认，退出后核实目标 PID 和监听端口已释放、其余端仍正常，再按实际在用端列表继续。若有 `ShortcutIntegration`、`Default copy.shortcut` 共享冲突或退出保存布局报错，先查窗口所属 PID、日志和文件是否释放，保留用户原布局。不得删除快捷键、布局或锁文件。即使单开也要等共享冲突解除。仅当启动场景未改动、未登录、已停 Play，MCP 可用而桥接未恢复时，向该实例请求一次 `refresh_unity(scope="scripts", compile="request", wait_for_ready=false)`，等重载后回查两种接口。

## 通用工具策略

游戏内优先用工程 AIBridge，编辑器、播放和场景优先用 Unity MCP。两者可独立使用，也可结合命令行、API 和日志验证。

需要操作可见窗口时，项目允许才可自动切换到已接入的 Computer Use。切换前核对实例、账号和已有回执，确认同一操作没有其他执行者。

各步骤沿用本轮授权范围。

- 自动重启指定的 Unity 实例，重启前确认没有他人操作和未保存修改。
- 登录和选服，优先工程已有接口，接口不可用时走界面操作。
- 在 Jenkins 触发测试构建前，检查任务、分支、参数和队列。遇到超时先查构建记录。
- 已授权的日志上传，工程上传接口和客户端上传入口都可以用，提交后按回执和后台记录核实。
- 编辑钉钉在线文档前核对原表和编号，写入后回读目标行。

可以连续截图、轮询画面或录屏，次数和频率由用例决定。对外分享证据前先脱敏。

公开包只提供通用检查示例。登录、战斗输入和上传需配合项目本身的接口或可见控件。

## 重启与实例绑定

只对本次授权项目操作。先看 `ProjectSettings/ProjectVersion.txt`、工程路径、Unity 进程和编译状态，确认用户未在操作、未匹配、未实战、未处于结算采集中。保存测试证据，停止 Play 并核对场景是否有未保存修改。优先用当前接入的 Unity MCP 选择精确工程，`manage_editor` 的 stop 结束 Play，`manage_scene` 的 get_active 查 `isDirty`。场景有改动先保留。请求关闭目标编辑器窗口。若退出时报告布局保存失败，先核实窗口所属进程和主端状态。仅取消本轮隔离副本的布局保存报错，保留主端和其他未保存的改动。回查目标进程是否退出。按打版记录更新后再启动。停止 Play 或刷新脚本不能替代用户要求的完整重启。

```powershell
Get-CimInstance Win32_Process -Filter "Name='Unity.exe'" | Select-Object ProcessId, ExecutablePath, @{Name='Project';Expression={if ($_.CommandLine -match '-projectPath\s+("[^"]+"|\S+)') { $Matches[1] }}}
Get-Content (Join-Path $cfg.project 'ProjectSettings/ProjectVersion.txt')
Get-ChildItem "$HOME/.unity-mcp/unity-mcp-status-*.json" | ForEach-Object {
    Get-Content $_.FullName -Raw | ConvertFrom-Json | Select-Object project_path, unity_port
}
# 仅在旧实例已退出、更新已核对后启动。$editor 取匹配的 Unity.exe 完整路径，$platform 沿用目标工程的实际平台。
$log = Join-Path $run ("Unity-" + $number + "-A-" + (Get-Date -Format HHmmss) + '.log')
$launch = @('-projectPath',('"' + $cfg.project + '"'),'-buildTarget',$platform,'-logFile',('"' + $log + '"'))
$player = Start-Process -FilePath $editor -ArgumentList $launch -WindowStyle Hidden -PassThru
Select-String -LiteralPath $log -SimpleMatch '[AIBridge] listening on' | Select-Object -Last 1
Get-NetTCPConnection -State Listen -OwningProcess $player.Id | Select-Object LocalAddress,LocalPort
```

命令行只在本机用于核对路径，不复制进共享说明。多个实例共享临时端口标记，`abridge.port` 不能唯一定位。按项目日志、监听 PID 和进程 `-projectPath` 三者重绑，端口可能自动顺延。Unity MCP 的 `project_path` 是项目下的 Assets，不要与 AIBridge 端口混用。登录涉敏字段不输出。

## 桥接操作

工程、Play 和场景操作优先用已连接的 Unity MCP 工程工具，游戏内界面、输入和取证优先用工程 AIBridge。Windows 项目有原生 AIBridge 时，可用附带的 `unity_probe.py`。脚本只连接本机回环地址，依赖与示例兼容的桥接协议。两种工具可独立使用。没有桥接时检查工程已有入口和日志，不向工程插 C# 或补运行时修改来制造通过。

```powershell
$bridge = "$skill/scripts/unity_probe.py"
$instance = @('--project',$cfg.project,'--pid',$unityPid,'--port',$port)
& $py -B -X utf8 $bridge status @instance
# 仅在 Unity MCP 已接入时单独核对场景
# & $py -B -X utf8 $bridge scene @instance
# 确认入口场景正确、编译结束后，由 Unity MCP manage_editor play。
& $py -B -X utf8 $bridge texts @instance --contains 'Panel'
# 常规检查用 status 和 texts。需要画面证据时单独执行下一行。
# & $py -B -X utf8 $bridge shot @instance --out "$run/run$number/A-after.png"
```

- `status` 核对 playing、compiling、paused、frame、scene、lua。`scene` 通过 MCP 本地 FRAMING=1 协议只读当前场景。公开包不含项目专用的登录、点击、上传或输入脚本。请用本项目批准的工具或工程已有接口核实角色和区服。
- `texts` 从 UI 文本组件取 active 路径和有限、初步脱敏的文本。先查控件树。遇同名控件或列表复用时，检查当前角色对应行、父节点、可交互状态、是否受遮挡。常规以 `status` 和 `texts` 回读为准。`shot` 可取 Game View，只写工程外未使用的 PNG 路径，命名含版本、A/B、步骤和时间。需要视觉验收时按项目规则读 `game-experience-design` 并亲看全图，核对字色、截断、点击区域、角标和遮挡，旧 UI 的非功能差异不提单。
- 测试机已有控制器可使用工程 AIBridge 的 `ui/tree`、`status`、`ui/texts`、`shot` 和只读 Lua 取样。必要时用脚本模块 `Unity(project, pid, port).bridge("ui", action="tree", root=..., depth=3, limit=300)` 查控件树。`ui` 调用要写明 action，默认可能是 click。不保存完整账号、凭据、聊天记录或未脱敏控制台。
- 面板列表可能漏报奖励弹层。按实际控件树核对前景提示，逐层关闭并确认消失，再点后方控件。重名按钮按父节点、当前文字和事件绑定定位唯一实例。完整路径相同也可能命中不同按钮，不按顺序试点。
- 截图失败先查原文件和当前场景。确认未写入、场景未变且帧号推进后只补拍画面，不重做业务操作。补拍只证明当时的状态。
- 桥接断连或找不到控件时，先核对连接、实例归属和当前场景，再切换到可用的界面操作。
- 登录角色或区服不匹配、帧不推进、编译中、登录未完成时停写，查独立日志和桥接。连续不同时间采样，排除暂停、加载、限帧和模态窗口。卡死且已允许重启时只处置已核实的目标 PID。布局文件占用先查同工程残留进程，等释放再启动，保留其他项目和布局。无法安全处置时记录阻塞，先跑离线或另一端。禁止通过删锁文件、杀全部 Unity、清空 Library 解决。

## 分层验证

|方式|能说明什么|不能代替什么|
|---|---|---|
|源码、表、导出差异|提交包含哪些修复，哪端负责，数据流是否断开|服务器已部署、实际显示|
|固定 Git SHA 的隔离 Lua|运行原函数，用替身隔离数据库、网络、节点，验证边界、竞态、场次数和结算计算|真实发包、渲染、到账|
|Unity 模拟数据|真实面板的显示与禁用逻辑，列表刷新、滚动、空态|真实场次下发和多人同步|
|单端联机|当事端可见的完整操作、回包和持久化|另一端所见|
|双端联机|同一队伍、同场关联的邀请、接管、结算和历史|未覆盖的模式和阈值|

隔离脚本按项目固定实际的 Lua 依赖版本。按原函数边界提取，核对 SHA、用例输入、桩、期望、实际和随机种子。新提交后重建基线，不套用旧行号和旧脚本的“通过”。差异集中到同一根因，一次登记。UI 模拟数据在独立环境使用，不向测试服发模拟接管、结算或奖励请求。临时补值才能跑通的结果只做定位，恢复后按原生流程重测。

## 双端预检与离线运行时自检

先完成 [安装说明](../README.md) 的 Python 环境配置。换机时用新目录保存本机参数，示例中的 0 需要换成实际值。每个客户端使用不同工程副本、PID、监听端口和测试角色。两端都进入播放模式后再预检。

```powershell
$skill = Join-Path $HOME '.codex/skills/unity-qa-loop'
$local = Join-Path $HOME '.codex/unity-qa-loop'
$py = "$local/.venv/Scripts/python.exe"
& $py -B -X utf8 "$skill/scripts/test_portable.py"
& $py -B -X utf8 "$skill/scripts/virtual_smoke.py" --seed 19 --count 50
$pair = "$local/pair.json"
if (!(Test-Path $pair)) { Copy-Item "$skill/assets/pair.example.json" $pair }
# 填写 A、B 的 project、pid、port。相对路径以 pair.json 所在目录为准。
& $py -B -X utf8 "$skill/scripts/dual_probe.py" --pair $pair
# 已接入两套 Unity MCP 时追加 --mcp 核对场景。
```

`dual_probe.py` 只读两端的播放和场景状态，重启后要重填 PID 和实际端口。连通后分别核对登录目标与测试身份，按下文跑同场用例。`virtual_smoke.py` 用合成事件验证 Lua 5.1 和 5.4 的数据传递及旧回执过滤。公开包只提供通用预检和模拟示例，项目用例及服务端代码需在各自授权环境中接入。以上自检均不能作为联机通过的证据。

## 双端和对局

A、B 使用独立工程、PID、监听端口、日志与获准测试角色。第二端若设置 `AIBRIDGE_PORT`，仅在该子进程的环境中设置。按当前登录数据分别核对，不复用第一端的结果。没有现成关系时，只有在本次授权范围内建立隔离测试关系。避免触碰真人、真实资产和旧号的免费次数。

1. 开局前存双方在队状态、角色和关系基线。记录队伍或对局标识，现场证据用 A/B 别名。按正常邀请、确认、匹配、选人、Loading、实战的顺序走。用户要求验进局时，不能以进入匹配或选人就判通过。
2. 实战记录进局时间、英雄、分路、技能、状态切换和局内消息。核对当局半自动资格和实际托管状态。英雄无法半自动时，先核实受控席位，按项目原有输入方式短按移动并松手，确认角色停稳，再测普攻和当场可用的技能。蓄力、选目标等操作在游戏窗口完成。核对位移、命中和技能冷却，区分输入问题和战斗异常。
3. 接管、离队或重连对照同一场前后数据。实战结束等双方结算、历史战绩、奖励和关系数据刷新，必要时重新登录。对比例阈值跑低于、等于、高于三档。区分服务端返回、客户端展示、最终持久化。仍在等待、模拟或拿不到双方数据，按实际证据层级填写。
4. 保留到达阶段、时间、触发步骤、实际与预期、证据路径。恢复测试状态，避免遗留队伍或自行改动之后的用户会话。
5. 只有明确获准的独立测试局才能快捷结束。核对测试环境、在场角色、控制权和对局标识，排除观战、回放及未获准的真人。先取战中证据，再按所需胜负操作一次。回查同一场各端结果，单列自然结束用例。验证参战身份时分别核对请求、加载、局内席位和战绩，不能凭组队或进局成功判定。

## 多端复测和完整画面

1. 编辑器按项目逐端启动、切换播放和退出。每次核对 PID、启动时间、工程、端口、场景及帧推进。共享快捷键或布局被占用时先等释放。仅限本轮受控工程、已停播放、场景无未保存改动、编译结束且确认桥接缺失时，才可经现有 MCP 请求一次脚本刷新。重载后复查实例和实际端口，退出后确认进程及监听均已释放。用 `dual_probe.py --review-recovery <本地回执.json>` 可离线复核。
2. 支持 Lua 和 Unity ScreenCapture 的测试桥，可在 `unity_probe.py shot` 现有参数后加 `--full-frame`。先收起本轮调试身份浮层。一次只申请一帧，校验文件稳定、尺寸与完整性后亲看画面，排除编辑器边缘、遮挡及账号信息。截图失败不得重发游戏操作。
3. 多端有倒计时先逐端按正常入口确认，再分帧截图。匹配前保存队伍与成员，确认阶段以同队、模式、唯一匹配和当前玩家复核。界面销毁后转读有效成员数据，禁止套用上局标识。加载后按真实对局和席位判断，查看操作回执及效果。
4. 列表按唯一角色定位。按钮同时查激活层级、可见区域、是否启用和可交互状态。文本节点与实际事件可能分属父子对象。拒绝弹窗暂时遮住别的卡片时，先核收件人、不屏蔽选项与真实点击回调，再看剩余邀请。回执超时先查结果。
5. 同时测试两队时分别保存发出、送达、接受、入队和最终成员。选择、取消、失效、接管、另一场继续进行分别验收。断线、等待回包、超时返回及违规结算单列。按[证据检查](feature-cases.md)整理本轮对照。
