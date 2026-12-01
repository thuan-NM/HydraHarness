## Summary

<!-- What changed and why. Link the issue if there is one. -->

## Verification

<!-- Exact commands run and their actual results (pass / fail / skipped / not run). -->

- [ ] `python3 -B -m unittest discover -s tests`
- [ ] `cd payload && python3 -B -m unittest discover -s .agents/scripts -p 'test_*.py'`

## Checklist

- [ ] No secrets, credentials or proprietary content
- [ ] No new runtime dependencies
- [ ] Safety, verification and evidence rules are not weakened
- [ ] README / CHANGELOG updated for user-visible changes
