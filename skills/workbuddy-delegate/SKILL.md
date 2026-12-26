---
name: workbuddy-delegate
description: 用腾讯 WorkBuddy CLI（codebuddy）登录、选模、派单、续办和验收。适用于用户点名 WorkBuddy、要求多模型分工，或项目约定委派巡检、查表、批量执行及创作初稿时。Codex 负责决策与独立验收，亲自修改并复验需要打磨的初稿。
---

# WorkBuddy 模型分工与验收

用户可在任意项目点名 `$workbuddy-delegate`，例如「用 WorkBuddy 比对两份配置，你核对后告诉我哪些改动影响开放条件」。首次使用由账号持有人完成浏览器授权。已登录时直接按下文分工。

## 先定分工，再选模型

先看用户当次指定的执行方、模型和交付方式。用户说「你自己做」或上下文明确要体验当前 Codex 模型时，Codex 直接制作。用户说「用新模型」时先结合上下文确认指的是哪一端，不自行换成某个 WorkBuddy 模型。用户只描述需求时，由 Codex 决定是否派单和选用哪个模型。

| 任务 | 谁负责 | 完成条件 |
|---|---|---|
| 短查询、简单计算、小范围调整、交接上下文成本高的工作 | Codex 直接做 | 核对原始依据或实际效果 |
| 需求分析、系统设计、数值平衡、创意方向、跨端根因与最终定稿 | Codex 主导，可委派取证、复算、枚举反例 | Codex 核对关键假设，作出判断并说明依据 |
| 巡检、工程更新、批量比对、按已定清单改配置或文档 | WorkBuddy 按明确范围执行 | Codex 独立核对结果，合格即可交付 |
| 需要反复打磨的动效、视觉、交互、玩法体验或文案 | Codex 定成品标准。委派时用 `-Draft` 获取可编辑初稿 | Codex [亲自评审、实质修改和复验](#初稿评审与亲自修改)，初稿已满足清单也照做 |

复杂任务按环节分工。例如平衡调整中，Codex 确定公式和目标，WorkBuddy 枚举边界，Codex 复算并定值，再委派已确认的改表工作。只并行处理互不依赖且写入范围不重叠的任务。批量制作、方向未定或首次使用新工具时先验一个代表性样本。已有定时任务沿用原安排。

## 项目专用流程

项目已有专用工具或交付约定时沿用原入口。下面以配置表和协作文档为例，按实际项目授权和工具执行。

- **配置与提交**。Codex 核实工程、分支、表、Sheet、行或 TID、字段和目标值，WorkBuddy 按清单执行。提交须有当次授权，使用限定文件和中文备注的专用 SVN MCP。Codex 回读 `svn log -v` 与 `svn status`，核对修订号、实际路径、备注和剩余改动。
- **同事实现说明**。Codex 明确接收方动作、配置位置和验收方法。WorkBuddy 创建钉钉在线文档，同一需求更新原文。Codex 回读正文、表格和链接。需要打磨文案时，先完成初稿修改再写入交付文档。

## 首次安装和登录

1. 将完整的 `workbuddy-delegate` 文件夹放入当前用户的 Codex 技能目录 `~/.codex/skills/`（设置了 `CODEX_HOME` 时用其下的 `skills/`）。新开 Codex 聊天，输入 `$workbuddy-delegate`。安装包中应能直接找到 `workbuddy-delegate/SKILL.md`。
2. 在终端运行 `codebuddy --version` 和 `codebuddy --help`。没有此命令时，有 Node.js 和 npm 的用户可运行 `npm install -g @tencent-ai/codebuddy-code@2.189.0`。已有 pnpm 的用户可直接运行下方命令，后续将示例中的 `codebuddy` 替换成相同启动命令。没有包管理器可按腾讯指南安装当前系统的原生 CLI。[腾讯安装指南](https://www.codebuddy.cn/docs/cli/installation)

   ```sh
   pnpm --package=@tencent-ai/codebuddy-code@2.189.0 dlx codebuddy --version
   ```

3. 在自己可操作的终端运行 `codebuddy`（pnpm 用户运行 `pnpm --package=@tencent-ai/codebuddy-code@2.189.0 dlx codebuddy`）。按账号选择国内站、国际站或企业专属域，按 Enter，在浏览器登录并授权。浏览器没有自动弹出时，打开终端给出的登录链接。授权完成后回到原终端，输入 `/model list` 查看本账号的模型 ID，再退出交互会话。凭据由 CLI 自己保管。[腾讯登录指南](https://www.codebuddy.cn/docs/cli/quickstart)
4. 让 Codex 用下节派单入口发「只回复 WB_OK」。检查同一会话成功返回 `WB_OK`，确认 Codex 所在的用户、终端环境和所选模型能实际调用。已登录的机器可直接从此步开始。认证过期时，在运行任务的同一操作系统用户下重复第 3 步。

希望项目默认采用本流程时，可在项目 `AGENTS.md` 中写「使用 `workbuddy-delegate`。Codex 负责决策和验收，常规批量执行交给 WorkBuddy，需要打磨的初稿由 Codex 亲自修改并复验。」

## 派单

1. 在实际工作目录核对分支、输入和已有改动。文件名用引号标出。先确认执行端能读取正文，目录清单、文件名和缩略图只能用于定位。跨目录或格式受限时，改到正确目录，或给出已授权的最小摘录、行号、关键帧及来源。需要专用编辑器、在线会话或受限提交工具时，按项目对应流程执行。
2. 用与派单相同的 CLI 入口查看 `--help` 的 `--model`，必要时用 `/model list` 核对。用户限定模型不可用时说明原因。可自行选模时按交付目标替换并说明。相同环境的一批独立任务可共用本次查询，遇到模型错误再刷新。[按交付物选择候选模型](references/models.md)
3. 明确写入范围、交付位置和验收条件。修改前保留可比较的原始状态。外发、提交、推送只按已有授权执行。要求读不到输入或无法完成时首行写 `BLOCKED`，随后说明缺口、已执行动作和剩余项。

比对配置时可按实际口径改写下面的任务。

> 只读「旧版.csv」「新版.csv」，按 TID 和区服联合匹配，空值与 0 分开。重复键单列，排除后列出增、删、改、未变数量和修改前后值。只将直接改变判定结果的原文冲突列为待确认，附行号。读不到原文时首行写 BLOCKED，列出缺少的输入。

### PowerShell 派单入口

从本次加载的 Skill 目录定位 `scripts/dispatch.ps1`。以下示例从项目根目录执行，项目版优先。若在子目录或其他位置启动，将 `$dispatch` 指向实际加载的技能脚本，`$project` 指向目标工作目录。

```powershell
$skillRoot = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path ~ '.codex' }
$project = (Get-Location).Path
$dispatch = Join-Path $project 'skill/workbuddy-delegate/scripts/dispatch.ps1'
if (-not (Test-Path -LiteralPath $dispatch -PathType Leaf)) {
    $dispatch = Join-Path $skillRoot 'skills/workbuddy-delegate/scripts/dispatch.ps1'
}
$launcher = 'pnpm'  # 与查询模型的入口一致。使用原生 CLI 时填 'codebuddy'
$model = 'hy4flash-free'  # 换成本账号清单中的模型
$id = [guid]::NewGuid().ToString()
& $dispatch -Project $project -Launcher $launcher -Model $model -SessionId $id -Task '只回复 WB_OK' -ReadOnly
```

每个独立任务生成新 ID，发单前记住目录、模型和 ID。脚本优先使用已安装的 `codebuddy`，缺少时使用指定版本的 pnpm 入口。用 pnpm 登录或核对模型时传 `-Launcher pnpm`。

- `-ReadOnly` 仅开放 Read、Glob、Grep 并隔离其他 MCP，适合文件取证。与自定义工具及编辑参数互斥。
- `-Draft` 标记需要 Codex 接手打磨的初稿。派单写明参考、已定约束、可编辑源稿和检查方式，文件产出配合 `-ExpectedFile`。续办同一初稿时继续传 `-Draft`。脚本按传入的 `-Model` 执行，选模由 Codex 在派单前完成。
- 已授权的普通文件定点修改可用 `-Tools Read,Edit -Allow Read,Edit -AcceptEdits -ExpectedFile '配置.json','说明.md'`。创建文件按需加 Write。`-AcceptEdits` 对这次调用自动接受编辑，`-ExpectedFile` 用于检查预期的文件变化，路径相对 `-Project` 解析。仍须独立核对改动范围。项目专用写表或提交工具按其自身入口调用。

同一任务需要补充或返工时，在原目录复用原模型和 ID，保留任务需要的工具授权。下面演示如何追问一次只读核对的依据。

```powershell
& $dispatch -Project $project -Launcher $launcher -Model $model -SessionId $id -Resume -ReadOnly -Task '补充上一轮结论所依据的文件名和行号。'
```

派发截图动效时，若 `Read` 只返回图片路径或查看工具的提示，说明执行端尚未看到画面。可由 Codex 先看原图，给出画幅、起止坐标、原文案、遮挡区和可复用的清晰素材，让初稿按这些信息引用原图。验收时从真实入口播放，尤其核对调试提示、旧按钮和已烘焙连线有没有残留。

例如在已授权的独立预览目录制作动效初稿，先确认参考图存在、输出名空闲且模型可用。将 `$project` 指向预览目录，沿用上方的 `$dispatch` 和 `$launcher`。

```powershell
$draftId = [guid]::NewGuid().ToString()
$brief = '按 reference.png 制作居中入场动效。旧画面退净，左右头像同步弹开，光效避开匹配度。仅新建 preview-draft.html，保留可调参数，支持正常播放、半速和拖动。'
& $dispatch -Project $project -Launcher $launcher -Model minimax-m4 -SessionId $draftId -Draft -Task $brief -Tools Read,Write -Allow Read,Write -AcceptEdits -ExpectedFile 'preview-draft.html'
```

### 其他终端

在目标目录运行等价 CLI。下面是 Bash 示例，模型 ID 取自当前账号，UUID 先保存以便中断后续办。

```bash
model=hy4flash-free
id=$(uuidgen)
printf '%s\n' "$id"
codebuddy -p '只回复 WB_OK' --model "$model" --session-id "$id" --tools Read --strict-mcp-config --output-format json
codebuddy -p '复述上一轮回复' --model "$model" --resume "$id" --tools Read --strict-mcp-config --output-format json
```

直接调用 CLI 时检查退出码、JSON 对象或数组末条 `type=result` 的会话 ID、`is_error=false`、非空正文、权限拒绝及产物前后差异。只提取必要证据，避免展示整段会话和凭据。

## Codex 验收

先核对回执与实际产物。脚本检查会话、执行结果、权限和预期文件变化，质量由 Codex 判断。

| 回执状态 | 下一步 |
|---|---|
| `pending_review` | 常规任务等待验收。核对原始证据、实际差异和授权范围。 |
| `pending_refinement` | 初稿等待 Codex 接手。保留初稿，完成下面的评审、修改和复验。 |
| `needs_attention` | 查看 `issues` 和正文，核实权限拒绝、阻塞、文件缺失、为空或未变化的原因。只在常规任务中允许原件核实达标后直接交付。若 `requires_refinement` 为真，排除异常后仍须亲自修改。 |

会话编号不符、CLI 报错或回执无效时脚本直接报错。先核查原会话和已有产物，避免重复操作。

### 初稿评审与亲自修改

凡需反复打磨的委派任务都执行以下步骤，包括遗漏 `-Draft`、修复异常后续办或通过其他入口收到的初稿。

1. **定标准。** 派单前根据用户最新反馈和参考，明确成品应达到的效果及检查方法。保留可对照的初稿。
2. **看实物。** Codex 亲自打开或运行初稿，按用户要求和自己的专业标准判断。即使初稿通过清单检查，也要找出能提升体验或表达的具体改进点。
3. **亲自改。** Codex 在授权范围内直接修改源稿或成品，必要时重新生成。仅提意见、让 WorkBuddy 返工、改名或转格式均不能代替这一步。补齐缺失素材后仍由 Codex 完成最终修改。
4. **复验后交付。** 对照初稿检查修改是否有效，从用户实际入口复验最终交付件。未达标时由 Codex 继续修改并复验。只交付达标版本，简述亲自改动和验证结果。

例如奇遇入场动效，先以正常速度查看完整转场，再逐帧核对旧界面是否退净、起点是否居中、左右头像是否同步。Codex 亲自调整节奏或视觉表现后，重播导出的视频和交互预览，检查收尾与原图的一致性。

### 各类交付物的核验

- 数据或配置打开原始输入，核对键、空值、重复项、边界和实际差异。关键数值独立复算，核对未授权范围有无额外改动。
- 文档打开交付件，回读正文、表格和链接。程序或原型从正常入口执行关键流程，视觉和动效按实际展示尺寸走查。
- 已授权提交的任务，查看真实版本记录、文件清单与差异。需要实机或双端验证时，写清已验证的环境及仍待验证的项目。

## 返工和收尾

- 从 WPS 的 `Range.Text` 生成临时摘录时，先将 CRLF、单独的 CR 和手动换行符（VT）统一为 LF，按行回读末章。若 Read 只返回超长单行的开头，修正摘录后用原会话号和 `-Resume` 续办，保留原文档。

- 输入或权限受限时，先修复路径、格式或必要工具的授权。超时、会话异常、执行进度不明时，先查原进程、会话、文件与操作记录，只续办剩余部分。
- 常规执行任务有偏差时，在原会话指出实际结果、预期和复验方法。同一缺陷经一次针对性返工仍在时，换验证方法或由 Codex 在已有权限内接手。项目规定执行方或专用工具的操作仍走原流程。
- 交付时逐项说明 WorkBuddy 做了什么、使用的模型、Codex 实际核验了什么及结果。初稿还要写明亲自改了什么、复验后的效果。给出成品位置和待实机确认项。用户只需决定会改变目标、授权或既定取舍的问题。
- 模型以每次回执为准。`requested_model` 与 `reported_model` 不同时分别列出。缺少后者时只写请求 ID，未实际派单的任务标为 Codex 自行完成。保留会话号供续办，无需向用户展示整段日志或凭据。
