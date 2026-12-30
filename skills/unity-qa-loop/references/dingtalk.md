# 钉钉在线 BUG 表

## 认表、建表

这里用钉钉普通电子表格 `axls`，配合本机 `dws sheet`。多维表和在线文档的命令不同。优先读当前安装的钉钉电子表格说明。只有文档技能时从 dws 安装包找 `share/skills/references/products/sheet.md`。遇到参数差异用 `dws schema --cli-path "sheet range update" --compact -f json` 这类具体命令核对。选当前组织唯一账号，同一 profile 完成读写。按 CLI 的权限和确认要求操作。

已有表先用 `dws drive info --node $cfg.sheet.url --format json` 核对用户提供的节点链接。若为 dlink，取返回的 `result.fileId` 传给 `dws doc info --node $entryId --format json`，按 `linkSourceInfo.nodeId` 逐跳查到 axls，防止循环。将目标设为 `$node`。电子表格直链 `/spreadsheetv2/` 按原样使用。`dws sheet +list-sheets --node $node --format json` 唯一匹配标题 BUG，取实际 `$sid`，不按上次行号或页签位置写。多个同名候选先核实，避免另建副本。

用户要新表且无对应旧表时，以 PowerShell 7 为例，依次执行，保存每一步真实回执。创建超时先查结果，不重发创建。`$tableName` 用本轮功能名加「BUG 验收」。

```powershell
$header = '[["编号","问题","复现步骤","实际表现","预期表现","进度","修复人员"]]'
dws sheet create-with-data --name $tableName --values $header --format json
# 从上条回执取 $node、$sid，缺少 sheet ID 时再列工作表。新表只有一个默认页时将它改名。
dws sheet update --node $node --sheet-id $sid --name BUG --frozen-row-count 1 --format json
dws sheet range set-style --node $node --sheet-id $sid --range A1:G1 --font-weight bold --bg-color '#375B89' --font-color '#FFFFFF' --h-align center --v-align middle --format json
```

新表只建一个 BUG 页。已有额外页签先核实归属，避免误删。编号沿用前缀和历史最大序号，留空号，勿按行数重新编号。B 是一句话问题，C 交代必要前提和步骤，D 写版本、验证方式、实际结果和必要证据，E 写可以验收的预期，F 是进度，G 是修复人员。按 [自动分配修复人员](assignment.md) 以当版钉钉分工表为准，必要时补查 Jira。先取 `$owner`，新增时一起写入，复测只补确实为空的 G 格。截图先检查脱敏，避免将本地路径当作同事可以打开的附件。只在需要时按 `sheet-media-image.md` 添加已获准上传的图片。

## 读写示例

1. `dws sheet info --node $node --sheet-id $sid --format json` 确认数据边界，按实际范围给 `$last` 赋值。先读完整编号列和目标行，不能因截断漏掉历史编号。`csv-get` 的 `[row=N]` 是行标，正文可能有引号、逗号、换行。检查 `success`、`hasMore`、`returnedRange` 和 `truncationReasons`。分段读或用 `+read` 处理超限。
2. 相同功能、步骤和现象更新原编号。新问题复现后才新增，不能拿默认行为或无关旧 UI 凑数。代码与配置问题可登记，写明真实运行过的最小复现或有确定性证据的差异。纯怀疑留在本地待查。老版本曾复现的修复项保留进度。未证实、重复或用户明确排除的记录按当次清理范围操作。
3. 每次写前重读该行 A:G，确认编号、现状、前值与拟写字段。有人已改时重新合并。新问题用 append，复测优先只改 D、F，勿用旧快照覆盖整行。先核对证据写入成功再改进度。响应不明、超时、权限失败先按编号查证。不得重复追加或扩大写入范围。

```powershell
dws sheet csv-get --node $node --sheet-id $sid --range "A1:G$last" --format json
# 新增时先填妥以下各值，再生成单行二维 JSON。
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
