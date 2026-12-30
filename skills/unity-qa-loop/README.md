# Unity 功能验收工具包 · Windows 首次接入

**本轮 BUG 表固定九列。** 编号｜问题｜问题截图｜复现步骤｜实际表现｜LOG地址｜预期表现｜进度｜修复人员。C 放单元格原图，F 放[核验后的受限日志链接](references/bug-logs.md)，缺证据时留空。七、八列旧表只读，按[迁移步骤](references/dingtalk.md)只在新副本补缺列。复测改 E 和 H，分派只补 I。对照原始回执保留图片和日志，禁止整行覆盖。 详见[建表和回填](references/dingtalk.md)。

先按[通用功能清单](references/feature-cases.md)选择测试方式。由助手基于需求和测试用例填写清单和取证记录，不要求 QA 预先编写脚本。无需联机的功能可独立执行。

**首次使用先准备策划案和测试用例。** 启动功能验收时助手会先问这两份材料。可以发文件、链接或路径，缺用例可按案补齐。换人、换机或指定新服时见[选服和命令](references/test-commands.md)，复现问题时见[日志上传和核验](references/bug-logs.md)。

把整个 `unity-qa-loop` 目录放到 `~/.codex/skills/`（自定义安装时用 `CODEX_HOME` 下的 `skills`），保留 `SKILL.md`、`agents`、`assets`、`references` 和 `scripts` 的相对位置。重开会话，输入 `$unity-qa-loop`。下文按 PowerShell 7 编写。先运行本地检查，按本次工作补齐缺项。只核对修复人员可直接做第 1、3、4 步。

## 1. 安装 Python 和本地依赖

有 Python 3.10 及以上可直接复用。新机建议用 64 位 Python 3.12。安装完基础程序后重新打开终端，确保做测试的账号也能运行它们。没有 WinGet 时可用 [Python 安装包](https://www.python.org/downloads/windows/)。

```powershell
winget install -e --id Python.Python.3.12
# 在新终端执行下列命令。若没有 py 启动器，用对应解释器的完整路径代替 py -3.12
$codexRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skill = Join-Path $codexRoot 'skills/unity-qa-loop'
# 运行数据与安装目录分开。自定义过环境时，此处改为实际存放位置。
$local = Join-Path $HOME '.codex/unity-qa-loop'
New-Item -ItemType Directory -Force "$local/profiles" | Out-Null
$py = "$local/.venv/Scripts/python.exe"
if (!(Test-Path $py)) { py -3.12 -m venv "$local/.venv" }
& $py -m pip install --only-binary=:all: -r "$skill/assets/requirements.txt"
& $py -B -X utf8 -c "import openpyxl; from lupa import lua51,lua54; print(openpyxl.__version__,lua51.LuaRuntime().eval('_VERSION'),lua54.LuaRuntime().eval('_VERSION'))"
& $py -B -X utf8 "$skill/scripts/test_qa.py"
& $py -B -X utf8 "$skill/scripts/check_environment.py"
```

openpyxl 用来复查 XLSX，lupa 用来隔离测试 Lua。安装时找不到二进制包，先核对 Python 位数、版本和批准的包源。离线机可从相同系统和 Python 版本执行 `pip download --only-binary=:all: -r requirements.txt -d wheels`，拷入后加 `--no-index --find-links ./wheels` 安装。只做 Git、SVN、分工或 Jenkins 操作可跳过这两项。

复制一份 [示例配置](assets/profile.example.json) 到 Skill 外。请先替换示例值，包括 Git 本地仓库、Unity 工程、SVN 分支、服号、Jenkins 测试任务、BUG 表和分工表。示例不会连接真实项目。每轮保存独立证据，续跑使用原目录。

```powershell
$qaProfile = "$local/profiles/my-test.json"
if (!(Test-Path $qaProfile)) { Copy-Item -LiteralPath "$skill/assets/profile.example.json" -Destination $qaProfile }
# 编辑自己的 JSON 后继续
$cfg = Get-Content -LiteralPath $qaProfile -Raw -Encoding UTF8 | ConvertFrom-Json
$run = Join-Path $local ("runs/" + (Get-Date -Format yyyyMMdd_HHmmss))
& $py -B -X utf8 "$skill/scripts/check_environment.py" --profile $qaProfile
```

`OK` 只代表本机文件、命令或库能找到。`MISSING` 给出缺项，`NOT_CHECKED` 需在下列步骤联验。`--strict` 会把可选项缺失也记为失败。只检查 Unity 工程可传 `--project $cfg.project`。脚本不联网，不启动 Unity，不输出凭据。

依赖装好后按 [双端预检与离线运行时自检](references/unity.md) 验证中文路径和两套 Lua 运行时。双端联调时另填本机两份工程的参数。

## 2. 接入 Git 和 SVN

[Git for Windows](https://git-scm.com/install/windows) 可用 `winget install -e --id Git.Git`。从 [Apache 列出的发行包](https://subversion.apache.org/packages.html) 安装 Windows SVN，例如 SlikSVN，使用 TortoiseSVN 时勾选命令行组件。用 `Get-Command git.exe,svn.exe -All` 确认实际路径。工程已存在先核实归属。新机从项目提供的正式地址执行 `git clone` 和 `svn checkout` 到空目录，勿把不同分支混在一个工作副本。

在同一个 Windows 账号下完成首次交互认证。Git HTTPS 使用 Git Credential Manager，SSH 走公司登记的密钥和已核验的主机指纹。SVN 先运行 `svn info -r HEAD 工作副本路径`，按组织规则完成认证，核实证书。后台观察器不会弹登录框，不能把密码写在 URL、JSON 或命令行中。

```powershell
git --version
svn --version --quiet
foreach ($repo in $cfg.repos.PSObject.Properties) {
    git -C $repo.Value ls-remote --exit-code origin "refs/heads/$($cfg.branch)"
    if ($LASTEXITCODE -ne 0) { throw "仓库分支或读取权限异常" }
}
svn info --show-item relative-url $cfg.project
svn info --non-interactive -r HEAD --show-item last-changed-revision $cfg.project
```

逐个确认远端返回的是目标分支和 SHA。SVN 的相对 URL 必须等于 `svn_relative`。401、证书异常或路径不符先处理本机授权和工作副本，保留原基线。监测不要求提交权限。

## 3. 安装钉钉 DWS CLI 并登录

已有 `dws` 时先校验 PATH。缺少时安装 [Node.js LTS](https://nodejs.org/en/download)，例如 `winget install -e --id OpenJS.NodeJS.LTS`，在新终端按 [DWS 官方安装方法](https://github.com/DingTalk-Real-AI/dingtalk-workspace-cli) 执行。命令只安装 CLI，想同时安装配套 Skills 可省去 `DWS_NO_SKILLS`。

```powershell
node --version
npm.cmd --version
$env:DWS_NO_SKILLS = '1'
try { npm.cmd install -g dingtalk-workspace-cli } finally { Remove-Item Env:DWS_NO_SKILLS -ErrorAction SilentlyContinue }
Get-Command dws -All
dws auth login --recommend --format json
dws profile list --format json
```

Windows 使用 npm 安装时，若 PATH 只有 `dws.cmd`，分工脚本会在该目录对应的 npm 包中查找 `vendor/dws.exe`。若缺失，检查安装结果及 PATH。

按本机浏览器提示授权。无头机器用 `dws auth login --device --recommend --format json`，国际版仅在登录时加 `--intl`。已有有效会话跳过登录。仅使用唯一的当前组织账号，不在日志保存设备码、令牌和个人信息。登录状态以 `profile list` 中当前组织、有效状态和实际读表结果共同确认。

每轮新建独立表，优先复制同功能旧表。全部旧问题先重点回归，只登记本轮复现与新发现。同一轮续测沿用本轮表。

按 [钉钉操作](references/dingtalk.md) 解析两个链接。BUG 表是钉钉原生在线电子表格 `axls`，分工表按只读电子表格处理。分工表只需读，BUG 表按任务需要开通编辑。读取页签和表头可以验证读权限。只有在获准的测试表写入并回读，才能证明写权限。403 先核实当前组织、文档分享范围和 CLI 授权。未确认回执时先回查原格。

## 4. 自动分工和可选的 Jira 核对

先按在线分工表自动分配，Jira 更新滞后时仍采用表内负责人。只查在线表不需要 Jira 凭据。补查时使用拥有项目浏览权限的账号，核对 [Jira Data Center 工单接口](https://developer.atlassian.com/server/jira/platform/rest/v10002/api-group-issue/) 的版本和访问范围。脚本使用 REST v2，只读工单标题、状态、经办人和转交记录。无需改派 Jira 的权限。填好 `assignment` 后，按 [自动分配修复人员](references/assignment.md) 只读试查，检查功能单、端别、分工行和人员。分工表和 BUG 表必须分开配置。

## 5. Unity MCP 安装和接入

在游戏内优先用 AIBridge，操作编辑器优先用 Unity MCP。可结合命令行、API 和日志核验状态。需要操作窗口时，可[自动切换到 Computer Use](references/unity.md#通用工具策略)，连续截图或录屏均不限次数。

1. 从 `ProjectSettings/ProjectVersion.txt` 确认编辑器完整版本。用 [Unity Hub](https://unity.com/download) 安装同版 Editor 和对应平台组件，检查许可。工程已指定 Android 时同步安装对应平台支持，沿用项目要求的 SDK、NDK 和 JDK。
2. 先看 `Packages/manifest.json`、`packages-lock.json` 和本地包。已有 `com.coplaydev.unity-mcp` 时恢复项目锁定版本。`file:` 引用须相对 manifest 所在目录解析，缺本地包时从同一工程版本补齐。仅在允许新增插件的工程，通过 Package Manager 的 Add package from git URL 填入 `https://github.com/CoplayDev/unity-mcp.git?path=/MCPForUnity#<项目指定版本>`。以 [MCP for Unity 的安装说明](https://github.com/CoplayDev/unity-mcp) 和锁定版本 README 为准。
3. 插件使用 uv 时按 [uv 安装说明](https://docs.astral.sh/uv/getting-started/installation/) 执行 `winget install -e --id astral-sh.uv`。重开终端后验证 `uv --version`、`uvx --version`。Unity 看不到新 PATH 时完整重启 Hub 和 Editor，或在插件中指定已核验的可执行文件。
4. 等编译结束，在 Window → MCP for Unity 选择本地传输，按该版本执行 Start Server 或 Start Bridge。选 Codex 后自动配置，或只合并插件生成的 MCP 服务段。保留其他服务器。重连客户端，选对实例，用 `manage_scene` 的 `get_active` 核对场景与工程。HTTP 接入用客户端 MCP 工具验证。
5. `unity_probe.py scene` 仅给写有 `~/.unity-mcp/unity-mcp-status-*.json` 且支持 `FRAMING=1` 的本机桥使用。状态中的 `project_path` 应指向本工程 Assets。找不到此协议时用 MCP 客户端读场景。多个编辑器先核 PID，不能把 MCP 端口当成 AIBridge 端口。

## 6. 工程 AIBridge 接入

双端先等第一端完成初始化，再启动第二端。保留用户布局。特殊测试环境先核对本轮授权、唯一服号、部署版本和客户端环境标志。共享的服务器地址不能代替逐端核实角色。点击回执缺失先回读目标页面，避免重复触发。

AIBridge 是工程内的 Editor 组件，公开包只含兼容桥接的状态、场景、文本和截图示例，不含游戏内专用登录、上传或输入脚本与操控逻辑。检查 `Assets/Editor/AIBridge` 内的 `AIBridgeJson.cs`、`AIBridgeOps.cs`、`AIBridgeServer.cs` 和配套 meta。若缺失，先核对 SVN 分支及修订，在授权的测试副本按原工程方式恢复整套组件。该分支没有组件时由维护人提供适配版本，先用 Unity MCP 和编辑器日志完成能验证的部分。不要自行向只读工程加 C#。

该实现编译后自动监听本机。需要指定端口时只给新启动的目标进程配置 `AIBRIDGE_PORT`，启动后恢复当前终端原值。默认端口或占用后的顺延端口均以日志为准。按 [Unity 实例绑定](references/unity.md) 找本次启动的 Editor 日志和进程，读取 `[AIBridge] listening on`，核对监听端口归属。双开分别记录每个进程。

```powershell
Get-NetTCPConnection -State Listen -OwningProcess $unityPid | Select-Object LocalAddress,LocalPort
& $py -B -X utf8 "$skill/scripts/unity_probe.py" status --project $cfg.project --pid $unityPid --port $port
```

检查场景、编译和暂停状态。没有监听端口时先查编译错误与组件版本。进程重启后重新绑定，登录后再核实服号与角色。探测通过后仍需验证真实联机和实战。

## 7. Jenkins 环境与权限验证

使用现有测试流水线，无需在验收机安装 Jenkins 服务。先连接公司网络并配置证书信任。使用目标任务的完整根 URL，结尾是 `/`。核对能读到任务名、分支、服号、`BranchExt`、`BuildAppExt`，并确认任务支持「不打包」。脚本只适配 [Jenkins Remote API](https://www.jenkins.io/doc/book/using/remote-access-api/) 的这套参数格式。

在 [Jenkins 权限](https://www.jenkins.io/doc/book/security/access-control/permissions/) 中向管理员核实 Overall/Read、目标任务及父目录的 Job/Read。自动触发另需目标任务的 Job/Build。脚本不继承网页登录。匿名测试任务可直接执行 `--probe`。需要 API Token 时仅对已核实的 HTTPS 站点在当前进程临时设置账号及凭据，密码输入框填 API Token。只读检查如下。

```powershell
$watch = "$skill/scripts/watch_build.py"
$target = @('--profile',$qaProfile,'--run-dir',$run)
$cred = Get-Credential -Message 'Jenkins 用户和 API Token'
try {
    $env:UNITY_QA_JENKINS_ORIGIN = ([uri]$cfg.jenkins).GetLeftPart([UriPartial]::Authority)
    $env:UNITY_QA_JENKINS_USER = $cred.UserName
    $env:UNITY_QA_JENKINS_API_TOKEN = $cred.GetNetworkCredential().Password
    & $py -B -X utf8 $watch @target --probe
} finally {
    Remove-Item Env:UNITY_QA_JENKINS_ORIGIN,Env:UNITY_QA_JENKINS_USER,Env:UNITY_QA_JENKINS_API_TOKEN -ErrorAction SilentlyContinue
    $cred = $null
}
```

读取成功只证明可读。检查该账号是否有当前任务的 Build with Parameters 入口，并按权限清单核准。需要验证实际构建时，复用下一次获准的正常构建，在相同的凭据作用域内按 [打版与更新](references/build.md) 运行，核对队列、参数、版本与构建结果。不为试权限额外打版。匿名提交使用同一会话的 crumb，标准 API Token 模式遵循 [Jenkins CSRF 规则](https://www.jenkins.io/doc/book/security/csrf-protection/)。401、403、重定向或证书错误均先排查授权。回执不明确先查队列，禁止重复提交。
