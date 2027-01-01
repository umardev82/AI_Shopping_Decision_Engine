# Puts the app on a Google Cloud server. Run "gcloud auth login" first. Safe to run again after a change.
# Example: powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1 -Project my-project
param(
  [Parameter(Mandatory = $true)][string]$Project,
  [string]$Instance = 'ai-shopping',
  [string]$Zone = 'us-west1-a',
  [string]$Site = ''   # your own domain; empty = a free sslip.io name made from the server's IP
)
$env:CLOUDSDK_CORE_DISABLE_PROMPTS = '1'
$root = Split-Path $PSScriptRoot -Parent
$at = @('--project', $Project, '--zone', $Zone)
function Assert-Ok($what) { if ($LASTEXITCODE -ne 0) { Write-Host "Failed: $what" -ForegroundColor Red; exit 1 } }

$ip = gcloud compute instances describe $Instance @at --format='value(networkInterfaces[0].accessConfigs[0].natIP)'
Assert-Ok 'finding the server. Check the project name, and run: gcloud auth login'
$net = (gcloud compute instances describe $Instance @at --format='value(networkInterfaces[0].network.basename())')
if (-not $Site) { $Site = ($ip -replace '\.', '-') + '.sslip.io' }
Write-Host "Server $ip, address https://$Site"

# Open only the web ports, and only for this server.
$rule = "$Instance-web"
if (-not (gcloud compute firewall-rules list --project $Project --filter="name=$rule" --format='value(name)')) {
  gcloud compute firewall-rules create $rule --project $Project --network $net --direction INGRESS --allow 'tcp:80,tcp:443' --source-ranges '0.0.0.0/0' --target-tags $rule
  Assert-Ok 'opening ports 80 and 443'
}
gcloud compute instances add-tags $Instance @at --tags $rule
Assert-Ok 'tagging the server'

$tmp = Join-Path $env:TEMP ('deploy-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $tmp | Out-Null
try {
  tar -czf "$tmp\app.tgz" -C $root --exclude .venv --exclude node_modules --exclude .env --exclude private_storage --exclude dist --exclude __pycache__ --exclude .pytest_cache --exclude .ruff_cache backend frontend scripts Caddyfile docker-compose.yml docker-compose.prod.yml
  Assert-Ok 'packing the app'
  # Only these settings go to the server. It makes its own database password, secret key and admin token.
  $names = 'TAVILY_API_KEY|SERPAPI_API_KEY|FIRECRAWL_API_KEY|OPENAI_API_KEY|MODEL_INTENT|MODEL_EXTRACT|MODEL_EXPLAIN|SERPAPI_MAX_PRODUCTS'
  $keys = @(Get-Content "$root\backend\.env" | Where-Object { $_ -match "^($names)=." })
  [IO.File]::WriteAllText("$tmp\keys.env", ($keys -join "`n") + "`n")
  gcloud compute ssh $Instance @at --command 'mkdir -p ~/shopping && chmod 700 ~/shopping'
  Assert-Ok 'connecting to the server'
  gcloud compute scp "$tmp\app.tgz" "$tmp\keys.env" "${Instance}:shopping/" @at
  Assert-Ok 'copying the app'
} finally { Remove-Item -Recurse -Force $tmp }

gcloud compute ssh $Instance @at --command "cd ~/shopping && chmod 600 keys.env && rm -rf backend frontend scripts && tar -xzf app.tgz && rm app.tgz && sed -i 's/\r`$//' scripts/server-setup.sh Caddyfile && bash scripts/server-setup.sh $Site"
Assert-Ok 'starting the app on the server'
Write-Host "Done: https://$Site" -ForegroundColor Green
