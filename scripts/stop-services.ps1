# Stops the project's PostgreSQL and Redis. Data is kept.
$root = Split-Path $PSScriptRoot -Parent
& "$env:ProgramFiles\PostgreSQL\17\bin\pg_ctl.exe" -D "$root\.pgdata" -m fast stop
cmd /c "docker compose -f `"$root\docker-compose.dev.yml`" stop 2>&1"
