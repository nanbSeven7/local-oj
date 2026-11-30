# Start the local OJ as an independent background process.
#
# This script is intentionally idempotent: if port 5000 is already serving,
# it exits without starting another instance. It is used both by the login
# scheduled task and by manual "start now" commands.

param(
    # Keep the scheduled-task action alive for the server's lifetime. Without
    # this, Task Scheduler may finish the action immediately after launch.
    [switch]$WaitForExit
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$logDir = Join-Path $root "data\logs"
$outLog = Join-Path $logDir "oj.out.log"
$errLog = Join-Path $logDir "oj.err.log"
$pidFile = Join-Path $root "data\oj.pid"

function Test-OjPort {
    $listener = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue
    return $null -ne $listener
}

if (-not (Test-Path -LiteralPath $python)) {
    Write-Error "Python venv not found: $python"
    exit 1
}

if (Test-OjPort) {
    Write-Output "OJ is already listening on 127.0.0.1:5000"
    exit 0
}

New-Item -ItemType Directory -Force -Path $logDir | Out-Null

# Keep the same local default used by run.py when no persistent env var is set.
if (-not $env:OJ_ADMIN_PASSWORD) {
    $env:OJ_ADMIN_PASSWORD = "admin123"
}
$env:PYTHONIOENCODING = "utf-8"

# python.exe is hidden; stdout/stderr go to files so a later diagnosis is possible.
$process = Start-Process `
    -FilePath $python `
    -ArgumentList @("run.py") `
    -WorkingDirectory $root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $outLog `
    -RedirectStandardError $errLog `
    -PassThru

$process.Id | Set-Content -LiteralPath $pidFile -Encoding ascii

$deadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 250
    if (Test-OjPort) {
        Write-Output "OJ started: http://127.0.0.1:5000 (pid $($process.Id))"
        if ($WaitForExit) {
            Wait-Process -Id $process.Id
        }
        exit 0
    }
    if ($process.HasExited) {
        Write-Error "OJ process exited early with code $($process.ExitCode); see $errLog"
        exit 1
    }
}

Write-Error "OJ did not start listening within 15 seconds; see $errLog"
exit 1
