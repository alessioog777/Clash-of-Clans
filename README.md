# Clash-of-Clans

`cocbot` is a Python bot that plays Clash of Clans on Windows. It has two backends:

- `window` (default): the game window of **Google Play Games on PC**,
- `emulator`: a dedicated LDPlayer 9 instance over adb (`[bot] backend = "emulator"`).

Supervisor, watchdog and screen recognition are the same for both.

## Window backend (Google Play Games on PC)

Requirements: Google Play Games on PC is installed, Clash of Clans is installed in it and
you are signed in. The `[window]` section of the configuration holds the title prefix of
the game window, the frame size and the path of the Google Play Games launcher.

What the bot does:

- it finds the visible game window by its class and the configured title prefix; nothing
  that follows the prefix in the title is read, logged or stored,
- frames are captured with `PrintWindow`, input is posted to the window as mouse messages.
  The real mouse and keyboard are not used and the window is never activated, so it may be
  covered by other windows while you keep working,
- `cocbot start` launches the game through the Google Play Games launcher (the same launch
  link as the game's Start-menu shortcut); `cocbot stop` closes the game window.

Limits:

- Every frame is 1200x750 (`window.width` x `window.height`) and the bot keeps the client
  area of the window at that size. Google Play Games renders the game only at 16:10 and in
  5 % steps of the maximised window, so the usable sizes depend on the monitor (1200x750 is
  the 70 % step of a 1920x1200 screen at 150 % scaling). `cocbot doctor` fails for a
  configured size with another aspect ratio; whether a 16:10 size is one of the steps shows
  only once the window has that size, so run `cocbot start` and then `cocbot doctor` after
  changing it. A size that does not fit is an error that names the size to configure.
- Do not resize or maximise the game window while the bot runs: it sizes it back.
- A minimised window cannot be captured; the bot restores it without giving it the focus.
- Launching the game briefly takes the focus (Google Play Games shows its splash window).
- Running on a locked desktop is untested.
- The process must be per-monitor DPI aware; the bot refuses to use the window when a DPI
  compatibility override of `python.exe` prevents that.
- The "frozen frame" check of the watchdog does not help here: the village keeps animating
  behind every dialog, so two frames are never identical. In particular the game's
  "disconnected because of inactivity" dialog is not detected and not recovered while no
  screen definitions exist (the unrecognised-screen check is off then): `cocbot run` keeps
  reporting a running game until someone reloads it by hand.
- The second escalation step of the watchdog ("restart emulator" in the log) restarts the
  game session here: close the window, launch the game again, re-apply the size. The
  Google Play Games service itself is never stopped.

## Stage 1

This stage contains the foundation only:

- control of one dedicated LDPlayer instance (`ldconsole` for start/stop, `adb` for everything else),
- screenshots (`adb exec-out screencap -p`) and touch input (`adb shell input tap/swipe`),
- a data-driven framework that recognises which game screen is open
  (`config/screens.toml` plus PNG templates in `src/cocbot/assets/templates`).

No screen definitions are shipped yet, so every frame is classified as `unknown`.
Village routine, attacks, upgrade planning and town hall detection come in later stages.

## Stage 2a

This stage adds what the bot needs to run unattended, still without any game logic:

- game lifecycle over adb (installed, launch, foreground, force-stop, restart) for the
  package in `game.package`; the app is started with a package-restricted launcher intent,
  so no activity name is configured. "Foreground" means that the game's task is focused:
  a sign-in or permission dialog of another package on top of it does not count as lost,
- the supervisor loop of `cocbot run`: screenshot, classify, dispatch to the handler
  registered for that screen (only the do-nothing handler for `unknown` exists so far),
- a watchdog that escalates when something stays wrong for too long: restart the game,
  then restart the emulator, then give up with exit code 5. It watches for a lost adb
  device, the game not being in the foreground, unusable frames, a frozen frame and an
  unrecognised screen (that last check is off while no screen definitions exist). The
  restart counters are reset after a healthy period (`watchdog.healthy_reset_s` without
  a recovery action and without a symptom that lasted half of its threshold).

Every escalation is logged as one `event=escalation symptom=... action=...` line.
Timings and limits live in the `[game]`, `[supervisor]` and `[watchdog]` sections of
`config/default.toml`.

## Setup

Requirements: Windows, Python 3.12+ and either Google Play Games on PC (window backend) or
LDPlayer 9 installed in `C:\LDPlayer` (emulator backend).

```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

Settings live in `config/default.toml`. Put machine-specific overrides in
`config/local.toml` (not committed) or pass `--config PATH`.

### Emulator backend only: create the bot's own emulator instance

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
cocbot start                               # make the game window ready / boot the instance
cocbot stop                                # close the game window / quit the instance
cocbot screenshot [--label L] [--out DIR]  # save one frame as PNG (default: captures/)
cocbot tap X Y                             # tap a pixel of the frame (1200x750 / 1280x720)
cocbot swipe X1 Y1 X2 Y2 [--duration-ms N]
cocbot screen [--image PATH]               # classify the live screen or a saved PNG
cocbot run [--max-ticks N]                 # start the game and supervise it until Ctrl+C
cocbot capture --interval S --count N [--label L] [--out DIR]   # save N frames, S seconds apart
```

`python -m cocbot ...` is equivalent. Global options: `--config PATH`, `-v/--verbose`.
With the window backend `start` and `stop` act on the game window, with the emulator
backend on the dedicated instance. Only `cocbot start` and `cocbot run` launch the game or
the emulator; all other commands fail with a hint when it is not running. `cocbot run`
stops cleanly on Ctrl+C (exit code 0) and leaves the game (and the emulator) running.
Exit codes: 0 ok, 1 invalid input, 2 configuration error,
3 tool/window/emulator/adb/screenshot/game error (also an incomplete `capture`),
4 failed `doctor` check, 5 the watchdog gave up. Logs are written to `logs/`.

## Development

```
python -m pytest
ruff check .
ruff format --check .
```

The tests run offline: no game window, emulator, adb or ldconsole is needed.
