# 按本轮功能组织测试

使用者提供策划案、用例和验收范围。助手负责从文档、电子表格、已有用例或聊天补充中整理[本轮清单](../assets/cases.example.json)，并实际操作、取证。示例用虚构的仓库功能展示写法。换功能时换掉全部示例值，保留用户给的用例编号。无需让使用者填 JSON。

## 确定范围

1. 对齐功能名 `feature`、本轮编号 `round`、目标版本 `version`。新一轮建新表。同轮换版保留本轮表，为这次复验另存清单、版本和证据。旧表只选同一功能，负责人用本次分工。缺少历史表就从本轮用例开始。
2. 每条用例记录 `id`、`mode`、`steps`、`expect`。按需加策划章节、角色、前置、清理和依赖。一个流程可拆成功、取消、失败恢复、边界、重复操作及重新登录后持久化。只选与功能有关的项。无法确定预期时先列为待确认，不虚构判断依据。
3. 有同功能旧表时，在清单顶层填 `sourceId`，用例的 `old` 写原编号。用 `bug_delivery.py archive` 的结果作 `--archive`。清单应覆盖全部旧编号，包括已通过项。一条旧问题可关联多条用例。缺号、来源不符、清单混入其他功能时先核对。
4. 按本轮指定时间填写含时区的 `notBefore`，指定部署时填 `deployment`。只在确有要求时填。先核实目标提交已进入部署且运行版本相符。时间到达或一次成功构建都不能单独证明版本可测。准备记录用 `phase=preparation`，正式验收另取证。

## 工程版本与回放证据

需要更新客户端的复测，在 `cases.json` 顶层保留 `deployment` 并增加 `clientBuild`，用[部署与本机就绪](build.md#部署与本机就绪分开记录)的独立回执核验。独立服务端、纯配置和虚拟逻辑仍按原方式执行。

```json
{"deployment":"build-2","clientBuild":{"zone":"dev","branch":"^/demo","revision":14}}
```

`observations.json` 顶层增加 `clientBuild`。`deploy` 记已核实的部署与修复归属，每端 `sync` 取本次整版更新或阻塞回执，`runtime` 记实际核过的版本、资源与目标服。缺少运行回读时不补成功值。

```json
{"clientBuild":{
  "deploy":{"build":"build-2","version":"v2","zone":"dev","branch":"^/demo","revision":14,
            "result":"SUCCESS","serverReady":true,"fixIncluded":true,"proof":"deployment"},
  "clients":{"A":{"sync":{"phase":"blocked","reason":"svn_authentication","target":14,
                  "branch":"^/demo","codes":["E170013","E215004"],"low":10,"high":10,"retry":false}}}
}}
```

- 更新核实后 `sync` 用 `phase=verified` 的完整回执；无版本库的隔离端另附同源 `copy` 回执。`runtime` 含实际核过的 `side、build、version、zone、branch、revision、resourcesVerified、proof`，其中 `resourcesVerified` 只在运行读取也一致时填真。
- 正式记录仍要有当前 `deployment` 和实际证据。单端记录补 `side`，多端沿用 `sides`。`review` 分开返回 `clientBuild.deployed、fix_included` 与各端 `updated、runtime_verified、ready`。实际画面缺失时不记通过。
- 可把原实机事件、推送顺序和席位快照用于离线回放，注明来源版本、原始值、回放结果及未覆盖项。原实机用例写 `{"phase":"replay","liveFrame":false,"evidence":"archived-events"}`，保留原资料版本，结果标「仅回放，没有本轮实际画面」，`close_allowed=false`。即使事件顺序和席位刷新符合预期，也不能推断真实界面已刷新、关闭原单或回填通过。纯逻辑用例继续用 `virtual`。

## 执行和证据

| 方式 | 操作与证据 |
| --- | --- |
| `single` | 如设置、背包、任务。按[实例操作](unity.md)进入页面，分别核对操作前、操作后和重入。可留存 `unity_probe.py texts` 的 JSON。 |
| `multi` | 如交易、好友、公会。按 `sides` 分别识别角色和客户端。只建用例需要的关系，只向已核对的测试对象操作。双方分别取证，超出两个角色时逐端记录。 |
| `server` | 如奖励去重、状态同步。对照同一请求的回包、服务器日志、前后值与重登结果，核实环境。没有客户端依赖可独立执行。 |
| `config` | 如开启等级、限购数量。按实际分支查源表、导出值及消费位置，注明查到哪层。仅验证配置无需启动客户端。 |
| `virtual` | 纯计算可加载已审核的独立 Lua 模块。复杂依赖用本功能的真实逻辑和隔离夹具，标明未覆盖部分。无法加载时报告阻塞。 |

在本轮私有目录保存清单和证据。以下命令由助手执行。沿用 SKILL.md 的变量。仅在有旧表时增加 `--archive`，仅在有虚拟用例时选用 `replay`。

```powershell
$tool = "$skill/scripts/feature_cases.py"
$inputArgs = @('--cases',"$run/cases.json")
# 有同功能旧表时追加
# $inputArgs += @('--archive',"$run/priority.json")
& $py -B -X utf8 $tool plan @inputArgs --out "$run/plan.json"
if ($LASTEXITCODE) { throw '先核对本轮清单' }
# 目标版本的本地受信模块，按需运行
& $py -B -X utf8 $tool replay @inputArgs --root $moduleRoot --out "$run/virtual.json"
# 完成当前实测并留存证据后运行
& $py -B -X utf8 $tool review @inputArgs --observations "$run/observations.json" --out "$run/review.json"
```

`plan` 只排序校验，不执行步骤文本。实际操作由助手通过本项目已接入的接口、脚本、客户端或受控窗口完成。每条记录提供本轮版本、取证时间和证据。普通 `evidence` 是当前记录的证据位置，多端按端别传入，例如 `{"sender":"send.json","receiver":"receive.json"}`。用例有 `read` 时，工具从实测记录所在目录内的 JSON 文件直接读取字段。用 `path` 逐层指定键名或数组下标，用 `control` 指定本次完整采样的唯一控件路径。缺失、脱敏或截断时补证。无 `read` 时填写实际观察的 `actual`，证据内容由执行者核实。图像、布局、日志原文和服务端落库仍需人工或独立验证。

使用其他采集工具时，直接用 `path` 读取自己的 JSON 结构。比如语言设置用例重开设置页后，回执有 `{"window":{"heading":"设置"}}`，就写 `"read":{"标题":{"path":["window","heading"]}},"expect":{"标题":"设置"}`。无需安装游戏桥接或修改脚本。`control` 只适用于上述 `texts` 结构。无法直接读 JSON 时保留原始证据，由助手核实后填 `actual`。

实测记录片段如下，示例不代表真实结果。

```json
{
  "feature":"仓库整理","round":"R1","version":"test-v2",
  "results":{
    "B-01":{"mode":"single","version":"test-v2","phase":"acceptance","at":"2026-01-02T09:00:00+08:00","evidence":"bag.json"},
    "B-02":{"phase":"preparation"},
    "B-03":{"blocked":"等待目标服务部署"},
    "B-04":{"mode":"multi","version":"test-v2","phase":"acceptance","at":"2026-01-02T09:02:00+08:00","evidence":{"sender":"send.json","receiver":"receive.json"}}
  }
}
```

指定 `deployment` 时每条正式记录填入核实过的部署标识。换版不能复制上一版的结论。对照 `groups` 补测未测、仅准备和阻塞项。只将有证据且确认可复现的问题登记到新表。旧编号对应的全部用例都在目标版本通过，才能写入该旧问题的回归通过记录。

## 按证据选择检查

实测可在用例里写 `preconditions` 和 `check`。同名条件在本轮结果中逐项核实，未满足或缺证据归入阻塞。在 `actual` 放观察记录，`expect` 只列本轮确认的预期。字段和可运行的合成样例见 [离线用例](../scripts/test_evidence.py)。角色、会话、队号和战局都用本轮唯一代号，先将项目数据映射到通用字段。多端须逐端留证。

| `check.type` | 要核对的内容 |
| --- | --- |
| `popup` | 按同一会话和时机记录队列、抽取、玩法可用性、开放窗口、已用次数与上限。区分未命中、次数限制和被其他弹窗拦截。不同冷启动出现重复首抽时单独提示。 |
| `profile`、`partner_access` | 给头像、昵称、主页分别留证。区分射线命中、响应事件及实际跳转。对比已打开的旧卡和重新搜索的卡片，并按好友关系核对访问者。 |
| `threshold` | 保持旧面板打开，由另一端跨越条件，比较同一开关、真实权限、点击状态与新开面板。核实旁观角色不受影响，恢复初始设置。 |
| `seat_refresh` | 固定队号和席位，另一端组队、离队时观察按钮、角标、透明点击区。换好友及非好友角色对照，无需发出申请。 |
| `invite_retry` | 三端按邀请人和队号核对两张邀请，拒绝一张、重新邀请、接受原卡。核实遮挡解除、收件人、绑定事件、两支队伍和最终成员。 |
| `waiting` | 对照同帧文字、实际图片、可见层与交互性。隐藏文本有差异先记录待核文案。 |
| `movement` | 确认同场席位，检查摇杆出现、输入历史和实际位置变化。回合制玩法另按回合、技能及伤害留证。 |
| `ticket` | 核对当前费用、授权范围、消耗前后库存及付费资产，分别确认建房和退出结果。 |
| `settlement`、`recovery` | 比较双方战前、重连、首帧、稳定页、返厅的同场明细和累计值。违规、快捷结束和缺明细场次单列。累计显示正确不证明正常收益。 |
| `appearance_team` | 同一受控角色和专属成员分两次取证：暂离后回原队、保存后新建队伍，逐项对照资料、列表和席位，并恢复原值。 |
| `team_switch` | 组队中收卡或换队：核对提示有效期、卡片、同意回执、实际提示，以及三端发卡前、同意前和回包后的队伍快照。 |
| `ranked_entry` | 排位入口与显示：核对初始化、信誉门槛和建队回执，入队后两次采样核对界面激活层级、透明度与实际可见结果。 |
| `combo_skill` | 按当前玩法和实机开放的组合技模板，逐席核实选人、加载、技能栏、结算与恢复。 |

例如，已确认同一对象的等待画面应由图片显示，按钮不可用。

```json
{
  "id": "waiting-ui",
  "mode": "single",
  "steps": "发出邀请后，保存目标行的同帧状态和画面",
  "check": {"type": "waiting", "room": "test-room", "subject": "peer"},
  "expect": {"waiting_source": "image", "waiting_actionable": false}
}
```

### 返回原队与改后新组队

同一名受控角色和同一专属成员分两次取证：`return` 已在队，暂离后修改并返回原队；`new` 未组队，修改后新建队伍。每次先保存原头像、性别和队伍状态，只验实际修改的字段，不验证未改的昵称。两条路径都要核对保存成功回码并恢复原值，查看资料、列表和席位三处；仍需重邀才刷新时，单独保留重邀前的差异和重邀结果。

```json
{"id":"look-return","mode":"single","steps":"暂离修改，再回原队核对并恢复",
 "check":{"type":"appearance_team","zone":"zone","role_key":"owner","partner":"virtual","mode":"pair","path":"return","avatar":"new","gender":"b"},
 "expect":{"edit_profile":true,"edit_listing":true,"edit_seat":true,"restore_profile":true,"restore_listing":true,"restore_seat":true}}
```

- `actual` 先确认 `authorized、testDeployment、controlled` 和 `renameRequested=false`。按时间记录 `before`、`edit`、`restore` 各自的 `save、observed`，做过同队移出重邀才附 `reinvite`。每份留 `at、proof、version、zone、role_key、partner、mode、team_key`，成功回码按当版核对。
- `profile、listing` 和成员席位中的目标字段填原始观测值。用 `observations` 逐项定位，例如 `edit_seat_avatar=false`、`edit_reinvite_seat_avatar=true` 表示返回时未刷新，重邀后恢复。

### 换队与排位回执

`team_switch` 用于组队中收到邀请卡后的换队。`sides` 依次为邀请人、受邀人和原真人队友；原队友为虚拟角色或受邀人空闲时去掉第三端和 `mate`。`origin` 取 `idle、leader、member`，`target` 取 `full、released`，指同意时目标队仍满或已腾位。

```json
{"id":"switch","mode":"multi","sides":["A","B","C"],"steps":"对方仍满员，队员打开邀约并同意，三端核实队伍",
 "check":{"type":"team_switch","leader":"lead","subject":"guest","mate":"friend","room":"pair","origin":"member","target":"full"},
 "expect":{"joined":false,"target_kept":true,"origin_kept":true,"notice":"队伍人数已满"}}
```

- `actual` 先确认 `authorized、controlled、testDeployment`。发卡、收卡、同意和回包须对应同一次邀请。已在队时另记 `banner`（提示出现与失效时间、打开时刻、`visible、clicked、senders、bound`），`reply` 记 `method=reply-invite` 和实际数值 `code`，`tip` 记同意后的真实提示；漏拍不能按无提示处理。
- `before、ready、final` 分别存发卡前、同意前和回包后各端的完整成员快照。空队用 `team_key=null` 和空成员列表。回包后目标队出现同一真人席位才算入队。原文变化但未进新队的样本单列 `lost_origin`。腾位对照改为 `target=released`。
- `ranked_entry` 用于从专属成员入口进入双人排位，单端按 `zone/role_key/partner/mode` 定位。`gate` 取 `uninitialized、credit、ready`，记录初始化、信誉当前值和当版门槛及各自凭据。未入队时核对空队和实际响应回执；入队后从 `joinedAt` 起第 3、6 秒各取一张完整画面，核对两个界面各自的激活层级、`CanvasGroup.alpha` 和实际可见结果。透明度缺失不能补 0 或按隐藏处理。

### 双人组合技回执

按实际开放模板逐席核对。当前模板用 `part="current"`；需要另一子技能时另列编号改用 `part="other"`，开放模板只有一种技能时该项记阻塞并保留前一项结论。

```json
{"id":"pair-current","mode":"single","steps":"对照当版技能模板，逐席核实到结算并恢复",
 "check":{"type":"combo_skill","zone":"zone","role_key":"owner","partner":"mate","mode":"pair","template":"chosen","battle_key":"game","part":"current"},
 "expect":{"pick":true,"loading":true,"bar":true,"settlement":true,"restored":true}}
```

`actual.runtime` 留 `zone、version、mode、proof`，将当前玩法的组合技模板展开为含 `mode、open、tid、comboSkillsTid` 的数组 `comboTemplates`，技能编号保留数值，`icons` 以技能编号字符串映射图标。多技能再在 `check` 给出按成员分配的 `assignment` 和依据 `assignmentProof`。

依次记录 `before、pick、loading、bar、settlement、restored`，每份有 `at、proof、mode、zone、role_key`。首尾的 `choice` 用原玩法完整槽位选择的稳定代号，中间四份均要 `battle_key`。`pick.template` 填实际选用模板。选人和加载按成员记 `member_key、icon、controllableUnitList`，其中首个单位含 `comboSkill`；技能栏记本人 `member_key、panel、visible、comboSkill、icon`，`panel` 为 `battle-bar`。结算用同场两名成员复核，未展示的技能不补值。

## 独立逻辑回放

`replay` 只执行清单里的 `virtual` 行。按 `module` 读取指定目录内的受信 Lua 文件，模块应返回函数表。按 `method` 选择函数，`args` 逐项传入。支持 Lua 5.1 和 5.4，`expect.return` 可比较基本值或多个基本返回值的数组。每例重新载入，记录文件摘要。依赖 Unity、网络、其他模块或外部状态时改用相应实测工具。不可运行不受信任代码。

虚拟结果可按编号并入实测记录的 `results`，保留 `phase=virtual`。报告分列虚拟通过、虚拟差异。仅正式记录全部通过时 `all_verified` 为真。回放退出码 0 只对应选中的虚拟用例。回放或核验返回 1 时查看差异及证据类型，返回 2 时检查缺口或终端错误。
