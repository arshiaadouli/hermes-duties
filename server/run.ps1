<#
.SYNOPSIS
    Restart the backend: stop whatever is listening on port 8002, then start the server there.

.DESCRIPTION
    From PowerShell, in any folder:   .\server\run.ps1
    From cmd or Explorer:             server\run.cmd

    1. Stops every process listening on the port, along with its child processes.
    2. Waits until the port is free.
    3. Runs `python -m app` with the server's .venv, in this terminal. Ctrl+C stops it.

    The port is passed to the server as PORT, which overrides PORT in .env.

.PARAMETER Port
    The port to free and serve on. Default 8002.
#>
param(
    [int]$Port = 8002
)

$serverDir = $PSScriptRoot
$python = Join-Path $serverDir '.venv\Scripts\python.exe'

if (-not (Test-Path $python)) {
    Write-Host "No virtual environment at $python" -ForegroundColor Red
    Write-Host 'Set it up first: README.md, section 1.'
    exit 1
}

function Get-PortListeners([int]$Port) {
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
}

# 1. Stop what holds the port. /T takes the child processes too (e.g. uvicorn --reload workers).
foreach ($id in @(Get-PortListeners $Port)) {
    if ($id -le 4) { continue }   # 0 = Idle, 4 = System (http.sys): not a process to kill
    $proc = Get-Process -Id $id -ErrorAction SilentlyContinue
    $name = if ($proc) { $proc.ProcessName } else { 'unknown process' }
    Write-Host "Stopping $name (PID $id) on port $Port"
    $null = & taskkill.exe /PID $id /T /F 2>&1
}

# 2. Wait for the port to be released.
$deadline = (Get-Date).AddSeconds(10)
while (($holders = @(Get-PortListeners $Port)).Count -gt 0) {
    if ((Get-Date) -gt $deadline) {
        Write-Host "Port $Port is still in use by PID $($holders -join ', '). Stop it yourself, then run this again." -ForegroundColor Red
        exit 1
    }
    Start-Sleep -Milliseconds 250
}

# 3. Start a new instance in this terminal.
Write-Host "Starting the backend on port $Port"
$env:PORT = "$Port"
Push-Location $serverDir
try {
    & $python -m app
}
finally {
    Pop-Location
}
exit $LASTEXITCODE
