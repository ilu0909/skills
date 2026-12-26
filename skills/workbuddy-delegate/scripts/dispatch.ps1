[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Project,
    [Parameter(Mandatory)][string]$Model,
    [Parameter(Mandatory)][guid]$SessionId,
    [Parameter(Mandatory)][string]$Task,
    [switch]$Resume,
    [string[]]$Tools,
    [string[]]$Allow,
    [switch]$AcceptEdits,
    [ValidateSet('auto', 'codebuddy', 'pnpm')][string]$Launcher = 'auto',
    [switch]$ReadOnly,
    [ValidateNotNullOrEmpty()][string[]]$ExpectedFile,
    [switch]$Draft
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $Project -PathType Container)) {
    throw "Project directory unavailable: $Project"
}
if ($ReadOnly) {
    if ($Tools -or $Allow -or $AcceptEdits) {
        throw 'ReadOnly supplies its own tool list. Omit Tools, Allow and AcceptEdits.'
    }
    $Tools = 'Read', 'Glob', 'Grep'
    $Allow = $Tools
}
if ($Launcher -eq 'auto') {
    $Launcher = if (Get-Command codebuddy -ErrorAction SilentlyContinue) { 'codebuddy' } else { 'pnpm' }
}
$program = Get-Command $Launcher -ErrorAction Stop
$cliArgs = @()
if ($Launcher -eq 'pnpm') {
    $cliArgs += '--silent', '--package=@tencent-ai/codebuddy-code@2.189.0', 'dlx', 'codebuddy'
}
$sessionFlag = if ($Resume) { '--resume' } else { '--session-id' }
$cliArgs += '-p', '--model', $Model, $sessionFlag, $SessionId.ToString(), '--output-format', 'json'
if ($Tools) { $cliArgs += '--tools', ($Tools -join ',') }
if ($Allow) { $cliArgs += '--allowedTools', ($Allow -join ',') }
if ($AcceptEdits) { $cliArgs += '--permission-mode', 'acceptEdits' }
if ($ReadOnly) { $cliArgs += '--strict-mcp-config' }
if ($Draft) {
    $Task += "`n`nProvide an editable first draft within the requested scope. Identify the source and how to preview it. Preserve the existing final deliverable. Codex will review, personally refine, and verify the final deliverable."
    $Task += "`nIf required input is inaccessible or the draft cannot be completed, start your response with BLOCKED and describe what remains."
}

function Get-DeliveryHash([string]$Path) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
    }
}

# UTF-8 on both sides of the native pipe, including Windows PowerShell 5.1.
$previousConsoleEncoding = [Console]::OutputEncoding
$previousOutputEncoding = $global:OutputEncoding
$pipeEncoding = New-Object System.Text.UTF8Encoding($false)
Push-Location -LiteralPath $Project
try {
    # Resolve relative delivery paths in the target project, including new files.
    $before = foreach ($file in $ExpectedFile) {
        $path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($file)
        if (Test-Path -LiteralPath $path -PathType Container) {
            throw "Expected a file, got a directory: $path"
        }
        [pscustomobject]@{ path = $path; hash = Get-DeliveryHash $path }
    }
    # Windows PowerShell 5.1 may read the runspace's global encoding for native stdin.
    $global:OutputEncoding = $pipeEncoding
    [Console]::OutputEncoding = $pipeEncoding
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $raw = $Task | & $program @cliArgs
    $cliExit = $LASTEXITCODE
    $timer.Stop()
} finally {
    $global:OutputEncoding = $previousOutputEncoding
    [Console]::OutputEncoding = $previousConsoleEncoding
    Pop-Location
}

try {
    $events = ($raw -join [Environment]::NewLine) | ConvertFrom-Json
} catch {
    throw "Invalid CLI JSON (exit $cliExit, session $SessionId). Inspect the original task before retrying."
}
$receipt = $events | Where-Object { $_.type -eq 'result' } | Select-Object -Last 1
if (-not $receipt -or $receipt.session_id -ne $SessionId.ToString()) {
    throw "Missing or mismatched final receipt (exit $cliExit, session $SessionId)."
}
if ($cliExit -ne 0 -or $receipt.is_error -isnot [bool] -or $receipt.is_error -or
    ($receipt.subtype -and $receipt.subtype -ne 'success') -or [string]::IsNullOrWhiteSpace($receipt.result)) {
    throw "CLI task failed (exit $cliExit, session $SessionId): $($receipt.result)"
}

# A valid CLI result can still describe blocked work. Only Codex accepts delivery.
$lastMessage = $events | Where-Object {
    $_.role -eq 'assistant' -and $_.sessionId -eq $SessionId.ToString() -and $_.providerData.model
} | Select-Object -Last 1
$files = foreach ($item in $before) {
    $after = Get-DeliveryHash $item.path
    $state = if (-not $after) { 'missing' }
        elseif ((Get-Item -LiteralPath $item.path).Length -eq 0) { 'empty' }
        elseif ($after -eq $item.hash) { 'unchanged' }
        elseif ($item.hash) { 'changed' }
        else { 'created' }
    [pscustomobject]@{ path = $item.path; state = $state }
}
$denials = @($receipt.permission_denials | Where-Object { $_ })
$issues = @(
    if ($denials.Count) { 'permission_denied' }
    if ($receipt.result -match '^\s*BLOCKED\b') { 'blocked' }
    if ($files | Where-Object { $_.state -in 'missing', 'empty', 'unchanged' }) { 'check_files' }
)
[pscustomobject]@{
    session_id = $receipt.session_id
    requested_model = $Model
    reported_model = $lastMessage.providerData.model
    elapsed_seconds = [math]::Round($timer.Elapsed.TotalSeconds, 1)
    # A blocked draft still needs a personal refinement pass after recovery.
    requires_refinement = [bool]$Draft
    status = if ($issues.Count) { 'needs_attention' }
        elseif ($Draft) { 'pending_refinement' }
        else { 'pending_review' }
    issues = $issues
    files = @($files | Where-Object { $_ })
    result = $receipt.result
    permission_denials = $denials
} | ConvertTo-Json -Depth 8
