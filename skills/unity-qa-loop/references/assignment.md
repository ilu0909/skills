# 自动分配修复人员

## 列表与工单

以本次版本的在线表格为准。每次直接读表，自动填入唯一明确的修复人员。Jira 只用来辅助查证，滞后、转交或不可访问均不阻塞已明确的分配。`sheet.url` 是九列 BUG 表，旧七、八列仅用于只读回归，`assignment.source_url` 是只读的版本提交表。`assignment.tab` 填完整版本页签名，`assignment.feature` 填项目功能前缀，建议带分隔符。需要补查时，`assignment.jira_base` 填 Jira 站点根地址。新版本先确认页签，不能用列表第一项、行号或上次的姓名表代替。脚本要求版本表 A:G 中有唯一的 `jira_id`、`内容`、`策划/美术`、`前端`、`后端`。变更列布局后先核实映射。

每次首测或新增问题先按实际复现路径、报错模块、配置差异与修复提交判断端别，再匹配表中的子功能。`--all` 读本功能的分工，`--key` 指定某个 Jira 号，`--title` 用含端别的完整功能标题定位。Jira 单还没建时可以按完整标题匹配，不把 BUG 编号当功能单。标题和端别无法区分时保留待核对原因。

| BUG 证据 | 如何选单和填人 |
|---|---|
| 客户端显示、交互或本地逻辑 | 同一子功能的前端单，读取「前端」 |
| 服务端权限、匹配、结算或持久化 | 同一子功能的后端单，读取「后端」 |
| 战斗端逻辑 | 找实际负责战斗支持的功能单。即使标为前端，也按战斗支持那一行分配 |
| 已定位到配置值或导出规则 | 核准对应任务和配置负责人后传 `--role config`，读取「策划/美术」。多人或策划美术职责无法确认时暂缓 |
| 端别不明、同名多单、跨端尚未定位 | 只登记已复现的现象，I 列暂空，保留候选单及缺口，定位后补填 |

没有分工、存在多人或找不到对应行时，不直接采用 Jira 当前经办人。按相同单号和标题补查 Jira，仅提供候选。结合提交和需求核实后再补。QA、创建人、验收人、过期缓存都不能直接作为修复人员。对已转「待确认」的工单，可用转交记录辅助说明经办人变化。工具不改派 Jira，也不写版本提交表。

## 默认只查钉钉

从 [首次接入](../README.md) 取得 `$skill`、`$py` 和 `$qaProfile`。脚本核对唯一的当前组织，按页签名、列名和实际末行分批读取。查表失败、缺行、截断或组织切换时停止该次分配。下例 `$key` 是对应的功能单号。没有单号时用 `--title $featureTitle` 替代 `--key $key`。配置问题另加 `--role config`。

```powershell
$resolver = "$skill/scripts/resolve_owner.py"
$source = @('--profile',$qaProfile)
& $py -B -X utf8 $resolver @source --all
# 从本轮分工中定位具体的子功能和端别再取人
$owner = ''
$reply = & $py -B -X utf8 $resolver @source --key $key
if ($LASTEXITCODE -eq 0) {
    $matchesFound = @(($reply | ConvertFrom-Json).matches)
    if ($matchesFound.Count -eq 1) { $owner = $matchesFound[0].owner }
}
```

## 必要时补查 Jira

有缺口时脚本尝试用已配置的只读访问权限查对应工单。需要核验一批转交记录时加 `--check-jira`。凭据缺失、超时或 Jira 单未更新时，保留表内已确认的分配。只有 `owner` 允许写入，`candidate` 只供人工复核。

```powershell
$auth = Get-Credential -Message '输入 Jira 用户名，密码框输入只读 PAT'
try {
    $env:UNITY_QA_JIRA_PAT = $auth.GetNetworkCredential().Password
    & $py -B -X utf8 $resolver @source --all --check-jira
} finally {
    Remove-Item Env:UNITY_QA_JIRA_PAT -ErrorAction SilentlyContinue
    $auth = $null
}
```

Jira 访问仅使用经核实的 HTTPS 站点，拒绝重定向，私有配置及凭据不得随包复制。

## 写入与复核

新增已复现的问题，在 [钉钉操作](dingtalk.md) 的 append 流程中自动使用上一步的 `$owner`。已有未分配问题，在相同认证作用域内执行下列命令。`$bugId` 和 `$problem` 分别取最新 A、B 列原文。仅在当前任务包含 BUG 表维护时写入。

```powershell
& $py -B -X utf8 $resolver @source --key $key --bug $bugId --problem $problem --apply
```

脚本重新确认当前组织、目标页签、编号唯一性、问题标题、进度和原行。仅补空白 I 格，已填写的负责人、已通过及设计如此条目保留。写前重读、写后比对整行，确认 A:H 不变。另取 C、F 单格原始回执，分别核对图片资源及尺寸、日志标题及链接目标。H 列为进度。I 列沿用模板的文本或原有下拉。回执不明只读查证，不盲目重发。工具按行串行操作，表格不提供跨请求的写锁，期间发现人工编辑就重新核实。冲突时不覆盖原值。

退出码 0 表示已解析，补填需再看 `update.written`。2 表示存在未解析记录或命令参数错误，其他非零值查登录、权限与格式。每个编号记录版本页签、行号、功能单、列、决策依据和写后回读结果。不要在 BUG 表另建派单页。

若分段读取时短暂找不到页签，先重查页签列表。确认仍是同一个 ID 后拆分原范围重读一次。若 ID 变化、仍缺行或写入结果不明，先核实原表，禁止重复写入。
