#!/usr/bin/env bash
# Runs on the server, from the app folder. Safe to run again: secrets and data are kept.
set -euo pipefail
cd "$(dirname "$0")/.."
site="$1"

if ! swapon --show | grep -q . && [ "$(awk '/MemTotal/{print $2}' /proc/meminfo)" -lt 3500000 ]; then
  echo "Small server: adding 2 GB of swap"
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile
  echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab >/dev/null
fi
if ! command -v docker >/dev/null; then
  echo "Installing Docker"
  curl -fsSL https://get.docker.com | sudo sh >/dev/null
fi

umask 077
touch .env
put() { grep -v "^$1=" .env > .env.new || true; printf '%s=%s\n' "$1" "$2" >> .env.new; mv .env.new .env; }
for k in POSTGRES_PASSWORD SECRET_KEY ADMIN_TOKEN; do
  grep -q "^$k=" .env || put "$k" "$(openssl rand -hex 24)"
done
put ENVIRONMENT production
put DATA_MODE live
put SITE_ADDRESS "$site"
if [ -f keys.env ]; then
  while IFS='=' read -r k v; do [ -n "$k" ] && put "$k" "${v%$'\r'}"; done < keys.env
  rm -f keys.env
fi

dc="sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml"
# One image at a time, so a small server does not run out of memory.
COMPOSE_PARALLEL_LIMIT=1 $dc build
$dc up -d --remove-orphans
for _ in $(seq 60); do
  if $dc exec -T api python -c "import urllib.request as u; print(u.urlopen('http://localhost:8000/api/health').read().decode())" 2>/dev/null | grep '"worker":true'; then
    echo "Running: https://$site"; exit 0
  fi
  sleep 2
done
echo "The app did not become healthy. Last logs:"; $dc ps; $dc logs --tail 40 api worker migrate; exit 1
