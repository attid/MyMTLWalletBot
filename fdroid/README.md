# MTL Wallet repository

The Android Testnet workflow builds both release APKs without signing material.
A separate job runs the packaging checks with disposable keys on every run.
Only main can create the Pages artifact, and only with FDROID_ENABLED set
to true. The deployment job checks that main still points to this revision.

## One-time activation for attid/MyMTLWalletBot

1. Check that the repository has no other Pages content. Select GitHub
   Actions as the Pages source. A deployment replaces the whole Pages site.
   For custom domains, change repo_url in config.yml before initial publication.
2. With JDK 21 and OpenSSL, generate two keys once in a new private directory
   outside the checkout. Back up all four files in encrypted offline storage.
   Never regenerate these keys for an update.

   ```sh
   keys="$HOME/.local/share/mmwb-fdroid"
   bash fdroid/generate-keys.sh "$keys"
   ```

3. From the repository root, configure Actions secrets using the original
   files. The commands below use GNU base64 and GitHub CLI.

   ```sh
   base64 -w0 "$keys/apk.p12" | gh secret set FDROID_APK_KEY_B64
   tr -d "\n" < "$keys/apk.password" | gh secret set FDROID_APK_PASSWORD
   base64 -w0 "$keys/repository.p12" | gh secret set FDROID_REPO_KEY_B64
   tr -d "\n" < "$keys/repository.password" | gh secret set FDROID_REPO_PASSWORD
   ```

4. Set the Actions variable FDROID_ENABLED to true after reviewing workflow
   permissions and protecting main. Run Android Testnet manually on main.
   Future matching changes on main refresh the catalog automatically.
   Set the variable to false to suspend publication.

## Installation and updates

After a successful deployment, open
[the Testnet catalog](https://attid.github.io/MyMTLWalletBot/fdroid/repo/)
and scan its QR code in F-Droid. Verify the repository fingerprint against
a trusted copy of the certificate before adding it.

```sh
keytool -exportcert -alias repository -keystore "$keys/repository.p12" \
  -storepass:file "$keys/repository.password" | sha256sum
```

The APK and repository certificates have different roles. Losing the first
breaks in-place upgrades. Changing the second requires adding the repository
again. Debug builds use another certificate. Verify a backup before removing
a debug installation because uninstalling deletes local wallet data.

The catalog contains the latest APK for each enabled network. The Android workflow run
number is its version code. Use a fresh run for each release and retain the
workflow's run history. This is an independent repository, separate from
the official F-Droid catalog. Use disposable keys for testing.

## Mainnet release checklist

With FDROID_MAINNET_ENABLED unset or false the live catalog contains only
Testnet. CI always tests both catalog layouts with disposable keys.
The same workflow run number N determines both version codes.

| Application | Package | Version |
| --- | --- | --- |
| MTL Wallet Testnet | io.github.attid.mtl.testnet | 0.1.N |
| MTL Wallet | io.github.attid.mtl | 1.0.N |

1. Complete [device verification](../android/README.md#mainnet-preview)
   with a privately signed release candidate before enabling distribution.
   Verify the hosted asset links, Telegram pairing and backup recovery.
2. Check both packages can coexist and updating Testnet preserves its
   local accounts. Verify the APK signing certificate against assetlinks.json
   and the repository certificate against the original offline fingerprint.
3. Only after release approval, set FDROID_MAINNET_ENABLED to true in
   Actions and start a fresh Android Testnet workflow on main with
   FDROID_ENABLED still true. Check the existing repository QR and both
   package IDs in the signed index. Refresh an existing F-Droid client.
4. To suspend all catalog changes set FDROID_ENABLED to false. Publishing
   again with only FDROID_MAINNET_ENABLED disabled removes Mainnet from
   the catalog. Installed copies remain on devices without updates.
