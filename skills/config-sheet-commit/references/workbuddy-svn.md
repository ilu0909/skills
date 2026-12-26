# WorkBuddy 单表提交

适用于本机使用 `svn_scope_guard.ps1` 的 DataSheets 工作副本。保留项目守卫的分类、冲突检查和 UTF-8 提交方式。准备步骤先对工作副本运行完整守卫，再在临时目录生成只扫描本次目标的守卫副本。若项目换用了其他守卫，先核对其单文件入口。

### 1. 固定已验收的版本

在目标工作副本核对表格差异、SVN 分支、锁及 `svn status -u`。记录此时文件的 SHA-256。将下一段的 `$wc`、`$table`、`$expectedUrl`、`$reviewedHash`、`$message` 设为本次核对值；`$skillDir` 为本 Skill 的绝对路径，`$python` 为本机 Python 3.9+ 可执行文件。每个任务使用新的临时目录，脚本会打印本次 MCP 配置路径。

本机 SlikSVN 在中文文件名测试中出现过文件已受控、按路径查询却返回 W155010 的情况。遇到该错误，先用 `svn ls --xml` 和 `svn info --xml` 核对实际目标；路径仍无法解析时，报告具体文件和客户端错误，保持原文件名和提交范围。

```powershell
$guard = Join-Path $env:USERPROFILE 'WorkBuddy/tools/svn_scope_guard.ps1'
$helper = Join-Path $skillDir 'scripts/sheet_commit_mcp.py'
$config = & $python -X utf8 $helper prepare --root $wc --file $table --url $expectedUrl --sha256 $reviewedHash --message $message --guard $guard
if ($LASTEXITCODE -ne 0) { throw '单表提交准备失败，请检查错误输出' }
```

### 2. 交给 WorkBuddy

在目标工作副本运行。通过 CLI 的 `--help` 核对账号可用模型，`$modelId` 按工作区分工选择。保留会话号和本次配置路径，以便核对回执。

```powershell
$sessionId = [guid]::NewGuid().ToString()
$tool = 'mcp__sheetsvn__commit_sheet'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
'请实际调用专用提交工具一次，并返回 SVN 修订号和路径。失败时返回原始错误。' |
    pnpm --silent --package=@tencent-ai/codebuddy-code@2.189.0 dlx codebuddy --print --model $modelId --session-id $sessionId --mcp-config $config --strict-mcp-config --tools "NoDefer($tool)" --allowedTools $tool --output-format json
```

核对末条 `type=result` 与本次 `session_id`。工具不可见时核对服务名、`--mcp-config`、`--strict-mcp-config`、`NoDefer` 与 `--allowedTools`，确认尚未提交后，用 `--resume $sessionId` 代替 `--session-id $sessionId` 续办。超时、回执缺失或已开始提交后报错时，先按文件查日志、内容和状态；确认仍需提交才重新准备。哈希变化时重新核对表格差异。

### 3. 独立回读

用 `svn log --xml -v -r $revision $table` 核对该版本只包含指定路径，中文备注与本次授权一致。用 `svn status $table` 和 `svn info $table` 核对本地改动及锁。多表任务逐笔记录实际结果，只续办尚未成功的表。
