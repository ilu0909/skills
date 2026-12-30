# 常用工具

## 工具选择

|任务|工具和用法|
|---|---|
|定位原需求与分工|用户最新指示、策划案、截图、当版钉钉在线分工表和 BUG 页。Jira 仅辅助查证。优先确认验收标准是否变更。|
|命令、文件和进程|PowerShell 7、Python 3、Git、SVN、rg。`Get-CimInstance Win32_Process` 辨认工程，`netstat -ano -p tcp` 与 `Get-NetTCPConnection` 校验端口。后台助手隐藏启动，日志独立。|
|在线电子表格|钉钉 DWS CLI 的 `drive info`、`doc info`、`sheet`。`csv-get` 定位、append 追加、range update 改格、set-dropdown 和 range set-style 设样式、export 导出，openpyxl 校验。|
|监控、打版|Git ls-remote、log、show、隔离裸库 fetch，SVN info、log、status、diff、update，Python urllib 调 Jenkins 任务、队列、构建接口。用 hashlib 核对源文件，JSON 持久化基线，JSONL 记事件和用例。|
|Unity|Unity Hub 找匹配版本，Unity Editor 独立启动。工程、Play 和场景操作优先 Unity MCP，游戏内界面、输入和取证优先工程 AIBridge，两者按任务独立使用。按项目授权用配套桥接读取 Game View 与运行状态，常规先回读状态和文本，截图只在视觉验收、失败取证或明确要求时取。独立 Editor 日志用于确认异常。|
|日志上传|先留存并核实日志内容。有获准的工程上传接口才自动上传，没有接口标「待上传」。点击和客户端提示都不算回执，按批次到获准后台核实。|
|操作限制|默认禁用 Computer Use、`@oai/sky` 和桌面键鼠模拟，工作区禁止时始终禁止。工具不可用时不自动改用桌面控制。桥接断连或找不到控件先排查连接、实例和工程接口，仍不行就标阻塞并继续其余可测项。|
|隔离测试|Python + lupa.lua51 或 lupa.lua54 运行固定版本真实 Lua 方法。用 unittest.mock 模拟外部依赖，按种子和输入回放。|
|持续执行|当前会话的后台命令、等待工具或获准的会话心跳。分别确认观察进程、最近成功检查、真实用例与写表证据。不要给短任务擅自增加常驻计划。|
|并行与修复|任务明确要求并行时可分代码逻辑、客户端表现，主会话负责单一打版和合表、亲自核验。配置问题按工作区规则办理。|
