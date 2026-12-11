#!/usr/bin/env bash
# Pull and run a published Agent Toilet image. Pass the previous tag to roll back.
#
# Example (replace the sample SHA with the full commit SHA of a published build)
#   sudo ./deploy-image.sh ghcr.io/misaka-0721/agent-toilet:sha-0123456789abcdef0123456789abcdef01234567
set -euo pipefail

if [[ $# != 1 || "$1" == --help ]]; then
  echo "Usage: $0 ghcr.io/owner/agent-toilet:sha-<commit-sha>"
  [[ ${1:-} == --help ]]
  exit
fi

export APP_IMAGE="$1"

# Read the runtime configuration from this script, even on a VM with no checkout.
compose() {
  docker compose --project-name "${COMPOSE_PROJECT_NAME:-agent-toilet}" -f - "$@" <<'COMPOSE'
services:
  app:
    image: ${APP_IMAGE:?Pass a published image to deploy-image.sh}
    ports:
      - "127.0.0.1:${PORT:-8000}:8000"
    environment:
      PUBLIC_HOST: ${PUBLIC_HOST:-agenttoilet.com}
      CLAUDE_LISTING_URL: ${CLAUDE_LISTING_URL:-}
      VISIT_TIMEOUT_SECONDS: ${VISIT_TIMEOUT_SECONDS:-150}
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/state', timeout=2).close()"]
      interval: 30s
      timeout: 3s
      retries: 3
    restart: unless-stopped
COMPOSE
}

# Pull first so a registry error leaves any running container in place.
compose pull app
# Use the pulled image and wait for the app's health check.
compose up -d --no-build --pull never --wait --wait-timeout 90 app
compose ps app
