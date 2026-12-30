# 按本轮功能组织测试

使用者提供策划案、用例和验收范围。助手负责从文档、电子表格、已有用例或聊天补充中整理[本轮清单](../assets/cases.example.json)，并实际操作、取证。示例用虚构的仓库功能展示写法。换功能时换掉全部示例值，保留用户给的用例编号。无需让使用者填 JSON。

## 确定范围

1. 对齐功能名 `feature`、本轮编号 `round`、目标版本 `version`。新一轮建新表。同轮换版保留本轮表，为这次复验另存清单、版本和证据。旧表只选同一功能，负责人用本次分工。缺少历史表就从本轮用例开始。
2. 每条用例记录 `id`、`mode`、`steps`、`expect`。按需加策划章节、角色、前置、清理和依赖。一个流程可拆成功、取消、失败恢复、边界、重复操作及重新登录后持久化。只选与功能有关的项。无法确定预期时先列为待确认，不虚构判断依据。
3. 有同功能旧表时，在清单顶层填 `sourceId`，用例的 `old` 写原编号。用 `bug_delivery.py archive` 的结果作 `--archive`。清单应覆盖全部旧编号，包括已通过项。一条旧问题可关联多条用例。缺号、来源不符、清单混入其他功能时先核对。
4. 按本轮指定时间填写含时区的 `notBefore`，指定部署时填 `deployment`。只在确有要求时填。先核实目标提交已进入部署且运行版本相符。时间到达或一次成功构建都不能单独证明版本可测。准备记录用 `phase=preparation`，正式验收另取证。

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

## 独立逻辑回放

`replay` 只执行清单里的 `virtual` 行。按 `module` 读取指定目录内的受信 Lua 文件，模块应返回函数表。按 `method` 选择函数，`args` 逐项传入。支持 Lua 5.1 和 5.4，`expect.return` 可比较基本值或多个基本返回值的数组。每例重新载入，记录文件摘要。依赖 Unity、网络、其他模块或外部状态时改用相应实测工具。不可运行不受信任代码。

虚拟结果可按编号并入实测记录的 `results`，保留 `phase=virtual`。报告分列虚拟通过、虚拟差异。仅正式记录全部通过时 `all_verified` 为真。回放退出码 0 只对应选中的虚拟用例。回放或核验返回 1 时查看差异及证据类型，返回 2 时检查缺口或终端错误。
