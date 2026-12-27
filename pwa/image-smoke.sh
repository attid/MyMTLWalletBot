#!/usr/bin/env bash
set -euo pipefail
case "$1" in
  production) horizon=https://horizon.stellar.org ;;
  testnet) horizon=https://horizon-testnet.stellar.org ;;
  *) exit 2 ;;
esac
container=$(docker run --rm -d --read-only --tmpfs /data --cap-drop ALL -p 127.0.0.1::8080 "$2")
trap 'docker rm -f "$container" >/dev/null' EXIT
url="http://$(docker port "$container" 8080/tcp)"
curl -fs --retry 5 --retry-all-errors --retry-delay 1 -o /dev/null "$url/"
html=$(curl -fsS "$url/")
grep -Fq "connect-src 'self' $horizon" <<<"$html"
asset=$(grep -oE '_app/immutable/entry/start\.[a-zA-Z0-9_-]+\.js' <<<"$html" | head -1)
for path in / /service-worker.js /_app/version.json; do
  curl -fsSI "$url$path" | grep -i '^cache-control: no-cache'
done
curl -fsSI "$url/$asset" | grep -i '^cache-control: .*immutable'

# A reverse proxy forwards the public Host while terminating HTTPS.
docker stop "$container" >/dev/null
container=$(docker run --rm -d --read-only --tmpfs /data --cap-drop ALL -p 127.0.0.1::8080 \
  -e WALLET_ORIGIN=https://wallet.example "$2")
url="http://$(docker port "$container" 8080/tcp)"
curl -fs --retry 5 --retry-all-errors --retry-delay 1 -H 'Host: wallet.example' -o /dev/null "$url/"
test "$(curl -sS -o /dev/null -w '%{http_code}' -H 'Host: other.example' "$url/")" = 403
