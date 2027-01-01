# Starts PostgreSQL, Redis, the API (port 8000), the Celery worker and beat, and the web app (port 5173).
# Run: powershell -ExecutionPolicy Bypass -File scripts\start.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$py = '.\.venv\Scripts\python.exe'

function Test-Port($port) {
    $c = New-Object Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $port); $true } catch { $false } finally { $c.Dispose() }
}
if ((Test-Port 8000) -or (Test-Port 5173)) { throw 'Port 8000 or 5173 is in use. The app may already be running.' }

# --- PostgreSQL ---
$pg = "$env:ProgramFiles\PostgreSQL\17\bin\pg_ctl.exe"
if (-not (Test-Path $pg)) { throw 'PostgreSQL 17 was not found. Install it, or use docker compose.' }
& $pg -D "$root\.pgdata" status | Out-Null
if ($LASTEXITCODE -ne 0) {
    $p = Start-Process -FilePath $pg -ArgumentList "-D `"$root\.pgdata`" -l `"$root\.pgdata\server.log`" -w start" -WindowStyle Hidden -PassThru
    $p.WaitForExit()  # not -Wait: that would also wait for the database itself to end
    & $pg -D "$root\.pgdata" status | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'The database did not start. See .pgdata\server.log' }
}

# --- Redis (in Docker) ---
if (-not (Test-Port 6380)) {
    cmd /c 'docker info >nul 2>&1'
    if ($LASTEXITCODE -ne 0) {
        $dd = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
        if (-not (Test-Path $dd)) { throw 'Docker Desktop was not found. Install it, or run Redis yourself on port 6380.' }
        Write-Host 'Starting Docker Desktop. This can take a minute...'
        Start-Process $dd
        $end = (Get-Date).AddMinutes(3)
        do { Start-Sleep 2; cmd /c 'docker info >nul 2>&1' } while ($LASTEXITCODE -ne 0 -and (Get-Date) -lt $end)
    }
    cmd /c "docker compose -f `"$root\docker-compose.dev.yml`" up -d --wait 2>&1"
    if ($LASTEXITCODE -ne 0) { throw 'Redis did not start. See the message above.' }
}

# --- App ---
Set-Location "$root\backend"
& $py -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'The database update failed. See the message above.' }
function Open-Window($title, $dir, $command) {
    Start-Process powershell -WorkingDirectory "$root\$dir" -ArgumentList '-NoExit', '-Command', "`$Host.UI.RawUI.WindowTitle = '$title'; $command"
}
Open-Window 'Shopping: API' 'backend' "$py -m uvicorn app.main:app --port 8000"
Open-Window 'Shopping: worker' 'backend' "$py -m celery -A app.workers.celery_app worker --pool=threads --concurrency=4 --loglevel=info"
Open-Window 'Shopping: beat' 'backend' "$py -m celery -A app.workers.celery_app beat --schedule `$env:TEMP\shopping-beat --loglevel=info"
Open-Window 'Shopping: web' 'frontend' 'npm.cmd run dev'
Write-Host 'Open http://localhost:5173 in a few seconds. To stop: close the four new windows, then run scripts\stop-services.ps1.'
