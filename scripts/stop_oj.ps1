# Stop the local OJ by the process that listens on port 5000.
$ErrorActionPreference = "Stop"

$listener = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue
if (-not $listener) {
    Write-Output "OJ is not running on 127.0.0.1:5000"
    exit 0
}

$processId = $listener.OwningProcess | Select-Object -First 1
Stop-Process -Id $processId -Force
Write-Output "Stopped OJ process $processId"
