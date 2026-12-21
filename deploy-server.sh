#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
python3 server-config.py
compose=(docker compose --env-file .env.server -f compose.server.yaml)
"${compose[@]}" config --quiet
"${compose[@]}" up -d --build
"${compose[@]}" restart proxy
for ((attempt=1; attempt<=60; attempt++)); do
    if curl --silent --fail --max-time 3 http://127.0.0.1:28000/health; then
        "${compose[@]}" exec -T api flask --app app seed-demo
        "${compose[@]}" ps
        exit 0
    fi
    sleep 2
done
"${compose[@]}" ps
"${compose[@]}" logs --tail 25 proxy api
exit 1
