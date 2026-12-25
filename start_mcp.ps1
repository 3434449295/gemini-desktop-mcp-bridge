param(
    [string]$Config = "",
    [string[]]$Root = @(),
    [string[]]$MemoryFile = @(),
    [string]$MemoryWriteFile = "",
    [string]$Upstreams = "",
    [int]$Port = 18089,
    [string]$PublicBaseUrl = "",
    [switch]$EnableWrite,
    [switch]$EnablePwsh,
    [switch]$OAuth
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPy = Join-Path $here ".venv\Scripts\python.exe"
$py = if (Test-Path $venvPy) { $venvPy } else { "python" }
$server = Join-Path $here "mcp_http_server.py"

$cliArgs = @($server, "--port", "$Port")
if ($Config) { $cliArgs += @("--config", $Config) }
foreach ($r in $Root) { if ($r) { $cliArgs += @("--root", $r) } }
foreach ($m in $MemoryFile) { if ($m) { $cliArgs += @("--memory-file", $m) } }
if ($MemoryWriteFile) { $cliArgs += @("--memory-write-file", $MemoryWriteFile) }
if ($Upstreams) { $cliArgs += @("--upstreams", $Upstreams) }
if ($PublicBaseUrl) { $cliArgs += @("--public-url", $PublicBaseUrl) }
if ($EnableWrite) { $cliArgs += "--enable-write" }
if ($EnablePwsh) { $cliArgs += "--enable-pwsh" }
if ($OAuth) { $cliArgs += "--oauth" }

Write-Host "Starting Gemini Native MCP Gateway via $py ..." -ForegroundColor Cyan
Write-Host "Health check: http://127.0.0.1:$Port/healthz" -ForegroundColor DarkGray
& $py @cliArgs
