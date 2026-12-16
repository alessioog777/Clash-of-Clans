# Context for AI assistants

Read this file first. It is the shared context for every AI assistant working on this
repository (Claude Code, Gemini / Antigravity, others). `GEMINI.md` only points here. The humans write German; code, comments and commit messages are English; issue and pull
request texts are German and short.

## What this project is

A bot for the mobile game Clash of Clans that should later run unattended: collect resources,
farm with attacks, choose the next upgrade. Two people work on it, each with an AI assistant.

The game runs in **Google Play Games on PC**. The bot captures the game window in the
background and sends background mouse messages; it never takes the focus and never moves the
real cursor. (The game crashes in the LDPlayer emulator; the emulator backend still exists in
the code but is not the active path.)

## Packages

| Path | Purpose | Touches the game |
|------|---------|------------------|
| `src/cocbot` | The bot: window backend, vision, screens, handlers, supervisor, CLI `cocbot` | yes |
| `src/cocdata` | Validated game data (buildings, town hall limits) as JSON plus loader | no |
| `src/cocplan` | Upgrade planner: next sensible upgrade for a village state | no |
| `src/coctarget` | Farming target selection: attack or skip an enemy village | no |
| `config/` | Default settings, screen definitions, village layout | |
| `tests/` | Offline tests, one folder per package for the pure-logic packages | |

`cocplan`, `cocdata` and `coctarget` are pure logic: standard library only, no I/O besides
reading the packaged data, deterministic. They must not import `cocbot`.

## Workflow rules

- Every task gets its own issue and its own branch (`feature/...`, `docs/...`), created from the
  current `origin/main`.
- Nothing goes to `main` directly. `main` is protected: pull request, one approval from the
  other person, green CI check `tests`. A push after an approval dismisses the approval.
- Never use `--admin`, never change branch protection, never force-push a branch someone else
  works on, never merge your own pull request unless the owner tells you to.
- Stage files by explicit path. Never `git add .` or `git add -A`.
- Never commit secrets, `.env`, `config/local.toml`, `captures/`, `logs/`, `__pycache__`,
  scratch scripts or notes. The repository root holds only the files allowed by
  `tests/test_repo_rules.py`.
- Commit with a GitHub noreply address, not a private e-mail address.
- A pull request description says: what is in it, what was verified, what was NOT verified,
  known limits.

## Quality bar

- Python 3.12. `python -m pytest -q` must pass (the full suite takes about four minutes; do
  not use `--noconftest`: `tests/conftest.py` also memoises template matching, see
  `tests/match_cache.py`), `python -m ruff check .` and `python -m ruff format --check .` must
  be clean. Show the real output when you report.
- Every file stays under 500 lines.
- Validate input at the boundaries and raise `ValueError` (or the package's own error type) with
  a message naming the field.
- Tests assert exact expected values. A rule without a test that fails when the rule is removed
  is not done. Tests must not assume the game data ends at a particular town hall level.
- Report honestly. Say what you did not run or could not check. Do not claim a value is verified
  against the wiki unless you compared it in this session.

## Rules for `cocbot` (code that touches the game)

- `win32.py` is the only module that may use `ctypes`; `proc.py` is the only one that may use
  `subprocess`. Never `SendInput`, `SetCursorPos` or `SetForegroundWindow`.
- Offline tests must never reach the real game window (an autouse fixture enforces this).
- Never log, store or commit the player name or any other player's name. Committed images are
  small crops without names; raw frames stay in the git-ignored `captures/` folder.
- The bot taps only when the classified screen is the expected one, checks again after each tap
  and waits on anything it does not recognise. When unsure it reads nothing rather than a wrong
  number.
- No code that hides the bot from the game or evades detection.

## Rules for the live game

The account is a real main account. An assistant may send input to the live game only when its
task says so, and then only the actions the task lists. Without such a list: read-only commands
(`cocbot screen`, `cocbot resources`, `cocbot bubbles`, `cocbot doctor`) are fine, input is not.
Never spend gems or money, never open shop, clan, chat or settings, never deploy troops unless
the task explicitly allows it. On an unknown screen: do not tap, capture it, report.

## Game data

Values come from the Clash of Clans Fandom wiki. The normal pages refuse automated requests; the
MediaWiki API works:
`https://clashofclans.fandom.com/api.php?action=parse&page=<Page>&prop=wikitext&format=json&redirects=1`
Record `source` and `fetched_at` in each data file. The wiki shows current game values.

## Where to look

- `README.md`: setup, configuration and every `cocbot` command.
- Open issues and pull requests: who works on what. Review tasks are posted as reviews on the
  pull request; read them with `gh pr view <n> --json reviews`.
