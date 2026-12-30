# 钉钉原生在线电子表格

功能测试、验收和 BUG 登记统一使用钉钉原生在线电子表格 `axls`，配合本机 `dws sheet`。分工表按只读电子表格处理。文字文档 `adoc`、在线文档内嵌表和多维表都不用于本流程，它们的命令与 `axls` 不同，不要混用。用户说创建一个在线文档发送到群时，按新建电子表格处理，不改成文字文档或内嵌表。

优先读当前安装的钉钉电子表格说明。只有文档技能时从 dws 安装包找 `share/skills/references/products/sheet.md`。遇到参数差异用 `dws schema --cli-path "sheet range update" --compact -f json` 这类具体命令核对。选当前组织唯一账号，同一 profile 完成读写。按 CLI 的权限和确认要求操作。

## 认表与复用

已有表先用 `dws drive info --node $cfg.sheet.url --format json` 核对用户提供的节点链接。若为 dlink，取返回的 `result.fileId` 传给 `dws doc info --node $entryId --format json`，按 `linkSourceInfo.nodeId` 逐跳查到 axls，防止循环。将目标设为 `$node`。电子表格直链 `/spreadsheetv2/` 按原样使用。`dws sheet +list-sheets --node $node --format json` 唯一匹配标题 BUG，取实际 `$sid`，不按上次行号或页签位置写。多个同名候选先核实，避免另建副本。

新一轮一律建新表。同一轮换版、续测才继续用本轮表。明确复用链接先解析类型、表名、页签和表头，冲突时只说明一次，让用户选择提供正确的本轮表链接续测或新建。

## 新建表与副本

先核实同功能旧表。优先复制，将旧表全部 BUG 原样存入本轮私有重点回归清单，包含已通过、修复中和待复测的项目。先按旧步骤和最新要求逐项验证。仅本轮重新复现和新发现的 BUG 登记到新表，只有本轮的进度随复验更新。

复制命令与参数以当前安装版本的说明为准。先用 `dws schema --compact -f json` 核对当前版本可用的命令，再照实际参数执行，不凭印象拼参数。

副本必须是独立新节点。对比节点标识与旧表不同，确认不是旧表的别名、快捷方式或引用，后续读写都落在副本上。

副本只清旧内容。清掉旧问题行和旁列里的旧备注，保留单 BUG 页、七列表头、冻结首行、行列尺寸、换行、颜色、四档进度下拉和双向居中。清理只作用于副本，旧表保持原样。

保存本轮建表回执和真实表格 ID，续测时按 ID 查重，禁止对已登记内容的表再次清空。

确认没有同功能旧表可复制时，才新建新表。以 PowerShell 7 为例，依次执行，保存每一步真实回执。创建超时先查结果，不重发创建。`$tableName` 用本轮功能名加「BUG 验收」。

```powershell
$header = '[["编号","问题","复现步骤","实际表现","预期表现","进度","修复人员"]]'
dws sheet create-with-data --name $tableName --values $header --format json
# 从上条回执取 $node、$sid，缺少 sheet ID 时再列工作表。新表只有一个默认页时将它改名。
dws sheet update --node $node --sheet-id $sid --name BUG --frozen-row-count 1 --format json
dws sheet range set-style --node $node --sheet-id $sid --range A1:G1 --font-weight bold --bg-color '#375B89' --font-color '#FFFFFF' --h-align center --v-align middle --format json
```

新表只建一个 BUG 页。已有额外页签先核实归属，避免误删。编号沿用前缀和历史最大序号，留空号，勿按行数重新编号。B 是一句话问题，C 交代必要前提和步骤，D 写版本、验证方式、实际结果和必要证据，E 写可以验收的预期，F 是进度，G 是修复人员。按 [自动分配修复人员](assignment.md) 以当版钉钉分工表为准，必要时补查 Jira。先取 `$owner`，新增时一起写入，复测只补确实为空的 G 格。截图先检查脱敏，避免将本地路径当作同事可以打开的附件。只在需要时按 `sheet-media-image.md` 添加已获准上传的图片。

## 读写示例

`resolve_owner.py` 只对只读超时再查一次，先 45 秒，第二次最多 75 秒。Windows 上 `sheet info`、`sheet csv-get` 优先通过 PowerShell 7 用同一程序和原参数重读。没有 PowerShell 7 时直接启动原程序重读。权限错误、截断、两次超时或结果不完整时停止写入，核对登录身份和原表，按实际需要缩小范围只读复查。复制、创建、清空、写入、授权或发送回执不明，先查实际结果，禁止盲目重试。

1. `dws sheet info --node $node --sheet-id $sid --format json` 确认数据边界，按实际范围给 `$last` 赋值。先读完整编号列和目标行，不能因截断漏掉历史编号。`csv-get` 的 `[row=N]` 是行标，正文可能有引号、逗号、换行。检查 `success`、`hasMore`、`returnedRange` 和 `truncationReasons`。分段读或用 `+read` 处理超限。
2. 相同功能、步骤和现象更新原编号。新问题复现后才新增，不能拿默认行为或无关旧 UI 凑数。代码与配置问题可登记，写明真实运行过的最小复现或有确定性证据的差异。纯怀疑留在本地待查。同一轮中已复现的问题保留进度。未证实、重复或用户明确排除的记录按当次清理范围操作。
3. 恢复读取后，先核对当前组织、账号、本轮表格 ID 和唯一 BUG 页签 ID。新增前读完整编号列，确认编号未占用，再回读预计追加行 A:G，确认七格都空。缺行、截断或一次查询超时都不能当空行。新增只 append 一次。复测按唯一编号重读整行，优先只改 D、F，先核对证据写入成功再改进度。有人已改时重新合并。
4. 写入超时或回执不明，保留本次请求和已有回执，核对原账号的授权状态与表格 ID，再按编号找实际行，逐格核对 A:G 和证据。唯一且一致才记为已写。缺行、重复或内容冲突时标为待核实，禁止重发、换账号补写或覆盖他人改动。凭据只在本机使用。

```powershell
dws sheet csv-get --node $node --sheet-id $sid --range "A1:G$last" --format json
# 新增前单独核对预计追加行，确认七格均空。未读到完整区域就停。
$next = [int]$last + 1
dws sheet csv-get --node $node --sheet-id $sid --range "A$($next):G$next" --format json
# 使用单行七列的二维字符串数组。追加一次后按编号回读 A:G，核对每格。
$values = ConvertTo-Json -InputObject @(,@($id,$issue,$steps,$actual,$expected,'待处理',$owner)) -Compress
dws sheet append --node $node --sheet-id $sid --values $values --format json
# 复测时 $row 来自刚回读的编号。每次改格使用该格对应的 $value。
dws sheet csv-get --node $node --sheet-id $sid --range "A$($row):G$row" --format json
$one = ConvertTo-Json -InputObject @(,@($value)) -Compress
dws sheet range update --node $node --sheet-id $sid --range "$col$row" --values $one --format json
dws sheet csv-get --node $node --sheet-id $sid --range "A$($row):G$row" --format json
```

新表或新增行缺下拉、样式时，`$first`、`$last` 限定本次范围。已有下拉先用 `get-dropdown` 核对并保留同类颜色。钉钉纵向居中用 `middle`，导出 Excel 后对应 `center`。尤其要核查写回绿色「已通过」后的对齐。

```powershell
$states = '[{"value":"待处理","color":"#FFE8B8"},{"value":"修复中","color":"#D9EBFF"},{"value":"待复测","color":"#E7DCFF"},{"value":"已通过","color":"#CEF2DE"}]'
$range = "F$($first):F$last"
dws sheet set-dropdown --node $node --sheet-id $sid --range $range --options $states --format json
dws sheet range set-style --node $node --sheet-id $sid --range "B$($first):E$last" --word-wrap autoWrap --v-align middle --format json
dws sheet range set-style --node $node --sheet-id $sid --range "F$($first):G$last" --h-align center --v-align middle --format json
dws sheet get-dropdown --node $node --sheet-id $sid --range $range --format json
```

## 回归判定

|情况|处理|
|---|---|
|首次稳定复现、修复后仍复现|待处理。补充实际构建、步骤和失败证据，保持同一编号。|
|负责人正在修复|保留修复中。不要根据提交标题猜状态。|
|已有修复，等待新版、环境或完整验收|待复测。只有缺条件且无修复依据时保留原值。|
|目标版本按原标准通过|已通过。写清真实联机、Unity 模拟或纯逻辑验证的边界。|
|新提交影响已通过问题|加入回归候选。确实回归后才重新打开。|

示例实际表现可写「【联机 · 构建 #N】A 邀请 B 的分身。B 上线空闲，A 看到了气泡，分身仍在队。B 接受后原队伍换成本人，气泡消失。」没有真人配合时，明确写已验证到哪一步。

## 分享到群

只有使用者明确获准群分享时才做这一步。先核三件事再动手。群 ID 唯一，能对应到明确的目标群。同群已有该表的旧授权时先核旧授权的表和范围。协作需要确实存在，例如需要他人在群里跟进本轮结论。任一项不成立就不分享。

按授权范围核实同群旧表和本轮表的权限。协作群默认 EDITOR，明确指定只读时用 READER。若授权范围允许且回读误为只读，在本轮表更正后再核实。不得扩大分享范围。

通过群成员的 CONVERSATION 类型、群 ID 与角色回读核实。先核对本机 CLI 的权限命令和参数。在支持成员列表的版本用 `--members` 和  `--notify=false` 静默授权，避免另发通知。

群里只发一条链接，不重复发，也不附带其他内容。发完回查三项。群消息确实存在，链接指向目标表，表格真实标识与本地 `$node` 一致。

回执不明时先查群消息和授权状态，不盲目重发。链接错群或错表时不发送，先停下并说明。

分享空表前先回读四项。类型是原生在线电子表格，名称与本轮一致，全表无残留旧数据，格式保留单页、七列、下拉和居中。

分享与授权用到的命令和参数以当前安装版本的说明为准，同样先查可用命令再执行，不凭印象拼参数，也不假设某个开关一定存在。

## 本机核验

按 [回执示例](../assets/delivery.example.json) 在私有目录填写分步真实回执，协作平台的可信域名由组织确认，勿从待发链接推定。示例仅供离线测试。使用 `python -B scripts/bug_delivery.py 阶段 --receipt 本轮回执.json`。复制模式追加 `--source 旧表.xlsx --archive 重点回归.json`。每次回读包含节点、导出来源、完整范围、格式和单选下拉。脚本不发消息、不改在线数据。

- 按 `plan` 检查是否新建或复制。复制前用 `archive` 生成独立清单，禁止覆盖。执行 `before-clear --xlsx 副本.xlsx` 核对两个节点及完整导出，成功后才允许清副本内容。跳过复用表的清空步骤。
- `check --xlsx 新表.xlsx` 先验证空表和保留的格式。在用户明确授权时核验唯一群、同群旧表权限、实际角色和已发消息，用同一方式检查 `share`，发后用 `sent` 复核唯一消息 ID、群、链接和表格 ID。不得把本地回执当作线上查询。
- `review --source 旧表.xlsx --archive 重点回归.json --outcomes 回归结果.json` 搭配同一份 `--receipt` 汇总复现、通过、阻塞、未测。私有格式示例 `{"sourceId":"old-sheet","results":{"T-1":{"status":"通过","version":"v2","evidence":"记录位置"}}}`。未填编号保留为未测，阻塞补 `reason`。

## 导出复核

在本轮独立证据目录用新文件名导出。`$last` 覆盖表尾，CLI 完整回读从 A1 开始。仅需查行可只传 `--reply`。若只有部分范围，不能据此汇总整表。`--owner` 可重复传入以筛候选，并结合提交路径、功能单和编号补齐跨端项。

```powershell
dws sheet export --node $node --output ./bugs.xlsx
dws sheet csv-get --node $node --sheet-id $sid --range "A1:G$last" --format json | Set-Content -Encoding utf8 ./reply.json
& $py -B -X utf8 "$skill/scripts/audit_sheet.py" --xlsx ./bugs.xlsx --reply ./reply.json --owner $owner
```

工具检查单页、七列、缺值、重复编号、进度、四档下拉、F 列水平垂直居中及两份数据的一致性。输出 candidates 是待复测与指定修复人员、指定编号的并集。若有问题，先查并发修改、分页、导出延迟和原始格式。脚本只读，无自动修表动作。

## 给原 BUG 补日志

按[日志流程](bug-logs.md)将定位短句追加在同一编号 D 列「实际表现」末尾。写前重新读行，按编号重新定位，保留手工内容、进度和修复人员。相同批次只更新同一条，写后再读。仅有客户端提示时写「客户端提示成功，后台待核验」。未传、部分成功或查不到要写明，不得凭上传结果标记 BUG 已通过。勿贴裸日志、账号、凭据或仅指向查询首页的链接。
