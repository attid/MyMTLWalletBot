#!/usr/bin/env bash
set -euo pipefail
compose() { docker compose -p mmwb-wallet-testnet -f docker-compose.testnet.yml "$@"; }
restore_api() { compose up -d --wait --wait-timeout 45 api; }
trap restore_api EXIT
compose stop api
test "$(curl --noproxy '*' --cacert wallet_api/.local/ca.crt -sS -o /dev/null --max-time 10 -w '%{http_code}' https://localhost:8443/api/v1/health)" = 502
(cd pwa && node testnet-smoke.mjs)
