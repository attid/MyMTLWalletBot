#!/usr/bin/env bash
set -euo pipefail
compose() { docker compose -p mmwb-wallet-testnet -f docker-compose.testnet.yml "$@"; }
root=https://localhost:8443
local_ca=wallet_api/.local/ca.crt
compose cp gateway:/data/caddy/pki/authorities/local/root.crt "$local_ca"
request() { curl --noproxy '*' --cacert "$local_ca" --max-time 10 -sS "$@"; }

# Check actual host bindings and isolation, not just the intended YAML.
docker inspect $(compose ps -q) | jq -e '
  length == 9 and
  ([.[].HostConfig.PortBindings[]?[]?] == [{"HostIp":"127.0.0.1","HostPort":"8443"}]) and
  (all(.[]; .State.Running)) and
  (all(.[]; (.NetworkSettings.Networks | keys | sort) ==
    ({"api":["api_net","device"],"horizon":["edge","lookup"],"link-device":["data","device","lookup"],"link-telegram":["data","lookup","telegram"],"dispatch":["data","dispatch_net"],"static":["frontend"],"gateway":["api_net","edge","frontend"],
      "redis":["data"],"firebird":["data"]}[.Config.Labels["com.docker.compose.service"]]
       | map("mmwb-wallet-testnet_"+.))))' >/dev/null
request --retry 4 --retry-all-errors -f "$root/api/v1/health" | jq -e '.status=="ok" and .network=="testnet"' >/dev/null
signing=false; if [[ ${WALLET_LINKING:-0} == 1 && -n ${TESTNET_SIGNER:-} ]]; then signing=true; fi
request -f "$root/api/v1/capabilities" | jq -e --argjson signing "$signing" --argjson enabled "$([[ ${WALLET_LINKING:-0} == 1 ]] && echo true || echo false)" '.network=="testnet" and .signing==$signing and .linking==$enabled' >/dev/null
request -f "$root/" | grep 'MTL · Testnet' >/dev/null
request -D - -o /dev/null "$root/api/v1/health" | grep -i '^cache-control: no-store' >/dev/null
code() { request -o /dev/null -w '%{http_code}' "$@"; }
test "$(code -H 'Origin: https://foreign.invalid' "$root/api/v1/health")" = 403
expected=405; if [[ $signing == true ]]; then expected=403; fi
test "$(code -X POST "$root/api/v1/sign/confirm")" = "$expected"
expected=404; if [[ ${WALLET_LINKING:-0} == 1 ]]; then expected=401; fi
test "$(code "$root/api/v1/wallets")" = "$expected"
test "$(code "$root/api/v1/openapi.json")" = 404
echo 'HTTPS, container isolation and wallet endpoint gates OK'
