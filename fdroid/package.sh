#!/usr/bin/env bash
# Arguments: unsigned APK, new output directory, expected version code.
set -euo pipefail
umask 077
apk=$(realpath "$1")
site=$(realpath -m "$2")
version=${3:?Missing version code}
[[ $version =~ ^[1-9][0-9]*$ ]]
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
app=io.github.attid.mtl.testnet
mkdir repo
cp -r "$root/fdroid/metadata" .
cp "$root/fdroid/config.yml" .
cp "$root/pwa/static/192.png" icon.png
printf %s "${APK_KEY_B64:?}" | base64 -d > apk.p12
printf %s "${REPO_KEY_B64:?}" | base64 -d > repository.p12
unset APK_KEY_B64 REPO_KEY_B64
signed="repo/${app}_${version}.apk"
apksigner sign --ks apk.p12 --ks-key-alias apk --ks-pass env:APK_PASSWORD \
  --out "$signed" "$apk"
rm apk.p12
unset APK_PASSWORD
rm -f "$signed.idsig"
apksigner verify --verbose --print-certs "$signed"
aapt dump badging "$signed" > badging
grep -F "package: name='$app' versionCode='$version'" badging
if grep -q '^application-debuggable' badging; then exit 1; fi
fingerprint=$(keytool -exportcert -alias repository -keystore repository.p12 \
  -storepass:env REPO_PASSWORD | sha256sum | cut -d" " -f1)
export LC_ALL=C.UTF-8
fdroid update
unset REPO_PASSWORD
test -s repo/index.png
test -s repo/index-v1.jar
jarsigner -verify repo/entry.jar > verify.log
grep -F 'jar verified.' verify.log
jq -e --arg app "$app" --argjson code "$version" \
  '.packages[$app].versions | any(.manifest.versionCode == $code)' repo/index-v2.json
address=$(jq -er .repo.address repo/index-v2.json)
[[ $(zbarimg --nodbus -q --raw repo/index.png) == "$address?fingerprint=${fingerprint^^}" ]]
sha=$(sha256sum "$signed" | cut -d" " -f1)
jq -e --arg app "$app" --arg sha "$sha" '.packages[$app].versions[$sha].file.sha256 == $sha' repo/index-v2.json
unzip -p repo/entry.jar entry.json | jq -er '.index.sha256 + "  repo/index-v2.json"' | sha256sum -c -
rm -rf repo/status
mkdir "$site"
mkdir "$site/fdroid"
mv repo "$site/fdroid/"
chmod -R a+rX "$site"
