#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
docker compose up -d --build --wait --wait-timeout 180
web_binding=$(docker compose port gateway 80)
printf '\nWEB: http://%s\nEMAIL DEMO: http://%s/mail/\n' "$web_binding" "$web_binding"
