#!/usr/bin/env bash
set -euo pipefail
umask 077
for role in telegram device; do
  dir=wallet_api/.local/$role
  mkdir -p "$dir"/{client,server}
  if test -f "$dir/ready"; then continue; fi
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=Testnet-$role" -days 90 -keyout "$dir/ca.key" -out "$dir/ca.pem"
  for side in server client; do
    name="link-$role"
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$name" -keyout "$dir/$side/key.pem" -out "$dir/request"
    printf "subjectAltName=DNS:%s\nextendedKeyUsage=%sAuth\n" "$name" "$side" >"$dir/extensions"
    openssl x509 -req -days 60 -in "$dir/request" -CA "$dir/ca.pem" -CAkey "$dir/ca.key" -CAcreateserial -extfile "$dir/extensions" -out "$dir/$side/cert.pem"
    cp "$dir/ca.pem" "$dir/$side/ca.pem"
  done
  touch "$dir/ready"
done
mkdir -p wallet_api/.local/signing
