# Start the SMA Regime Backtester web app and open the browser.
# Usage: right-click -> Run with PowerShell, or:
#   powershell -ExecutionPolicy Bypass -File start-app.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = $null
foreach ($candidate in @(
    "C:\Users\bindran\AppData\Local\Programs\Python\Python313\python.exe",
    (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
    (Get-Command py -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
)) {
    if ($candidate -and (Test-Path $candidate)) {
        $py = $candidate
        break
    }
}

if (-not $py) {
    Write-Error "Python not found. Install Python 3 or update the path in start-app.ps1"
    exit 1
}

$port = 8765
$url = "http://127.0.0.1:$port"
Write-Host "Starting SMA Regime Backtester on $url"
Write-Host "Press Ctrl+C to stop."
Write-Host ""

Start-Process $url
& $py -u app.py --port $port
