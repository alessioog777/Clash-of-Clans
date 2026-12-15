# Clash-of-Clans

`cocbot` is a Python bot that plays Clash of Clans inside the LDPlayer 9 Android emulator
on Windows.

## Stage 1

This stage contains the foundation only:

- control of one dedicated LDPlayer instance (`ldconsole` for start/stop, `adb` for everything else),
- screenshots (`adb exec-out screencap -p`) and touch input (`adb shell input tap/swipe`),
- a data-driven framework that recognises which game screen is open
  (`config/screens.toml` plus PNG templates in `src/cocbot/assets/templates`).

No screen definitions are shipped yet, so every frame is classified as `unknown`.
Village routine, attacks, upgrade planning and town hall detection come in later stages.

## Setup

Requirements: Windows, Python 3.12+, LDPlayer 9 installed in `C:\LDPlayer`.

```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

Settings live in `config/default.toml`. Put machine-specific overrides in
`config/local.toml` (not committed) or pass `--config PATH`.

### One-time: create the bot's own emulator instance

The bot only ever controls its own instance (default name `CocBot`, 1280x720, 240 dpi).
Instances listed in `emulator.protected_instances` are never touched.

```
python scripts/create_instance.py          # shows what would be run
python scripts/create_instance.py --yes    # creates the instance
```

Then start the instance once, install Clash of Clans in it by hand (LDPlayer store or APK)
and finish the game's first-run setup. The script also turns on *ADB debugging* for the new
instance (it is off by default and `ldconsole` has no flag for it). If you created the
instance some other way, set *Other settings > ADB debugging* to *Open local connection* in
its LDPlayer settings; without it `cocbot start` times out although Android is visibly running.

## Usage

```
cocbot doctor                              # read-only health checks with hints
cocbot start                               # launch the instance and wait for boot
cocbot stop                                # quit the instance
cocbot screenshot [--label L] [--out DIR]  # save one frame as PNG (default: captures/)
cocbot tap X Y                             # tap a pixel of the 1280x720 screen
cocbot swipe X1 Y1 X2 Y2 [--duration-ms N]
cocbot screen [--image PATH]               # classify the live screen or a saved PNG
```

`python -m cocbot ...` is equivalent. Global options: `--config PATH`, `-v/--verbose`.
Only `cocbot start` launches the emulator; all other commands fail with a hint when it is
not running. Exit codes: 0 ok, 1 invalid input, 2 configuration error,
3 tool/emulator/adb/screenshot error, 4 failed `doctor` check. Logs are written to `logs/`.

## Development

```
python -m pytest
ruff check .
ruff format --check .
```

The tests run offline: no emulator, adb or ldconsole is needed.
