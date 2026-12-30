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

只在核验通过的新副本清旧内容，保留原表。七列模板从 H1、八列模板从 I1、九列模板从 J1 起核对表头旁注，确认是旧备注后按实际范围清除。检查隐藏行列、公式、旧图片、评论及批注。不要删行、清格式、另建回归页或覆盖协作者内容。已开始登记的副本不可再清。

**仅七列副本插一次 C。** `before-clear` 返回 `columns=7` 时，清理后重新完整导出副本 `cleared-seven.xlsx`，核对建表回执与新节点并执行下列步骤。八列副本直接到插 F，九列副本跳过所有插列。每个写动作都要单独回读，超时先查列位置和实际内容。

```powershell
# $check 指向 scripts/bug_delivery.py，@inputs 传本轮 --receipt、--source 和 --archive。
$step = & $py -B -X utf8 $check before-insert @inputs --xlsx ./cleared-seven.xlsx | ConvertFrom-Json
if ($LASTEXITCODE -or $step.insertBefore -cne "C") { throw '仅可扩展清空后的七列新副本' }
$proof = Get-Content -Raw $receipt | ConvertFrom-Json
if (!$node -or !$sid -or $node -ne $proof.createdId -or $node -ne $proof.target.id -or $node -eq $proof.source.id) { throw '核对副本' }
dws sheet insert-dimension --node $node --sheet-id $sid --dimension COLUMNS --position C --length 1 --format json
```

回读 A1:H1，确认 A、B 没变，C 为空，原来的 C:G 已移到 D:H。核对本轮专用副本后，分别填表头、调整列宽，沿用相邻表头的字色、底色和对齐。

```powershell
dws sheet range update --node $node --sheet-id $sid --range C1 --values '[["问题截图"]]' --format json
if ($LASTEXITCODE) { throw '先查 C1，不重复写' }
dws sheet update-dimension --node $node --sheet-id $sid --dimension COLUMNS --start-index C --length 1 --pixel-size 208 --format json
```

**八列副本补 F。** 七列副本补完 C 也会走到这里。先回读确认八列表头、C 为问题截图、F 为预期表现。对实际清空的副本重新导出 `cleared-eight.xlsx`。检查结果只能用一次，超时先查实际列，不能重复插入。

```powershell
$step = & $py -B -X utf8 $check before-insert @inputs --xlsx ./cleared-eight.xlsx | ConvertFrom-Json
if ($LASTEXITCODE -or $step.insertBefore -cne "F") { throw '先核实清空后的八列副本' }
$proof = Get-Content -Raw $receipt | ConvertFrom-Json
if (!$node -or !$sid -or $node -ne $proof.createdId -or $node -ne $proof.target.id -or $node -eq $proof.source.id) { throw '核对副本' }
dws sheet insert-dimension --node $node --sheet-id $sid --dimension COLUMNS --position F --length 1 --format json
if ($LASTEXITCODE) { throw '核实实际列位置，勿重复插入' }
dws sheet csv-get --node $node --sheet-id $sid --range A1:I1 --format json
```

确认 A:E 不变、F 为空、原 F:H 已移到 G:I 后，单独执行 `dws sheet range update --node $node --sheet-id $sid --range F1 --values '[["LOG地址"]]' --format json`。回读表头，调整新列宽度以完整显示脱敏标题。F 不得继承进度下拉。

保留单 BUG 页、首行冻结、原列宽行高、换行、颜色和成员权限。按实际回读填 `source.acl`、`target.acl`，含节点、完整标记和全部成员的类型、ID、角色。核实变更授权后再处理目标群，分享前重读完整 `share.acl`。`dropdown.column` 按源表七、八、九列分别填 F、G、H。新表从 H2 到预设末行核对四档单选、颜色和水平垂直居中。I 为修复人员，沿用原表普通文本。原模板另有人员下拉时才同步到 I，按真实选项和颜色填源、目标 `ownerDropdown`，字段结构同 `dropdown`。无下拉留空。

保存本轮建表回执和真实表格 ID，续测时按 ID 查重，禁止对已登记内容的表再次清空。

确认没有同功能旧表可复制时，才新建新表。以 PowerShell 7 为例，依次执行，保存每一步真实回执。创建超时先查结果，不重发创建。`$tableName` 用本轮功能名加「BUG 验收」。

```powershell
$header = '[["编号","问题","问题截图","复现步骤","实际表现","LOG地址","预期表现","进度","修复人员"]]'
dws sheet create-with-data --name $tableName --values $header --format json
# 从上条回执取 $node、$sid，缺少 sheet ID 时再列工作表。新表只有一个默认页时将它改名。
dws sheet update --node $node --sheet-id $sid --name BUG --frozen-row-count 1 --format json
dws sheet range set-style --node $node --sheet-id $sid --range A1:I1 --font-weight bold --bg-color '#375B89' --font-color '#FFFFFF' --h-align center --v-align middle --format json
```

新表只建一个 BUG 页。已有额外页签先核实归属，避免误删。编号沿用前缀和历史最大序号，留空号，勿按行数重新编号。B 是一句话问题，C 放问题截图，D 交代前提和步骤，E 写版本、验证方式和实际结果，F 放已核验的受限日志链接，G 写预期，H 是进度，I 是修复人员。按 [自动分配修复人员](assignment.md) 以当版钉钉分工表为准，必要时补查 Jira。先取 `$owner`，新增时一起写入，分配时只补确实为空的 I 格。截图先检查脱敏，避免将本地路径当作同事可以打开的附件。只在需要时按 `sheet-media-image.md` 添加已获准上传的图片。

## 问题截图

C 列允许留空或插入单元格图片。不要填路径、链接、占位文字或浮图。核对表格、页签、唯一编号、问题和原图来源，确认图片可分享、无敏感内容。用新文件名留存本轮回读，别用 openpyxl 保存原导出。`csv-get` 返回空串也可能有图。追加前同样要用 `raw_value` 读预计行的 C 格，确认有效的空单元格，任何不明回执都保留现场。

```powershell
# $row 来自刚刚按唯一编号定位的行。导出和单格回读必须属于同一张表。
$audit = "$skill/scripts/audit_sheet.py"
$cell = "C$($row):C$row"
dws sheet range read --node $node --sheet-id $sid --range $cell --value-render-option raw_value --format json | Set-Content -Encoding utf8 ./before.json
if ($LASTEXITCODE) { throw '先核实截图格' }
dws sheet export --node $node --output ./current.xlsx
if ($LASTEXITCODE) { throw '先核实导出' }
$state = & $py -B -X utf8 $audit --xlsx ./current.xlsx --image-id $id --image-raw ./before.json | ConvertFrom-Json
if ($LASTEXITCODE -or $null -eq $state.image.present) { throw '先核对原行' }
```

只在已有上传授权、`present=false`、再次核实编号和空格后补图。按原图比例适配现有行高和列宽，下面以 208 像素列宽内的 192 × 102 图片为例。已存在原图就保留，不能重传。上传回执不明确时先回读。

```powershell
if ($state.image.present -ne $false -or $state.image.cell -ne "C$row") { throw '禁止覆盖' }
dws sheet write-image --node $node --sheet-id $sid --range $cell --file $original --width 192 --height 102 --format json
```

重新定位同一编号，单格回读和导出分别存为 `after.json`、`after.xlsx`。在 `cells[0][0].richText.texts` 核对 `type=image`、`resourceId` 及尺寸。执行 `& $py -B -X utf8 $audit --xlsx ./after.xlsx --image-id $id --image-raw ./after.json --original $original`，比对导出图片和原图字节。仅更新 E、F、H 或 I 时改用 `--image-before ./before.json` 替代 `--original $original`，核实图片和尺寸未变，并核对其余字段。

原生图片导出可能是带 `vm` 的 `#VALUE!`。工具按元数据、富值、内部关系和媒体文件逐层核实，只有链路有效才将该错误值识别为图片。普通错误、缺失文件、外链、未知富文本或无法核实的空格要人工复查。

## 读写示例

`resolve_owner.py` 只对只读超时再查一次，先 45 秒，第二次最多 75 秒。Windows 上 `sheet info`、`sheet csv-get` 优先通过 PowerShell 7 用同一程序和原参数重读。没有 PowerShell 7 时直接启动原程序重读。权限错误、截断、两次超时或结果不完整时停止写入，核对登录身份和原表，按实际需要缩小范围只读复查。复制、创建、清空、写入、授权或发送回执不明，先查实际结果，禁止盲目重试。

1. `dws sheet info --node $node --sheet-id $sid --format json` 确认数据边界，按实际范围给 `$last` 赋值。先读完整编号列和目标行，不能因截断漏掉历史编号。`csv-get` 的 `[row=N]` 是行标，正文可能有引号、逗号、换行。检查 `success`、`hasMore`、`returnedRange` 和 `truncationReasons`。分段读或用 `+read` 处理超限。
2. 相同功能、步骤和现象更新原编号。新问题复现后才新增，不能拿默认行为或无关旧 UI 凑数。代码与配置问题可登记，写明真实运行过的最小复现或有确定性证据的差异。纯怀疑留在本地待查。同一轮中已复现的问题保留进度。未证实、重复或用户明确排除的记录按当次清理范围操作。
3. 恢复读取后，先核对当前组织、账号、本轮表格 ID 和唯一 BUG 页签 ID。新增前读完整编号列，确认编号未占用，再回读预计追加行 A:I，确认九格都空。缺行、截断或一次查询超时都不能当空行。新增只 append 一次。复测按唯一编号重读整行，优先只改 E、H，先核对证据写入成功再改进度。有人已改时重新合并。
4. 写入超时或回执不明，保留本次请求和已有回执，核对原账号的授权状态与表格 ID，再按编号找实际行，逐格核对 A:I 和证据。唯一且一致才记为已写。缺行、重复或内容冲突时标为待核实，禁止重发、换账号补写或覆盖他人改动。凭据只在本机使用。

```powershell
dws sheet csv-get --node $node --sheet-id $sid --range "A1:I$last" --format json
# 新增前单独核对预计追加行，确认九格均空。未读到完整区域就停。
$next = [int]$last + 1
dws sheet csv-get --node $node --sheet-id $sid --range "A$($next):I$next" --format json
dws sheet range read --node $node --sheet-id $sid --range "C$($next):C$next" --value-render-option raw_value --format json
dws sheet range read --node $node --sheet-id $sid --range "F$($next):F$next" --value-render-option raw_value --format json
# 先核对 C、F 的 raw_value 确实为空。使用单行九列的二维字符串数组。追加一次后按编号回读 A:I，核对每格。
$values = ConvertTo-Json -InputObject @(,@($id,$issue,'',$steps,$actual,'',$expected,'待处理',$owner)) -Compress
dws sheet append --node $node --sheet-id $sid --values $values --format json
# 复测时 $row 来自刚回读的编号。每次改格使用该格对应的 $value。
dws sheet csv-get --node $node --sheet-id $sid --range "A$($row):I$row" --format json
if ($col -cnotin @("E","H")) { throw "复测只改实际表现或进度" }
$one = ConvertTo-Json -InputObject @(,@($value)) -Compress
dws sheet range update --node $node --sheet-id $sid --range "$col$row" --values $one --format json
dws sheet csv-get --node $node --sheet-id $sid --range "A$($row):I$row" --format json
```

新表或新增行缺下拉、样式时，`$first`、`$last` 限定本次范围。已有下拉先用 `get-dropdown` 核对并保留同类颜色。钉钉纵向居中用 `middle`，导出 Excel 后对应 `center`。尤其要核查写回绿色「已通过」后的对齐。

```powershell
$states = '[{"value":"待处理","color":"#FFE8B8"},{"value":"修复中","color":"#D9EBFF"},{"value":"待复测","color":"#E7DCFF"},{"value":"已通过","color":"#CEF2DE"}]'
$range = "H$($first):H$last"
dws sheet set-dropdown --node $node --sheet-id $sid --range $range --options $states --format json
dws sheet range set-style --node $node --sheet-id $sid --range "B$($first):G$last" --word-wrap autoWrap --v-align middle --format json
dws sheet range set-style --node $node --sheet-id $sid --range "H$($first):I$last" --h-align center --v-align middle --format json
dws sheet get-dropdown --node $node --sheet-id $sid --range $range --format json
```

无模板新建时也将 C 列宽设为 208 像素。每次续测只更新确认过的单格，保留 C 原图及 F 的显示名、链接目标。禁止整行回填。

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

分享空表前先回读四项。类型是原生在线电子表格，名称与本轮一致，全表无残留旧数据，格式保留单页、八列、下拉和居中。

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
dws sheet csv-get --node $node --sheet-id $sid --range "A1:I$last" --format json | Set-Content -Encoding utf8 ./reply.json
& $py -B -X utf8 "$skill/scripts/audit_sheet.py" --xlsx ./bugs.xlsx --reply ./reply.json --owner $owner
```

旧七、八列分别只读 A:G、A:H，进度在 F、G。版本分工表仍读 A:G。新表检查单页、九列、C 列图片、F 列链接、必填字段、重复编号、H 列进度及四档下拉、水平垂直居中和两份数据的一致性。单独导出或 CSV 不能核实后台归属，`logs_pending` 是仍须联查的编号。输出 candidates 是待复测与指定修复人员、指定编号的并集。若有问题，先查并发修改、分页、导出延迟和原始格式。脚本只读，无自动修表动作。

## 给原 BUG 补日志

按[日志流程](bug-logs.md)交叉核对受限链接。只有本轮已核实的同一问题才补 F。未上传、查不到或部分上传，留空并在私有记录写明缺口。保护 E 原描述和已有 F 证据。每次先核对本轮账号、表格 ID、唯一 BUG 页和编号，留存同一行 A:I、C 和 F 的原始回读。已填内容不能自动覆盖，复测结果只改 E、H。

```powershell
# $row 由本轮唯一编号 $id 定位。$qaProfile 和 $logProof 是本机私有配置及后台回执文件。
$logArgs = @('--profile',$qaProfile,'--log-proof',$logProof,'--log-id',$id)
dws sheet range read --node $node --sheet-id $sid --range "F$($row):F$row" --value-render-option raw_value --format json | Set-Content -Encoding utf8 ./F-before.json
if ($LASTEXITCODE) { throw '先查日志格' }
$checkLog = & $py -B -X utf8 "$skill/scripts/audit_sheet.py" --xlsx ./bugs.xlsx --reply ./reply.json @logArgs --log-raw ./F-before.json | ConvertFrom-Json
if ($LASTEXITCODE -or $checkLog.log.cell -cne "F$row" -or $checkLog.log.present -ne $false) { throw '回执不符或已填，不覆盖' }
```

再次读同一行确认无变更后，仅写 F 单格。展示名取上传时间和端别，例「查看日志 · 01/02 00:01（B端）」。标题不写文件名、设备或账号。目标取已核实的完整地址，不能自己拼接。在允许查看日志的受限协作表中操作，保护命令回执。

```powershell
$record = (Get-Content -Raw $logProof | ConvertFrom-Json -AsHashtable)[$id].record
$part = @{type='link';subType='path';text=$label;link=$record.url}
$value = @{type='richText';richText=@{texts=@($part)}}
$body = ConvertTo-Json -InputObject @(,@($value)) -Depth 8 -Compress
dws sheet range update --node $node --sheet-id $sid --range "F$row" --values $body --format json
```

成功或超时都先重新导出和回读，使用新文件名。用相同 `@logArgs`、`--xlsx`、`--reply` 和 `--log-raw` 对照写后文件。仅在退出码为 0、`log.matched=true` 且 C 原图和其余七格未变时记为完成。批量检查时去掉 `--log-id`，`--log-raw` 改传按编号保存的各个 F 格原始回执对象。`csv-get` 可能只显示标题，须与 `raw_value` 的 `richText.texts[0].link`、XLSX 的 `hyperlink.target`、后台详情四方核对。链接不一致或多个片段都先保留现场。
