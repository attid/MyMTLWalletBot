#!/usr/bin/env bash
set -euo pipefail
umask 077
dir=${1:?Specify a new directory outside the checkout}
mkdir -m 700 -- "$dir"
for alias in apk repository; do
  openssl rand -hex 32 > "$dir/$alias.password"
  keytool -genkeypair -alias "$alias" -keyalg RSA -keysize 4096 -validity 10000 \
    -storetype PKCS12 -keystore "$dir/$alias.p12" -storepass:file "$dir/$alias.password" \
    -dname "CN=MTL Testnet $alias"
done
