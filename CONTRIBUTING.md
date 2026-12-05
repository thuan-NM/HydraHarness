# Contributing to Lardva

Thank you for helping improve Lardva. Keep changes small, focused and backed by evidence, the same standard the harness asks of agents.

## Before you start

- Open an issue to discuss new skills, new providers or behavior changes before writing them.
- Read `payload/AGENTS.md` and `payload/.agents/POLICY.md`; contributions must not weaken their safety, verification or evidence rules.
- Python 3.11+ and Git are the only requirements. Do not add runtime dependencies.

## Making a change

- Edit canonical content once: skills live in `payload/.agents/skills/<name>/SKILL.md`. A new skill needs a matching shim in `payload/.claude/skills/<name>/SKILL.md` with identical `name` and `description` frontmatter.
- Keep skills provider-independent; provider specifics belong in `payload/.agents/providers.md` or the provider directories.
- Describe instruction-level guidance as guidance. Only claim enforcement for behavior implemented in the Python utilities.
- Update `README.md` and `CHANGELOG.md` when user-visible behavior changes.
- Add or update tests for utility and installer behavior.

## Verify

From the repository root:

```bash
python3 -B -m unittest discover -s tests -v
cd payload && python3 -B -m unittest discover -s .agents/scripts -p 'test_*.py' -v
```

Report the actual results in your pull request, including skipped or failing tests and why.

## Pull requests

- One logical change per pull request; no unrelated refactoring.
- Never commit secrets, credentials, customer data or proprietary code.
- By submitting a contribution you confirm you have the right to submit it. Contributions are licensed under the project's [MIT License](LICENSE).
