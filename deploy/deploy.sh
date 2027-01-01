#!/bin/bash
# Usage: git archive HEAD | ssh <server> /opt/bytecity/deploy.sh
# Builds the new version, starts it, and puts the old one back if it isn't healthy.
set -euo pipefail
cd /opt/bytecity
exec 9>.deploy.lock
flock -n 9 || { echo "Another deployment is running."; exit 1; }

src=$(mktemp -d)
trap 'rm -rf "$src"' EXIT
tar -x -C "$src"

echo "Building..."
docker build -q -t bytecity-backend:new "$src/backend" & backend=$!
docker build -q -t bytecity-frontend:new "$src/frontend" & frontend=$!
wait $backend
wait $frontend

mkdir -p caddy
SITE=$(grep '^SITE_ADDRESS=' .env | cut -d= -f2-)
docker run --rm -e SITE_ADDRESS="$SITE" -v "$src/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2 \
  caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1 || { echo "The Caddyfile is not valid."; exit 1; }

[ -x backup.sh ] && docker compose ps -q postgres | grep -q . && ./backup.sh
for app in backend frontend; do
  docker image inspect "bytecity-$app:current" >/dev/null 2>&1 && docker tag "bytecity-$app:current" "bytecity-$app:previous"
  docker tag "bytecity-$app:new" "bytecity-$app:current"
done
cp "$src/deploy/compose.yaml" compose.yaml
cp "$src/deploy/Caddyfile" caddy/Caddyfile

if docker compose up -d --wait --wait-timeout 180 --remove-orphans; then
  docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile >/dev/null 2>&1
  docker image prune -f >/dev/null
  echo "Deployed."
  exit 0
fi

echo "The new version is not healthy. Its last log lines:"
docker compose logs --tail 40 backend frontend
if docker image inspect bytecity-backend:previous >/dev/null 2>&1; then
  for app in backend frontend; do docker tag "bytecity-$app:previous" "bytecity-$app:current"; done
  docker compose up -d --wait --wait-timeout 120 && echo "The previous version is running again."
fi
exit 1
