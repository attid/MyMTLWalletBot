# Manual component image publication
## Files/Directories To Change
- .github/workflows/ci.yml
- docs/exec-plans/
## Edit Permission
- [x] Allowed paths confirmed by user.
- [x] No edits outside listed paths.
> Ок го
## Change Plan
1. [x] Add manual component selection with existing checks and main branch restriction.
2. [x] Verify selection, automatic path filtering and workflow syntax.

## Verification
actionlint v1.7.12 and git diff --check passed. Ran the filter locally for each component, invalid component, wrong branch and two historical automatic comparisons. No live dispatch.
