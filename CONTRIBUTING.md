# Contributing

## Setup
```sh
cp .env.example .env          # add DEEPSEEK_API_KEY
python -m pip install -e ./apps/api
pip install --no-deps -e ./tools/data-generation -e ./tools/evaluation
npm --prefix apps/web ci
```

## Checks before a pull request
```sh
python -m pytest -q                       # backend, tools, smoke tests
npm --prefix apps/web test                # web tests (Node 22.16+)
ruff check . && ruff format --check .     # Python style
```
Optional: `pip install pre-commit && pre-commit install` runs the basic checks on every commit.

## Commit messages
Use Conventional Commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`, with an optional scope, for example `feat(agent): add return-call greeting`.

## Rules
- Never commit `.env` files or API keys. Only the `*.example` files are tracked.
- `reference/` holds competition data from the organizers. Do not edit it or reuse it outside the competition.
- Keep docs in `docs/` (`reports/`, `guides/`, `architecture/`) and use lower-case kebab-case file names.
