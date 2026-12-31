# Clash-of-Clans

`cocbot` is a Python bot that plays Clash of Clans on Windows. It has two backends:

- `window` (default): the game window of **Google Play Games on PC**,
- `emulator`: a dedicated LDPlayer 9 instance over adb (`[bot] backend = "emulator"`).

Supervisor, watchdog and screen recognition are the same for both.

For players there is **Cocbot.exe** (see Releases): a double click opens the window of the
bot, everything else is loaded and kept up to date by itself, in `%LOCALAPPDATA%\Cocbot`
(`start.log` there says what was loaded and what went wrong). With arguments, as in
`start /wait Cocbot.exe --version`, it writes to the console it was started from.

## Window backend (Google Play Games on PC)

Requirements: Google Play Games on PC is installed, Clash of Clans is installed in it and
you are signed in. The `[window]` section of the configuration holds the title prefix of
the game window, the frame size and the path of the Google Play Games launcher.

What the bot does:

- it finds the visible game window by its class and the configured title prefix; nothing
  that follows the prefix in the title is read, logged or stored,
- frames are captured with `PrintWindow`, input is posted to the window as mouse messages.
  The real mouse and keyboard are not used and the window is not activated (but see
  `--fix-screen`), so it may be covered by other windows while you keep working,
- `cocbot start` launches the game through the Google Play Games launcher (the same launch
  link as the game's Start-menu shortcut); `cocbot stop` closes the game window.

Limits:

- The game keeps the shape the screen had when it was started. The bot reads 16:10 and 16:9
  (1920x1080) and never changes such a screen unless you ask for it. At 16:9 village care,
  home attacks, the night village with its battles and upgrades, the rewards, the hero
  equipment and the builder's apprentice work; ranked attacks and the bases of the clan war
  are refused with a message. For those two, and on a screen of
  another shape (3:2, 4:3), `cocbot start --fix-screen` and `cocbot run --fix-screen`
  close the game, give the screen a 16:10 mode, start the game and put the screen back as
  soon as the game window exists; the window of `cocbot panel` offers it as a button. The
  change is never stored in Windows, and a helper process puts the screen back when the bot
  is killed meanwhile. The game window gets the focus for a moment afterwards. This happens at every
  restart of the game in that run, at most six times an hour. A screen
  without a 16:10 mode, or one that is turned upright, is refused and nothing is changed (a run
  on a 16:9 screen without such a mode plays on it as it is).
  While another program shows the screen in a size of its own (a full-screen game), the bot
  changes nothing either: a start says so and ends, a run waits up to three hours. When you
  lock Windows meanwhile, the screen goes back after the unlock, and a run goes on.
- Every frame is 1200x750 (`window.width` x `window.height`) and the bot keeps the client
  area of the window at that size; a 16:9 picture is put together into such a frame
  (`wide_view.py`). Google Play Games renders the game only in 5 %
  steps of the maximised window, so the usable sizes depend on the monitor (1200x750 is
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
  behind every dialog, so two frames are never identical. Dialogs are therefore recognised
  as screens (see Stage 2b): the "disconnected because of inactivity" dialog is answered
  with its reload button, any other dialog of that style is reported and left alone.
- The second escalation step of the watchdog ("restart emulator" in the log) restarts the
  game session here: close the window, launch the game again, re-apply the size. The
  Google Play Games service itself is never stopped.

## Stage 1

This stage contains the foundation only:

- control of one dedicated LDPlayer instance (`ldconsole` for start/stop, `adb` for everything else),
- screenshots (`adb exec-out screencap -p`) and touch input (`adb shell input tap/swipe`),
- a data-driven framework that recognises which game screen is open
  (`config/screens.toml` plus PNG templates in `src/cocbot/assets/templates`).

Stage 1 itself shipped no screen definitions; the first ones came with stage 2b.
Attacks, upgrade planning and town hall detection come in later stages.

## Stage 2a

This stage adds what the bot needs to run unattended, still without any game logic:

- game lifecycle over adb (installed, launch, foreground, force-stop, restart) for the
  package in `game.package`; the app is started with a package-restricted launcher intent,
  so no activity name is configured. "Foreground" means that the game's task is focused:
  a sign-in or permission dialog of another package on top of it does not count as lost,
- the supervisor loop of `cocbot run`: screenshot, classify, dispatch to the handler
  registered for that screen (in this stage only the do-nothing handler for `unknown`),
- a watchdog that escalates when something stays wrong for too long: restart the game,
  then restart the emulator, then give up with exit code 5. It watches for a lost adb
  device, the game not being in the foreground, unusable frames, a frozen frame and an
  unrecognised screen (that last check is off while no screen definitions exist). The
  restart counters are reset after a healthy period (`watchdog.healthy_reset_s` without
  a recovery action and without a symptom that lasted half of its threshold).

Every escalation is logged as one `event=escalation symptom=... action=...` line.
Timings and limits live in the `[game]`, `[supervisor]` and `[watchdog]` sections of
`config/default.toml`.

A locked Windows session (lock screen) pauses the window backend: the game then ignores
every posted input although screenshots still arrive. Every tap, swipe and wheel turn is
refused before it is sent (`cocbot tap`/`swipe` exit with code 6), `cocbot run` logs
`event=session_locked` once, sends nothing, restarts nothing and checks again every
`supervisor.lock_poll_s` seconds; the watchdog sees no tick meanwhile. A step that the lock
interrupts (an attack, an upgrade, a builder-menu call, a HUD zoom) ends without stopping
its routine; a menu call that the lock ends (`event=menu_interrupted`) counts toward no
limit unless its confirm went out before the lock, a confirm is never sent while locked,
and a menu call that fails while the session is locked (a tap the game swallowed as it
locked: "the menu did not open") is read as the lock, not as a failure; so is a wall call
that ends aborted, stuck or not_home, or a screen other than the village after a wall or
menu call, while the session is locked (`event=upgrade_interrupted`). After the unlock
(`event=session_unlocked locked_s=...`) the screen is looked at afresh. `cocbot doctor`
shows the lock in its `session` row. The lock is read from the input desktop (`Default`
while the user works, `Winlogon` on the lock screen), with the lock flag of the session
as the second opinion when the desktop gives no answer.

## Stage 2b

First real screens and the first game logic, for the window backend (1200x750 frames).
`config/screens.toml` and `config/village.toml` name the frame size they were measured
for; a backend with another frame size (the emulator) gets no definitions from them.
`cocbot doctor` loads both files and says so; a file holds one frame size, so definitions
for another backend go into files of their own (`vision.screens_file`,
`village.layout_file`).

Recognised screens and what `cocbot run` does on each:

| Screen | Recognised by | Action |
|---|---|---|
| `village` | three HUD icons (attack, build, gem) | village routine, see below |
| `loading` | the shield of the game logo, anywhere in the upper third (the splash art and the place of the logo change) | wait |
| `disconnected` | the inactivity dialog: dialog box, one button, title text | tap the reload button, at most once per `supervisor.tap_cooldown_s` (20 s) |
| `popup` | a news or offer window: the village HUD at half brightness behind it and a red close button | tap the X where it was found, at most once per `supervisor.tap_cooldown_s` |
| `system_dialog` | any other dialog of the same style | never tapped; a warning once a minute |
| `unknown` | everything else | wait |

A dialog is drawn over the village, so both match; the screen with the higher `priority`
wins. A loading screen, inactivity dialog or popup that stays for `watchdog.stuck_screen_s`
(120 s) goes up the normal ladder (restart the game, ...). An unknown system dialog does
not: it may be "another device is connecting", and the bot must not fight the phone.

Village routine:

- **Resource counters.** Gold, elixir, dark elixir and gems are read from the top right
  corner with digit templates of the game font (no OCR). The reader returns nothing rather
  than a wrong number: an unknown glyph shape, two digits that fit almost equally well, an
  irregular gap or a glyph without the black shadow the font has below every stroke
  (something bright behind the counter bar) make the counter `unknown`. The counters count
  up for a second or two after loading and after collecting, so a value is stored (and
  logged as `event=resources ...`) only when two consecutive ticks read the same number.
- **Collecting.** The white collect bubbles above mines, collectors and drills are found
  by masked template matching and verified by the colour of their icon. A bubble is tapped
  only inside the safe region of `config/village.toml` (no button column, top panel or
  bottom bar), clear of its border and of the excluded HUD areas. One tap collects every
  building of a kind, so a pass taps each kind at most once and at most
  `village.max_taps_per_pass` times in total; passes are `village.collect_interval_s`
  apart. After every tap a fresh frame must still show the village, otherwise the pass
  stops. The HUD icons that identify the village stay visible beside a dialog, so before
  every tap the pass also looks for the box itself (a large connected patch of the
  dialogs' fill colour inside the safe region) and taps nothing while there is one
  (`event=collect_blocked`). A kind whose bubble stays after the tap (storage full) is
  left alone for `village.no_effect_backoff_s`. Collecting neither pans nor zooms: the
  bubbles are matched at the size of the default view (after loading) and 5 % smaller
  (the village `cocbot upgrade` leaves zoomed out); `village.collect_enabled = false`
  turns collecting off. The HUD bars are semi-transparent: on a zoomed-in village bright
  scenery behind them can hide digits. When a counter that `--attack` or `--upgrade`
  waits for is unreadable, the village is zoomed out with one wheel turn (the turn of the
  upgrade routine, after two looks at the plain lit village) and read again on a fresh
  frame (`event=hud_zoom_out reason=unreadable:...`), at most once per
  `village.hud_zoom_interval_s` (0 = never); a dry run only logs `hud_would_zoom_out`.

Language: the game runs in English (decision of 18.12.); German is no longer supported.
The village, loading and popup anchors are icons, the counters are digits and the dialog
shape is geometry, so they do not depend on the language. Only the title text tells the
inactivity dialog from other dialogs: `disconnected` matches the title "Anyone there?"
(`dialog/disconnected_title_en.png`) and the button "RELOAD GAME"
(`dialog/reload_game_en.png`), and taps the middle of the button where it was found
(419, 427 on the capture). A dialog of that shape with another title stays a
`system_dialog`: the bot waits and logs (the watchdog decides).

Unknown screens are collected live: `cocbot run` saves a frame of an `unknown` or
`system_dialog` screen that stays for 2 s to `captures/unknown/` (gitignored, full frames
show names), at most one per minute and 20 per run.

Only one command at a time sends input to the game: `cocbot run`, `cocbot scout`, `cocbot attack`,
`cocbot tap` and `cocbot swipe` hold the lock file `logs/input.lock` while they run and
refuse to start (exit code 3) while another one holds it. Stop `cocbot run` before
scouting. `cocbot doctor` also checks the scout layout file.

The only labels the attack search matches as text are English: the "End Battle" button
(`attack/end_battle_en.png`, `battle` and `scout` screens). The "Find a Match" button was
seen in two looks (pale and lit), so its gold coin has two crops.

`cocbot attack` and `cocbot run --attack` refuse to start (exit code 1) while the screens
config defines no `battle_active` ("Surrender" button) or `battle_result` ("Return Home")
screen: without them every frame after the first deploy is `unknown`, so an attack would
put down one unit, wait and lose the battle. The shipped config defines both.

## Enemy buildings

`python -m cocbot.enemy_cli IMAGE...` reads full frames of an enemy village, zoomed out and
before the first troop, and prints the map (scale, middle) and the town hall, storages and
air-relevant defenses it is sure of, with tile and confidence. It never opens the game. An
attack uses the air defenses for its spells by `[zap]` (off by default; `Cocbot.exe` uses it on a
town hall 12, with `[bot] detect_account`, which switches it off for every other one); lightning and
earthquakes left over go to the next air defense that stands, else to another defense. It knows
five sceneries (`SCENERIES` in `enemy_map.py`; four of them from one or two pictures only):
any other one is `map: unknown`. What is not listed was not
recognised, it may still be there. `cocbot run --attack` saves one picture per attacked
village in `captures/enemy/` (gitignored, at most 20 per run);
`scripts/build_enemy_templates.py` measures the recognition on the labelled villages, each
with the pictures of the others, and rebuilds the assets.

### Which village is attacked

With `[opponent] mode = "use"` a village with enough loot (`attack.min_loot`) is zoomed out
and judged before it is accepted (`enemy_strength.py`): **good** when its eagle artillery is
not loaded (the dome is open) or its air defenses are weak (at most early town hall 11),
**bad** when neither is so and at least about half of its walls have level 13 (blue), or
when its town hall is not recognised (only 11 and 12 are known), else **middle**. On a 16:9
screen the troop bar can hide the town hall: a village where none is seen is middle there. A village on an unknown scenery is middle too, and
blue walls do not count on the winter night with its blue floor. In 49 attacks of one town hall 12 account with dragons, good ones gave three
stars 13 of 17 times, middle ones 5 of 16 and bad ones never (0 of 16); the rule was chosen
on the same attacks, so expect less. With `avoid_loaded_eagle = true` a village whose eagle
artillery is loaded is at most middle. The first `good_first` villages of a search are
attacked only when good, then also when middle; a bad one never: when only bad ones are left the search ends at home. The log
line `scout_strength` says what was seen. "shadow" only logs it. The looks are cut by
`scripts/build_enemy_strength.py`.

In every mode: after a "Next" the game ignored (seen after turns of the wheel) an attack drags
the map 50 pixels, at most once per village (`scout_unstick`). It does not
(`scout_unstick_withheld`) unless two reads of the troop bar agree on a row of untouched cards
without a gap and no picture shows a line like the white one over a selected card. The reads
alone are no proof: the reader can miss a selected card. `cocbot scout` never drags.

### Gaps and edge points

The game tints the ground it refuses olive and draws a red line around it;
`enemy_outline.py` reads both per tile. Two switches use it, both off by default:

| Setting | Values | Meaning |
| --- | --- | --- |
| `[gaps] mode` | `off`, `shadow` | log holes inside the base of an accepted village (`gap_seen`); needs `[opponent] mode` `shadow` or `use`. `use` is refused: no troop goes into a gap yet |
| `[gaps] max_distance` | tiles, 4 | a gap counts as `useful` this near to an air defense the spells leave |
| `[gaps] min_tiles` | 2 | and with at least this many tiles |
| `[edge_points] mode` | `off`, `shadow`, `use` | fixed deploy points on refused ground: logged (`edge_points`), or with `use` moved to the next free tile further out |
| `[edge_points] anchor` | `off`, `shadow`, `use` | fixed deploy points that lie inside the edge of the measured field go straight out to it: logged (`edge_anchor`), or done |
| `[edge_points] step_out` | `off`, `shadow`, `use` | a deploy point the game refused goes 0.9 tiles out before every further try, up to three times: the first step logged (`edge_step_out`), or done |

The gap is looked for after the village was accepted, the edge points right before the first
spell or troop, each within 1 s. Too late, an error, an unknown scenery (`why=no_map`) or no
tint on screen (`why=no_outline`, always so on the sceneries `workshop` and `winter_night`) changes nothing: the fixed points are used. A village
attacked only because the search could not go on gets no `gap_seen`.

Do not expect every point in `refused=` to fail: a tap less than a tile inside the line is
mostly taken (75 of 80 in the attacks of 23.12.2026). On free ground all 955 were taken; the
5 lost taps were all on refused points.

`anchor` is for a large base in a view where the fixed points lie on the field itself: on
24.12.2026 the game refused 6 of 7 of them, each more than 1.2 tiles inside the red line. It
needs only the map (no colours) and leaves points at the edge or further out alone.
`step_out` also works without a map. Where a moved point takes a troop, the points of the
side that took none yet follow it. After a row in which no troop went out all go one step,
and a point refused there goes back first (`edge_step_back`). After 4 refusals on a side
(`edge_points_given_up`) the points refused alone are used only when no other is left.
Taps lost on a point that took a troop before count as a slow PC, not as a refusal. On a 16:9
screen a step that would end under a button is left out. Both are `off` in the repository (set
them in `config/local.toml`) and on in `Cocbot.exe`.

## Stage 3b

`cocbot troops [--image PATH]` reads the row of cards at the bottom of an enemy village
(`scout` and `battle`) from one frame and prints one line per card, left to right:
`slot 1: troop archer x5 state=ready at 118,641` (`state` is `ready`, `selected`, `empty`,
`deployed`, `spent` or `unknown`). It sends no input; only `cocbot attack` (below) selects
cards and deploys, and the troop bar stays a forbidden region of the scout routine.

- Cards are found by their shape, not by fixed positions (where a card is depends on the
  army): every card ends in a light rim over a dark outline at one height
  (`config/attack.toml`). A rim-like shape of another length makes the read `unclear`.
- The kind (`troop`, `spell`, `siege`, `hero`) comes from the colours of the three rows of
  that rim, the unit from a picture of the card art (`assets/templates/troop_bar`). All
  three rows must fit: one row of a hero card is the same row of a spell card in a darker
  frame, the three together are not. A card of an unknown kind or unit is still listed,
  as `unknown`.
- The count `xN` of troop and spell cards is read with the digit templates of the village
  counters behind a template of the `x`; without a clear `x`, with a glyph that is not
  clearly a digit or with anything else in the header it is `x?`. The count ends at a
  fixed place (`count_right_slack`): one that lost its last digit is `x?`, not a shorter
  count.
- Known limits: everything was measured on one army (archer, P.E.K.K.A, wall wrecker,
  barbarian king, archer queen, grand warden, two spells) in three battles. A selected, a
  used-up and a deployed card are read by their own forms (`troop_cards.py`); the unit of
  a deployed card is not (its picture changes). A card in a form that was not measured is
  not listed at all: the dark grey card of a hero that is down (no health bar) is missing
  from the read for as long as it shows, as are single frames in which a card flashes or
  changes its form. The reader cannot see that a card is missing: in half-faded frames between the
  clouds and the village whole cards are left out without `unclear`, and the slot numbers
  count only the cards that were found. Identify a card by unit and position, never by
  its slot number, and use a read only on the `scout` or `battle` screen. Only the digits
  1 and 5 were seen in a real count; the other digits are tested
  with the digits of the village counters. A clan castle card, more cards than fit the
  bar and three-digit counts were never seen. Right after the clouds a faint haze can
  make the kind of a card `unknown` for a frame; `confirm_bar` keeps only what two reads
  agree on (two reads that miss the same card agree as well).

### The attack (`cocbot attack`)

One call makes one attack and is a command of its own; `cocbot run --attack` (stage 4)
starts the same routine between its village chores.

- `cocbot attack [--max-next N] [--edge EDGE] [--dry-run]` searches like `cocbot scout`
  and attacks the first village whose gold plus elixir is at least `attack.min_loot` (a
  value that cannot be read counts as 0; when that is what makes the loot too low, the
  village is zoomed out and read once more, `scout_loot_again` in the log). Without such a
  village it ends the search and goes home. Exit codes as for `scout`: 0 done or no target, 3 given up, 1 usage or
  configuration.
- `--edge sw|se|nw|ne` only changes which edge of the plan is tried first; the other edges
  follow in the order of the plan and are still used when the game refuses the first.
- A changed plan can be on trial: with `[attack] trial_file = "config/attack_trial.toml"` in
  `config/local.toml` every second battle of that army plays it, also after a restart
  (`logs/plan_trial.json`). Off by default.
- The trial that comes with the bot, `electro_warden`, uses the ability of the Grand Warden from
  18 s on as soon as the Dragon Duke has at most 60 % of his health (or has fallen) or the Warden
  at most 50 %, else after 36 s like `electro` (`warden_early`). `electro` only logs that moment
  (`warden_would_fire`); `battle_report` holds both.
  Only bases whose town hall is found above y = 380 take part; on all others the bot plays
  `electro` and no turn is used up. The log says so for both plans
  (`attack_plan_chosen name=... trial_eligible=true|false`). Leave `[edge_points]` off during a
  trial: it would correct refused points of `electro` only.
- The Battle Blimp can be compared with the Stone Slammer: `[attack] siege_trial = true` in
  `config/local.toml` (off by default; only `cocbot run --attack`, never ranked or war battles).
  In every battle of `siege_trial_plan` with a filled clan castle (its Rage is in the troop bar)
  the bot opens "Change Troops" on the siege card, which takes up to 6 s of the scouting time; it
  does not when the village was found more than 10 s ago. When both machines are offered, chance
  decides which one goes, each once in every two such battles, also after a restart
  (`logs/siege_trial_turns.json`). Both go out at the same time and place. Every battle of the
  plan gets a line in `logs/siege_trial.jsonl`: start card, what was offered, `assigned` (null
  without a turn, `why` says why), the card in the end, what went out, stars, percent, and
  whether the town hall fell. `python scripts/siege_trial_report.py` compares the two against
  town hall 19 (`--level` for another one). Leave army and plan alone while it runs, and no
  `trial_file` for the same plan: its battles do not count here.
- Every battle ends with a line `battle_report`: plan, `trial_eligible`, side, place and level of
  the town hall, cards left over, stars, percent. `python scripts/compare_plans.py
  logs/cocbot.log*` compares the plans against town hall 19 (`--level` for another one;
  `--distress`: only the battles in which a hero was in distress before the time of the
  ability). The log
  keeps about 8 MB; for a long trial save the files before that or raise
  `[logging] backup_count`.
- The bot attacks from the upper right only when the town hall is clearly nearer from there than
  from the upper left (`enemy_hall.NE_OVER_NW`), else from the upper left. `attack_side` logs
  the level and the leads (`level`, `lead`, `ne_over_nw`).
- The plan (`config/attack_plan.toml`) says which unit goes to which numbered point of an
  edge, how many per point and when; the points and buttons are named in
  `config/battle.toml`. Units the troop bar does not show are left out.
- With troops in the clan castle the siege card shows its banner. When the plan has a step
  for the Stone Slammer, the card is changed to it before the first troop: the green button
  on the card, then the slammer in the window "Change Troops", both found by picture and at
  most two tries in 6 s (`attack_siege.py`). If that fails the banner itself is put down
  (`clan_banner`). The game remembers the machine that was chosen last: a Battle Blimp on the
  card, or the Flame Flinger the game puts there when a donated machine is used up, is
  changed back to the Slammer the same way, and goes out by its own step (`battle_blimp`,
  `flame_flinger`, `siege_barracks`) when that fails or no Slammer is offered. A second card of a spell, from
  the clan castle, is `<spell>_clan`.
- Before anything is put down the view is zoomed out and proven with the mouse wheel:
  one notch in and six out must each move the picture (the game takes the wheel; a
  village can arrive zoomed out already), two more out must not (it is at its limit). If
  that or the troop bar cannot be established, the battle is ended while that is still
  free. Measured live on two villages: the notch in and the turn out end on the same view
  as six and two notches out alone (shift below 0.05 pixels, same scale).
- The deploy points of `config/battle.toml` lie two tiles outside the area buildings can
  stand on; the code accepts 1.5 to 2.5 tiles. The game refuses troops inside a red
  outline about one tile around the buildings, so on a village built out to its edge the
  earlier points (1.2 tiles inside to 0.9 tiles outside that area) were all refused.
- Every input goes through one tapper (`attack_tap.py`). It takes a fresh frame and a
  second look, sends nothing unless the frame is a battle screen at full brightness (the
  reward popup dims it: the routine waits and never taps it) with no dialog or window
  over it, and only inside areas fixed in code: the upper middle of a card, a deploy
  point in the outer ring of the map on its own side (the map of the code, whatever the
  layout file says), a spell point on the map, the buttons of the way home. On an enemy
  village the troop bar is read from the second look and a third frame is checked right
  before the input (screen, windows, brightness: a few milliseconds). Each kind of input
  has a budget per run.
- A deployment counts only when the count on the card drops (or a hero/siege card turns
  deployed). A point that takes nothing twice in a row is blocked and its neighbour is
  used; before the first troop is out, two blocked points move the attack to the next
  edge. "End battle" is tapped only while nothing is out; v1 never surrenders.
- After the plan it waits for the result (bounded), reads it, taps "home", closes the
  notification and news popups, taps the one button of the "star bonus earned" window
  (it claims the bonus, which is free), opens the star bonus chest and ends when the
  village has stayed on screen for some seconds. Ctrl+C and errors take the same way
  home first.
- New screens: `battle_active` (troops out, the red button says "surrender"; with the
  first star it says "end battle" again and the screen is `battle`), `reward_popup` (the
  event window that dims and stops a battle), `battle_result`, `notification_popup`,
  `star_bonus`, `bonus_chest` and `chest_reward`. Their anchors are labels. `battle_active`
  ("Surrender"), `reward_popup` ("Pick a Reward!", two sizes), `battle_result` ("Return
  Home", the button only, so a lost battle should match too; only a victory was seen),
  `bonus_chest` ("Tap!") and `chest_reward` ("Continue") are cut from one English battle
  (captures/en/atk2) and matched on every frame of it only where they belong.
  `star_bonus` and `notification_popup` ("Not now", live 23.12.) follow; a defeat result and
  a surrender confirmation are not defined (`unknown`, nothing is tapped). Only `cocbot attack` acts on them. `cocbot run` taps on none of them and restarts the
  game when one of them stays, as for an unknown screen. While a star bonus waits a flame
  circles the attack button of the village, so the `village` screen accepts a weaker
  match of that one icon (score 0.8 instead of 0.9, difference 22 instead of 10).
- Verified live: each of the four edges in one battle (`cocbot attack --edge E`): the
  game took every point used, no tap was without effect. The two-tile points of `ne`
  were taken on a village built out to its edge; `sw`, `se` and `nw` were tried on
  villages with free space between the points and the buildings.
- Not verified yet: armies other than the one of the recorded battles, the elixir value
  on light scenery, the claim button of the star bonus window (recorded frames only), the
  two-tile points of `sw`, `se` and `nw` on a village built out to that edge, and the
  edge of the map (not measured).
- Known gap: a reward popup that opens in the few tens of milliseconds between the last
  look and the input is not seen. Card taps lie below its three reward cards; most
  deploy points and both spell points lie on them.

## Stage 4: farming in `cocbot run --attack`

Off by default: without `--attack` `cocbot run` behaves as before. With it, the handler of
the village screen (`farm.py`) first does the village chores (counters, collect) and then
starts one attack of `cocbot attack` (same plan, same `attack.min_loot`, `scout.max_next`
taps on "next") when all of this holds (`[farm]` in `config/default.toml`):

- the village has been on screen for `village.settle_s` and no collect tap was sent in
  this tick;
- at most `farm.max_attacks` attacks per run and `farm.max_attacks_per_hour` per sliding
  hour, and `farm.min_interval_s` since the start of the last attack;
- gold, elixir and dark elixir are not all full, that is at least `farm.full_fraction`
  (0.95). Nothing has to be set for that (`storage_fill.py`): the coloured bar behind each
  counter tells how full the storage is, on two looks in a row; a bar that cannot be
  measured counts as not full, and a village without dark elixir (the gems are in its row)
  has two storages. Where a capacity is known the number counts instead of the bar: one set
  as `farm.gold_capacity`, `elixir_capacity` or `dark_elixir_capacity`, or the one that
  `[bot] detect_account` looked up (that one only while the bar does not show room: the
  storage may have been upgraded since). While such a counter has not been read the farm
  waits; every attack forgets the storages, so the next one waits until the village has
  confirmed new values (two equal reads). While all are full: one attack per
  `farm.full_interval_s`, or none with 0 (the default; the `.exe` has 3600).

By default (`min_interval_s` 20, `max_attacks_per_hour` 40, `max_attacks` 1000) one attack
follows the other until the storages are full.

Whether the army is ready is not read in the village: nothing there shows it without a
tap, and the army window (on the way of every search) was only ever recorded with a full
army. Instead a battle whose troop bar shows fewer than `farm.min_troops` troop units
(spells, heroes and siege machines not counted) is ended before anything is deployed, which
is free (the search fee is spent); that attack counts as `skipped` and farming goes on after
the next interval, from three in a row on after 15 minutes (`farm_skipped_wait`).

A search that accepts no village (`no_target`) also waits for the next interval; from
three in a row on farming waits an hour after each (`farm_no_target_wait`). A search that
shows no village within `scout.search_timeout_s` is left with "Return Home" of the clouds
(`scout_search_left`); farming goes on after 2, 10, then 30 minutes (`farm_no_opponent`). An
attack given up before anything was deployed, home again, waits 10, 30, then 60 minutes
(`farm_backoff`). Any other end is broken off (`farm_broken_off`): the way home was not found,
an error, troops were out, or a fresh frame after the attack does not show the village. No
attack starts then while the game is anywhere else; once the village is shown again
(`farm_village_back`) the next one comes after 1, 10, 30, then 60 minutes, at least 4 when a
battle may have been running. Only `dry_run`, Ctrl+C and an error that ends the run stop
farming for good (`event=farm_stopped ...`). The
attack keeps its own tapper, budgets and screen checks; the supervisor itself still taps
nothing on attack, battle or result screens and restarts the game when one of them stays.
`cocbot run --attack --dry-run` lets the first attack log its first tap and stop, which
ends farming for that run. Log events: `farm_wait why=...` (when the reason changes),
`farm_attack`, `farm_attack_end`, `farm_home`, `farm_stopped`.

A window that lies over the village and has no screen of its own (the profile, the settings,
an item) is closed by its red X once it has stayed for 10 s (`window_x_tap`,
`stray_window.py`): only where windows have it, and only when the village is seen dimmed
behind it. A window that stays after three taps gets the game restarted, like any dialog.
The attack menu and the army windows, open when a run starts, are closed after 6 s
(`left_open_tap`, `left_open.py`).

`cocbot run --attack --once` makes exactly one attack and ends (`farm_once_end`). The user asked
for it, so full storages and the limits of `[farm]` do not hold it back. A search that found no
battle, or was given up before anything was deployed, is repeated after 20 s (120 s when the
connection was lost), three in all; an attack that was cut off is not made again.

Not verified live: everything of this stage is tested offline only (models of the game).

## Stage 5: `cocbot upgrade` (walls with gold or elixir)

`cocbot upgrade` spends a full gold or elixir storage on ONE wall upgrade per call: zoom
the village out, tap a wall segment, tap the beige "Upgrade" button of its bar that pays
with the chosen resource (coin icon: gold, drop icon: elixir), check the confirmation
dialog, tap its green confirm, prove the payment by that resource's counter, tap grass to
deselect. Off by default in `cocbot run`; `cocbot run --upgrade` does one call
between the village chores (with `--attack`: chores, upgrade, attack).

- **Zoom-out.** When the village checks pass, the wheel turns at (600, 330): -10, +1 (must
  move the view), -2 (back to where -10 left it), -2 (must not move it); else `aborted` (a
  turn withheld by a popup, or a view not at rest within 10 s: `skipped`). How far it zooms
  out depends on where the camera stands (live: the same view from every zoom; after a
  reload 1.045 times that view, 27 pixels lower), so each look finds the reference view of
  `config/upgrade.toml` by two view probes (shore rocks, forest edge; scale 0.97..1.08,
  offset up to 60 pixels); map points are mapped onto the view frames A and B found (both
  within 2 pixels) and checked again. The village stays zoomed out (collecting also searches
  bubbles 5 % smaller).
- Set `upgrade.town_hall_level` (default 0: `cocbot upgrade` refuses with exit code 2),
  `upgrade.resources` (`["gold"]` by default; `"gold"` and/or `"elixir"`, dark elixir is
  refused) and the capacity of each, `farm.gold_capacity` / `farm.elixir_capacity` (a
  storage must hold `farm.full_fraction` of it). The level caps the price at the highest
  wall cost of that level in the game data (1,500,000 at town hall 12); the storage must
  also be at least that cap. Of the configured storages that qualify, the fullest (value /
  capacity) pays; on a tie the one listed first. `--resource gold|elixir` forces one.
  Wall points (`[[wall]]`) outside the collect safe region or in a forbidden area are
  refused (loader and each tap). A point whose plain bar shows, on two looks, no button of
  the chosen resource is skipped for the rest of the run only when it shows no button of
  any configured resource either, the second time in a run (the bar is saved as
  `upgrade_no_button`; once may be a bar that was not read); otherwise the call ends
  `skipped` and the point stays. A bar price read over the cost cap counts as no button.
  The buttons are found by the hammer alone (the map shows through their bodies: live
  19.12., English "Wall (Level 13)", the elixir button was missed by the whole template),
  and the deselect after a wall tap may use the view of that tap when snow keeps the view
  probes from being found but both still stand where the tap found them.
  A wall tap after which the selection check sees nothing (no banner, hammer or blue
  button; live 17.12.: w5, a disconnect followed within seconds) ends the call
  `skipped` without a deselect tap and saves the frame (`upgrade_no_selection`,
  `upgrade_wall_missed`); the second such miss of a point in a run skips it for the rest
  of the run. Such a miss may have selected an object whose bar the check does not know
  (an obstacle, a decoration); no upgrade can follow, the next wall tap replaces it. A tap
  that visibly selects anything but a wall ends the call `aborted` (deselected, the point
  skipped for the run).
- **The elixir confirm** is checked by its drop at the place of the gold coin
  (`confirm_icon`, `assets/templates/upgrade/confirm_drop.png`, cut from a live dialog on
  17.12.: wall to level 13, 750 000 elixir). Without that file every elixir dialog is
  closed with its X unconfirmed and a run warns once (`upgrade_confirm_icon_missing`).
  Any failed dialog check saves its frame to `captures/` (`upgrade_dialog_<reason>`).

Every input: frame A, frame B right before the send, the limiter (2 s per target) and the
budget of the call (wheel 4, wall 2, upgrade button 1, confirm 1, dialog X 1, deselect 2,
11 in all). Checked: the village (lit, zoomed out, nothing covering it or selected, a free
builder and the counters of the configured resources each read twice alike, the chosen
one full and at least the cap); the bar (the wall banner "Wall (Level n)" with no word in
front of it, so "Town Hall" never passes, exactly one beige button with the icon of the
chosen resource and a white price, no gem; frame B finds it within 3 pixels); the dialog
(`upgrade_dialog`, no popup or system dialog over it, the title "Upgrade Wall to" where a
centred wall title starts and "to Level" right after it, build time "None", the green
"Confirm" with the icon of the resource, no gem, no blue magic-item confirm, a green price
at most the cap and that resource's storage; frames A and B show the same price, frame C
right before the send repeats the quick checks; the confirm is sent at most once and never
retried); the payment (the counter of that resource drops by exactly the price, two equal
reads, within `upgrade.verify_s`). Never tapped:
anything blue or with a gem, the gold-pass banner, shop, builder counter, gem areas,
attack, chat, event arrow (forbidden rectangles in `src/cocbot/upgrade_layout.py`), and
any unexpected screen: that ends the call as `stuck` with a capture in `captures/`.

Outcomes: `done`, `skipped` (not full, no builder, no button, a passing popup...),
`dry_run` (`--dry-run` logs the turns and the wall tap on the view as it is; zoomed in:
`skipped`), `aborted` (zoom-out not proven, or a check failed after a tap: the dialog is
closed with its X, the selection deselected), `stuck`, `unverified` (confirm sent, exact
drop of the counter not seen), `not_home` (a building still selected, or off the village). Exit code
0 for the first three, 3 for the rest. `--read IMAGE` prints every check of a saved frame
(each bar button with its icon and whether it pays each configured resource, the dialog
verdict per resource); `--wall NAME` uses one point. In `cocbot run --upgrade`, `max_upgrades` and
`max_upgrades_per_hour` count calls that sent the confirm, `min_interval_s` spaces all
calls; anything but `done` or `skipped`, or 3 skipped calls in a row that turned the wheel
and tapped no wall, stops upgrading for the run (`upgrade_stopped`); a call whose walls
showed no button and that got back home goes on after 600 s, doubled for each such call
in a row (`upgrade_no_button_backoff`), and the third in a row stops. A bar titled
"Wall (Level N)" with N at least the town hall's last wall level (game data; TH12: 13)
gets no button tap: the wall is deselected, its point dead for the run
(`upgrade_wall_maxed source=title`; an unread title is left to the dialog,
`source=dialog`); 4 such walls in a row back the wall path off by 600 s, doubled for each
further 4, at most 4 h, without stopping (`upgrade_maxed_backoff`). After a verified
menu purchase the next wall call takes at most the free builders the menu read
(`menu_paid builders=`); none left: skipped without input. With `--dry-run` the
first call ends it quietly (`upgrade_dry_run_done`). Every call forgets the storage
counters; a call is due when at least one configured resource is known, full and at
least the cap. An `upgrade_dialog` met by the supervisor is closed with its X (once per run)
only with `--upgrade`. Log events: `upgrade_wait why=...`, `upgrade_call`, `upgrade_wheel`,
`upgrade_would_wheel`, `upgrade_zoomed_out`, `upgrade_decision`, `upgrade_tap`,
`upgrade_would_tap`, `upgrade_tap_withheld`, `upgrade_no_button`, `upgrade_wall_missed`,
`upgrade_bar_button`, `upgrade_view_kept`, `upgrade_no_button_backoff`, `upgrade_wall_level`,
`upgrade_wall_maxed`, `upgrade_maxed_backoff`, `upgrade_paid`,
`upgrade_end`, `upgrade_stopped`, `upgrade_stuck`, `upgrade_capture`,
`upgrade_confirm_icon_missing` (`upgrade_decision`, `upgrade_paid` and `upgrade_end` carry
`resource=`).

Not verified: the price is read only as the GREEN discounted price above a crossed-out old
price; without a discount every call ends `aborted` (`price_unreadable`). Never seen: a
wall dialog at another level or with a red price, fewer than 5 builders, white bubbles on the zoomed-out village. Only wall point w1 was tapped live
zoomed out (bar and banner as at the default zoom); w2 and w3 are measured only.

### Walls only

`cocbot run --attack --upgrade --walls-only` (or `walls_only = true` in `[upgrade.menu]`, or the
card "Wall Farm") farms and puts the loot into walls. Off by default. While a gold or elixir
storage of `[upgrade] resources` is at least `farm.full_fraction` full, a call between two
attacks opens the builder menu, pages down to the first wall row whose level the town hall
allows and buys one wall after the other with the fuller storage. It ends below
`walls_until_fraction`, when the next wall is not covered, or at `walls_max_per_call` and
`walls_max_per_hour`. No building, hero, "New" row or town hall is started, and the wall points
of `config/upgrade.toml` are not used. Without a wall in the list (`no wall left to upgrade`)
the menu is opened again only after `menu_retry_s`, and the farm goes on.

It needs `upgrade.town_hall_level`, the capacities `farm.gold_capacity` and
`farm.elixir_capacity` (`menu_walls_only_off` in the log says so), one free builder, and
`resources = ["gold", "elixir"]` for elixir to be spent too. The price of the row, of the
button and of the dialog have to agree and be covered. Gems are never spent, wall rings only
with `use_wall_rings`. Three calls in a row that fail stop the menu for the run.
The purchase at town hall 19 (10,000,000 a wall) has not been seen live yet: watch the first one.
At town hall 19 it needs a game picture of exactly 1200x750. In a scaled window (simulated, no
such picture is there yet) the tiny level "20" on the wall row is mostly not read, and a row
without its level is never bought: the log then says `no wall to buy (no_level)`, and the menu
is opened again every 15 minutes.

## Magic items and event treats (`cocbot items`, `cocbot run --items`)

Off and dry by default (`config/items.toml`: `enabled = false`, `dry_run = true`). Never
gems, never "Sell", never the shop or "Free!". The backpack (right of the treat box)
shows the items; only those whose dialog has a green "Use" are ever used: Power, Hero,
Builder, Research and Resource Potion. Rules (`src/cocbot/items_rules.py`): the power
potion right before an attack, only after a `done` attack of the same run (never for
the first one, nor after a skipped, aborted or targetless one: the army is not read in the
village), while the run may make `power_min_attacks_left` more and `[farm]` lets as many
start within the hour, and while none used by the bot runs. The bot writes every potion
it uses to `logs/items_used.json` right before "Use" (kept across runs, shared by
`cocbot items`; unreadable: every potion counts as just used); the builder potion only with no free builder on the village
counter and `builder_min_long` builders with more than `builder_min_hours_left` hours left
(the times are not read yet: never, unless `builder_use_without_times = true`); the
research potion needs the lab's time (not read: never); hero and resource potion off.
A loot treat (the cake) is used right before an attack (after a done one, as the power
potion) when no cake is active, and at any
time when it expires within `treat_expire_hours`; other treats are only logged. Book and
Hammer of Building and the Wall Ring are only logged ("would use X on Y"): their target
window was never captured. Every tap goes through `items_tap.ItemsTapper` (bands per tap
kind, Sell and the gem/shop/battle buttons forbidden, budgets per call); the dialog's
title and "Use" are checked on two fresh frames before "Use"; anything unexpected after it
is saved to `captures/unknown/` and closed only by an X seen right there.

```
cocbot items [--dry-run] [--before-attack] [--look] [--read IMAGE ...]
cocbot run --items [--attack]
```

`--before-attack` decides as right before an attack, `--look` opens the backpack only to
log what it holds, `--read` prints what the readers see on saved frames. In
`cocbot run --items --attack` the farm calls the items right before each due attack and
waits a tick when they did not end on the village; a call that finds the village not
ready taps nothing and is tried again later (5 in a row stop items). Log events: `items_wait`, `items_rule`,
`items_tap`, `items_treat`, `items_would_use`, `items_result`, `items_dump`,
`items_stopped`, `items_log`.

## Lab research (`cocbot research`, off by default)

`config/research.toml` (`[research]`, overridable in `config/local.toml`): `enabled = false`,
`dry_run = true`, `priority` (units in order; unknown names are a configuration error),
`suggested` (fall back to the lab's suggested rows), `min_fill = 0.8`, `interval_s`,
`retry_s`, `max_per_run`, `reserve_elixir`, `reserve_dark`. One call starts on the settled
village, opens the builder menu, reads the lab counter on the menu (busy: close, nothing
else), taps the lab tab (never the forge or a locked tab), reads the list to its proven
end, chooses the first priority unit (then a suggested row) paid with elixir or dark elixir
from a storage at least `min_fill` full, never gems, and taps that row's name. Its dialog
("Upgrade <unit> to Level <badge>?") must show, on two looks, the unit's title at the row's
badge, the green "Confirm" with the elixir or dark elixir icon and exactly the row's
price, and no gem; else its X is tapped and the call ends `aborted`. With `dry_run`
(default) `research_would_confirm` is logged and the X tapped (`dry_run`). Without, the
green confirm is tapped once per call, never again: it turns into "Finish Now" with gems
at the same place. The title "Upgrading <unit> ..." and/or the counter's drop by the price
on the lab tab prove it (`research_paid`, `done`); a dialog that stays after the confirm
is closed (`aborted`). The Hammer of Spells or Book of Spells is never tapped. No dialog
at all: the screen is dumped and saved, `dry_run` or `aborted`. Home goes through the builders tab and the menu's X;
on any other screen after the row tap no input is sent and the supervisor takes over.
`cocbot run --research` runs it inside farming when `enabled`; a busy lab or nothing to
research waits `retry_s`, a dry run or any other end stops research for the run
(`research_stopped`); with research on, `cocbot run` also registers the stray closers, so a
builder menu research left open is closed even without `--upgrade`. `cocbot research --read IMAGE...` prints what a frame's lab tab
shows. Only 8 units have name masks so far (bowler, earthquake_spell, golem, hog_rider,
lava_hound, lightning_spell, minion, witch); other rows stay unknown and are never tapped.
Log events: `research_call`, `research_wait`, `lab_tap`, `lab_swipe`, `lab_would_tap`, `lab_tap_withheld`,
`research_next_screen`, `research_dialog_refused`, `research_would_confirm`,
`research_confirmed`, `research_counter`, `research_paid`, `research_end`, `research_interrupted`, `research_stopped`.

## Obstacles (`cocbot obstacles`, off by default)

Removes bushes, mushrooms, trunks, logs and trees of the village, for gold or elixir only:
never gems, never dark elixir, never the blue "Move" (it spends a Shovel). In `cocbot run`
it is on when `[obstacles] enabled` (`config/obstacles.toml`, overridable in
`config/local.toml`; off and `dry_run = true` as committed). It runs outside everything
else, only in a tick in which nothing else sent input, with a free builder, at most
`max_per_call` obstacles every `interval_s` and `max_per_day` in 24 hours.

- Finding: templates of seven shapes in two looks (plain, snow), the gem box, the large
  snow tree and the event's Clashmas tree, at the scale of the view (`obstacles_vision`), also
  in the strip above the map between the name and the counters. Obstacles outside the
  safe region and that strip are counted (`blocked` in `obstacles_found`) but not tapped yet.
- The bar must show, on two looks in a row and once more right before the tap: one beige
  "Remove", no other button but "Move", the coin or the drop, no gem, a white price read
  at or below `max_price` and below the storage minus its reserve, and a title known for the
  shape (Bush, Mushroom, Trunk, Tree, Gem Box, 2026 Clashmas Tree). The crop of a bar with
  another title goes to `captures/unknown/`.
- `remove_event_trees = false` (default): a "2026 Clashmas Tree" is recognised and counted
  (`kept` in `obstacles_found`) but never tapped, because it does not come back. `true`
  removes them too, for up to 25 000 gold each whatever `max_price` says.
- Afterwards the bar must be gone and the storage lower by exactly the price; then the call
  waits up to `verify_s` for the builder. Anything else is `unverified` and ends the
  routine for the run, as do fewer gems or a selection that stays.
- `logs/obstacles.json` keeps the removals of the last day and the points that turned out
  to be something else (unreadable: the daily limit counts as reached for 24 hours).

`cocbot obstacles` makes one call whatever `enabled` says and obeys `dry_run` (bars are read
and deselected, "Remove" is never tapped); `--dry-run` sends nothing; `--read` prints the
obstacles and the bar on saved frames. Log events: `obstacles_wait`, `obstacles_call`,
`obstacles_found`, `obstacles_tap`, `obstacles_tap_withheld`, `obstacles_bar`,
`obstacles_would_remove`, `obstacles_removed`, `obstacles_rejected`, `obstacles_deselect`,
`obstacles_end`, `obstacles_backoff`, `obstacles_interrupted`, `obstacles_tidied`,
`obstacles_stopped`.

## Rewards (`cocbot rewards`, off by default)

Collects what is free and waiting, from the plain village and back to it. It has its own
table `[rewards]` in `config/default.toml` and no part in `--items`: nothing is used up
here. In `cocbot run` it is on when `[rewards] enabled` (off and `dry_run = true` as
committed), outside everything else, only in a tick in which nothing else sent input, every
`interval_s`, with at most `max_per_call` claims per call and `max_per_day` in 24 hours.

- Loot cart (`loot_cart`): tapped in the zoomed-out village, then "Collect" when gold or
  elixir is at most `cart_max_share` of its `[farm]` capacity, or when all of it fits. What
  does not fit stays in the cart, but each "Collect" takes one of the uses of a running
  event treat. Without a capacity of gold or elixir the cart is left alone.
- Season or event pass (`season_pass`): opened only while its button (the shield) has a red badge and
  known by its X and the tab "Pass Rewards", never by the season's name. Only a green
  "Claim!" of the lower row is tapped; chests are opened up to their "Continue".
- Achievements (`achievements`): the profile is opened only while the picture has a red
  badge; only "Claim Reward" is tapped, never another tab. Gems are received, never spent.

Every tap needs its target on two fresh frames in a row and lies in a band fixed in code
(`rewards_tap`); the price panel, the golden row, the shop, "Free!" and other tabs cannot be
tapped. A screen that is not what it should be is saved to `captures/unknown/` and closed by
its X; when the village does not come back, or gems are missing afterwards, the routine stops
for the run. `logs/rewards.json` keeps the claims of the last day (unreadable: the daily
limit counts as reached for 24 hours).

`cocbot rewards` makes one call whatever `enabled` says and obeys `dry_run`; `--look` opens,
reads and closes the screens without claiming; `--dry-run` sends nothing; `--read` prints
what the readers see on saved frames. Log events: `rewards_on`, `rewards_wait`,
`rewards_call`, `rewards_tap`, `rewards_swipe`, `rewards_cart`, `rewards_cart_skipped`,
`rewards_would_claim`, `rewards_claimed`, `rewards_unexpected`, `rewards_limit`,
`rewards_end`, `rewards_backoff`, `rewards_interrupted`, `rewards_failed`,
`rewards_tidied`, `rewards_stopped`.

## Nachtwelt (`cocbot night`, `cocbot run --night`, ab Werk aus)

Der Bot fährt mit dem Schiff in die Nachtwelt, erledigt dort alles in einem Zug und fährt
wieder heim: Rohstoffe und Elixierkarren einsammeln, Gebäude und Truppen ausbauen, den
Gratis-Boost des Uhrturms nutzen, kämpfen, noch einmal sammeln und ausbauen.

- `cocbot night` macht eine Fahrt nach der Tabelle `[night]`, auch wenn `enabled = false`
  ist. `--look` sagt nur, was zu sehen ist, `--dry-run` hört vor dem ersten Tippen auf.
  `--collect`, `--upgrade` und `--attack N` machen genau das eine, auch bei `dry_run = true`.
- `cocbot run --night` fährt alle `interval_s` Sekunden, aber nur wenn im Heimatdorf gerade
  nichts zu tun ist. Dazu muss `enabled = true` sein. Solange `dry_run = true` ist, wird das
  Schiff nur gesucht und nichts angetippt. Im Terminal (`cocbot panel`) ist es Taste `4`.
- `--night-farm` dazu fährt eine Fahrt nach der anderen statt alle `interval_s`
  Sekunden, ohne Ende (`until_star_bonus` und `max_battles_per_day` gelten dann nicht). Bringt eine Fahrt
  keinen Kampf oder nur verlorene, wartet die nächste wieder `interval_s`; hat eine Pause oder
  ein zurückgenommener Stopp den Kampf verhindert, zählt die Fahrt nicht. Mit `attack = false`
  oder `max_battles_per_trip = 0` kämpft der Bot nicht und fährt wie ohne `--night-farm`. Mit `--attack`
  zusammen geht ein fälliger Angriff daheim vor, und das Schiff fährt, wenn bis zum nächsten
  Zeit für mindestens einen Kampf ist (etwa 5,5 Minuten). Ohne solche Pausen folgt auf drei
  Angriffe daheim eine Fahrt. Sind die Lager daheim drei Minuten lang nicht lesbar, fährt das
  Schiff ebenfalls. Nie während eines Angriffs (`night_pace.py`).
- `cocbot run --night --once` macht genau einen Kampf und endet. Er ist ausdrücklich
  verlangt, also auch mit `attack = false` und über `max_battles_per_day` hinaus.
- Steht das Spiel am Anfang oder zwischendurch in der Nachtwelt, holt der Bot es heim, auch
  ohne `--night` und bei `[night] enabled = false` (`night_home.py`): beim Farmen, Betreuen,
  Einzelangriff, bei gewerteten Angriffen und im Clankrieg. Er sammelt und kauft dabei nichts.
  Ein laufender Kampf wird abgewartet. Nach drei Fehlversuchen mit Pausen steht im Fenster und im
  Log (`night_return_off`), dass jemand selbst heimfahren soll; bleibt das Spiel dort, startet der
  Watchdog es neu, und die Versuche beginnen von vorn.

**Kampf.** Gekämpft wird nur mit Battle Machine, vier Night Witches und einem Boxer Giant,
Verstärkung Night Witch; die Armee wird vor dem ersten Kampf geprüft und richtig gestellt.
Steht das sechste Armeelager, kommt ein zweiter Boxer Giant dazu; der Bot erkennt es selbst.
In der ersten Runde setzt der Bot außerhalb der roten Linie, in der zweiten außerhalb der
Gebäude, die er sieht, und mit Abstand zum Rand der Karte. Bleibt eine Karte in der Hand,
versucht er es in der ersten Runde weiter außen, in der zweiten an einer anderen Stelle.
Den Knopf `1x` drückt er in jeder Runde erst, wenn alle Truppen dieser Runde gesetzt sind.
Ist eine Karte noch in der Hand oder nicht sicher zu lesen, bleibt der Knopf unberührt.

**Was er nie tut:** Juwelen ausgeben, im Shop kaufen, Tränke oder Hämmer benutzen, einen
Kampf abbrechen, Gebäude verschieben. Neue Gebäude aufstellen und Hindernisse entfernen kann
er dort noch nicht.

| Schlüssel in `[night]` | Bedeutung |
|------------------------|-----------|
| `enabled`, `dry_run` | an oder aus; Probelauf (ab Werk aus und Probelauf) |
| `interval_s`, `backoff_s` | Abstand der Fahrten; Abstand nach einer missglückten Fahrt |
| `collect`, `elixir_cart`, `clock_tower`, `upgrade`, `lab`, `walls`, `attack` | die einzelnen Aufgaben |
| `army_camps` | Armeelager dort, 5 oder 6; ein sechstes erkennt der Bot auch mit 5 |
| `max_battles_per_trip`, `max_battles_per_day` | Kämpfe je Fahrt und je Tag |
| `until_star_bonus` | nach dem verdienten Sternebonus nicht mehr kämpfen |
| `speed_up` | den Knopf `1x` benutzen |
| `hero_hold_s` | so lange (Spielzeit, 0 bis 45 s) spart der Held seine Fähigkeit nach dem Setzen und nach jedem Laden auf; `0` = sofort, wenn sie geladen ist |
| `hero_hold_every`, `hero_hold_usual_s` | zum Vergleichen: `hero_hold_s` gilt nur in jedem n-ten Kampf, sonst `hero_hold_usual_s` |
| `ability_by_life` | `true`: jede Truppe nutzt ihre Fähigkeit nach dem Leben auf ihrer eigenen Karte statt nach fester Zeit (`ability_spread_s` zählt dann nicht); ein Power P.E.K.K.A nur einmal je Stufe, unter halbem Leben |
| `swap_hero` | `true`: eine Battle Machine mit weniger Leben als `swap_below` wird vor der zweiten Stufe gegen den Battle Copter getauscht |
| `swap_below` | Anteil des Lebens für `swap_hero`, 0 bis 1: `0.5` heisst weniger als die Hälfte, `1` immer |
| `troops` | sechs Truppen für die Karten 1 bis 6: vor der ersten Truppe tauscht der Bot jede Karte, die etwas anderes zeigt (nur 16:10, nie mit Juwelen); `[]` = die Armee bleibt, wie sie ist |
| `troops_every`, `troops_usual` | zum Vergleichen: `troops` kämpft nur in jedem n-ten Kampf, sonst `troops_usual` (`[]` = die Karten bleiben dann, wie sie sind) |
| `gold_capacity`, `elixir_capacity`, `full_fraction` | wann ein Lager als voll gilt |
| `gold_reserve`, `elixir_reserve` | so viel bleibt immer übrig |
| `upgrade_order`, `lab_order` | Reihenfolge der Ausbauten; was fehlt, wird nie ausgebaut |

`logs/night.json` merkt sich letzte Fahrt, Kämpfe des Tages, letzten Boost und Käufe; ist die
Datei nicht lesbar, wird an dem Tag nicht gekämpft. Findet der Bot nicht heim oder lässt sich
ein Kauf nicht belegen, macht er in diesem Lauf keine Fahrt mehr (`night_stopped`). Gold und
Elixier dort stehen am Anfang und am Ende jeder Fahrt im Log (`night_resources`). Der Ablauf
ist an Aufnahmen vom 23.12.2026 geprüft, noch nicht live: die erste Fahrt bitte zuschauen.

`logs/night_battles.jsonl` bekommt je Kampf eine Zeile zum Auswerten: `hero_hold_s`, Zahl der
Setzpunkte je Runde, wann welche Karte fiel, jedes Laden der Heldenfähigkeit (`tapped`: vom
Bot; sonst löste das Spiel sie aus), Ende der ersten Runde, Sterne. Zeiten in Sekunden seit
der ersten Truppe. `hero_ready_to_dead`: der Held fiel, und auf dem Bild davor war seine
Fähigkeit bereit. `ready_s` ist, wie lange sie da schon bereit aussah, `gap_s` der Abstand der
beiden Bilder (beides Spielzeit, bei `4x` viermal so schnell). Nur bei `"sure": true` hat das
Spiel sie sicher nicht selbst ausgelöst: dann `hero_hold_s` wieder auf `0` stellen. `false`
(`ready_s` unter 3 oder `gap_s` über 1,5) beweist nichts: die Karte sieht etwa 1 s zu früh
bereit aus, und zwischen zwei Bildern kann sie ausgelöst worden sein. `army` sind die Truppen,
mit denen die erste Runde wirklich begann (Karten 1 bis 6, `null`: nicht erkannt oder leer),
`army_plan` die gewollte Armee (`troops`, `usual` oder leer), `army_failed` die Karten, die
nicht getauscht werden konnten, mit dem Grund. Geht das Tauschfenster einer Karte nicht auf,
wird in diesem Kampf keine weitere getauscht: es könnte noch verspätet kommen.

## Gewertete Kämpfe: `cocbot run --ranked`

Spielt die Angriffe, die im laufenden Turnier noch übrig sind, einen nach dem anderen, und
endet dann. Mit `--once` ist es genau einer. Der Bot tut das nie von selbst: nur mit diesem
Schalter, und nie zusammen mit `--attack`, `--night`, `--upgrade`, `--items` oder `--research`.
Erlaubt ist nur `--army` (Armee vorher einstellen). Auch was sonst die Konfiguration
einschaltet (Hindernisse, Ausrüstung, Belohnungen, Lehrling), ruht in diesem Lauf.

- **Die Karte.** Vor jedem Angriff liest der Bot im Angriffsmenü die Karte "Ranked Battle",
  zweimal gleich: "Find a Match" mit den gemachten Angriffen ("3/12") oder "Sign Up!". Er
  meldet sich **nie** selbst an. Steht dort etwas anderes, speichert er ein Bild und endet.
- **Das Armeefenster.** Es muss den Titel "Ranked Battle" tragen, und Helden, Truppen und
  Zauber müssen vollzählig sein. Beides zeigen zwei Bilder, bevor "Attack!" getippt wird. Den
  Knopf mit den Medaillen daneben tippt er nie an.
- **Die Clanburg.** Nur mit `[castle] enabled = true`: Vor jedem Angriff schaut der Bot unter
  "Edit Army" nach, ob die Clanburg wirklich voll ist. Die Zähler reichen dafür nicht, sie zählen
  auch nur gewünschte Truppen mit. Voll heisst: alle Karten farbig, kein rotes "!" und "Add"
  grau. Das "!" steht immer da, solange ein Zähler unter seinem Höchstwert liegt, und manchmal
  auch bei nur gewünschten Karten; fehlt es, beweist das allein nichts. Ist sie nicht voll,
  schickt er die Gratis-Anfrage (nur beim grünen "+", nie für Juwelen), wartet im Dorf und schaut
  alle `ranked_look_s` (90 s) wieder nach. Nach `ranked_wait_s` (25 Minuten) greift er trotzdem
  an; Zeit mit gesperrtem PC, minimiertem Fenster, Pause oder ohne Verbindung zählt dabei nicht
  mit. Warum es losging, steht im Log: `castle_ready why=full`, `waited_too_long` oder
  `not_known`. Pause und Stopp gelten auch beim Warten. Wann das Turnier endet, weiss der Bot
  nicht: Kurz davor besser `ranked_wait_s = 0` setzen. Ohne Clan wird die Burg nie voll, dann
  `enabled` auslassen.
- **Der Kampf.** Er läuft nach demselben Plan wie auf der Farm, mit der ganzen Armee, aber ohne
  Blick auf Beute oder Tempo. Der Gegner lässt sich nicht überspringen. Der Bot beendet einen
  gewerteten Kampf nie selbst, auch nicht, solange noch nichts gesetzt ist, sondern wartet, bis er
  vorbei ist. Lange Wolken, ein unbekannter Bildschirm oder ein Bild, das ausfällt, brechen ihn nicht
  ab: Sobald der Kampf wieder zu sehen ist, geht der Plan dort weiter, wo er stand. Was schon
  draussen ist, liest der Bot aus der Truppenleiste. Nimmt das Spiel einen Tipp nicht an oder ist die
  Leiste kurz nicht lesbar, bleibt der Schritt offen und kommt noch einmal dran; nimmt es gar keinen
  mehr an, zieht der Bot die Karte höchstens zweimal kurz. Fertig ist der Plan erst, wenn die
  Leiste keine Truppe, keinen Helden und keine Belagerungsmaschine mehr zeigt, die sich noch setzen
  lässt. Bleibt bis zum Ende etwas liegen, endet der Lauf mit `unsure` und nennt die Karten.
- **Kein zweiter Angriff aus Versehen.** Was vor "Attack!" schiefgeht, kostet nichts und wird
  höchstens dreimal versucht. Danach nicht mehr: Bricht ein Kampf ab oder zählt das Spiel einen
  Angriff weniger oder mehr, als der Bot gemacht hat, endet der Lauf. Er endet auch vor "Attack!",
  wenn `--army` die Armee nicht einstellen konnte. Pause und Stopp gelten zwischen zwei Kämpfen
  und noch bis kurz vor "Attack!".

Im Fenster ist das die Karte "Ranked" (Taste `8`). Sie startet nie auf einen Klick, sondern fragt
zuerst: alle übrigen Angriffe oder nur einer. Die Frage sagt, dass es echte Angriffe für die Liga
sind und was dafür aufhört: eine Farm fängt danach nicht von selbst wieder an. Am Ende stehen dort die
Angriffe und Sterne dieses Laufs und, wenn er bis zum Schluss kam, wie viele Angriffe des Turniers
gemacht sind, nach zehn Minuten auch, wann der letzte Angriff war. Nicht angemeldet, Armee nicht voll
oder ein abgebrochener Kampf: Das sagt ein Hinweis. Dass ein Kampf vielleicht noch läuft, steht dort
höchstens 40 Minuten nach "Attack!", danach nur noch, wann er war. Startet ein bestellter Modus nicht,
bleibt das bis zum nächsten Auftrag stehen, und ein Update wartet so lange. Im Probelauf
(`cocbot panel --dry-run`) sagt die Frage, dass kein Angriff beginnt.

Wie es ausging, steht als `ranked:<Ende>` in `logs/run_state.json` und mit Sternen und
Prozenten jedes Angriffs in `logs/ranked.json`: `done` (alles Verlangte gemacht), `none_left`,
`not_signed_up`, `not_open` (Karte unbekannt, zum Beispiel Turnier vorbei), `not_ranked` (falsches
Armeefenster), `army_not_full`, `no_battle`, `interrupted` (mitten im Kampf abgebrochen),
`unsure` (Kampf lief nicht wie geplant, oder das Spiel zählt anders) und `count_unread` (Kämpfe
vorbei, nur die Karte war danach nicht zu lesen). `cocbot ranked --look` liest nur die Karte.

Noch nie live gesehen: der Bildschirm des Gegners und das Ergebnis eines gewerteten Kampfs, die
Karte mit allen Angriffen gemacht und die nach dem Turnier. Der Bot erkennt den Gegner am roten
Knopf eines Kampfs; von jedem dieser Bildschirme legt er ein Bild in `captures/unknown`.

## Clan war (`cocbot war`)

`cocbot war --look` opens the war from the village, reads the own and the enemy map (the
phase, whether we are only a "War Spectator", the first five enemy bases with their stars)
and returns to the village. `--dry-run` only looks and logs the first tap, `--read IMAGE...`
reads saved frames. `cocbot run` does not use it. The battle day was seen as "War Spectator"
only. A map without these words is kept in `captures/unknown`. There is an attack, off by
default: see [the attack](#the-attack-of-the-battle-day).

Every visit writes what it saw to `logs/war_status.json`: no war, preparation or battle day,
the time left, and whether we only watch. "In the war" is never claimed: no picture shows what
the map says then, so the panel says "Not certain". Whoever only watches cannot choose a
target, and Clan War then opens beside the bot without stopping it; reading again asks first,
because the bot has to stop for that. The file does not know the
account: after a change of the account in the same folder read again with `R`.

The bot never chooses a target. Key `3` of the control terminal shows all enemies, the user
clicks one (or types its number and Enter) and confirms with `Y`. Short jobs do the rest, and
all of them end in the village:

- `cocbot war --list` reads "War Details" > "Enemy Team" > "Defenses" down to its end: number,
  stars (`?` when they are not certain) and name. It writes `logs/war_list.json` and the
  pictures of the names to `logs/war/<list id>` (kept for 7 days). The names as text come from
  the recogniser built into Windows and are for the eyes only; `?` marks a doubtful one.
- `cocbot war --target ID` uses up the choice in `logs/war_pick.json` (good for 5 minutes and
  once), compares both clans and the name behind the number with those pictures, opens the
  panel of a base on the enemy map, goes with its arrows to the chosen number and **stops**.
  Another war, another name, a number that does not follow or an unknown screen end the job.
  The panel draws names in another way than the list: when the two are not alike enough, the
  page says "name not confirmed" (`name_unsure`) instead of found.
  The frame of the open panel is kept in `captures/unknown`.
- `cocbot war --friend N --target M` (`F` on the page, "Plan for a friend" in the window) looks
  at the profile of our member no. N and at the enemy base no. M, both named by the user, and
  says which army fits and how to attack. It needs the war planner (`cocbot war-plan`), attacks
  nothing and is open to spectators too. The page shows the plan from `logs/war_plan.json`.
  `--hall H` (a field of the window) states the town hall of that member. On the Preparation Day
  the panel of one of our own bases was never seen, so the job may end there without a plan.

The list is marked "PREVIEW" while `[war] attack` is off: being in the line-up cannot be proven
yet. A stop from the
terminal is obeyed between two taps, then the job goes home. No kind of tap can reach "Start
War!", "Attack!" (without `--attack`), "Replay", "War Results", "War Log", the chat or the buttons of a clan, and
only the job for a friend knows "Scout" (`war_tap`).

### The attack of the Battle Day

Off by default. In `config/local.toml`:

```toml
[war]
attack = "on"    # or "dry": everything up to "Attack!", which is only logged
```

Then press `3` in `cocbot panel` (the key is read with every new list), choose the enemy and
confirm. On the Battle Day (and in no other phase) the panel then starts `cocbot war --target ID
--attack on` (or `dry`); both the key and the flag are needed, and of the two the weaker one
counts: what the question has said is never exceeded. The panel uses up the choice at once, so there is no way to attack by hand
with the command alone. The job (`war_attack.py`)

1. opens the army editor from the village: only a full army goes on (troops, spells and all
   heroes; a hero that is being upgraded makes it "not full"). The clan castle is not waited
   for: what it holds only stands in the log (`war_army ... castle=`),
2. finds the base as `--target` does; only `found` is attacked, never `name_unsure`,
3. proves the open panel again (number, name, both clans, Battle Day, not a spectator, a lit
   "Attack!") and writes `logs/war_attack.<ID>.json` **before** the tap: a choice is attacked at
   most once, also after a crash,
4. taps "Attack!" and goes through what follows, as in a ranked battle: the army window (the
   army is read again), "Confirm Attack", the clouds. A slow server gets 60 s before anything is
   tapped a second time or given up, and a battle that shows on the way home is played,
5. fights with `[battle]` like every attack, to the end of the battle, and goes home. Stars and
   percent stand in the note, in `logs/war_list.json` and on the page.

**The lit "Attack!" of a war and everything behind it were never seen.** What is not recognised is
not tapped; it is saved in `captures/unknown` and waited out. The results: `attacked`,
`attack_unsure` ("Attack!" was tapped but no battle, or no end of one, was seen: look at the game
before you choose again), `no_troops` (an attack is used up, but nothing was placed),
`not_attacked` (nothing has begun, the log says why) and `army_not_full`. If the enemy village
of a war is not recognised, the bot places nothing, and the attack may be lost. It is known by
its red button "End Battle" alone; the resource counters may be missing. The account is not
checked: do not switch it between the list and the choice.

`cocbot war --base IMAGE...` judges enemy bases on saved scout pictures (zoomed out as far as
it goes) and sends nothing: the town hall, how many air defenses, infernos, air sweepers and
clan castles were found of those expected, and a chance for the bot's dragons (`good`,
`middle`, `poor` or `unknown`) with a German reason. The rules (`war_estimate.py`) are
judgement, no war attack was ever measured: town hall 15 and higher is not recommended, and
without a town hall or with an air defense missing it says `unknown`. `unknown` never means
that a building is not there. Known are town halls 10 to 12 (looks of farm villages, not yet
seen in a war) and 14, 17 and 18, whose levels were read by eye, all in one war of ten bases;
13, 15 and 16 and any other war scenery are `unknown`. It is a hint: the bot never picks a
target. `python scripts/build_war_looks.py --captures DIR --write` stores further bases that
were added to `tests/data/enemy/war_labels.json`; the pictures stay out of the repository,
they show names.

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
cocbot run [--max-ticks N] [--dry-run] [--attack] [--upgrade] [--items] [--army] [--research] [--night [--night-farm]] [--once] [--castle | --no-castle]  # until Ctrl+C
cocbot run --ranked [--once] [--army] [--dry-run]     # the ranked attacks that are left, then it ends
cocbot ranked (--look | --read IMAGE...)   # read the ranked card; never signs up or attacks
cocbot panel [--dry-run] [--terminal]      # control window for the bot (or double-click scripts\panel.cmd)
cocbot resources [--image PATH]            # read the four resource counters once
cocbot bubbles [--image PATH] [--annotate] # list the collect bubbles; never taps
cocbot loot [--image PATH]                 # read the loot of the enemy village on screen
cocbot scout [--max-next N] [--dry-run]    # search, print the loot of each village, go home
cocbot troops [--image PATH]               # read the troop bar of the enemy village; never taps
cocbot attack [--max-next N] [--edge E] [--dry-run]   # one attack by the plan, go home
cocbot upgrade [--dry-run] [--wall NAME] [--resource R] [--read IMAGE] # one wall upgrade (full gold or elixir)
cocbot items [--dry-run] [--before-attack] [--look] [--read IMAGE]  # magic items and treats by [items]
cocbot army --select [--dry-run] | --read [--image PATH]  # Use of the cookbook recipe (config/army.toml)
cocbot research [--dry-run] [--read IMAGE...]  # one lab research call (see config/research.toml)
cocbot obstacles [--dry-run] [--limit N] [--read IMAGE...]  # remove bushes and mushrooms by [obstacles]
cocbot rewards [--dry-run | --look | --read IMAGE...]  # loot cart, pass, achievements by [rewards]
cocbot night [--look | --dry-run | --collect | --upgrade | --attack N | --read IMAGE...]  # one trip to the night village by [night]
cocbot war (--look | --dry-run | --list | --target ID [--attack dry|on] | --read IMAGE... | --base IMAGE...)  # look at the clan war, judge bases; attacks only a picked base with --attack and [war] attack
python -m cocbot.enemy_cli IMAGE...        # buildings of an enemy village on saved PNGs, by tile
cocbot capture --interval S --count N [--label L] [--out DIR]   # save N frames, S seconds apart
```

`cocbot run --dry-run` logs every tap a handler would send (`event=dry_tap x=... y=...`)
and every recovery the watchdog would start (`event=escalation ...` followed by
`event=dry_recovery action=...`) instead of carrying it out: no input is sent and the game
is neither restarted nor closed. Start-up is the same as in a normal run, so the game is
launched if it is not running. A dry tap changes nothing, so a dialog stays and the dry
run walks up the whole ladder and ends with exit code 5 where a real run would have left
the dialog with one tap; a collect pass is previewed again every
`village.collect_interval_s` (`event=collect_would_tap ...`). `cocbot bubbles` shows each
verified bubble with its score, whether a pass would tap it (and why not), the tap order
and whether a dialog box covers the village; `--annotate` also saves the frame with the
findings drawn in to `captures/` (green: would be tapped, yellow: verified but not
tappable, red: safe region and exclusions). That image is a full frame of your game: keep
it out of the repository. `cocbot resources` is a single read without the two-tick rule.

Saved frames are named `<UTC time with milliseconds>_<label>.png`, e.g.
`20261216-170000-330_village.png`; an existing file is never overwritten (`_2`, `_3`, ...
is appended instead). `cocbot capture` adds the shot number (`..._capture_00007.png`, a
skipped shot keeps its number free), takes the shots on a fixed cadence (the sleep is the
interval minus the time the shot took; a late shot is taken at once without a burst after
it) and writes the PNGs on a background thread.

`python -m cocbot ...` is equivalent. Global options: `--config PATH`, `-v/--verbose`.
With the window backend `start` and `stop` act on the game window, with the emulator
backend on the dedicated instance. Only `cocbot start` and `cocbot run` launch the game or
the emulator; all other commands fail with a hint when it is not running. `cocbot run`
stops cleanly on Ctrl+C (exit code 0) and leaves the game (and the emulator) running.
Exit codes: 0 ok, 1 invalid input, 2 configuration error,
3 tool/window/emulator/adb/screenshot/game error (also an incomplete `capture` and an
`upgrade` that ended `aborted`, `stuck`, `unverified` or `not_home`),
4 failed `doctor` check, 5 the watchdog gave up, 6 input refused because the Windows
session is locked. Logs are written to `logs/`.

## Control panel (`cocbot panel`)

`cocbot panel`, or a double-click on `scripts\panel.cmd`, opens a window with buttons (its texts
are English, those of the terminal are German). It is a page in Microsoft Edge without address bar (else Chrome, else the default
browser), served by the panel itself on 127.0.0.1 behind a secret address (`app_server`).
Closing the window ends the panel, not the bot; a second start only opens the window again.
The address, the browser's profile, the user's choices (`view.json`) and the battles of the last
days (`history.json`) are in `logs/window/`. `cocbot panel --terminal` shows the most important
things in the terminal, with keys. The page "About" has the switch "Ask the clan for troops": off
until the user turns it on (or `[castle] enabled` is true), remembered in `view.json`, and given to
every run the window starts as `--castle` or `--no-castle`. The panel shows the mode, the storages, what the bot is
doing, attacks, stars and loot since the start and today, and the last important events; the
window also has the statistics of the last seven days. It starts `cocbot run` as a
process of its own or joins a run that already goes on, and never sends input to the game.

"Report a problem" on the page "About" writes `cocbot-report-<time>.zip` to the Desktop (else to
Downloads) and sends nothing: the end of the logs (4 MB), the newest pictures of
`captures/unknown` (6, together 8 MB), the version, the sizes of the screens and of the game
picture, and the settings that are not the usual ones. The name of the Windows user is taken out
of the paths; game pictures and logs can show player names. The bot can go on meanwhile
(`app_report`).

| Card or key | What it does |
|-----|--------------|
| `1` Betreuen (Village Care) | `cocbot run --upgrade --items --research`: everything but attacks |
| `2` Farmen (Home Farm) | the same with `--attack`, and `--army` when `config/army.toml` has `enabled = true`: attacks by `[farm]`, one after the other until gold, elixir and dark elixir are all full, then one per `full_interval_s`. The bot sees by itself when they are full. The limits of `[farm]` hold too (by default 40 an hour and 1000 per run) |
| `3` Clankrieg (Clan War) | stops the bot cleanly, reads all enemies and lets the user choose one; with `[war] attack = "on"` it is attacked once on the Battle Day |
| `W` | after `3`: start the same kind of run again that was stopped for it (never by itself) |
| `4` Nachtwelt (Night Farm) | the same as `1` with `--night --night-farm`; like every card of the night village only when `[night]` has `enabled = true` |
| `5` Farmen + Nachtwelt (Home + Night Farm) | `2` and `4` in one run, which takes the boat in the breaks |
| `6` Einzelangriff (Single Attack) | `cocbot run --attack --once`: one attack at home, then the bot stops |
| `7` Nachtangriff (Night Attack) | `cocbot run --night --once`: one battle in the night village, then the bot stops |
| `8` Gewertet (Ranked) | asks first, because every attack counts for the league: `cocbot run --ranked` (all attacks that are left) or `cocbot run --ranked --once` (exactly one), with `--army` as in `2`. Then the bot stops and the panel says how it went |
| `9` Mauern farmen (Wall Farm) | `cocbot run --attack --upgrade --walls-only`, with `--army` as in `2`: attacks at home, and a full storage buys walls from the builder menu, nothing else ([walls only](#walls-only)) |
| `P` | pause / go on |
| `S` | stop cleanly |
| `Q` | leave the terminal; it asks whether the bot goes on |

What a routine may do stays with the config: `[obstacles]`, `[equipment]`, `[apprentice]`,
`[items]`, `[research]` and `[upgrade.menu]` run in both modes when they are enabled there.
Changing the mode stops the run cleanly first. Clan war and farming never go on together:
opening the enemy page stops the bot first, and while a job of the clan war has the game no
other mode can be started. The same holds for ranked battles, which also start after another
mode only when that one has stopped cleanly. After a ranked battle that was cut off nothing
starts by itself, not even the reading of the enemies for the clan war. An update waits for a single attack and for ranked battles and never repeats them. `--dry-run` starts dry runs, `--plain` is
`--terminal` without colours and prints the screen again only now and then.

The panel writes a request (`pause`, `resume`, `stop`) for exactly this run into
`logs/control.json`; the run answers in `logs/run_state.json` and logs `event=control`. The
run looks between two ticks and obeys once a fresh frame shows the village, the loading
screen or a connection dialog, so never in a battle or an open menu: one round with an
attack can take some minutes. A screen that stays anything else holds a request up for at
most 5 minutes. A paused run captures and sends nothing, and the watchdog restarts nothing.
Only when a stop has not been obeyed for 15 minutes (40 during a ranked battle) does the panel
offer to end the process (`H`, with a question). A bot started before this feature existed is shown but cannot be
steered: stop it with Ctrl+C once. The panel logs to `logs/panel.log`; what a run it
started prints is in `logs/panel_run.log`.

## Development

```
python -m pytest
ruff check .
ruff format --check .
```

The tests run offline: no game window, emulator, adb or ldconsole is needed.
