#!/usr/bin/env bash
# Bring up the SearXNG backend for the web tools MCP server.
#
# Generates a secret on first run, starts the container bound to loopback, and
# verifies that the JSON API actually answers before declaring success.
set -euo pipefail

cd "$(dirname "$0")"

ENV_FILE=".env"
PORT="${SEARXNG_PORT:-8080}"

if [[ ! -f "$ENV_FILE" ]]; then
  if command -v openssl >/dev/null 2>&1; then
    SECRET="$(openssl rand -hex 32)"
  else
    SECRET="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  fi
  printf 'SEARXNG_SECRET=%s\nSEARXNG_PORT=%s\n' "$SECRET" "$PORT" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "Generated $ENV_FILE with a fresh secret."
fi

if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  echo "error: neither 'docker compose' nor 'docker-compose' is available." >&2
  exit 1
fi

echo "Starting SearXNG..."
"${COMPOSE[@]}" up -d

BASE="http://127.0.0.1:${PORT}"
echo -n "Waiting for ${BASE} to answer JSON"
for i in $(seq 1 45); do
  body="$(curl -fsS -H 'Accept: application/json' \
    "${BASE}/search?q=searxng&format=json" 2>/dev/null || true)"
  if [[ -n "$body" && "$body" == \{* ]]; then
    echo
    echo "SearXNG is up and serving JSON at ${BASE}"
    echo
    echo "Add this to your shell profile or .mcp.json env block:"
    echo "  SEARXNG_URL=${BASE}"
    exit 0
  fi
  echo -n "."
  sleep 2
done

echo
echo "error: SearXNG did not serve JSON within 90s." >&2
echo "Check the logs:  ${COMPOSE[*]} logs core" >&2
echo "Most common causes:" >&2
echo "  * 'json' missing from search.formats in config/settings.yml (403)" >&2
echo "  * server.limiter left enabled (429)" >&2
echo "  * secret_key still 'ultrasecretkey' (container exits at startup)" >&2
exit 1
