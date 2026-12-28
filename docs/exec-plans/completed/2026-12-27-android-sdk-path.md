# Resolve Android SDK manager

## Context
Run 52191614933 failed because sdkmanager was absent from PATH.

## Files/Directories To Change
- `.github/workflows/android.yml`

## Edit Permission
- [x] Allowed paths confirmed for Android workflow and requested fix.
- [x] No edits outside listed paths.

> правь комит и пуш

## Change Plan
1. [x] Invoke sdkmanager from ANDROID_HOME in both jobs.
2. [x] Check workflow syntax and local SDK discovery.

## Risks / Open Questions
Hosted runner must include Android command-line tools.

## Verification
actionlint and local SDK package listing.
