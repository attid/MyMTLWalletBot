#!/usr/bin/env bash
# Arguments: Testnet APK, new output directory, version code, optional Mainnet APK.
set -euo pipefail
umask 077
apk=$(realpath "$1")
site=$(realpath -m "$2")
version=${3:?Missing version code}
[[ $version =~ ^[1-9][0-9]*$ ]]
main=io.github.attid.mtl
apps=("$main.testnet")
apks=("$apk")
if (( $# == 4 )); then
  apps+=("$main")
  apks+=("$(realpath "$4")")
else
  [[ $# == 3 ]]
fi
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir repo metadata
cp "$root/fdroid/config.yml" .
cp "$root/pwa/static/192.png" icon.png
printf %s "${APK_KEY_B64:?}" | base64 -d > apk.p12
printf %s "${REPO_KEY_B64:?}" | base64 -d > repository.p12
unset APK_KEY_B64 REPO_KEY_B64
for i in "${!apps[@]}"; do
  app=${apps[i]}
  apk=${apks[i]}
  cp "$root/fdroid/metadata/$app.yml" metadata/
  prefix=0.1
  mode=testnet
  if [[ $app == "$main" ]]; then prefix=1.0; mode=mainnet; fi
  mkdir -p "metadata/$app/en-US"
  cp "$root/android/src/$mode/res/drawable-xxxhdpi/wallet.png" "metadata/$app/en-US/icon.png"
  aapt dump badging "$apk" > badging
  grep -F "package: name='$app' versionCode='$version' versionName='$prefix.$version'" badging
  if grep -q '^application-debuggable' badging; then exit 1; fi
  signed="repo/${app}_${version}.apk"
  apksigner sign --ks apk.p12 --ks-key-alias apk --ks-pass env:APK_PASSWORD \
    --out "$signed" "$apk"
  rm -f "$signed.idsig"
  apksigner verify --print-certs "$signed" > signer
  if [[ ${RELEASE_SIGNING:-} == true ]]; then
    pin=$(jq -er --arg app "$main" '.[] | select(.target.package_name == $app) |
      .target.sha256_cert_fingerprints[0] | ascii_downcase | gsub(":";"")' \
      "$root/pwa/static/.well-known/assetlinks.json")
    grep -Fx "Signer #1 certificate SHA-256 digest: $pin" signer
  fi
done
rm apk.p12
unset APK_PASSWORD
fingerprint=$(keytool -exportcert -alias repository -keystore repository.p12 \
  -storepass:env REPO_PASSWORD | sha256sum | cut -d" " -f1)
if [[ ${RELEASE_SIGNING:-} == true ]]; then
  [[ $fingerprint == faedd88d18d31504d7da5591a130cb5e8564b30759a8d17da0024b72dc429583 ]]
fi
export LC_ALL=C.UTF-8
fdroid update
unset REPO_PASSWORD
test -s repo/index.png
test -s repo/index-v1.jar
jarsigner -verify repo/entry.jar > verify.log
grep -F 'jar verified.' verify.log
jq -e --argjson count "${#apps[@]}" '(.packages | length) == $count' repo/index-v2.json
for app in "${apps[@]}"; do
  sha=$(sha256sum "repo/${app}_${version}.apk" | cut -d" " -f1)
  jq -e --arg app "$app" --arg sha "$sha" --argjson code "$version" '
    .packages[$app] | (.metadata.icon | length) > 0 and
    (.versions[$sha] | .manifest.versionCode == $code and .file.sha256 == $sha)
  ' repo/index-v2.json
done
address=$(jq -er .repo.address repo/index-v2.json)
[[ $(zbarimg --nodbus -q --raw repo/index.png) == "$address?fingerprint=${fingerprint^^}" ]]
unzip -p repo/entry.jar entry.json | jq -er '.index.sha256 + "  repo/index-v2.json"' | sha256sum -c -
rm -rf repo/status
mkdir "$site"
mkdir "$site/fdroid"
mv repo "$site/fdroid/"
chmod -R a+rX "$site"
