# 常用工具

## 工具选择

|任务|工具和用法|
|---|---|
|定位原需求与分工|用户最新指示、策划案、截图、当版钉钉在线分工表和 BUG 页。Jira 仅辅助查证。优先确认验收标准是否变更。|
|命令、文件和进程|PowerShell 7、Python 3、Git、SVN、rg。`Get-CimInstance Win32_Process` 辨认工程，`netstat -ano -p tcp` 与 `Get-NetTCPConnection` 校验端口。后台助手隐藏启动，日志独立。|
|在线电子表格|钉钉 DWS CLI 的 `drive info`、`doc info`、`sheet`。`csv-get` 定位、append 追加、range update 改格、set-dropdown 和 range set-style 设样式、export 导出，openpyxl 校验。复制副本、清理旧内容、分享授权与回读按[钉钉操作](dingtalk.md) 执行，命令以当前安装版本为准。|
|重点回归|`scripts/bug_delivery.py` 核对本轮副本、旧问题清单、群授权和消息回执。`resolve_owner.py` 只读请求超时最多再查一次，写入超时先回读原格。|
|监控、打版|Git ls-remote、log、show、隔离裸库 fetch，SVN info、log、status、diff、update，Python urllib 调 Jenkins 任务、队列、构建接口。用 hashlib 核对源文件，JSON 持久化基线，JSONL 记事件和用例。|
|Unity|Unity Hub 找匹配版本，Unity Editor 独立启动。工程、Play 和场景操作优先 Unity MCP，游戏内界面、输入和取证优先工程 AIBridge，两者按任务独立使用。按项目授权用配套桥接读取 Game View 与运行状态，常规先回读状态和文本。独立 Editor 日志用于确认异常。|
|日志上传|先留存并核实日志内容。上传在授权范围内进行，有获准的工程上传接口就用接口，没有接口时可用客户端上传入口。提交后按回执和获准后台核实。|
|工具切换|根据[当前任务](unity.md#通用工具策略)在桥接、脚本和 Computer Use 之间切换，操作前核对目标，操作后核对结果。|
|隔离测试|Python + lupa.lua51 或 lupa.lua54 运行固定版本真实 Lua 方法。用 unittest.mock 模拟外部依赖，按种子和输入回放。|
|持续执行|当前会话的后台命令、等待工具或获准的会话心跳。分别确认观察进程、最近成功检查、真实用例与写表证据。不要给短任务擅自增加常驻计划。|
|并行与修复|任务明确要求并行时可分代码逻辑、客户端表现，主会话负责单一打版和合表、亲自核验。配置问题按工作区规则办理。|
