# 钉钉原生在线电子表格

功能测试、验收和 BUG 登记统一使用钉钉原生在线电子表格 `axls`，配合本机 `dws sheet`。分工表按只读电子表格处理。文字文档 `adoc`、在线文档内嵌表和多维表都不用于本流程，它们的命令与 `axls` 不同，不要混用。用户说创建一个在线文档发送到群时，按新建电子表格处理，不改成文字文档或内嵌表。

优先读当前安装的钉钉电子表格说明。只有文档技能时从 dws 安装包找 `share/skills/references/products/sheet.md`。遇到参数差异用 `dws schema --cli-path "sheet range update" --compact -f json` 这类具体命令核对。选当前组织唯一账号，同一 profile 完成读写。按 CLI 的权限和确认要求操作。

## 认表与复用

已有表先用 `dws drive info --node $cfg.sheet.url --format json` 核对用户提供的节点链接。若为 dlink，取返回的 `result.fileId` 传给 `dws doc info --node $entryId --format json`，按 `linkSourceInfo.nodeId` 逐跳查到 axls，防止循环。将目标设为 `$node`。电子表格直链 `/spreadsheetv2/` 按原样使用。`dws sheet +list-sheets --node $node --format json` 唯一匹配标题 BUG，取实际 `$sid`，不按上次行号或页签位置写。多个同名候选先核实，避免另建副本。

新一轮一律建新表。同一轮换版、续测才继续用本轮表。明确复用链接先解析类型、表名、页签和表头，冲突时只说明一次，让用户选择提供正确的本轮表链接续测或新建。

## 新建表与副本

先核实同功能旧表。优先复制，将旧表全部 BUG 原样存入本轮私有重点回归清单，包含已通过、修复中和待复测的项目。先按旧步骤和最新要求逐项验证。按旧编号分别汇总通过、复现、设计如此、阻塞、未测，五类合计应与旧问题总数一致。仅本轮重新复现和新发现的 BUG 登记到新表，只有本轮的进度随复验更新。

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

保留唯一 BUG 页、首行冻结、原列宽行高、换行、颜色和成员权限。按实际回读填 `source.acl`、`target.acl`，含节点、完整标记和全部成员的类型、ID、角色。核实变更授权后再处理目标群，分享前重读完整 `share.acl`。`dropdown.column` 按源表七、八、九列分别填 F、G、H。新表从 H2 到预设末行按本轮模板核对四档或五档单选、颜色和水平垂直居中。I 为修复人员，沿用原表普通文本。原模板另有人员下拉时才同步到 I，按真实选项和颜色填源、目标 `ownerDropdown`，字段结构同 `dropdown`。无下拉留空。

保存本轮建表回执和真实表格 ID，续测时按 ID 查重，禁止对已登记内容的表再次清空。

确认没有同功能旧表可复制时，才新建新表。以 PowerShell 7 为例，依次执行，保存每一步真实回执。创建超时先查结果，不重发创建。`$tableName` 用本轮功能名加「BUG 验收」。

```powershell
$header = '[["编号","问题","问题截图","复现步骤","实际表现","LOG地址","预期表现","进度","修复人员"]]'
dws sheet create-with-data --name $tableName --values $header --format json
# 从上条回执取 $node、$sid，缺少 sheet ID 时再列工作表。新表只有一个默认页时将它改名。
dws sheet update --node $node --sheet-id $sid --name BUG --frozen-row-count 1 --format json
dws sheet range set-style --node $node --sheet-id $sid --range A1:I1 --font-weight bold --bg-color '#375B89' --font-color '#FFFFFF' --h-align center --v-align middle --format json
```

新表只建一个 BUG 页。已有额外页签先核实归属，避免误删。编号沿用前缀和历史最大序号，留空号，勿按行数重新编号。B 是一句话问题，C 放问题截图，D 交代前提和步骤，E 写版本、验证方式和实际结果，F 放已核验的受限日志链接，G 写预期，H 是进度，I 是修复人员。按 [自动分配修复人员](assignment.md) 以当版钉钉分工表为准，必要时补查 Jira。先取 `$owner`，新增时一起写入，分配时只补确实为空的 I 格。截图先检查脱敏，避免将本地路径当作同事可以打开的附件。只在需要时按[问题截图](#问题截图)添加已获准上传的图片。

## 用例页与编号

确认原 Excel 的版本、摘要和授权范围，保留原页的行列、合并、冻结、行高、列宽、公式及格式。旧表有用例页时，复制后先验证页签未变，只清新副本 BUG 页。无用例原件就按原流程只建 BUG 页。不要新增统计列或把 BUG 表格式套用到用例页。

有用例时在私有回执补 `target.caseSheet` 和 `caseTemplate`。源 BUG 表已有用例页另填 `source.caseSheet`。示例表头须换成本次原件从第一列开始的实际表头，`editable` 仅列出允许回填的数据列，默认空。编号列、公式和统计行不可改。

```json
{
  "path": "./private/cases.xlsx",
  "sha256": "替换为已确认原件的 SHA-256",
  "sourceSheet": "原用例",
  "targetSheet": "测试用例",
  "headers": ["用例编号","功能","步骤","预期","结果"],
  "idHeader": "用例编号",
  "editable": ["结果"]
}
```

```powershell
& $py -B -X utf8 $check cases --receipt $receipt --xlsx $export
if ($LASTEXITCODE) { throw '重新核对用例原件及表头' }
```

返回 `rows` 是本轮编号到实际行号的映射。每次回填先查唯一编号和所在行，再核原件哈希、其他列与统计公式。原件修订后重新定位，不能按编号推算行号。`audit_sheet.py` 导出复核另加 `--case-sheet 测试用例`，只在确认有此页时添加。

## 问题截图

C 列允许留空或插入单元格图片。不要填路径、链接、占位文字或浮图。核对表格、页签、唯一编号、问题和原图来源，确认图片可分享、无敏感内容。用新文件名留存本轮回读，别用 openpyxl 保存原导出。`csv-get` 返回空串也可能有图。追加前同样要用 `raw_value` 读预计行的 C 格，确认有效的空单元格，任何不明回执都保留现场。

```powershell
# $row 来自刚刚按唯一编号定位的行。导出和单格回读必须属于同一张表。
$audit = "$skill/scripts/audit_sheet.py"
$originalRow = [int]$row
$cell = "C$($originalRow):C$originalRow"
dws sheet range read --node $node --sheet-id $sid --range $cell --value-render-option raw_value --format json | Set-Content -Encoding utf8 ./before.json
if ($LASTEXITCODE) { throw '先核实截图格' }
dws sheet export --node $node --output ./current.xlsx
if ($LASTEXITCODE) { throw '先核实导出' }
$state = & $py -B -X utf8 $audit --xlsx ./current.xlsx --image-id $id --image-row $originalRow --image-raw ./before.json | ConvertFrom-Json
if ($LASTEXITCODE -or $null -eq $state.image.present) { throw '先核对原行' }
```

先按[文字回读与补图顺序](#先回读文字再补截图)核实文字。只在已有上传授权、`present=false`、再次核实编号和空格后补图。按原图比例适配现有行高和列宽，下面以 208 像素列宽内的 192 × 102 图片为例。已存在原图就保留，不能重传。上传回执不明确时先回读。

```powershell
if ($state.image.present -ne $false -or $state.image.cell -ne "C$row") { throw '禁止覆盖' }
dws sheet write-image --node $node --sheet-id $sid --range $cell --file $original --width 192 --height 102 --format json
```

写图成功或超时都先核对同一表格、同一页签和原上传行。用原请求时的 `$originalRow` 保留初始行号，再查 A 列唯一编号和原位置的 C 格。发生插行或排序时，同时查新行及原位置，保留现场，不能改用新行号重发。原位置空、资源信息缺失、导出滞后或图片不一致时只复查。禁止根据 CSV 空白重发。

重新定位同一编号，单格回读和导出分别存为 `after.json`、`after.xlsx`。在 `cells[0][0].richText.texts` 核对 `type=image`、`resourceId` 及尺寸。执行 `& $py -B -X utf8 $audit --xlsx ./after.xlsx --image-id $id --image-row $originalRow --image-raw ./after.json --original $original`，比对导出图片和原图字节。仅更新 E、F、H 或 I 时改用 `--image-before ./before.json` 替代 `--original $original`，核实图片和尺寸未变，并核对其余字段。

原生图片导出可能是带 `vm` 的 `#VALUE!`。工具按元数据、富值、内部关系和媒体文件逐层核实，只有链路有效才将该错误值识别为图片。普通错误、缺失文件、外链、未知富文本或无法核实的空格要人工复查。

## 多服共用一张表

共表时先确认原表和本轮目标服。整页查重。常规复测、进度更新和分派只处理已核实属于本服的记录，其他服不清理、不计入本服通过率。

1. 先按完整编号列确定末行，读 BUG 页 A:I，含中间空行。按复现步骤 D、实际表现 E 中的服标记和版本对照本轮部署记录。明确本服后才分派、复测、补图、补日志或改进度。服号缺失、版本相互矛盾、同一记录混写多服时保留原行，先补证据。
2. 按全表编号 A、问题 B、实际表现 E 查重。去掉服标记和版本再看是否同一表现，复核同义描述和触发条件。同服同一问题续写原编号。跨服仅标题相似时不合并。两服触发步骤、受影响对象和实际表现都一致，本服也独立复现时，按下方方法在原编号分版本补证。确认需要新增时，全表取号，重读目标空行。
3. 只读预检用 `bug_delivery.py scope --receipt <本地回执.json>`。在本轮回执写 `multiServer=true` 并附 `scope`，内含同一 `id/sheetId`、本轮 `zone/version`、已核实的 `deployments`（服标记到该服版本标记数组）、`complete=true`、实际末行 `last` 和从第 2 行到末行的九格文字数组 `rows`。用明确、可区分的原文标记，勿把问题编号或回码当服号。原行用 `before.values`，追加用 `ranges=["append"]` 及 `expected`。检查 `related` 中的候选行。自动比对仅作初筛，缺少真实归属不能回填。
4. 同服动作逐次重读，`content/image/log/retest/progress` 保留多服检查。补 H 时沿用同页同模板的五档单选样式，参照行可以不相邻。多服 `progress` 还须附补样式前后的 `before/after`，回查九格、C 的图片资源与尺寸、F 的真实链接和 H 的五项颜色。参照行仅取样式，不能复制单元格内容。

**跨服复现同一问题**。先读取原编号和原服版本，保留原步骤、截图、原文、日志、进度、修复人员及配色。只在 E 原文后另起一段，标清本服、版本、触发步骤、实测差异和恢复条件。仅写实际改动的字段。F 有原服日志时保留原链接，在 E 的新段末尾用「查看日志」短标题链接到本次已核实的受限记录。F 原为空时，先回读 E，另一次单独补 F。不得把另一服的复现或修复当作原服结论。

- 离线核验用 `bug_delivery.py supplement --receipt <本地回执.json> --profile <本地配置.json> --proof <本轮日志凭据.json>`。沿用完整 `scope` 和原编号的 `before/after`，附 `supplement`，含 `originZone、originVersion、steps、text、proof` 和已核对的 `sameSteps、sameSymptom、reproduced`。`text` 只填新增段正文，须含当前服和版本，`proof` 指向本轮独立复现证据。日志按[后台凭据](bug-logs.md#日志后台与-f-列核验)核实，不写明文地址。
- `ranges` 只列 E 单格。两次快照都附 `actual` 的 E 单格 `raw_value`、C 原图、F 原始链接和 H 单格下拉。E 的原有富文本逐段保留。F 原为空时再附 `logFill.ranges` 单列 F 和 `logFill.after` 完整回读。普通 `scope/retest` 仍拦截跨服改写。信息不全、归属混杂、并发改行或凭据未核实时，保留本地记录。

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

旧四档为待处理、修复中、待复测、已通过。新模板 `includeDesign=true` 时第五项为「设计如此」`#DDE4ED`。读取同页同模板已核实的五档参照行和目标 H 格的 `get-dropdown`，逐项对照单选、顺序与 `options.colorValueMap`。分别在回执 `dropdown.options` 放按序的 `value/color` 对，把该格真实颜色映射原样保存在 `dropdown.colorValueMap`。禁止根据预设颜色推断回读成功。兼容旧四档时明确使用 `includeDesign=false`，不降低已有五档模板。

新增行可能只继承旧四项，不能只写进度文字。先取同页已核实的五档单选格和新行 H 格的原始回执。保留原来五项的顺序和各自实读颜色，包括「设计如此」。只有无模板或从四档首次扩为五档时，才用默认第五色。若新行缺项，只对该行修补并重新读取。新表或新增行缺下拉、样式时，`$first`、`$last` 限定本次范围。已有下拉先用 `get-dropdown` 核对并保留同类颜色。钉钉纵向居中用 `middle`，导出 Excel 后对应 `center`。尤其要核查写回绿色「已通过」后的对齐。

```powershell
# $verifiedOptions 来自本轮已核实的表格回读。四档升级时先保留原四色并仅追加第五项。
if ($verifiedOptions) {
    if (($verifiedOptions.value -join '|') -cne '待处理|修复中|待复测|已通过|设计如此' -or
        @($verifiedOptions | Where-Object { $_.color -notmatch '^#[0-9A-Fa-f]{6}$' }).Count) {
        throw '需核实项目顺序和五档实读色值'
    }
    $states = ConvertTo-Json -InputObject @($verifiedOptions) -Depth 5 -Compress
} elseif ($noTemplate -eq $true) {
    $states = '[{"value":"待处理","color":"#FFE8B8"},{"value":"修复中","color":"#D9EBFF"},{"value":"待复测","color":"#E7DCFF"},{"value":"已通过","color":"#CEF2DE"},{"value":"设计如此","color":"#DDE4ED"}]'
} else {
    throw '先核对本轮五档进度和真实色值'
}
$range = "H$($first):H$last"
dws sheet set-dropdown --node $node --sheet-id $sid --range $range --options $states --format json
dws sheet range set-style --node $node --sheet-id $sid --range "B$($first):G$last" --word-wrap autoWrap --v-align middle --format json
dws sheet range set-style --node $node --sheet-id $sid --range "H$($first):I$last" --h-align center --v-align middle --format json
dws sheet get-dropdown --node $node --sheet-id $sid --range $range --format json
```

`bug_delivery.py progress --receipt <新增行核对.json>` 只读核对有五档参照行的新记录。提供 `id`、`sheetId`、`bug`、`row`、`reference` 和 `current`。两份回执分别填同一表格及页签 ID、各自行号和 `dropdown`，当前行另填问题编号 `bug`。两格分别回读，`column=H`，`first` 和 `last` 均为对应行号，`multi=false`，`options` 和 `colorValueMap` 按该格实读值整理。参考行须与当前行不同。相邻行只有四档时，另找同页已核实的五档行。行号变化、错页、继承四档、颜色和顺序不一致均不通过。首条记录直接按已核实的模板检查。

无模板新建时也将 C 列宽设为 208 像素。每次续测只更新确认过的单格，保留 C 原图及 F 的显示名、链接目标。禁止整行回填。

## 先回读文字再补截图

下文以五档模板为例。`$delivery` 与 `$check` 都指向 `scripts/bug_delivery.py`。将命令中的路径换成本次私有目录。

文字追加和补图分两步串行执行。先写文字，再回读并核实，最后才单独补 C。两个步骤分开保存回执，禁止并发发起。

1. 新增用 `append` 写一行，预留 C、F 为空。续写老问题只动同一编号 E 格。按编号重新定位，完整回读 A:I、C 和 F 的 `raw_value`，核对原有证据。只有这一步将 C 与写文字前的原格比较。
2. 文字已确认后，以**刚读回的行**为补图前基准。先核 H 的五档单选和颜色，必要时按下文单独补齐再重新取基准。C 已有原图就保留。确实为空且已有授权才单独写 C 一次。按原行和唯一编号再读，检查新增图片资源及尺寸、其余八格、日志真实目标和进度色。此时 C 应有图，即使 CSV 仍为空也以原始回执及原图导出核验为准。
3. 写入超时或编号、位置发生变化，先核查原位置和当前行，不盲目重发。后续修改进度、日志、修复人员时，以补图后的行作为新的写前记录。

```powershell
$delivery = "$skill/scripts/bug_delivery.py"
# 仅核验本地回执。先通过文字检查，原图存在时停在这里。
$result = & $py -B -X utf8 $delivery content --receipt "$run/content.json" | ConvertFrom-Json
if ($LASTEXITCODE -or -not $result.verified -or $result.image_empty -ne $true) { throw '保留原格，先核实文字和图片' }
# 实际补图并重新读取后再单独运行
& $py -B -X utf8 $delivery image --receipt "$run/image.json"
```

- `content.json` 提供 `id、sheetId、row、bug、ranges、writtenAt、expected、before、after`。`ranges` 为 `["append"]` 或单格如 `["E7"]`，`expected` 是预期九格。前后快照各含 `id、sheetId、row、at、unique、values、image、log`。`values` 是九个字符串，`unique` 据编号列核实，`image、log` 为当次 C、F 单格原始回执。新增前取预计空行。补图前的 `after` 另留 H 单格 `dropdown`。
- `image.json` 保留已核对的文字记录，增加 `imageWrite`，内含 `range`（如 `C7`）、`writtenAt` 及独立 `after` 快照。H 单格前后均按实际行填 `first=last=row`、`multi=false`、`options` 和 `colorValueMap`。各次写入、回读按实际先后记带时区的时间，保留足够精度。两步检查都只读本地回执，原图字节仍按上文 `audit_sheet.py --original` 另核。

## 复测单格回读

1. 按本轮节点、页签 ID 和唯一编号定位。写前读取 A:I、C 与 F 单格 `raw_value`、H 格单选及颜色。先单写 E，复读无误再单写 H，未变化的格跳过。即使中间填空对象也禁止一次写 E:H。写入超时先回读编号、已写内容和图链，不要重复追加。
2. 每次写后确认 C 的 `resourceId`、宽高，F 的显示名和真实链接，H 的选项、色值与单选，以及其他未改列。图链缺失先停写，仅按该编号已核实的原始凭据恢复并再读。只读接口暂报页签不存在时，先列出同文件页签，原 ID 唯一存在才分段再读一次。ID 改变、同名歧义或持续失败立即保留现场。
3. `bug_delivery.py retest --receipt <本地复测回执.json>` 仅核验。提供 `id`、`sheetId`、`bug`、`row`、`includeDesign`、`changes`（如 `{"E":"复测记录","H":"已通过"}`）、`ranges`（如 `["E7","H7"]`）和 `before`、`after`。后两者各含同一 `id/sheetId/row`、`values` 九格、`image` 和 `log` 的独立原始回执，以及实际读回的 `dropdown`。可先核每个单格，再核整次结果。新增行同样检查五档继承。
4. 重复轮询同一状态不重复派测。按节点、页签、编号及进入「待复测」的变更去重。离开再进入才算新一次，服务端独立提交仍按构建排查。

## 回归判定

|情况|处理|
|---|---|
|首次稳定复现、修复后仍复现|待处理。补充实际构建、步骤和失败证据，保持同一编号。|
|负责人正在修复|保留修复中。不要根据提交标题猜状态。|
|已有修复，等待新版、环境或完整验收|待复测。只有缺条件且无修复依据时保留原值。|
|目标版本按原标准通过|已通过。写清真实联机、Unity 模拟或纯逻辑验证的边界。|
|需求方确认符合设计|设计如此。保留确认依据和适用范围，单独统计。|
|新提交影响已通过问题|加入回归候选。确实回归后才重新打开。|

示例实际表现可写「【联机 · 构建 #N】A 邀请 B 的分身。B 上线空闲，A 看到了气泡，分身仍在队。B 接受后原队伍换成本人，气泡消失。」没有真人配合时，明确写已验证到哪一步。

## 分享到群

只有使用者明确获准群分享时才做这一步。先核三件事再动手。群 ID 唯一，能对应到明确的目标群。同群已有该表的旧授权时先核旧授权的表和范围。协作需要确实存在，例如需要他人在群里跟进本轮结论。任一项不成立就不分享。

按授权范围核实同群旧表和本轮表的权限。协作群默认 EDITOR，明确指定只读时用 READER。若授权范围允许且回读误为只读，在本轮表更正后再核实。不得扩大分享范围。

通过群成员的 CONVERSATION 类型、群 ID 与角色回读核实。先核对本机 CLI 的权限命令和参数。在支持成员列表的版本用 `--members` 和  `--notify=false` 静默授权，避免另发通知。

群里只发一条链接，不重复发，也不附带其他内容。发完回查三项。群消息确实存在，链接指向目标表，表格真实标识与本地 `$node` 一致。

回执不明时先查群消息和授权状态，不盲目重发。链接错群或错表时不发送，先停下并说明。

分享空表前先回读四项。类型是原生在线电子表格，名称与本轮一致，全表无残留旧数据，保留唯一 BUG 页的九列、下拉与居中，以及经确认的用例页。

分享与授权用到的命令和参数以当前安装版本的说明为准，同样先查可用命令再执行，不凭印象拼参数，也不假设某个开关一定存在。

## 本机核验

按 [回执示例](../assets/delivery.example.json) 在私有目录填写分步真实回执，按组织确认的可信域名填写 `share.approvedHost`，勿从待发链接推定。示例仅供离线测试。使用 `python -B scripts/bug_delivery.py 阶段 --receipt 本轮回执.json`。复制模式追加 `--source 旧表.xlsx --archive 重点回归.json`。每次回读包含节点、导出来源、完整范围、格式和单选下拉。脚本不发消息、不改在线数据。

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

旧七、八列分别只读 A:G、A:H，进度在 F、G。版本分工表仍读 A:G。新表检查唯一 BUG 页、九列、C 列图片、F 列链接、必填字段、重复编号、H 列进度及本轮单选项、水平垂直居中和两份数据的一致性。单独导出或 CSV 不能核实后台归属，`logs_pending` 是仍须联查的编号。输出 candidates 是待复测与指定修复人员、指定编号的并集。若有问题，先查并发修改、分页、导出延迟和原始格式。脚本只读，无自动修表动作。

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
$value = @{type='richText';texts=@($part)}
$body = ConvertTo-Json -InputObject @(,@($value)) -Depth 8 -Compress
dws sheet range update --node $node --sheet-id $sid --range "F$row" --values $body --format json
```

成功或超时都先重新导出和回读，使用新文件名。用相同 `@logArgs`、`--xlsx`、`--reply` 和 `--log-raw` 对照写后文件。仅在退出码为 0、`log.matched=true` 且 C 原图和其余七格未变时记为完成。批量检查时去掉 `--log-id`，`--log-raw` 改传按编号保存的各个 F 格原始回执对象。`csv-get` 可能只显示标题，须与 `raw_value` 的 `richText.texts[0].link`、XLSX 的 `hyperlink.target`、后台详情四方核对。链接不一致或多个片段都先保留现场。
