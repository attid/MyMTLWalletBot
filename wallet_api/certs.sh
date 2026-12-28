#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${WALLET_CERT_ROOT:-wallet_api/.local}
for role in telegram device signer; do
  dir="$root/$role"
  mkdir -p "$dir"/{client,server}
  if test -f "$dir/ready"; then continue; fi
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=MTL-$role" -days 90 -keyout "$dir/ca.key" -out "$dir/ca.pem"
  for side in server client; do
    name="link-$role"
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$name" -keyout "$dir/$side/key.pem" -out "$dir/request"
    printf "subjectAltName=DNS:%s\nextendedKeyUsage=%sAuth\n" "$name" "$side" >"$dir/extensions"
    openssl x509 -req -days 60 -in "$dir/request" -CA "$dir/ca.pem" -CAkey "$dir/ca.key" -CAcreateserial -extfile "$dir/extensions" -out "$dir/$side/cert.pem"
    cp "$dir/ca.pem" "$dir/$side/ca.pem"
  done
  touch "$dir/ready"
done
if [[ "$root" == wallet_api/.local ]]; then mkdir -p "$root/signing"; fi
if [[ "$root" != wallet_api/.local ]]; then
  # Only the mounted leaf directories are readable by service users.
  for leaf in device/client device/server telegram/server telegram/client signer/server signer/client; do
    owner=10001
    if [[ "$leaf" == telegram/client || "$leaf" == signer/server ]]; then owner=${WALLET_BOT_UID:-0}; fi
    chown "$owner" "$root/$leaf" "$root/$leaf"/{ca.pem,cert.pem,key.pem}
    chmod 700 "$root/$leaf"
    chmod 400 "$root/$leaf"/{ca.pem,cert.pem,key.pem}
  done
  if [[ ! -e "$root/redis_password" ]]; then
    openssl rand -hex 32 >"$root/redis_password"
  fi
  chown 10001 "$root/redis_password"
  chmod 400 "$root/redis_password"
fi
